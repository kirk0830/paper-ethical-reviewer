# numpy 随机种子重放（seed replay）检测伪造实验数据：取证方法、真实案例与工程可行性调研

- 调研日期：2026-12-29（所有链接访问日期均为当日，特别注明者除外）
- 调研人：science-investigator（子代理）
- 目的：为本工具（论文伦理审查 CLI）新增"数值取证"能力提供决策依据
- 纪律说明：本报告为调研存档，不含产品代码；所有事实性论断附来源；未核实/单源/二手转述处标注"待核实/不确定"。

---

## 0. 问题界定与检索策略

### 0.1 研究问题

围绕"用 numpy 随机种子重放检测伪造实验数据"回答六个子问题：真实案例、方法学与工具、可行性边界、VLM（视觉语言模型）识图转录数值的可靠性、沙箱执行方案取舍、与本产品的集成路径。

### 0.2 关键假设（歧义处的默认取值）

- "seed 重放"泛指：从论文（正文表格、PDF 矢量图、补充材料/数据寄存文件）提取数值序列，枚举"生成器 × 种子 × 分布 × 流内偏移"重放，比对是否逐点吻合。不限于 numpy，但重点在 numpy。
- 本工具现状为纯文本审查；拟新增能力假设可获取原始 PDF（含矢量图形层）与可下载的补充材料文件。
- 用户所述触发案例（"与某 random seed 重合度 100%"）对应 2026 年 10–12 月公开爆发的一批事件（见第 1 节），本报告将其确认为可公开检索的真实事件而非传闻。

### 0.3 检索途径与覆盖面

- 搜索引擎（WebSearch，中英文）；网页抓取（WebFetch）：博客原文、Blacklight 官网（含 500 篇清单原始数据）、Metascience Observatory 文档、GitHub（经 api.github.com 抓取 README 与方法文档）、Hacker News（Algolia API）、numpy 官方文档。
- 无法直接访问的页面如实标注：PubPeer（403，内容经 moreisdifferent 博客转述）、NYT/Smithsonian/The Scientist/mezha（付费墙或 403，仅题目与摘要级信息）、Neuroskeptic Substack（抓取失败，经博客转引）。
- 学术文献检索：seed 重放取证**尚无正式方法学论文**（arXiv/常规检索未见，属"未检索到"而非"不存在"）；已发表载体为开源代码 + 博客 + 新闻报道。密码学侧（MT19937/截断 LCG/PCG 分析）与数据造假统计学侧（数字偏好、GRIM/SPRITE 等）有成熟文献，见第 2 节。
- 实证辅助：在本机（Windows，pixi 临时环境，numpy 2.5.5）运行了种子重放吞吐微基准（脚本 `scratch/rng-forensics/bench_seed_replay.py`），结果用于第 3 节耗时估算并明确标注为自测数据。

---

## 1. 真实案例

**结论先行：用户所指的"np.random 与某 seed 重合度 100%"类造假案例有确凿的公开对应物，且已于 2026 年 10–12 月从个案发展为对全 PubMed 规模的系统性筛查行动。** 注意：实际案例的"100% 重合"通常表述为"按打印/存储精度逐点完全吻合"（匹配到第 3 位至第 14 位小数不等），而非字面上的百分比。

### 1.1 源头个案：Nature Biomedical Engineering 的 fMRI 基础模型论文（触发本案研究的"OG"案例）

- 论文：Wang, Cheng 等，"Towards a general-purpose foundation model for functional MRI analysis"（模型名 NeuroSTORM），*Nature Biomedical Engineering*，2026-04-23 在线，doi:10.1038/s41551-026-01666-y [6]（PubMed 记录见 [6a]，被引 23 次）。
- 发现过程（细节主要来自 Dan Elton 的完整报道 [1]；PubPeer 原帖因反爬未能直接访问，属二手转述，标"待核实"）：
  - 2026 年 10 月，一条**匿名 PubPeer 评论**（pubpeer.com/publications/EFB5C468100FD85BE8CC935CC960F7）指出该论文图（矢量图，点坐标以高精度存于 PDF 内部）中散点的 **x 坐标可由 `np.random.seed(42)` 后的 numpy 随机数精确重放，匹配到小数点后 3 位**。
  - 生成配方比简单调用复杂：每组按 300 个 Normal(center, 3)、80 个 Normal(center, 6)、10 个 center + Uniform(10, 14)、10 个 center − Uniform(10, 14) 依次抽取。Elton 据此推测评论者可能是知情者（insider），匿名发布疑因担心报复 [1]。
  - 2026-10-23，Matteo Lisi 在 Bluesky 说明：其团队因图中数据与论文文字报告不符而起疑，猜测为 numpy seed 42，"vibe-coding" 写了一个搜索算法后迅速命中，并按惯例发布到 PubPeer（pubpeer.com/publications/3698F41F3E971C4BE9DD228D161E63#2）[1][9]。
  - Neuroskeptic 的 Substack 文章（"The Sherlock Holmes of science sleuths…"）使该评论出圈，Blacklight 创始人由此获知该方法 [1][8]。
- 期刊/作者回应：截至 2026-12-29，未检索到 Nature BME 的正式编辑声明或撤稿 notice（PubMed 仍显示正常在线）——**不确定**，此判断仅基于当日检索。
- 值得注意：Elton 的开源检测器 [3] 亦能自动命中该案，但其 uniform 部分仅被标为"弱相关"，且检测器在此案上被作者自认"过拟合"（由 Claude Code 以该案例为样本构建）[1]。

### 1.2 系统性大规模发现一：Blacklight（商业研究诚信公司）

来源：Blacklight 官网发布页 [2]（2026-12-10，含全部 500 篇条目、逐条"食谱"与数据 CSV 下载的原始页面，已完整抓取）。

- 规模：扫描 **100 万+ 论文**的源数据（以补充材料/图源数据寄存为主），发布首批 **500 篇**"数值与某随机数生成器输出逐点吻合、且论文/补充材料中未声明为模拟"的论文清单；截至发布日这些论文均无 Crossref 撤稿/编辑声明记录。其中包含 *Nature* 主刊论文（页面明确列有 Nature 2019、2021 条目；媒体报道"含 Nature 系 20 篇"一说出自聚合媒体 biggo 的标题 [13]，**待核实**）。
- 典型案例（引自 [2] 原文）：
  - **PLOS One 2026 运动科学论文**（doi:10.1371/journal.pone.0344573）：图 1 声称的 15 名运动员 3000 m 成绩摄氧量数据，与 Zenodo 寄存文件（17702665）一起被完全重放为 `3.58 + 0.25 * np.random.randn(15)`（`np.random.seed(42)`），**吻合到小数点后 14 位**；Blacklight 估计"如此强的巧合随机发生概率约 10⁻²⁰⁰"。
  - **Hoijman et al., Nature 590, 618–623 (2021)**（doi:10.1038/s41586-021-03200-3，早期胚胎清除死亡细胞的著名论文）：图 2h 的 78 个"方向角"（源数据 xlsx）与 MATLAB 默认 randn 流精确吻合：`z = randn(1236,1); angles = round(30*z(1159:end),4)`——即默认种子、流内第 1159 个起、缩放 30、舍入到 4 位小数，78/78 全配。
  - **Cell & Bioscience 2026**（10.1186/s13578-026-01562-7）：孟德尔随机化工具文件中的东亚等位基因频率列，17,336/18,727 个值匹配 **numpy `default_rng()` 的 uniform 流**——证明新版生成器（PCG64）+小种子的重放同样可行。
  - **Communications Biology 2023**（OCT 深度学习增强，10.1038/s42003-023-04846-7）：一个源数据文件中 **21,400 个数值里 21,321 个**由 MATLAB randn 重放命中（含作者方法自身的所有对比指标）。
  - **BMC Musculoskeletal Disorders 2026**（10.1186/s12891-026-09855-1）：Zenodo 原始数据 1,296 个数值**全部**为 `np.random.standard_normal()` 流按列赋均值/标准差所得；且论文打印的均值±SD 正是生成参数而非数据自身统计量。
  - **Commun Biol 2025 EmbSAM**（10.1038/s42003-025-09220-3）：679 个 SNR 值中 639 个是 `random.random()` 重缩放所得；作者已回应"无意中混入随机生成的数字，找到责任代码，准备更正"（changelog 2026-12-16 加入作者回应）[2]。
