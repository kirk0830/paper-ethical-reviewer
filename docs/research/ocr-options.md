# 论文 PDF → 结构化 Markdown 转换方案调研报告

- 调研日期：2026-12-29（所有版本/价格均按当日可访问的官方页面核实，未能核实处已标注"不确定"）
- 调研工具：WebSearch / WebFetch，来源以官方文档、GitHub/PyPI、厂商定价页为主
- 目标场景：Windows 桌面 + Python CLI，输入中英文学术论文 PDF（正文 + SI，双栏、表格、公式 LaTeX、可能为扫描件），输出供 LLM 伦理审查的结构化文本

---

## 1. MinerU

### 1.1 本地开源版
- **最新版本**：4.5.6（PyPI，2026-12-26 发布）[1][2]。4.x 引入四档解析层级：`flash`（免模型快速预览）/ `basic`（纯小模型 OCR）/ `standard` / `advanced`（VLM，MinerU2.5 系列，1.2B）[3]。
- **许可证**：MinerU Open Source License，基于 Apache 2.0 附加额外条件（商用发布前需读 LICENSE.md）[1]。早期 1.x 曾为 AGPL，已被替换。
- **硬件**：Python ≥3.11,<3.15；基础包内置 ONNX Runtime + llama.cpp，**无 GPU 也可 CPU 推理**（官方建议 CPU≥4 核跑 basic、≥12 核跑 standard）；GPU 自动选择需 ≥6GiB 独立显存；NVIDIA/AMD/Intel 独显与核显、Apple Silicon 均支持；vLLM 高吞吐引擎仅 Linux（`mineru[full]`），Windows 可走 LMDeploy 或 WSL2[1][2][4]。模型总量约 2–3GB（basic 档 bundle 约 400–433MB）[2][4]。
- **Windows 兼容性**：官方推荐原生 Windows 安装（x64 使用 onnxruntime-windowsml），文档有专门 Windows 安装/ CUDA 指南；`pip install mineru` + `mineru-kit parse x.pdf -o x.md --tier standard` 即可，集成难度低[1][2]。
- **质量**：OmniDocBench 1.6 上 standard 95.71、basic 93.07，官方称在 Real5/Wild 两个真实场景榜单超过 PaddleOCR-VL-1.8；4.5 起对扫描件自动做旋转/倾斜/透视校正，OCR 模式保留 VLM 表格结构，公式输出 LaTeX[1][4]。
- **速度**：GPU 约为 CPU 的 2–3 倍；4.5 的 ONNX GPU 较 4.4 再快约 3 倍；官方未给出绝对"页/秒"基准（不确定）[1]。
- **输出格式**：Markdown、middle.json、content_list.json，可导出 DOCX/HTML/LaTeX；含坐标 bbox，便于溯源引用[3][4]。

### 1.2 mineru.net 云端 API（来源：官方接口文档，页面更新 2026-04-01，调研日访问）[5]
- **精准解析 API**：需注册并自建 Token（Bearer 鉴权）；`POST /api/v4/extract/task`（URL 提交）或 `/api/v4/file-urls/batch`（本地文件签名上传，单次 ≤50 个）；异步提交→轮询/回调。限制：单文件 ≤200MB、≤200 页；支持 PDF/图片/Office；`is_ocr=true` 可处理扫描件；`model_version` 可选 pipeline 或 vlm。返回 zip 包：full.md + layout/model/content_list JSON，可加导出 docx/html/latex。
- **免费额度**：官方口径为"每账号每天 1000 页最高优先级额度，超出后优先级降低"，另有错误码 -60018（每日任务量上限）。**未见公开付费价目表**，是否存在付费扩容计划：不确定。
- **Agent 轻量 API**：免 Token、IP 限频（超频返回 429）、≤10MB、≤20 页、仅输出 Markdown CDN 链接、轻量模式禁用表格/公式（文档限 20 页，但错误示例文案提到 50 页，两处不一致，以实测为准）。
- 结论：学术论文（通常 <200 页）单篇走精准 API 完全够用，每天 1000 页免费额度对个人审查工具相当可观。

## 2. PaddleOCR

