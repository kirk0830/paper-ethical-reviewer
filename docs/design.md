# 论文伦理审查工具 设计定稿（v1.0）

- 日期：2026-12-29
- 输入：已发表论文 PDF（正文 + SI，中英文，可能扫描件）
- 目标用户：课题组内部（Windows 10/11）
- 参考调研：`docs/research/ocr-options.md`、`docs/research/desktop-packaging.md`

## 1. 总体形态

- Python 3.12+ 单包，CLI 入口 `paper-review`，业务逻辑全部在 CLI。
- 技术栈：`typer`(CLI)、`httpx`(HTTP)、`pydantic`(模型/校验)、`pypdfium2`(本地 PDF)、`platformdirs`(路径)、`keyring`(凭据管理器)。
- 后续桌面前端（Tauri 2 + sidecar）：设置页写配置 / 拉起并监控 CLI / 渲染报告，不复制业务逻辑。
- 执行顺序：先 CLI 跑通 → 再 Tauri 壳 → 再打包分发。

## 2. 处理流程（单篇）

```
输入路径 → 发现/分组(discover) → 每 PDF 文本化(extract + sha256 缓存)
        → 拼装上下文(正文+SI, 文档分隔 + 页码锚点) → LLM 审查(single 或 map-reduce)
        → reports/<paper-id>/report.md + report.json + llm_raw.txt
```

## 3. 输入分组规则

`paper-review review <paths...>`

| 输入 | 解释 |
|---|---|
| 单个 PDF | 一篇论文 |
| 多个 PDF（多次参数或一次给多个） | 视为同一篇的正文 + SI；文件名含 `si / supporting / supplementary / 补充` → 角色 SI，其余第一份为正文，其余为 SI |
| 文件夹，直接含 PDF（平铺） | 一篇论文（全部 PDF） |
| 文件夹，无直接 PDF，仅二级子文件夹含 PDF | 批处理：每个子文件夹一篇，串行循环；`--batch` 可显式强制此模式 |
| 混合（既有 PDF 又有子文件夹）/ 更深嵌套 / 无 PDF | 报错退出 |

- 混合结构报错给出可操作指引：目录中同时存在 PDF 与子文件夹时无法判定结构，提示改用两种合法结构之一——① 正文与 SI 平铺放在同一目录（视为一篇论文）；② 根目录下每篇论文一个子文件夹（批量审查，子文件夹内平铺正文与 SI）。其余 discover 报错文案不变。

- PDF 内容相同（sha256 相同）自动去重。
- paper-id = 文件夹名（或正文文件名 stem，做文件名安全化） + `_` + 正文 sha256 前 8 位。

## 4. 文本化（OCR 层）

统一接口：`extract(pdf_path) -> Document(markdown, pages, meta)`。Markdown 中每页插锚点 `<!-- page: N -->`。

### 4.1 模式 `ocr.mode`

- `auto`（默认）：先本地 `pypdfium2` 直提文本层并做版面重排（双栏按坐标分栏）。
  - 逐页质量检测：有效字符数阈值、乱码/替换字符比例；**任一项不合格 → 整份 PDF 走云端 OCR**。
- `always`：全部走云端 OCR（高保真解析）。
- `local`：只用本地直提，不联网 OCR。

### 4.2 云端 OCR 后端（可切换，主备有序）

- 主：**MinerU.net 精准解析 API**（Bearer token；异步提交→轮询→下载 zip；取 `full.md` + `content_list.json`；`is_ocr=true`）。
  - 限制：单文件 ≤200 页 / ≤200MB；超限用 pypdfium2 按页拆分后分别提交并合并 Markdown。
  - 免费额度：约 1000 页/日高优先级（以官网为准）。
- 备：**PaddleOCR 官网 API**（免费约 20000 页/日；具体接口细节实现时以官方文档为准）。
- 主后端失败（鉴权/配额/网络重试仍失败）时自动降级到备选后端；均失败则报错该篇失败。

