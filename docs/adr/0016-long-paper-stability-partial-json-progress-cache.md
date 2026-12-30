# ADR-0016: 长论文稳定性（批次容错与断点续跑、partialjson 截断抢救、批次进度带、缓存目录与中文安装向导）

- 状态：Accepted
- 日期：2026-12-30
- 关联：ADR-0005（schema 1.1）、ADR-0013（进度带紧凑固定高度）、ADR-0014（NSIS 打包与 release workflow）、ADR-0015（多模态主审查与分批）；TASK-045 ~ TASK-049
- 用户裁定（2026-12-30，AskUserQuestion 三轮确认）：
  1. 部分失败时**功能上出部分报告、标记失败**；显示上把进度带“审查”节点按阶段数复制并加 `（i/n）`，解决非流式下用户不知道程序是否仍在工作的问题。
  2. 不完整 JSON 处理：**引入 `partialjson` 库 + 逐条抢救**（不全量放行补全结果）。
  3. 截断/无法闭合恢复顺序：**加大预算重发 → 降批二分 → 抢救**。
  4. 跨批 inconsistency：本期**只做 P0+P1 稳定性**，保留 TASK-043 全局上下文与 merge 核对，不引入 key_facts 或重叠页。
  5. 进度节点形态：`审查（1/n）…审查（n/n）+ 合并` 节点；批内重试/二分不改 `n`。
  6. 缓存目录：支持显式配置，CLI 优先级 `--cache-dir` > 环境变量 `PAPER_REVIEW_CACHE`（> config.toml `paths.cache_dir` > 默认）；桌面端**首次启动弹窗选择缓存目录**（替代安装向导内自定义选目录页），并担心撑爆 C 盘。
  7. 安装向导语言：**仅简体中文 `SimpChinese`**（不弹语言选择框）。
  8. 批次检查点：成功后保留，超容量上限按最久未使用（LRU）清理。
  9. 测试注入：用户已关闭系统环境变量，**一律通过证书（.cert）注入测试**；CLI 新增 `--cert` 参数 + 桌面导入证书双路验证。
  10. 范围含 `desktop/` 前端、Rust 设置、打包联调与实机安装验证；验收通过后**发布 `v0.1.1` GitHub Release**；真实 API 冒烟总预算 **3–5 次**（故障注入优先用 mock 或本地转发代理受控注入，不刷真实故障）。

## 1. 背景与病灶核对（基于 v0.1.0 代码）

- 分批（map-reduce）已存在：视觉默认开启且 `max_images_per_request=8`，>8 页即分批；纯文本超 `context_window - output_reserve_tokens` 分批。批次只存内存 `partials`（`review.py`），任一批抛错 → 整篇 `failed`、`report_dir=None`，已花 token 与 `raw_outputs` 全丢。
- `_merge` 只兜 `ReviewParseError` 兜底 `deterministic_merge`，未兜 `LlmError`（网络/超时重试耗尽），merge 输入无体积保护。
- `client.py` 只在 `content` 为空且 `finish_reason="length"` 时识别生成耗尽；推理 token 计入 completion（ADR-0015 §4）时常见 `content` 非空但截断、`finish_reason="length"`，被当正常响应送入严格 `json.loads` 后失败，再走带全部页图的昂贵修复重发。
- `is_vision_rejection` 把任意 HTTP 400 当拒图，导致上下文超长等 400 误触发整篇丢弃批次、去图从头重跑。
- `tauri.conf.json` 未配 NSIS `languages`（默认 `["English"]`），故安装向导为英文。Tauri 官方 `installerHooks` 仅支持 `PREINSTALL/POSTINSTALL/PREUNINSTALL/POSTUNINSTALL/PREFINISHPAGE`，不支持插入自定义向导页。

## 2. 批次容错、恢复链与部分交付

### 2.1 错误分类前置

- `is_vision_rejection` 收紧：HTTP 413 保持拒图回退；HTTP 400 **必须**含图像相关关键词（image/vision/multimodal/图像/视觉/图片）且不包含上下文超长关键词（context length / context window / maximum context / token limit / input too long / 上下文 等）才算拒图；415/422 维持双条件判定。
- 新增“上下文超长错误”识别（4xx 消息含上下文/token 上限特征）：归因为输入过大，进入**降批二分**，不进入拒图整篇去图重跑。

