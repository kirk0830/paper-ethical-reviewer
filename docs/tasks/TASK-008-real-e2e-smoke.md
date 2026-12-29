# TASK-008: 真实链路冒烟（PaddleOCR 云识别 + DeepSeek 审查）

- 状态：Accepted
- 依赖：TASK-007
- 设计依据：`docs/design.md` §4.2、§5、§6、§7；`docs/guide/paddle-ocr-example.txt`
- 工作目录：`E:\paper-ethical-reviewer`（Windows，bash shell）

## 目标

用真实 PDF 跑通一次端到端链路：**PaddleOCR 云 OCR（不调用 MinerU）→ DeepSeek-V4.1-Flash-1214 审查 → report.json/md（schema 1.1）**，验证环境变量接入、缓存幂等、结构化输出与报告渲染。

## 素材

- 测试 PDF：`/d/Downloads/0111138v1.pdf`（478 KB，已发表论文）。
- 参考：`/d/Downloads/MinerU_markdown_0111138v1_*.md` 是此前 MinerU 的转换结果，可只读对照 OCR 质量，不得当作本工具输出。
- 用户环境变量（Windows **User 级**，当前 bash 进程未继承，须按下节读取）：
  - OCR：`PADDLE_OCR_API`（密钥）、`PADDLE_OCR_URL`（完整 job 地址，预期 `https://paddleocr.aistudio-app.com/api/v2/ocr/jobs`）、`PADDLE_OCR_MODEL`（预期 `PaddleOCR-VL-1.8`）
  - LLM：`PARATERA_MAAS_URL`（预期 `https://llmapi.paratera.com`）、`PARATERA_QIAO_API`（密钥）；模型 `DeepSeek-V4.1-Flash-1214`
  - `MINERU_API_KEY` 也存在，但本卡**不使用 MinerU**（`fallback_provider = ""`）

## 环境变量读取（严禁打印密钥）

在同一 shell 中先导入（PowerShell 读取 User 级环境变量并去掉 CRLF），例如：

```bash
for n in PADDLE_OCR_API PADDLE_OCR_URL PADDLE_OCR_MODEL PARATERA_MAAS_URL PARATERA_QIAO_API; do
  v="$(powershell.exe -NoProfile -Command "[Environment]::GetEnvironmentVariable('$n','User')" | tr -d '\r\n')"
  export "$n=$v"
done
```

- **绝不在 stdout/stderr/文件/报告中打印任何密钥值**；检查存在性只用 `[ -n "$VAR" ]` 或长度。
- 若 `PARATERA_MAAS_URL` 的 `/chat/completions` 路径不可用（如 404），探测正确 OpenAI 兼容路径（如 `${PARATERA_MAAS_URL}/v1`），在 `scratch/smoke.toml` 中显式设置 `llm.base_url` 后继续，并在报告中写明发现；**不修改源码**。

## 步骤

1. 创建临时配置 `scratch/smoke.toml`（不入库）：

   ```toml
   [llm]
   model = "DeepSeek-V4.1-Flash-1214"
   timeout_s = 900

   [ocr]
   cloud_provider = "paddleocr"
   fallback_provider = ""

   [paths]
   output_dir = "reports"
   cache_dir = "scratch/cache"
   ```

   （不要写入任何密钥；`base_url` 留空以验证 `PARATERA_MAAS_URL` 回退。）
2. LLM 连通：`pixi run paper-review config test --config scratch/smoke.toml`；确认成功（exit 0）并记录模型与 usage。
3. OCR 识别与缓存：
   - `pixi run paper-review extract /d/Downloads/0111138v1.pdf --ocr always --config scratch/smoke.toml --out scratch/paddle-0111138v1.md` → 期望 `backend: paddleocr-api`、`cache_hit: false`；
   - 再次运行同命令 → 期望 `cache_hit: true`（幂等缓存生效）。
   - 检查输出 Markdown：总字符数、`<!-- page: N -->` 锚点数、是否有 `page anchors unavailable` 类回退迹象、抽样检查正文/公式/表格的可读性。
4. 端到端审查：

   ```bash
   pixi run paper-review review /d/Downloads/0111138v1.pdf --ocr always --config scratch/smoke.toml --events scratch/events.ndjson
   ```

   预期退出码 0；观察耗时（OCR 轮询 + LLM 调用可能数分钟，使用足够大的命令超时，不要中途杀掉）。
5. 检查产物（报告目录在 `reports/<paper-id>/`）：
   - `report.json`：`schema_version == "1.1"`；`run.extraction[0].backend == "paddleocr-api"` 且 `cache_hit == true`（第 3 步已缓存）；`verdict`、`issues`（每条含 `evidence_grade`）、`limitations` 齐全；`run.usage` 非零。
   - `report.md`：含结论、问题、`evidence_grade`、`审查局限与未完成检查`、运行信息。
   - `llm_raw.txt`：非空。
   - `scratch/events.ndjson`：可逐行 `json.loads`，含 `run_started` → `paper_started` → `extract_started/finished` → `llm_started/finished` → `report_written` → `paper_finished` → `run_finished`（`ok=1, failed=0`）。
6. 如某步失败：保留脱敏错误摘要（不得含密钥），做至多 1–2 次合理重试（如修正 base_url 路径、确认环境变量读取正确、确认超时足够）；仍失败则如实报告失败步骤与原因，**不得伪造成功，不得修改源码绕过**。

## 禁区

- 不修改任何源码、测试、文档、配置样例；不新增文件到 `src/` 或 `tests/`；不 `git commit` / `git push`。
- 不调用 MinerU（不设置其凭据给 CLI、不配置 fallback）。
- 不打印、不写入任何密钥；把脱敏后的错误信息写入报告即可。
- 不向任何人提问（**子代理禁止提问**）；临时文件（`scratch/smoke.toml`、`scratch/cache/`、`scratch/events.ndjson`、`scratch/paddle-0111138v1.md`）保留供组长复核；`reports/` 下的审查产物保留。
- 不删除或改动 `D:\Downloads` 中任何文件。

## 交付报告格式（≤ 450 字）

1. 环境与端点验证结果（实际请求的 LLM 路径、模型名、PaddleOCR job URL 与模型名是否来自环境变量）；
2. OCR 结果摘要（backend、pages、字符数、锚点数、cache_hit 两次结果、warnings、质量观察）；
3. 审查结果摘要（退出码、耗时、prompt/completion tokens、risk_level、issues 条数及各条 severity/evidence_grade、limitations 条数与要点）；
4. 产物路径（report 目录、events、extract 文件）与任何异常/待决。

## 验收记录

- [2026-12-29] 验收：通过。组长复核 `reports/0111138v1_d48098a0/`：schema 1.1、`extraction[0].backend=paddleocr-api`/`cache_hit=true`/`pages=22`、4 条 issues（均 minor/D）、6 条 limitations、`run.usage={prompt_tokens:38234, completion_tokens:7772}`、`duration_s≈27`、events 9 条齐全；`report.md` 渲染正常；密钥泄漏检查 3 项均 clean；`scratch/run1/` 保留了首次嵌套结构的失败产物。发现缺陷：schema 默认忽略多余字段导致 `issues`/`limitations` 嵌套在 `verdict` 内时被静默丢弃 → 另开 TASK-009 修复。
