# ADR-0019: max_tokens 可配置化与帮助信息

- 状态：Accepted
- 日期：2026-12-30
- 关联：`docs/design.md` §5/§8/§10；ADR-0016（恢复链）、ADR-0018（设置选项卡）

## 背景

TASK-051 真实冒烟观察：7 篇短样本 6 篇触发截断抢救。组长核对代码确认机制：主审查首次调用不传 max_tokens（client.py L211/L303，None 省略、服务端默认）；推理模型 reasoning token 计入 completion 额度，证书 effort=high 时长思考吃满服务端默认额度（DeepSeek 系典型 4K）→ finish_reason=length → 恢复链重发预算 6000（client.py L18）/16000（review.py L65）仍可能不足 → partialjson 抢救。用户裁定：立项排查；属实则在相应设置选项卡支持 max_tokens 设置，textbox 旁附帮助信息（经典值与最大值，最大值各模型一般相近）。

## 决策

### 1. 参数化（TASK-055，后端）

- 配置 `[llm] max_tokens`（可选正整数）；CLI `--max-tokens`；环境变量 `PAPER_REVIEW_LLM_MAX_TOKENS`。优先级对齐现有链：CLI > env > 配置。
- 空/未设置 = 不传（维持现状，服务端默认）；设置后首次调用显式携带。
- 恢复链重发预算维持 ADR-0016 契约不变（抢救不受用户上限束缚）。
- 排查须用证书注入真实探测（--no-cache 防检查点复用掩盖）：短样本在 effort=high 下分别以 未设置/6000/16000/32000 运行，记录 finish_reason 与 usage（含 reasoning token）；探测端点输出上限（超大 max_tokens 的报错文本）。事实表入交付报告，供帮助信息引用。

### 2. 设置 UI（TASK-056，桌面）

主模型配置选项卡新增 textbox，标签「**max_tokens（最大token输出量）**」，旁边帮助信息（hint）：

- 经典值：非推理模型 4096–8192 通常足够；
- 推理模型思考 token 计入本额度，思考强度高时建议 ≥16000（以 055 实测为准修订）；
- 最大值因模型而异、多数模型上限相近（引用 055 实测端点上限）；超过上限服务端将拒绝；
- 留空 = 不传，跟随服务端默认（推理模型高思考强度下易触发截断抢救）。

校验：空或正整数；非法输入给字段错误。Rust Settings 增 `max_tokens: String`（默认 ""，serde 迁移），经 push_non_empty 注入 `PAPER_REVIEW_LLM_MAX_TOKENS`。

### 3. 默认行为不变

不擅自改默认 effort 或默认 max_tokens；out-of-box 行为维持现状，靠帮助信息引导。若 055 实测证明某默认值显著更优，另报用户裁定。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 直接把首次调用默认 max_tokens 改为 16000 | 改变 out-of-box 行为与成本，须用户裁定；先暴露设置+帮助信息 |
| 按模型表逐模型 max_tokens | 用户指定单 textbox；全局设置足够，避免模型表复杂化 |
| 降低默认 effort | 审查质量取舍属用户决策，不在本卡擅动 |

## 后果

- 设置/CLI/env 三处新增参数，文档同步；旧 settings.dat 缺键按 "" 迁移。
- 帮助信息中的数值必须以 055 实测为据，不得臆造端点上限。
- TASK-053 截图运行改用推荐 max_tokens，力求教程报告无抢救标注。