- 方法与定性边界（[2] 原文）：只测"最常见生成器算法与常见种子"；大多数命中是合法用途（论文已说明的模拟、绘图软件的 jitter、蛋白质组学插补）；他们估计**实证论文中把随机数当数据的真实比例 >1%**，且"过去一年该比例翻倍，很可能是 AI 工具使数据伪造变得更容易"；明确表示**不认定意图**（可能是占位数据未替换、漏写模拟说明等）。

### 1.3 系统性大规模发现二：Dan Elton / Metascience Observatory

来源：长文报道 [1]（2026-12-10 发布，12-13 补附录）、开源工具与文档 [3][4][5]。

- 独立扫描（欧洲 PMC 开放获取全库，约 **800 万篇**）：表格（XML 全文）、PDF 矢量图、补充文件三路提取，GPU（家用 RTX 5090）全程 **8–9 天**；产出 423 篇"top-level"发现（表格 77 / 补充文件 237 / 矢量图 105），**命中率约 0.0052%（5/10 万）**；对外发布其中 380 篇，与 Blacklight 的 500 篇重叠 147 篇。两家在 Nature Communications 上的命中率相差 6 倍（Blacklight 0.45% vs Elton 0.073%），Elton 归因于 Blacklight 扫得更深（更多种子/生成器/用法）。
- 精度佐证：人工深查 34 例，AI 初筛（Claude Sonnet 5.5）判定"存在问题"的准确率 33/34（约 97%），但严重程度不一。
- 个案（Elton 详细叙述的 5 例，均已建 GitHub 复现仓库 [44]）：
  1. *Ann Clin Transl Neurol* 2023（10.1002/acn3.51800，透析与脑水肿）：图 5/6/7 的水肿体积（Day 7、Day 14）可由 **R 的 RNG，seed=1** 重放——而 Methods 称体积由 3D Slicer 对 CT 实测。2026-11-20 致信作者与编辑，作者承诺内部核查，尚无下文。
  2. *Front Nucl Med* 2026（10.3389/fnume.2026.1784215，"meta 分析"）：Table 1（40 行研究特征）中年份、国家、样本量、年龄及约半数 Male(%) 与 **numpy legacy `np.random.seed(42)`** 各列输出吻合；40 项研究无一出现在参考文献中。Frontiers 在收到邮件 3 天内启动撤稿（正式 notice 当时尚未挂网）。
  3. *Nat Commun* 2022（10.1038/s41467-022-35074-y，可吞咽葡萄糖传感胶囊，UCSD/Patrick Mercier/Joseph Wang）：补充文件中三条 IGL 血糖曲线的噪声项与 **MATLAB 默认种子（内部 5489，代码中即 rng(0)）的 Mersenne Twister** 逐点吻合——分段线性基线 + 25 段随机噪声；仅一个 42 点小段的吻合概率被其 AI 助手估为 10⁻¹²⁵（**注意：该数字是 LLM 估算，未经同行评审，仅作量级参考**）。Elton 强调不能据此认定论文造假（可能是补交数据被"模拟数据"顶替）。
  4. *Sci Adv* 2025（10.1126/sciadv.adx5951，马铃薯抗虫，含 Ian Baldwin）：6 个图（含核心图 1I、5B）的数据可由 **R `set.seed(1234)`** 数行代码重放（216 个幼虫体重值等），且 6 列数据背靠背取自同一随机流、跳过 <0.1 mg 的抽取——论文数据声明称所有数据均为实测。
  5. *Front Nutr* 2026（10.3389/fnut.2026.1795528，地中海饮食 RCT）：两个图的散点坐标分别为 **MATLAB `randn` seed 123 / 456**；摘要打印的均值±SD 正是生成参数（2.4±1.6 等），而图中点自身的统计量与之不符；追查发现其 Zenodo 数据表最后一页藏着 "Synthetic practice dataset … not real participant data"。作者回应同意撤稿。
- 元科学观察（[1]）：**"seed 42 之谜"**——2022 年以来 Python + seed 42 的命中显著增长，主流猜测是编码代理（AI coding agents）偏爱教程惯用的 `np.random.seed(42)`；即"AI 生成假数据"正在成为该取证方向的新靶区。Fermi 估算：若保守取全库命中率 0.025%，OpenAlex 6,600 万开放获取 PDF 中潜在未发现问题论文约 **16,500 篇**（作者自评粗糙）。

### 1.4 媒体与社区反应

- *New York Times* 2026-12-15："A.I. Discovers Possible Errors or Fraud in Hundreds of Scientific Papers"——Blacklight 公布 500 篇清单（含诺奖得主 David Baker 合著论文一篇；另一篇同作者论文另有独立怀疑者）[10]（付费墙，仅题目与摘要级核实）。
- *The Scientist* 2026-12-16："A Startup's Claim That 500 Papers Contain Random Data Divides Scientists"——部分科研诚信研究者对 Blacklight 结果准确性持保留意见（正文 403，仅摘要级证据，**待核实**）[11]。
- Smithsonian 2026-12-16 报道（403，摘要级）[12]；乌媒 mezha.ua 转述 NYT（403）[49]；biggo 财经聚合"含 Nature 20 篇"（单源，**待核实**）[13]。
- 社区：Reddit r/PhD 讨论"人们开始系统性核查实验数据是否等于随机数" [15]；Hacker News 两串高热讨论 [16][17]。David Baker 论文一事由 Elton 在 X 转引 Blacklight 发现（sinabooeshaghi 的帖子）[1]。

### 1.5 对本工具的直接含义

- 案例密度足以支撑功能立项：500 + 380（重叠 147）≈ **730+ 篇**已公开的具体命中，跨 Nature/Nat Comms/Sci Adv/Cell 系/BMC/Frontiers/PLOS，年份 2019–2026，且 AI 代理造数据（seed 42）为上升趋势。
- 但两家都强调：命中 ≠ 造假认定（存在已声明模拟、jitter、插补、占位文件等无辜解释），**必须配人工/AI 双层复核与证据分级**（见第 2.2、6 节）。

---

## 2. seed 重放方法学与现有工具

