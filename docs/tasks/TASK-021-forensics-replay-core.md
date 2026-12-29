# TASK-021: 取证重放算法核心（numpy + 假设 schema + 仿射匹配 + 统计评分 + 单元测试）

- 状态：Pending
- 依赖：无（科学核心，独立可测；后续 022 沙箱、023 提取、024 集成在此基础上）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §3§5§6（权威）；`docs/research/seed-replay-forensics.md` §2.1§3.4（数学与阈值蓝本）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

实现 seed 重放取证的**进程内算法库**（暂不含子进程隔离、不接 pipeline、不做数值提取）：常用种子枚举 × legacy/PCG64 × uniform/normal，仿射不变拟合 + 有序块生长 + 舍入容差 + 富余 bits 评分 + A/B/C 阈值分级。新增 numpy 依赖。用合成 seed-42 fixture 做单元测试证明能检出铁证、负对照不误报。

## 禁区

不改 `desktop/`、`docs/`（组长维护）、RULES/AGENTS；不接 pipeline/CLI/config（024 做）；不做子进程沙箱（022 做）；不做 PDF/SI 数值提取（023 做）；不做 VLM（025 做）；不引入 numpy/openpyxl 之外的新依赖（openpyxl 属 023）；不 git commit/push；禁止提问；临时脚本/中间文件放 `scratch/`；不写真实密钥；Google Python Style（≤80 列、4 空格、Google docstring Args/Returns/Raises、全量类型标注、导入三组排序）；测试禁真实网络/付费 API/真实论文 PDF（见 tests/README）。

## 环境

pixi 管理。numpy 加入 `pixi.toml` 的 `[pypi-dependencies]`（与 cryptography 并列，`numpy = "*"`）与 `pyproject.toml` 依赖；`pixi install` 同步。命令统一 `pixi run ruff check .`、`pixi run ruff format --check .`、`pixi run pytest -q`。

## 模块设计（新建 `src/paper_ethical_reviewer/forensics/`）

### `schema.py`（pydantic，extra=forbid）
- `ReplayHypothesis`：`generator: Literal["legacy","pcg64"]`、`distribution: Literal["uniform","normal"]`、`seeds: list[int]`（每项 0≤seed≤2³²−1，数量上限如 ≤10⁶，去重保序）、`precision: int`（打印小数位，≥0）、`max_points: int`（序列长度上限，如 ≤4096）、`max_offset: int`（流内偏移搜索上限）。带合理默认与护栏校验。
- `CandidateSequence`：`values: list[float]`（长度上限）、可选锚点字段（document/location，供 024 用，本卡可先留空默认）。
- `ReplayMatch`：`seed/generator/distribution/offset/a/b/n/excess_bits/residuals/grade`（grade∈A/B/C）。

### `seeds.py`
- `common_seeds() -> list[int]`：0–1023 + 常用（42/123/1234/12345/666/777/999/9999/年份 1990–2030/31415/2³¹−1/默认 5489/123456789/2000000 等），去重保序。

### `scoring.py`
- `single_value_pvalue(tol, sd) -> float`：`2·tol/(sd·√2π)`。
- `tolerance(precision, value_range) -> float`：`max(1.5×10⁻precision, 1e-4×value_range)`。
- `excess_bits(n, p_value, search_space) -> float`：`(n−2)·log₂(1/p_value) − log₂(search_space)`（n≤2 返回 0/负）。
- `grade(n, excess_bits) -> Literal["A","B","C"]`：A=n≥20 且 ≥30 bits，或 n≥12 且 ≥44 bits；B=8≤n<20 且 ≥20 bits；其余 C。阈值常量集中定义便于 024 调。

### `replay.py`
- `replay_sequence(values: CandidateSequence, hyp: ReplayHypothesis) -> list[ReplayMatch]`：
  1. 对每个 seed × generator 生成标准流（legacy `RandomState(seed)`；pcg64 `default_rng(seed)`），按 distribution 取 uniform/normal 抽样（normal 注意 legacy 成对消耗，覆盖奇偶对齐窗口）。
  2. 在流内偏移窗口（0..max_offset）滑窗取与 values 等长片段，做**仿射最小二乘拟合** `value≈a+b·z`。
  3. 以舍入容差判逐点吻合，向两端**生长成块**，记录最长吻合块 n、残差、a/b/offset。
  4. 计算 excess_bits（search_space=种子数×偏移数×起点自由度），分级。
  5. 返回达 B 级及以上的匹配（按 excess_bits 降序），C 级可留作线索但不强制返回。
- v1 用**直接枚举 + 拟合**（常用种子 ~10³ × 偏移，单篇分钟级即可），**不实现** rngdetect 的 12GB 指纹索引（语料级优化，后续）；舍入列若纯指纹不可行可先用滑窗相关/逐点容差近似，注明假设。
- 纯函数、无副作用、无网络/文件写；可被 022 子进程直接调用。

## 测试（`tests/unit/test_forensics_*.py` + `tests/fixtures/` 生成脚本）

用脚本合成已知数据（不依赖真实论文）：
1. **铁证检出**：`np.random.seed(42)` 生成 normal 序列（如 30 点，打印 2 位小数）→ replay 命中 seed=42、generator=legacy、n≥20、grade=A、excess_bits≥30。
2. **仿射不变**：把上述数据 `a+b·z` 缩放平移（如 ×3.7+12）→ 仍命中同 seed，拟合 a/b 接近真值。
3. **负对照**：与任何常用种子流无关的随机数据（如 seed=999999 生成或手工不规则值）→ 无 B 级及以上匹配（不误报）。
4. **舍入容差**：4 位小数 vs 2 位小数数据均能检出，bits 随精度合理变化。
5. **pcg64 小种子**：`default_rng(42)` 生成 → 命中 generator=pcg64。
6. **schema 护栏**：非法 seed（负/超 2³²−1）、空 seeds、超长度 values 被 pydantic 拒绝。
7. **评分单调**：n 越大/精度越高 excess_bits 越大；grade 阈值边界正确。
- 合成 fixture 生成脚本放 `tests/fixtures/`（可复现）；测试用 `tmp_path`，不写仓库目录；不 mock 被测模块自身。

## 验证（同步跑完，返回真实数字）

1. `pixi install`（numpy 装入）✓。
2. `pixi run ruff check .` ✓、`pixi run ruff format --check .` ✓。
3. `pixi run pytest -q` 全通过（含新增 forensics 测试；报告新增用例数与总 passed 数）。
4. 微基准（可选，scratch/）：单序列常用种子枚举耗时量级，佐证分钟级可行。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿且铁证/仿射/负对照/舍入/pcg64/schema/评分用例齐全；模块纯函数无副作用、未接 pipeline/沙箱/提取；numpy 依赖正确入库；git status 仅 src/forensics + tests + pixi.toml/pixi.lock/pyproject.toml；负对照确实不误报（组长独立重跑关键用例）。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字（pytest 新增/总数）、算法假设与待决（如舍入通道近似、search_space 口径）、未做项（沙箱/提取/集成属后续卡）。

## 验收记录

（组长验收后追加）