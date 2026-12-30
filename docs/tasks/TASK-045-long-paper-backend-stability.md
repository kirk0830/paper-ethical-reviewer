# TASK-045: 长论文后端稳定性（批次恢复链 + partialjson 抢救 + 批次检查点 + 部分交付 + `--cert`/`--cache-dir`）

- 状态：Accepted
- 依赖：TASK-043、TASK-044（均已 Accepted）
- 设计依据：**`docs/adr/0016-long-paper-stability-partial-json-progress-cache.md` §1–§6、§10（必读，接口契约以该 ADR 为准）**，`docs/design.md` §5/§7/§8
- 工作目录：`E:\paper-ethical-reviewer`
- 环境：统一 `pixi run ...`（或 `.pixi/envs/default/` 下可执行文件）；ruff ≤80 列、Google docstring（含 `Args:`/`Returns:`/`Raises:`，公共类/函数必写 docstring，ruff `D` 规则开启）、全量类型标注。

## 目标

彻底修复长论文两类稳定性故障：① map-reduce 中途某批报错导致整篇丢弃、前面成功批次全部白跑；② 推理 token 耗尽/输出截断产生不完整 JSON，严格 `json.loads` 失败后带图重发仍失败。同时落地：partialjson 逐条抢救、断点续跑批次检查点、部分报告交付并标记失败、批次级进度事件、显式缓存目录（`--cache-dir`/`PAPER_REVIEW_CACHE`）以及 `--cert` 证书注入。

## 允许改动范围

- 依赖与打包配置：`pyproject.toml`、`pixi.toml`、`pixi.lock`（运行 `pixi install` 生成）、`scripts/paper-review.spec`。
- Python 源码：`src/paper_ethical_reviewer/llm/{client.py,review.py,schema.py,prompt.py}`（按需要最小改）、`config.py`、`env_overrides.py`、`pipeline.py`、`cli.py`、`report.py`（含 Markdown 渲染所在文件，先读 `report.py` 确认渲染位置）。
- 测试：`tests/` 下新增/修改对应单元与集成测试（全部 mock，**禁止真实调用任何 LLM/OCR API**）。
- **禁止改动**：`desktop/`、`docs/`（组长维护）、`src/paper_ethical_reviewer/defaults/default_prompt.md` 语义主体（如需仅在必要时不动它，本卡不改默认审查判据）、`forensics/` 算法（如 `ForensicsCache` 构造已接受 `cache_root` 则沿用）。

## 接口与行为契约（按 ADR-0016 逐条实现）

### 1. `partialjson` 依赖

- `pyproject.toml` `[project].dependencies` 增加 `"partialjson>=1.2,<2"`；`pixi.toml` `[pypi-dependencies]` 增加 `partialjson = ">=1.2,<2"`（运行 `pixi install` 确保 `.pixi` 环境装好并更新 `pixi.lock`）。
- 导入：`from partialjson import JSONParser`；实例化 `JSONParser(strict=False)`。调用前先做剥离围栏 + 首个 `{` 起截取（复用现有逻辑），并 `try/except Exception` 兜住 partialjson 内部抛出的任何异常。
- `scripts/paper-review.spec` 的 `hiddenimports` 列表追加 `"partialjson"`（保留原有 keyring 项，文件编码保持原状）。

### 2. 解析三级策略与嵌套上移

在 `llm/review.py` 中实现清晰分离的内部函数（例如 `_try_clean_parse`、`_try_nested_normalize`、`salvage_review_json`，命名自定但需在交付报告列明）：

