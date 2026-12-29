# TASK-001: 项目骨架、pixi 环境、配置、凭据、事件与 config 子命令

- 状态：Accepted
- 依赖：无
- 设计依据：`docs/design.md` §1、§7、§8、§9；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`（Windows，bash shell）

## 目标

建立可运行的 pixi 开发环境与 `src/` 包骨架；实现配置读写、系统凭据访问、NDJSON 事件输出和 `paper-review config` 子命令，并全部通过 ruff 与 pytest 验收。

## 范围（只做这些）

### 1. 工程与环境

- `pyproject.toml`：
  - `[project]`：`name = "paper-ethical-reviewer"`，`version = "0.1.0"`，`requires-python = ">=3.12"`；依赖：`typer`、`httpx`、`pydantic>=2`、`pypdfium2`、`platformdirs`、`keyring`、`tomli-w`。
  - `[project.scripts]`：`paper-review = "paper_ethical_reviewer.cli:main"`。
  - ruff 配置：`line-length = 80`、`target-version = "py312"`、`src = ["src"]`；`[tool.ruff.lint]` select `["E", "F", "W", "I", "N", "D", "UP", "B"]`，`[tool.ruff.lint.pydocstyle] convention = "google"`，`[tool.ruff.lint.isort] known-first-party = ["paper_ethical_reviewer"]`。
  - pytest 配置：`testpaths = ["tests"]`，注册 marker `integration`（说明文字自拟）。
  - dev 依赖：`pytest`、`pytest-cov`、`ruff`（可在 `[dependency-groups]` 与 pixi 配置中同时声明）。
- `pixi.toml`：用本机已装的 pixi（`C:\Users\PC\AppData\Local\pixi\bin\pixi.exe`，0.79.0；若 PATH 中无 `pixi` 可用完整路径）创建开发环境：
  - Python 3.12（conda-forge），通过 `[pypi-dependencies]` 安装本项目（editable）及运行时依赖，dev 特性含 pytest、pytest-cov、ruff。
  - 验收命令 `pixi run ruff ...`、`pixi run pytest ...`、`pixi run paper-review --version` 可用（task 名可按 pixi 习惯映射，但上述 `pixi run <命令>` 必须能跑通）。
  - 生成 `pixi.lock` 一并纳入交付。
- `src/paper_ethical_reviewer/__init__.py`：`__version__ = "0.1.0"`，模块 docstring。

### 2. `config.py` 契约

```python
DEFAULT_CONTEXT_WINDOW = 128000

class ConfigError(ValueError): ...

class LlmConfig(BaseModel):      # 或 dataclass，二选一，保持下述字段名
    base_url: str = ""
    model: str = ""
    reasoning_effort: str = ""   # 空 = 不传
    context_window: int = 128000
    timeout_s: int = 600
    max_retries: int = 3

class OcrConfig(BaseModel):
    mode: Literal["auto", "always", "local"] = "auto"
    cloud_provider: Literal["mineru", "paddleocr"] = "mineru"
    fallback_provider: str = "paddleocr"   # "" 表示禁用降级；允许 "mineru" | "paddleocr" | ""

class PathsConfig(BaseModel):
    output_dir: str = "reports"
    cache_dir: str = ""          # 空 = 默认缓存根目录

class AppConfig(BaseModel):
    llm: LlmConfig
    ocr: OcrConfig
    paths: PathsConfig

def default_config_path() -> Path      # platformdirs.user_config_dir("paper-ethical-reviewer") / "config.toml"
def default_cache_root() -> Path       # platformdirs.user_cache_dir("paper-ethical-reviewer") / "cache"
def effective_cache_root(cfg: AppConfig) -> Path   # cfg.paths.cache_dir 非空则用它，否则 default_cache_root()
def load_config(path: Path | None = None) -> AppConfig
def save_config(cfg: AppConfig, path: Path | None = None) -> Path   # mkdir parents；临时文件 + 原子替换
def set_value(cfg: AppConfig, dotted_key: str, value: str) -> AppConfig   # 返回新配置；原地修改亦可
```

- `load_config`：文件不存在 → 返回全默认值；TOML 解析失败 / 字段类型错误 → `ConfigError`；未知键忽略（向前兼容）；缺省子表按默认值填充。
- `set_value` 可写键（`dotted.key`）：
  - `llm.base_url`、`llm.model`、`llm.reasoning_effort`（str，任意可为空）
  - `llm.context_window`、`llm.timeout_s`、`llm.max_retries`（str 转 int，非正整数报 `ConfigError`）
  - `ocr.mode`（仅 `auto|always|local`）、`ocr.cloud_provider`（仅 `mineru|paddleocr`）、`ocr.fallback_provider`（`""|mineru|paddleocr`）
  - `paths.output_dir`、`paths.cache_dir`（str）
  - 其余键（包括任何 `api_key`）→ `ConfigError`，提示"密钥请用 config set-key"。
- 不把任何密钥字段写进配置文件。

### 3. `credentials.py` 契约

```python
SERVICE_NAME = "paper-ethical-reviewer"
SECRET_ENV_VARS = {
    "llm.api_key": "OPENAI_API_KEY",
    "ocr.mineru.token": "MINERU_API_TOKEN",
    "ocr.paddleocr.api_key": "PADDLEOCR_API_KEY",
}

class CredentialError(RuntimeError): ...

