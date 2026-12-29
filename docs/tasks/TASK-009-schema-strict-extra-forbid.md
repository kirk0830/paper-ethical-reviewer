# TASK-009: 加固 schema 解析——禁止多余字段并强制必填（修复静默丢字段）

- 状态：Accepted
- 依赖：TASK-007（schema 1.1）
- 来源：TASK-008 真实冒烟发现
- 工作目录：`E:\paper-ethical-reviewer`

## 背景与缺陷复现

TASK-008 第一次真实调用时，模型返回的 JSON 把 `issues` 与 `limitations` 嵌套在 `verdict` 内（例如 `{"verdict": {"risk_level": "low", "summary": "...", "issues": [...], "limitations": [...]}}`）。当前 pydantic 模型默认忽略未知字段（`extra="ignore"`），`issues`/`limitations` 又有默认空列表，导致**静默数据丢失**：解析未报错、未触发修复重试，报告变成 `issues=[]`、`limitations=[]`。

## 修复要求

### 1. `src/paper_ethical_reviewer/llm/schema.py`

- `Evidence`、`Issue`、`Verdict`、`ReviewResult` 全部设置 `model_config = ConfigDict(extra="forbid")`：任何多余/嵌套错位字段都触发 `ValidationError`，进而被 `review.py` 包装为 `ReviewParseError` 并触发既有修复重试。
- `ReviewResult` 的 `issues` 与 `limitations` 改为**必填**（去掉 `default_factory`）：缺失键即校验失败；显式 `[]` 仍合法。
- 其余字段与取值约束不变；`ReviewParseError`、`ReviewEngine` 的修复逻辑不改（只依赖 `ValidationError`）。

### 2. `src/paper_ethical_reviewer/llm/review.py`

- 仅做适配编译所需的最小修改：`deterministic_merge` 等构造 `ReviewResult` 的地方显式传入 `limitations`；若无需改动则不改。修复重试路径不得吞错。

### 3. 测试

- 更新既有测试：
  - `test_llm_schema.py`：`ReviewResult` 缺 `issues`/`limitations` 必须报 `ValidationError`；显式 `[]` 通过；`Verdict`/`Issue`/`Evidence`/`ReviewResult` 出现未知字段必须报错。
  - `test_llm_review.py`、`test_report.py`、`tests/integration/test_pipeline.py`、`tests/integration/test_cli_review.py` 等所有构造 `ReviewResult(...)` 或 mock LLM JSON 的夹具，补齐 `issues` / `limitations` 字段（mock JSON 必须为顶层结构）。
- **新增回归测试**（`test_llm_review.py`）：
  - `parse_review_json` 对"issues/limitations 嵌套在 verdict 内"的 JSON 抛 `ReviewParseError`；
  - `ReviewEngine.review` 在 mock LLM 首次返回上述嵌套 JSON、修复重试返回合法顶层 JSON 时：`repair_retries == 1`、`calls == 2`、最终 `issues`/`limitations` 完整保留（证明不再静默丢失）。
  - `deterministic_merge` 构造的结果包含 `limitations` 并集。

## 验收标准

1. `pixi run ruff check .`、`pixi run ruff format --check .` 退出码 0。
2. `pixi run pytest -q` 全部通过；无真实网络调用。
3. `git status --short` 仅含 `src/paper_ethical_reviewer/llm/schema.py`（及必要的 `review.py` 最小改动）与相关测试文件。

## 禁区

- 不改 `docs/design.md`、`docs/adr/`、`docs/tasks/`、`defaults/default_prompt.md`、`prompt.py`、`report.py`、`cli.py`、`pipeline.py`、`credentials.py`、`extract/`；不新增依赖；不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**）；临时文件只放 `scratch/`。

## 交付报告格式（≤ 300 字）

完成事项、修改文件、命令结果摘要（ruff / pytest 数量）、假设与待决、未完成项。

## 验收记录

- [2026-12-29] 验收：通过。`ruff check` ✓、`ruff format --check` ✓（43 files）、`pytest -q` 354 passed；审阅 `schema.py`：四个模型均 `extra="forbid"`，`issues`/`limitations` 必填；新增回归测试覆盖嵌套 JSON 抛 `ReviewParseError` 与修复重试保留字段。