补充边界裁定（组长 TASK-045 审阅明确，不改变上述顺序）：
- `LlmLengthExhaustedError`（显式传 `max_tokens` 后遇空正文 `finish_reason=length` 由 `client` 抛出）视同“本次返回空 content 且 `finish_reason=length` 的截断”，必须在引擎层被捕获并继续后续恢复链（加大预算重发阶段遇到它 → 进入降批二分，并把首次失败响应 `last_content` 留作最后抢救输入），**不得当成普通网络 `LlmError` 直接判批次失败**。
- 加大预算重发若遇普通 `LlmError`（如 502/超时重试耗尽，非上下文超长、非拒图）失败：先对首次失败响应 `last_content` 尝试 `partialjson` 抢救，抢救不出再判该单元失败；不盲目对普通网络错误二分。
- 顶层批含二分后丢失子单元（`lost_pages` 非空）时，虽部分子结果参与 merge、`partial=True`，该顶层批的 `batch_finished.status` 必须发 `"failed"`（进度带显示红点表示有页缺失），而非 `"salvaged"`；`salvaged_batches` 只在 `outcome.salvaged=True`（确实发生 partialjson 抢救）时递增。

### 2.2 单个批次恢复链（顺序固定）

对 map 阶段的一个批次单元（含二分产生的子批单元），按以下顺序恢复，任一步产出干净合法结果即停止：

1. **首次调用**：正常 `client.chat`（网络/429/5xx 仍由 `client` 按 `max_retries` 指数退避；客户端原有空正文 `length` 重试保留，但当 `review` 层显式传 `max_tokens` 或返回非空 `finish_reason=length` 时由引擎层统一接管，禁止失控叠加）。
2. **加大预算重发（1 次）**：触发条件为 `finish_reason == "length"`（无论 content 是否为空）或严格/嵌套规范化解析失败。重发使用**原始 messages 新建请求**，**不追加**模型坏输出（避免错误上下文污染与重复携带长对话），显式 `max_tokens = 16000`（常量可测；须覆盖推理 token）。若该次返回干净合法结果（非 salvage、非 finish=length 残留）则成功。
3. **降批二分**：预算重发仍失败，或遭遇“上下文超长” HTTP 错误时，把当前批单元按页码锚点拆为两半（纯文本超长块按行/token 预算减半切分，文本下限 2048 token；含图批下限为 **1 页**），子批各自执行“首次 + 至多 1 次加大预算重发 + 必要时继续二分至下限”。子批结果用 `deterministic_merge` 本地合并（不为子批额外发起 LLM merge 调用）。某子单元彻底失败仅淘汰该子单元，其余子单元结果仍纳入。
4. **partialjson 抢救（salvage）**：对二分后仍失败的最终返回（或二分产生的最终残片输出）执行抢救（见 §3）。抢救结果本身视为“有损结果”，可参与 merge，但**不得写入批次检查点缓存**，并必须产生诚实标注。抢救仍不可得 → 记该顶层批次 `failed`，继续跑其余顶层批次。

网络/超时 `LlmError` 在客户端重试耗尽后：除上下文超长外不做无意义二分，直接记该顶层批次失败并继续后续批次。若所有顶层批次均失败（无任何可用部分结果）：不写 `report.json`/`report.md`，但仍把累计 `raw_outputs` 写入 `reports/<paper-id>/llm_raw.txt` 供排查，整篇 `failed`、退出码 1。

### 2.3 `_merge`（reduce）容错

- 捕获 `LlmError` **和** `ReviewParseError`（及 salvage 校验失败）→ 回退 `deterministic_merge`（外加 merge 返回本身可走 §3 partialjson 抢救一次再回退确定性合并），告警写入 `limitations` 与 `run`。
- merge payload 默认紧凑 JSON（`separators=(",", ":")`），去掉 `indent=2` 以省 token；若估算 payload token 超过 merge 可用预算的 60%（或超出 `context_window - output_reserve_tokens`），直接走 `deterministic_merge` 并在 `limitations` 说明“合并输入过大，已采用规则合并去重”。