### 2.1 主导者：Metascience Observatory 的 `rngdetect`（当前唯一完整开源实现）

仓库 [3]（Apache-2.0，允许商用再分发，须保留 NOTICE），方法文档 [4]，假阳性控制文档 [5]。核心事实（均直接取自其 README/docs 原文）：

- **覆盖面**：18 个生成器、46 种流（stream type）、1,105 个种子，索引 34,246 条流 × 每流 16,000 次抽样，共 5.02 亿指纹，全量索引约 12 GB（`build-index --jobs 12` 一次构建；1 GB 试用索引约 15 秒）。覆盖的生成器族：
  - numpy legacy（`np.random.seed`/`RandomState`，并连带覆盖 `scipy.stats.*.rvs(random_state=int)` 与未显式播种的 SciPy 抽样）；
  - numpy `Generator`（`default_rng` 即 PCG64；`Generator(MT19937(seed))`）；
  - Python 标准库 `random`（`random`/`gauss`/`normalvariate`）；
  - R `set.seed`（Mersenne-Twister + inversion，索引构建时调用外部 `Rscript` 生成）；
  - MATLAB（`rng(seed)`/`rng('default')`/新会话——统一映射到 MT 种子 5489；`rand` 流与 numpy legacy uniform **逐位相同**故原生重放；`randn` 用未公开的 ziggurat，需一次性从 MATLAB 程序内导出流文件，仓库不附带导出）；
  - Stata（mt64 与旧版 kiss32，按官方手册重新实现并对照手册参考值逐位验证；`rnormal()` 的矩形-楔形-尾部算法为逆向工程成果）、SPSS（依赖程序导出）、Excel VBA `Rnd`（24 位 LCG）与 Analysis ToolPak（Windows/Mac 各自 `rand()` 变体，据反汇编推断，**作者自注尚未与 Excel 实测比对**）。
- **种子集合**：0–1023 + 人类爱打的种子（42、123、1234、12345、666/777/999/9999、1990–2030 的年份、31415、2³¹−1、各程序默认种子 5489/123456789/2000000 等）；可选"日期种子"索引（2020–2027 每一天，`20250909` 与 `250909` 两种写法，约 4.5 GB）。
- **匹配原理（值得直接借鉴的四层设计）**：
  1. **仿射不变性**：论文数值 = a + b·(标准流抽取)，绘图坐标轴缩放与分布 loc/scale 一并吸收——**无需先验知道均值/标准差**；
  2. **指纹查表**：连续 4 个值的两个仿射不变量（量化后）作指纹，在排序分片里二分查找，命中候选再用最小二乘拟合验证并向两端生长成块（block）；
  3. **舍入专路**：被舍入到 2–4 位小数的列无法指纹，改做**滑窗相关性扫描**（对趋势列先去多项式趋势，ρ=1 即对齐；GPU 上一次半精度矩阵乘扫完所有偏移；CPU 仅扫 shortlist 种子）；
  4. **无序/配对/趋势专路**：光栅图的散点（丢失绘制顺序）、排序或乱序列、y=多项式+噪声、散点 (x,y) 配对。找到 jitter 轴的种子还会回搜同页所有序列（jitter 与数据轴常同流不同段）。
- **证据量化**（详见 3.4）：单值巧合概率 p_value = 2·tol/(sd·√2π)，tol = max(1.5×打印精度, 1e-4×值域)；n 点块携带 (n−2)·log₂(1/p_value) bits（2 点被拟合 a,b 消耗）；再减去 log₂(搜索空间=流数×偏移×起点)；**默认要求超出搜索空间 ≥10 bits**（即每 1000 次搜索 <1 次巧合），批量语料自动加宽 margin 至 10+log₂(序列数)，语料级筛选用 36–37 bits。
- **分级与限制**：tier 1 = 有序数据轴 n≥20 且富余 ≥30 bits；tier 2 = 其他有序命中或强无序命中（富余 ≥20 bits）；tier 3 = jitter 轴（良性）与弱无序。同页多个独立块可合并证据（合计 60 bits 互相印证）。光栅命中封顶 tier 2；**作者明言光栅通道"至今未靠它发现过一篇论文"**。只覆盖 uniform 与 normal 两个分布族；非仿射变换、列间固定偏移关系、离散分布（binomial/poisson 等）为已声明的未覆盖区。
- **运行成本**：4 个测试文件 CPU（shortlist 种子）66.7 s vs GPU 6.4 s（约 10×，PyTorch/Triton，每 worker 占 2 GB 显存）；`--deep`（全种子）约为 GPU 模式的 25×；相关性扫描 13–74 s/列（每文件该通道 120 s 封顶）；单文件总预算 600 s。
- **工作流**：`fetchpdf` [52] 按 DOI 抓论文+SI+数据寄存 → `rngdetect screen` → `summary/verify` → headless AI agent 按 `prompts/triage_agent.md` 分类（finding / borderline / disclosed_use / plot_jitter / loose_fit…）→ 为每个 finding 自动生成**自包含复现仓库** [44]（`replay.py`/`replay.R`/`replay.m` + `compare.csv` + `checks.py`，脱离 rngdetect 可独立复核）→ 人工确认后才公开并致信期刊。配套的 review webapp 与 forensic-metascience-ai-toolkit [53]。

### 2.2 假阳性控制的实证数据（[5]，原文数字）

- 序列长度 <8 的匹配一律不测。
- 阈值演进：初版 p_t = 2⁻³⁶（约 1/690 亿），后收紧至 **2⁻⁴⁴ ≈ 5.7×10⁻¹⁴**（约 1/17.6 万亿）；按 Poisson 上界推得全语料（表格+矢量图+补充文件）≥1 个统计假阳性的概率 <1/10,000，≥2 个 <1/2 亿。
- **实证底纹**：用 433,914 条真实 Europe PMC 序列，对 26,496 条"人类几乎不可能使用的种子"流做全扫——10-bit 阈值下只得 1 个命中（理论允许上界 424 个），36-bit 阈值下 **0 个**。
- AI 复核层的错误率：30 个 AI 判定"top-level"的样本人工深查，30 个均属真问题但 2 个严重性存疑 → 新增 "borderline disclosure issue" 分类（如 'omics 未声明的插补、"expected signal"示意曲线、说了 simulated 但未说随机数生成的表）。

### 2.3 密码学侧文献（为何"暴种子"之外还有路可走）

- MT19937 **非密码安全**：已知 624 个连续 32 位输出即可完全恢复状态、预测前后流（常识级事实，综述见 [20]；2026 年一篇 PRNG 研究 [28] 亦引此结论）。
- **非连续/有缺口输出**：Crypto.SE 讨论给出线性方程组解法条件 [21]；`RNGeesus`（GitHub）用 SMT/CP-SAT 求解器从**有缺口、被截断**的 MT 输出恢复内部状态与种子（CTF 工具级）[22]；NCC Group 用机器学习攻击 MT 的两篇系列 [23]。
- **截断 LCG**：理论基石为 FHKLS 1988 格约减攻击（讲义版 [24]），多项递归/截断序列的改进预测见 eprint 2022/1134 [25]。
- **PCG64（numpy `default_rng` 默认）**：本质是置换 LCG。HAL 2023 博士论文 [26] 专章研究 PCG（明确指出其为 numpy 默认）的数学性质与可预测性；arXiv 2510.26792 [27] 实证 Transformer 能学习 PCG 输出序列（作者注明依赖大量样本）。**"仅凭少量舍入打印值直接恢复 PCG64 大种子"的公开攻击先例——未检索到，不确定**。工程上对 PCG64 只枚举小种子/常用种子是当前开源实践的一致做法 [3][2]。

