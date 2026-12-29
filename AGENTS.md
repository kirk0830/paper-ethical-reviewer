# AGENTS.md — AI 代理提示词注入向导

本文件面向在本仓库工作的 AI 编码代理。开始任何任务前，按顺序读取：**本文件 → `RULES.md` → `docs/design.md` → 相关 ADR**。

## 项目速览

- **仓库**：`E:\paper-ethical-reviewer`，学术论文伦理审查工具。
- **形态**：Python CLI 是唯一业务核心（入口 `paper-review`）；后期加 Tauri 2 桌面壳，壳只负责设置、拉起与监控 CLI、展示报告。
- **当前阶段**：CLI（schema 1.1，已通过 PaddleOCR + DeepSeek 真实冒烟）与 Tauri 2 桌面壳（编译/单测通过）均已完成，TASK-001~012 全部验收通过（见 `docs/tasks/README.md`）；待桌面端真实运行验证与安装包分发。
- **单篇流程**：输入路径 → `discover` 分组 → 逐 PDF 文本化（本地 pypdfium2 直提优先，不达标走云 OCR：MinerU 主 / PaddleOCR 备；sha256 幂等缓存）→ 拼装上下文（正文 + SI，带页码锚点）→ LLM 审查（OpenAI 兼容，单次调用或 map-reduce）→ `reports/<paper-id>/report.md + report.json + llm_raw.txt`。
- **结构化输出**：用户提示词只写审查判据；工具在外层固定 JSON 结构（`verdict` + `issues`），见 `docs/design.md` §6。

## 权威文档顺序

1. `RULES.md` — 工作规则（最高约束）
2. `docs/design.md` — 设计定稿（实现依据）
3. `docs/adr/` — 架构决策记录；与 design.md 冲突时以较新的 Accepted ADR 为准
4. 目录内 README（`docs/README.md`、`tests/README.md`）

## 目录地图

```
docs/        design.md（设计定稿）、adr/（决策记录）、research/（调研存档）、guide/（使用与构建指南，待补）、tasks/（任务卡）
src/         源码（src 布局，待建）
tests/       测试（unit / integration / fixtures，规则见 tests/README.md）
dist/        发布产物临时目录（可随时清空，仅 README 入库）
scratch/     临时作业目录（随时可删，完全不入库）
reports/     CLI 默认报告输出（不入库）
```

## 代码规范与开发环境

- **Google Python Style Guide**：≤ 80 列、4 空格缩进、Google 风格 docstring（`Args:` / `Returns:` / `Raises:`）、全量类型标注、导入三组排序；前端阶段用 Google TypeScript Style Guide。
- 环境用 **pixi** 管理（`pixi.toml` 入库，`.pixi/` 不入库），命令统一 `pixi run ...`：
  - `pixi run ruff check .`、`pixi run ruff format --check .`
  - `pixi run pytest -q`
  - `pixi run paper-review ...`
- 任务卡在 `docs/tasks/`，实现必须严格按所派任务卡的契约与禁区执行。

## 每次任务的标准流程

1. 明确任务范围与验收标准；范围之外的问题只报告，不擅自处理。
2. 需要设计变更时，先改 `docs/design.md` 或新增 ADR，再动代码。
3. 在 `src/paper_ethical_reviewer/` 实现，在 `tests/` 补测试；调试脚本与中间文件一律放 `scratch/`。
4. 运行 `pytest` 并确认通过；提交前检查 `git status`。
5. 用 Conventional Commits 提交（`feat:` / `fix:` / `docs:` / `test:` / `refactor:` / `chore:`）。

## 硬性约束

- 不把密钥、token、个人凭据写入任何文件、日志或提交；凭据只走 Windows 凭据管理器或环境变量。
- 测试禁止真实调用付费 LLM / 云端 OCR API，用 mock HTTP（见 `tests/README.md`）。
- 不提交 `dist/`（README 除外）、`scratch/`、`reports/`、`.venv/`、模型权重与缓存。
- 未经用户确认不改动已定稿的设计决策（OCR 策略、Tauri 2 桌面壳、输出格式）；变更须走 ADR。
- 不删除或改写他人的未提交改动；不执行 `git reset --hard`、强推等破坏性操作。
- 面向用户用中文；首次出现的术语、缩写、参数先给定义再使用。
- 实现任何功能前先查 `docs/design.md` 是否已有约定，避免另起一套。
- 被派发为子代理时**禁止提问**：不向用户或组长确认，遇歧义按任务卡默认执行并把假设写进交付报告；不执行 `git commit` / `git push`，由组长验收后提交。
