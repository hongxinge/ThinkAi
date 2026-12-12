# 贡献指南

## 开发环境

- Python 3.9+
- 安装开发依赖：`pip install -e ".[dev]"`
- 安装全部可选功能：`pip install -e ".[all]"`

## 提交前检查

1. `python -m pytest -q` —— 全量测试必须全绿。
2. `python -m ruff check . --select E9,F63,F7,F82` —— 致命静态检查。
3. `python -m mypy thinkai` —— 报告型检查，暂不阻塞。
4. `python -m build` 后执行 `python -m twine check dist/*`。

CI 在 push / PR 时对 Python 3.9 / 3.11 / 3.13 执行以上检查。

## 代码约定

- 异步优先；同步 API 由 `sync.py` 包装。
- 数据契约为 OpenAI 兼容格式，统一定义在 `thinkai/core/models.py`。
- 新增功能必须同步新增回归用例。测试不依赖真实网络：HTTP 用 `httpx.MockTransport`，模型响应用 FakeProvider；可选依赖用 `pytest.importorskip` 显式跳过。
- 日志使用 `logging.getLogger("thinkai")`；提交说明使用中文。

## 凭据规范

- API Token 只允许放在用户主目录 `~/.pypirc` 或环境变量，禁止放入项目目录。
- `.gitignore`、`.git/info/exclude`、`.githooks/pre-commit` 三层拦截凭据提交。
- 克隆后启用提交拦截：`git config core.hooksPath .githooks`。

## 版本与发布

变更版本号需同步 `pyproject.toml`、`thinkai/__init__.py`、`tests/test_thinkai.py`、README 与 QUICKSTART。发布流程详见 [RELEASE_GUIDE.md](RELEASE_GUIDE.md)。