### 2.4 与既有造假检测谱系的关系

seed 重放属于数据取证谱系中唯一"**可复算、近乎不可辩驳**"的一类（复现仓库任何人可独立重跑）；传统方法基于统计指纹而非可执行证据：数字偏好与尾数分布检验（χ² 均匀性、0.5% 差异法等，综述见 [29][30][31]）、GRIM/SPRITE 一致性检查、Benford 定律（[30] 及综述 [29]）。Veltman、Dijkstra & Schaaf 2019 年的麻醉学撤稿案是数字法的著名应用，但本次未直接核验原文页面——**待核实**，建议实现阶段引用时以 [29] 综述为替代锚点。方法论框架上，"单个极端巧合足以定案"继承 Meehl 1973 的 "slim evidence"（单枚巧合证据）概念 [32][51]。

### 2.5 正式发表状态

截至 2026-12-29 的检索（arXiv、期刊常规通道）：**未见以 seed 重放为主题的正式方法学论文**——已发表载体 = 博客 [1][2] + 开源代码 [3] + 新闻 [10][11][12]。这同时意味着方法学仍是"前沿未定型"，我们做集成时应以开源实现 [3][4] 的行为为准绳，而非等论文。

---

## 3. 可行性边界

### 3.1 种子空间与可暴力性

| 生成器 | 种子空间（官方文档口径） | 枚举可行性 |
|---|---|---|
| numpy legacy `RandomState`/`np.random.seed` | 0 … 2³²−1 单个整数（亦可 array_like 数组）[18] | 全空间暴力可行但非必需；常用种子 <2⁴ 即覆盖绝大多数真实案例 |
| numpy `default_rng`（PCG64 via SeedSequence） | 任意非负整数/整数序列，SeedSequence 熵可达 128 位以上 [19] | 小整数（人打的种子）可行；"随手 `default_rng()` 不带参"从 OS 取熵 → 不可行 |
| Python `random.seed` | int/str/bytes，int 同样走 MT init_by_array | 小 int 可行；str/bytes 种子 = 密码学级不可枚举 |
| MATLAB | `rng(seed)`；且**默认种子固定 5489**——不写种子也能被重放 [3][4] | 默认种子 + 常见小种子 |
| R | `set.seed` 32 位整数 [19] | 同 legacy |

**关键不对称**（决定取证价值上限）：造假者用"固定小种子"→ 铁证；用"不显式设种子（取系统熵）"→ 现有手段基本盲区；用"时间戳种子"→ 日期索引可覆盖 [3]。

### 3.2 耗时估算（自测 + 文献锚点）

本机微基准（numpy 2.5.5，单核，`RandomState(seed)`/`default_rng(seed)` + 8 次 standard_normal 循环 20 万种子，实测，数据见[55]）：

- legacy：约 **15,500 seeds/s** → 全 2³² 空间 ≈ **77 核·时**（16 核并行 ≈ 5 小时）；
- default_rng：约 **140,600 seeds/s**（小 int 走 SeedSequence 快路径）→ 全 2³² ≈ **8.5 核·时**。

解读与限定：(a) 这只是"种子初始化 + 最小指纹抽样"的下界，真实匹配逻辑（多分布、多偏移、舍入相关扫描）更重，但 rngdetect 的指纹索引把每列成本压到查表 + 局部拟合；(b) 两项目实战都**不枚举全 2³²**，只枚举 ~10³ 量级常用种子 + 日期种子——对**单篇论文**而言，即使 10⁵ 个假设 × 数百条序列，普通笔记本 CPU 分钟级即可完成；(c) 全语料级扫描才需要 GPU 与多天时间（8–9 天/800 万篇，RTX 5090，[1]）；(d) C 实现/向量化可再快 1–2 个数量级——**自估，不确定**。

### 3.3 重放所需的先验假设（信息清单）

1. **生成器与程序语境**（numpy legacy？Generator？R？MATLAB？——决定流算法）；
2. **分布族**：现有开源实现只覆盖 uniform 与 normal（含 Box-Muller 奇偶对齐、反变换、ziggurat 差异）[3][4]；二项/泊松等离散分布**未覆盖**；
3. **仿射映射** value = a + b·z（自动吸收 loc/scale 与坐标轴缩放，log 轴 = log 仿射亦可 [4]）；
4. **形状/展平顺序与流内偏移**：legacy normal 以 (u1,u2) 成对消耗，故"偶/奇对齐窗口"两条流即覆盖任意 size/shape 切片 [4]；数据可能取自流的任何位置（Hoijman 案从第 1159 个开始 [2]）；
5. **精度与舍入**：决定 tol 与该值携带的 bits（打印 2 位小数 vs 存储 14 位小数差别巨大）；
6. **截断/筛选/截尾**：如"跳过 <0.1 的抽取"（Sci Adv 案 [1]）或 `np.clip`/`round(x, n)`（Blacklight 多数条目 [2]）——需在重放模板中显式建模，否则降为弱匹配。

### 3.4 "100% 匹配"为何构成铁证（零假设概率量级）

- **逐值机制**：设数据打印到 2 位小数（桶宽 0.01，sd≈1 → p_value ≈ 0.008 ≈ 2⁻⁷）；连续 n 点独立吻合概率 p_valueⁿ。15 点 ≈ 10⁻³⁷；14 位小数的 15 点 ≈ 10⁻²⁰⁰（Blacklight 对 PLOS One 案的原文估计 [2]）。
- **扣除多重比较**：即使把搜索空间（18 生成器 × 1,105 种子 × 数千偏移 ≈ 10⁹ ≈ 2³⁰，[5] 取 5×10⁸）乘回去，n≥12（2 位小数）或 n≥8（4 位小数）仍稳超 2⁻⁴⁴ 阈值。HN 上 gus_massa 的独立估算给出同一结论的经验版：程序×种子×偏移×缩放自由度约 10¹⁵ 时，纯随机也能"凑出"约 7–8 点的假匹配——**所以防线是匹配长度**（tier 1 要求 ≥20 点且 ≥30 富余 bits；语料级阈值等效 25–45 点，依精度而定）[16]。
- **似然比视角**：备择假设（数据就是从该流生成的）下此匹配概率为 1；零假设（与 RNG 无关）下 ≤10⁻¹³。这就是 Blacklight/Elton 都称其为 "smoking gun" 又仍拒绝认定意图的原因——它证明"数值来自某流"，不直接证明"作者明知且故意欺骗"（可能是占位符、错误上传等）[1][2]。

### 3.5 已声明的局限（对"我们能检出什么"的诚实边界）

