# 多模态主审查立项探测报告（TASK-038）

- 日期：2026-12-29
- 探测对象：Paratera MaaS `PARATERA_MAAS_URL`（`https://llmapi.paratera.com/chat/completions`），模型 `DeepSeek-V4.1-Flash-1214`
- 样本论文：`D:/Downloads/0111138v1.pdf`（22 页，478 KB，TASK-008/035 同款既有样本）
- 预算使用：**真实 API 调用 10 次**（9 次生成请求 + 1 次畸形图像请求），全部记账见 `scratch/task038/probe_calls.json`；密钥经 `credentials.py` / 环境变量回退链读取，未打印、未落盘
- 探针脚本：`scratch/task038/render_pages.py`、`scratch/task038/probe_vision.py`（仅 scratch，未改业务代码）

## 1. 结论先行

1. **端点支持视觉输入**：OpenAI 兼容 `/chat/completions` 接受 `content` 数组中的 `image_url`（base64 PNG data URL），返回 HTTP 200；**单消息多图可用**（2 张图同一消息 HTTP 200，图像 token 近似按张数线性累加）。
2. **每次图像 token 实测**（同一短提示词，`prompt_tokens` 差值，usage 无独立图像 token 明细）：
   - DPI 100（850×1100）：约 **596 token/页**；
   - DPI 150（1275×1651）：约 **982 token/页**；
   - DPI 200（1700×2200）：约 **982 token/页**（与 150 相同，服务端疑似对图像尺寸/像素做统一缩放或上限截断）。
3. **识图质量**：DPI 150 第 16 页一次成功返回（`max_tokens=3000`，`finish_reason=stop`）的回答**真实读图且准确**：正确读出 FIG. 8 左右纵轴名称与刻度、横轴范围、圆形/方形两条线分别对应 CPU/内存（该对应关系仅在图内箭头/标记可见，文本层无法区分）、TABLE II 中 N=512 四个数值全部正确，并正确判断图注 10×10 与表格平均迭代数属不同口径而非矛盾。
4. **重要发现——推理模型与 `max_tokens`**：本模型把推理过程计入 `completion_tokens`（`completion_tokens_details.reasoning_tokens`）。`max_tokens=500~700` 的 8 次成功请求（C1–C5、C7–C9）全部被推理耗尽、`content` 为空、`finish_reason=length`；仅 `max_tokens=3000` 的 C10 返回 938 推理 + 374 正文 token。现有 `LlmClient` 不发送 `max_tokens`（走服务端默认），因此 CLI 现有路径不受此坑影响；**多模态改造不得引入过小的 `max_tokens` 上限**，且需识别 `finish_reason=length` 空 `content`。
5. **错误形态**：畸形 base64 图像返回 HTTP 400：`invalid_request_error`，「The image or video data is invalid. Please check the file, URL, or base64 encoding. Error happened to model=DeepSeek-V4.1-Flash-1214」。未观察到“无视觉能力”专属错误（模型确有视觉能力；该分支无法在本端点触发，标注为未实测）。

## 2. 实测矩阵（DPI × 尺寸/体积 × tokens × 延迟）

固定提示词（C1–C4 相同）：`请用一句话描述这张图片的标题或主要内容。`

| 调用 | 页面 | DPI | 像素 | PNG KB | base64 KB | prompt_tokens | 图像 token（差值估） | completion_tokens | 延迟 s | finish |
|---|---|---|---|---|---|---|---|---|---|---|
| C1 纯文本基线 | — | — | — | — | — | 41 | 0 | 60（推理） | 1.157 | length（空正文） |
| C2 | p16 | 100 | 850×1100 | 230.2 | 307.0 | 637 | **596** | 120（推理） | 1.703 | length（空正文） |
| C3 | p16 | 150 | 1275×1651 | 413.2 | 551.0 | 1023 | **982** | 120（推理） | 1.873 | length（空正文） |
| C4 | p16 | 200 | 1700×2200 | 624.1 | 832.1 | 1023 | **982** | 120（推理） | 2.296 | length（空正文） |
| C5 多图（p16+p5@150） | 16+5 | 150 | — | — | 455+551 | 2016 | ≈2×982（加提示词） | 250（推理） | 2.894 | length（空正文） |
| C6 畸形图像 | — | — | — | — | — | — | — | — | 0.643 | HTTP 400 |
| C7 p16 三问 | 16 | 150 | — | — | 551.0 | 1139 | ≈982 | 700（推理） | 4.824 | length（空正文） |
| C8 p16 矛盾问 | 16 | 150 | — | — | 551.0 | 1096 | ≈982 | 500（推理） | 4.049 | length（空正文） |
| C9 p5 识图问 | 5 | 150 | — | — | 455.3 | 1107 | ≈982 | 700（推理） | 5.768 | length（空正文） |
| C10 p16 综合问答 | 16 | 150 | — | — | 551.0 | 1152 | ≈982 | 1312（938 推理+374 正文） | 7.995 | **stop（有正文）** |

