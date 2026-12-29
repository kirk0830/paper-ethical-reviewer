# TASK-035: 装机实测——重建 NSIS（含 032）→ 静默安装 → 真实窗口全链路验证

- 状态：Accepted
- 依赖：TASK-030/031/032（发布基础与关于页已验收）；用户 2026-12-29 授权在本机运行安装程序（写注册表/卸载项）
- 设计依据：ADR-0014 §2§5；docs/guide/build.md；TASK-008 真实冒烟先例（凭据已在 Windows 凭据管理器）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

push 前的最终本地验证：重建含最新前端（029-fix/032）的安装包 → 本机静默安装 → 真实 Tauri 窗口验证 UI 与审查全链路 → 如实报告缺口。**安装后保留不卸载**（供用户日常使用）；验证失败须报告并给卸载指引，不擅自卸载。

## 禁区

不 git commit/push；禁止提问；临时脚本 scratch/；**密钥零显式落地**：不得把 API Key 打印到 stdout/日志/报告/CDP 参数明文（见步骤 4 的两种合规路径）；不改业务代码（发现 bug 只报告，另派修复卡）；不改 docs/（组长维护）；不 push 远程。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 步骤

### 1. 重建安装包（含 032 关于页）
现有 NSIS 产物是 032 合入前构建。跑 `powershell -ExecutionPolicy Bypass -File scripts/build-desktop.ps1`（NSIS 工具已缓存于 %LOCALAPPDATA%\tauri，应不再超时；若下载失败按 build.md 排障设代理重试）。记录新产物路径/体积/时间戳。

### 2. 静默安装与布局核验
Tauri NSIS 支持 `/S` 静默（installMode 默认 currentUser；如需指定目录用 `/D=<path>`，先查 tauri.conf 的 bundle.windows.nsis 配置确认）。运行安装程序 `/S`，等待完成；核验：安装目录含应用 exe 与 **sidecar paper-review.exe 同目录**（find_cli 第二优先级）；卸载注册表项存在（HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{identifier}，只读查询）；记录安装路径与版本。

### 3. 真实窗口 UI 验证（WebView2 CDP）
以 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222` 启动安装版应用（进程级 env，不写文件），用 headless Edge/CDP 客户端连 `http://127.0.0.1:9222` 取页面 target（子代理 032 已有 CDP 经验）。核验：topbar [夜晚/日光模式][关于][设置]、关于模态内容与开/关、提示卡 128px、进度带同行、门控初始 disabled、深色切换。窗口保留可见供用户目检。CDP 不可达则降级：进程存活+窗口标题核验，UI 项注明「安装版未点击级验证，dev 预览已验」。

### 4. 审查全链路（密钥合规，二选一，先读代码定路径）
先读 `src/paper_ethical_reviewer/env_overrides.py` 与 `desktop/src-tauri/src/cli.rs`：确认壳注入 `PAPER_REVIEW_LLM_*` 时**空值是否覆盖**凭据管理器回退。
- **路径 A（空值不覆盖）**：CDP 在设置页只填非密字段（Base URL=https://api.deepseek.com、模型名沿用凭据管理器既有配置对应模型），不填 API Key；输入论文路径（用 TASK-008 真实冒烟用过的论文 PDF，若 scratch/reports 有留存；否则用合成 PDF 走本地直提+真实 LLM），点开始审查→真实 LLM 审查→报告渲染。密钥全程不经手。
- **路径 B（空值覆盖或 A 不可行）**：安装版 sidecar 直接跑真实链路——`<安装目录>\paper-review.exe review <论文路径>`（凭据管理器既有配置，零密钥经手），核验 report.md/json 生成；UI 侧仅验证到门控/设置非密字段，注明「UI 内真实审查未跑，sidecar 真实链路已验」。
- 无论哪条路径：记录事件流/日志关键行、报告 verdict/issues 摘要、耗时。**不得把密钥写入任何输出**。

### 5. 收尾
应用窗口保留；报告安装路径、卸载方式（设置→应用或卸载程序路径）、验证矩阵（每项 通过/降级/失败+证据）、发现的 bug 清单（只报告不修）。

## 验收标准（组长复核）

新 NSIS 含 032（关于页在装机版可见）；安装布局+sidecar 同目录；真实窗口 UI 核验或如实降级；真实链路（路径 A 或 B）有报告产物证据；密钥零落地；组长独立抽查安装目录、进程、报告产物与 CDP 可达性。

## 交付报告（≤400 字）

步骤 1-5 真实数字（产物体积、安装路径、CDP 端口、链路耗时、verdict）、验证矩阵、假设与待决、bug 清单、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted，验证任务；bug 清单另立卡分诊）**。组长独立抽查：安装目录 %LOCALAPPDATA%\paper-ethical-reviewer 含主 exe 3,519,488 B + **sidecar paper-review.exe 39,821,969 B 同目录** + uninstall.exe ✓；HKCU 卸载项 DisplayName/DisplayVersion 0.1.0/InstallLocation ✓；新 NSIS 40,873,560 B（22:21:37，含 032）✓；应用进程 pid 33156 存活 ✓；**report.json 独立读取**：verdict.risk_level=none、issues 0、limitations 6 ✓；报告目录密钥扫描（sk-/bearer/authorization）**0 命中** ✓；scratch/task035 证据齐全 ✓。子代理 CDP 实测采信：topbar 三按钮/关于模态（0 href、Esc/遮罩/关闭、焦点归还）/提示卡 128px/进度带同行/门控初始禁用/深色切换 全过；UI→sidecar「仅解析文本」1.4s 退出 0（106.3KB）；路径 B 安装版 sidecar 真实审查 32s 退出 0（22 页 cache_hit、tokens 39811/5227、Paratera 端点）。**路径 A 失败原因=bug 1**（门控强制 settings.api_key 非空，CLI 回退链在 UI 内不可用）。**采信假设**：DeepSeek 端点 401 因 PARATERA 密钥非 DeepSeek 密钥，UI 设置存 Paratera 地址；PS 5.1 解析失败改 pwsh（bug 2）；npm ci EPERM 改 npm install（bug 3）。**bug 清单**：① 门控阻断凭据回退（设计决策，待用户裁定）；② build-desktop.ps1 无 BOM 致 PS 5.1 解析失败；③ npm ci 遇 dev server 占用 EPERM 且损坏 node_modules；④ 安装目录与 CLI 数据目录嵌套（%LOCALAPPDATA%\paper-ethical-reviewer\paper-ethical-reviewer），卸载会连带删 CLI 配置/缓存（组长 ls 目视确认嵌套存在）。**未做**：卸载测试、UI 内真实审查（受 bug 1 阻断）。提交：<hash 待回填>。

- [2026-12-29] 用户裁定补记：bug 1 选「放宽门控允许回退」→ TASK-037（ADR-0012 修订节）；bug 4 用户裁定**嵌套卸载干净是期望行为，保留不改**，新需求「支持安装到其他盘符」经组长核实 NSIS installer.nsi:238 `MUI_PAGE_DIRECTORY` **已支持**（交互目录选择页 + 静默 /D），已文档化 build.md §6；bug 2/3 → TASK-036 已验收。