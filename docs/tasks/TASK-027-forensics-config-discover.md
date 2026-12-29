# TASK-027: 取证配置与发现接入（ForensicsConfig + CLI/env + discover SI 数据文件）

- 状态：Accepted
- 依赖：TASK-024/025（提取库已就绪）；ADR-0011 §7
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §7（配置/CLI/env）§4（SI 直读）；config.py/env_overrides.py/discover.py 现有模式
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

为取证 stage 接入**配置层与发现层**（不做 pipeline 编排，028 做）：① `ForensicsConfig`（默认关闭）+ `config set` 键 + CLI `--forensics/--no-forensics` + 会话环境变量覆盖；② discover 扩展发现 SI 数据文件（xlsx/csv/txt），放入 `PaperSpec.data_documents` 独立字段，**主 PDF documents 与现有 extract 流程不变**。

## 禁区

不改 `desktop/`、`docs/`（组长维护）、RULES/AGENTS；不做 pipeline 取证编排/披露/分级/报告（028）；不做 VLM（029）；不改 021/022/024/025 语义；不破坏现有 PDF 发现/抽取/审查流程（回归测试须全绿）；不 git commit/push；禁止提问；临时脚本 scratch/；不写真实密钥；Google Python Style；测试禁真实网络/付费 API/真实论文 PDF。

## 环境

pixi 管理。命令 `pixi run ruff check .` / `ruff format --check .` / `pytest -q`。

## 现状定位（先读）

- `config.py`：`_Section`(extra=ignore)、`LlmConfig`/`OcrConfig`/`PathsConfig`、`AppConfig`、`set_value`（_STR_KEYS/_INT_KEYS/特殊枚举）、`_parse_positive_int`。
- `env_overrides.py`：现有 `llm_api_key_from_env`/`ocr_*_from_env` 等模式（读环境变量、去空白、非法保留原值）。
- `cli.py`：`review` 命令（含 --ocr-mode 等覆盖）、`config set`/`config set-key` 子命令。
- `discover.py`：`DocumentSpec(path, role∈{main,si}, sha256)`、`PaperSpec(paper_id, documents)`、`_is_pdf`（仅 .pdf）、平铺/子文件夹分组逻辑。
- `pipeline.py`：`review_paper` 遍历 `paper.documents` 调 `extract_pdf`（仅 PDF）。**本卡不改 pipeline**；data_documents 不被 extract 遍历。

## 改动清单

### 1. config.py
- `VisionConfig(_Section)`：`base_url: str=""`、`model: str=""`（密钥走凭据管理器，不入 config）。
- `ForensicsConfig(_Section)`：`enabled: bool=False`、`seed_budget: int=100000`、`time_budget_s: int=600`、`vision: VisionConfig=Field(default_factory=VisionConfig)`。
- `AppConfig` 增 `forensics: ForensicsConfig=Field(default_factory=ForensicsConfig)`。
- `set_value` 增可写键：`forensics.enabled`（bool，接受 true/false/1/0 大小写不敏感，非法抛 ConfigError）、`forensics.seed_budget`/`forensics.time_budget_s`（正整数）、`forensics.vision.base_url`/`forensics.vision.model`（字符串）。

### 2. env_overrides.py
- `PAPER_REVIEW_FORENSICS_ENABLED`（bool 解析，空/非法保留原值）、`PAPER_REVIEW_FORENSICS_VISION_BASE_URL`、`PAPER_REVIEW_FORENSICS_VISION_MODEL`（去空白覆盖）。沿用现有模式与命名常量。

### 3. cli.py
- `review` 增 `--forensics/--no-forensics`（默认 None=用配置值；显式覆盖 cfg.forensics.enabled）。本卡仅把覆盖值传入/记录（pipeline 实际消费属 028，可先存于 cfg 或参数，注明）。
- `config set` 支持上述 forensics 键（经 set_value）。

### 4. discover.py
- `PaperSpec` 增 `data_documents: tuple[DocumentSpec, ...]=()`（SI 数据文件 xlsx/csv/txt，role="si"）。**主 `documents`（PDF main+si）保持原样**。
- 发现逻辑：在现有 PDF 分组基础上，同目录/同输入内的 `.xlsx/.csv/.txt`（大小写不敏感）收集为该篇 data_documents；平铺文件夹与子文件夹批处理两种模式均适用；数据文件 sha256 计算复用现有逻辑。
- 无数据文件时 data_documents 为空元组（向后兼容）。**不改 _is_pdf 对主 documents 的判定**；extract_pdf 仍只处理 PDF documents。

## 测试

- unit：ForensicsConfig 默认值/校验；set_value forensics 键（bool/int/str/非法）；env_overrides forensics（覆盖/空/非法）；discover 含 xlsx/csv/txt 的目录→data_documents 正确、主 documents 仅 PDF、无数据文件向后兼容、平铺与批处理两模式。
- integration：现有 pipeline 回归（假 LLM/OCR）确认 data_documents 不进入 extract、审查流程不回归。
- 合成 fixture（自造 PDF + xlsx/csv/txt），tmp_path，不 mock 被测模块自身。

## 验证（同步跑完，返回真实数字）

1. `pixi run ruff check .` ✓、`ruff format --check .` ✓。
2. `pixi run pytest -q` 全通过（报告新增/总 passed；现有回归不回归）。
3. 探针：含 seed-42 xlsx 的目录 discover→data_documents 含该文件、主 documents 仅 PDF。

## 验收标准（组长复核）

ruff/fmt ✓；pytest 全绿（配置/env/CLI/discover 新用例 + 现有回归）；ForensicsConfig 默认关闭；data_documents 独立字段不扰动 PDF 主流程；git 范围仅 config/env_overrides/cli/discover + tests；组长独立重跑 discover 探针与现有 pipeline 回归。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字、假设与待决（--forensics 消费位置、数据文件分组归属）、未做项（pipeline 编排 028/VLM 029/UI 030）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`ruff check .` ✓、`ruff format --check .` ✓（73 文件）、`pytest -q` **622 passed**（新增 66，基线 556，现有回归不回归）✓。代码审阅：config.py 增 VisionConfig(base_url/model)+ForensicsConfig(enabled=False/seed_budget=100000/time_budget_s=600/vision) 入 AppConfig，set_value 增 forensics.enabled(bool)/seed_budget/time_budget_s(正整数)/vision.base_url/model(str)；env_overrides.py 增 PAPER_REVIEW_FORENSICS_ENABLED/VISION_BASE_URL/VISION_MODEL（空/非法保留原值）；cli.py review --forensics/--no-forensics（默认 None 用配置）+ config set forensics 键；discover.py PaperSpec.data_documents 独立字段（xlsx/csv/txt role=si，平铺+批处理两模式按目录收集 sha256 去重），主 documents 仅 PDF。**组长独立探针**：含 PDF+xlsx+csv 目录 discover→documents=['paper.pdf'](main)、data_documents=['data.xlsx','values.csv'](si,si) 分离干净；ForensicsConfig 默认 False/100000/600；set_value forensics.enabled=true→True；非法 'maybe'→ConfigError。**采信的假设**：显式传入 PDF 文件时不扫描同目录数据文件（仅目录模式收集，保持原语义）；--forensics 仅写 cfg.forensics.enabled，实际消费留 028。**未做项**：pipeline 编排 028（含披露/分级/复现包/改 PDF 提示）、VLM 029、桌面 UI 030。提交：本次 feat commit。