# TASK-057: single 嵌套上移与抢救原因标注区分

- 状态：Accepted
- 依赖：ADR-0020、TASK-055（事实表）、TASK-045（恢复链契约）
- 派发对象：`-bqiao` 子代理（后端；与 TASK-056 并行，范围不重叠）

## 背景

ADR-0020：single 模式启用嵌套上移（allow_nested=True），抢救标注按 length/structure 区分。严禁触碰 desktop/（056 在改）。

必读：AGENTS.md → RULES.md → docs/adr/0020-single-nested-lift-salvage-cause.md → docs/adr/0016-long-paper-stability-partial-json-progress-cache.md → scratch/TASK-055-delivery.md §一（失败结构样例）→ src/paper_ethical_reviewer/llm/review.py（_review_single/_run_unit/_try_clean_parse）、report.py、pipeline.py。

## 范围

1. **嵌套上移**：`_review_single` 严格解析改 `allow_nested=True`（复用 map-reduce 既有上移逻辑，不另写一套）；恢复链顺序/预算不变；extra=forbid 不变。
2. **标注区分**：抢救路径记录原因（length/structure）；report.md 总结行与 report.json limitations 文本按 ADR-0020 §3 措辞区分；事件 additive `salvage_cause`（length/structure）于抢救相关事件（batch_finished 或 single 对应事件），既有字段不变。
3. **测试**：single 嵌套输出（issues/limitations 在 verdict 内）首过解析成功、零重发；顶层额外键仍失败入链且标注 structure；长度截断（finish=length 空正文）标注 length；map-reduce 行为零回归；报告文本断言。用 055 事实表中的真实失败结构做 fixture 样例（自造 JSON，非真实稿件）。
4. **复测（可选授权内）**：证书注入短样本复跑一次验证 salvage 下降（--no-cache、scratch 副本）；若不做须在交付报告声明。
5. **文档**：design.md §6 报告措辞与事件表同步。

## 验收标准

- ruff check/format ✓；pytest 基线 854 只增不减；git status 仅 src/tests/docs 范围。

## 禁区

- 不动 desktop/；不改恢复链顺序/预算/checkpoint key/extra=forbid；不 commit/push；不提问；密钥不入文件/日志。

## 交付报告格式

scratch/TASK-057-delivery.md：改动清单、测试结果、复测结果（若做）、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复跑：ruff ✓、pytest 863 passed（基线 854，+9）；嵌套首过零重发/额外键标 structure/finish=length 标 length/map-reduce 零回归测试矩阵齐全；真实复测标注区分实测生效。**重要事实**：复测抢救次数未降——真实模型嵌套同时带额外键（issues_note/summary_note），上移逻辑拒残留额外键，故仍抢救；症状分叉已消但根因（生产端无结构强制）待 TASK-058 闭环。extra=forbid 与恢复链预算未动核对无误。提交：a7ea5e6