### 2.1 本地流水线
- **版本线**（2026 年内）：PP-OCRv6（2026-06-11，tiny/small/medium 三档 1.5M–34.5M 参数，单模型 50 语言，CPU 上较 PP-OCRv5_server 端到端提速 5.2×）；PaddleOCR-VL 系列（0.9B 超紧凑 VLM，支持 109 种语言）：1.5（2026-01-29，OmniDocBench v1.5 达 94.5%，支持异形框定位，对扫描/倾斜/弯折/屏摄鲁棒）、1.6（2026-05-28，v1.6 达 96.3%）、**1.8（2026-12-03，v1.6 达 97.44%，Rare 字识别 98.91%，Real5/Wild 双榜第一）**[6][7]。PP-StructureV3 为传统多模型流水线版式方案，输出保结构的 Markdown/JSON[6]。
- **许可证**：PaddleOCR 代码与官方模型以 Apache-2.0 发布（第三方评测亦按此口径引用）[6][8]。商用友好度优于 MinerU 的附加条款。
- **硬件/平台**：官方 Docker 仅 NVIDIA GPU；手动安装支持 x64 CPU 与 NVIDIA GPU，另有 Ascend/昆仑芯/海光/沐曦/天数、AMD、Intel Arc、Apple Silicon 教程；Windows 原生可跑 PP-OCRv6/PP-StructureV3 流水线（paddlepaddle 有 Windows wheel），**PaddleOCR-VL 在 Windows 原生 GPU 路径支持较弱，一般建议 Docker/WSL2 或 transformers/torch 后端**（官方文档未明确 Windows 原生支持状态，不确定）[6][9]。
- **速度**：GitHub issue 实测消费者级 GPU（CC 8.9）默认 Paddle 后端约 20–32 s/页（2026-06），FastDeploy/torch 后端可显著更快（未核实具体倍数）；PP-OCRv6 medium 在 A100 上单图 0.13s[6][10]。安装体积：paddlepaddle + paddleocr 依赖约 1–2GB（含 CUDA 版更大），VL-0.9B 权重约 2GB 级（估算值，未精确核实）。
- **中文支持**：原生优势项（百度出品），中英文混排、印章、古籍生僻字均为重点场景[6][7]。

### 2.2 官方云 API
- PaddleOCR 官网（paddleocr.com / aistudio）提供免费 API：**文档解析每日上限 20,000 页**，支持大批量 PDF、MCP 与 Skills 接入[6]。企业级 API 已上线（PaddleOCR-VL 服务化部署文档存在，千帆/AI Studio 按 token/页计价的商用单价未在免费文档页直接列出：不确定）[11]。鉴权为 API key/token。

## 3. 其他开源 VLM/OCR（2025–2026 现状）

| 项目 | 现状（核实日期 2026-12-29） |
|---|---|
| **Docling**（IBM） | MIT 许可，LF AI & Data 孵化；pip 即用、Python API 最易集成；PDF/Office/图片→Markdown/JSON，可插 Tesseract/EasyOCR 做 OCR；附带 258M 的 Granite-Docling VLM。版面/表格尚可，但公式 LaTeX 还原与扫描件精度弱于 MinerU/PaddleOCR-VL，中文非重点[12]。 |
| **Marker**（Datalab） | 代码 Apache-2.0，**模型权重为 modified OpenRail-M**（研究/个人/融资<$500万初创免费，其余商用受限）；最新版 v2.2.x；对学术书论优化好，GPU 运行（通常需 ≥5–8GB 显存）；另有官方收费云 API（marker.gg）[13]。 |
| **dots.ocr / dots.mocr**（小红书） | 2.7B 统一版面+文本+表格+公式解析，中文强；代码 MIT 但基础模型权重许可存在兼容性争议，商用需细读 HF LICENSE[14]。 |
| **DeepSeek-OCR / OCR-2** | MIT；2025-10 / 2026-01-28 发布；以视觉 token 压缩见长，A100 级 GPU、vLLM 生态为主，**Windows 本地化困难**，输出为 Markdown 流[15]。 |
| **olmOCR / olmOCR-2**（Ai2） | 7B（Qwen2.5-VL 微调 + RL），英文学术/扫描件干净文本强（olmOCR-Bench 82.4），中文与复杂公式非目标；权重许可 Apache 系（具体条款未逐字核实）[16]。 |
| **Nanonets-OCR3 / MonkeyOCR / Chandra / GLM-OCR** | 均为 2025–2026 活跃的小尺寸文档 VLM：Nanonets-OCR3（3B, Apache-2.0）、MonkeyOCR（1.2B/3B，代码 Apache-2.0，中文友好）、Chandra（Datalab，端到端 Markdown/HTML，权重许可需核实）、GLM-OCR（智谱，2026-03 起 MIT）[8][13][16][17]。共同短板：Windows 部署基本依赖 Linux/GPU 容器，工程成熟度不如 MinerU。 |

## 4. 商用云 API 与通用多模态大模型

