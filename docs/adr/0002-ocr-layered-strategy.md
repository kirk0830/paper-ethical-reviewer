# ADR-0002: PDF 文本化采用分层 OCR 策略（本地直提优先，MinerU 主 / PaddleOCR 备）

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §4；`docs/research/ocr-options.md`

## 背景

- 输入是已发表论文 PDF（正文 + SI，中英文，双栏、公式、表格，可能是扫描件），已发表属性使云端上传无隐私障碍。
- 要求：识别结果按文件内容哈希做幂等缓存，同一 PDF 不重复 OCR。
- 调研结论：MinerU 系在"中文学术 PDF + Windows + 免费额度"综合最优，PaddleOCR 额度更宽（约 20000 页/日）可作备选；本地直提文本层零成本、秒级。

## 决策

- 统一 `extract` 接口，后端可插拔；`ocr.mode` 取 `auto`（默认）/ `always` / `local`。
- `auto`：先用 pypdfium2 本地直提文本层并做版面重排；逐页质量检测（有效字符数、乱码比例），任一项不合格则整份 PDF 送云端 OCR。
- 云端主后端：**MinerU.net 精准解析 API**（Bearer token，异步提交→轮询→下载，取 `full.md`）；单文件超过 200 页时按页拆分后分别提交并合并。
- 云端备后端：**PaddleOCR 官网 API**；主后端失败时自动降级，均失败则该篇失败。
- 缓存：`%LOCALAPPDATA%\paper-ethical-reviewer\cache\extract\<sha256>\<backend>-<version>\`，原子写入，`--no-cache` 可绕过。
- 本地 MinerU 作为后期可选插件按需下载，v1 不实现。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 一律云 OCR | 消耗每日免费额度、依赖网络；文本层 PDF 本地即可秒级完成 |
| 纯本地 OCR | 模型 2–3GB 且需硬件，不适合进基础安装包；云端已无隐私顾虑 |
| Docling / Marker / 商用 OCR API | 学术版面、中文或费用综合不如 MinerU / PaddleOCR |

## 后果

- 需要用户申请 MinerU token（及可选 PaddleOCR key），存于凭据管理器。
- 云端接口细节（尤其 PaddleOCR）须以实现时的官方文档为准。
- 各后端输出格式不同，需统一转成带页码锚点的 Markdown。
- 测试使用 mock HTTP，不真实调用云端服务。
