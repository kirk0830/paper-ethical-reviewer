# TASK-028: 取证 pipeline stage 编排（acquire→重放→披露→分级→issues + 复现包 + 改 PDF 提示）

- 状态：Accepted
- 依赖：TASK-021/022/024/025/027（核心/沙箱/SI/PDF 提取/配置发现均已就绪）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §1§4§6（权威）；`docs/research/seed-replay-forensics.md` §6.1
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

把取证能力接进产品：在 `pipeline.review_paper` 抽取后、按 `cfg.forensics.enabled`（默认关闭）插入取证 stage——收集候选数值（SI 直读 + PDF 文本层表 + 矢量）→ 沙箱重放 → 披露检测降级 → A/B/C 分级 → A/B 级合并进 `review_result.issues`（category=rng_seed_replay，复用 evidence_grade）、C 级记 limitations → 写可独立重跑复现包。**同步更新 TASK-023 的 PDF-only 提示**（区分主审查与可选取证）。

## 禁区

不改 `desktop/` 除 PDF-only 提示文案外的部分、`docs/`（组长维护）、RULES/AGENTS；不做 VLM（029）/桌面取证 UI（030）；不改 021/022/024/025/027 语义；不破坏默认关闭时的现有审查流程（回归须全绿）；不 git commit/push；禁止提问；临时脚本 scratch/；不写真实密钥；Google Python Style；测试禁真实网络/付费 API/真实论文 PDF（合成 fixture）。

## 环境

pixi 管理。命令 `pixi run ruff check .` / `ruff format --check .` / `pytest -q`。

## 现状定位（先读）

- `pipeline.py` `review_paper`：抽取 documents→LLM review→write_report；`run_review` 编排。`cfg.forensics.enabled`/`seed_budget`/`time_budget_s`（027）。`paper.data_documents`（SI 数据文件，027）。
- `forensics/acquire.py`：`acquire_data_file(path)->AcquisitionResult`（sequences: AcquiredSequence，含 precision）。
- `forensics/pdf_acquire.py`：`extract_tables_from_markdown(md, source=)`、`extract_vector_coordinates(pdf_path, page_index=)`、`agree_sequences(local, ocr, tol=)`。
- `forensics/sandbox.py`：`run_replay_sandboxed(values, hyp, timeout_s=, memory_limit_mb=, cache=, min_grade=)`、`ForensicsCache`。
- `forensics/schema.py`：`ReplayHypothesis`（generator/distribution/seeds/precision/max_points/max_offset）、`ReplayMatch`（seed/generator/distribution/offset/a/b/n/excess_bits/residuals/grade）、`CandidateSequence`。
- `llm/schema.py`：`Issue`（category/severity/evidence_grade∈A/B/C/D/title/description/evidence[]/rationale/suggestion）、`Evidence`（document/location/quote）、`ReviewResult`（verdict/issues/limitations）。
- `report.py`：`write_report(output_dir, paper, review_result, run_meta, llm_raw)`。
- `desktop/index.html`：`#path-hint` 后的 `.input-note`（TASK-023 PDF-only 提示）。

## 模块设计

### `forensics/stage.py`
- `run_forensics_stage(paper, *, markdown_by_file, cfg, cache, emit=None, cancel_event=None) -> ForensicsOutcome`：
  1. **收集候选**：`paper.data_documents` 逐文件 `acquire_data_file`；PDF 文本层用各文档抽取 Markdown `extract_tables_from_markdown`；矢量层对 PDF 页 `extract_vector_coordinates`（可配置开关/页数上限，避免耗时）。本地/OCR 双通道可用时 `agree_sequences` 仅一致值计证据（封顶）。
  2. **披露检测先行**：正则扫正文/图注 Markdown（simulation/synthetic/jitter/imputation/practice dataset/seed/模拟/合成/插补/示意 等），命中则该序列降级为「已披露，不告警」（记 limitations，不进 issues）。LLM 问答披露检测留 029/后续（本卡正则）。
  3. **重放**：对每条候选构造 `ReplayHypothesis`（generator∈{legacy,pcg64}、distribution∈{uniform,normal}、seeds=common_seeds() 截断至 seed_budget、precision 取自 acquire 元数据、max_offset 默认）；`run_replay_sandboxed`（timeout_s=time_budget_s、ForensicsCache 幂等）。
  4. **分级合并**：A/B 级匹配→`Issue`（category="rng_seed_replay"、severity 按 grade（A→major/critical、B→minor/major 自定）、evidence_grade=match.grade、title/description 含 seed/generator/n/excess_bits、evidence 用 CandidateSequence 锚点 document/location、rationale 写「数值与生成器 X(seed=Y) 输出精确吻合，巧合概率 < 2^-bits」措辞纪律，不写「造假」）；C 级/披露命中→limitations。
  5. **复现包**：为 A/B 级 finding 生成自包含 `replay.py`（固定重放脚本，含 seed/分布/仿射 a,b/offset/数据）+ `compare.csv`（逐点观测 vs 重放 vs 残差），写入 `reports/<paper-id>/forensics/`。