### 4.3 本地 OCR 插件

- MinerU 4.5.6 本地版作为后期可选插件按需下载到 `%LOCALAPPDATA%`，不进基础安装包，v1 不实现。

### 4.4 幂等缓存

- 目录：`%LOCALAPPDATA%\paper-ethical-reviewer\cache\extract\<pdf_sha256>\<backend>-<backend_version>\`
- 内容：`document.md`、`meta.json`（pages、backend、版本、耗时、告警、created_at）。
- 键 = PDF 内容 sha256 + 后端名与版本 + 关键参数；命中直接复用，重新 OCR 不再发生。
- 写入用临时目录 + 原子改名；`--no-cache` 忽略缓存强制重抽。

## 5. LLM 审查

- 协议：OpenAI 兼容 `/chat/completions`（`base_url` + `api_key` + `model` + 可选 `reasoning_effort` + 可选 `max_tokens`）。
- 仅传显式配置的字段：`reasoning_effort` 非空才传；默认不传 `temperature`；`max_tokens` 未设置（空/0）不传（跟随服务端默认）。
- 输出上限参数化（ADR-0019）：`[llm] max_tokens`（可选正整数，0 = 未设置）→ CLI `--max-tokens` / 环境变量 `PAPER_REVIEW_LLM_MAX_TOKENS`，优先级 CLI > env > 配置。设置后 single/map-reduce 各批次首次调用显式携带；推理模型 reasoning token 计入该额度。恢复链（加大预算重发 16000、合并、修复）不受此上限束缚，维持 ADR-0016 契约。
- 提示词注入：
  - system 消息（工具固定）：输出 JSON 结构约束 + 证据引用规则（只可引用给定文本、标注文档与页码锚点）。
  - user 消息：审查标准（默认 `defaults/default_prompt.md`，`--prompt-file` / `--prompt` 覆盖）+ 分隔 + 论文全文（含 `<<<DOC role=main file=...>>>` 标记与页码锚点）。
- 长文处理（map-reduce）：
  - 估算 token 超出 `llm.context_window - 输出预留` 时启用。
  - 按文档/章节标题切块（超长章节定长切分、带少量重叠）→ 每块同提示词审查得部分问题 → 一次 LLM 合并（只去重合并、禁止新增问题）；合并解析失败则确定性并集兜底。
  - `report.json` 的 `run.mode` 记录 `single` / `map-reduce`。
- 结构化输出（ADR-0021）：首选 `response_format={"type":"json_schema","json_schema":{"name":"paper_ethical_review_result","strict":true,"schema":<schema 1.1 JSON Schema>}}`（schema 表达与 pydantic 模型等价：所有对象 `additionalProperties:false` 且列出全部必需字段）；若网关以 400/422 拒绝（拒图错误除外），逐级回退 `{"type":"json_object"}`，再被拒则回退为不传 `response_format`，降级对同一客户端后续调用保持。解析器剥离代码块围栏并提取首个 JSON 对象。截断与不完整 JSON 恢复链（ADR-0016）：加大预算重发（不带坏输出，`max_tokens=16000`）→ 降批二分（至单页/最小文本块，子批结果本地确定性合并）→ `partialjson` 逐条抢救（抢救结果 limitations 明示丢弃条数与漏报风险，且不写批次检查点）。仍失败则将原文存入 `llm_raw.txt`。
- 单一摄入与嵌套上移（ADR-0020 / ADR-0021）：single / map-reduce / merge / repair 全部经同一 `ingest_review_json`（canonicalize 嵌套上移 → schema 1.1 严格校验）：`issues`/`limitations` 嵌在 `verdict` 内且顶层缺失时无损上移（复用 `_normalize_nested_batch_result`），上移成功视同干净结果、不重发不抢救；顶层或 `verdict` 内额外键仍按 `extra=forbid`（TASK-009）判失败并走重发/抢救。抢救标注按原因区分 `length`（长度截断）与 `structure`（结构不符合约定 schema）：report.md 总结行与 report.json limitations 文本按原因措辞（见 §6），事件 additive 携带 `salvage_cause`（见 §8）。恢复链顺序、重发预算 16000 与批次检查点 key 构成不变。
- 批次容错与部分交付（ADR-0016）：单批失败不中断后续批次；≥1 个批次有结果时生成 `report.json`/`report.md`/`llm_raw.txt`，`limitations` 与 `run.partial`/`failed_batches` 标出未覆盖页集，该篇仍记 `failed`（退出码 1，先发 `report_written` 再发 `paper_failed(partial=true)`）；全部批次失败才不出报告但落盘 `llm_raw.txt`。`merge` 网络失败或过大回退确定性合并。400 须含图像关键词且无上下文超长词才判拒图。
- 批次检查点（ADR-0016）：干净顶层批结果原子写入 `<cache_root>/review_batches/<key>.json`（key 含 PDF sha256、页集、图像/模型/effort/提示/批次上下文哈希，不含密钥）；成功后保留，超 200MB 按 mtime LRU 清理；`--no-cache` 不读不写。命中不计入当次 `usage`，另计 `cache_hits`/`cached_tokens`。
- 重试：网络/5xx/429 指数退避，最多 `max_retries` 次；超时 `timeout_s`。

## 6. 输出

目录 `reports/<paper-id>/`（`--out` 可改）：

- `report.json`（schema 1.1，ADR-0005）：
```json
{
  "schema_version": "1.1",
  "paper": {"id": "...", "documents": [{"file": "main.pdf", "role": "main", "sha256": "..."}]},
  "verdict": {"risk_level": "high|medium|low|none", "summary": "..."},
  "issues": [{
    "category": "...", "severity": "critical|major|minor", "evidence_grade": "A|B|C|D", "title": "...",
    "description": "...", "evidence": [{"document": "main.pdf", "location": "p.5 Fig.3", "quote": "..."}],
    "rationale": "...", "suggestion": "..."
  }],
  "limitations": ["无法执行代码复算", "..."],
  "run": {"model": "...", "reasoning_effort": "...", "prompt_sha256": "...", "mode": "single|map-reduce",
          "usage": {"prompt_tokens": 0, "completion_tokens": 0}, "duration_s": 0,
          "extraction": [{"file": "main.pdf", "backend": "pypdfium2|mineru-api|paddleocr-api", "cache_hit": false, "pages": 0}]}
}
```
- `risk_level` 语义：high=有值得正式调查的强异常证据；medium=重要疑点待核实；low=可疑但多种解释；none=未发现。
- `severity`（影响程度）：critical=直接影响核心结论；major=影响重要结果；minor=局部展示问题。
- `evidence_grade`（证据强度）：A=已直接复核的客观矛盾；B=较强异常证据待核实；C=可疑但多种解释；D=经核查可合理解释。
- `limitations`：因材料/工具限制未能执行的检查（如无源数据无法复算、无图像像素无法取证、无联网无法检索 PubPeer/撤稿记录），由模型如实填写。
- `report.md`：由 `report.json` 渲染（结论 → 按严重度排序的问题及证据等级/证据/建议 → 审查局限与未完成检查 → 运行元信息）。
- 抢救措辞区分（ADR-0020）：`report.md` 的 `- 总结：...` 行（由 `verdict.summary` 渲染）与 `report.json` 的 `limitations` 按抢救原因区分：长度截断抢救保留「模型输出未完整生成/未完整闭合」类表述；结构抢救使用「模型输出结构不符合约定 schema，经嵌套上移与容错抢救保留条目」类表述，不得再统称未完整生成。
- `llm_raw.txt`：模型原始返回。
- 报告导出（ADR-0017 §4/§6，CLI 选项见 §8）：`--export-in-place`（仅目录输入）把每篇 `report.md` 副本写入其源文件夹，文件名 `paper-ethical-review-<YYYYMMDD-HHMMSS>.md`；`--export-dir DIR`（仅单文件输入）写入 DIR，文件名 `<安全化正文stem>-ethical-review-<YYYYMMDD-HHMMSS>.md`。时间戳为报告生成时刻本地时间；同名冲突追加 `-2`、`-3` 后缀；stem 安全化沿用 discover 的 `_sanitize_name`。仅导出 `report.md`，partial 报告同样导出；全批失败（无 `report.md`）不导出、不发事件。导出写入失败（只读、无权限、路径失效等）不影响留底，发 `export_fallback`，该篇仍记成功且不中断后续篇。

## 7. 配置与凭据

- 配置文件：`%APPDATA%\paper-ethical-reviewer\config.toml`（`--config` 可指定）。

```toml
[llm]
base_url = ""
model = ""
reasoning_effort = ""      # 空 = 不传
context_window = 128000
timeout_s = 600
max_retries = 3
max_tokens = 0             # 0 = 不传（服务端默认）；正整数 = 首次调用输出上限