- **干净解析（非抢救）**：
  1. 现有 `parse_review_json`（严格 `json.loads` + `ReviewResult.model_validate`）。
  2. 失败时尝试 `_normalize_nested_batch_result`：现有“顶层只有 `verdict`”无损上移规则保留；额外支持顶层键集合 `K ⊆ {"verdict","issues","limitations"}`，若 `verdict` 为 dict 且含 `issues` 和 `limitations`，把缺失字段从 `verdict` 内上移至顶层，使顶层严格为 `verdict`（仅 `risk_level`、`summary`）、`issues`、`limitations` 后再次 `parse_review_json`；只要仍有歧义或多余字段，返回 None 不强转。干净解析成功**不要求** `finish_reason=="stop"`？**注意**：若 `finish_reason == "length"`，即使 JSON 恰好多亏被闭合解析成功，也视为疑似截断——仍按截断路径处理（走加大预算重发以获取完整结论，或若重发失败才接受该可解析结果）。为简单且确定：把 `finish_reason == "length"` 纳入触发加大预算重发的条件；重发后若 `finish_reason` 仍为 `length` 但 JSON 严格解析通过，则接受并追加 limitation “输出曾因长度限制截断，经扩大预算后结构完整闭合”。
- **抢救函数 `salvage_review_json(content: str) -> tuple[ReviewResult, int] | None`**（返回 `(结果, 丢弃 issue 条数)`，完全救不出返回 None）：
  - 用 `JSONParser(strict=False)` 得到 dict；非 dict 返回 None。
  - `issues` 原始列表（若嵌套在 `verdict` 内也可识别）：逐条 `Issue.model_validate` 收集合法条目 `valid_issues`，统计丢弃条数 `discarded`（原始列表长度 - 合法条数；若原始 `issues` 缺失则 `discarded=0`）。对 `extra="forbid"` 模型：若 partialjson 补全的对象因末尾多闭合字段导致 `extra` 校验失败但核心字段完好，可仅尝试提取白名单键（`category/severity/evidence_grade/title/description/evidence/rationale/suggestion`）再校验一次（不可篡改合法字段值）。
  - 若补全前原文包含 `"issues"` 后紧跟 `[` 且其后有 `{` 的非空问题对象迹象（正则粗判即可），但 `valid_issues` 为空且 `discarded > 0` → 判抢救失败返回 None（防把截断误当“0 问题”）。
  - `verdict`：尝试 `Verdict.model_validate`（若补全的 `summary` 非空则用之）；失败则按 `valid_issues` 最高严重度合成（`critical→high`、`major→medium`、`minor→low`、空→`low`），summary 固定写 `"模型输出未完整生成，以下为截断抢救保留的问题条目。"`。
  - `limitations`：过滤非空字符串去重；追加固定说明 `f"模型输出未完整闭合，已启用容错抢救：保留 {len(valid_issues)} 条完整问题、丢弃 {discarded} 条残缺/未写完条目，存在漏报风险。"`。
  - 组装 `ReviewResult` 并通过 `model_validate` 返回。

### 3. 错误分类收紧（`pipeline.py`）

- `is_vision_rejection(error)`：413 仍 True；400 改为要求 `str(error)` 含图像关键词（`image`/`vision`/`multimodal`/`图像`/`视觉`/`图片`）**且不含**上下文超长词（`context length`/`context window`/`maximum context`/`context_length`/`too many tokens`/`input too long`/`上下文`/`token limit`）且**不含** `response_format`；415/422 维持原有双条件且同样排除上下文超长词。
- 新增 `is_context_limit_error(error: Exception) -> bool`：HTTP 4xx（400/413/422 等）或 LlmError 消息含上下文/输入 token 上限特征（`context length`、`context window`、`maximum context`、`context_length_exceeded`、`max context`、`too many tokens`、`reduce the length`、`token limit`、`maximum context length` 等）时 True（优先于拒图判定，拒图函数本身已排除上下文词）。

### 4. 批次恢复链与部分交付（`llm/review.py` + `llm/client.py`）

