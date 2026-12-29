# TASK-007: 提示词适配、输出 schema 1.1 与环境变量接入

- 状态：Accepted
- 依赖：TASK-001~006
- 设计依据：`docs/design.md` §4.2、§6、§7；`docs/adr/0005-output-schema-1.1-and-prompt-adaptation.md`；用户提示词 `docs/prompts/default.txt`；`docs/guide/paddle-ocr-example.txt`
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

把用户提示词适配为包默认提示词；将输出 schema 升至 1.1（`Issue.evidence_grade`、`ReviewResult.limitations`）并贯穿 system 提示词、合并逻辑与报告渲染；接入 `PARATERA_MAAS_URL` / `PARATERA_QIAO_API` / `MINERU_API_KEY` / `PADDLE_OCR_API` / `PADDLE_OCR_URL` / `PADDLE_OCR_MODEL` 环境变量。

## 范围与契约

### 1. 默认提示词 `src/paper_ethical_reviewer/defaults/default_prompt.md`（重写）

基于 `docs/prompts/default.txt` 改写（原文件保持不动），必须包含：

- 保留：角色（科研诚信调查专家、统计/数据分析/图像取证/学科审稿人）；基本调查原则（不预设造假；四层次①已确认客观异常 ②可能原因 ③对结果与结论的影响 ④是否足以判断人为故意；不得虚构数据/计算/位置/引文；不得给造假概率）；反证要求。
- **新增"材料与能力边界（必须遵守）"一节**：本工具只提供所给 PDF（正文 + SI）的文本化 Markdown，含 `<!-- page: N -->` 页码锚点，可能含文本抽取/OCR 误差；不提供原始图像像素、Excel/Source Data、原始实验记录、数据处理程序；无 Python/代码执行、无文件读取、无联网检索。因此**不得声称**已运行程序/复算/读取 Excel 工作表与单元格/像素级图像取证/检索 PubPeer 或撤稿记录；这些受限项必须如实写入 `limitations`。
- **审查判据**（原提示词二~十一的可执行部分，改写为文本级审查）：
  - 材料清单与对应关系：基于实际提供的文档与文本章节建立"结论 → 图表 → 方法描述"的文本对应，指出缺少数据支持的结果；无法核实的材料记入 `limitations`。
  - 数据重复与复制痕迹（文本层面）：正文/SI 文本中重复出现的数值序列、同一数据在多处重复表述且表述不一致、图注/表格数值与正文重复等；不得声称做过跨 Excel 单元格比对。
  - 人为修改痕迹（文本层面）：相同来源数据在不同位置的数值/表述不一致。
  - Excel 结构与公式：声明无法检查（写 `limitations`）。
  - 统计异常与人工生成迹象（文本层面）：基于文中给出的 n、均值、SD/SEM、置信区间、P 值、百分比、误差棒、样本量计数、小数位等做算术与逻辑一致性核对；不得做概率模拟或声称做过分布检验。
  - 关键结果核对：仅做文本内可手算/逻辑可验证的核对；不得声称运行程序复算；`limitations` 注明无法实际复算统计量。
  - 图像处理（文本层面）：图注/图号重复或相互矛盾、正文与 SI 对同一图的描述不一致；像素级取证不可行（写 `limitations`）。
  - 内部逻辑与外部证据：全面核对摘要、正文、方法、图注、SI 之间的一致性；联网检索不可行（写 `limitations`）。
  - 影响评估与反证：对每个疑点尝试正常解释（共享对照、归一化、四舍五入、仪器精度、导出/排版/录入错误、数据版本不一致等），说明能解释什么、不能解释什么、缺少什么材料，写入 `rationale`。
