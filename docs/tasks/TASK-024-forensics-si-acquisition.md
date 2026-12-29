# TASK-024: 取证数值提取框架 + SI/数据文件直读（xlsx/csv/txt，零转录误差通道）

- 状态：Accepted
- 依赖：TASK-021（CandidateSequence/ReplayHypothesis schema）、TASK-022（沙箱，供端到端验证调用）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §4（通道优先级）§5；`docs/research/seed-replay-forensics.md` §6.1（SI 直读为零误差主力通道）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现取证数值获取的**第一通道**：从 SI/数据寄存文件（xlsx/csv/txt）直读数值序列为 `CandidateSequence`（零转录误差，调研中 Blacklight 多数命中来源）。新增 openpyxl 依赖。建立提取模块 API 与测试。**本卡不接 discover/pipeline**（现有 discover 仅识别 PDF，接入留 026），不做 PDF 文本层/矢量层（025）、不做 VLM（027）。

## 禁区

不改 `desktop/`、`docs/`（组长维护）、RULES/AGENTS；不改 discover.py/extract/pipeline/cli/config 的现有语义（接入属 026）；不改 021/022 算法与沙箱语义；不做 PDF 解析（025）/VLM（027）；除 openpyxl 外不新增第三方依赖；不 git commit/push；禁止提问；临时脚本 scratch/；不写真实密钥；Google Python Style；测试禁真实网络/付费 API/真实论文 PDF（tests/README，样本用脚本合成）。

## 环境

pixi 管理。openpyxl 加入 `pixi.toml` `[pypi-dependencies]` 与 `pyproject.toml`；`pixi install`。命令 `pixi run ruff check .` / `ruff format --check .` / `pytest -q`。

## 现状定位（先读）

- `src/paper_ethical_reviewer/forensics/schema.py`：`CandidateSequence`（values: list[float] + document/location 锚点）、`ReplayHypothesis`、`ReplayMatch`。
- `src/paper_ethical_reviewer/discover.py`：`DocumentSpec(path, role∈{main,si}, sha256)`、`PaperSpec`；`_is_pdf` 仅 .pdf。**当前不发现 xlsx/csv/txt**——本卡不改它，提取库直接接收文件路径。
- `src/paper_ethical_reviewer/forensics/sandbox.py`：`run_replay_sandboxed`（端到端验证用）。

## 模块设计（`src/paper_ethical_reviewer/forensics/acquire.py`）

- `extract_from_data_file(path: Path) -> list[CandidateSequence]`：按后缀分派 reader，读取数值列/表为候选序列：
  - **xlsx**（openpyxl，read_only/data_only）：逐 sheet 逐列检测数值列（跳过表头/文本列），每个数值列产一条 CandidateSequence；location 锚点含 `sheet名 + 列号/列名 + 行范围`。
  - **csv**（标准库 csv）：检测数值列（首行作表头或自动判定），每列一条序列；location 含列名/列号 + 行范围。
  - **txt**：按空白/逗号分列，检测纯数值列；location 含列号 + 行范围。
  - 数值列判定：该列有效数值占比达阈值（如 ≥80%）且长度 ≥ 最小块（8）；跳过空列/文本列/常量列；保留原始打印精度信息（供 hyp.precision，可记入 location 或返回元数据）。
- 可扩展返回类型（如 `AcquisitionResult` 含 sequences + 每序列 precision/来源元数据），便于 025/026 复用；CandidateSequence 的 location 字符串编码锚点（页/区/单元格坐标体系，与现有 Evidence 锚点一致）。
- 纯函数式读取，不写文件、不网络；损坏/不可读文件抛清晰异常或返回空（注明假设）。
- 后缀大小写不敏感；不支持的后缀（如 .mat/.docx）本卡返回空或抛 NotImplementedError（注明，mat/docx 后续）。

## 测试（`tests/unit/test_forensics_acquire.py` + `tests/fixtures/` 合成脚本）

合成数据文件（脚本生成，seed-42 等已知种子写入 xlsx/csv/txt，不依赖真实论文）：
1. **xlsx 直读→重放铁证**：seed-42 normal 30 点写入 xlsx 某列 → extract 得序列 → run_replay_sandboxed（或 replay_sequence）命中 seed=42 A 级。
2. **csv 直读→铁证**：同上 csv。
3. **txt 直读→铁证**：同上 txt。
4. **数值列检测**：混合文本列+数值列+常量列+空列 → 仅数值列产出序列；表头正确跳过。
5. **锚点**：location 含 sheet/列/行信息，可定位。
6. **多列多 sheet**：xlsx 多 sheet 多列各产序列。
7. **精度**：2 位 vs 4 位小数文件，precision 元数据正确。
8. **边界**：空文件/纯文本文件/不支持后缀 → 空或清晰异常；损坏 xlsx 不崩溃。
- 合成脚本放 tests/fixtures/（可复现）；临时文件 tmp_path；不 mock 被测模块自身。

## 验证（同步跑完，返回真实数字）

1. `pixi install`（openpyxl 装入）✓。
2. `pixi run ruff check .` ✓、`ruff format --check .` ✓。
3. `pixi run pytest -q` 全通过（报告新增用例数与总 passed）。
4. 端到端探针：合成 seed-42 xlsx → extract → 沙箱重放 → A 级（scratch/ 或测试内）。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿（xlsx/csv/txt 直读→铁证、数值列检测、锚点、精度、边界齐全）；openpyxl 依赖入库；提取库纯读无副作用、未改 discover/pipeline/021/022 语义；git status 仅 src/forensics/acquire + tests + pixi/pyproject；组长独立重跑 xlsx→沙箱铁证。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字、假设与待决（数值列阈值、precision 推断、不支持后缀处理）、未做项（PDF 025/集成 026/VLM 027）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`ruff check .` ✓、`ruff format --check .` ✓（69 文件）、`pytest -q` **538 passed**（新增 27：26 单元 + 1 集成）✓；openpyxl 3.1.5 装入。git 范围：acquire.py + si_data_factory.py + 2 测试 + pixi.toml/lock/pyproject（+ ADR-0011 PDF 提示后续约定）。代码审阅：acquire.py 纯读无副作用；_analyze_table 数值列检测（占比≥0.8、最小长度 8、首非数值视表头跳过、常量列 min==max 跳过、空列跳过、MAX_POINTS=4096 截断）；precision 取列内最大小数位（decimal.Decimal exponent，上限 17）；location 锚点 file/sheet/column/column_name/rows/precision；xlsx openpyxl read_only/data_only + 延迟导入 + finally workbook.close()；csv utf-8-sig；txt 逗号/空白分列；后缀大小写不敏感，不支持后缀 UnsupportedFileTypeError、缺失/损坏 DataAcquisitionError。**组长独立探针**：合成 seed-42 xlsx→提取→沙箱重放 A 级 n=30 precision=2 锚点 rows=2-31；csv→A 级；纯文本文件→0 序列；.docx→UnsupportedFileTypeError。**采信的假设**：数值占比阈值 0.8/最小长度 8；首非数值单元格视表头；precision 列内最大小数位；超长截断 MAX_POINTS；不支持/缺失后缀抛异常，空文件/纯文本/空 sheet 返回空。**未做项**（后续卡）：PDF 文本层/矢量层 025、discover/pipeline 集成 026（含更新 TASK-023 PDF-only 提示）、VLM 027。提交：本次 feat commit。