- `ForensicsOutcome`：issues: list[Issue]、limitations: list[str]、report_subdir: Path|None、统计（候选数/匹配数/披露数）。
- 取消检查点（cancel_event）；纯编排，不改算法。

### `pipeline.py`
- `review_paper` 在 LLM review 后（或抽取后，注明顺序假设）按 `cfg.forensics.enabled` 调 `run_forensics_stage`，把 issues 合并进 review_result.issues、limitations 合并、复现包目录写入 run_meta；发射 `forensics_started`/`forensics_finished` 事件（含匹配数）。默认关闭时完全跳过（零影响）。
- `--forensics` 覆盖（027 已写 cfg）在此实际消费。

### `desktop/index.html`（PDF-only 提示更新）
- `.input-note` 文案改为区分两条流，例如：「注意：主审查当前版本（v0.1.0）仅支持 PDF 文件，SI 若为 Word 等请先转为 PDF。可选数值取证（默认关闭）可直接读取 xlsx/csv/txt 补充材料。」（措辞可微调，须区分主审查 PDF-only 与可选取证 SI 直读）。

## 测试

- integration：合成 seed-42 xlsx SI + 自造 PDF → cfg.forensics.enabled=True 跑 review（假 LLM）→ report.issues 含 rng_seed_replay A 级、复现包 replay.py/compare.csv 存在且可独立重跑（子进程跑 replay.py 验证）；默认关闭→无取证 issue、流程不回归；披露命中（图注含 simulated）→降级 limitations 不进 issues。
- unit：披露正则、分级→Issue 映射、措辞纪律（不含「造假」）、复现包内容。
- 合成 fixture（fixtures 脚本），tmp_path，假 LLM/OCR（httpx.MockTransport），不 mock 被测模块自身。

## 验证（同步跑完，返回真实数字）

1. `pixi run ruff check .` ✓、`ruff format --check .` ✓。
2. `pixi run pytest -q` 全通过（报告新增/总 passed；默认关闭回归不回归）。
3. 端到端探针：合成 seed-42 SI + enabled=True → A 级 issue + 复现包可重跑；enabled=False → 跳过。
4. `cd desktop && npm run build` ✓（PDF 提示文案改动）。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿（取证启用检出 A 级 issue + 复现包可重跑 + 披露降级 + 默认关闭回归）；措辞纪律（不写「造假」）；PDF 提示区分两条流；默认关闭零影响；git 范围 src/forensics/stage + pipeline + report(若改) + desktop/index.html + tests；组长独立重跑端到端探针。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字、假设与待决（stage 插入顺序、矢量页数上限、severity 映射、披露词表）、未做项（VLM 029/桌面 UI 030/LLM 披露问答）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`ruff check .` ✓、`ruff format --check .` ✓（76 文件）、`pytest -q` **638 passed**（新增 16：10 单元 + 6 集成，基线 622 零回归）✓、`npm run build` ✓（PDF 提示已区分主审查 PDF-only 与可选取证 xlsx/csv/txt）。stage.py 审阅：三路收集（SI 直读上限 A / PDF Markdown 表双通道 agree 仅一致值计证据封顶 / 矢量上限 A）→ 披露正则先行（simulat*/synthetic*/jitter*/imput*/seed*/practice dataset + 模拟/合成/插补/示意，论文级降级）→ 四组合（legacy/pcg64 × uniform/normal）沙箱重放（seed_budget 截断/time_budget_s/ForensicsCache/min_grade=C）→ _downgrade_grade 通道封顶 → A/B 映射 Issue（category=rng_seed_replay、severity A→major/B→minor、evidence 锚点、措辞「精确吻合/巧合概率<2^-bits」）→ C/披露记 limitations → 自包含 replay.py（仅 numpy）+compare.csv 复现包（_locate_block 定位块起点）。pipeline.py：_run_forensics 按 cfg.forensics.enabled 在 LLM 后/写报告前调用，合并 issues/limitations、run_meta.forensics、forensics_started/finished 事件、ForensicsCache(cache_root)，默认关闭跳过。**组长独立端到端探针**：合成 seed-42 xlsx SI + enabled=True → issues=[(rng_seed_replay,A,major)]、candidate=1/match=1、标题「数值序列与 numpy RandomState(seed=42) 重放输出精确吻合」、**含「造假」=False**；replay.py 存在、子进程 `python -I replay.py` 退出码 0、stdout seed=42/legacy/normal/offset=0/n=30/max|residual|=0.00564<tol=0.015（复现包可独立重跑）。**采信的假设**：stage 插 LLM 后/写报告前；矢量默认 8 页/PDF（stage 参数，0 禁用，未加配置键）；severity A→major/B→minor；披露论文级降级；双通道 tol=1e-9、单通道直接采用、partial 封顶 B；复现包首条无后缀后续 _2。**未做项**：VLM 030、桌面取证 UI 031、LLM 披露问答。提交：本次 feat commit。