- `LlmClient.chat` 检查：当外部显式传 `max_tokens` 且返回非空 `finish_reason="length"` 时，客户端原有的 `LlmLengthExhaustedError` 分支（仅 content 空触发）不要再自动把 `max_tokens` 翻倍成意外大数重试；保留 ADR-0015 原本行为（默认 `max_tokens=None` 空正文 length 重试一次到 ≥6000），同时保证引擎层能看到非空 `content` 的 `finish_reason`（`LlmResponse.finish_reason` 已存在）。引擎层每次 `client.chat(messages, max_tokens=...)` 调用后用返回的 `response.finish_reason` 自行决策。
- `ReviewEngine.review` 保持现有签名，扩展返回的 `ReviewMeta` 字段（带默认值以免破坏现有构造测试）：
  - `partial: bool = False`
  - `planned_batches: int = 0`
  - `completed_batches: int = 0`
  - `cache_hits: int = 0`
  - `cached_tokens: int = 0`
  - `salvaged_batches: int = 0`
  - `failed_batches: tuple[dict[str, object], ...] = ()`（元素含 `index`/`document`/`pages`/`reason`）
  - 可选新增构造参数：`checkpoint_dir: Path | None = None`、`no_cache: bool = False`、`on_event: Callable[[str, dict[str, Any]], None] | None = None`（由 `pipeline.review_paper` 传入：检查点目录取 `effective_cache_root(cfg) / "review_batches"`，`on_event` 调 `_emit(emit, event_name, **fields)`；测试和探针脚本可直接构造 `ReviewEngine` 注入回调与临时目录）。
- **顶层批恢复算法**（map-reduce 每个顶层 chunk `index`（1-based）/`total=n`）：
  - 先查检查点（未 `no_cache` 且 `checkpoint_dir` 存在）：命中则恢复 `ReviewResult`，记录 `usage`/`cached_tokens` 与 `raw_outputs`（计入 `meta.raw_outputs` 使 `llm_raw.txt` 完整），发 `batch_started(cached_hint=true)` 与 `batch_finished(status="cached")`，不调用 LLM。
  - 未命中则发 `batch_started`。对该顶层批执行内部递归函数 `run_unit(doc_chunk, depth)`：
    1. 调用 1：`client.chat(build_messages(prompt, [doc_chunk], batch_context=batch_context))`（batch_context 为该顶层批的 scope 上下文；对二分产生的子块可复用同一顶层 batch_context，页码信息仍由文本页锚点准确表达）。
       - 若返回 `finish_reason == "length"` 或干净解析失败 → 走 2（加大预算重发）。若是 `LlmError` 且 `is_context_limit_error` → 跳到 3（二分）。其他 `LlmError` → 返回 `(None, [])`（本子单元彻底失败）。
    2. 加大预算重发（**仅 1 次**）：发 `batch_progress(phase="retry", detail=...)`，`client.chat(original_messages, max_tokens=16000)`（原始 messages，不附带坏 assistant 输出）。若返回非空 `finish_reason != "length"` 且干净解析成功 → 成功；若 `finish_reason == "length"` 但严格解析通过 → 成功（记一条限制说明）。否则：
       - 若干净解析失败原因**不是截断**（例如 `finish_reason` 为 `stop`/None，纯粹结构漂移）→ **不盲目二分整篇页码**，可先尝试 `salvage_review_json`（见第 4 步）或一次轻量修复？**按用户裁定严格执行“加大预算重发→降批二分→抢救”**：重发仍无法干净解析即进入 3 二分；纯结构错误二分后文本变短通常亦缓解。
    3. 降批二分：将当前单元按页锚点 `_split_pages` 对半拆为两个子单元（保持页内文本完整）；若无可分多页（单页或文本无页锚点）且 `estimate_tokens(markdown)` > 2048，按行/字符预算减半（用 `_chunk_markdown(text, max(1024, budget//2))` 取前 2 块或等分 2 段）；已处于最小单元（单页且文本 ≤2048 token，或 depth ≥ 6 层）→ 进入第 4 步抢救。发 `batch_progress(phase="split", detail="…二分降批…", sub_index=k, sub_total=m)`，对每个子单元依次执行 1→（必要时）2→（必要时递归 3），收集每个子单元的 `(result_or_none, raw_outputs_of_attempts)`。用 `deterministic_merge(valid_sub_results)` 在本地合并成功子单元（不调 LLM merge）。若全部子单元都失败（`valid_sub_results` 为空）→ 进入第 4 步用最后一次失败响应内容尝试抢救；若部分子单元成功 → 直接返回合并结果并标记本单元有子单元丢失（**不写顶层批检查点**，由调用方按“有丢失”处理）。
    4. 抢救：对失败响应 `content` 调 `salvage_review_json`，成功发 `batch_progress(phase="salvage", detail="...")` 并返回 `(salvaged_result, "salvaged")`（不写检查点），失败返回 None。
  - 顶层批汇总：若至少拿到 1 个非 None 子结果 → 计入 `partials`、增加 `completed_batches`、加入对应 `raw_outputs`；若该顶层批最终整体无丢失且未含 salvage → 原子写检查点；若顶层批整体含 salvage 但在其他部分完整，仍计入 `partials`（状态按 `salvaged`），发 `batch_finished(status="salvaged")` 并 `salvaged_batches += 1`；若含 salvage 或子单元丢失则不写检查点。若顶层批完全无结果 → 记入 `failed_batches`（页集、脱敏原因 ≤200 字），发 `batch_finished(status="failed")`，继续下一顶层批（不抛异常中断）。
  - **取消支持**：引擎层不吞 `RunCancelled`（若 `on_event` 或外部传入 `cancel_event`/`should_stop` 回调触发取消，应立即向上抛；建议给 `ReviewEngine` 加可选 `should_cancel: Callable[[], bool] | None`，每个顶层批/子单元开始前检查，为 True 时抛出 `RunCancelled` 或既有约定取消异常由 pipeline 处理，确保已落盘检查点不丢）。
  - **single 模式**：`fits_single` 且图数不超限时，同样执行“首次 → 若截断/解析失败加大预算重发 1 次 → 抢救（salvage 成功则 `partial=True`？single 模式无页缺失，salvage 时在 limitations 已有抢救说明，并把 `run.partial` 设为 False 但 `salvaged_batches`/`salvaged` 记录 true；若重发与抢救都失败再退回原有 1 次修复提示重试或直接抛 `ReviewParseError` 记该篇失败）”。single 模式发 `llm_plan(mode="single", batches=0)`，不发 batch 事件（或发 1 批保持统一——**契约：single 发 `llm_plan(batches=0)`，随后照旧 `llm_finished`，不发 `batch_*`/`merge_*`**，前端 single 分支不变）。
  - `ReviewEngine` 发事件时序：切批完成后立即发 `llm_plan(mode, batches=n)`；全部顶层批循环结束后，若 `partials` 非空发 `merge_started(total=n, succeeded=len(partials), failed=len(failed_batches))` → `_merge` → `merge_finished(fallback=...)`。
  - 若 map-reduce 全部顶层批均失败（`partials` 为空）：抛出专用异常 `AllBatchesFailedError(ReviewParseError)`（或 `ReviewError` 子类），并携带累计的 `raw_outputs`（属性 `raw_outputs`）、`usage`、`failed_batches` 与运行秒数，供 `pipeline.review_paper` 捕获后把 `llm_raw` 落盘。