[ocr]
mode = "auto"              # auto | always | local
cloud_provider = "mineru"  # mineru | paddleocr
fallback_provider = "paddleocr"   # 空字符串禁用降级

[paths]
output_dir = "reports"
cache_dir = ""             # 空 = LOCALAPPDATA 默认
```

- 凭据（Windows 凭据管理器，服务名 `paper-ethical-reviewer`；环境变量兜底按顺序）：
  - `llm.api_key`：`OPENAI_API_KEY` → `PARATERA_QIAO_API`
  - `ocr.mineru.token`：`MINERU_API_TOKEN` → `MINERU_API_KEY`
  - `ocr.paddleocr.api_key`：`PADDLEOCR_API_KEY` → `PADDLE_OCR_API`
- 其他环境变量：`llm.base_url` 为空时回退 `PARATERA_MAAS_URL`；PaddleOCR 读取 `PADDLE_OCR_URL`（完整 job 地址，默认官方 `https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`）与 `PADDLE_OCR_MODEL`（默认 `PaddleOCR-VL-1.8`）；显式构造参数优先于环境变量。MinerU API base 固定官方 `https://mineru.net/api/v4`。
- 命令行覆盖：`--base-url --model --reasoning-effort --max-tokens --api-key`（仅本次运行生效，不落盘；`--max-tokens` 须为正整数）。
- `--cert` 与缓存目录（ADR-0016）：`review --cert FILE.cert` 直接解密便携证书注入 LLM（含 selected_effort/context_window）与 OCR 凭据到内存配置（空字段不覆盖），优先级为 config/env 之上、`--base-url` 等显式命令行参数之下；不写环境变量、不落盘、不打印密钥。缓存根目录优先级 `--cache-dir` > `PAPER_REVIEW_CACHE` > `paths.cache_dir` > 默认用户缓存目录，作用于 OCR 缓存、取证缓存、页面 PNG 渲染缓存与批次检查点。
- 会话环境变量覆盖（桌面壳注入，ADR-0006/0008）：`PAPER_REVIEW_LLM_BASE_URL / _API_KEY / _MODEL / _REASONING_EFFORT / _CONTEXT_WINDOW / _MAX_TOKENS`（仅非空生效；`_CONTEXT_WINDOW` 解析为正整数覆盖 `llm.context_window`，影响 map-reduce 分段；`_MAX_TOKENS` 仅接受正整数覆盖 `llm.max_tokens`，非法值忽略）。优先级：命令行参数 > 会话环境变量 > config.toml/凭据管理器/服务商环境变量。
- OCR 会话环境变量覆盖（ADR-0009）：`PAPER_REVIEW_OCR_MODE / _CLOUD_PROVIDER / _FALLBACK_PROVIDER（none=禁用降级）/ _MINERU_TOKEN / _PADDLEOCR_API_KEY / _PADDLEOCR_URL / _PADDLEOCR_MODEL`，仅非空生效，凭据覆盖优先于凭据管理器与服务商环境变量。
- 可移植证书（ADR-0009）：`paper-review cert export --out F` 从桌面 settings.dat 组装 payload 并以 AES-256-GCM（K=SHA256("paper-ethical-reviewer-cert-v1")）加密为 `.cert`；桌面导入/卸载证书；导入后 API 输入框只读显示「已通过证书进行配置」。

