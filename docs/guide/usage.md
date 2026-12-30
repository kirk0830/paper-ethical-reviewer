# paper-review 使用指南

本文档说明 `paper-review` 命令行工具（学术论文伦理审查）的安装、配置、密钥管理、常用命令、事件流、退出码与报告格式。

## 1. 环境安装（pixi）

本项目用 [pixi](https://pixi.sh) 管理 Python 3.12 环境与依赖。

```bash
# 安装 pixi 后，在仓库根目录执行
pixi install
pixi run paper-review --help
pixi run paper-review --version
```

所有 Python 命令统一经 `pixi run` 执行，例如：

```bash
pixi run pytest -q
pixi run ruff check .
```

## 2. 配置与密钥

### 2.1 配置文件

配置文件为 TOML，不含任何密钥。默认路径由 `platformdirs` 计算（Windows 上位于 `%LOCALAPPDATA%\paper-ethical-reviewer\` 下的 `config.toml`），可用 `--config FILE` 指定其它路径。

```toml
[llm]
base_url = "https://api.example.com/v1"
model = "your-model"
reasoning_effort = ""       # 空 = 请求中不传该字段
context_window = 128000
timeout_s = 600
max_retries = 3

[ocr]
mode = "auto"               # auto | always | local
cloud_provider = "mineru"   # mineru | paddleocr
fallback_provider = "paddleocr"  # 空字符串表示禁用降级

[paths]
output_dir = "reports"
cache_dir = ""              # 空 = 平台默认缓存目录
```

常用配置子命令：

```bash
pixi run paper-review config show
pixi run paper-review config set llm.base_url https://api.example.com/v1
pixi run paper-review config set llm.model your-model
pixi run paper-review config set llm.reasoning_effort high
pixi run paper-review config set ocr.mode auto
pixi run paper-review config set paths.output_dir reports
```

### 2.2 密钥设置

密钥只保存在 Windows 凭据管理器（服务名 `paper-ethical-reviewer`）或环境变量中，不写入配置文件与报告。

| 密钥名 | 用途 | 环境变量兜底（按顺序取第一个非空） |
|---|---|---|
| `llm.api_key` | LLM 服务 API Key | `OPENAI_API_KEY` → `PARATERA_QIAO_API` |
| `ocr.mineru.token` | MinerU 云端 OCR token | `MINERU_API_TOKEN` → `MINERU_API_KEY` |
| `ocr.paddleocr.api_key` | PaddleOCR 云 API Key | `PADDLEOCR_API_KEY` → `PADDLE_OCR_API` |

其他环境变量（不写入配置文件）：

| 环境变量 | 用途 | 说明 |
|---|---|---|
| `PARATERA_MAAS_URL` | LLM base URL 兜底 | `llm.base_url` 为空时使用；仍为空则报配置错误 |
| `PARATERA_QIAO_API` | LLM API Key 兜底 | 见上表第二顺位 |
| `MINERU_API_KEY` | MinerU token 兜底 | 见上表第二顺位；MinerU API base 固定为官方 `https://mineru.net/api/v4`，`MINERU_BASE_URL` 不使用 |
| `PADDLE_OCR_API` | PaddleOCR API Key 兜底 | 见上表第二顺位 |
| `PADDLE_OCR_URL` | PaddleOCR 完整 job 地址 | 默认 `https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`；显式构造参数优先 |
| `PADDLE_OCR_MODEL` | PaddleOCR 模型名 | 默认 `PaddleOCR-VL-1.8`；显式构造参数优先 |

优先级：系统凭据管理器 > 环境变量兜底链（按表中顺序）> 常量默认值（仅 PaddleOCR 地址与模型）。

写入系统凭据管理器（不回显）：

```bash
# 交互式输入
pixi run paper-review config set-key llm.api_key
# 从标准输入读取（适合脚本；注意不要把密钥写入历史文件或日志）
echo "$MY_KEY" | pixi run paper-review config set-key llm.api_key --stdin
pixi run paper-review config set-key ocr.mineru.token
pixi run paper-review config set-key ocr.paddleocr.api_key
```

`config show` 只显示各密钥"已配置/未配置"，不显示密钥值。也可直接设置上述环境变量作为兜底（凭据管理器优先）。

### 2.3 会话环境变量覆盖（桌面壳注入）

桌面壳拉起 CLI 子进程时，会通过环境变量注入本次会话的 LLM 配置（不落盘）。`review` 与 `config test` 均会读取以下环境变量：

| 环境变量 | 覆盖的配置项 | 说明 |
|---|---|---|
| `PAPER_REVIEW_LLM_BASE_URL` | `llm.base_url` | 空串或纯空白不生效 |
| `PAPER_REVIEW_LLM_API_KEY` | LLM 密钥 | 优先于凭据管理器与服务商环境变量；不写入文件/日志 |
| `PAPER_REVIEW_LLM_MODEL` | `llm.model` | 空串或纯空白不生效 |
| `PAPER_REVIEW_LLM_REASONING_EFFORT` | `llm.reasoning_effort` | 空串或纯空白不生效 |
| `PAPER_REVIEW_LLM_CONTEXT_WINDOW` | `llm.context_window` | 正整数 token 数；影响单次调用与 map-reduce 分段判定（`total <= context_window`）；空串、纯空白、非法整数或非正数不生效（不报错） |
| `PAPER_REVIEW_OCR_MODE` | `ocr.mode` | `auto` / `always` / `local`；非法值忽略并保留原值 |
| `PAPER_REVIEW_OCR_CLOUD_PROVIDER` | `ocr.cloud_provider` | `mineru` / `paddleocr`；非法值忽略并保留原值 |
| `PAPER_REVIEW_OCR_FALLBACK_PROVIDER` | `ocr.fallback_provider` | `mineru` / `paddleocr`；值 `none` 表示禁用降级（置为空串）；非法值忽略并保留原值 |
| `PAPER_REVIEW_OCR_MINERU_TOKEN` | MinerU token | 凭据覆盖；优先于凭据管理器与服务商环境变量；不写入文件/日志 |
| `PAPER_REVIEW_OCR_PADDLEOCR_API_KEY` | PaddleOCR API Key | 凭据覆盖；优先于凭据管理器与服务商环境变量；不写入文件/日志 |
| `PAPER_REVIEW_OCR_PADDLEOCR_URL` | PaddleOCR job 地址 | 优先于 `PADDLE_OCR_URL` 与内置默认地址；空串不生效 |
| `PAPER_REVIEW_OCR_PADDLEOCR_MODEL` | PaddleOCR 模型名 | 优先于 `PADDLE_OCR_MODEL` 与内置默认模型；空串不生效 |

OCR 环境变量同样仅非空生效（空串或纯空白保留原值），`review` 与 `extract` 均会读取。OCR 侧优先级（高 → 低）：

1. **命令行参数**：`review` / `extract` 的 `--ocr`；
2. **`PAPER_REVIEW_OCR_*` 会话环境变量**：上表七个变量（凭据与地址/模型覆盖）；
3. **config.toml / 系统凭据管理器 / 服务商环境变量**：配置文件取值、凭据管理器中的 `ocr.mineru.token` / `ocr.paddleocr.api_key`、以及兜底环境变量（`MINERU_API_TOKEN`、`MINERU_API_KEY`、`PADDLEOCR_API_KEY`、`PADDLE_OCR_API`、`PADDLE_OCR_URL`、`PADDLE_OCR_MODEL`）。

完整优先级（高 → 低）：

1. **命令行参数**：`review` 的 `--base-url` / `--model` / `--reasoning-effort` / `--api-key`（仅 `review` 有；`config test` 不接受这些参数）；
2. **`PAPER_REVIEW_LLM_*` 会话环境变量**：上表五个变量；
3. **config.toml / 系统凭据管理器 / 服务商环境变量**：配置文件取值、凭据管理器中的 `llm.api_key`、以及兜底环境变量（`PARATERA_MAAS_URL`、`OPENAI_API_KEY`、`PARATERA_QIAO_API` 等）。

```bash
# 示例：仅本次运行经环境变量注入 LLM 配置
PAPER_REVIEW_LLM_BASE_URL=https://api.example.com/v1 \
PAPER_REVIEW_LLM_API_KEY=sk-xxx \
PAPER_REVIEW_LLM_MODEL=my-model \
PAPER_REVIEW_LLM_REASONING_EFFORT=high \
PAPER_REVIEW_LLM_CONTEXT_WINDOW=400000 \
pixi run paper-review review paper.pdf
```

### 2.4 连通性测试

```bash
pixi run paper-review config test
```

发送一次最小 chat 请求验证 LLM 连通与鉴权。成功打印模型与 token usage 并退出 0；缺少 `base_url`/`model` 或 LLM 密钥退出 2；请求失败（网络、鉴权等）退出 1。

### 2.5 可移植证书：导出与检查（`cert`）

`paper-review cert` 用于把桌面壳当前保存的 LLM + OCR 全量配置（含密钥）打包为一个可跨机器解密的 `.cert` 文件，便于随安装包分发给组内同事；桌面壳后续提供「导入证书」入口。

```bash
# 导出：默认读取桌面设置 %APPDATA%\paper-ethical-reviewer\settings.dat
pixi run paper-review cert export --out my-config.cert

# 指定其它设置文件路径
pixi run paper-review cert export --out my-config.cert --settings D:\path\settings.dat

# 检查：解密并打印脱敏结构（api_key/token 显示为 ***，不打印真值）
pixi run paper-review cert inspect --file my-config.cert
```

- `cert export`：读取并解密桌面设置（Windows DPAPI，只读不写）→ 组装 `schema=1` 载荷（`llm` 与 `ocr` 全量，缺失 OCR 字段用默认 `auto`/`mineru`/`paddleocr`/空凭据）→ AES-256-GCM 加密 → 原子写出 `--out`；成功打印路径与脱敏摘要；设置文件缺失或解密失败退出 2。
- `cert inspect`：校验格式并解密后打印脱敏 JSON（所有 `api_key`/`token` 字段显示为 `***` 或空串）；文件不存在、magic 不符、被截断/篡改或载荷非法退出 2。
- 二进制格式（与桌面壳 Rust 侧互通）：`magic(8B = "PERCERT\x01") || nonce(12B 随机) || ciphertext||tag(16B)`；AES-256-GCM，AAD = magic；密钥为 `SHA-256(b"paper-ethical-reviewer-cert-v1")` 的 32 字节摘要；明文为 UTF-8 JSON，`schema=1`，包含 `llm{base_url,api_key,models,selected_model,selected_effort,selected_context_window}` 与 `ocr{mode,cloud_provider,fallback_provider,mineru{token},paddleocr{api_key,url,model}}`。
- **提醒**：证书内含 LLM 与 OCR 密钥（仅为内嵌密钥的混淆性加密，防随意直读，非强对抗保护）。请只通过可信渠道发给需要的同事，**切勿外传**，不要上传网盘、公开仓库或聊天群；一旦外泄，请立即到服务商控制台吊销并更换密钥后重新导出。

## 3. 审查论文：`review`

```text
paper-review review <paths...> [--out DIR] [--prompt-file F | --prompt TEXT]
                    [--ocr auto|always|local] [--no-cache] [--batch]
                    [--cache-dir DIR] [--cert F]
                    [--config F] [--events -|FILE]
                    [--base-url URL] [--api-key KEY] [--model M]
                    [--reasoning-effort E]
```

### 3.1 输入与分组

- **单篇（多个文件）**：传入同一篇论文的正文与补充材料（SI）PDF；文件名含 `supplementary`、`supporting information`、`SI`、`补充`、`附录` 等视为 SI，其余为正文：

  ```bash
  pixi run paper-review review paper.pdf supplementary.pdf
  ```

- **平铺目录**：目录下直接放 PDF（正文 + 可选 SI），视为一篇论文：

  ```bash
  pixi run paper-review review ./my_paper_dir
  ```

- **二级文件夹批处理**：目录下每个子目录为一篇论文（子目录内放该篇正文与 SI）。默认即可识别；`--batch` 用于显式声明批处理模式（对平铺目录使用 `--batch` 会报错）：

  ```bash
  pixi run paper-review review ./papers_root --batch
  ```

### 3.2 审查标准与选项

- `--prompt-file F`：用文件内容作为审查标准；`--prompt TEXT`：直接给出审查标准文本。两者互斥，同时给出退出 2。均不指定时使用内置默认审查标准（由用户提示词 `docs/prompts/default.txt` 适配得到的文本级审查版，见包内 `defaults/default_prompt.md`，含材料与能力边界、证据等级 A–D 与 `limitations` 要求）。
- `--out DIR`：报告根目录，缺省为配置中的 `paths.output_dir`（默认 `reports`）。
- `--ocr auto|always|local`：本 PDF 文本抽取模式，覆盖配置中的 `ocr.mode`：
  - `auto`：优先本地 pypdfium2 直提文本层；质量不达标或失败时转云端 OCR 主备链；
  - `always`：直接走云端 OCR（MinerU 主 / PaddleOCR 备）；
  - `local`：只用本地文本层，不走云端。
- `--no-cache`：忽略抽取缓存与批次检查点（不读也不写）强制重抽/重审。
- `--cache-dir DIR`：覆盖缓存根目录（OCR 文本、页面渲染图像、批次检查点均落在此根目录下），优先级高于 `PAPER_REVIEW_CACHE` 与 `config.toml` 的 `paths.cache_dir`。
- `--cert F`：从便携 `.cert` 文件读取并解密 LLM/OCR 配置与凭据，仅用于本次运行，不落盘、不打印；`--base-url` 等显式参数可再覆盖证书值。无需在系统环境变量中配置密钥。
- `--base-url` / `--model` / `--reasoning-effort` / `--api-key`：仅覆盖本次运行的内存配置，不落盘；`--api-key` 不会写入任何文件或日志。优先级：命令行参数 > 证书（`--cert`）> `PAPER_REVIEW_LLM_*` 会话环境变量（见 2.3）> config.toml / 凭据管理器 / 服务商环境变量。
- `--config F`：使用指定配置文件。
- `--events -|FILE`：事件流输出方式，见第 5 节。

示例：

```bash
pixi run paper-review review paper.pdf --out reports --prompt-file criteria.md
pixi run paper-review review ./papers_root --batch --events event_log.ndjson
pixi run paper-review review paper.pdf --base-url https://api.example.com/v1 \
    --model my-model --reasoning-effort low
```

### 3.3 抽取调试：`extract`

对单个 PDF 单独运行文本抽取，查看 Markdown 结果（不调用 LLM）：

```text
paper-review extract <pdf> [--ocr auto|always|local] [--out FILE]
                     [--no-cache] [--config F]
```

```bash
pixi run paper-review extract paper.pdf --out scratch/paper.md
pixi run paper-review extract paper.pdf --ocr local
```

- 输出 Markdown 到 `--out FILE`；缺省写入 `reports/extract/<pdf-stem>.md`。
- 打印 `backend`、`pages`、`cache_hit`、`quality_ok` 与输出路径。
- 成功退出 0；参数/配置错误退出 2；抽取失败退出 1。

## 4. 报告文件

每篇论文写入 `<out>/<paper-id>/`（`paper-id` 为来源名安全化后加 `_` 与正文 PDF sha256 前 8 位）：

- `report.json`（schema `1.1`）：结构化结果，顶层字段：
  - `schema_version`：模式版本（当前 `"1.1"`）；
  - `paper`：`id` 与 `documents`（每项 `file` 仅文件名、`role` 为 `main`/`si`、`sha256`）；
  - `verdict`：`risk_level`（`high|medium|low|none`；high=有值得正式调查的强异常证据，medium=重要疑点待核实，low=可疑但多种解释，none=未发现）与 `summary`；
  - `issues`：按 `critical → major → minor` 排序的问题列表，每项含 `category`、`severity`、`evidence_grade`、`title`、`description`、`evidence`（`document`/`location`/`quote`）、`rationale`、`suggestion`；
  - `limitations`：字符串数组，记录因材料/工具限制未能执行的检查及原因（如无法运行代码复算、无 Excel/源数据、无图像像素、无联网检索、文本抽取/OCR 不确定性）；
  - `run`：`model`、`reasoning_effort`、`prompt_sha256`、`mode`（`single`/`map-reduce`）、`usage`（`prompt_tokens`/`completion_tokens`）、`duration_s`、`extraction`（各 PDF 的 `file`、`backend`、`cache_hit`、`pages`、`quality_ok`）。
- `evidence_grade`（证据强度）：`A`=已通过数据/文本直接复核的客观矛盾；`B`=较强异常证据仍需核实；`C`=可疑但多种解释；`D`=经核查可合理解释。等级仅针对证据强度，不代表认定造假。
- `report.md`：由 `report.json` 渲染的可读报告（结论 → 按严重度排序的问题及 `evidence_grade`/证据/建议 → 审查局限与未完成检查 → 运行信息）。无问题写"未发现问题。"；无局限写"无。"。
- `llm_raw.txt`：模型原始返回文本（可为空）。

## 5. 事件流与退出码

`--events -`：stdout 只输出 NDJSON（每行一个 JSON 进度事件，UTF-8），人类可读日志写到 stderr，供 GUI 或脚本消费。`--events FILE`：事件写入文件，人类日志写在 stdout。不带 `--events` 时只在 stdout 输出人类日志。

事件类型与主要字段：

| 事件 | 字段 |
|---|---|
| `run_started` | `count`、`papers` |
| `paper_started` | `paper_id`、`files` |
| `extract_started` | `file`、`role` |
| `extract_finished` | `file`、`backend`、`cache_hit`、`pages`、`quality_ok` |
| `llm_started` | `model` |
| `llm_finished` | `mode`、`calls`、`prompt_tokens`、`completion_tokens` |
| `report_written` | `paper_id`、`report_dir` |
| `paper_finished` | `paper_id`、`status`（`"ok"`） |
| `paper_failed` | `paper_id`、`error` |
| `run_finished` | `ok`、`failed`、`cancelled` |

批处理时单篇失败（损坏 PDF、抽取失败、LLM 报错等）不会中断其余论文；该篇记为失败并继续下一篇。

取消：`--events -` 模式下，向 stdin 写入一行 JSON `{"cmd":"cancel"}` 即可请求取消，工具会尽快停止并输出 `run_finished`（`cancelled: true`）。

退出码：

| 退出码 | 含义 |
|---|---|
| `0` | 全部成功 |
| `1` | 存在失败篇（`extract` 命令为抽取失败；`config test` 为请求失败） |
| `2` | 参数/配置/凭据/输入发现/提示词错误 |
| `130` | 用户取消 |

## 6. 缓存位置与 `--no-cache`

缓存根目录（OCR 文本缓存 `extract/`、页面渲染图像 `render/`、批次断点检查点 `review_batches/`）优先级：命令行 `--cache-dir` > 环境变量 `PAPER_REVIEW_CACHE` > `config.toml` 的 `paths.cache_dir` > 平台默认缓存目录（Windows 上位于 `%LOCALAPPDATA%\paper-ethical-reviewer\` 下）。

```bash
pixi run paper-review config set paths.cache_dir D:/paper-review-cache
pixi run paper-review review paper.pdf --cache-dir E:/paper-cache --cert my-config.cert
```

PDF 抽取结果按 `(pdf sha256, 后端名, 后端版本)` 缓存于 `extract/<sha256>/<backend>-<version>/`。命中缓存时不会重复调用本地或云端抽取器，事件与 `report.json` 中 `cache_hit` 为 `true`。使用 `--no-cache` 可跳过缓存读取强制重抽（批次检查点也不读不写），重抽结果仍会写回缓存；缓存可随时手动删除，不影响正确性。

长论文（与页图数/文本长度相关，超过单次预算自动走 map-reduce 分批）在每批成功后把批次结果写入 `review_batches/` 检查点：若某批因网络错误或截断彻底失败，仍会输出标注未覆盖页的部分报告（退出码 1）；随后用同一缓存目录重跑同一篇论文时，已完成批次命中检查点（事件 `batch_finished` 的 `status="cached"`，`report.json` 的 `run.map_reduce.cache_hits` 计入命中数），只需补跑失败批与合并。检查点目录默认上限 200 MB，按最久未使用清理。

## 7. 桌面壳（Tauri 2，开发模式）

源码位于 `desktop/`（Vite + TypeScript 前端 + `src-tauri/` Rust 后端），设计见 `docs/adr/0006-tauri-desktop-shell.md`。

工具链位于仓库 `.toolchains/`（不入库），运行前先导出环境：

```bash
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
cd desktop && npm install && npm run tauri dev
```

- 设置文件：`%APPDATA%\paper-ethical-reviewer\settings.dat`（Windows DPAPI 加密，首次启动自动创建默认文件），保存 Base URL、API Key、支持模型列表、当前模型、reasoning effort 支持档位（low/medium/high/xhigh/max 多选）与本次档位、缓存目录（`cache_dir`）等。
- **首次启动选缓存目录**：新用户首次启动（`cache_dir_prompted=false`）自动弹出中文「选择缓存目录」弹窗，说明缓存用于 OCR 文本、页面渲染图像与分批断点续跑中间文件，建议放到 D/E 等非系统盘；可输入或「浏览…」选择目录、点「确认所选目录」，或点「使用默认缓存目录」。选择后写入设置且以后不再弹；之后可在「设置 → 缓存与存储」修改或清空恢复默认。
- **导入证书**：设置页「导入证书」选择分发的 `.cert` 文件后自动填充并锁定 LLM/OCR 配置（显示「已通过证书进行配置」），不改动已配置的缓存目录。
- 点击「解析」/「审查」时，桌面壳以当前设置作为环境变量 `PAPER_REVIEW_LLM_*`、`PAPER_REVIEW_CACHE`（仅非空值）等注入 CLI 子进程；CLI 定位顺序：`PAPER_REVIEW_CLI` → 应用同目录 `paper-review.exe` → `.pixi/envs/default/Scripts/paper-review.exe`。
- 安装包（v0.1.1 起）的 NSIS 安装/卸载向导固定为简体中文（`SimpChinese`，不弹语言选择框），安装目录可在交互向导中自选；静默安装用 `/S`（可选 `/D=<目录>`）。
- 桌面端报告输出目录：`%APPDATA%\paper-ethical-reviewer\reports\`（解析结果写到其 `extract\<stem>.md`；审查报告为 `<paper-id>/report.md` 并在界面预览）。
- 测试：`cd desktop && npm run build`；`cd desktop/src-tauri && cargo test`。