### 5. `_merge` 容错

- payload 改为 `json.dumps(..., ensure_ascii=False, separators=(",", ":"))`。
- 若估算 user_content token > `max(2000, context_window - output_reserve_tokens) * 0.6`：不调 LLM，直接 `deterministic_merge(partials)`，追加 limitation `"合并输入超出预算，已采用确定性规则合并（未做 LLM 语义去重）"`，`merge_finished(fallback=true)`。
- 正常调 LLM merge（`max_tokens=16000` 可选传以给足推理+输出空间）：遇 `LlmError` 或干净解析失败（先尝试一次 `salvage_review_json` 且救出的结果须比 `deterministic_merge` 不丢合法 issue 才用，否则回退 `deterministic_merge`）→ 回退 `deterministic_merge` 并写告警到 `limitations` 与 `ReviewMeta.warnings`。`deterministic_merge` 中对含抢救来源的 limitation 条目（以 `"模型输出未完整闭合"` 开头）必须保留去重并集，不得漏掉。

### 6. 批次检查点实现细节

- key = sha256(规范化 JSON dump `sort_keys=True`)，输入字段：`version=1`、`filename`、`role`、本块文本 `markdown` 的 sha256（直接哈希本批实际送入的 markdown 最稳，自动覆盖页集与切分）、本块图像 `(page_no, sha256(png_bytes) 或 page_no 列表 + dpi)`、`dpi`、`vision_enabled`（bool，由图像是否存在体现）、`model`（从 `client._model` 或提供属性读取——给 `LlmClient` 加只读 property `model`）、`reasoning_effort`（加只读 property `reasoning_effort`）、`prompt_sha256(prompt)`、`SYSTEM_PROMPT` sha256、`batch_context` sha256（含全局上下文文本）。**不得把 api_key 放入 key 或文件**。
- 文件路径：`<checkpoint_dir>/<key>.json`。读取时校验 JSON 结构与 `ReviewResult.model_validate`，坏文件忽略并按 miss 处理（不崩溃）。命中时用 `os.utime(path, None)` 刷新 mtime 实现 LRU。写入用同目录 `.tmp` 临时文件 + `os.replace`。
- LRU 清理：每次成功写入后检查 `review_batches` 目录总大小，若 > `200 * 1024 * 1024`（常量 `MAX_CHECKPOINT_BYTES`），按 mtime 升序删除 `.json` 文件直到 ≤ 上限（保留正在写入的文件不会冲突）。
- `--no-cache` 时既不读也不写检查点。

