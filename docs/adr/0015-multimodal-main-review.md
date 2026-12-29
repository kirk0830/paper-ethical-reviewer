# ADR-0015: 多模态主审查——渲染全页图像让 LLM 真正看图（默认开启，自动回退纯文本）

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0005（schema 1.1 不变）、ADR-0002/0003（抽取分层）、ADR-0011 §4（渲染经验复用）；`docs/research/multimodal-review-probe.md`（TASK-038 实测依据）；TASK-039/040/041
- 用户裁定（2026-12-29）：立项「让 LLM 真正看到图」；纠正旧前提——DeepSeek-flash 已有视觉能力；参数选定：**全部页面渲染**、**默认开启+自动回退**、**DPI 150**（均可配置覆盖）。

## 背景

现行主审查只喂文本化 Markdown，提示词明令禁止声称看过图，limitations 如实声明「无原始图像像素」——用户指出这与「让 LLM 真正看到图」的产品意图不符。TASK-038 实证：Paratera DeepSeek-V4.1-Flash-1214 接受 `image_url`（base64 PNG，HTTP 200）、双图同消息可用、畸形图 400；真实读图验证通过（FIG.8 双纵轴/刻度/箭头归属、TABLE II 数值、图注矛盾判定）；DPI 150 每页约 982 图像 token（200 不增 token，服务端封顶）；**推理 token 计入 completion，max_tokens≤700 会被推理耗尽返回空正文**。

## 决策

### 1. 流水线：文本 + 全页图像双通道

- 抽取后对每篇 PDF **全部页面**渲染 PNG（pypdfium2，默认 **DPI 150**，可配 100/150/200），base64 data URL 作 `image_url` 内容部分，与文本 Markdown **按文档/页码锚点交错**注入审查消息。
- 文本通道保留（精确数值/页码锚点），图像通道供视觉核查（图表趋势、图注一致性、图像复用/拼接线索）。

### 2. 分批与 map-reduce

- 单次请求 **≤8 图**（硬上限 10，探测仅实证 2 图，8 为体积保守值：150DPI 每页 base64 约 0.5MB，8 图约 4MB）；超出按页分批走既有 map-reduce；单调用路径仅当总图数 ≤8 且文本 fit 上下文。
- reduce 阶段汇总各批 findings；图像归属批次记录进 run_meta。

### 3. 默认开启 + 自动回退（用户选定）

- `vision.enabled=True` 默认；CLI `review --vision/--no-vision` 覆盖；配置 `[vision] enabled/dpi/max_images_per_request`；会话环境变量 `PAPER_REVIEW_VISION_ENABLED/DPI`（桌面壳注入，沿用 env_overrides 模式）。
- 端点拒绝图像（400/413/模型不支持）→ **自动回退纯文本一次**，limitations 记录回退原因；回退后流程与现行完全一致。

### 4. 生成预算（探测关键发现）

- **不得引入小 max_tokens**：推理 token 计入 completion，小上限致空正文（finish=length）。保持不传（服务端默认）或 ≥3000；finish=length 且正文空时按可重试错误处理（增大预算重试一次），不静默产出空审查。

### 5. 提示词与诚实纪律（修订 default_prompt.md）

- 移除「只提供文本化 Markdown/不得声称看过图」限制；新增图像审查判据：图表数据趋势与正文/表值一致性、图注与图像内容一致性、图像复用/拼接/旋转镜像的**视觉可见线索**。
- **诚实边界保留**：不得声称做过像素级算法取证（差分图/标记图/噪声分析）、运行程序复算、检索外部数据库；limitations 按实际能力更新（能看图但无像素级算法工具）。
- schema 1.1 结构不变（verdict/issues/limitations）；evidence 可引图像页（页码锚点）。

### 6. 缓存与 JSON 兼容

- sha256 幂等缓存键**纳入渲染参数**（dpi/vision 开关/页集）；渲染 PNG 与文本缓存同目录管理。
- `response_format=json_object` 与图像同用**未实测**（探测待决）：实现卡先小样本验证，不兼容则沿用现行提示词约束 JSON 路径。

### 7. 与取证的关系

- 渲染基础设施（render_pages 工具）供 TASK-033 VLM 取证通道复用；主审查视觉与取证 stage 相互独立（取证默认关闭不变）。

### 8. 成本（用户知情裁定）

22 页样本：全页 @150 约 +21.6k prompt tokens（总 token **+47%**）；DPI 100 可降至 +28.5%（识图质量未验证，不作默认）。货币金额按 Paratera 实际账单换算。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 仅渲染图表页（+12.8%） | 漏图风险（纯图像页无图注）；用户选定全页可靠优先 |
| 默认关闭显式开启 | 与用户「让 LLM 真正看到图」意图不符 |
| DPI 200 | token 不增（服务端封顶）只增上传体积，无收益 |
| DPI 100 默认 | 识图质量未验证，小字/细线风险 |
| JPEG 降体积 | 需新增编码依赖，未实测，后续再议 |

## 后果

- 改 pipeline/llm client/prompt/config/cli/env_overrides/cache；新增渲染工具；桌面壳设置增视觉节（041）。
- 分卡串行：**TASK-039**（渲染+client 图像支持+分批+缓存+配置/CLI/env）、**TASK-040**（提示词重写+回退+预算处理+集成测试+真实冒烟）、**TASK-041**（桌面壳视觉设置 UI 与注入）。
- 风险：8 图上限未实测（039 验收验证）；json_object 兼容未测（040 先验证）；多模态输出质量需真实冒烟核验。