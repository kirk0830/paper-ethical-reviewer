# TASK-004: LLM 层（schema、提示词、客户端、单次 / 分段审查）

- 状态：Accepted
- 依赖：TASK-001（包骨架、pydantic、httpx 已装）
- 设计依据：`docs/design.md` §5、§6；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现 `llm/` 子包的四个模块与默认占位提示词：固定输出结构（`schema.py`）、提示词注入（`prompt.py`）、OpenAI 兼容客户端（`client.py`）、单次 / map-reduce 审查编排（`review.py`），全部用 `httpx.MockTransport` 做离线单元测试。

## 文件

```
src/paper_ethical_reviewer/llm/__init__.py
src/paper_ethical_reviewer/llm/schema.py
src/paper_ethical_reviewer/llm/prompt.py
src/paper_ethical_reviewer/llm/client.py
src/paper_ethical_reviewer/llm/review.py
src/paper_ethical_reviewer/defaults/default_prompt.md
tests/unit/test_llm_schema.py  test_llm_prompt.py  test_llm_client.py  test_llm_review.py
```

## 契约

### 1. `schema.py`（pydantic v2）

```python
RiskLevel = Literal["high", "medium", "low", "none"]
Severity = Literal["critical", "major", "minor"]

class Evidence(BaseModel):
    document: str      # 文件名，如 "main.pdf"
    location: str      # 页码/章节/图表号，如 "p.5 Fig.3"
    quote: str         # 原文逐字片段

class Issue(BaseModel):
    category: str
    severity: Severity
    title: str
    description: str
    evidence: list[Evidence] = Field(default_factory=list)
    rationale: str = ""
    suggestion: str = ""

class Verdict(BaseModel):
    risk_level: RiskLevel
    summary: str

class ReviewResult(BaseModel):
    verdict: Verdict
    issues: list[Issue] = Field(default_factory=list)
```

- `category / severity / title / description / verdict.summary / verdict.risk_level` 去空白后不得为空；`Evidence` 三个字段同样非空；不满足抛 pydantic `ValidationError`。

### 2. `prompt.py`

```python
class PromptError(ValueError): ...

DEFAULT_PROMPT_PATH = Path(__file__).resolve().parent.parent / "defaults" / "default_prompt.md"
SYSTEM_PROMPT: str        # 固定结构约束（常量，见下）

@dataclass(frozen=True)
class PaperDocument:
    role: str          # "main" | "si"
    filename: str      # 仅文件名
    markdown: str      # 含 <!-- page: N --> 锚点

def load_prompt(*, prompt_text: str | None = None, prompt_file: Path | None = None) -> str
def prompt_sha256(prompt: str) -> str          # sha256(UTF-8) hex
def build_messages(prompt: str, documents: Sequence[PaperDocument]) -> list[dict[str, str]]
```

- `load_prompt`：`prompt_text` 与 `prompt_file` 同时给出 → `PromptError`；都不给 → 读默认文件；结果为空/纯空白 → `PromptError`；文件不存在 → `PromptError`。文件按 UTF-8 读。
- `SYSTEM_PROMPT`（中文，常量）要点：你是学术论文伦理审查助手；只输出**一个 JSON 对象**，不得输出 JSON 以外的文字或代码块围栏；结构严格为
  `{"verdict": {"risk_level": "high|medium|low|none", "summary": "总体结论（中文）"}, "issues": [{"category": "", "severity": "critical|major|minor", "title": "", "description": "", "evidence": [{"document": "", "location": "", "quote": ""}], "rationale": "", "suggestion": ""}]}`；
  无问题则 `issues` 为空数组；`evidence.quote` 必须逐字摘自给定论文文本，`location` 写文档名与页码/章节/图表号，不得编造；审查标准以用户消息中的"审查标准"为准。
- `build_messages` 返回 `[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": <拼接文本>}]`；user 内容格式：
  ```
  ## 审查标准
  {prompt}

  ## 论文文本
  <<<DOC role=main file=main.pdf>>>
  {markdown}
  <<<END DOC>>>
  ```
  （每个文档一段，按传入顺序）。