### 2.4 部分交付产物、状态码与事件顺序

- ≥1 个顶层批次有可用结果（正常/缓存/二分合并/抢救）时：正常生成 `report.json`、`report.md`、`llm_raw.txt`。schema 保持 `1.1` 顶层结构不变（`verdict`/`issues`/`limitations` 与字段定义不变），在 `limitations` 和 `run` 中记录未覆盖批信息：
  - `limitations` 追加明确中文条目，列出失败批次的文件名与页码范围（如“第 2/4 批（main.pdf 第 9–16 页）审查失败，对应页未纳入审查与合并，结果存在遗漏风险”）及抢救丢弃条数说明。
  - `report.md` 顶部在 `run.partial` 为真时渲染醒目的“部分审查报告（存在未覆盖页）”警示引用块。
  - `run` 新增（不删改已有键）：`partial: true`、`map_reduce.planned_batches`、`completed_batches`、`cache_hits`、`salvaged_batches`、`failed_batches: [{"index": i, "pages": [...], "reason": "≤200字脱敏原因"}]`。
  - 状态与退出码：`PaperOutcome.status = "failed"`（`report_dir` 填实际报告目录路径，不再为 None），`failed_count` 计入、CLI 退出码 **1**。
  - 事件顺序：先发 `report_written`（使 GUI 能加载并展示部分报告），再发 `paper_failed`（带 `partial: true`、`report_dir`、`error`），**不发** `paper_finished(status="ok")`。CLI 人类摘要行对带 `report_dir` 的失败篇打印 `[部分完成] ... -> 报告路径`。
  - 整篇完全失败（0 批可用）时发 `paper_failed`（`partial: false` 或不带该字段），同样确保 `llm_raw.txt` 落盘。

## 3. 不完整 JSON 解析：partialjson + 逐条抢救

- 新增依赖 `partialjson>=1.2,<2`（PyPI 包名与导入名均为 `partialjson`，API `from partialjson import JSONParser`；纯 Python，核心零第三方依赖，MIT）。同时写入 `pyproject.toml` `[project].dependencies` 与 `pixi.toml` `[pypi-dependencies]`（并执行 `pixi install` 更新 `pixi.lock`）；`scripts/paper-review.spec` `hiddenimports` 显式加入 `"partialjson"` 以保 PyInstaller onefile 稳妥打包。
- 解析分三级，**绝不把 partialjson 补全结果直接整体塞 `ReviewResult.model_validate` 后无条件放行**：
  1. 严格解析：`parse_review_json` 现有剥围栏 + 首尾大括号提取 `json.loads`。
  2. 嵌套无损上移：保留现有 `_normalize_nested_batch_result`（仅 `{verdict:{risk_level,summary,issues,limitations}}`），并扩展处理顶层键为 `{verdict, issues, limitations}` 子集、且 `issues`/`limitations` 嵌在 `verdict` 内而顶层缺失的批次返回（仅在缺失字段恰好能从 `verdict` 内补齐且 `verdict` 内补齐后不残留额外键时上移；最终仍须通过严格 schema 校验）。嵌套上移成功也视同干净结果。
  3. **partialjson 抢救（仅在 §2.2 第 4 步及 merge 抢救触发，不抢在预算重发之前）**：
     - 用 `JSONParser(strict=False)` 解析文本（输入前同样剥围栏、截取首个 `{` 到末尾；捕获库抛出的任何解析异常）。若补全结果不是 dict 直接判失败。
     - `verdict` 单独尝试 `Verdict.model_validate`；若失败或缺失，按抢救出的 `issues` 最高严重度映射保守合成 `Verdict`（存在 `critical`→`high`；否则 `major`→`medium`；否则有 `minor`→`low`；无 issue→`low`），`summary` 写固定诚实说明（“输出未完整生成，以下为截断抢救保留的问题条目”），不编造原模型结论。
     - `issues` 逐条独立过 `Issue.model_validate`：只保留完整合法条目，丢弃残缺/枚举非法条目并计数 `discarded`；若被抢救对象含 `issues` 列表但合法条数为 0 且原输出明显含非空问题残片，判抢救失败（防止把整段截断误读成“零问题”）；若补全结果原本 `issues` 为空数组或不存在且整体非截断于问题中间，可结合上下文保守处理——默认**抢救产出至少满足：能给出合法 `limitations` 列表（非字符串则逐条过滤非空字符串）**。
     - `limitations` 只保留非空字符串并去重，再追加一条固定格式说明：“模型输出未完整闭合，已启用容错抢救：保留 N 条完整问题、丢弃 M 条残缺/未写完条目，存在漏报风险”。合并阶段若用了被抢救批结果，同样保留该说明。