- 不检：非固定小种子的密码学/系统熵 RNG；超出索引的生成器（WinBUGS、Simulink、Mplus——rngdetect 明确"未重实现"）；非仿射变换；离散分布；列间固定偏移关系。
- 弱检：光栅图（无绘制顺序、密集重叠标记丢失；作者自报尚无光栅成功案例）；重度舍入列需 ~48 个值起（>400 行的长列更多）；无序匹配需要整块值都在。
- 误伤防线缺失的风险：jitter/已声明模拟/插补的"合法命中"占比很高（Blacklight：多数匹配是合法的 [2]）——**必须配披露检测（AI/正则查正文与图注）再报告**。

---

## 4. VLM 识图转录数值的可靠性

### 4.1 基准证据（图表/文档数值读取）

- **CharXiv**（NeurIPS 2024 D&B）[33]：真实图表理解基准。2024 年评测中，最强闭源模型 GPT-4o 在**推理题**仅 47.1%（人类 80.5%），**描述题**（读坐标轴/数据点数值）落后人类约 7.65 pp（人类 92.1%）；开源 InternVL 仅 29.2%。附带发现：模型对图表数值的读取存在**系统性偏差**（倾向圆整、向网格线靠拢）。
- 2026 年现状：第三方榜单（llm-stats，模型自报口径）显示前沿模型在 CharXiv-D（描述题）已接近满分（榜首≈1.0，均分≈0.9）[34]——**干净图表的"读数"对旗舰 VLM 基本解决**；但这是聚合站数据，未经官方复测，标**待核实**。
- **OCRBench v2**（NeurIPS 2025 D&B，被引 195+）[35] 与 **CC-OCR**（ICCV 2025，被引 147+）[36]：LMM 在文本密集场景（多语言、版面复杂、手写、定位+识别联合）仍显著易错，无一通吃的模型。
- 表格抽取专项对比：Nunes et al. 2025（ACL xLLM workshop）多模态 LLM vs 专用 CV 管线，各有胜负 [37]；Caravani et al. 2026/2027（Information Processing & Management）结论同样是"无单一范式全面占优，MLLM 强在非结构/手写、专用管线强在规整印刷" [38]。

### 4.2 数值 token 化层面的机理缺陷（VLM 独有的错法）

- LM 对多位数以"位值/数字袋"式表征，连小数比较都常错（arXiv:2410.11781，ICLR 2025）[39]。
- 数字分词不稳定：480 可能整体一个 token、也可能按 4/80 切开（Spathis et al. 2024，被引 126，NeurIPS D&B track）[40]——长小数串与科学计数法（1.23e−05）在分词/视觉编码双重作用下易发生**位数丢失、数字换位、指数错读**。
- 自回归传播：一位错则其后各位条件于错误前缀，**单值内部错误不可局部化**（blog 级论述 [46]，机制与 [39][40] 一致）。
- 未检索到"印刷体数值表逐位误读率"的直接量化研究（**未检索到 ≠ 不存在**；最接近的是上述任务级基准）。

### 4.3 转录错误对 seed 重放的影响分析

关键性质：转录错误把真匹配变成**漏检（false negative）**，几乎不会制造**假阳性**——除非错出的数字"恰好"构成 ≥12–20 点仿射对齐流，概率量级同 3.4 的 10⁻¹³，可忽略。因此 VLM 通道的核心指标是**召回**而非精确率；但为保安全，证据计算应只用**双通道一致**的数值。

后果量化：指纹通道每 4 值一组，错 1 值即丢该块起点；相关扫描对少量错值有容忍但错值占比高则 ρ 掉下 1。若目标列 15 点、逐位准确率 99%，全列无错概率 ≈ 0.86；准确率 95% → 0.46；90% → 0.21——**转录 ≥20 位小数精度或 ≥40 点长列时，单通道 VLM 不可靠，必须交叉校验**。

### 4.4 提高可靠性的工程做法（有出处的）

1. **优先绕开 VLM**：现有两个大型项目的主战场都不是图片——Blacklight 的多数命中来自源数据寄存文件（xlsx/CSV 直接读 [2]）；rngdetect 从 **PDF/SVG 矢量层**解析出高精度坐标（绘图顺序保留，[3]），从 XML/HTML/Word 读表格。VLM 只当"最后一级"（扫描件、纯图片图）。
2. **双通道投票**：VLM 转录 vs 既有 OCR 通道（本工具栈已有 MinerU/PaddleOCR 表格输出）+ PDF 文本层（pypdfium2 直提）三者比对，仅一致单元格进入证据计算；不一致的送人工复核队列。
3. **自一致性多次采样**（Wang et al. 2022, arXiv:2203.11171 [41]）：temperature>0 下对同一表格区 k 次采样取众数，显著降低随机性错读；成本 k×。
4. **置信度与区域裁剪**：要求模型逐格输出 + 置信标记；对低置信格单独放大重采样（超分/2×渲染，pypdfium2 可指定 300+ DPI 局部渲染）。
5. **格式归一化**：科学计数法、±、上下标（10⁻⁵ 常被读成 10-5）、单位后缀（%、mM）在校验前统一；对"小数位数"做正则统计（同列位数一致是转录质量的免费探测器——位数突变=该格可疑）。
6. **证据只建立在"可完全确认的值"上**：rngdetect 的 tier 设计（tier 1 强制有序坐标 + 高 bits）正是这一原则的体现 [4]。

### 4.5 OpenAI 兼容协议、支持图像输入、表格转录较强的模型（截至 2026-12-29，未统一实测，**推荐为初步判断**）

本工具审查模型 DeepSeek-V4.1-Flash 无视觉能力（用户侧信息），需旁路配置视觉模型：

| 候选 | OpenAI 兼容接入 | 依据与备注 |
|---|---|---|
| Qwen3-VL（开源权重 ~2B–235B） | DashScope compatible-mode / vLLM 自托管 | OCRBench v2 系列开源榜首常客 [35]；表格/文档场景专项训练；小尺寸可本地跑，隐私最优 |
| GLM-4.6V | 智谱官方 OpenAI 兼容端点 | 文档/GUI 理解见长，OCRBench 系列高分（榜单级证据） |
| Gemini 3 Pro / Flash | Google OpenAI-compat 端点 | CharXiv 类读数强（自报口径 [34]）；需科学计数法一致性验证 |
| GPT-5.x（vision） | OpenAI 官方 | 描述题接近饱和 [33][34]；成本与合规需评估 |
| Claude Opus 4.x | 非 OpenAI 兼容（需 LiteLLM 类 shim） | 表格转录口碑好（[1] 全程用 Claude 系做复核 agent） |

选型建议：桌面版默认引导用户填一个**支持视觉的 OpenAI 兼容端点**（复用现有 httpx/chat 客户端），文档中注明"数值取证需要用户自备视觉模型"；不要假设主审查模型可识图。

---

## 5. 沙箱方案：受限重放 vs 开放代码执行

### 5.1 两种架构

- **方案 A：给 LLM 开放任意 Python 沙箱**（LLM 写重放脚本 → 沙箱执行）。
- **方案 B：只暴露受约束取证原语**——固定 seed-replay routine 由我方代码实现；LLM 仅负责（a）识图/转录数值、（b）以 JSON 提议假设参数（生成器族、分布族、候选种子列表、舍入精度、截断方式），参数全量 pydantic 校验后喂给 routine。

### 5.2 风险对比