补充数据（渲染阶段，`render_pages.py` 纯 stdlib 写 PNG，pypdfium2 逐页渲染总耗时 0.617 s，含 PNG 编码）：

| 页面 | DPI | 像素 | PNG KB | base64 KB |
|---|---|---|---|---|
| p5 | 100 | 850×1100 | 196.3 | 261.8 |
| p5 | 150 | 1275×1651 | 341.5 | 455.3 |
| p5 | 200 | 1700×2200 | 509.3 | 679.0 |
| p16 | 100 | 850×1100 | 230.2 | 307.0 |
| p16 | 150 | 1275×1651 | 413.2 | 551.0 |
| p16 | 200 | 1700×2200 | 624.1 | 832.1 |

说明与限定：
- `usage.prompt_tokens_details` 仅返回 `cached_tokens=0`，**无独立 image_tokens 字段**；上表图像 token 为「含图 prompt_tokens − 同文本纯文本基线 41」的差值估算。
- 延迟随生成 token 数增长（C2–C4 仅生成 120 token 即 1.7–2.3 s；C10 生成 1312 token 为 8.0 s），受图像体积影响很小；图像上传/解析本身约在 0.5–1 s 量级（C6 请求 0.64 s 即返回 400）。
- DPI 150 与 200 的 `prompt_tokens` 完全相同（1023），推测服务端对高分辨率图像做统一缩放/封顶；因此 200 DPI 只增加本地渲染体积与 base64 上传体积，**不增加 token 也不被证明提升识图质量**。

## 3. 端点视觉实证结论

| 项目 | 结论 | 证据 |
|---|---|---|
| `image_url` + base64 data URL | **支持**（`data:image/png;base64,...`） | C2–C5、C10 HTTP 200 |
| 单消息多图 | **支持**（实测 2 张同消息） | C5 HTTP 200，prompt_tokens 2016 ≈ 2×982 + 文本 |
| 图像输入内容部分顺序 | 文本在前 + 图像在后可用 | C2–C5、C10；未测试图文交错顺序 |
| 畸形图像错误 | HTTP 400 `invalid_request_error`，含“image or video data is invalid” | C6 |
| 无视觉能力模型错误形态 | **未实测**（目标模型具备视觉；不可在本端点触发） | — |
| `response_format=json_object` 与图像同用 | **未实测**（探针未启用 JSON 模式） | — |
| 单消息图像数上限 | **未实测**（仅验证 2 张；上限需保守假设） | — |

## 4. 识图抽查质量评估（C10 对照文本层/原图）

C10 输入第 16 页 DPI 150 PNG，问题包含坐标轴/图例/趋势、表格数值、图注矛盾三项。

对照原图与 pypdfium2 文本层，模型回答：
- FIG. 8：左纵轴 `CPU Time (min)` 0–250（步长 50），右纵轴 `Memory (Mb)` 0–500–1000–1500–2000，横轴 `Number of Atoms` 0–8000（步长 2000）——**正确**。
- 曲线归属：带左指箭头的空心圆线为 CPU 时间、带右指箭头的空心方块线为峰值内存——**正确**；该箭头/标记归属只存在于图形中，文本层只抽出坐标轴数字与标签，表明模型确实在“看图”。
- 趋势：随原子数近似线性增长，符合 O(N)——**正确**，与正文“essentially perfect O(N) behavior”一致。
- TABLE II（N=512）：Rc=4Å：CG=4.9、SCF=11.4；Rc=5Å：CG=8.8、SCF=10.1——**四项全对**（与文本层一致）。
- 图注矛盾判断：FIG. 8 图注的 10 SCF × 10 CG 是计时所用代表性步数设定，TABLE II 是实测平均值（8.4–11.5 / 4.3–9.9），量级一致、属不同口径而非矛盾——**与既有文本审查结论一致**，未产生误报。

