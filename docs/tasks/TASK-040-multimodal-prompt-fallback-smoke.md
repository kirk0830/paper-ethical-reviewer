# TASK-040: 多模态提示词重写 + 自动回退 + json_object 验证 + 真实冒烟

- 状态：Accepted
- 依赖：TASK-039（渲染/client/分批/缓存/配置已验收，705 passed）
- 设计依据：`docs/adr/0015-multimodal-main-review.md` §3§4§5（权威）；探测报告待决项
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

让多模态主审查端到端可用且诚实：
1. **default_prompt.md 重写**（ADR §5）：移除「只提供文本化 Markdown/不得声称看过图」限制（现第 19/22/28 行一带）；新增图像审查判据（图表数据趋势与正文/表值一致性、图注与图像内容一致性、图像复用/拼接/旋转镜像的**视觉可见线索**、图内文字与正文矛盾）；**诚实边界保留**：不得声称像素级算法取证（差分图/标记图/噪声分析）、运行程序复算、检索外部数据库；limitations 指引按实际能力更新（能看图，但无像素级算法工具）；schema 1.1 输出结构不变。
2. **自动回退**（ADR §3）：消费 039 留的 `is_vision_rejection` 接口——端点拒图（400/413/模型不支持）→ **自动回退纯文本重试一次**，limitations 记录回退原因；回退后与现行流程一致。
3. **json_object 兼容验证**（探测待决）：先查 client 现行 JSON 强制方式；≤2 次真实小调用验证 `response_format=json_object` 与图像同用；不兼容则沿用提示词约束 JSON 路径，结论写入交付报告。
4. **真实冒烟**（≤2 次全链路调用）：0111138v1 论文（22 页，reports 有基线）vision 开跑全链路（map-reduce 3 批 8/8/6）→ 核验报告**真正引用图像内容**（如 FIG.8 双纵轴/趋势、TABLE II 与图一致性）、limitations 不再写「无原始图像像素」而写像素级算法工具缺失；run_meta.vision 批次记录正确。vision 关对照跑可选（基线已有 035/037 报告）。

## 禁区

不改 desktop/（041）；不改 render/client 分批缓存语义（039 已验收，发现 bug 只报告）；不改 docs/ 除交付报告（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；**测试套件禁真实 API**（mock）；真实调用仅限本卡验证项 ≤4 次（json 探测 2 + 冒烟 1 + 备用 1），密钥走既有回退链零经手零落地；Google Python Style。

## 现状定位（先读）

- `defaults/default_prompt.md`（现文本-only 纪律全文）；`llm/prompt.py`（039 已图文交错）；`llm/client.py`（JSON 强制方式/max_tokens/重试）；`llm/review.py`（map-reduce）；`pipeline.py`（is_vision_rejection 接口位置）；tests/README.md。
- 基线报告：%APPDATA%\paper-ethical-reviewer\reports\0111138v1_d48098a0\（纯文本 verdict none/0 issues/6 limitations）。

## 测试

- unit：提示词内容（无文本-only 声称、含图像判据、诚实边界在、limitations 指引更新）；回退判定（400/413/拒图特征）；json 模式选择逻辑。
- integration（mock）：拒图→纯文本重试一次+limitations 记录；回退后零回归；vision 关流程不变；finish=length 重试与回退不互相干扰。
- 合成 fixture，httpx.MockTransport，不 mock 被测模块自身。

## 验证（同步跑完返回真实数字）

1. ruff/fmt/pytest 全绿（基线 705，报告新增数）。
2. json_object 探测真实结果（兼容/不兼容+证据）。
3. 真实冒烟：报告路径、verdict/issues/limitations 摘要、**图像内容引用实例**（摘录报告原文证明看图）、run_meta.vision 批次数、tokens/耗时。
4. 组长将独立审阅冒烟报告质量（是否真看图、诚实边界是否守住）。

## 验收标准（组长复核）

ruff/fmt/pytest 全绿；提示词重写符合 ADR §5（图像判据+诚实边界）；回退集成测试过；json 兼容有实证结论；冒烟报告真正引用图像内容且 limitations 诚实；git 范围 prompt/pipeline/client(若需)/tests；组长独立复跑测试+审阅冒烟报告。

## 交付报告（≤350 字）

完成事项、文件清单、命令真实数字、json 探测结论、冒烟结果（图像引用实例/tokens/耗时）、假设与待决、未做项（041 桌面）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted；合并伪影另立 TASK-040-fix）**。组长独立复跑：ruff ✓、fmt 80 files ✓、pytest **716 passed**（705+11 零回归）✓；git 范围 prompt/prompt.py/client/pipeline + tests 4 文件 ✓。**组长独立审阅冒烟报告**（reports/task040-vision/0111138v1_d48098a0）：**真看图实证**——issue0（major/C）FIG.4 横轴 a.u. 刻度 5.0–8.0 + 3Å≈5.67a.u. 换算 + DZP 曲线视觉估读（跨模态单位不一致，文本审查不可得）；issue1 FIG.8 8000 原子数据点 vs 图注「run could not be performed」矛盾；issue3（A）p19 代码清单 L(1) 重复/L(2) 缺失自图像读出；issue5 上标 83 文献主题不匹配。**诚实边界守住**：limitations 明写「已提供页面渲染图像…无像素级算法取证工具」「细小数值只能视觉估读」；grade 多为 C（视觉估读不确定性）；summary「现有证据不足以认定人为不端」✓。json_object+图像兼容实证（HTTP 200 合法 JSON）✓；run_meta.vision 3 批 8/8/6 页集正确 ✓。**成本如实**：prompt 129,778/completion 63,383、365.8s（map-reduce 全文重复所致，高于 ADR 单调用 +47% 估算，已报用户，优化留后续）。**发现缺陷**：合并 limitations 含「各部分仅分别提供部分页面…未提供全文」批间视角伪影（并集实覆全 22 页）→ TASK-040-fix。提交：<hash 待回填>。