### 7. `pipeline.py` 部分交付与 `llm_raw.txt` 兜底

- `PaperOutcome` 保持字段不变（`report_dir: Path | None` 在 `status=="failed"` 但生成了部分报告时填该报告目录；`error` 写明未覆盖批摘要）。
- `review_paper` 调 `engine.review` 时传入 `checkpoint_dir`、`no_cache`、`on_event`、`should_cancel`（检查 `cancel_event.is_set()` 后抛 `RunCancelled`）。视觉拒图回退纯文本逻辑保留（用收紧后的 `is_vision_rejection`），回退重跑前已完成批次若因 key 不同自然重算。
- 捕获 `AllBatchesFailedError`：用 `review_result = None` 分支——把 `exc.raw_outputs` 写入 `output_dir / paper.paper_id / "llm_raw.txt"`（确认目录存在、UTF-8 编码；复用 `report.py` 常量或安全写文件，不写 report.json/report.md，同时清理可能残留的旧 report.json？不——**不要删旧报告**，避免误删；若同目录存在旧报告属历史文件，人类日志说明本次未生成新报告），记录 `duration_s`、tokens（若异常带 usage），发 `paper_failed(paper_id=..., error=..., partial=False)` 并返回 `PaperOutcome(status="failed", report_dir=None, error=...)`。
- 当 `meta.partial` 为 True（有 `failed_batches`）：
  - 向 `review_result.limitations` 追加一条汇总（去重）：`"部分批次审查失败，以下页集未纳入合并：" + 各失败批 `filename 第 a–b 页` 列表 + "，结果可能遗漏相关问题。"`
  - 组装 `run_meta`（含 `partial: True` 与 `run["map_reduce"]` 中 `planned_batches/completed_batches/cache_hits/cached_tokens/salvaged_batches/failed_batches` 字段；`salvaged` 非 partial 时也把 salvaged 计数写入 `map_reduce`）。
  - `write_report` 正常写出三件套后，先发 `report_written`，再发 `paper_failed(paper_id=..., error=错误摘要, partial=True, report_dir=str(report_dir))`，**不发** `paper_finished`。返回 `PaperOutcome(status="failed", report_dir=report_dir, error=错误摘要)`。
- 当全部批成功且无失败时：照常 `report_written` → `paper_finished(status="ok")`，`run.partial=False`，`map_reduce` 中同样写入批次统计字段（无 map-reduce 时不写或写基础值均可，保持已有 `slice_version` 键不丢）。
- `cli.py` 人类摘要 `_human_echo` 循环：对 `status != "ok"` 且 `outcome.report_dir is not None` 的项打印 `[部分完成] {paper_id}（存在未覆盖页，详见报告）-> {report_dir}（{error}）` 到 stderr（`to_stderr=True` 时）/stdout，退出码仍为 1（已核实 `review` 在 `summary.failed_count > 0` 时 `typer.Exit(1)`，读代码确认保持）。

### 8. `report.py`（或 Markdown 渲染函数所在处）