## 8. CLI 界面

```
paper-review review <paths...> [--out DIR] [--prompt-file F | --prompt TEXT]
                  [--ocr auto|always|local] [--no-cache] [--batch]
                  [--export-dir DIR | --export-in-place]
                  [--cache-dir DIR] [--cert FILE.cert]
                  [--config F] [--events -|FILE]
                  [--base-url URL --api-key KEY --model M --reasoning-effort E]
                  [--max-tokens N]
paper-review extract <pdf> [--ocr ...] [--out DIR] [--cache-dir DIR] [--no-cache]
paper-review config set <dotted.key> <value>
paper-review config set-key <llm.api_key|ocr.mineru.token|ocr.paddleocr.api_key> [--stdin]
paper-review config show
paper-review config test        # 最小请求验证 LLM 连通与鉴权（extract 见上）
paper-review --version / --help
```

### 事件流（给 GUI）

- `--events -`：stdout 仅输出 NDJSON（每行一个 JSON 进度事件），人类日志走 stderr；GUI 恒带此参数。
- 事件：`run_started` / `paper_started`(paper_id, source_name, source_dir, files) / `extract_started` / `extract_finished`(backend, cache_hit, pages) / `llm_started`(mode, attempt) / `llm_finished`(usage) / `report_written` / `report_exported`(paper_id, path) / `export_fallback`(paper_id, reason) / `paper_finished`(status) / `paper_failed`(error) / `run_finished`(ok, failed)。
- 导出事件（ADR-0017 §6）在 `report_written` 之后发：导出副本写入成功发 `report_exported`（`path` 为导出文件绝对路径），失败回退发 `export_fallback`。`paper_started` 的 `source_dir` 为每篇源目录绝对路径、`source_name` 为来源名（文件夹名或正文 stem）。
- 批次进度事件（ADR-0016）：`llm_plan`(mode, batches) / `batch_started`(index,total,document,pages) / `batch_progress`(index,total,phase,detail,...) / `batch_finished`(index,total,status,pages,issues，status∈ok|cached|salvaged|failed) / `merge_started` / `merge_finished`。`paper_failed` 在部分交付时带 `partial=true` 与 `report_dir`，且位于 `report_written` 之后。
- 抢救原因事件字段（ADR-0020，additive）：`batch_finished`（status=`salvaged`）与 `batch_progress`（phase=`salvage`）携带 `salvage_cause`（`length`|`structure`）；single 模式发生抢救时 `llm_finished` 附带 `salvage_cause`。既有字段语义不变。
- stdout 强制 UTF-8（Windows 控制台默认 GBK 需处理）。
- 取消：stdin 写入 `{"cmd":"cancel"}`；壳侧兜底 `taskkill /PID <pid> /T /F`（PyInstaller onedir 可能有子进程）。
- 退出码：0 全部成功；1 存在篇失败；2 参数/配置错误（含 `--export-dir` / `--export-in-place` 同传或与输入类型不匹配）；130 用户取消。