局限：
- 仅 p16@150 获得完整正文；p5（C9）与 100/200 DPI 的最终识图质量因 `max_tokens` 过小被推理耗尽而**未能评估**。
- 未测试像素级取证、微小字体/公式/图例符号的极限识别能力；报告不得据此声称具备像素级图像取证能力。

## 5. CLI 客户端差距与改动点（只读分析）

### 5.1 `src/paper_ethical_reviewer/llm/client.py`
1. **消息类型**：`chat()` / `_build_payload()` 形参为 `Sequence[Mapping[str, str]]`，`content` 目前只按字符串类型标注；运行期 `dict(message)` 可透传 list，但需改为 `Message = Mapping[str, Any]`（或 TypedDict，`content: str | list[ContentPart]`），并定义 `text` / `image_url` 内容部分类型。
2. **payload**：`_build_payload` 当前原样复制 message，无需额外字段即可工作；但需要确认 `response_format=json_object` 与图像兼容性（401/422 降级逻辑已有，但图像+JSON 模式本身未实测）。
3. **推理模型陷阱**：不发送 `max_tokens` 是当前正确默认；若后续引入 `max_tokens` 配置，必须远大于预期 reasoning_tokens，并在 `_parse_response` 中识别 `finish_reason=length` + 空 `content` 给出更明确错误（当前报“缺少非空 content”）。
4. **错误处理**：图像过大/无效会返回 400；若网关返回 413（payload 过大），当前无自动降批处理，需在调用侧按图像数/字节数拆批或重试降级。
5. **超时**：图像多页调用可能更慢，现有 `timeout_s=600` 暂无需调整。
6. **usage**：建议读取并透出 `completion_tokens_details.reasoning_tokens` 与 `prompt_tokens_details`（若有图像明细），便于报告统计。

### 5.2 `src/paper_ethical_reviewer/llm/prompt.py`
1. `PaperDocument` 增加页面图像字段（如 `images: tuple[PageImage, ...]`，含 `page_no` / `sha256` / `png_bytes` 或 data URL），保持 `<!-- page: N -->` 锚点与图像页码一一对应。
2. `build_messages()` 返回类型由 `list[dict[str, str]]` 改为多模态消息结构；user `content` 改为 `[text, image_url, ...]` 列表，并按页锚点插入图像（或统一在文本后附“页码→图像”清单）。
3. **能力边界提示词**：`SYSTEM_PROMPT` 与 `defaults/default_prompt.md` 明确写着“不提供原始图像像素/不得声称看过图”，启用视觉后必须改写为“已提供渲染页图，可描述图中坐标轴/图例/趋势，但仍不得声称做像素级取证或复算”，并按审核模式动态切换。
4. **token 估算**：`estimate_tokens` 只处理文本；需新增图像 token 估算（实测 100 DPI≈596、150/200 DPI≈982，可按页数×档位常数或按分辨率保守估算），并计入 `ReviewEngine._fits_single()` 与 `_chunk_budget()`。

### 5.3 `src/paper_ethical_reviewer/llm/review.py`
1. `_fits_single()` / `_chunk_budget()` 需扣除图像 token 预算，否则 22 页文本（现有 38,234 prompt tokens）+ 22 图（21,604 tokens）虽仍 <128k，但需防止长 SI 场景溢出。
2. **map-reduce 图像归属**：`_chunk_markdown()` 按标题/页锚点切分文本，当前返回纯字符串列表，会丢失“哪一页配哪些图”。需改为返回带 `images` 的 `PaperDocument` 块，或按页锚点把页面图像绑定到包含该页锚点的块；切分跨页章节时避免图像重复或漏挂，图像不得进入纯文本 merge 调用。
3. `_review_chunk()` 的修复重试（repair_messages）需保留原始多模态消息结构（当前 `[*messages, assistant, user]` 可兼容，但 `client.chat` 类型需放宽）。
4. `_RunState` / `ReviewMeta` 统计可增加图像张数、图像 token 估算与渲染参数，供报告溯源。

