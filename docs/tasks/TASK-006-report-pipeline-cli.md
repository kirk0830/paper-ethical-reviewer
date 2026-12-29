# TASK-006: 报告渲染、pipeline、review/extract/config test 子命令与集成测试

- 状态：Accepted
- 依赖：TASK-002、TASK-003、TASK-004、TASK-005
- 设计依据：`docs/design.md` §5、§6、§7、§8；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

把已有模块接线成完整 CLI：`report.py`（告警结构化写出与 Markdown 渲染）、`pipeline.py`（单篇 / 批量编排、事件、取消、失败隔离）、`cli.py` 新增 `review` / `extract` / `config test` 子命令，补集成测试与 `docs/guide/usage.md`。

## 契约

### 1. `report.py`

```python
SCHEMA_VERSION = "1.0"
def render_markdown(report: Mapping[str, Any]) -> str
def write_report(out_root: Path, paper: PaperSpec, result: ReviewResult,
                 run_meta: Mapping[str, Any], llm_raw: str) -> Path
```

- `report.json` 顶层：`schema_version`、`paper`（`id`、`documents: [{file, role, sha256}]`，`file` 仅文件名）、`verdict`、`issues`（pydantic `model_dump`）、`run`。`run_meta` 由 pipeline 传入：`model`、`reasoning_effort`、`prompt_sha256`、`mode`、`usage: {prompt_tokens, completion_tokens}`、`duration_s`、`extraction: [{file, backend, cache_hit, pages, quality_ok}]`。
- `write_report`：创建 `out_root/<paper_id>/`，写 `report.json`（UTF-8、`ensure_ascii=False`、indent=2）、`report.md`（`render_markdown`）、`llm_raw.txt`（原始模型输出直接写入，可空）；返回该目录 `Path`。
- `render_markdown`：标题含 `paper_id`；风险等级与总结；问题按 `critical → major → minor` 排序逐条列出 category/severity/title/description/evidence(document, location, quote)/rationale/suggestion；无问题写"未发现问题。"；末尾"运行信息"列出模型、reasoning_effort、提示词哈希、模式、token 用量、耗时、各 PDF 抽取后端与缓存命中。

### 2. `pipeline.py`

```python
class RunCancelled(Exception): ...

@dataclass(frozen=True)
class PaperOutcome:
    paper_id: str
    status: str                  # "ok" | "failed"
    report_dir: Path | None
    error: str | None

@dataclass(frozen=True)
class RunSummary:
    outcomes: tuple[PaperOutcome, ...]
    @property def ok_count(self) -> int
    @property def failed_count(self) -> int

def build_llm_client(cfg: AppConfig, *, api_key_override: str | None = None) -> LlmClient
def build_cloud_extractors(cfg: AppConfig) -> dict[str, Extractor]
def review_paper(paper: PaperSpec, *, cfg: AppConfig, prompt: str, output_dir: Path,
                 cache: ExtractCache, llm_client: LlmClient,
                 cloud_extractors: Mapping[str, Extractor],
                 no_cache: bool = False, ocr_mode: str | None = None,
                 emit: EventEmitter | None = None,
                 cancel_event: threading.Event | None = None) -> PaperOutcome
def run_review(paths: Sequence[Path], *, cfg: AppConfig, prompt: str, output_dir: Path,
               cache_root: Path, llm_client: LlmClient | None = None,
               cloud_extractors: Mapping[str, Extractor] | None = None,
               no_cache: bool = False, ocr_mode: str | None = None, batch: bool = False,
               emit: EventEmitter | None = None,
               cancel_event: threading.Event | None = None) -> RunSummary
```

行为：

