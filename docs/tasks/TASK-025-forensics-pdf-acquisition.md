# TASK-025: 取证 PDF 数值提取（文本层表格双通道 + 矢量层 spike）

- 状态：Accepted
- 依赖：TASK-024（acquire.py 数值列检测框架 `_analyze_table`/`_Table`/`AcquiredSequence`）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §4；`docs/research/seed-replay-forensics.md` §6.1（矢量层 tier-1 主力、pypdfium2 API 不确定）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

取证数值获取的 PDF 通道：① **文本层表格提取**（确定交付）——从已抽取的 Markdown/文本解析数值表为候选序列，复用 024 的数值列检测框架；② **矢量层 spike**（隔离不确定性）——调研 pypdfium2 是否暴露绘图对象/操作符级 API，可行则实现最小矢量坐标提取，不可行则产出 spike 报告 + 备选方案（pdfminer.six/pypdf），不强行耗尽预算。

## 禁区

不改 `desktop/`、`docs/`（组长维护）、RULES/AGENTS；不接 discover/pipeline/cli/config（026）；不改 021/022/024 语义（可复用 acquire 的内部框架，必要时把 `_analyze_table`/`_Table` 提升为可复用导出，但不改其检测逻辑）；不做 VLM（027）；不 git commit/push；禁止提问；临时脚本/spike 产物 scratch/；不写真实密钥；Google Python Style；测试禁真实网络/付费 API/真实论文 PDF（合成 PDF 用 fixtures 生成脚本）。

## 环境

pixi 管理。pypdfium2 已是依赖。矢量层若需 pdfminer.six：**先 spike 论证必要性**，确需才加 `[pypi-dependencies]`（注明）；否则不加。命令 `pixi run ruff check .` / `ruff format --check .` / `pytest -q`。

## 现状定位（先读）

- `src/paper_ethical_reviewer/forensics/acquire.py`：`_Table`/`_analyze_table`/`AcquiredSequence`/`AcquisitionResult`（数值列检测：占比≥0.8/最小 8/跳表头/常量/空列）。复用此框架处理 PDF 表格。
- `src/paper_ethical_reviewer/extract/`：local.py（pypdfium2 文本层）、service.py（抽取编排，产出 Markdown）、mineru_api.py/paddleocr_api.py（云 OCR Markdown）。PDF 文本层表格来自这些 Markdown 输出。
- `src/paper_ethical_reviewer/forensics/schema.py`：CandidateSequence。

## 模块设计（`src/paper_ethical_reviewer/forensics/pdf_acquire.py`）

### A. 文本层表格提取（确定交付）
- `extract_tables_from_markdown(markdown: str, *, source: str) -> list[AcquiredSequence]`：解析 Markdown 管道表格（`| a | b |` + 分隔行）为 `_Table`，复用 `_analyze_table` 检测数值列；location 锚点含 source（文件/页）+ 表序号 + 列/行。
- `extract_tables_from_text(text: str, *, source: str) -> list[AcquiredSequence]`：解析空白对齐的纯文本表（可选，若 Markdown 已覆盖可简化）。
- **双通道一致性接口**：`agree_sequences(local: list[AcquiredSequence], ocr: list[AcquiredSequence], *, tol) -> ...` 或等价函数——按列/表对齐比较本地与 OCR 数值，仅一致数值计证据（不一致标记疑转录误差，封顶降级，供 026/027 用）。本卡实现比较逻辑 + 单元测试（合成两份 Markdown，一致/不一致用例）；真实跑两抽取器属 026 集成。

### B. 矢量层 spike（隔离不确定性，先调研后实现）
- 调研 pypdfium2 是否暴露页面绘图对象（path/curve/line）或 content-stream 操作符 API（如 `page.get_objects()` 遍历 path 对象取坐标）。在 scratch/ 写 spike 脚本验证。
- **可行**：实现 `extract_vector_coordinates(pdf_path, *, page_index) -> list[AcquiredSequence]`，取散点/柱标记坐标（保绘制顺序与高精度），复用数值列框架；合成 PDF（fixtures 脚本画已知坐标散点）测试检出。
- **不可行/受限**：产出 spike 报告（scratch/，结论+证据），评估 pdfminer.six（LTCurve/LTLine/LTRect）或 pypdf content-stream 备选；**不强行加依赖/耗尽预算**，把矢量实现留作后续卡（在交付报告注明剩余范围与建议）。文本层交付不受矢量结果影响。

