# ADR-0003: 本地 PDF 文本提取选用 pypdfium2 而非 PyMuPDF

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §4.1；ADR-0002；`docs/research/ocr-options.md` §5–§6

## 背景

- 本地直提需要读取 PDF 文本层与字符坐标，用于双栏重排与页码锚点。
- 调研发现 PyMuPDF 采用 AGPL-3.0，闭源分发存在许可传染风险；pypdfium2 基于 PDFium（BSD/Apache 类宽松许可）。

## 决策

- 本地文本层抽取使用 `pypdfium2`，自行实现双栏读序重排与逐页文本质量检测。
- 不使用 PyMuPDF。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| PyMuPDF | AGPL-3.0，闭源分发需商业授权 |
| pypdf / pdfplumber | 版面坐标与性能弱于 pypdfium2 |

## 后果

- 需要维护读序重排与质量检测逻辑，并用自造 PDF 样本测试。
- 文本层不达标时自动走云端 OCR 兜底，降低本地抽取质量的风险。