- `build_llm_client`：`base_url`/`model` 为空或 `get_secret("llm.api_key")` 为 None → `ConfigError`；否则返回 `LlmClient(...)`（带 `reasoning_effort`、`timeout_s`、`max_retries`）。
- `build_cloud_extractors`：按凭据可用性构造 `{"mineru": MinerUApiExtractor(...), "paddleocr": PaddleOcrApiExtractor(...)}`（缺 token 的后端不创建，不报错）。
- `cloud_order`：`[cfg.ocr.cloud_provider]` + （`cfg.ocr.fallback_provider` 非空且不等于主后端时追加）——与 `ocr_mode` 无关（`mode=local` 时服务层不使用）。
- `review_paper` 事件顺序：`paper_started {paper_id, files}` → 每份文档 `extract_started {file, role}` → `extract_finished {file, backend, cache_hit, pages, quality_ok}` → `llm_started {model}` → `llm_finished {mode, calls, prompt_tokens, completion_tokens}` → `report_written {paper_id, report_dir}` → `paper_finished {paper_id, status: "ok"}`。
  - 抽取用 `extract_pdf(doc.path, doc.sha256, mode=ocr_mode or cfg.ocr.mode, cache=cache, local=LocalTextExtractor(), cloud_extractors=cloud_extractors, cloud_order=cloud_order, no_cache=no_cache)`。
  - LLM 文档列表：`PaperDocument(role=doc.role, filename=doc.path.name, markdown=result.markdown)`；`ReviewEngine(llm_client, context_window=cfg.llm.context_window)`；`llm_raw = "\n\n".join(meta.raw_outputs)`。
  - 每次阶段之间检查 `cancel_event`（若已置位抛 `RunCancelled`）。
  - 本函数不吞异常（由 `run_review` 捕获记录）。
- `run_review`：
  - `emit run_started {count, papers: [...]}`（先 `discover_papers(paths, batch=batch)`，`DiscoverError` 直接抛给上层）。
  - 串行逐篇；单篇抛出的非 `RunCancelled` 异常 → 记录 `PaperOutcome(paper_id, "failed", None, str(exc))`，`emit paper_failed {paper_id, error}`，继续下一篇；`RunCancelled` 向上抛出前 `emit run_finished {ok, failed, cancelled: True}`。
  - 正常结束 `emit run_finished {ok, failed, cancelled: False}`，返回 `RunSummary`。
  - 输出目录：`output_dir` 为传入的报告根目录；缓存用 `ExtractCache(cache_root)`。
  - `llm_client` / `cloud_extractors` 为 None 时临时构建；传入则直接使用（供测试注入）。
- `ocr_mode` 为 None 时用 `cfg.ocr.mode`。

### 3. `cli.py` 新增命令

```
paper-review review <paths...> [--out DIR] [--prompt-file F | --prompt TEXT]
                    [--ocr auto|always|local] [--no-cache] [--batch]
                    [--config F] [--events -|FILE]
                    [--base-url URL] [--api-key KEY] [--model M] [--reasoning-effort E]
paper-review extract <pdf> [--ocr auto|always|local] [--out FILE] [--no-cache] [--config F]
paper-review config test [--config F]
```

- `review`：
  - 读配置（`--config`）；命令行的 `--base-url/--model/--reasoning-effort` 只覆盖内存配置，`--api-key` 经 `api_key_override` 传给 `build_llm_client`，**不落盘**；`--ocr` 覆盖内存 `cfg.ocr.mode`。
  - `--prompt-file` 与 `--prompt` 同时出现 → stderr 报错退出 2；`load_prompt` 的 `PromptError` → 退出 2；`ConfigError`/`DiscoverError` → 退出 2。
  - `--out` 缺省 `Path(cfg.paths.output_dir)`；缓存根 `effective_cache_root(cfg)`。
  - `--events -`：stdout 强制 UTF-8，NDJSON 事件写 stdout，人类日志写 stderr；`--events FILE` 写文件，人类日志写 stdout；无 `--events` 人类日志写 stdout。人类输出：每篇状态与报告目录、成功/失败计数。
  - 取消：`--events -` 时启动 daemon 线程逐行读 stdin，遇到 JSON `{"cmd":"cancel"}` 置 `cancel_event`；`RunCancelled` → 退出码 130。其余线程安全退出即可。
  - 退出码：全部成功 0；存在失败篇 1；参数/配置/凭据/发现/提示词错误 2。
