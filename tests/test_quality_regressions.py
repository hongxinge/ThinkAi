"""质量基线回归：补齐 Provider HTTP 链路与 Agent 执行循环的保护。

设计约束：不发起真实网络请求，用 httpx.MockTransport 注入；
不依赖外部服务，可选依赖缺失时由用例显式跳过。
"""
import asyncio
import json

import httpx
import pytest


def run_async(coro):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            return pool.submit(asyncio.run, coro).result()
    return asyncio.run(coro)


def _ollama_response(content="ok"):
    return {
        "model": "llama3",
        "message": {"role": "assistant", "content": content},
        "done": True,
        "prompt_eval_count": 3,
        "eval_count": 2,
    }


def _make_ollama_provider(handler):
    """把 MockTransport 注入连接池，模拟真实构造但不联网。"""
    from thinkai.providers.ollama import OllamaProvider
    provider = OllamaProvider()
    provider._client = httpx.AsyncClient(
        base_url=provider.api_base,
        headers=provider._get_headers(),
        transport=httpx.MockTransport(handler),
    )
    return provider


def _request(model="llama3", **kwargs):
    from thinkai.core.models import ChatRequest, ChatMessage
    return ChatRequest(model=model, messages=[ChatMessage.user("ping")], **kwargs)


class TestProviderHttpContract:
    """Provider 的 client.post → 解析 → 错误映射路径必须有回归保护。"""

    def test_chat_sends_payload_and_parses_response(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            seen["user_agent"] = request.headers.get("User-Agent")
            return httpx.Response(200, json=_ollama_response("pong"))

        provider = _make_ollama_provider(handler)
        response = run_async(provider.chat(_request()))
        assert response.content == "pong"
        assert seen["url"].endswith("/api/chat")
        assert seen["body"]["model"] == "llama3"
        assert seen["body"]["stream"] is False
        assert seen["body"]["messages"][0]["content"] == "ping"
        assert seen["user_agent"].startswith("ThinkAi/")
        run_async(provider.close())

    @pytest.mark.parametrize("status,exc_name", [
        (401, "AuthenticationError"),
        (429, "RateLimitError"),
        (500, "APIConnectionError"),
        (400, "APIError"),
    ])
    def test_http_error_mapping(self, status, exc_name):
        import thinkai.exceptions as exc_mod

        def handler(request):
            headers = {"Content-Type": "application/json"}
            if status == 429:
                headers["Retry-After"] = "7"
            return httpx.Response(
                status, json={"error": {"message": "boom"}}, headers=headers
            )

        provider = _make_ollama_provider(handler)
        with pytest.raises(getattr(exc_mod, exc_name)) as info:
            run_async(provider.chat(_request()))
        if status == 429:
            assert info.value.retry_after == 7
        run_async(provider.close())

    def test_tools_are_forwarded_in_http_payload(self):
        from thinkai.core.models import Tool, FunctionDefinition
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=_ollama_response())

        tool = Tool(
            type="function",
            function=FunctionDefinition(name="calc", parameters={"type": "object"}),
        )
        provider = _make_ollama_provider(handler)
        run_async(provider.chat(_request(tools=[tool])))
        assert seen["body"]["tools"][0]["function"]["name"] == "calc"
        run_async(provider.close())


def _tool_call_response(name="echo", arguments='{"text": "hi"}', call_id="call_1"):
    from thinkai.core.models import (
        ChatResponse, ChatChoice, ChatMessage, ToolCall, FunctionCall,
    )
    return ChatResponse(
        id="r-tool", model="m",
        choices=[ChatChoice(index=0, message=ChatMessage(
            role="assistant", content=None,
            tool_calls=[ToolCall(
                id=call_id, type="function",
                function=FunctionCall(name=name, arguments=arguments),
            )],
        ))],
    )


def _text_response(content):
    from thinkai.core.models import ChatResponse, ChatChoice, ChatMessage
    return ChatResponse(
        id="r-final", model="m",
        choices=[ChatChoice(index=0, message=ChatMessage.assistant(content))],
    )


class ScriptedProvider:
    """按脚本依次返回响应，记录收到的 ChatRequest。"""

    def __init__(self, script, repeat_last=False):
        self.script = list(script)
        self.repeat_last = repeat_last
        self.requests = []

    async def chat(self, request):
        self.requests.append(request)
        index = min(len(self.requests) - 1, len(self.script) - 1)
        return self.script[index]

    async def close(self):
        pass


def _make_agent_client(script, repeat_last=False):
    from thinkai.core.client import ThinkAI
    ai = ThinkAI(provider="ollama")
    fake = ScriptedProvider(script, repeat_last=repeat_last)
    ai._main_provider = fake
    return ai, fake


class TestAgentExecutionLoop:
    """FunctionCallingAgent.run 的工具循环此前无任何用例执行。"""

    def test_tool_call_then_final_answer(self):
        from thinkai.agent import FunctionCallingAgent
        from thinkai.agent.tool import Tool

        calls = []

        def echo(text: str) -> str:
            calls.append(text)
            return "echo:" + text

        ai, fake = _make_agent_client([_tool_call_response(), _text_response("done")])
        agent = FunctionCallingAgent(
            ai_client=ai, tools=[Tool(name="echo", description="回显", func=echo)],
            max_iterations=3,
        )
        assert run_async(agent.run("hello")) == "done"
        assert calls == ["hi"]
        assert len(fake.requests) == 2
        assert fake.requests[0].tools
        assert fake.requests[1].messages[-1].role == "tool"

    def test_unknown_tool_returns_error_message(self):
        from thinkai.agent import FunctionCallingAgent

        ai, fake = _make_agent_client([
            _tool_call_response(name="missing"), _text_response("fallback"),
        ])
        agent = FunctionCallingAgent(ai_client=ai, max_iterations=3)
        assert run_async(agent.run("hello")) == "fallback"
        assert "not found" in fake.requests[1].messages[-1].content

    def test_max_iterations_guard(self):
        from thinkai.agent import FunctionCallingAgent
        from thinkai.agent.tool import Tool

        def echo(text: str) -> str:
            return text

        ai, fake = _make_agent_client([_tool_call_response()], repeat_last=True)
        agent = FunctionCallingAgent(
            ai_client=ai, tools=[Tool(name="echo", description="回显", func=echo)],
            max_iterations=2,
        )
        assert run_async(agent.run("hello")) == "Error: Max iterations reached"
        assert len(fake.requests) == 2


class TestChromaStorePersistence:
    """需可选依赖 chromadb；缺失时显式跳过，不制造假绿。"""

    def test_persisted_collection_is_reusable(self, tmp_path):
        pytest.importorskip("chromadb")
        from thinkai.rag.chroma_store import ChromaStore

        first = ChromaStore(persist_path=str(tmp_path))
        run_async(first.add_documents(["hello"], [[1.0, 0.0]], [{"k": "v"}]))

        second = ChromaStore(persist_path=str(tmp_path))
        hits = run_async(second.search([1.0, 0.0], 1))
        assert hits and hits[0]["content"] == "hello"