- **Mistral OCR**：OCR 3 $2/1000 页，OCR 4.1 $4/1000 页（批量 $2/1000）；输出 Markdown+图片，支持扫描件；接口极简[18]。
- **Google Document AI**：OCR $1.5/1000 页，Layout Parser $10/1000 页（量大 $8）；新用户 $300 赠金；有 Gemini layout parser 路线[19]。
- **Azure Document Intelligence**：Read/Layout $5/1000 页（官方定价页当前口径）；有 F0 免费层（额度未逐字核实）；不提供 Markdown 直出，需自行渲染[20]。
- **Amazon Textract**：Detect Document Text $1.5/1000 页，含表格/表单的 Analyze Document $3–15/1000 页；免费层为前 3 个月每月 1000/100 页[21]。
- **Mathpix**：学术公式转 LaTeX/Markdown 的标杆，PDF 约 $0.005/页（有量级折扣）[22]。
- **Unstructured**：官网标称免费 10,000 页后 $0.015/页[23]。
- **通用 VLM API 直接做 PDF→Markdown**：技术可行且对双栏/图注理解好，但公式/表格保真度不稳定、长文档易漏内容、且按 token 计费。当前价（2026-12 核实）：Gemini 3.8 Flash 约 $0.75/M 输入、$3.75/M 输出（PDF 页按 ~258 token+文本计），单篇十几页论文成本 < $0.05，且有免费层[24]；GPT-5.2 $1.75/$14[25]；阿里云百炼提供 qwen-vl-ocr 等专用文档模型，中文成本优势明显（具体单价未逐项核实，见官方定价页）[26]。作为 OCR 兜底/疑难页复核可用，作为主链路则成本与可控性均不如文档专用方案。

## 5. 关键维度对比表

| 方案 | 学术版面/公式/表格 | 中文 | 扫描件 | 价格/免费额度 | 隐私 | 本地门槛 | Windows | 集成难度 | 许可证 |
|---|---|---|---|---|---|---|---|---|---|
| PyMuPDF 文本层 | 有文本层时完美 | 好 | 不可用 | 免费 | 全本地 | 极低 | 原生 | 极低 | AGPL-3.0（闭源商用需购买授权） |
| MinerU 本地 | 优（95.7 OmniDocBench） | 优 | 优（自动校正） | 免费 | 全本地 | CPU 可跑/6GB 显存加速 | 原生支持 | 低（CLI/SDK） | Apache2.0+附加条款 |
| MinerU 云 API | 优（vlm 档） | 优 | 支持 | 1000 页/日免费高优先 | 需上传 | 无 | 任意 | 低（HTTP） | 服务条款 |
| PaddleOCR-VL-1.8 本地 | 顶级（97.44） | 顶级 | 顶级 | 免费 | 全本地 | 需 GPU（CPU 慢） | 弱（宜 Docker/WSL） | 中 | Apache-2.0 |
| PaddleOCR 官网 API | 顶级 | 顶级 | 支持 | 20,000 页/日免费 | 需上传 | 无 | 任意 | 低 | 服务条款 |
| Docling | 中（公式弱） | 中 | 中 | 免费 | 全本地 | 低 | 原生 | 最低 | MIT |
| Marker | 良（论文优化） | 良 | 良 | 开源/云收费 | 本地 | GPU 建议 | 支持 | 低 | 代码 Apache / 权重 OpenRail-M 限制 |
| Mistral OCR 等商用云 | 良–优 | 良 | 支持 | $2–4/1000 页 | 需上传 | 无 | 任意 | 低 | 商业条款 |
| 通用 VLM API | 中（不稳定） | 优 | 支持 | ~$0.01–0.05/篇 | 需上传 | 无 | 任意 | 中（需拼装） | 商业条款 |

## 6. 推荐分层方案

1. **L0（默认，零成本）**：PyMuPDF 提取文本层 + 按 block 坐标重组双栏/读序。检测"有效文本层"（可抽取字符/页 > 阈值且非乱码），大部分期刊正文与 SI 直接秒级完成。注意 PyMuPDF 为 AGPL，桌面闭源分发需购买商业授权或改用 pypdfium2（Apache/BSD 系）。
2. **L1（云 API 优先）**：文本层缺失或版面复杂 → **MinerU.net 精准 API（vlm 档）** 或 **PaddleOCR 官网 API（每日 20,000 页免费）**。两者均为"提交→轮询→下载 zip/md"，鉴权都是 token，Python 侧 <200 行即可封装；单篇论文远小于 200 页/200MB 限制。云优先可行，但对未发表稿件有隐私外传问题，应在 UI 中明示并让用户选择。
3. **L2（本地兜底/隐私模式）**：本机安装 **MinerU 4.x**（Windows 原生、CPU 可跑 basic/standard，有 NVIDIA 卡则明显加速）；追求极限精度且有 Linux/GPU 时可换 PaddleOCR-VL-1.8。
4. **L3（疑难复核）**：个别识别失败的公式密集页/乱表页，送 Gemini Flash 类多模态 API 复核，单页成本 <$0.01。
5. **工程建议**：定义统一 `PdfParser` 抽象（pymupdf / mineru-local / mineru-api / paddle-api 四个后端可切换、可降级、结果缓存到本地），对比表显示 MinerU 系在"中文学术 PDF + Windows + 免费额度"组合上综合最优，PaddleOCR 为精度与额度上限最高的备选。

