# TASK-039: 多模态主审查基础——全页渲染 + client 图像支持 + 分批 + 缓存 + 配置/CLI/env

- 状态：Accepted
- 依赖：TASK-038（探测已验收）；ADR-0015（权威）
- 设计依据：`docs/adr/0015-multimodal-main-review.md` §1§2§3§4§6；`docs/research/multimodal-review-probe.md` §5 改动点清单
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

按 ADR-0015 落地多模态基础设施（**提示词重写与真实全链路冒烟属 040，桌面 UI 属 041，本卡不做**）：
1. **渲染工具**（新模块 `render.py`）：pypdfium2 逐页渲染 PNG（DPI 参数化，默认 150），输出 bytes/base64 data URL；纯函数式、可单测（合成 PDF fixture）。
2. **client 图像支持**（`llm/client.py`）：消息 content 支持 parts 数组（text + image_url base64）；纯文本路径完全兼容不回归。
3. **上下文拼装与分批**（pipeline/review）：图像按文档/页码锚点与 Markdown 交错；单请求 ≤`max_images_per_request`（默认 8，硬上限 10）；超出走 map-reduce 按页分批，reduce 汇总；run_meta 记录 vision 参数与批次图像归属。
4. **缓存**：sha256 缓存键纳入 vision 参数（enabled/dpi/页集）；渲染 PNG 缓存与文本缓存同目录管理；vision 开关不同不得串缓存。
5. **配置/CLI/env**：`[vision] enabled=True/dpi=150/max_images_per_request=8`（VisionConfig，extra=ignore 沿用 _Section 模式）；`config set vision.*`；`review --vision/--no-vision`；env_overrides `PAPER_REVIEW_VISION_ENABLED/DPI`。
6. **生成预算**（ADR §4）：核查 client 不传小 max_tokens；`finish=length` 且正文空 → 按可重试错误增大预算重试一次，不静默产出空审查。

## 禁区

不改 default_prompt.md（040）；不改 desktop/（041）；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；**测试禁真实 API**（mock HTTP）；Google Python Style；密钥零落地。

## 现状定位（先读）

探测报告 §5 已列改动点：client.py 消息结构、prompt.py 拼装、review.py 单次/map-reduce、pipeline.py 上下文与缓存、config/CLI/env/桌面。先读这些文件与 tests/README.md、既有缓存实现（extract 缓存键模式）。

## 测试

- unit：渲染尺寸/DPI 参数化（合成 PDF）、base64 格式、content parts 构造、分批边界（8/9/10/11 图）、缓存键 vision 参数区分、VisionConfig 默认/校验、CLI flag、env 覆盖、finish=length 空正文重试。
- integration：mock HTTP 全链路 vision 开/关两态（开→请求体含 image_url；关→与现行一致）；map-reduce 分批请求数与图像归属；回退路径本卡只留接口（040 实现自动回退逻辑）。
- 合成 fixture，tmp_path，httpx.MockTransport，不 mock 被测模块自身。

## 验证（同步跑完返回真实数字）

1. `pixi run ruff check .` / `ruff format --check .` / `pytest -q` 全绿（基线 638，报告新增数）。
2. **8 图真实请求验收探测**（ADR 待决项，≤2 次真实小调用，密钥走既有回退链零经手）：8 张 150DPI 页图同消息发 Paratera 端点，提示词极简（如「按序列出每张图页码」），max_tokens≥3000；记录 HTTP 状态/usage/延迟。失败则降 6 图重试并如实报告，硬上限按实测调整建议。
3. vision 关闭态回归：现有审查流程零变化（mock 集成证明）。

## 验收标准（组长复核）

ruff/fmt/pytest 全绿；渲染/分批/缓存/配置正确；8 图探测有真实结果；纯文本路径零回归；git 范围 src/（render/client/review/pipeline/config/cli/env_overrides/cache）+ tests + pixi（如需）；组长独立复跑测试与渲染探针。

## 交付报告（≤350 字）

完成事项、文件清单、命令真实数字、8 图探测结果、假设与待决（分批策略/缓存布局/重试语义）、未做项（040 提示词与回退、041 桌面）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：ruff ✓、fmt 79 files ✓、pytest **705 passed**（基线 638 + 新增 67，零回归）✓；git 范围 src 7 文件 + render.py 新增 + tests 9 文件（forensics 模块未动，VisionConfig→ForensicsVisionConfig 改名在 config.py 内，测试适配）✓。**组长独立探针**：render_pdf_pages(synth.pdf, dpi=150, pages=[1]) → **1275×1651**（与探测报告一致）、PNG 25.5KB、data:image/png;base64 前缀正确 ✓；vision_cache_key 区分 dpi ✓；config show [vision] enabled=true/dpi=150/max_images_per_request=8 ✓。**8 图真实探测证据核实**（scratch/task039/probe_8images.json）：8 图@150、b64 4.67MB、**HTTP 200、finish=stop**、prompt_tokens 7984、11.695s、模型 DeepSeek-V4.1-Flash-1214、正文 262 字符逐页读出 ✓——ADR-0015 待决「8 图上限」实证通过。**采信假设**：贪心装批（≤8 图且不超预算）；缓存布局 <cache>/render/<pdf_sha>/<dpi>-<key16>/；finish=length 空正文重试一次（默认 6000，已有上限加倍最低 6000）；vision 关闭 run_meta 不新增字段；渲染失败本地降级告警；merge 不带图。**未做**：040 提示词/回退/json_object、041 桌面。提交：<hash 待回填>。