- `report.md` 顶部标题下方：若 `run_meta.get("partial")` 为 True，渲染醒目的警示引用块：`> ⚠️ 部分审查报告：本次审查有部分批次失败，部分页未纳入覆盖，结果存在遗漏风险。失败详情见下方“审查局限”与运行元信息。`（`report.json` 只含 `run.partial` 等元信息，顶层 schema 1.1 结构、`schema_version` 不变）。
- 确认 `report.md` 运行元信息里把 `failed_batches` / `map_reduce` 批次统计渲染出来（以易读列表或键值展示文件名与页码，不塞大段 JSON 也可，但 JSON 里字段必须齐全）。

### 9. `--cache-dir` 与 `PAPER_REVIEW_CACHE` 与 `--cert`

- `env_overrides.py`：新增 `ENV_CACHE_DIR = "PAPER_REVIEW_CACHE"`，`apply_env_overrides` 中 `_non_empty` 非空时写入 `data["paths"]["cache_dir"] = value`（或 model_copy 更新 `paths`）。补单元测试。
- `cli.py` `review` 与 `extract`：新增 `cache_dir: Annotated[Path | None, typer.Option("--cache-dir", help="覆盖缓存根目录（优先于 PAPER_REVIEW_CACHE 与 config paths.cache_dir）。")] = None`。在 `apply_env_overrides(cfg)` 之后、其余命令行覆盖段中，若 `cache_dir is not None` 且非空字符串则设 `cfg.paths.cache_dir = str(cache_dir)`。`extract` 同样生效于 `ExtractCache` 与本地/云抽取缓存根。
- `cli.py` `review` 新增 `cert_file: Annotated[Path | None, typer.Option("--cert", help="便携证书 .cert 路径，直接注入证书内 LLM/OCR 配置与凭据（仅本次运行）。")] = None`：
  - 顺序：`load_config` → `apply_env_overrides` → 应用证书非空字段 → 应用 `--base-url`/`--model`/`--reasoning-effort`/`--ocr`/`--vision`/`--forensics`/`--cache-dir` 等显式 CLI 覆盖（`--api-key` 显式传入时优先于证书 key）。
  - 证书字段映射（新建模块内辅助函数如 `apply_certificate_config(cfg, payload) -> tuple[AppConfig, dict[str, Any]]`，放 `certificate.py` 或 `pipeline.py` 合适位置均可，推荐放 `pipeline.py` 旁近 `build_llm_client` 处或 `certificate.py`）：
    - `llm.base_url`、`llm.api_key`（作为本次 `api_key_override`，若 `--api-key` 也给了则用 `--api-key`）、`llm.selected_model` → `cfg.llm.model`、`llm.selected_effort` → `cfg.llm.reasoning_effort`、`llm.selected_context_window`（`200K`→200000、`400K`→400000、`1M`→1000000，纯数字字符串也支持 `int()`）→ `cfg.llm.context_window`。空串或非法值跳过不覆盖。
    - `ocr.mode`（若在 `auto/always/local` 且 CLI 未显式 `--ocr`）→ `cfg.ocr.mode`；`ocr.cloud_provider`（`mineru`/`paddleocr`）→ `cfg.ocr.cloud_provider`；`ocr.fallback_provider` 非空字符串 → `cfg.ocr.fallback_provider`（证书里允许空表示禁用降级时，若字段存在且为字符串也尊重，但要兼容缺失）。
    - OCR 凭据与地址：`ocr.mineru.token`、`ocr.paddleocr.api_key`/`url`/`model` 收集为 overrides dict，传给 `build_cloud_extractors(cfg, overrides=...)`（给 `build_cloud_extractors` 加可选关键字参数 `overrides: Mapping[str, Any] | None = None`）。**注意**：`review_paper` 内调用 `cloud_extractors` 是 `run_review` 外部传入的 dict（`cli.py` 中 `cloud_extractors=None` 时由 `run_review` 内部调 `build_cloud_extractors(cfg)`），因此需把证书 OCR 凭据 overrides 以显式参数透传到 `run_review(..., ocr_credential_overrides=...)` → `build_cloud_extractors(cfg, overrides=ocr_credential_overrides)`，全程内存传参，**绝不修改 `os.environ`**。在 `build_cloud_extractors` 内 overrides 优先于 `ocr_*_from_env()` 与 `get_secret`。
  - 证书文件读取/解密失败抛 `CertificateError` → `_exit_with_error(...)`（退出码 2），错误信息不包含密钥。测试用 `certificate.encrypt_payload` 自造 `.cert` 验证优先级，不碰真实证书密钥。

