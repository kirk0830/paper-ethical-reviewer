# TASK-023: 前端——教程面板补充配置网址 + 论文输入卡 PDF-only 提示

- 状态：Accepted
- 依赖：TASK-020（当前前端基线）；与 TASK-022（src/forensics）文件不相交，用户授权并行
- 设计依据：ADR-0007 视觉令牌；ADR-0009 教程三 tab；用户提供的网址（权威，照插）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

两处前端文案补充：① 设置教程三 tab 内插入用户提供的配置网址（DeepSeek 开放平台/base url、PaddleOCR、MinerU）；② 左栏「论文输入」卡内部最 bottom 加一条 PDF-only 版本提示。仅前端文案/样式，不改逻辑/Rust/Python。

## 禁区

不改 `desktop/src-tauri/`、`src/`（Python）、`docs/`（组长维护）、RULES/AGENTS、vite.config/tauri.conf/capabilities；不引入框架/CDN/外链字体；运行时零网络（网址以**纯文本**呈现，不做需 shell 插件的外链跳转）；不 git commit/push；禁止提问；临时文件 scratch/；Google TypeScript Style；tsc --noEmit strict 通过。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 改动 1：教程面板插入网址（`desktop/index.html`）

用户提供的网址（照插，勿改）：
- DeepSeek 开放平台：`https://platform.deepseek.com/`
- DeepSeek base url：`https://api.deepseek.com`
- PaddleOCR：`https://aistudio.baidu.com/paddleocr`
- MinerU：`https://mineru.net/OpenSourceTools/Extractor`

**DeepSeek 两处用「（例如Deepseek：URL）」格式**（用户指定）：
- LLM 面板（`#tutorial-panel-llm`）第 1 步「打开 DeepSeek 开放平台控制台」处插入：`（例如Deepseek：https://platform.deepseek.com/）`。
- LLM 面板第 2 步 Base URL 处插入：`（例如Deepseek：https://api.deepseek.com）`；原「通常以 /v1 结尾」与该示例不一致，改为「以服务商控制台文档为准」（去掉 /v1 结尾的硬性表述，避免与示例矛盾）。
- PaddleOCR 面板（`#tutorial-panel-paddle`）第 1 步「访问 PaddleOCR 官网或百度 AI Studio」处插入网址 `https://aistudio.baidu.com/paddleocr`（括号或自然行文）。
- MinerU 面板（`#tutorial-panel-mineru`）第 1 步「访问 mineru.net」处插入网址 `https://mineru.net/OpenSourceTools/Extractor`。

呈现：网址用 `<span class="tutorial-url">URL</span>` 包裹（纯文本、可复制）；新增 `.tutorial-url` 样式：等宽字体、`user-select:all`（单击全选便于复制）、颜色用 `--text-secondary` 或 `--accent`，不引入外链跳转。其余文案保持。

## 改动 2：论文输入卡 PDF-only 提示（`desktop/index.html` + 必要时 style.css）

在「论文输入」卡（`aria-labelledby="input-title"`）内部最 bottom、`#path-hint` 之后新增一条提示（文案照用户给定）：

> 注意：当前版本（v0.1.0）仅支持 PDF 文件。如果 SI 格式为 Microsoft Word 文档等，请手动转化为 PDF 文件再使用。

- 用 `<p class="hint input-note">…</p>`（或等价 notice 样式），位于卡内 `#path-hint` 之后、`</section>` 之前。
- 样式沿用 ADR-0007 令牌，做成一条克制的「注意」提示（可用 `--text-secondary` 小字，或轻微 warning  tint 以示注意，不刺眼）；窄屏正常换行。
- SI 即补充材料（Supporting Information），面向实验人员保留「SI」措辞即可。

## 验证（同步跑完，返回真实数字）

1. `cd desktop && npm run build` ✓（tsc --noEmit + vite build）。
2. `cd desktop/src-tauri && cargo test`（应仍 40 passed）+ `cargo fmt --check` ✓（未改 Rust，确认不回归）。
3. `npm run dev` + curl 首页 200（验证后关闭）；grep dist 无 mock 残留。
4. 浏览器结构核对：打开设置→教程链接→三 tab，LLM tab 含 platform.deepseek.com 与 api.deepseek.com（「例如Deepseek」格式）、PaddleOCR tab 含 aistudio.baidu.com/paddleocr、MinerU tab 含 mineru.net/OpenSourceTools/Extractor；左栏论文输入卡底部含 v0.1.0 PDF-only 提示。点击级若面板不可用则结构核对并注明缺口。

## 验收标准（组长复核）

build/cargo/fmt ✓；四个网址准确插入对应 tab（DeepSeek 两处为「例如Deepseek」格式）；PDF-only 提示文案与位置正确（论文输入卡内最 bottom）；网址纯文本可复制、零网络；git status 仅前端文件；不回归既有功能。

## 交付报告（≤300 字）

完成事项、文件清单、命令数字、假设与待决、未验证 GUI 项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`npm run build` ✓（index 30.38 kB / CSS 26.62 kB / JS 140.30 kB）、`cargo test` 40 passed ✓、`cargo fmt --check` ✓；dist/index.html 含四网址各 1 次、「例如Deepseek」2 次、v0.1.0 1 次，无 mock 残留。代码审阅：LLM tab 第1步 platform.deepseek.com、第2步 api.deepseek.com 均为「（例如Deepseek：URL）」格式且「通常以 /v1 结尾」已改「以服务商控制台文档为准」；PaddleOCR tab aistudio.baidu.com/paddleocr、MinerU tab mineru.net/OpenSourceTools/Extractor 准确；网址 `<span class="tutorial-url">` 纯文本（等宽+user-select:all+次要色，无外链跳转，零网络）；PDF-only 提示位于论文输入卡内 #path-hint 之后、</section> 之前，文案照用户给定，`.input-note` 用 --warning 左竖线+--warning-bg 淡底克制呈现。git 改动仅 desktop/index.html + style.css（023 范围）。**未验证项**：真实 Tauri 窗口与点击级（tab 切换/单击全选/窄屏/深色观感），由用户运行确认。提交：本次 feat commit。