# ADR-0020: single 模式嵌套上移与抢救原因标注区分

- 状态：Accepted
- 日期：2026-12-30
- 关联：ADR-0016（恢复链）、ADR-0019（max_tokens 与排查）、TASK-055 实测事实表

## 背景

TASK-055 证书探针实测（7 请求全 finish_reason=stop、completion 935–2366 远未触顶）推翻「长度截断致 salvage」假设：salvage 真因是模型输出结构不符严格 schema——把 issues/limitations 嵌套进 verdict、或顶层多额外键。single 模式 `_try_clean_parse` 用 `allow_nested=False`（嵌套上移仅 map-reduce `_run_unit` 启用），嵌套即判解析失败→重发→抢救；且报告把结构抢救误标为「模型输出未完整生成」，误导用户。用户裁定（2026-12-30）：single 启用嵌套上移 + 抢救标注按原因区分。

## 决策

1. **single 模式嵌套上移**：`_review_single` 的严格解析启用与 map-reduce 相同的 `allow_nested=True`（嵌套 issues/limitations 上移顶层）。恢复链顺序与重发预算（16000）维持 ADR-0016 不变。
2. **schema 严格性不放松**：顶层额外键仍 extra=forbid（TASK-009 决策不变）；实测中「顶层多 issues_note」类失败仍走重发/抢救，但标注为结构原因。
3. **抢救标注区分**：报告（report.md 总结行与 report.json limitations 文本）按原因区分措辞——长度截断抢救维持「输出未完整生成」类表述；结构抢救改为「模型输出结构不符合约定 schema，经嵌套上移/抢救保留条目」类表述，不得再统称未完整生成。事件 additive 携带 `salvage_cause`（`length` / `structure`）于 batch_finished（或对应抢救事件），既有字段语义不变。
4. **检查点语义不变**：干净批检查点 key 与读写规则维持 ADR-0016；嵌套上移只影响解析判定，不改 key 构成。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 仅改标注措辞 | 用户裁定同时修根因，减少无谓重发与抢救 |
| 放松 extra=forbid 容忍额外键 | 违背 TASK-009 防静默丢字段决策，须另案裁定 |
| 维持现状 | 误标持续误导用户，重发浪费调用 |

## 后果

- single 模式嵌套输出首过率上升，重发/抢救次数下降（预期，须测试与复测证实）。
- 报告措辞变化属对外行为，design.md §6 同步；旧报告不受影响。
- 残留：顶层额外键类结构失败仍会抢救（标注为结构原因），是否容忍另案。