## 9. 代码结构

开发环境：pixi 管理（`pixi.toml`，Python 3.12）；代码风格：Google Python Style Guide + ruff（80 列）。

```
E:\paper-ethical-reviewer\
  pyproject.toml  pixi.toml  README.md
  docs/design.md  docs/research/*.md  docs/tasks/*.md
  src/paper_ethical_reviewer/
    cli.py config.py credentials.py discover.py events.py pipeline.py report.py
    extract/  base.py local.py mineru_api.py paddleocr_api.py cache.py
    llm/      client.py prompt.py schema.py review.py
    defaults/ default_prompt.md
  tests/
  desktop/            # 后期：Tauri 2 + sidecar
```

## 10. 桌面壳（后期，已定 Tauri 2 + sidecar）

- Python CLI 用 PyInstaller **onefile** 打成 `paper-review.exe`（ADR-0014 工程裁定：externalBin 只挂单文件；onedir 须整目录作 resources 并扩展 find_cli，为备选），按 target triple 重命名挂 `bundle.externalBin`；壳 spawn `paper-review review ... --events -`。
- 已知坑与对策：capabilities 里声明 shell 权限且参数按数组传；`--noconsole` / `CREATE_NO_WINDOW` 防黑框；取消用 `taskkill /T /F` 杀进程树；`PYTHONUTF8=1`。
- 设置页通过 `config set` / `config set-key --stdin` 写配置与凭据管理器，不在前端重复实现。
- **最终实现方案（ADR-0006）**：Rust 后端用 `std::process::Command` 直接 spawn CLI；「设置」为按钮弹出的模态页，字段含 Base URL、API Key、支持模型列表、reasoning effort 支持档位（`low/medium/high/xhigh/max` 多选）与本次档位；设置加密保存在 `%APPDATA%\paper-ethical-reviewer\settings.dat`（Windows DPAPI，缺失时启动创建）；点击「解析」/「审查」时把当前设置以环境变量 `PAPER_REVIEW_LLM_BASE_URL / PAPER_REVIEW_LLM_API_KEY / PAPER_REVIEW_LLM_MODEL / PAPER_REVIEW_LLM_REASONING_EFFORT` 注入 CLI 子进程；CLI 优先级：命令行参数 > `PAPER_REVIEW_LLM_*` > config.toml / 凭据管理器 / 服务商环境变量（§7）。
- **界面视觉与交互（ADR-0007，取代 ADR-0006 §6 的视觉/布局部分）**：Quiet workspace 浅色基线 + 深色模式（CSS 令牌切换，localStorage 持久化）；顶栏（品牌 + 主题切换 + 设置）；主区两栏——左栏运行控制（论文输入卡片 + 开始审查/仅解析文本/取消 + 运行状态卡片：状态徽章、三步进度条、明细），右栏标签页（审查报告 / 运行日志）；报告经 marked + DOMPurify 渲染为排版化 HTML（72ch 阅读列、严重度徽章、风险徽章），不再用 `<pre>` 原文；窄于 980px 退化单列；dev-only mock 桥支持纯浏览器预览。后端契约不变。
- **按模型设置与主页联动（ADR-0008，取代 ADR-0006 §5 数据结构、扩展 ADR-0007）**：思考强度与上下文窗口（200K/400K/1M，默认 400K）下沉为每个模型属性，模型单独保存；仅支持一个供应商（Base URL 保持显示、API Key 密码态）；设置页「已添加」模型表格（名称/思考强度胶囊/上下文胶囊/编辑删除）+ 添加模型小页面（代号/思考强度多选/高级选项折叠上下文窗口，左下保存与清空）；主页左栏「模型与参数」卡片三级联动下拉（模型→思考强度→上下文窗口）；上下文窗口经新增 `PAPER_REVIEW_LLM_CONTEXT_WINDOW` 贯通 CLI；主页底部状态栏（红/黄/绿状态灯 + 状态文字 + 灰色斜体开发者署名）。
- **证书/OCR/教程（ADR-0009）**：可移植 `.cert`（AES-256-GCM 内嵌密钥）经 CLI `cert export` 导出、桌面导入/卸载；设置新增 OCR 节（凭据+主备+模式）经 `PAPER_REVIEW_OCR_*` 注入运行时生效；导入后 API 框只读「已通过证书进行配置」+「卸载证书」出口；设置内灰色下划线链接开三 tab API 配置教程（LLM/PaddleOCR/MinerU）；移除 DeepSeek 等供应商 hardcode，全新安装为未配置态。
- **报告导出与留底目录（ADR-0017，TASK-049）**：① 设置页「报告留底目录」只读展示 `%APPDATA%\paper-ethical-reviewer\reports` +「打开文件夹」按钮，说明「所有审查报告均自动留底于此（report.md / report.json / llm_raw.txt），需要时自取」；不新增开关。② 操作页「报告导出」checkbox（默认不勾选，持久化 `Settings.export_enabled` / `export_dir`，旧 settings.dat 缺键按默认 `false`/`""` 迁移）；勾选后显示导出目录输入框 +「浏览」；输入路径经 `path_kind` 判定为单文件（或不存在）时路径框可编辑（placeholder「设置导出目录」），为文件夹时路径框与浏览按钮 disabled（placeholder「报告将自动保存在对应文件夹中」）；`start_review` 用 `std::fs::metadata` 判定输入类型，`export_enabled` 时文件输入注入 `--export-dir <export_dir>`（`export_dir` 为空则不注入，视为未启用导出）、目录输入注入 `--export-in-place`。③ 新 Tauri 命令：`path_kind(path)`（返回 `file`/`dir`/`missing`，前端输入变化防抖 250ms 调用）、`open_folder(path)`（仅校验路径存在且为目录后以 `explorer.exe` 打开，非法路径报错；不得执行任意命令）、`get_reports_dir()`（返回留底目录绝对路径，供设置页展示与打开）。④ 事件：`report_exported` 状态行「报告已导出：<path>」；`export_fallback` 状态行警示「导出失败（<reason>），报告已留底于留底目录」并弹错误 toast，不影响运行状态与成功判定。⑤ 批量汇总表、右列手动「显示报告」与批量模式关闭自动展示由 TASK-050 承接。
- **批量汇总表与固定高度独立滚动（ADR-0017 §7，TASK-050 / TASK-050-fix）**：批量审查（`run_started.count > 1`）时右列顶部渲染四列汇总表（文件夹名称 / 审查状态 / 显示报告 / 打开文件夹）：状态列文案镜像状态行并随事件实时刷新，固定列宽、状态单元格内横向溢出滚动；「显示报告」在该篇 `report_written` 后启用，点击调用 `read_report_markdown` 切换该篇报告（批量时 `report_written` 不自动覆盖报告区，默认提示「点击表格中的『显示报告』查看对应报告」）；「打开文件夹」调用 `open_folder` 打开该篇 `source_dir`。批量时进度带标题显示当前篇名（`paper_started` 驱动），定位为单篇进度，全局批次结果仍由状态行承担；单篇模式行为不变。高度稳定：`#panel-report` 改 flex 纵向布局且自身不滚动，表格容器 `#batch-table-wrap` 为 `flex:none`、`max-height:14rem`、`overflow-y:auto` 独立纵向滚动（表头在容器内 sticky），报告浏览区（`#report-empty` / `#report-batch-empty` / `#report-view` 包于 `#report-scroll`）占右列剩余高度、`flex:1; min-height:0; overflow-y:auto` 独立纵向滚动，二者互不影响；行数或报告长度变化不引起右列以外板块位移。
- **长论文稳定性配套（ADR-0016）**：① 进度带 map-reduce 时动态渲染为 `文本抽取 → 审查（1/n）…审查（n/n） → 合并 → 报告生成`（`llm_plan` 触发替换；`batch_progress` 阶段二分/重试只改状态行不增删节点；某批 `failed` 显示 error 节点但后续批次继续；单行固定高度横向滚动并平滑跟随当前批）；`report_written` 后遇 `paper_failed(partial=true)` 保留已加载报告与已完成节点，状态行提示部分完成且运行记失败。② `Settings` 增 `cache_dir`（默认空）与 `cache_dir_prompted`（新建默认 false 弹首次选目录框，老用户升级旧 settings.dat 缺省置 true 不打扰）；Rust spawn 时非空注入 `PAPER_REVIEW_CACHE`；首次启动弹窗用已有 `@tauri-apps/plugin-dialog` 浏览目录，设置页亦提供缓存目录编辑；导入 `.cert` 不清空用户 `cache_dir`。③ `tauri.conf.json` `bundle.windows.nsis` 设 `languages=["SimpChinese"]`、`displayLanguageSelector=false`（安装/卸载纯简体中文、不弹语言框），不改 `productName`。④ 版本号升至 `0.1.1`，验收通过后推 tag `v0.1.1` 触发 GitHub Release。⑤ 真实测试在用户已关闭系统环境变量前提下，一律走 `--cert` 或桌面导入证书（`dist/handoff/paper-ethical-reviewer.cert`），严禁重读系统密钥，总真实运行 3–5 次。
- **设置选项卡、max_tokens 设置与组间分割线（ADR-0018 / ADR-0019，TASK-052 / TASK-056）**：设置模态改为左侧四选项卡（通用设置 / 主模型配置 / OCR模型配置 / 高级审查），选项卡内不同设置组之间以全宽分割线分隔；主模型配置新增「输出额度」组，含「max_tokens（最大token输出量）」textbox 与旁边帮助信息。`Settings` 增 `max_tokens`（默认 `""`，旧 settings.dat 缺键按 `""` 迁移或旧版迁移），校验空或正整数，空不注入、非空经 `PAPER_REVIEW_LLM_MAX_TOKENS` 注入 CLI，非法输入给字段错误；mock 桥同步字段。内部记录（TASK-055 实测口径）：经典值 4096–8192 仅为经验参考（非端点实测），推理模型思考 token 计入本额度；本端点 DeepSeek-V4.1-Flash-1214（Paratera）实测上限 393216，超出后服务端返回 HTTP 200、响应体 `null`（无报错文本），客户端报「LLM 响应不是 JSON 对象」；留空跟随服务端默认（实测仅知下界 ≥1735 tokens）；不得断言短样本截断抢救由 max_tokens 默认值导致（实测主因是输出结构不符合严格 schema）。以上实测事实仅作内部存档；TASK-060 起用户可见帮助信息只保留可操作指引（控制单次回复最大 token 数、含推理思考、留空跟随服务端默认、4096–8192 一般足够、思考强度高可调大至 16000、过大可能超出模型上限），不展示端点/模型/上限数值/响应形态/抢救机制。导出提示文案统一为「仅导出审查报告到指定目录；report.json / llm_raw.txt 只留底不导出。」