## 验收标准

1. `pixi run ruff check .` 与 `pixi run ruff format --check .` 全通过（只改允许范围内文件，格式化也只针对改动文件以免污染无关代码；若全仓原本干净则全量通过）。
2. `pixi run pytest -q` 全部通过（基线 765 passed 起，新增测试至少覆盖以下场景，全部 mock HTTP，**禁止真实 API**）：
   - `finish_reason="length"` 且 content 非空被截断（如 `{"verdict":{"risk_level":"low","summary":"测试"},"issues":[{"category":"数据`）→ 触发加大预算重发（断言第二次请求 `max_tokens==16000` 且 messages 不含第一次坏 content）→ 第二次正常返回。
   - 重发仍截断 → 降批二分触发（含图多页批拆成子批），子批全部成功 → 本地确定性合并、`batch_finished(status="ok")`、有写入顶层检查点。
   - 二分后仍截断 → partialjson 抢救：构造包含 2 条完整 issue + 第 3 条残缺（缺 severity 或 `severity` 为 `"cri"`）的输出 → 保留 2 条合法 issue、丢弃计数 1、`limitations` 含“保留 2 条完整问题、丢弃 1 条”、**不写入检查点**。构造 `verdict.summary` 半截且 `issues` 全残缺 → 不判成 `none` 空报告而判失败。
   - 某 1 批普通 `LlmError`（HTTP 500 重试耗尽）失败、其余批成功 → 生成 `report.json`/`report.md`/`llm_raw.txt`，`report.json` 的 `run.partial==True`、`failed_batches` 含失败批页码，`report.md` 含顶部警示块；`PaperOutcome.status=="failed"` 且 `report_dir` 非 None；事件顺序为 `batch_finished(status="failed")` 后其余批继续 → `merge_*` → `report_written` → `paper_failed(partial=True)` 且无 `paper_finished`；CLI 退出码 1。
   - 全部批失败 → 不写 `report.json`，但写出 `llm_raw.txt`，发 `paper_failed`，`PaperOutcome.report_dir is None`。
   - `_merge` 时 client 抛 `LlmError` → 回退 `deterministic_merge` 且 `limitations` 有告警，流程成功完成。
   - 嵌套 `issues`/`limitations` 在 `verdict` 内（顶层还缺 `limitations` 等情形）→ 无损上移干净解析成功，不走 salvage。
   - `is_vision_rejection`：400 仅 `"context length exceeded"` → False 且 `is_context_limit_error` True（不触发整篇去图重跑，走降批二分）；400 `"image_url unsupported"` → True；413 → True。
   - 检查点：首轮第 2 批失败、第 1/3 批写检查点；第二轮重跑同篇 → 第 1/3 批命中缓存（断言 mock client 调用次数只包含第 2 批与 merge，命中批 `batch_finished status="cached"`，`usage` 不含命中批 token，`cached_tokens` 累加）；`--no-cache` 下不读也不写；修改 `model` 或 `prompt` 后 key 变化不命中。
   - LRU 清理：用小 `MAX_CHECKPOINT_BYTES`（monkeypatch 常量）验证超限时按 mtime 最旧优先删除。
   - `PAPER_REVIEW_CACHE` 与 `--cache-dir` 优先级：`--cache-dir` > `PAPER_REVIEW_CACHE` > `config` > 默认。
   - `--cert`：用 `certificate.encrypt_payload` 造临时证书（含假 base_url、假 api_key `sk-cert-fake-123`、模型、effort、400K、MinerU/PaddleOCR 凭据），在清除 `os.environ` 相关变量的 `monkeypatch` 环境下跑 mock transport 验证：base_url/api_key/model/effort/context_window 与 OCR 凭据均来自证书；显式 `--model` 覆盖证书模型；证书不含真实秘密打印；坏 `.cert` 退出码 2。