## 测试（`tests/unit/test_forensics_pdf_acquire.py` + 必要时 integration + fixtures 合成脚本）

1. **Markdown 表格→序列**：合成含数值表的 Markdown（seed-42 数据）→ extract_tables_from_markdown → 序列 → 重放命中 A 级。
2. **数值列检测复用**：文本列/常量列/空列跳过，表头跳过（与 024 一致）。
3. **双通道一致**：两份相同数值 Markdown → 一致；改动若干值 → 标记不一致。
4. **锚点**：location 含 source/表序/列/行。
5. **矢量（若实现）**：合成画已知坐标散点的 PDF → 提取坐标 → 与真值一致；保绘制顺序。
6. **边界**：无表格 Markdown → 空；畸形表格不崩溃。
- 合成 PDF/Markdown 脚本放 tests/fixtures/（可复现，不依赖真实论文）；临时文件 tmp_path；不 mock 被测模块自身。

## 验证（同步跑完，返回真实数字）

1. `pixi run ruff check .` ✓、`ruff format --check .` ✓。
2. `pixi run pytest -q` 全通过（报告新增/总 passed）。
3. 文本层端到端探针：合成 seed-42 Markdown 表→提取→沙箱重放→A 级。
4. 矢量 spike 结论（可行/不可行 + 证据），若实现则附合成 PDF 坐标探针。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿；文本层表格提取确定交付（Markdown→序列→铁证、数值列检测、双通道一致性、锚点、边界）；矢量 spike 有明确结论与证据（实现或备选建议），未耗尽预算；未改 021/022/024 语义、未接 pipeline；git 范围仅 src/forensics/pdf_acquire + tests + fixtures（+ 必要依赖）；组长独立重跑文本层铁证。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字、**矢量 spike 结论（可行/不可行+证据+建议）**、假设与待决、未做项（矢量若未实现的剩余范围、集成 026/VLM 027）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`ruff check .` ✓、`ruff format --check .` ✓（73 文件）、`pytest -q` **556 passed**（新增 18：17 单元 + 1 集成）✓。acquire.py 重构审阅：`_Table→Table`、`_analyze_table→analyze_table` 公开化并加 document/source_label/anchor_parts 参数，**数值列检测循环体未改**；旧 `_analyze_table` 保留为薄包装（SI 锚点 file/sheet/column 格式不变），024 行为保持（538→556 全绿）。pdf_acquire.py 审阅：Markdown 管道表解析（表头+分隔行识别、页锚点 `<!-- page: N -->`、表序编号、畸形表不崩溃）；agree_sequences 双通道对齐（位置键 table/page/column + 列名回退）、逐点容差比对、status agree/partial/mismatch/local_only/ocr_only、grade_cap A/B/C、evidence_candidates 仅取一致值；矢量层 pypdfium2 原生 `get_objects()`+`FPDFPath_GetDrawMode/CountSegments/GetPathSegment/GetClose` 筛闭合填充路径、包围盒中心 x/y+宽高、量化 4 位小数、finally page/document.close()，**无新依赖**。**组长独立探针**：Markdown seed-42 表→提取→沙箱 A 级 n=30 锚点 table=1;page=3;precision=2；双通道相同→agree/A；改一值→partial/B mismatch idx=(4,)。**矢量 spike 结论：可行**（scratch/spike-vector-report.md）：合成 30 散点坐标与真值最大误差 0.0，x 重放 seed-42 A 级 154.4 bits、y 重放 seed-1234 A 级 159.9 bits。**采信的假设**：extract_tables_from_text 未实现（本地直提单空格文本流空白对齐不可靠，文本层双通道以 MinerU/PaddleOCR Markdown 为主）；矢量取闭合填充路径包围盒中心、量化 4 位小数，未做形状分类/坐标轴反算/多面板分组（进阶留后续）；agree 对齐位置键+列名回退、容差调用方传入。**未做项**：矢量进阶（形状分类/轴反算/多面板）、026 集成（pipeline/config/CLI/披露分级）、027 VLM、真实双抽取器端到端对表。提交：本次 feat commit。