# TASK-042: 重建安装包并重装验证（带 037/040/040-fix/041 全部修复）

- 状态：Accepted
- 依赖：TASK-037/040/040-fix/041（全部已验收）
- 设计依据：ADR-0014 §2（构建）、ADR-0015（多模态）、ADR-0012 修订（门控）；docs/guide/credentials-and-gating.md、docs/guide/build.md
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

用户桌面安装版仍是 035 时期构建（exe 时间戳 22:21:24，早于 037 门控修复 22:34:01），旧严格门控误报「未配置」。重建 NSIS（含全部最新修复与多模态）→ 静默升级安装 → 真实窗口核验门控/视觉设置/真实审查。

## 禁区

不改业务代码（发现 bug 只报告）；不 git commit/push；禁止提问；密钥零经手零落地；临时脚本 scratch/；**不杀 dev server**（1420 上用户页面在用）；安装后保留不卸载。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 步骤

1. **重建**：先 `build-desktop.ps1 -PrecheckOnly`；若 dev server 占用致预检命中，**走手动等价步骤**（node_modules 已健康，跳过 npm ci）：pixi 环境 PyInstaller spec → dist/paper-review.exe 复制为 desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe → `npm run tauri build`（beforeBuildCommand 自动 vite build，不需停 dev server）。NSIS 工具已缓存。记录新产物体积/时间戳/sha256。
2. **升级安装**：若旧安装版进程在跑（tasklist 查 paper-ethical-reviewer.exe，安装目录路径者），先结束该进程（用户已授权升级；**勿动 dev/其他 node 进程**）；`/S` 静默安装覆盖；核验 exe 时间戳更新、sidecar 与 dist sha256 一致、卸载项版本 0.1.0。
3. **CDP 核验**（WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222 启动安装版）：设置「视觉审查」节默认开/150；门控——settings url/key 空+有模型 → **黄灯回退文案+开始审查 enabled**（037 生效核心证据）；关于模态/提示卡 128px/进度带同行不回归。
4. **真实审查（廉价）**：2 页合成 PDF（scratch 既有或 040-fix 用过的 two_page_synth）vision 开跑全链路 → 报告生成、limitations 无「仅部分页面」伪影、run_meta.vision 在位。记录 tokens/耗时。真实 22 页论文留给用户自跑（040 已验）。
5. 窗口保留可见供用户目检；报告验证矩阵与安装路径。

## 验证（返回真实数字）

新 NSIS 体积/时间戳/sha256；安装 exe 时间戳 > 037 提交时间；sidecar sha 一致；CDP 门控黄灯+enabled 截图或 DOM 证据；审查报告路径/verdict/tokens/耗时；limitations 伪影 0 命中。

## 验收标准（组长复核）

安装版含全部修复（时间戳+CDP 门控黄灯为证）；视觉设置节在位；真实审查跑通且伪影 0；密钥零落地；组长独立抽查安装目录/进程/报告/CDP。

## 交付报告（≤350 字）

步骤 1-5 真实数字、验证矩阵、假设与待决、bug 清单（只报告）、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立抽查：安装 exe 时间戳 **23:23:14 > 037 提交 22:34:01** ✓；sidecar sha256 前缀 **0DA6496D == dist** ✓；NSIS 40,906,805 B（23:23）✓；应用进程 PID 38848 存活 ✓；**报告独立读取**：verdict medium/5 issues/8 limitations、伪影（仅部分页面/未提供全文/仅分别提供）**0 命中** ✓；run.vision={enabled:true, dpi:150, images:2, batches pages[1,2]} ✓。**组长目检截图**（scratch/task042/03-gating-yellow.png）：安装版 topbar [夜晚模式][关于][设置]、模型 DeepSeek-V4.1-Flash-1214 已选、状态栏**黄点「Base URL/API Key 未填：将回退系统凭据/环境变量」**、进度带标题步骤同行 ✓——用户所报旧门控误报问题消除。**采信子代理实测**：预检命中 dev server 改手动等价步骤（未杀 dev server）；旧进程未运行直接 /S 覆盖；CDP 视觉节默认开/150、开始审查 enabled、提示卡 128px、关于模态、控制台 0 错；UI 全链路真实审查 132.99s（tokens 15230/22988、single 模式 2 图）；密钥零落地（settings.dat 未改写）。**bug 清单**：无。**未做**：22 页真实论文留用户自跑、卸载未执行。提交：<hash 待回填>。