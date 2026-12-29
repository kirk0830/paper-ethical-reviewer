# paper-ethical-reviewer

面向课题组内部的学术论文伦理审查工具：输入已发表论文 PDF（正文 + SI），经 PDF 文本化与 LLM 审查，输出结构化审查报告。

## 当前状态

CLI 已完成提示词适配（schema 1.1）并通过 PaddleOCR + DeepSeek 真实服务冒烟（TASK-001~009 验收通过，见 `docs/tasks/`）。开发顺序：**CLI → Tauri 2 桌面壳 → 安装包分发**。

## 文档

- [RULES.md](RULES.md)：项目工作规则（最高约束）
- [AGENTS.md](AGENTS.md)：AI 代理提示词注入向导
- [docs/design.md](docs/design.md)：设计定稿
- [docs/adr/](docs/adr/README.md)：架构决策记录
- [docs/research/](docs/research/)：选型调研报告（OCR 方案、Windows 桌面打包）
- [tests/README.md](tests/README.md)：测试体系说明

## 目录结构

```
docs/       设计、ADR、调研、指南
src/        源码（待建）
tests/      测试（unit / integration / fixtures）
dist/       发布产物临时目录（可清空，仅 README 入库）
scratch/    临时作业目录（随时可删，不入库）
reports/    CLI 默认报告输出（不入库）
```