## 4. 批次检查点（断点续跑）与缓存目录

- 目录：`<effective_cache_root(cfg)>/review_batches/`，文件名 `<key>.json`。`effective_cache_root` 覆盖全部缓存（OCR 文本缓存 `ExtractCache`、取证缓存 `ForensicsCache`、页面 PNG 渲染缓存 `RenderCache`、批次检查点 `review_batches`），避免 PNG 撑爆 C 盘。
- 缓存根目录优先级：**CLI `--cache-dir` > 会话环境变量 `PAPER_REVIEW_CACHE` > `config.toml` `paths.cache_dir` > `default_cache_root()`**。`--cache-dir` 加在 `review` 与 `extract` 子命令；`PAPER_REVIEW_CACHE` 在 `env_overrides.py` 实现（非空生效，映射到 `paths.cache_dir`）；桌面 Rust 壳从设置 `cache_dir` 非空注入 `PAPER_REVIEW_CACHE`（`push_non_empty`）。
- key 计算：对规范化 JSON（`sort_keys=True`）做 sha256，内容含：文档文件名、所属原始 PDF sha256 列表、批页集（或切分块文本 sha256）、本批图像页码与 `vision` 开关/DPI、`model`、`reasoning_effort`、`prompt_sha256`、`SYSTEM_PROMPT` 版本常量、批次上下文与全局上下文文本 sha256、算法/检查点版本常量 `CHECKPOINT_VERSION = 1`。`key` 不含 API key 等任何秘密。
- 存取规则：
  - 仅**干净的顶层批结果**原子写入（写临时文件后 `os.replace`）。“干净”指：未经过 partialjson 抢救、未因失败而丢弃任何顶层批或其二分产生的子单元；即正常单批/嵌套上移成功、或二分后全部子单元均正常完成合并的结果均可作为该顶层批检查点写入。只要含 salvage 或丢失子单元/顶层批，一律不写该顶层批检查点。文件内容含 `result`（`ReviewResult` dump）、`usage`、`raw_outputs`、`calls`、`created_at`。**命中检查点不计入当次 `usage` token 之和**，而是计入 `run.map_reduce.cache_hits` 与 `cached_tokens`（累加缓存中记录的 token 数），避免 GUI 把零 HTTP 消耗虚报成本次调用量；同时发 `batch_finished(status="cached")` 事件并恢复该批 `raw_outputs` 供 `llm_raw.txt` 汇总。
  - `--no-cache` 时批次检查点**不读也不写**（与既有抽取/渲染缓存的 `--no-cache` 语义统一）。注意：视觉失败整篇回退纯文本重跑时，检查点 key 含 vision 开关与图像参数，天然隔离；模型或提示词变化亦因 key 变化自动失效。
  - 保留策略：成功跑完**保留**检查点供后续重跑续用；总目录容量上限默认 **200 MB**，写入新检查点后若超限按文件 mtime 最旧优先（LRU，命中读取时 `os.utime` 刷新 mtime）清理至上限以内。用户主动取消（`RunCancelled`）不删除已完成批次检查点。

## 5. 进度事件契约与桌面进度带

### 5.1 CLI 批次事件（NDJSON `--events -`，向后兼容）

保留既有 `llm_started`（在 `engine.review` 前发出）与 `llm_finished`（含 mode/calls/tokens），在 `ReviewEngine` 增加可选事件回调（由 `pipeline.review_paper` 接到 `EventEmitter.emit`），新增事件：

