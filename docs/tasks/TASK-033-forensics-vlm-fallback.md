# TASK-033: 取证 VLM 兜底转录通道（k=3 自一致 + 跨通道校验，封顶 B 级）

- 状态：Accepted
- 依赖：TASK-028（stage 编排）、TASK-039（render.py 渲染基础设施复用）；ADR-0011 §4 通道 4/§7（权威）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §4 通道 4、§6 分级、§7 视觉端点可选；`docs/research/seed-replay-forensics.md`
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

光栅图/扫描页兜底取数：渲染候选页 → VLM 转录数值序列（pydantic 严格 schema）→ **k=3 自一致投票** → 与 SI/文本/矢量通道交叉校验 → 仅一致值计证据喂重放 stage，**封顶 B 级**；视觉端点未配置/不可用时通道禁用并记引导 limitation（不报错）。

## 设计要点（组长定，ADR 范围内）

1. **视觉端点解析**：`forensics.vision.base_url/model` 若配置则用之（密钥走凭据管理器既有链）；**未配置回退主 LLM 端点/模型**（含 env 回退链——主模型已实证有视觉，038）；两者皆不可用 → 通道禁用 + limitation 引导文案。
2. **候选页**：含图像 XObject 但 SI/文本表/矢量通道未取到序列的页（光栅图页）；页数上限 `forensics.vision.max_pages`（新增配置键，默认 4）；渲染复用 render.py（DPI 沿用 vision.dpi 或 forensics 自有 150 默认，注明）。
3. **转录 schema**（pydantic extra=forbid）：`TranscribedSequence{values: list[float]（长度上限沿用 MAX_POINTS）, precision: float, region: str, axis_hint: str|None}`；VLM 提示词要求只输出 JSON、按绘制顺序读点、不确定给 precision。
4. **k=3 自一致**：同页 3 次独立调用；逐索引投票（容差内 ≥2/3 一致才保留该点）；不足 2/3 的点丢弃并记 partial 比例。
5. **跨通道**：同图存在 SI/文本/矢量序列时 `agree_sequences` 对表，仅一致值计证据；纯光栅无对照 → 通道封顶 B（stage `_downgrade_grade` 既有通道封顶复用/扩展 raster）。
6. **接入 stage**：`_collect_*` 增光栅候选收集（channel=raster）；披露降级/措辞纪律/复现包沿用 028 不变； ForensicsOutcome 统计增光栅候选/转录成功数。
7. **配置**：ForensicsVisionConfig 增 max_pages；`config set forensics.vision.max_pages`；env 沿用 027 键。

## 禁区

不改 desktop/（034）；不改主审查 llm/pipeline 语义（039/040 契约）；不改 render.py 语义（复用只读）；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；**测试禁真实 API**（mock HTTP）；密钥零落地；Google Python Style。

## 测试

- unit：转录 schema 校验/护栏、k=3 投票（全一致/2/3/全分歧）、跨通道一致/部分/无对照、封顶 B、端点解析回退链、禁用引导。
- integration：合成光栅 PDF fixture（**stdlib 写 FlateDecode RGB 图像 XObject**，不引新依赖；或既有工厂扩展）+ mock VLM → enabled 跑 stage 出 B 级 issue/复现包；视觉未配置 → 禁用 limitation 不报错；forensics 关闭零回归。
- 真实探测可选 ≤2 次小调用（合成图页转录 schema 可行性），密钥零经手。

## 验证（同步跑完返回真实数字）

ruff/fmt/pytest 全绿（基线 724+新增）；光栅 fixture 端到端 B 级证据链；禁用态引导；默认关闭零回归；组长独立复跑测试与光栅探针。

## 交付报告（≤350 字）

完成事项、文件清单、命令真实数字、投票/封顶/回退实测、假设与待决（候选页判定/精度估计/DPI 来源）、未做项（034 桌面 UI）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：ruff ✓、fmt 83 files ✓、pytest **760 passed**（724+36 零回归）✓、vision 集成 7 passed ✓；git 范围 vision.py 新增 + schema/stage/config/pipeline/pdf_factory + tests 2 新增 ✓；config [forensics.vision] max_pages=4、enabled=false 默认 ✓。**组长独立探针**：resolve_vision_endpoint 注入 env（PARATERA_MAAS_URL+PAPER_REVIEW_LLM_MODEL）+dummy secret_loader → 正确回退主 LLM 端点/模型 ✓；空 env+无密钥 → None（禁用路径）✓；vision_disabled_limitation 引导文案在位 ✓；vote_transcriptions 三转录（index1 两票 2.0 一票 9.9）→ values=[1,2,3] dropped=0（**多数均值保留语义正确**，全分歧才丢弃，与子代理 1/30 丢弃案例一致）✓；代码审阅解析链逐字段回退（forensics.vision→FORENSICS_VISION env→cfg.llm→LLM env→PARATERA_MAAS_URL；密钥主凭据链）与卡一致 ✓。**采信假设**：候选页=图像 XObject 页排除同页文本表/矢量已锚定页（SI 文档级不排除作对照）；DPI 复用 cfg.vision.dpi；精度取有效转录 precision 最小值；容差 0.5×10⁻precision 下限 1e-9；max_pages 按 PDF 计；披露检测先于 VLM 调用（命中不产生费用）✓ 设计合理。**未做**：034 桌面 UI、真实 API 探测（可选项，全 mock）。提交：<hash 待回填>。