def get_secret(name: str) -> str | None     # 先 keyring，再环境变量；都没有返回 None；name 非法抛 CredentialError
def set_secret(name: str, value: str) -> None   # keyring.set_password(SERVICE_NAME, name, value)；失败包装为 CredentialError
def delete_secret(name: str) -> None
```

- 模块内通过 `keyring.get_password` / `set_password` / `delete_password` 调用，便于测试 monkeypatch。
- 环境变量兜底只在 keyring 无值（或 keyring 抛错？——定义为 keyring 返回 None 时查环境变量；keyring 异常包装为 `CredentialError` 不静默吞掉，测试中 mock）。
- 空字符串视为未配置（返回 None）。

### 4. `events.py` 契约

```python
class EventEmitter:
    """NDJSON 事件输出：每行一个 JSON 对象，UTF-8，立即 flush。"""
    def __init__(self, stream: TextIO | None = None, path: Path | None = None) -> None
    def emit(self, event: str, **fields: Any) -> None   # {"event": event, ...fields}，ensure_ascii=False
    def close(self) -> None

def create_emitter(spec: str | None) -> EventEmitter | None
# None → 返回 None；"-" → stdout；其他 → 视为文件路径（建父目录、UTF-8、写模式）
```

- 事件名不在此处枚举（由调用方传入），本层只负责序列化与输出。
- 测试覆盖：多行可逐行 `json.loads`；中文不被转义；`path` 自动建目录；`create_emitter(None/"-"/路径)`。

### 5. `cli.py` 契约

用 typer 实现：

```
paper-review --version
paper-review config set <dotted.key> <value> [--config PATH]
paper-review config set-key <name> [--stdin]
paper-review config show [--config PATH]
```

- `--version` 输出 `0.1.0`。
- `config set`：调用 `set_value` 后 `save_config`；成功打印已更新的键与配置文件路径；`ConfigError` → stderr 输出原因，退出码 2。
- `config set-key`：`<name>` 仅限 `llm.api_key | ocr.mineru.token | ocr.paddleocr.api_key`；`--stdin` 时从标准输入读一行（仅去掉行尾 `\r\n`，空值报错退出 2）；否则 `typer.prompt(hide_input=True)`；调用 `set_secret`；成功仅打印"已保存 <name>"，**任何路径都不得回显密钥**；`CredentialError` → 退出码 2。
- `config show`：打印 `# config: <路径>`、有效配置 TOML（`tomli_w.dumps`），再打印各凭据状态行 `# secret <name>: 已配置|未配置`（只显示状态，不显示值）；输出中不得出现任何密钥值。
- 提供 `main() -> None` 作为入口（`app()`）；使用 `typer.Exit(code=2)` 表达配置/参数错误。

### 6. 测试（`tests/unit/`）

- `test_config.py`：默认值、缺失文件、TOML 解析错误、save→load 往返、`set_value` 各键与类型转换、非法枚举/非正整数/未知键/api_key 拒绝。
- `test_credentials.py`：keyring 优先、环境变量兜底、空串视为未配置、set/delete 调用参数、非法 name 抛错（全部 monkeypatch `keyring.*`，不得触碰真实凭据管理器）。
- `test_events.py`：见 §4。
- `test_cli_config.py`：用 `typer.testing.CliRunner`，临时 `--config` 路径；覆盖 `--version`、`config set` 成功与失败退出码、`config show` 不回显密钥、`config set-key --stdin`（monkeypatch `set_secret`）。

## 验收标准（组长会独立复跑）

1. `pixi run ruff check .` 退出码 0（零告警）。
2. `pixi run ruff format --check .` 退出码 0。
3. `pixi run pytest -q` 全部通过；测试全程无真实网络、无真实凭据管理器访问。
4. `pixi run paper-review --version` 输出 `0.1.0`。
5. `pixi run paper-review config show --config <临时路径>` 打印默认配置且不含任何密钥值；`config set` / `set-key --stdin` 行为与契约一致（含退出码 2 的错误路径）。
6. `git status --short` 中只有本卡范围内的新增/修改文件（`pixi.toml`、`pixi.lock`、`pyproject.toml`、`src/paper_ethical_reviewer/*`、`tests/unit/test_*.py`，以及因 ruff 格式化需要最小改动的 `tests/README.md`？——不改测试说明文件也可）。

## 禁区

- 不实现 `review`、`extract`、`config test` 子命令；不写 OCR / LLM / report / discover 代码。
- 不修改 `RULES.md`、`AGENTS.md`、`docs/design.md`、`docs/adr/`、`docs/research/`。
- 不新增本卡之外的依赖；不把任何密钥写入文件或日志。
- 不执行 `git commit` / `git push` / 改 git 配置。
- 不向用户或组长提问（**子代理禁止提问**）：遇歧义按本卡约定或最合理默认执行，记入交付报告。
- 临时文件只放 `scratch/`。

## 交付报告格式（回复 ≤ 350 字）

1. 完成事项清单与新增文件路径；
2. 关键命令输出摘要（ruff check / format / pytest 数量 / paper-review --version）；
3. 假设与待决（若有）；
4. 未完成项（应为"无"）。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（13 files）、`pytest -q` 69 passed、`paper-review --version` → 0.1.0、`config show` 冒烟无密钥回显；`config.py` / `credentials.py` / `events.py` / `cli.py` 逐条对照契约通过。组长接受的偏差：构建后端 hatchling；ruff `extend-exclude = ["docs"]`、`ignore = ["D415"]`（中文句号误判）。