### 5.4 `src/paper_ethical_reviewer/pipeline.py`
1. 抽取后新增渲染步骤：pypdfium2 `page.render(scale=dpi/72)` → PNG/JPEG data URL；渲染失败时降级纯文本并记 limitation。
2. **缓存键是否含渲染参数**：现有缓存只有抽取缓存（键 `pdf_sha256 + backend + version`），**没有审查结果缓存**；若为页面图像新增缓存，键必须包含 `pdf_sha256 + 页码 + dpi + 图像格式/压缩参数 + pypdfium2 版本`，否则换 DPI 会错误复用旧图。
3. `report.json` 的 `run` 元信息新增视觉参数：`vision_enabled`、`dpi`、`max_images_per_call`、图像张数、图像格式，以及提示词/配置哈希（现有 `prompt_sha256` 不覆盖渲染参数）。
4. 同一 LLM 端点/模型即可承担视觉（无需 ADR-0011 另设 `forensics.vision` 端点）；ADR-0011 “DeepSeek 主端点无视觉”的陈述需按用户纠正与本次实测更新。

### 5.5 配置 / CLI / 桌面壳 / 测试
1. `config.py`：新增视觉配置节（建议 `llm.vision.enabled`、`dpi`、`max_images`、`format`），校验 DPI 白名单与上限；`_STR_KEYS/_INT_KEYS` 与布尔键登记。
2. `env_overrides.py`：新增 `PAPER_REVIEW_VISION_*` 会话覆盖（供桌面壳注入），沿用现有优先级链。
3. `cli.py`：新增 `--vision/--no-vision`、`--vision-dpi` 等覆盖参数；`config set` 支持对应键。
4. 桌面壳（后续任务）：设置页增加视觉开关/DPI；当前 Tauri 侧只需透传环境变量，不在本探测范围。
5. `report.py`：`report.md` 展示视觉参数与图像数量；limitations 中区分“已看渲染页图”与“未做像素级取证”。
6. 测试（不得新增真实 API 测试）：MockTransport 校验 messages 含 `image_url` 内容部分；用自造/合成 PDF 测试渲染尺寸、token 估算、缓存键含 DPI；测试 `finish_reason=length` 空 content 错误；测试多图分批与降级。

## 6. 推荐参数（供 ADR-0015 讨论给用户确认）

| 参数 | 推荐值 | 依据 / 说明 |
|---|---|---|
| **DPI 档位** | **默认 150**（可选配置 100/150/200；不建议默认 200） | 150 与 200 的 prompt_tokens 相同（982/页），但 150 的 base64 体积约小 25–35%；DPI 100 仅约 596 token/页，可作低配，但本次未验证 100 的最终识图质量 |
| **单次调用图像数上限** | **默认 8 张/请求（硬上限 10）** | 仅实测 2 张同消息成功；150 DPI 每页 base64 约 0.45–0.55 MB，8 张约 4 MB、10 张约 5.5 MB，控制在常见网关请求体限制内；22 页论文按 8 张/批约 3 次调用，超出走 map-reduce 按页分批 |
| **默认开关** | **默认开启（按用户裁定“让 LLM 真正看到图”）**，提供 `--no-vision` / 配置关闭 | 端点与模型已验证支持视觉；若服务端对图像返回 400/413 或模型不支持，自动回退纯文本一次并在 limitations 记录原因；Text-only 仍可作降级路径 |
| **渲染范围建议** | 默认全部页面；可选优化“仅含图/表页” | 本样本 22 页中仅 6 页含 FIG./TABLE（p3/4/5/8/15/16）；仅这 6 页时图像 token 约 5.9k，成本显著低；但默认全页更简单可靠，是否只渲染图表页留待 ADR 定 |
| **图像格式** | PNG（本次验证格式）；后续可评估 JPEG 降体积 | 150 DPI PNG 0.34–0.41 MB/页，base64 后 0.46–0.55 MB/页；JPEG 可减小上传体积但需新增编码依赖（Pillow 或外部工具），本次未实测 |
| **max_tokens 策略** | 不设小上限；保持不传（服务端默认）或 ≥3000 | 推理 token 计入 completion；C1–C9 设 500–700 时全部被推理耗尽并返回空正文（finish=length），C10 设 3000 才得到完整回答（推理 938 + 正文 374） |

