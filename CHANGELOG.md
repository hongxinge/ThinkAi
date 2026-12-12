# 更新日志

记录 ThinkAi 框架的正式版本变更。版本号遵循语义化版本规范。

## 未发布（质量基线）

- 新增 CI 工作流（Python 3.9 / 3.11 / 3.13，pytest + 静态检查 + 构建校验）、`py.typed`、CHANGELOG、CONTRIBUTING。
- 新增 10 个质量回归用例：Provider HTTP 契约（`httpx.MockTransport`）、Function Calling Agent 执行循环、ChromaStore 持久化。
- 当前全量：302 通过，1 个需可选依赖 chromadb 的用例按需跳过。
- `MemoryStore` 改为 ABC 抽象基类；mypy 改渐进式标注配置。

## v0.8.0 (2026-11-10)

企业级加固与易用性改进，293 个测试全部通过。

- **依赖治理**：移除未使用的官方 SDK 依赖，补齐 `redis` / `uvicorn` / `Pillow`，新增 pytest 配置与测试隔离门禁。
- **正确性**：缓存键纳入 tools 与采样参数；`Retry-After` 生效、5xx 纳入重试、消除双重等待；三个文本分割器统一参数校验；`chat_stream` 显式支持 `tools`；MCP 工具保留 `inputSchema`。
- **配置**：YAML 支持 `${VAR}` 插值与 `.env` API Key 映射；`switch_provider` 支持凭据透传。
- **RAG**：默认改为零依赖内存向量库，支持持久化库复用与增量索引，公开常用类导出。
- **安全与并发**：沙箱改用 `call_soon_threadsafe` 与局部 stdout 捕获；新增 SQL 只读选项、HTTP 主机白名单、图像路径限制、记忆文件原子替换；多 Agent 并发上限与执行统计生效。
- **发布**：凭据撤出项目目录并三层禁止提交；`release.py` 增加发布前门禁，Token 改由环境变量传递。
- **回归**：新增 31 个回归用例，全量 293 个测试通过。

## v0.7.1 (2026-09-26)

稳定性大版本，修复 21 项缺陷，新增 39 个回归测试（共 262 个通过）。详见 README 版本历史。

## v0.7.0

底层稳定性重构，223 个测试通过。

## v0.6.0

新增 8 大企业级功能，223 个测试通过。

## v0.5.0

修复全部审查问题，169 个测试通过。
