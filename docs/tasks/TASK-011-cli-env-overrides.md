# TASK-011: CLI 会话环境变量覆盖（供桌面壳注入 LLM 配置）

- 状态：Accepted
- 依赖：TASK-007（环境变量接入）
- 设计依据：`docs/adr/0006-tauri-desktop-shell.md` 决策 4；`docs/design.md` §7；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

新增 `PAPER_REVIEW_LLM_*` 会话环境变量覆盖层，使桌面壳在拉起 CLI 时可不经命令行参数、不落盘地注入 base url / api key / model / reasoning effort；并明确优先级：**命令行参数 > `PAPER_REVIEW_LLM_*` 环境变量 > config.toml / 凭据管理器 / 服务商环境变量**。

## 契约

### 1. 新模块 `src/paper_ethical_reviewer/env_overrides.py`

```python
ENV_LLM_BASE_URL = "PAPER_REVIEW_LLM_BASE_URL"
ENV_LLM_API_KEY = "PAPER_REVIEW_LLM_API_KEY"
ENV_LLM_MODEL = "PAPER_REVIEW_LLM_MODEL"
ENV_LLM_REASONING_EFFORT = "PAPER_REVIEW_LLM_REASONING_EFFORT"

def apply_env_overrides(
    cfg: AppConfig,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """返回应用了会话环境变量覆盖的新配置（不修改入参）。"""

def llm_api_key_from_env(env: Mapping[str, str] | None = None) -> str | None:
    """读取 PAPER_REVIEW_LLM_API_KEY；非空返回去空白值，否则 None。"""
```

- `env is None` 时读取 `os.environ`。
- 对 `llm.base_url` / `llm.model` / `llm.reasoning_effort`：仅当对应环境变量 `strip()` 后非空才覆盖；空串/纯空白忽略（不覆盖）。返回新的 `AppConfig`（可用 `model_copy(update=...)` 或重新校验），不得原地修改入参。

### 2. `cli.py`

- `review` 命令：加载配置后先 `cfg = apply_env_overrides(cfg)`，再应用命令行覆盖（`--base-url / --model / --reasoning-effort / --ocr`）——命令行参数优先于环境变量；`api_key` 命令行覆盖保持现状经 `api_key_override` 传给 `pipeline.build_llm_client`（命令行 > 环境变量）。
- `config test` 命令：加载配置后先 `apply_env_overrides(cfg)` 再 `build_llm_client(cfg)`，使其与 `review` 使用同一套覆盖规则。
- 其余命令（`config set/show/set-key`、`extract`）行为不变。

### 3. `pipeline.py` → `build_llm_client`

- `api_key` 解析顺序：`api_key_override`（非 None 时按原语义使用，空白则走后续校验报错）→ `llm_api_key_from_env()` → `get_secret("llm.api_key")`（含 `OPENAI_API_KEY`、`PARATERA_QIAO_API`）→ 都没有则 `ConfigError`（提示信息保留 "config set-key llm.api_key" 及环境变量说明）。
- `base_url` / `model` 仍取自传入的 `cfg`（已由调用方应用环境覆盖与命令行覆盖）；`base_url` 为空时原有 `PARATERA_MAAS_URL` 回退保留（最低优先级）。

### 4. 文档 `docs/guide/usage.md`

- 增补 `PAPER_REVIEW_LLM_BASE_URL / PAPER_REVIEW_LLM_API_KEY / PAPER_REVIEW_LLM_MODEL / PAPER_REVIEW_LLM_REASONING_EFFORT` 四个环境变量说明与完整优先级链（命令行参数 > `PAPER_REVIEW_LLM_*` > config.toml / 凭据管理器 / 服务商环境变量如 `PARATERA_MAAS_URL`、`PARATERA_QIAO_API`）。

## 测试要求

- 新增 `tests/unit/test_env_overrides.py`：三个字段分别覆盖；空串/纯空白不覆盖；`env=None` 读 `os.environ`（monkeypatch）；返回新对象且原对象不变；`llm_api_key_from_env` 有值/空值/缺失。
- 更新/新增 `tests/unit/test_pipeline_*.py` 或 `tests/integration/test_pipeline.py`：
  - `build_llm_client` 的 api key 优先级：`api_key_override` > `PAPER_REVIEW_LLM_API_KEY` > `get_secret` 兜底（monkeypatch env 与 `get_secret`，不得触真实凭据管理器）；
  - 已有 `PARATERA_MAAS_URL` 回退测试保持通过。
- 更新/新增 `tests/integration/test_cli_review.py`：
  - `review` 在设置 `PAPER_REVIEW_LLM_BASE_URL/MODEL/REASONING_EFFORT/API_KEY`（monkeypatch）时，传给 `build_llm_client` / `run_review` 的有效配置体现这些值（沿用现有 stub `run_review`/`build_llm_client` 的方式断言参数）；
  - 命令行 `--base-url/--model/--reasoning-effort/--api-key` 优先于同名环境变量；
  - `config test` 在环境变量生效时可成功走到 `LlmClient` 构造/调用（用现有 mock 方式，禁止真实网络）。
- 所有测试离线，不触真实凭据管理器、不真实联网。

## 验收标准

1. `pixi run ruff check .`、`pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过。
3. `git status --short` 仅含 `src/paper_ethical_reviewer/env_overrides.py`、`cli.py`、`pipeline.py`、`docs/guide/usage.md` 与相关测试文件。

## 禁区

- 不改 `docs/design.md`、`docs/adr/`、`docs/tasks/`、`llm/`、`extract/`、`report.py`、`config.py`、`credentials.py`、`events.py`、`discover.py`（如发现缺陷只在报告说明）；不新增依赖；不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**）；临时文件只放 `scratch/`。

## 交付报告格式（≤ 300 字）

完成事项、修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（45 files）、`pytest -q` 368 passed；审阅 `env_overrides.py`、`cli.py`（`review` 在命令行覆盖前先 `apply_env_overrides`，`config test` 同样生效）、`pipeline.py`（api key 顺序：`api_key_override` → `PAPER_REVIEW_LLM_API_KEY` → `get_secret`），与 ADR-0006 决策 4 一致。接受的假设：空白 `--api-key` 视为显式给出并走报错，不回退环境变量。