- `llm_plan`：`{mode: "single"|"map-reduce", batches: int}`（`single` 时 `batches: 0`）。在切批完成、正式跑批前发出一次。
- `batch_started`：`{index: int, total: int, document: str, pages: list[int], cached_hint: bool}`（`index` 为 1..n 顶层批序号；子批执行时仍归所属顶层 `index`）。
- `batch_progress`：`{index: int, total: int, phase: "retry"|"split"|"salvage"|"sub_batch", detail: str, sub_index?: int, sub_total?: int}`：加大预算重发、二分（`k` 个子批及当前第几个）、子批推进、进入抢救时发出，`detail` 为简短中文（不含密钥），用于状态行实时告知用户仍在工作。
- `batch_finished`：`{index: int, total: int, status: "ok"|"cached"|"salvaged"|"failed", pages: list[int], issues: int}`。
- `merge_started`：`{total: int, succeeded: int, failed: int}`；`merge_finished`：`{fallback: bool}`。

### 5.2 桌面进度带（前端 `main.ts`/`index.html`/`style.css`/`mock.ts`）

- 初始/single 模式节点保持原 3 个：`文本抽取`、`模型审查`、`报告生成`。收到 `llm_plan(mode="map-reduce", batches=n)` 时（n≥1），把 `模型审查` 节点替换为 **n 个批次节点**（标签严格为 `审查（1/n）`…`审查（n/n）`，全角括号，`data-step="llm-1"`…`llm-n`）+ **1 个合并节点**（标签 `合并`，`data-step="merge"`），最后保留 `报告生成`。`paper_started`/`resetSteps` 先把进度带重建回初始 3 节点（多篇批处理每篇独立重置）。
- 状态规则：
  - `batch_started`：对应批次节点 `active`，状态行 `正在审查第 i/n 批（文件名，页码范围）`。
  - `batch_progress`：该批节点**保持 `active`**（不改 `n`、不增删节点），状态行更新为 `detail`（如“第 2/4 批输出截断，正在加大预算重试”或“第 2/4 批正在二分降批：子批 1/2”）。
  - `batch_finished`：`ok`/`cached` → `done`（cached 在运行明细或日志注明命中批次缓存）；`salvaged` → `done`（日志/明细注明“容错抢救，详见报告局限”）；`failed` → `error`（红点告警图标，**后续批次继续流转**）。
  - `merge_started`：合并节点 `active`；`merge_finished`：合并节点 `done`。
  - `report_written`：报告节点 `done` 并加载报告显示（部分报告同样加载）。
  - `paper_failed`：若 `partial=true`，**不得清空或覆盖已加载报告，不得把已 `done` 的合并/报告节点改错**；状态行显示 `部分审查完成（存在未覆盖页）：<error>`，`lastRunSucceeded=false`、`lastRunError` 记录，运行状态灯/总结走失败语义；若非 partial（整篇失败），维持 `markActiveStepError()` 逻辑并把仍 `active` 的批次/合并节点标 `error`。`run_finished` 中 `failed>0` 时 `finalizeSteps` 只处理仍 `active` 的节点（已成功 `done`/`error` 的节点保持原状）。
- 视觉稳定（遵守 ADR-0013 不抖动）：`.steps` 保持单行固定高度，节点过多时 `overflow-x: auto; white-space: nowrap; scrollbar-width: thin;`，不换行、不撑高卡片；当前 `active` 批次节点变化时用 `stepsEl.scrollLeft` 计算平滑横向跟随（不使用可能触发整页纵向滚动的 `scrollIntoView`）。节点标签与圆点尺寸紧凑。
- `desktop/src/mock.ts` 同步模拟 `llm_plan`（如 3 批）、`batch_*`、`merge_*` 事件，支持浏览器 mock 预览验收多节点与失败继续场景。

## 6. CLI `--cert` 与 `--cache-dir`

### 6.1 `--cert`（可移植证书直接注入，供无系统环境变量环境测试与使用）

