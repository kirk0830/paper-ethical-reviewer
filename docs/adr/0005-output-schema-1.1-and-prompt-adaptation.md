# ADR-0005: 输出 schema 升至 1.1（evidence_grade / limitations）并适配 PDF 文本审查提示词与环境变量

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §4.2、§6、§7；用户提示词 `docs/prompts/default.txt`；`docs/guide/paddle-ocr-example.txt`

## 背景

- 用户提供的正式提示词 `docs/prompts/default.txt` 面向"全能调查代理"：要求检查 Excel/Source Data 与工作表公式、实际运行 Python 复算、图片取证（标记图/差分图）、联网检索 PubPeer/撤稿记录，并输出 9 段式长报告。
- 本工具当前能力：仅把所得 PDF（正文 + SI）文本化为带 `<!-- page: N -->` 锚点的 Markdown，交纯文本 LLM 单轮审查，输出固定 JSON（`verdict` + `issues`）；无 Excel 解析、无图像像素、无代码执行、无联网。
- 提示词的 A–D 证据强度分级与"无法执行的检查必须明确告知"没有承载字段；9 段式输出与固定 JSON 约束冲突。
- 用户环境约定：LLM 模型 `DeepSeek-V4.1-Flash-1214`，base URL 取 `PARATERA_MAAS_URL`，key 取 `PARATERA_QIAO_API`；PaddleOCR 取 `PADDLE_OCR_API / PADDLE_OCR_URL / PADDLE_OCR_MODEL`（模型 `PaddleOCR-VL-1.8`）；MinerU 取 `MINERU_API_KEY`。

## 决策

1. **提示词适配**：`docs/prompts/default.txt` 原文保留为来源；适配后的版本写入包默认提示词 `src/paper_ethical_reviewer/defaults/default_prompt.md`。保留全部文本级审查判据、四层次区分、反证要求、不得虚构引文与 A–D 分级；新增"材料与能力边界"一节（仅 PDF 文本、无 Excel/图片/代码执行/联网，不得声称已执行）；第十二部分的 9 段报告映射到固定 JSON 字段（`verdict.summary` 回答关键问题，每条 `issue` 对应一个异常，受限项写入 `limitations`）。
2. **Schema 1.1**：
   - `Issue` 增加必填 `evidence_grade: "A"|"B"|"C"|"D"`（A 已直接复核的客观矛盾；B 较强异常证据待核实；C 可疑但多种解释；D 经核查可合理解释）。
   - `ReviewResult` 增加 `limitations: list[str]`（默认空数组），记录因材料/工具限制未能执行的检查。
   - `report.json` 的 `schema_version` 升至 `"1.1"`，顶层增加 `limitations`；`report.md` 渲染每条问题的证据等级与"审查局限与未完成检查"一节。
   - `verdict.risk_level` 语义在提示词中明确：high=有值得正式调查的强异常证据；medium=重要疑点待核实；low=可疑但多种解释；none=未发现。
3. **环境变量接入**：
   - `llm.api_key` 兜底链：凭据管理器 → `OPENAI_API_KEY` → `PARATERA_QIAO_API`；`llm.base_url` 为空时回退 `PARATERA_MAAS_URL`。
   - `ocr.mineru.token` 兜底链追加 `MINERU_API_KEY`；MinerU API base 仍用官方 `https://mineru.net/api/v4`（`MINERU_BASE_URL` 用户侧为文档地址，不使用）。
   - `ocr.paddleocr.api_key` 兜底链追加 `PADDLE_OCR_API`；PaddleOCR 适配器读取 `PADDLE_OCR_URL`（完整 job 地址）与 `PADDLE_OCR_MODEL`（默认 `PaddleOCR-VL-1.8`），显式构造参数优先于环境变量。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 不改 schema，把 A–D 与局限塞进 `description` / `summary` | 信息不可结构化统计，报告难读，违背"提示词只写判据、工具约束结构"原则 |
| 直接照搬 9 段式报告 | 与固定 JSON 约束冲突，解析失败与修复重试代价高 |
| 支持 Excel/图片/联网工具调用 | 超出当前设计范围与成本，留待后续版本 |

## 后果

- 解析更严格：模型漏写 `evidence_grade` 会触发修复重试；提示词与 `SYSTEM_PROMPT` 均显式要求该字段。
- 旧版 1.0 报告与新 1.1 结构不兼容（新增必填字段），当前无历史报告包袱。
- 真实服务冒烟需在未继承用户环境变量的 shell 中从 Windows 用户环境读取凭据（测试卡中处理）。