方案 A 的核心风险是被处理的 PDF 本身携带对抗内容（造假者的文字、隐藏文本、图片水印指令）诱导 LLM 生成恶意代码——这是 agent 安全领域公认的"致命三组合"（私有数据 + 不可信输入 + 对外通道/执行）实例化；行业共识是把代码执行隔离到 microVM（E2B 用 Firecracker，冷启动约 150 ms [47]；gVisor/容器方案综述 [48]），但**桌面单机产品不具备这些基础设施**，纯进程级沙箱逃逸案例常见（[45] 的综述性讨论）。此外方案 A 结果不可复现（每篇 LLM 现写脚本），作为"证据"是负资产。

方案 B 中执行的代码 100% 是我方审计过的确定性例程，LLM 输出被降级为**受 schema 约束的数据**：数值序列（float 数组，长度上限）、种子整数列表（|seed| ≤ 2³²−1 白名单范围）、分布 ∈ {uniform, normal}、tol/精度枚举。注入面趋近于零；复现性完美（同输入同输出，直接可作报告附件）。rngdetect 的复现仓库实践（replay.py 自包含、checks.py 自检 [3][44]）证明"证据必须是可独立重跑的固定代码"这一取向。

**结论：推荐方案 B。** 开放代码执行不在本功能的能力需求内——seed 重放的全部计算（枚举 × 匹配 × 统计）都可用固定例程表达。

### 5.3 方案 B 的落地实现（Python CLI + Windows）

- **子进程隔离**：`subprocess`/`multiprocessing`（spawn，Windows 安全，[54]）拉起专职 worker，`python -I -E`（隔离模式，忽略环境变量与用户 site-packages，降低 import 面）；worker 脚本首行仅 `import numpy`，我方代码路径不出现网络库（httpx）与文件系统写权限之外的能力。
- **资源限额（Windows）**：Job Object API（ctypes/win32）：`JOB_OBJECT_LIMIT_ACTIVE_TIME`（墙钟超时）、`JOB_OBJECT_LIMIT_PROCESS_MEMORY`（内存上限）、`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`（父死子亡）[42]——正对应当前桌面端已知的 PyInstaller 子进程树清理问题（TASK 经验：`taskkill /T` 兜底，见 docs/research/desktop-packaging.md）；超时用 `Popen.communicate(timeout=)` 双保险。Linux/macOS 备用 `resource.setrlimit`。
- **网络禁用**：桌面场景以"进程内无网络代码 + 参数校验"为实际防线；如需纵深，Windows 可配 WFP 每进程阻断（工程量大，初版不建议）。
- **循环护栏**：种子迭代硬上限（如 ≤10⁶ seeds × ≤4k 点，对应秒-分钟级）、单文件 600 s 预算（对齐 rngdetect）、断点续跑与 sha256 幂等缓存（复用本工具 OCR 缓存模式）。
- **测试**：按 tests/README 规则，用 fixture 数值（合成：seed 42 生成的表格/图注）做端到端断言，无付费 API。

---

## 6. 与本产品技术栈的集成建议

### 6.1 流水线设计要点

前置：本功能为**显式可选**能力（默认关闭），或由文本审查发现"数据可疑"信号后向用户提示可开启（明示视觉 API 成本）。

1. **候选数值序列提取**（按可靠性从高到低）：
   - **补充材料/数据寄存文件**（xlsx/csv/txt/mat 等）直读——Blacklight 多数命中即来自此处 [2]，零转录误差；
   - **PDF 文本层表格**：pypdfium2 直提 + 现有 MinerU/PaddleOCR 结构化输出**双通道对表**，数字一致才入库；
   - **PDF 矢量图形层**：解析 content stream 取散点/柱标记坐标（保绘制顺序与高精度，是 rngdetect tier-1 命中主力 [3]）。注意：pypdfium2 是否暴露页面绘图对象/操作符级 API 需工程验证（**不确定**；备选 pdfminer.six / pypdf 解析，体积代价小）；
   - **光栅图/扫描页**：pypdfium2 局部高 DPI 渲染 → 视觉模型转录 → k=3 自一致性投票 + 与 2、3 通道交叉校验；仅一致数值进入证据计算，且匹配结果封顶 B 级（对齐 rngdetect 光栅封顶策略 [4]）。
2. **假设参数生成**：LLM 只做识图与参数提议，输出 JSON `{generator, distribution∈{uniform,normal}, seeds[], precision, clip/transform}`，pydantic 严格校验 + 长度/上限护栏后交例程。
3. **重放子进程**（§5.3 的 Job Object 隔离）：每 (种子 × 流窗口) 做仿射拟合 → 块生长 → 输出 n、excess_bits、a/b、offset、逐点残差、可重放片段。
4. **披露检测先行**：正文/图注/README 中若出现 "simulation / synthetic / jitter / imputation / practice dataset / seed" 等（正则 + 一次 LLM 问答），命中则降级为"已披露，不告警"——这是两家项目误报控制的第一关 [2][5]。
5. **证据分级**（映射 rngdetect 阈值语义 [4][5]）：
   - **A 级（铁证）**：有序精确匹配 n≥20 且超出搜索空间 ≥30 bits，或 n≥12 且 ≥44 bits（单篇场景取语料级阈值，宁严勿宽）；附 replay.py + compare.csv，用户可独立重跑；
   - **B 级（强线索）**：8≤n<20 且 ≥20 bits，或仅光栅/双通道部分一致的有序命中；标"需人工复核"；
   - **C 级（弱线索）**：低于 B 或存在逐点 digit 分歧（疑转录误差）；仅记录线索，不进入 issues。
   - 报告 schema 1.1 扩展：`issue.type = "rng_seed_replay"`，payload 含数值锚点（页码 + 区域 + 单元格坐标），与现有文本审查锚点体系一致。

### 6.2 依赖与打包影响

- **numpy**：新增第三个原生编译依赖。numpy 2.5 提供官方 Windows 二进制 wheel，无需编译器；单 wheel 体量约 13–15 MB，PyInstaller onedir 展开后约 +30–40 MB（**估算，待实测**）；pixi spec 加一项即可。对未启用本功能的安装无运行时影响（子进程按需拉起，甚至可延迟到首次启用时提示"需要联网下载组件"，复用 OCR 插件的分发思路）。
- **openpyxl**（若做 SI 文件直读）：纯 Python，约 +1 MB（估算）。
- **视觉模型配置**：新增设置项（视觉端点 base_url/key/model），凭据照旧走 Windows 凭据管理器；DeepSeek 主端点无视觉 → 未配置时功能入口显示引导而非报错。

### 6.3 默认关闭/可选启用的理由

(a) 证据强力但误伤亦重——两家项目均先建复现仓库、致信作者与期刊后才公开点名 [1][2][44]；本工具定位是"给用户内部的审查证据包"，不是自动举报系统；(b) 需要额外视觉 API 成本与配置；(c) 阈值安全边际依赖扫描规模，单篇扫描必须采用语料级的保守阈值；(d) 报告措辞纪律：写"数值与生成器 X（seed=Y）输出精确吻合（巧合概率 < 2⁻ⁿᵉᵍᵃᵗᵢᵛᵉ bits）"，不写"造假"。

---

## 7. 研究空白与风险提示（区分"确证空白"与"未检索到"）