- `extract`：读配置；参数必须存在且为 `.pdf`（否则退出 2）；构建 cloud extractors、`LocalTextExtractor`、`ExtractCache(effective_cache_root(cfg))`；调用 `extract_pdf`；写 markdown 到 `--out`（缺省 `reports/extract/<pdf-stem>.md`）；打印 backend、pages、cache_hit、quality_ok、输出路径；成功 0；配置错误 2；抽取失败 1。
- `config test`：读配置；缺 `base_url`/`model` 或 LLM key → 退出 2；构建 `LlmClient` 发一次最小 chat（`response_format_json=False`，极短消息）；成功打印模型与 usage 退出 0；`LlmError` → stderr 说明，退出 1。
- 保持既有 `config set / set-key / show` 与 `--version` 行为不变。

### 4. 测试

- `tests/unit/test_report.py`：`write_report` 产出三文件且 JSON 字段完整（documents 仅文件名、issues 顺序、run 字段）；无问题渲染"未发现问题。"；严重度排序；Markdown 含证据引用与运行信息。
- `tests/integration/test_pipeline.py`（自造 PDF + `LlmClient(..., transport=MockTransport 返回合法 JSON)`）：
  - 单篇成功：报告三文件存在、`report.json` 字段正确、`extract_finished.cache_hit=False`；再跑一次 `cache_hit=True` 且不再本地重抽（缓存生效）；
  - 事件序列包含规定事件且可逐行 `json.loads`；
  - 批处理中一篇 PDF 损坏 / LLM 报错 → 该篇 failed、其余 ok、`RunSummary` 计数正确、无异常外泄；
  - 预设 `cancel_event` → 抛 `RunCancelled`；
  - `run_review` 对 `--ocr` 覆盖与 `no_cache` 的传递生效（可用假 extractor 注入验证）。
- `tests/integration/test_cli_review.py`（`typer.testing.CliRunner` + monkeypatch 边界，避免真实网络）：
  - `review --help` 退出 0 且列出全部选项；
  - 缺 LLM key → 退出 2；`--prompt` 与 `--prompt-file` 同时给 → 退出 2；
  - 用 stub 替换 `cli.run_review` 验证参数转发（paths、batch、ocr、out、no_cache、prompt）与退出码 0 / 1；
  - `--events -` 时 stdout 只有 NDJSON 事件、人类日志在 stderr；
  - `config test` 无 key → 退出 2。
- 测试不得真实联网；需要时 monkeypatch 模块内函数或注入 `MockTransport`。

### 5. 文档

- 新增 `docs/guide/usage.md`（中文）：环境安装（pixi）、`config` 配置与密钥设置、凭据管理器/环境变量说明、`review` / `extract` / `config test` 用法与示例、`--batch` 与输入分组、`--events` 事件列表与退出码、报告文件说明、缓存位置与 `--no-cache`。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过（含既有测试）；测试过程无真实网络请求。
3. `pixi run paper-review --help`、`pixi run paper-review review --help` 正常输出；无 key 时 `pixi run paper-review config test` 退出码 2。
4. `git status --short` 仅含 `report.py`、`pipeline.py`、`cli.py`、`docs/guide/usage.md` 及新增测试文件。

## 禁区

- 不改 `docs/design.md`、`RULES.md`、`docs/adr/`、`docs/tasks/`、`docs/research/`；不改 `extract/`、`llm/`、`discover.py`、`config.py`、`credentials.py`、`events.py` 的既有契约（若发现上游缺陷，在报告中列出，不擅自改动）。
- 不新增依赖；不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**），歧义按本卡默认执行并写入报告；临时文件只放 `scratch/`。

## 交付报告格式（≤ 350 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（43 files）、`pytest -q` 320 passed；`paper-review --help` / `review --help` 正常；无 key 时 `config test --config <空>` 退出码 2；用自造 PDF 冒烟 `extract`（退出 0，输出页码锚点 Markdown，缓存目录可配置）；审阅 `report.py` / `pipeline.py` / `cli.py` 符合契约。接受的假设：report.json 的 issues 同时按严重度排序；`extract` 默认输出 `reports/extract/<stem>.md`；`RunCancelled` 名称保留（`noqa: N818`）。
