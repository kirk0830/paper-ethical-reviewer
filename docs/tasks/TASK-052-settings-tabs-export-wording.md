# TASK-052: 设置页选项卡化与导出文案修正

- 状态：Pending
- 依赖：ADR-0018、TASK-049/050（设置与导出控件现状）
- 派发对象：`-bqiao` 子代理（桌面前端）

## 背景

设置页内容过多，用户裁定分四类选项卡；导出 checkbox 文案不属实需修正。ADR-0018 §1/§2 为唯一契约。本卡纯前端（desktop/），不改 Rust/CLI。

必读：AGENTS.md → RULES.md → docs/adr/0018-settings-tabs-usage-guide-wording.md → desktop/index.html（settings 模态结构）→ desktop/src/main.ts（设置打开/保存/门控/首次缓存弹窗）→ desktop/src/style.css。

## 范围

1. **设置模态重构**：加宽模态（建议 ≥960px，窄屏响应式保留）；左侧纵向选项卡导航（左上角、上边缘对齐），四卡按 ADR-0018 §1 命名与归类：通用设置（证书导入/卸载、缓存目录、报告留底目录）/ 主模型配置（Base URL/API Key、按模型表）/ OCR模型配置（OCR 节含高级展开）/ 高级审查（视觉、取证）。默认通用设置；保存/取消全局页脚；settings-error 全局可见。
2. **不变量**：全部既有控件 ID 保留（走查脚本依赖）；证书导入/卸载门控、cache_dir 首次弹窗、模型增删改、OCR 高级展开、保存/取消语义、DPAPI 持久化链路一律不变；仅 DOM 归组与必要样式。
3. **文案**：导出 checkbox「审查完成后导出审查报告」；文件夹模式提示「文件夹输入时将自动保存审查报告到每篇论文所在文件夹。」；留底说明中 report.md 等真实文件名保留。
4. **门禁与走查**：npm run build 零错误；CDP 走查（参考 scratch/task049-lead-check.mjs 写法）：四卡切换内容正确、跨卡修改一次保存全部生效、证书门控与留底目录按钮正常、导出新文案与联动 placeholder 正确、单篇运行零回归；控制台无异常。

## 验收标准

- build ✓；走查证据存 scratch/；git status 仅 desktop/ 范围。

## 禁区

- 不改 Rust/CLI/mock 事件序列；不引入依赖；不 git commit/push；不提问，歧义按 ADR-0018 或最合理默认执行写入「假设与待决」；不顺手重构无关 UI。

## 交付报告格式

scratch/TASK-052-delivery.md：改动清单、build 结果、走查步骤与实测、假设与待决。回复 ≤150 字。
