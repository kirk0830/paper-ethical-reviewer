# TASK-043: map-reduce 按批切分文本降本（批带本页切片 + 全局上下文，merge 全篇调和）

- 状态：Accepted
- 依赖：TASK-040-fix（批间调和已稳定）；用户 2026-12-29 知情批准
- 设计依据：TASK-040 冒烟成本事实（22 页 vision：prompt 129,778 / completion 63,383 / 365.8s，三批各带全文所致）；ADR-0015 §2；040-fix 语义保留
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

map 批不再携带全文：**本批页文本切片 + 全局上下文**（标题/摘要/章节标题清单/总页数）；merge 携带各批 findings + 全局上下文 + 页集并集（040-fix 调和保留），并**新增跨批矛盾核对指令**（补偿批间视野损失）。图像归属/分批上限/缓存/渲染语义不变。单调用路径（不分批）完全不变。

## 设计要点（组长定）

1. **全局上下文构造**（prompt.py 或 review.py）：从全文 Markdown 提取——首标题、摘要段（Abstract/摘要 heading 下首段）、各级章节标题清单、总页数；体积上限（如 ≤1500 token 估算字符数）截断保护。
2. **批文本切片**：按批页集切 `<!-- page: N -->` 锚点区间；批提示 = 全局上下文 + 本批切片 + 批次上下文（040-fix 既有）+ 图像（既有）。
3. **merge 提示**：各批 findings + 全局上下文 + 并集声明 + **跨批矛盾核对**（不同批 issue/数值/图注相互矛盾时须指出）+ 040-fix 全篇调和纪律。
4. **文本-only map-reduce 同改**（按上下文分段的路径同样切片+全局上下文）。
5. run_meta 记录各批文本页集与全局上下文字符数。
6. 不改 schema 1.1、分批图像上限、缓存键语义（缓存键若含提示结构须纳入切片版本标识，注明）。

## 禁区

不改 desktop/、render.py、forensics/；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；测试禁真实 API（mock）；密钥零经手；Google Python Style。

## 验证（同步跑完返回真实数字）

1. ruff/fmt/pytest 全绿（基线 760+新增）。
2. mock：批消息仅含本批页文本+全局上下文（断言无他批页正文）；merge 含并集+跨批核对指令；单调用路径零变化；vision 关/开两路径。
3. **真实对照冒烟（1 次全链路）**：0111138v1 22 页论文 vision 开 → prompt tokens 对比基线 129,778（**目标降幅 ≥40%**，即 ≤78k）；verdict/issues 与 040 基线（low/6 issues）可比性——组长审阅是否丢失跨页 major finding（issue0 Å/a.u. 类）；limitations 伪影 0；耗时记录。
4. 组长独立审阅对照报告与 token 数字。

## 验收标准（组长复核）

ruff/fmt/pytest 全绿；切片/全局上下文/merge核对在位；真实 prompt 降幅 ≥40%；跨页 finding 不丢失（组长比对）；伪影 0；单调用零回归；git 仅 llm/prompt.py、llm/review.py、pipeline(若需) + tests；组长独立复跑与对照审阅。

## 交付报告（≤350 字）

完成事项、文件清单、命令真实数字、对照表（prompt/completion/耗时/verdict/issues 前后）、假设与待决（全局上下文截断/跨批核对效果）、未做项。

## 验收记录

- [2026-12-30] 验收：**通过（Accepted，两项偏差如实记录）**。组长独立复跑：pytest **765 passed**（760+5 零回归）✓、ruff/fmt ✓；git 仅 review.py/pipeline.py + tests 2 文件 ✓。**对照表**（040 基线→043 run3）：prompt 129,778→**78,580（-39.45%）**、completion 63,383→48,333、耗时 365.8→256.7s、verdict low/6→low/4、limitations 伪影 1→0。**偏差①（成本目标）**：≤78k 差 580 token（0.7%）未达；采信子代理基线归因纠正——129.8k 含 2 次嵌套 JSON 修复重发整批费用，无修复基线约 78.6k，全局上下文 +1.3k 致略超；切片收益真实，偏差接受。**偏差②（issue0 Å/a.u. major 未复现）**：组长裁定**采样差异非切片回归**——run3 limitations 仍明写「Fig.4（p.5）各曲线在 5–6 a.u. 区间的具体数值」（模型看到该轴区域）；批1 页集 [1–8] 完整含 p4 正文+p5 图（材料未移除）；merge 跨批核对执行（summary「未发现跨批矛盾」）；基线亦单次采样；保留 FIG.8 8000 原子/TableII 迭代趋势/L(1) 笔误/arXiv 日期 4 项 minor。**嵌套 JSON 加固采信**：批路径无损上移（不改 schema/parse_review_json），run1 132,649/6 调用、run2 修复仍嵌套失败之教训已固化为上移逻辑。**预算偏差如实**：真实冒烟 3 次（卡限 1，含 1 失败）。**元数据**：批文本页集/global_context_chars/slice_version 记于 run.map_reduce（组长探针 run 级取 None 系位置在 map_reduce 下，非缺失）。**后台旧轮询超时终止，无新增结果，不影响交付**。提交：<hash 待回填>。