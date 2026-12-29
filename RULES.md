# 项目工作规则（RULES）

> 本文件是仓库的最高层工作约定，所有开发、文档与提交动作以此为准。与口头约定冲突时，以本文件与 `docs/design.md` 为准，并同步更新文档。

## 1. 项目定位

- **项目名**：paper-ethical-reviewer（学术论文伦理审查工具）。
- **用户**：课题组内部，Windows 10/11 科研人员；输入为已发表论文 PDF（正文 + SI）。
- **推进顺序**：CLI 先行 → Tauri 2 桌面壳 → 安装包分发。
- **当前状态**：设计定稿（`docs/design.md`）与仓库治理就绪，尚未开始编码。

## 2. 沟通与决策

- 工作语言为中文；面向用户的文档与汇报用中文，代码标识符、日志 key 用英文。
- 首次引入新的术语、缩写或参数，先给定义再使用。
- 承诺与约定必须落入文档（RULES / 设计文档 / ADR），不以口头承诺为准。
- 方法路线、范围变更、资源开销由用户拍板；未经确认不擅自扩大范围。
- 影响架构或对外行为的决定，记一条 ADR（`docs/adr/`）。

## 3. 目录约定

| 路径 | 用途 | 入库 |
|---|---|---|
| `docs/design.md` | 设计定稿（实现依据） | 是 |
| `docs/adr/` | 架构决策记录（ADR） | 是 |
| `docs/research/` | 调研报告存档 | 是 |
| `docs/guide/` | 使用与构建指南（随功能补充） | 是 |
| `src/` | 源码（src 布局） | 是 |
| `tests/` | 测试，规则见 `tests/README.md` | 是 |
| `dist/` | 发布产物临时目录，可随时清空 | 仅 `dist/README.md` |
| `scratch/` | 临时作业目录，随时可删 | 否 |
| `reports/` | CLI 默认报告输出 | 否 |

- 需要长期保留的文件**禁止**放在 `scratch/` 与 `dist/`。

## 4. 开发流程

1. **读**：动工前按 `AGENTS.md` 的顺序读取规则、设计与相关 ADR。
2. **设计**：新增或变更功能先确认设计；有取舍时写 ADR（模板见 `docs/adr/0000-template.md`）。
3. **实现**：小步推进，只做任务范围内的事，不顺手重构无关代码。
4. **测试**：新功能必带测试；修 bug 先写复现测试；测试规则见 `tests/README.md`。
5. **验收**：对照 `docs/design.md` 逐条核对；CLI 行为变化同步更新文档。
6. **提交**：Conventional Commits（`feat` / `fix` / `docs` / `test` / `refactor` / `chore`）；一次提交只做一件事；提交前检查 `git status` 与 `git diff --staged`。
7. **发布**：产物只写入 `dist/`，不入库；打包与发布步骤记入 `docs/guide/`。
8. **收尾**：临时脚本与中间产物清理或留在 `scratch/`，不污染仓库。

## 5. 编码约定与开发环境

- Python 3.12+，包布局 `src/paper_ethical_reviewer/`。
- 代码风格遵循 **Google Python Style Guide**：每行 ≤ 80 列、4 空格缩进、命名 `snake_case` / `CapWords` / `UPPER_CASE`、公共模块/类/函数写 Google 风格 docstring（`Args:` / `Returns:` / `Raises:` 节，正文可用中文）、全量类型标注、导入按标准库/第三方/本项目三组。前端阶段（Tauri）遵循 Google TypeScript Style Guide。
- 风格检查用 `ruff`（配置在 `pyproject.toml`）：提交前 `pixi run ruff check .` 与 `pixi run ruff format --check .` 必须通过。
- 开发环境用 **pixi** 管理（`pixi.toml` 入库，`.pixi/` 不入库）：统一以 `pixi run <cmd>` 执行（`pixi run pytest`、`pixi run paper-review ...`）。
- 运行依赖写入 `pyproject.toml`；依赖宁少勿多，新增依赖须有理由。
- 不提交任何密钥、凭据或个人 token；凭据只进 Windows 凭据管理器或环境变量，不写入配置明文、代码、日志或报告。
- 测试禁止真实调用付费 API / 云端 OCR，一律 mock（见 `tests/README.md`）。
- 代码默认不写注释；仅在"为什么"不明显处写一行。
- 对外发布的代码与文档不得含有真实未发表稿件内容；测试样本使用自造 PDF。

## 6. 禁区

- 不提交 `dist/`（README 除外）、`scratch/`、`reports/`、`.venv/`、`.pixi/`、缓存与日志。
- 不修改历史 ADR 的决策内容，只能新增 ADR 或将其状态标为 Superseded。
- 不伪造测试结果或调研结论；未核实的事实必须标注"不确定"。
- 不在仓库根目录堆放临时文件。

## 7. 子代理协作流程

- **分工**：主对话（组长）只做设计思考、任务切分、写任务卡与提示词、验收、向用户汇报与讨论方向；调研、实现、测试等动手工作全部派发给名称以 `-bqiao` 结尾的子代理。
- **任务卡**：每项工作先写成 `docs/tasks/TASK-NNN-*.md`（入库），必须自包含：背景、范围、接口契约、行为细节、验收标准、禁区、交付报告格式。
- **子代理禁止提问**：任务卡与派发 prompt 必须让子代理无需向用户或组长确认；子代理不得提问、不得等待确认，遇歧义按任务卡约定或最合理默认执行，并在交付报告"假设与待决"一节列出。
- **一次一张卡**：按依赖顺序派发；每张卡验收通过并提交后再派下一张（避免同一仓库并发写冲突）。子代理不执行 `git commit` / `git push`，由组长验收后提交。
- **验收**：组长独立运行 `pixi run ruff check .`、`pixi run ruff format --check .`、`pixi run pytest`，检查 `git status` / `git diff` 与关键文件内容，逐条对照验收标准；不通过则写返工说明并重新派发子代理。
- **续做**：子代理会话不可续跑，需要续做时新派代理，并在任务卡 / prompt 中写明剩余范围。
