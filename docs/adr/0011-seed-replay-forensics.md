# ADR-0011: 可选 seed 重放数值取证 stage（受约束取证原语，默认关闭）

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/research/seed-replay-forensics.md`（调研依据，含 55 条来源与微基准）；ADR-0005（输出 schema 1.1）、ADR-0002（OCR 分层）、ADR-0003（pypdfium2 本地抽取）；`docs/design.md` §6§7
- 用户确认（2026-12-29）：同意立项进入实现；按「重放例程 → 数值提取 → 阈值分级与报告集成 → 视觉兜底 → 桌面 UI」拆卡串行派发。

## 背景

调研确认 seed 重放取证可行且非假想：2026-10 起 730+ 篇公开命中，源头个案即用 `np.random.seed(42)` 对 Nature BME 矢量图坐标 100% 精确重放。开源工具 rngdetect（Apache-2.0）给出成熟方法蓝本（仿射不变指纹匹配、2⁻⁴⁴ 假阳性阈值、实证 0 误报）。单篇级别只枚举常用种子即可分钟级完成。用户原始设想「VLM 识图取数 + numpy 比对」方向正确，但调研修正两点：识图是最弱通道（应兜底而非主力），沙箱应开放固定取证原语而非任意代码执行。

术语定义：
- **seed 重放（seed replay）**：用某随机数生成器的固定种子重新生成随机数序列，与论文报告数值逐点比对。
- **仿射不变匹配**：把论文数值建模为 `value = a + b·z`（z 为标准随机流抽取），最小二乘拟合 a/b，自动吸收坐标轴缩放与分布 loc/scale，无需先验知道均值/标准差。
- **富余 bits（excess bits）**：匹配携带的证据量 `(n−2)·log₂(1/p_value)` 减去 `log₂(搜索空间)`；p_value 为单值巧合概率，n 为块长度（2 点被拟合 a/b 消耗）。
- **取证原语**：我方审计过的确定性重放例程；LLM 输出被降级为受 schema 约束的数据（数值序列 + 假设参数），不执行 LLM 生成的代码。

## 决策

### 1. 功能定位与发布纪律

- **默认关闭、显式可选**的流水线 stage；未启用时对现有审查流程零影响（子进程按需拉起）。
- 定位为「给用户内部的审查证据包」，**不是自动举报系统**；措辞写「数值与生成器 X（seed=Y）输出精确吻合（巧合概率 < 2⁻ⁿ bits）」，不写「造假」。
- **披露检测先行**：正文/图注/README 出现 simulation/synthetic/jitter/imputation/practice dataset/seed 等（正则 + 一次 LLM 问答）→ 降级为「已披露，不告警」。
- 证据 **A/B/C 分级** + 附可独立重跑的复现包（replay.py + compare.csv）。

### 2. 架构：受约束取证原语（方案 B，否决任意代码沙箱）

- 固定确定性重放例程由我方代码实现；LLM 仅负责（a）识图/转录数值、（b）以 JSON 提议假设参数，全量 pydantic 校验后喂给例程。
- **子进程隔离**：`subprocess` spawn 拉起专职 worker，`python -I -E`（隔离模式）；worker 仅 import numpy 与我方重放模块，不引入网络库。
- **Windows 资源限额**：Job Object API（ctypes）——`LIMIT_ACTIVE_TIME`（墙钟超时）、`LIMIT_PROCESS_MEMORY`（内存上限）、`LIMIT_KILL_ON_JOB_CLOSE`（父死子亡）；`Popen.communicate(timeout=)` 双保险。Linux/macOS 备用 `resource.setrlimit`。
- **循环护栏**：种子迭代硬上限（≤10⁶ seeds × ≤4k 点）、单文件 600 s 预算（对齐 rngdetect）、sha256 幂等缓存（复用 OCR 缓存模式）。
- 否决方案 A（LLM 任意代码沙箱）：PDF 对抗内容可诱导恶意代码（致命三组合），桌面单机无 microVM 基础设施，且结果不可复现。

### 3. 重放例程 v1（科学核心）

- **生成器**：numpy legacy（`RandomState`/`np.random.seed`，连带 SciPy `random_state=int`）+ numpy `default_rng`（PCG64）小/常用种子。R/MATLAB 后续跟进。
- **分布族**：uniform + normal（含 Box-Muller 奇偶对齐、反变换）；离散分布（binomial/poisson）v1 不覆盖。
- **种子集合**：0–1023 + 人类常用（42/123/1234/12345/666/777/999/9999/年份 1990–2030/31415/2³¹−1/默认 5489/123456789 等）；可选日期种子后续。
- **匹配四层**（借鉴 rngdetect）：① 仿射不变拟合；② 连续 4 值仿射不变量指纹查表 + 候选最小二乘验证 + 向两端生长成块；③ 舍入列滑窗相关性扫描（先去多项式趋势，ρ=1 对齐）；④ 无序/配对/趋势专路（v1 先做有序数据轴，无序后续）。
- **评分**：`p_value = 2·tol/(sd·√2π)`，`tol = max(1.5×打印精度, 1e-4×值域)`；块携带 `(n−2)·log₂(1/p_value)` bits，减 `log₂(流数×偏移×起点)`；默认要求富余 ≥10 bits，单篇取语料级保守阈值。
- **诚实边界**：不检系统熵/密码学 RNG、超索引生成器、非仿射变换、离散分布；光栅弱检（封顶 B 级）；重度舍入列需 ~48 值起。

### 4. 数值获取通道（可靠性高→低）

1. **补充材料/数据寄存文件**（xlsx/csv/txt/mat）直读——零转录误差，Blacklight 多数命中来源；新增 openpyxl。
2. **PDF 矢量图形层**：解析 content stream 取散点/柱标记坐标（保绘制顺序与高精度，tier-1 主力）。pypdfium2 是否暴露操作符级 API 需工程 spike 验证（**不确定**）；备选 pdfminer.six/pypdf。
3. **PDF 文本层表格**：pypdfium2 直提 + 现有 MinerU/PaddleOCR 结构化输出**双通道对表**，数字一致才入库。
4. **光栅图/扫描页**：pypdfium2 高 DPI 渲染 → 视觉模型转录 → k=3 自一致性投票 + 与 2/3 通道交叉校验；仅一致数值计证据，封顶 B 级。

### 5. 假设参数 schema（pydantic，extra=forbid）

`{generator∈{legacy,pcg64}, distribution∈{uniform,normal}, seeds[]（|seed|≤2³²−1，数量上限）, precision, clip/transform, shape/offset}`；严格校验 + 长度/上限护栏。数值序列 float 数组带长度上限。

### 6. 证据分级与报告集成

- 复用现有 `Issue.evidence_grade`（A/B/C/D 已存在）：
  - **A（铁证）**：有序精确匹配 n≥20 且富余 ≥30 bits，或 n≥12 且 ≥44 bits；附 replay.py + compare.csv。
  - **B（强线索）**：8≤n<20 且 ≥20 bits，或光栅/双通道部分一致；标「需人工复核」。
  - **C（弱线索）**：低于 B 或逐点 digit 分歧（疑转录误差）；仅记录，不进 issues。
- `Issue.category="rng_seed_replay"`；evidence 用现有 Evidence（document/location/quote）+ 数值锚点（页码 + 区域 + 单元格坐标）。
- 复现包写入 `reports/<paper-id>/forensics/`（replay.py + compare.csv + checks.py）。
- pipeline：`review_paper` 在抽取后、按 `cfg.forensics.enabled` 插入取证 stage，产出的 A/B 级 finding 合并进 `review_result.issues`，C 级与披露命中记入 limitations/附录；披露检测先行降级。

### 7. 配置 / CLI / 环境变量

- `AppConfig` 新增 `ForensicsConfig`（`_Section`，extra=ignore）：`enabled: bool=False`、`seed_budget: int`、`time_budget_s: int=600`、`vision: VisionConfig`（base_url/model，密钥走凭据管理器）。
- `config set` 增 `forensics.enabled`（bool）、`forensics.*` 数值键；CLI `review --forensics/--no-forensics` 覆盖。
- 会话环境变量 `PAPER_REVIEW_FORENSICS_ENABLED`、`PAPER_REVIEW_FORENSICS_VISION_*`（桌面壳注入用，沿用 env_overrides 模式）。
- 视觉端点**可选**：DeepSeek 主端点无视觉，未配置时视觉通道禁用并显示引导（不报错）；SI/文本/矢量通道不依赖视觉。

### 8. 依赖与打包

- numpy（官方 Windows wheel，约 +13–15 MB，PyInstaller onedir 展开 +30–40 MB 估算待实测）；openpyxl（纯 Python，约 +1 MB）；pixi spec 增项。
- 未启用时无运行时影响（子进程按需拉起）。

### 9. 分卡（串行派发，一次一张）

- **TASK-021**：重放算法核心 + numpy 依赖 + 假设 schema + 统计评分 + 单元测试（合成 seed-42 fixture，进程内库，暂不含子进程隔离）。【已验收】
- **TASK-022**：受约束子进程沙箱（python -I -E + Job Object + 护栏 + sha256 缓存）包裹核心 + 集成测试。
- **TASK-024**：候选序列提取框架 + SI/数据文件直读（xlsx/csv/txt，openpyxl）→ 零转录误差通道 + 提取 schema + 测试。
- **TASK-025**：PDF 数值提取（文本层表格双通道对表 + 矢量层 spike/实现，pypdfium2 API 验证，备选 pdfminer.six/pypdf）。
- **TASK-027**：取证配置与发现接入——ForensicsConfig（enabled/seed_budget/time_budget/vision）+ CLI `--forensics` + `config set forensics.*` + env_overrides `PAPER_REVIEW_FORENSICS_*` + discover 扩展发现 SI 数据文件（xlsx/csv/txt，role=si，不破坏 PDF 主流程）。
- **TASK-028**：取证 pipeline stage 编排——acquire（SI+PDF 表+矢量）→ 沙箱重放 → 分级 → 合并 issues（category=rng_seed_replay，复用 evidence_grade）+ 披露检测（正则先行，LLM 问答可后续）+ 报告复现包（replay.py+compare.csv）+ **更新 TASK-023 PDF-only 提示**（区分主审查仍需 PDF 与可选取证可直读 xlsx/csv/txt SI，用户 2026-12-29 指出）。默认关闭。
- **TASK-033**：视觉端点配置 + VLM 兜底转录通道（k=3 自一致 + 跨通道，封顶 B 级）。
- **TASK-034**：桌面壳 UI（启用开关、视觉配置、证据展示）+ 证书扩展（可选）。

> 注：TASK-023（教程网址 + PDF-only 提示）、026（提示板块 + 按钮门控，ADR-0012）、029（工作进度紧凑 + 指标移入提示固定高度滚动，ADR-0013）为插入的非取证前端卡；提取拆 024（SI）/025（PDF，矢量 spike 已证可行）；集成拆 027（配置与发现）/028（stage 编排）。**030–032 让位给发布工程与关于页（ADR-0014：030 许可/README/打包、031 release workflow、032 关于页+主题按钮）**，取证后续卡顺延为 033（VLM）/034（桌面 UI）。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 方案 A：LLM 任意代码沙箱 | PDF 对抗内容诱导恶意代码、桌面无 microVM、结果不可复现 |
| VLM 识图作主力取数通道 | 数值 token 化有位数的错读机理风险，是最弱通道；应直读优先、识图兜底 |
| 全 2³² 暴力枚举 | 单篇无需；常用种子分钟级即覆盖绝大多数真实案例 |
| 默认启用 + 自动指控 | 误伤重（合法模拟/jitter/插补），须披露检测先行、内部证据定位 |
| 等正式方法学论文再实现 | 截至检索日无正式论文，以开源实现行为为准绳 |

## 后果

- 新增 numpy/openpyxl 依赖与可选 stage；schema 复用 evidence_grade，新增 category 与复现包；视觉端点配置可选。
- 默认关闭，对现有审查流程零影响；多卡串行，科学核心（021）先于工程隔离（022）验证。
- 风险：矢量层 pypdfium2 API 已由 025 spike 验证可行（原生 FPDFPath_* 接口）；视觉模型推荐未在本产品实测（033）；阈值安全边际依赖扫描规模，单篇取保守阈值。
- 测试遵循 tests/README：合成 fixture、mock HTTP、无付费 API。