- `review` 子命令新增 `cert_file: Path | None` 选项 `--cert`（`--config`/`--base-url`/`--api-key`/`--model`/`--reasoning-effort` 同级）：
  - 读取并解密：调用既有 `certificate.decrypt_payload(path.read_bytes())`（只读 `.cert` 本身，不读桌面 `settings.dat`、不写 DPAPI 设置）。解密失败/文件不存在 → 报错退出码 2（配置错误）。
  - 配置应用顺序：`load_config` → `apply_env_overrides` → **应用 `--cert` 中非空字段** → 显式命令行参数 `--base-url`/`--model`/`--reasoning-effort`/`--ocr`/`--vision`/`--forensics`/`--cache-dir` 覆盖 → `--api-key` 显式参数优先。
  - 字段映射：证书 `llm.base_url`/`api_key`/`selected_model`/`selected_effort`/`selected_context_window`（`200K`→200000、`400K`→400000、`1M`→1000000）映射到 `cfg.llm` 与 client 密钥；`ocr.mode`/`cloud_provider`/`fallback_provider` 映射到 `cfg.ocr`；`ocr.mineru.token`、`ocr.paddleocr.api_key/url/model` 通过内存参数传给 `build_cloud_extractors`（给 `build_cloud_extractors` 增加可选凭据/地址覆盖参数，**禁止为了传参去改 `os.environ`**）。若证书未提供某非空字段（如 `context_window` 非法或空），保留原 `cfg` 值。证书内为空字符串的字段不覆盖已有配置（防止导入半空证书清空本地配置）。
  - 安全：证书密钥绝不打印到 stdout/stderr/事件/异常消息/`report.json`；测试断言中不得写真实密钥字面量。

### 6.2 缓存目录配置

- `review` 与 `extract` 新增 `--cache-dir`（`Path | None`），显式给出时设置 `cfg.paths.cache_dir = str(cache_dir)`（置于 `apply_env_overrides` 之后，保证 `--cache-dir` 优先级最高）。
- `PAPER_REVIEW_CACHE` 加入 `env_overrides.py`（常量 `ENV_CACHE_DIR`），非空字符串写入 `cfg.paths.cache_dir`；优先级：`--cache-dir` > `PAPER_REVIEW_CACHE` > `config.toml [paths].cache_dir` > `default_cache_root()`。

## 7. 桌面 Rust 设置：缓存目录、首次启动弹窗、导入证书注入 `cache_dir`

- `Settings`（`desktop/src-tauri/src/settings.rs`）新增字段：
  - `#[serde(default)] pub cache_dir: String`（空串 = 未显式配置，回退 `PAPER_REVIEW_CACHE` 或 CLI 默认）。
  - `#[serde(default)] pub cache_dir_prompted: bool`（首次启动缓存目录确认标记，区分“老用户升级”与“新用户首次安装”）：
    - 迁移规则（`validate_and_normalize` 或反序列化后）：**旧版本 settings.dat 已有缓存目录**（文件已存在且非空、`cache_dir_prompted` 缺省为 false 且是升级场景）→ 默认视为已提示（`true`），避免给现有用户每次升级弹窗；判定方式：文件读取成功且原 JSON 无 `cache_dir` 键时，把 `cache_dir_prompted` 置 `true`（老用户沿用默认缓存位置，仍可在设置页修改）。新建默认设置或首次安装无 settings.dat → `false`。
- 证书导入（Rust 侧导入 `.cert` 时）：把证书 `ocr` 等字段写入设置的同时，**不清空用户已配置的 `cache_dir`**（证书 payload schema 1 不含缓存目录字段）。
- 子进程环境注入（`cli.rs`）：`push_non_empty(&mut vars, "PAPER_REVIEW_CACHE", &settings.cache_dir);`（与既有 `PAPER_REVIEW_LLM_*` 一致；shell 进程未关闭环境变量时无冲突，仅本次子进程注入）。
- 前端缓存目录 UI：
  - **首次启动弹窗**：应用加载设置后若 `cache_dir_prompted === false`，自动弹出专用“选择缓存目录”模态框（复用现有 modal 样式与焦点纪律；说明缓存用于保存 OCR 文本、页面图像与断点续跑中间结果，建议放 D/E 等非系统盘以免占用 C 盘）。内含路径输入框 + “浏览…”按钮（调用已有 `@tauri-apps/plugin-dialog` 的 `open({ directory: true })`，无需新增依赖或 capability）+ “确认” + “使用默认缓存目录”按钮。确认选路径 → 保存 `cache_dir` 与 `cache_dir_prompted=true`；点“使用默认缓存目录” → `cache_dir=""`、`cache_dir_prompted=true`。两者都持久化到 DPAPI `settings.dat`，下次不再弹。
  - **设置页入口**：设置模态新增“缓存目录”输入框（或在路径类设置区块内），旁边“浏览…”按钮，保存设置时写入 `cache_dir`（允许留空恢复系统默认）；保存成功后立即生效于后续 CLI 子进程。
