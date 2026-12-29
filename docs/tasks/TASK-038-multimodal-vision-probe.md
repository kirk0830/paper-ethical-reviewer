# TASK-038: 多模态主审查立项探测——端点视觉能力实证 + 页面渲染与图像 token 成本实测

- 状态：In Progress
- 依赖：无（立项探测；用户 2026-12-29 裁定「立项，让 LLM 真正看到图」，并纠正：DeepSeek-flash 已有视觉能力）
- 设计依据：用户裁定（本卡）；ADR-0011 §4 通道 4 渲染经验（pypdfium2 高 DPI）；TASK-008 真实冒烟先例
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

为「多模态主审查」（渲染论文页图 → 视觉 LLM 真正看图审查）定 ADR 参数提供**实测依据**：
1. **端点视觉实证**：Paratera MaaS（`PARATERA_MAAS_URL`，模型 DeepSeek-V4.1-Flash-1214）OpenAI 兼容 `/chat/completions` 是否接受 `image_url`（base64 data URL）内容部分；单消息多图是否支持；无视觉能力时的错误形态。
2. **渲染质量与成本**：pypdfium2 把真实论文页（用 035 审查过的 22 页 PDF，scratch/reports 有留存路径；找不到就用 scratch 既有 PDF）渲染为 PNG，DPI 100/150/200 三档：图像尺寸、base64 体积、模型侧 image tokens（响应 usage 若含图像 token 明细则记录；否则用响应 usage.prompt_tokens 差值估算）、单次调用延迟。
3. **识图能力抽查**：取一页含图表的页图，问模型「描述图中坐标轴/图例/数据趋势」，核验回答是否真实读图（对照该页文本层内容）；再问一个图注矛盾类问题试水。
4. **CLI 客户端差距**：读 `llm/client.py` 与上下文拼装（pipeline），列出支持 image 内容部分所需改动点（消息结构、map-reduce 分段时图像归属、缓存键是否含渲染参数）。

## 禁区

**密钥零经手零落地**：用 `credentials.py` 既有回退链取密钥（环境变量 PARATERA_QIAO_API），不得打印/写入任何输出；**真实调用 ≤10 次小请求**（探测预算，max_tokens 限小）；不改业务代码（只读+scratch 探针脚本）；不改 docs/ 除交付报告 `docs/research/multimodal-review-probe.md`；不 git commit/push；禁止提问；测试套件不得新增真实 API 测试。

## 环境

pixi 管理；探针脚本 scratch/task038/；HTTP 用 httpx（既有依赖）。端点/模型/密钥全走 CLI 既有配置回退链（config 为空→PARATERA_MAAS_URL/PARATERA_QIAO_API），不得硬编码。

## 交付报告（docs/research/multimodal-review-probe.md + ≤350 字摘要）

实测矩阵（DPI×体积×tokens×延迟）、视觉实证结论（支持/不支持/多图/错误形态）、识图抽查质量评估、CLI 改动点清单、**推荐参数**（DPI 档位、单次图像数上限、默认开关建议、成本估算每篇）供组长写 ADR-0015 给用户确认。假设与待决如实列出。