- **使用向导（ADR-0018 §3，TASK-054）**：顶栏按钮顺序为 [夜晚模式] [使用向导] [关于] [设置]；「使用向导」弹出三横向选项卡图文模态「简单模式（仅正文PDF）」「经典模式（正文PDF+SI）」「高级模式（批量审查）」。模态固定高度、选项卡下方内容区独立纵向滚动（切卡重置滚动位置）；每卡含适用场景与术语定义（SI=补充材料）、输入结构要求（平铺文件夹=一篇、仅含子文件夹的根目录=批量、混合结构报错指引示例）、操作步骤、导出与留底行为说明（仅导出审查报告副本、report.json / llm_raw.txt 只留底、三件套自动留底于留底目录、文件夹/批量输入锁定导出目录并就地写入），高级模式另含批量汇总表用法与导出落盘目录示例（示例路径，TASK-060 去内部化）；配 3–5 张截图（`desktop/src/assets/guide/`，由 TASK-053 演示数据采集并经 Vite import 入库，懒加载），界面固定注明「截图为演示数据」。

## 11. 待续项

- 正式审查提示词：用户版本位于 `docs/prompts/default.txt`，适配版见 `defaults/default_prompt.md`（ADR-0005）；真实服务冒烟后再按效果迭代。
- Tauri 壳界面视觉与交互已定（ADR-0007，TASK-013 实施）；WebView2 安装模式、签名与更新、打包分发（PyInstaller sidecar + NSIS）仍待后续任务。