- 构建时 `scripts/build-desktop.ps1` 与 `.github/workflows/release.yml` 无需改环境变量逻辑（`partialjson` 由 `pyproject.toml` 在 workflow `pip install -e .` 时自动安装，且 spec `hiddenimports` 已加）。

## 8. NSIS 安装向导纯简体中文

- `desktop/src-tauri/tauri.conf.json` 的 `bundle` 下增加：
  ```json
  "windows": {
    "nsis": {
      "languages": ["SimpChinese"],
      "displayLanguageSelector": false
    }
  }
  ```
- 效果：安装欢迎页、许可协议页（若开启）、安装目录页、准备安装页、完成页以及卸载向导均为简体中文；不弹语言选择框。不改 `productName`（避免升级识别与安装目录变化）。
- 不自定义 NSIS `template`（用户已选“首次启动弹窗选目录”替代安装向导自定义页），避免 Tauri 模板升级维护负担。

## 9. 版本号与 v0.1.1 发布

- 三处版本号同步升至 `0.1.1`：`pyproject.toml`（`version = "0.1.1"`）、`desktop/package.json`、`desktop/src-tauri/tauri.conf.json`（同时检查 `desktop/src-tauri/Cargo.toml` 若存在 version 一并改为 `0.1.1`，保持 Cargo.lock 同步）。
- 本地全量验收 + 真实证书双路冒烟 + 安装包实机安装验证全部通过后：Conventional Commits 提交 → `git push origin main`（先检查远程分支与当前分支名）→ 创建并推送 tag `v0.1.1` → 监控 GitHub Actions `Release` workflow 直至成功 → 核对 Release 资产包含 `paper-ethical-reviewer_0.1.1_x64-setup.exe` 及 release notes。

## 10. 真实测试纪律（证书注入、禁环境变量、预算 3–5 次）

- 用户已关闭系统环境变量（`PARATERA_MAAS_URL`、`PARATERA_QIAO_API` 等在运行环境中不存在或为空），**严禁**从注册表或历史文档重新读取密钥塞进环境变量来跑测试。
- 可用证书：`dist/handoff/paper-ethical-reviewer.cert`（已核验含 `base_url=https://llmapi.paratera.com`、`api_key` 非空、`DeepSeek-V4.1-Flash-1214`、`selected_effort=high`、`selected_context_window=400K`，以及 MinerU/PaddleOCR 凭据）。若该文件不存在或过期，停止并如实向组长汇报，不自行拼装密钥。
- 双路真实验证：
  1. **CLI `--cert` 路**：直接 `pixi run paper-review review <长论文PDF> --cert dist/handoff/paper-ethical-reviewer.cert --out scratch/...`（子进程环境确保无 `PARATERA_*`/`OPENAI_API_KEY`/`PAPER_REVIEW_LLM_*` 变量，验证确实由 `--cert` 驱动）。测试缓存目录放非 C 盘 `scratch/` 下指定 `--cache-dir`。
  2. **桌面导入证书路**：构建本地 NSIS 安装包并安装后（或 dev 模式桌面壳指定 `PAPER_REVIEW_CLI` 指向新 PyInstaller sidecar），通过界面导入 `dist/handoff/paper-ethical-reviewer.cert`，在长论文上点“审查”，用截图/事件日志验证 `审查（i/n）` 节点与合并节点依次推进。
