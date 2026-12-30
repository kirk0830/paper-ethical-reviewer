# TASK-058: 端点 json_schema 探针与摄入统一（边界契约根因闭环）

- 状态：Accepted
- 依赖：ADR-0021、TASK-057（嵌套上移/标注）、TASK-055（事实表）
- 派发对象：`-bqiao` 子代理（后端；与 TASK-054 并行，范围不重叠）

## 背景

ADR-0021：生产端结构强制优先 + 摄入单一归一化→校验。严禁触碰 desktop/（054 在改）。

必读：AGENTS.md → RULES.md → docs/adr/0021-llm-boundary-contract-unified-ingest.md（唯一契约）→ docs/adr/0020-single-nested-lift-salvage-cause.md → scratch/TASK-057-delivery.md（额外键残留事实）→ src/paper_ethical_reviewer/llm/client.py、llm/review.py、llm/schema.py（或 schema 定义所在）。

## 范围

1. **探针**（证书 `--cert dist/handoff/paper-ethical-reviewer.cert`，零系统环境变量，scratch 副本样本，--no-cache）：
   - 小请求测 `response_format={"type":"json_schema","json_schema":{...schema 1.1...}}`：接受/400/422/静默忽略（对比输出结构）；
   - 若接受：短样本 2–3 次运行记录嵌套/额外键是否消除、finish_reason、usage；
   - 事实表入交付报告（含「静默忽略」判定方法：请求带 json_schema 但输出仍不符即忽略）。
2. **client 首选 json_schema**（仅当探针证实接受且强制有效）：payload 首选 json_schema，400/422 回退 json_object，再回退无 response_format（沿用既有回退机制与「本客户端后续不再传」语义扩展）；探针证实不支持/静默忽略则**不改 client**，记录事实。
3. **摄入统一**：single/map-reduce/merge/repair 解析统一经单一 canonicalize→validate 函数（嵌套上移策略统一 True、extra=forbid 不变）；消除每路径 allow_nested 开关分叉；对外行为/事件语义不变。
4. **测试**：json_schema payload 与三态回退（mock）；摄入统一后同输入跨路径同结果；055/057 失败结构 fixture 回归；pytest 基线 863 只增不减。
5. **文档**：design.md §5 协议字段与摄入契约同步。

## 验收标准

- ruff check/format ✓；pytest 全绿；探针事实表齐全；git status 仅 src/tests/docs 范围。

## 禁区

- 不动 desktop/；不放宽 extra=forbid（*_note 容忍须另案）；不改恢复链顺序/预算/标注语义；不 commit/push；不提问；密钥不入文件/日志；真实调用仅限授权短样本探针。

## 交付报告格式

scratch/TASK-058-delivery.md：探针事实表（支持度/强制效果/静默忽略判定）、改动清单、测试结果、假设与待决（含额外键政策是否需另案的建议）。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复跑：ruff ✓、pytest 871 passed（基线 863，+8，2 处请求计数按三态降级同步）。探针事实核对：端点接受 json_schema(strict) 且强制有效——A2 对抗用例显式索要 issues_note 仍被消除，B1-B3 短样本 3/3 清洁首过 calls=1 零抢救（对照 057 基线 2 调用 1 抢救）；静默忽略排除判定方法成立。client 三态降级（json_schema→json_object→none）与拒图语义保留、摄入统一 ingest_review_json（extra=forbid 不变）、恢复链/预算/检查点/标注不变核对无误。额外键政策维持不松绑（探针证明无需）。根因闭环完成。提交：dbefc87