- **确证的空白**：seed 重放取证尚无正式方法学论文（截至检索日，两家均以博客+代码发布）[1][2]；`rngdetect` 自认光栅通道无成功案例、离散分布/非仿射变换未覆盖 [3][4]——这些方向是公开的未解问题。
- **未检索到**：VLM 对印刷体数值表逐位误读率的直接量化研究（4.2 节仅找到任务级基准）；PCG64 大种子从少量舍入输出恢复的公开攻击先例（2.3）。
- **双重用途风险**：同一套知识可教人造出"完美贴合某流"的数据或改用密码学 RNG 规避检测；HN 社区已在讨论（含"用生物特征做随机源"等玩笑级对策）[16][17]。工具层面通过"不内置绕过性输出、文档定位为防守方"缓解。
- **检测者生态位变化**：Blacklight 是商业公司，名单发布即施压期刊（NYT 报道口径 [10]）；个别学者对准确性存疑（The Scientist 报道标题，正文未能核实 [11]）。我们引用其清单时应标注"未同行评审"。

---

## 8. 结论与建议（可执行摘要）

1. **立项依据充分**：这不是假想方法——2026-10 至今 730+ 篇公开命中，源头案例即用户所述情形（`np.random.seed(42)` 对 Nature BME 矢量图 100% 精确重放），AI 代理代写假数据（seed 42 激增）是本工具的目标场景之一。
2. **技术上完全可行且成本低**：单篇级别的 seed 重放是"常用种子枚举 + 仿射匹配 + 舍入容差"，笔记本 CPU 分钟级；铁证阈值有现成统计框架（2⁻⁴⁴ 级）与实证底纹（[5]）可搬。
3. **最脆弱环节是数值获取，不是重放**：优先做 SI 文件与 PDF 矢量层/文本层直读；VLM 识图仅作兜底且必须双通道一致才计入证据。
4. **沙箱取向明确**：不要给 LLM 开放代码执行；实现固定取证原语（受限子进程 + Job Object + pydantic 参数白名单），LLM 只负责转录与假设提议。
5. **发布纪律**：默认关闭、披露检测先行、A/B/C 分级、附可独立重跑的复现包；输出定位为内部审查证据而非公开指控。
6. **下一步（若进入实现）**：先出 ADR（新增可选流水线 stage + 新依赖 numpy + 视觉端点配置）；任务卡拆分建议：SI/表格/矢量三路提取 → replay 例程（legacy+default_rng 小种子 + R/MATLAB 视情跟进）→ 阈值与分级 → 视觉兜底通道 → 报告扩展。

---

## 9. 参考文献（访问日期均为 2026-12-29，另注明者除外）