### 每篇成本估算（token 口径；货币单价未获取，需按 Paratera 实际计费换算）

基线（TASK-008 同一 22 页论文，纯文本审查实测）：`prompt_tokens=38,234`，`completion_tokens=7,772`，总 46,006，耗时 27.1 s（source: `reports/0111138v1_d48098a0/report.json`）。

| 方案 | 图像 token/页 | 22 页新增 prompt tokens | 估算总 prompt | 估算总 tokens | 相对基线总 token 增幅 |
|---|---|---|---|---|---|
| 纯文本（基线） | 0 | 0 | 38,234 | 46,006 | — |
| 全页 @100 DPI | 596 | 13,112 | 51,346 | 59,118 | **+28.5%** |
| 全页 @150 DPI | 982 | 21,604 | 59,838 | 67,610 | **+47.0%** |
| 全页 @200 DPI | 982 | 21,604 | 59,838 | 67,610 | **+47.0%**（且上传体积更大） |
| 仅含图/表页（6 页）@150 DPI | 982 | 5,892 | 44,126 | 51,898 | **+12.8%** |

- 以上未计 completion 可能的小幅上升（多模态问题可能增加输出，C10 正文 374 tokens；整篇输出仍受服务端默认上限约束）。按 prompt 单价换算：全页 @150 每篇约增加 **2.16 万 prompt tokens**；若全页 @100 则增加约 **1.31 万 prompt tokens**。
- 上传体积：全页 22 张 @150 DPI 约 10–12 MB base64 JSON；分 3 批（8/8/6）可控制在每请求约 4–5 MB。
- 延迟：单页含约 1k 图像 token 的简单问答约 2 s；整篇审查延迟增量需按新增生成 token 与批次数估算（预计每篇增加数秒到十余秒，取决于输出长度与模型推理）。

## 7. 假设与待决

1. **模型名来源**：CLI 配置为空时 `config.py`/环境变量未提供模型名，探针按任务卡与 ADR-0005 记录使用 `DeepSeek-V4.1-Flash-1214`；端点 `PARATERA_MAAS_URL` 与密钥走既有回退链（密钥来自 `credentials.py`：`PAPER_REVIEW_LLM_API_KEY` → keyring → `OPENAI_API_KEY` → `PARATERA_QIAO_API`）。
2. **图像 token 为差值估算**：服务端未返回图像 token 明细；DPI 150 与 200 差值相同推测为服务端缩放/封顶，具体内部分辨率公式未验证。
3. **单请求图像数上限未实测**（仅 2 张）；8/10 张上限为按体积与常见网关限制的保守推荐，需 ADR 或后续验收验证。
4. **DPI 100 识图质量、p5 页面识图质量未验证**：C9 等请求因 `max_tokens` 小于推理 token 被截断且正文为空；不代表模型不能读，只代表该预算下未产出正文。
5. **未测项**：`response_format=json_object` 与图像同用、图文交错顺序、JPEG 上传、超过 2 张同消息、像素级图像取证、不同模型/端点视觉能力。
6. **成本货币金额待确认**：仓库无 Paratera 单价资料；本报告只给出 token 增量与相对增幅，需组长/用户按实际账单单价换算。
7. 探针使用独立 httpx 调用而非 `LlmClient`，以避免修改业务代码并精确控制 `max_tokens`；端点 URL 构造与 `LlmClient` 一致（`base_url.rstrip('/') + '/chat/completions'`）。

## 8. 原始数据路径

- 探针调用记录：`scratch/task038/probe_calls.json`（10 条，含 usage/延迟/正文）
- 探针可读摘要：`scratch/task038/probe_summary.txt`
- 渲染图：`scratch/task038/pages/p{5,16}_dpi{100,150,200}.png`
- 基线审查报告：`reports/0111138v1_d48098a0/report.json`
