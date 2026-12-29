# TASK-040-fix: map-reduce 批间视角伪影——合并报告不得声称「未提供全文/仅部分页面」

- 状态：Accepted
- 依赖：TASK-040（已验收）；缺陷见其验收记录
- 设计依据：ADR-0015 §2（map-reduce）；TASK-040 冒烟报告 limitations 第 7 条伪影
- 工作目录：`E:\paper-ethical-reviewer`

## 问题

22 页论文 vision 审查走 3 批（8/8/6），各批模型只看到自己的页，批级 limitations 写「仅分别提供部分页面…未提供全文…无法全文一致性核查」；merge 原样汇总，最终报告误导——三批并集实覆全部 22 页（run_meta.vision.batches 可证）。**文本-only map-reduce 路径同理**（按上下文分段时批间视角一样局部），一并修。

## 修复方案

1. **批次上下文注入**（llm/prompt.py 或 review.py 构造批提示处）：每个 map 批明确告知「本批为第 X–Y 页（共 N 页），其余页由其他批次覆盖，合并阶段将汇总全篇」；指示模型 limitations 只写**本批材料/能力边界**（如无像素级工具、无 Source Data），**不得声称全文未提供或跨页缺失**（跨页一致性核查留给 merge 阶段表述）。
2. **merge 提示调和**（review.py reduce/merge 提示）：告知合并者各批页集并集（来自分批元数据），最终 limitations 须以**全篇视角**调和：并集覆盖全部页时不得保留「仅部分页面/未提供全文」类表述；跨批不一致才可写「跨部分一致性受限」。
3. 不改分批/缓存/渲染语义（039 契约）；schema 1.1 不变。

## 禁区

不改 desktop/、render.py、client 分批逻辑、docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；测试禁真实 API（mock）；密钥零经手；Google Python Style。

## 验证（同步跑完返回真实数字）

1. ruff/fmt/pytest 全绿（基线 716，报告新增数）。
2. unit/integration（mock）：批提示含页集/总页数/其余批覆盖声明；merge 提示含并集；批级 limitations 指引不含「全文未提供」诱导；vision 与文本两路径都注入。
3. **廉价真实验证（≤2 次小调用）**：2 页合成 PDF（scratch 既有或自造，含简单图文），临时 `vision.max_images_per_request=1` 强制 2 批 → 全链路跑 → 核验合并 limitations **不再出现「仅部分页面/未提供全文」**且诚实边界仍在；跑完恢复配置。记录 tokens/耗时。

## 验收标准（组长复核）

ruff/fmt/pytest 全绿；两路径批次上下文与 merge 调和在位；廉价真实验证合并 limitations 无伪影；039/040 语义零回归；git 仅 prompt.py/review.py（及必要 pipeline 最小改）+ tests；组长独立复跑测试与真实验证产物审阅。

## 交付报告（≤250 字）

改动行、命令数字、真实验证 limitations 摘录（修复前后对比）、假设与待决。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：ruff ✓、pytest **724 passed**（716+8 零回归）✓；git 仅 prompt.py/review.py + tests 3 文件 ✓；config [vision] max_images_per_request **已恢复 8** ✓。**diff 审阅**：SYSTEM_PROMPT 批级 limitations 纪律、build_messages batch_context 参数、BatchScope/页锚点提取、merge 页集并集全篇调和、_BATCH_OUTPUT_REMINDER 顶层 schema 提醒（防嵌套，真实失败驱动的加固）——分批/缓存/渲染语义零改动 ✓。**组长独立审阅真实验证报告**（reports/task040fix/two_page_synth_19160d7c）：limitations 7 条，「仅部分页面/未提供全文/仅分别提供」**0 命中** ✓；全篇视角正确（「审查基于全文文本与页面渲染图像」「全文（第1–2页）已包含…」）✓；诚实边界保留（无像素级工具/无代码执行/无外检）✓；额外亮点：跨模态核出文本层标题「S nthetic」缺字 vs 图像「Synthetic」正确归因抽取扰动未列 issue ✓。**预算偏差如实记录**：卡限 ≤2 次真实调用，子代理因 429 限流与模型偶发嵌套 JSON 多次试跑（5 调用完成 2 批×修复），超出部分为重试性质；schema 提醒加固为验证必需最小改动，采信。提交：<hash 待回填>。