- **输出映射（替换原第十二部分九段式报告）**：明确要求按工具要求输出单个 JSON 对象（不输出九段式报告正文、不要代码块围栏）：
  - `verdict.risk_level` 四档：`high`=存在值得正式调查的强异常证据；`medium`=存在需进一步核实的重要疑点；`low`=存在可疑现象但有多种解释；`none`=未发现异常。
  - `verdict.summary`（中文）回答：最严重的问题是什么；哪些异常已得到客观验证；哪些难以用正常实验过程或操作失误解释；哪些直接影响核心结论；目前证据是否值得提交期刊或机构进一步核查；还缺什么关键证据。
  - `issues[]` 每个异常一条：`category`（如 数据矛盾 / 统计不一致 / 文本重复 / 图像相关（文本层面） / 内部逻辑矛盾 / 其他）、`severity`（critical=直接影响核心结论；major=影响重要结果；minor=局部展示问题）、`evidence_grade`（A=已通过数据/文本直接复核的客观矛盾；B=较强异常证据仍需核实；C=可疑但多种解释；D=经核查可合理解释）、`title`、`description`（详细证据、具体数值与核对过程）、`evidence[]`（`document` 文件名、`location` 文档名+页码/章节/图表号、`quote` 逐字原文）、`rationale`（四层次分析与反证）、`suggestion`（需作者补充的材料或可独立复核的步骤）。
  - `limitations[]`（字符串数组）：所有未能执行的检查及原因，至少覆盖无法运行代码复算、无 Excel/源数据、无图像像素、无联网检索，以及文本抽取/OCR 可能带来的不确定性。
  - 结尾：若文本过长，优先逐项列出已发现异常并说明未完成部分；不得把部分检查描述成全部完成。

### 2. `llm/schema.py`

- 新增 `EvidenceGrade = Literal["A", "B", "C", "D"]`。
- `Issue` 增加**必填**字段 `evidence_grade: EvidenceGrade`（放在 `severity` 之后）。
- `ReviewResult` 增加 `limitations: list[str] = Field(default_factory=list)`。
- 其余校验规则不变。

### 3. `llm/prompt.py`

- `SYSTEM_PROMPT` 的 JSON 结构示例加入 `"evidence_grade": "A|B|C|D"` 与顶层 `"limitations": ["..."]`；要求：`evidence_grade` 只能取 A/B/C/D；`limitations` 列出因材料/工具限制未能执行的检查与原因，无则 `[]`；保留原有证据逐字引用与只输出 JSON 的规则。

### 4. `llm/review.py`

- `MERGE_SYSTEM_PROMPT`：结构示例同步；合并规则补充：保留每条问题的 `evidence_grade`（重复问题合并时 `evidence_grade` 取更强等级，顺序 A > B > C > D，`severity` 取更严重）；`limitations` 取各部分并集去重，不得丢弃。
- `deterministic_merge`：`limitations` 按出现顺序并集去重；issues 保持首见（含其 `evidence_grade`）；其余逻辑不变。

### 5. `report.py`

- `SCHEMA_VERSION = "1.1"`；`report.json` 顶层新增 `"limitations": list(result.limitations)`。
- `render_markdown`：每条问题增加 `- evidence_grade：<等级>`；在问题列表之后、运行信息之前新增一节 `## 审查局限与未完成检查`（逐条 `- ...`；为空写"无。"）。

### 6. `credentials.py`

- `SECRET_ENV_VARS` 改为 `dict[str, tuple[str, ...]]`（按顺序尝试，取第一个非空值）：
  - `"llm.api_key": ("OPENAI_API_KEY", "PARATERA_QIAO_API")`
  - `"ocr.mineru.token": ("MINERU_API_TOKEN", "MINERU_API_KEY")`
  - `"ocr.paddleocr.api_key": ("PADDLEOCR_API_KEY", "PADDLE_OCR_API")`
- `get_secret`：keyring 有值优先；否则依次检查环境变量元组，返回首个非空；都没有返回 None。
- 确认 `cli.py` 对 `SECRET_ENV_VARS` 的用法（键名迭代）仍然兼容。

### 7. `pipeline.py`

- `build_llm_client`：`base_url = cfg.llm.base_url.strip()`；为空时回退 `os.environ.get("PARATERA_MAAS_URL", "").strip()`；仍为空报 `ConfigError`（提示可配置 `llm.base_url` 或设置环境变量 `PARATERA_MAAS_URL`）。`api_key` 走 `get_secret("llm.api_key")`（已包含 `PARATERA_QIAO_API`）。
- `build_cloud_extractors`：保持按凭据可用性构造；PaddleOCR 构造 `PaddleOcrApiExtractor(paddle_key)` 由适配器自行读取 `PADDLE_OCR_URL` / `PADDLE_OCR_MODEL`。

### 8. `extract/paddleocr_api.py`