- [1] D. C. Elton, "Detecting unreported random number generator usage in scientific papers and datasets", *More Is Different*（Substack），2026-12-10/12-13 更新。https://moreisdifferent.blog/p/detecting-random-number-generator （已全文抓取）
- [2] Blacklight Science（D. Kauffman），"Hundreds of papers report randomly generated numbers as data"，2026-12-10（changelog 至 12-18）。https://blacklight.science/posts/papers-report-rng-data （含 500 条清单 JSON 与 CSV，已抓取）
- [3] The Metascience Observatory, *rngdetect*（README），GitHub, Apache-2.0。https://github.com/The-Metascience-Observatory/metascience-observatory-rng-detector （经 api.github.com 抓取）
- [4] 同上仓库 `docs/method.md`、`docs/generators.md`。https://raw.githubusercontent.com/The-Metascience-Observatory/metascience-observatory-rng-detector/main/docs/
- [5] D. Elton, "How we suppress false positives in our random number generator detection code"，Metascience Observatory，2026-12-15。https://metascienceobservatory.org/docs/rng-false-positive-control
- [6] C. Wang et al., "Towards a general-purpose foundation model for functional MRI analysis", *Nat. Biomed. Eng.*, 2026. https://doi.org/10.1038/s41551-026-01666-y
- [6a] PubMed 记录 42026120。https://pubmed.ncbi.nlm.nih.gov/42026120/
- [7] PubPeer 评论页（直接访问 403，内容经 [1] 转述）：https://pubpeer.com/publications/EFB5C468100FD85BE8CC935CC960F7 ；https://pubpeer.com/publications/3698F41F3E971C4BE9DD228D161E63
- [8] Neuroskeptic, "The Sherlock Holmes of science sleuths…"（抓取失败，经 [1] 转引）。https://neuroskepticbsky.substack.com/p/the-sherlock-holmes-of-science-sleuths
- [9] Matteo Lisi, Bluesky, 2026-10-23。https://bsky.app/profile/mlisi.bsky.social/post/3mykopmciu22l
- [10] *New York Times*, "A.I. Discovers Possible Errors or Fraud in Hundreds of Scientific Papers", 2026-12-15（付费墙，题级核实）。https://www.nytimes.com/2026/12/15/science/ai-science-fraud-errors.html
- [11] *The Scientist*, "A Startup's Claim That 500 Papers Contain Random Data Divides Scientists", 2026-12-16（403，摘要级）。https://www.the-scientist.com/a-startup-s-claim-that-500-papers-contain-random-data-divides-scientists-75411
- [12] *Smithsonian Magazine*, 2026-12-16（403，摘要级）。https://www.smithsonianmag.com/smart-news/a-startup-founder-used-ai-to-identify-500-scienific-papers-that-may-have-relied-on-made-up-data-including-one-by-a-nobel-laureate-180990063/
- [13] BigGo Finance（中文聚合），2026-12-13（抓取失败；"Nature 20 篇"为单源，待核实）。https://finance.biggo.com/news/d9bdfd6f-f66f-4074-80b0-78e527fd8852
- [15] Reddit r/PhD, "People are systematically checking if the experimental data…"。https://www.reddit.com/r/PhD/comments/1yj1cfj/
- [16] Hacker News, "Detecting unreported random number generation…"（item 50859662，含 gus_massa 自由度估算、密码学 RNG 规避讨论）。https://news.ycombinator.com/item?id=50859662 （经 Algolia API 抓取）
- [17] Hacker News, "500 papers report randomly generated numbers as data"（item 50846518）。https://news.ycombinator.com/item?id=50846518
- [18] NumPy v2.5 Manual, "Legacy random generation"（RandomState 种子 0…2³²−1；frozen 兼容保证）。https://numpy.org/doc/stable/reference/random/legacy.html
- [19] NumPy v2.5 Manual, "Random Generator"（default_rng/SeedSequence；Generator 无版本兼容保证）。https://numpy.org/doc/stable/reference/random/generator.html
- [20] Wikipedia, "Mersenne Twister"。https://en.wikipedia.org/wiki/Mersenne_Twister
- [21] Crypto.SE, "How to break Mersenne Twister with non-consecutive 624 outputs…"。https://crypto.stackexchange.com/questions/114693/
- [22] deut-erium/RNGeesus（SMT 求解 MT 种子/状态）。https://github.com/deut-erium/RNGeesus
- [23] NCC Group, "Cracking random number generators using machine learning, part 2: Mersenne Twister"。https://www.nccgroup.com/research/cracking-random-number-generators-using-machine-learning-part-2-mersenne-twister/
- [24] UCSD CSE206 讲义, "Cryptanalysis of Pseudorandom Generators"（FHKLS 1988 截断 LCG 格攻击）。https://cseweb.ucsd.edu/classes/fa17/cse206A-a/LecPRG.pdf
- [25] IACR ePrint 2022/1134, "An improved method for predicting truncated multiple recursive generators"。https://eprint.iacr.org/2022/1134
- [26] HAL theses tel-04214869（2023）, "Mathematical studies of arithmetical pseudo-random generators"（含 PCG）。https://theses.hal.science/tel-04214869
- [27] arXiv:2510.26792, "Permuted Congruential Generators, Curricula, and…"（Transformer 学习 PCG 序列）。https://arxiv.org/abs/2510.26792
- [28] arXiv:2605.30977（2026，PRNG 预测研究；引 MT 需 624 输出）。https://arxiv.org/pdf/2605.30977
- [29] G. Crone et al.（2025）, "Tools of the data detective: A review of statistical methods to detect data fabrication", PMC12121900。https://pmc.ncbi.nlm.nih.gov/articles/PMC12121900/
- [30] C. H. J. Hartgerink（2016）, "The value of statistical tools to detect data fabrication", *RIO Journal* 3:e948。https://riojournal.com/article/8860/
- [31] Hartgerink et al.（2019 预印本）, "Detection of data fabrication using statistical tools", OSF。https://osf.io/jkws4/
- [32] P. E. Meehl（1973）, "Why I Do Not Attend Case Conferences"（slim evidence）。https://meehl.umn.edu/sites/meehl.umn.edu/files/files/099caseconferences.pdf
- [33] Z. Wang et al.（2024）, "CharXiv: Charting Gaps in Realistic Chart Understanding in MLLMs", NeurIPS 2024 D&B。https://arxiv.org/abs/2406.18521 ；榜单 https://charxiv.github.io/
- [34] llm-stats, CharXiv-D leaderboard（第三方自报口径）。https://llm-stats.com/benchmarks/charxiv-d
- [35] L. Fu et al., "OCRBench v2", NeurIPS 2025 D&B。https://proceedings.neurips.cc/paper_files/paper/2025/file/8c2e6bb15be1894b8fb4e0f9bcad1739-Paper-Datasets_and_Benchmarks_Track.pdf
- [36] Z. Yang et al., "CC-OCR", ICCV 2025。https://openaccess.thecvf.com/content/ICCV2025/papers/Yang_CC-OCR_A_Comprehensive_and_Challenging_OCR_Benchmark_for_Evaluating_Large_ICCV_2025_paper.pdf
- [37] G. Nunes et al., "Benchmarking Table Extraction: Multimodal LLMs vs specialized pipelines", ACL xLLM Workshop 2025。https://aclanthology.org/2025.xllm-1.2.pdf
- [38] V. Caravani et al., "Assessing and comparing document OCR systems…", *Information Processing & Management*（在线先出版）。https://www.sciencedirect.com/science/article/pii/S0306457326004383
- [39] Y. Yang et al., "Language Models Encode Numbers Using Digit Representations", arXiv:2410.11781（ICLR 2025）。https://arxiv.org/abs/2410.11781
- [40] D. Spathis et al.（2024）, "Pitfalls of representing and tokenizing temporal data for LLMs", NeurIPS D&B。https://pmc.ncbi.nlm.nih.gov/articles/PMC11339515/
- [41] X. Wang et al.（2022）, "Self-Consistency Improves Chain of Thought Reasoning in Language Models", arXiv:2203.11171。https://arxiv.org/abs/2203.11171
- [42] Microsoft Learn, "JOBOBJECT_EXTENDED_LIMIT_INFORMATION structure"。https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information
- [43] J. Heathers（metaror）, "Approximately 1 in 7 scientific papers are fake"（经 [1] 转引，未独立核实）。https://metaror.org/article/approximately-1-in-7-scientific-papers-are-fake/
- [44] Metascience-Observatory-Reproductions（GitHub org，逐案复现仓库）。https://github.com/Metascience-Observatory-Reproductions
- [45] "Sandboxing AI Agent Code Execution in Python", *Machine Learning Mastery*, 2026-11-11（工程科普级）。https://machinelearningmastery.com/sandboxing-ai-agent-code-execution-in-python-containers-microvms-and-beyond/
- [46] karthick.ai（2025）, "Why Large Language Models Fail at Precision Regression"（blog 级佐证）。https://karthick.ai/blog/2025/LLM-Regression/
- [47] E2B 官方文档（Firecracker microVM 隔离执行）。https://e2b.dev/docs
- [48] "Sandboxing AI Agent Code Execution: gVisor, Firecracker and containers"（工程博客）。https://khimananda.com/blog/sandboxing-ai-agent-code-execution-gvisor-firecracker-and-containers
- [49] Mezha（乌克兰媒体）转述 Blacklight/NYT，2026-12-14（403，摘要级）。https://mezha.ua/en/news/ai-flags-500-scientific-papers-with-fake-data-318212/
- [51] P. Sutter, "Paul Meehl and psychology"（slim evidence 例解）。https://www.refsmmat.com/notebooks/meehl.html
- [52] The Metascience Observatory, *fetchpdf*（按 DOI 抓论文+SI+数据寄存）。https://github.com/The-Metascience-Observatory/fetchpdf
- [53] The Metascience Observatory, *forensic-metascience-ai-toolkit*（review workbench）。https://github.com/The-Metascience-Observatory/forensic-metascience-ai-toolkit
- [54] Python 官方文档, `multiprocessing`（spawn/资源语义）。https://docs.python.org/3/library/multiprocessing.html
- [55] 本调研本地微基准：`scratch/rng-forensics/bench_seed_replay.py`（pixi 临时环境，numpy 2.5.5，2026-12-29 实测）。
- [56] *PLOS ONE*（2022）, "Self-admitted behaviour… Dutch researchers survey"（4–8% 自报造假/篡改；经 [1] 转引）。https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0263023

---

## 10. 局限与不确定标注汇总

1. PubPeer 原帖、NYT/Smithsonian/The Scientist 正文未能直接访问（403/付费墙），相关叙述依赖 [1][2] 的转述与题目级信息；"Nature 20 篇"为单一聚合源。
2. 10⁻²⁰⁰、10⁻¹²⁵ 两个标志性概率分别为 Blacklight 官网表述与 LLM（Claude）估算 [1][2]，均未经统计学同行评审；但它们与 [5] 的公式化框架量级一致，本报告采信"数量级正确"。
3. §3.2 吞吐与耗时为本机单次微基准外推，未考虑匹配全逻辑与缓存效应；量级用途。
4. §4.5 视觉模型推荐基于 2024–2026 年公开榜单与厂商口径，未在本产品场景实测；llm-stats 榜单为第三方自报。
5. rngdetect/Blacklight 方法本身"未同行评审"（博客+代码阶段），其准确率数字（AI 初筛 97%）基于小样本人工复核（34 例/30 例）；两家 Nature Communications 命中率相差 6 倍，说明召回率对参数配置高度敏感。
6. 本报告不处理法律/伦理发布问题（点名指控 vs 内部证据），仅在 §6.3 给出措辞纪律建议；最终学术判断由用户负责。