- `default_prompt.md`：占位默认审查标准（中文），明确标注"占位默认提示词，正式提示词待替换"；内容给出通用学术伦理审查维度候选（数据与图像真实性、引用与归属、署名与贡献、重复/拆分发表、利益冲突与声明、生成式 AI 使用等）。

### 3. `client.py`

```python
class LlmError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None): ...

@dataclass(frozen=True)
class LlmUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

@dataclass(frozen=True)
class LlmResponse:
    content: str
    usage: LlmUsage
    model: str | None = None

class LlmClient:
    def __init__(self, base_url: str, api_key: str, model: str, *,
                 reasoning_effort: str = "", timeout_s: float = 600.0,
                 max_retries: int = 3, transport: httpx.BaseTransport | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None
    def chat(self, messages: Sequence[Mapping[str, str]], *,
             response_format_json: bool = True) -> LlmResponse
```

- 构造时 `base_url / api_key / model` 任一为空 → `ValueError`。
- 请求 URL = `base_url.rstrip("/") + "/chat/completions"`；Headers：`Authorization: Bearer <api_key>`、`Content-Type: application/json`。
- Body：`model`、`messages`；`reasoning_effort` 非空才传；`response_format_json=True` 时传 `{"type": "json_object"}`；**默认不传 `temperature`**。
- JSON 模式降级：若带 `response_format` 的请求收到 400 或 422，则记住降级并在本次客户端生命周期内不再传该字段，立即用无 `response_format` 重发一次。
- 重试：仅对 `httpx.TimeoutException`、`httpx.TransportError`、HTTP 429、HTTP 5xx 重试；最多 `max_retries` 次重试（即最多 `1 + max_retries` 次尝试）；退避 `min(2**attempt, 30)` 秒（attempt 从 0 起），通过注入的 `sleep` 等待。其他 4xx（401/403/404 等）立即失败。
- 失败一律抛 `LlmError`（带 `status_code` 若有）；错误消息含简短响应体摘要，**绝不包含 api_key**。
- 成功解析：`choices[0].message.content` 必须为非空字符串；`usage.prompt_tokens / completion_tokens` 缺省为 0；`model` 取响应 `model` 否则 `None`；响应非 JSON 或缺字段 → `LlmError`。

### 4. `review.py`

```python
class ReviewParseError(RuntimeError): ...

@dataclass(frozen=True)
class ReviewMeta:
    mode: str                      # "single" | "map-reduce"
    calls: int                     # 总 LLM 调用次数（含修复与合并）
    usage: LlmUsage                # 所有调用之和
    repair_retries: int            # 解析失败后修复重试次数
    raw_outputs: tuple[str, ...] = ()   # 每次调用模型返回的原始 content，按调用顺序
    warnings: tuple[str, ...] = ()

def estimate_tokens(text: str) -> int    # 启发式：ASCII 字符 0.25 token，非 ASCII 字符 1 token，总和向上取整
def parse_review_json(content: str) -> ReviewResult
class ReviewEngine:
    def __init__(self, client: LlmClient, *, context_window: int = 128000,
                 output_reserve_tokens: int = 4000) -> None
    def review(self, prompt: str, documents: Sequence[PaperDocument]) -> tuple[ReviewResult, ReviewMeta]
```

