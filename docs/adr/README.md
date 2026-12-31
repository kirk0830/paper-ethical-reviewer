# 架构决策记录（ADR）

ADr 记录对架构、技术选型或对外行为有长期影响的决定。每条 ADR 只记录一个决定，写清背景、决策、备选方案与后果。

## 何时写 ADR

- 引入或更换依赖、框架、外部服务、数据格式、输出协议。
- 改变目录/模块边界、缓存或配置的对外语义。
- 用户拍板了一个有取舍的选项（如桌面壳选型）。

## 规则

- 编号四位递增：`NNNN-kebab-case.md`，从 `0001` 开始；模板见 `0000-template.md`。
- 状态：`Proposed`（提议中）/ `Accepted`（已采纳）/ `Superseded by ADR-XXXX`（被取代）/ `Rejected`（否决）。
- 已采纳的 ADR 不改写正文；需要变更时新增一条 ADR，并将旧条状态标为 `Superseded by ADR-XXXX`。
- 与 `design.md` 冲突时，以较新的 `Accepted` ADR 为准，并尽快回写 `design.md`。

## 索引

| 编号 | 标题 | 状态 | 日期 |
|---|---|---|---|
| [0001](0001-python-cli-core.md) | 以 Python CLI 作为唯一业务核心与整体技术栈 | Accepted | 2026-12-29 |
| [0002](0002-ocr-layered-strategy.md) | PDF 文本化采用分层 OCR 策略（本地直提优先，MinerU 主 / PaddleOCR 备） | Accepted | 2026-12-29 |
| [0003](0003-pypdfium2-local-extraction.md) | 本地 PDF 文本提取选用 pypdfium2 而非 PyMuPDF | Accepted | 2026-12-29 |
| [0004](0004-desktop-tauri2-sidecar.md) | 桌面壳采用 Tauri 2 + sidecar，CLI 用 PyInstaller onedir 分发 | Accepted | 2026-12-29 |
| [0005](0005-output-schema-1.1-and-prompt-adaptation.md) | 输出 schema 升至 1.1（evidence_grade / limitations）并适配提示词与环境变量 | Accepted | 2026-12-29 |
| [0006](0006-tauri-desktop-shell.md) | Tauri 2 桌面壳：界面结构、DPAPI 加密设置与 CLI 会话环境变量注入 | Accepted | 2026-12-29 |
| [0007](0007-desktop-ui-redesign.md) | 桌面壳界面视觉重设计与报告排版 | Accepted | 2026-12-29 |
| [0008](0008-per-model-settings-status-bar.md) | 按模型设置与主页三级联动、状态栏 | Accepted | 2026-12-29 |
| [0009](0009-certificate-ocr-config-tutorials.md) | 可移植证书、OCR 配置与教程 | Accepted | 2026-12-29 |
| [0010](0010-workspace-layout-progress-band.md) | 工作区布局与全宽进度带 | Accepted | 2026-12-29 |
| [0011](0011-seed-replay-forensics.md) | Seed 重放取证 | Accepted | 2026-12-29 |
| [0012](0012-tips-panel-button-gating.md) | 提示卡承载消息与运行按钮门控 | Accepted | 2026-12-29 |
| [0013](0013-progress-band-compact-tips-scroll.md) | 进度带紧凑化与提示卡固定高度滚动 | Accepted | 2026-12-29 |
| [0014](0014-release-engineering-about-page.md) | 发布工程与关于页 | Accepted | 2026-12-29 |
| [0015](0015-multimodal-main-review.md) | 多模态主审查（全页图像 + 分批） | Accepted | 2026-12-29 |
| [0016](0016-long-paper-stability-partial-json-progress-cache.md) | 长论文稳定性：批次容错与断点续跑、partialjson 抢救、进度带批次节点、缓存目录与中文安装向导 | Accepted | 2026-12-30 |
| [0017](0017-report-retention-export-batch-display.md) | 报告留底与导出、文件夹报错指引、批量汇总表与进度带单篇化 | Accepted | 2026-12-30 |
| [0018](0018-settings-tabs-usage-guide-wording.md) | 设置页选项卡化、使用向导三模式图文教程、导出文案修正 | Accepted | 2026-12-30 |
| [0019](0019-max-tokens-setting-help.md) | max_tokens 可配置化（CLI/env/设置 textbox）与经典值/最大值帮助信息 | Accepted | 2026-12-30 |
| [0020](0020-single-nested-lift-salvage-cause.md) | single 模式嵌套上移与抢救原因标注区分（length/structure） | Accepted | 2026-12-30 |
| [0021](0021-llm-boundary-contract-unified-ingest.md) | LLM 输出边界契约：json_schema 生产端强制优先 + 摄入统一归一化→校验 | Accepted | 2026-12-30 |
| [0022](0022-update-check-about-in-settings.md) | 更新检查（GitHub releases/latest）、关于并入设置选项卡、顶栏条件链接 | Accepted | 2026-12-31 |
| [0023](0023-version-single-source.md) | 版本号单一真相源（__version__）+ 派生同步 + 一致性门禁 | Accepted | 2026-12-31 |