3. 用 PyInstaller 本地打一次 CLI 包确认 `partialjson` 能被正确收进 onefile 且 `dist/paper-review.exe --help` 与 `--help` 输出含 `--cert`/`--cache-dir` 正常（产物在 `dist/`、`scratch/pyinstaller`，不入 git；可用 `pixi run pyinstaller scripts/paper-review.spec --noconfirm --distpath scratch/dist-045 --workpath scratch/build-045` 避免污染正式 `dist/`，报告该 exe 路径与验证输出）。另外把新 sidecar 复制到 `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe` 供后续卡直接使用（该路径已被 gitignore，核对 `git status` 不出现二进制）。
4. `git status` 检查仅出现允许范围内文件改动与新增测试，无密钥、`scratch/`、`dist/` 入库。

## 禁区

- 不执行 `git commit` / `git push` / `git reset`，不改 git 配置。
- 禁止提问（用户或组长都不问）：遇歧义按 ADR-0016 与本卡默认执行，写入交付报告“假设与待决”。
- 禁止调用真实 LLM 或云端 OCR API；禁止读取、打印或使用任何真实密钥。
- 不改 `desktop/`、不改 `docs/`、不改 `src/paper_ethical_reviewer/forensics/` 业务算法。
- 不动他人未提交改动；不破坏 schema 1.1 顶层契约。

## 交付报告（≤500 字）

改动文件清单、核心内部函数签名、ruff/pytest 实际数字、新增测试覆盖要点摘要、PyInstaller 打包验证结果（exe 路径、`--help` 中 `--cert`/`--cache-dir` 摘要）、是否已同步 sidecar 到 `desktop/src-tauri/binaries/`、假设与待决、未做项。

## 验收记录

- [2026-12-30] 首轮验收：**不通过（Rework）**。组长独立复跑 ruff ✓、pytest 803 passed ✓，但代码审阅发现 3 处恢复链边界缺陷（现有测试未覆盖）：① 显式 max_tokens 下 `LlmLengthExhaustedError`（空正文 length）在 `_run_unit` 重发段被当普通 LlmError 直接判批失败，未二分也未抢救首次内容；`_review_single` 同类问题直接 raise。② 重发遇普通网络 LlmError 时未先对首次返回做 partialjson 抢救即判失败。③ 二分后部分子批丢失（非抢救）的顶层批 `batch_finished` 误发 `status="salvaged"` 且 `salvaged_batches` 误计，前端会画绿点掩盖缺页。边界裁定已补入 ADR-0016 §2.2，派返工子代理修复。
- [2026-12-30] 返工验收：**通过（Accepted）**。组长独立复跑：ruff ✓、format ✓（85 files）、pytest **810 passed**（803+7 零回归）✓。代码核验：`_run_unit` 首次/重发 `LlmLengthExhaustedError` 均视同截断走预算重发→二分（携带 last_content 供末端抢救），重发普通 LlmError 先 `_salvage_unit(last_content)` 再判失败，拒图仍 raise 保留 pipeline 整篇视觉回退；`_review_single`+`_repair_single` 同口径；`review()` status 优先级 lost_pages→failed、salvaged→salvaged、否则 ok，`salvaged_batches` 仅 outcome.salvaged 递增，检查点仅 clean 写入 ✓。7 个新测试名与断言逐条核对在位 ✓。组长顺手修正 ReviewMeta.salvaged_batches docstring 口径（不计子批丢失）。依赖 partialjson 三处（pyproject/pixi/spec hiddenimports）✓；`--cert`/`--cache-dir`/PAPER_REVIEW_CACHE 优先级与内存传参（不改 os.environ）✓；部分交付事件序 report_written→paper_failed(partial=true)、退出码 1、llm_raw 兜底 ✓；PyInstaller scratch/dist-045 exe --help 含新参数、sidecar 已同步 binaries（gitignored）✓。假设采信：检查点 key 用本批 markdown/图像哈希（自动覆盖页集与切分，PDF sha 变化→markdown/图像变→key 变，等价）；证书空字段不覆盖；子批丢失按有损批处理并记 failed_batches。提交：见本卡提交哈希。