- `parse_review_json`：去首尾空白；若整体被 ```` ```json ```` / ```` ``` ```` 围栏包裹则剥掉；直接 `json.loads` 失败则取第一个 `{` 到最后一个 `}` 再试；`ReviewResult.model_validate`；失败抛 `ReviewParseError`。
- **单次模式**：`estimate(system) + estimate(prompt) + Σ estimate(doc.markdown) + output_reserve_tokens <= context_window` 时走单次：`build_messages` → `client.chat` → `parse_review_json`。解析失败：追加 `{"role": "assistant", "content": <原始返回>}` 与一条 `{"role": "user", "content": "上面的输出无法解析为合法 JSON（原因：…）。请只输出符合要求的 JSON 对象。"}` 再调一次（`repair_retries=1`）；仍失败抛 `ReviewParseError`。
- **map-reduce 模式**：否则按文档/章节切块。切分优先级：先按行内 Markdown 标题行（`#` 开头）与页码锚点（`<!-- page:` 开头）边界；超长章节再按行累积、仍超长按字符切分并带**重叠**（重叠 200 字符）；保证原文每个页码锚点至少出现在一个块中；块预算 = `context_window - output_reserve_tokens - estimate(SYSTEM_PROMPT) - estimate(prompt) - 256`，若预算过小（< 512 token）抛 `ValueError`。每块作为一个 `PaperDocument`（保持原 role/filename）用同一提示词走单次流程（含一次修复重试），得到部分 `ReviewResult` 列表。
  - 合并：以 `MERGE_SYSTEM_PROMPT`（常量，要求：只合并去重、保留最严重等级、不得新增问题、不得丢弃有效问题、重算 summary，输出同一 JSON 结构）调用一次 `client.chat`，user 内容为各部分结果 JSON 数组。合并解析失败时走**确定性兜底合并**：按顺序拼接 `issues`，去重键 `(category.strip().lower(), title.strip().lower(), 首条 evidence.quote[:80].strip().lower())`；`risk_level` 取各部分最高（顺序 `none < low < medium < high`）；`summary` 为非空部分摘要以 `；` 连接（截断 1000 字）；`warnings` 追加说明。
- `ReviewMeta.raw_outputs` 按调用顺序保存所有原始 `content`；`usage` 累加；`calls` 计数；`mode` 记录实际模式。

## 测试（`tests/unit/`）

- `test_llm_schema.py`：合法 JSON 校验通过；非法 `risk_level`/`severity`、空必填字段拒绝；`issues` 缺省为空列表。
- `test_llm_prompt.py`：默认提示词加载；`--prompt` 文本、`--prompt-file` 文件覆盖；同时给出/空文本/缺文件抛 `PromptError`；`build_messages` 结构与 `<<<DOC role=... file=...>>>` 分隔符、顺序；`prompt_sha256` 稳定。
- `test_llm_client.py`（`httpx.MockTransport` + 记录型 `sleep`）：成功解析 content/usage/model；`reasoning_effort` 有值时出现在 body、空值不出现；无 `temperature`；`response_format` 400 后降级重发成功且后续调用不再带该字段；429→成功（记录退避秒数，不真实 sleep）；5xx 重试耗尽抛 `LlmError`；401 立即失败且消息不含 key；畸形 JSON / 缺 choices 抛 `LlmError`；`base_url` 带尾斜杠与不带均可。
- `test_llm_review.py`：单次成功（含围栏 JSON）；单次解析失败→修复成功（`repair_retries==1`、`raw_outputs` 长度 2）；修复仍失败抛 `ReviewParseError`；小 `context_window` 强制 map-reduce（多块→合并成功，`mode=="map-reduce"`、calls 计数与 usage 累加、`raw_outputs` 全保留）；合并解析失败→确定性兜底（去重生效、risk_level 取最高）；切块后所有页码锚点均被覆盖；`estimate_tokens` 基本性质；预算过小抛 `ValueError`。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过；无真实网络请求。
3. `git status --short` 仅含本卡文件（`llm/`、`defaults/default_prompt.md`、对应测试）。

## 禁区

- 不改 `cli.py`、`pipeline.py`、`report.py`、`extract/`、文档；不新增第三方依赖（`pyproject.toml` 已含 httpx/pydantic）。
- 不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**），歧义按本卡默认执行并写入报告；临时文件只放 `scratch/`。

## 交付报告格式（≤ 300 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（32 files）、`pytest -q` 247 passed；审阅 `schema.py` / `prompt.py` / `client.py` / `review.py`：固定 JSON 约束、证据规则、JSON 模式降级、退避重试、key 脱敏、修复重试、map-reduce 切块与确定性兜底均符合契约。接受的假设：`load_prompt` 返回去首尾空白文本；相邻小节预算允许时合并为同块；`raw_outputs` 记录全部原始返回。
