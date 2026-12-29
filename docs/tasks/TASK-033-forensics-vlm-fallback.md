# TASK-033: 取证 VLM 兜底转录通道（占位卡，派发前细化）

- 状态：Pending（细节待派发前由组长细化；卡号由 ADR-0011 路线图顺延而来）
- 依赖：TASK-028（stage 编排已就绪）；视觉端点配置已在 TASK-027 落地（ForensicsConfig.vision）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §4 通道 4、§7（视觉端点可选，未配置时禁用并引导，不报错）

## 范围（概要）

光栅图/扫描页：pypdfium2 高 DPI 渲染 → 视觉模型转录数值 → k=3 自一致性投票 + 与 SI/文本/矢量通道交叉校验；仅一致数值计证据，**封顶 B 级**；措辞纪律与披露降级沿用 stage 既有约定。测试禁真实付费 API（mock HTTP）。

## 备注

本卡为占位，派发前须补全模块设计、schema、测试与验收标准。