- 默认模型改为 `PaddleOCR-VL-1.8`；默认 job 地址 `https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`（常量可放 `PADDLEOCR_DEFAULT_JOB_URL = ...`、`PADDLEOCR_DEFAULT_MODEL = "PaddleOCR-VL-1.8"`；移除或保留旧的 base/path 常量均可，但对外行为须如下）。
- 构造函数参数改为：`def __init__(self, api_key: str, *, job_url: str | None = None, model: str | None = None, transport=None, poll_interval_s=3.0, timeout_s=600.0, sleep=time.sleep, http_timeout_s=60.0)`。
- 解析优先级（每个参数独立）：显式非空参数 > 环境变量（`PADDLE_OCR_URL` / `PADDLE_OCR_MODEL`，去空白非空）> 常量默认。POST 到解析后的 `job_url`；请求 `model` 字段与轮询 GET `{job_url}/{job_id}` 均基于该 `job_url`。
- 其余流程（鉴权 `Bearer`、multipart `model`/`optionalPayload`/`file`、轮询状态、JSONL 解析、回退 `markdownUrl`、错误）保持不变。

### 9. 文档 `docs/guide/usage.md`

- 增补环境变量表（LLM：`PARATERA_MAAS_URL`、`PARATERA_QIAO_API` 等；OCR：`MINERU_API_KEY`、`PADDLE_OCR_API`、`PADDLE_OCR_URL`、`PADDLE_OCR_MODEL`；说明 `MINERU_BASE_URL` 不使用，MinerU API base 固定官方地址）。
- 增补 schema 1.1 字段说明（`evidence_grade`、`limitations` 及等级定义）、默认提示词来源（`docs/prompts/default.txt` 适配版）与 `--prompt-file` 覆盖方式。

## 测试要求

- 更新全部既有测试夹具与 mock 响应：`Issue` / issues JSON 增加 `"evidence_grade"`；涉及 PaddleOCR 构造参数的测试改为新签名并**用 `monkeypatch.delenv` 隔离本机环境变量**。
- 新增测试覆盖：
  - schema：缺 `evidence_grade` 或非法值被拒；`limitations` 缺省为 `[]`、可解析字符串列表。
  - `load_prompt()` 默认返回适配版提示词，含"材料与能力边界"、"limitations"、"evidence_grade"、"A"~"D" 等关键词。
  - `SYSTEM_PROMPT` 含 `evidence_grade` 与 `limitations`。
  - `deterministic_merge`：`limitations` 并集去重；issue 保留 `evidence_grade`。
  - `report`：`schema_version == "1.1"`；JSON 顶层含 `limitations`；Markdown 含 `evidence_grade` 行与"审查局限与未完成检查"节（空列表时为"无。"）。
  - credentials：环境变量回退链顺序（`OPENAI_API_KEY` 优先于 `PARATERA_QIAO_API`；同理另两组）；keyring 优先于环境变量。
  - `build_llm_client`：配置为空时回退 `PARATERA_MAAS_URL`（monkeypatch env）；配置有值时优先配置；两者皆空报 `ConfigError`。
  - PaddleOCR：显式参数 > 环境变量 > 默认值；默认模型为 `PaddleOCR-VL-1.8`；`PADDLE_OCR_URL` 覆盖 POST/轮询地址。
  - `build_cloud_extractors`：设置 `MINERU_API_KEY` / `PADDLE_OCR_API` 环境变量（monkeypatch）能分别构造出对应 extractor。

## 验收标准

1. `pixi run ruff check .`、`pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过；无真实网络调用。
3. `git status --short` 仅含本卡范围文件（`defaults/default_prompt.md`、`llm/{schema,prompt,review}.py`、`report.py`、`credentials.py`、`pipeline.py`、`extract/paddleocr_api.py`、`docs/guide/usage.md`、相关测试）。
4. 交付报告说明提示词适配要点与任何假设。

## 禁区

- 不改 `docs/prompts/default.txt`、`docs/design.md`、`docs/adr/`、`docs/tasks/`、`RULES.md`、`AGENTS.md`；不改 `cli.py`、`discover.py`、`events.py`、`config.py`、`extract/{base,local,cache,service,mineru_api}.py`、`llm/client.py`（如发现上游缺陷只在报告中说明）。
- 不新增依赖；不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**）；临时文件只放 `scratch/`。

## 交付报告格式（≤ 350 字）

完成事项、新增/修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（43 files）、`pytest -q` 345 passed；审阅适配后的 `default_prompt.md`（保留原判据、新增材料与能力边界、JSON 字段映射、A–D 分级、limitations）、`schema.py` / `prompt.py` / `credentials.py` / `pipeline.py` / `paddleocr_api.py` 改动与契约一致。接受的假设：MinerU base 固定官方地址；PaddleOCR 常量改为 `PADDLEOCR_DEFAULT_JOB_URL` / `PADDLEOCR_DEFAULT_MODEL`（默认 `PaddleOCR-VL-1.8`）。