## 7. 参考文献

1. PyPI: mineru 4.5.6（Released Dec 26, 2026；许可证、Python 要求、README） — https://pypi.org/project/mineru/ （访问 2026-12-29）
2. MinerU 官方文档·快速入门（全平台/CPU-GPU/模型体积/安装） — https://opendatalab.github.io/MinerU/zh/quick_start/ （访问 2026-12-29）
3. MinerU 文档·Changelog（4.0–4.5.6 特性、2.7.x 时间线） — https://opendatalab.github.io/MinerU/reference/changelog/ （访问 2026-12-29）
4. 同上 Changelog：4.1/4.2/4.5 硬件档位与 ONNX/vLLM 细节
5. MinerU 文档解析接口文档（精准/Agent 双模式、限额、1000 页/日、返回格式） — https://mineru.net/apiManage/docs （页面 dateModified 2026-04-01，访问 2026-12-29）
6. PaddleOCR 官方文档 Home（VL-1.5/1.6/1.8、PP-OCRv6、20,000 页/日免费 API） — https://paddlepaddle.github.io/PaddleOCR/main/en/index.html → http://www.paddleocr.ai/main/en/index.html （访问 2026-12-29）
7. PaddleOCR-VL 论文 — https://arxiv.org/abs/2510.14528 ；VL-1.8 文档 — https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PaddleOCR-VL/PaddleOCR-VL-1.8.en.md
8. 第三方横评（Apache 2.0 口径、GLM-OCR MIT） — https://roboflow.com/blog/best-open-source-ocr-models ；https://vdf.ai/blog/best-local-ocr-models/
9. PaddleOCR-VL 使用教程（Docker 仅 NVIDIA；手动安装 x64 CPU/NVIDIA） — https://paddlepaddle.github.io/PaddleOCR/main/en/version3.x/pipeline_usage/PaddleOCR-VL.html
10. 消费者 GPU 速度 issue（~20–32 s/页，CC8.9） — https://github.com/PaddlePaddle/PaddleOCR/issues/18164
11. 百度智能云 PaddleOCR-VL 企业级 API 公告 — https://ai.baidu.com/support/news?action=detail&id=3256 ；VL-1.5 服务化部署 — https://ai.baidu.com/ai-doc/AISTUDIO/Cmkz2m0ma
12. Docling（MIT、Granite-Docling） — https://github.com/docling-project/docling ；https://www.ibm.com/new/announcements/granite-docling-end-to-end-document-conversion
13. Marker 许可与版本 — https://pypi.org/project/marker-pdf/ ；https://www.file2markdown.ai/blog/marker-vs-mineru ；https://www.promptquorum.com/power-local-llm/marker-review
14. dots.ocr — https://github.com/studio-dots-ai/dots.ocr ；许可争议 issue — https://github.com/studio-dots-ai/dots.ocr/issues/142
15. DeepSeek-OCR / OCR-2（MIT，2026-01-28） — https://github.com/deepseek-ai/DeepSeek-OCR-2 ；https://arxiv.org/abs/2601.20552
16. olmOCR 2 — https://arxiv.org/abs/2510.19817 ；MonkeyOCR（Apache-2.0 代码） — https://github.com/Yuliang-Liu/MonkeyOCR
17. Chandra — https://github.com/datalab-to/chandra
18. Mistral 定价（OCR 3 $2/1k、OCR 4.1 $4/1k） — https://docs.mistral.ai/inference/pricing
19. Google Document AI 定价（OCR $1.5/1k、Layout $10/1k） — https://cloud.google.com/products/document-ai/pricing
20. Azure Document Intelligence 定价（Layout $5/1k） — https://azure.microsoft.com/en-us/pricing/details/document-intelligence/
21. Amazon Textract 定价 — https://aws.amazon.com/textract/pricing/
22. Mathpix API/计费 — https://mathpix.com/pricing/api ；https://mathpix.com/docs/convert/billing
23. Unstructured 定价（10,000 页免费后 $0.015/页） — https://unstructured.io/pricing
24. Gemini 定价（3.8 Flash $0.75/$3.75 每百万 token，2026-12 介绍价） — https://aistudio.google.com/docs/pricing ；https://benchlm.ai/google/api-pricing
25. GPT-5.2 定价（$1.75/$14 每百万 token） — https://inworld.ai/models/openai-gpt-5-2 ；https://developers.openai.com/api/docs/pricing
26. 阿里云百炼模型定价（qwen-vl-ocr 等） — https://help.aliyun.com/zh/model-studio/model-pricing

> 局限说明：Mistral/Google/Azure 定价页存在区域与层级差异；MinerU.net 与 PaddleOCR 的企业付费单价、以及 PaddleOCR-VL 在 Windows 原生 GPU 的官方支持程度，均未在检索范围内找到明确公开条目，已标注"不确定"。