- 预算（总真实 LLM 审查运行 **3–5 次**）：
  1. CLI `--cert` 长论文 map-reduce 完整运行（≥10 页，确保分批）；
  2. 断点续跑验证：通过**本地 mock 转发代理**（Python 本地 HTTP 服务，仅对特定请求或特定批次页码特征返回截断 JSON 或 HTTP 500，其余请求透明转发真实 `https://llmapi.paratera.com`）跑长论文，制造第 2 批失败 → 生成部分报告且标记失败；紧接着第二次运行复用第 1 批缓存检查点，只补跑失败批（缓存命中由事件日志证实）——**转发代理 target 的 base_url 与 key 从内存中解密 `.cert` 获取，代理地址用 `--base-url http://127.0.0.1:<port>` 或证书参数组合显式传入，零密钥落盘**。
  3. 桌面壳导入证书后跑同一篇长论文（或复用缓存验证快速完成），截图进度带与报告。
  - 上述故障注入优先用 mock 单测全覆盖（大量用例，零真实成本）；真实链路故障注入总计 ≤2 次，总真实运行严格控制在 3–5 次内。所有脚本放 `scratch/`，跑完检查无密钥写入文件（grep 验证 token 前缀不在产物中）。

## 11. 备选方案与取舍

| 方案 | 未采用/被裁定替代的原因 |
|---|---|
| 自写状态机抢救 JSON | 用户明确选择引入 `partialjson` 库 + 逐条校验抢救 |
| 部分批次失败仍记 `status=ok` | 用户明确“功能上出部分报告，标记失败”，避免绿灯误导漏审 |
| merge 失败无部分报告 / 继续所有批不记失败 | 违背用户裁定 |
| 安装向导内自定义 NSIS 页选缓存目录 | Tauri installerHooks 不支持插入自定义页，自定义 template 维护成本高；用户改选首次启动弹窗 |
| 安装向导中英双语选择 | 用户选仅 `SimpChinese` |
| 批次检查点全成功即删 | 用户选成功后保留 + 200MB LRU 清理 |
| 本期引入 key_facts / 重叠页解决跨批一致性 | 用户选定本期只做 P0+P1 稳定性，后续实测再议 |

## 12. 任务卡切分（严格串行派发，一次一张，验收提交后再派下一张）

1. **TASK-045**（后端核心：错误分类、截断/重发/二分/抢救、partialjson 依赖、merge 兜底、部分交付与事件、批次检查点、缓存目录 env/CLI、`--cert`）：改 `pyproject.toml`、`pixi.toml`、`scripts/paper-review.spec`、`llm/`、`config.py`/`env_overrides.py`、`pipeline.py`、`cli.py`、`report.py` 与测试；不改 `desktop/`。
2. **TASK-046**（桌面后端与前端：Rust `cache_dir`/`cache_dir_prompted` 设置迁移、`PAPER_REVIEW_CACHE` 注入、首次启动选目录弹窗与设置页入口、进度带动态节点、状态行与 partial 报告展示、`mock.ts` 同步）：改 `desktop/` 前端与 `desktop/src-tauri/` 设置/注入代码；不改 Python `src/`。
3. **TASK-047**（打包、中文 NSIS、版本号 0.1.1、全量本地构建与实机安装验收、证书注入真实冒烟 3–5 次含代理故障注入与断点续跑、桌面导入证书验收）：改 `tauri.conf.json`、版本号文件、`docs/guide/`（如需补 `--cert`/缓存目录说明）、脚本验收产物均在 `scratch/`/`dist/`。
4. 组长验收全部通过后统一整理提交（或按卡验收逐卡提交），最后推送 `v0.1.1` tag 触发 Release 并监控成功。

## 13. 后果与风险

- 新增运行时依赖 `partialjson`（纯 Python，体积小）；PyInstaller 打包须实测含 `partialjson` 导入无误。
- 部分失败报告的 `status` 为 `failed` 但存在 `report.json`，所有调用方（CLI 汇总、桌面 `showReport`、测试断言）必须按本 ADR 同步处理，不能假设 `report_dir != None` 就一定是 `ok`。
- 自动二分在极端长难页上会放大 LLM 调用次数；通过“二分上限至单页/最小 token 块”“子批结果本地 `deterministic_merge` 不再调 LLM merge”“只有截断/上下文超限/解析耗尽才二分，普通网络 5xx 不盲目二分”四重约束控制预算。
- 抢救结果不写入检查点，确保断点续跑时下一次仍会给该批一次干净的生成机会，不会把残缺结果被永久固化进缓存。
