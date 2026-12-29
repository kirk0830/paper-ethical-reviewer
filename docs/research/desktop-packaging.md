# Windows 桌面端打包方案调研（论文审查工具）

调研日期：2026-12-29。目标约束：Win10/11 普通科研人员、安装包轻量、内存低、开发维护成本低、成熟稳定；前端实质是"拉起并监控 Python CLI"。

## 1. Tauri 2

- **成熟度**：2.0 于 2024-10-02 发布稳定版，v2 线至今持续维护（官方文档 2026-12 更新）。移动端支持是其 2.x 新增能力。（[Tauri 发布页](https://v2.tauri.app/release/)，2026-12-29 访问）
- **WebView2 依赖**：官方明确"Win10（2018-04 更新/1803）及 Win11 由操作系统分发 WebView2 运行时"，绝大多数目标机器自带。安装器 `webviewInstallMode` 选项：默认 `downloadBootstrapper`（+0MB，需联网）、`embedBootstrapper`（约 +1.8MB）、`offlineInstaller`（约 +127MB，离线推荐）、`fixedVersion`（约 +180MB）。纯离线分发可选 offlineInstaller。（[Windows Installer 文档](https://v2.tauri.app/distribute/windows-installer/)）
- **sidecar 机制**：`tauri.conf.json` 的 `bundle.externalBin` 声明二进制，文件名须带 target triple 后缀（如 `paper-reviewer-x86_64-pc-windows-msvc.exe`，即 PyInstaller 产物重命名）；经 shell 插件从 Rust（`app.shell().sidecar()`）或 JS（`Command.sidecar()`）spawn，stdout 按行收到 `CommandEvent::Stdout` 事件，也可向 stdin 写入。**已知坑**：
  1. 需在 `capabilities/default.json` 声明 `shell:allow-spawn/execute` 权限，且**参数数组必须与 capability 中定义的顺序/校验正则完全匹配**，否则运行被策略拒绝——调试时很迷惑（[sidecar 文档](https://v2.tauri.app/develop/sidecar/)）；
  2. 控制台黑框：sidecar 若是 console 子系统 exe 会闪黑窗，需以 PyInstaller `--noconsole` 构建或设置 `CREATE_NO_WINDOW`（[issue #8591](https://github.com/tauri-apps/tauri/issues/8591)）；
  3. 终止不彻底：Windows 上 `child.kill()` 杀不掉 PyInstaller onefile 派生的子进程树，需自行 `taskkill /T`（[issue #11686](https://github.com/tauri-apps/tauri/issues/11686)）；
  4. 路径含空格/中文：参数必须以数组传递（勿拼接字符串），stdout 需强制 UTF-8。
- **体积/内存**：空壳 NSIS 安装器常 <10MB，空闲内存约 30–50MB（[OpenReplay 对比](https://blog.openreplay.com/comparing-electron-tauri-desktop-applications/)，2025-12）；另有实测多窗口下 Tauri ~172MB vs Electron ~409MB（[gethopp](https://www.gethopp.app/blog/tauri-vs-electron)）。本项目总体积将由内嵌 Python CLI（数十~数百 MB）主导。
- **签名/更新**：NSIS/MSI 均支持 signtool 签名；OV 证书约 $150–300/年，SmartScreen 仍可能警告，EV/信誉积累才消除（[Tauri 签名文档](https://v2.tauri.app/zh-cn/distribute/sign/windows/)、[成本调研](https://dawloom.com/blog/code-signing-certificate-cost/)）。官方 updater 插件支持静态 JSON（GitHub Releases/S3）+ 签名校验，成熟。
- **开发成本**：需 Rust 工具链 + Node 前端两套额外栈；sidecar 胶水代码基本是模板化的，但要为 WebView2、签名、权限模型分别踩坑。前端框架 React/Vue/Svelte 皆可，官方均有模板。

## 2. pywebview

纯 Python 包（BSD-2，2014 年至今仍在发版，5.4 发布于 2025-01，[changelog](https://pywebview.idepy.com/en/CHANGELOG)），Windows 上直接用系统 WebView2（EdgeChromium 后端）。窗口=Python 进程内一个 webview 控件，`js_api` 双向调用，HTML/CSS/JS 写设置页/进度条/日志完全够用（本项目 UI 复杂度低，无需重度前端框架）。拉起与监控 CLI 就是一个 `subprocess.Popen` + 线程读 stdout，无任何跨语言胶水。配合 PyInstaller onedir，空壳 exe + webview DLL 约 20–40MB（估算，未逐版本实测），内存为 Python 进程 + msedgewebview2 子进程，与 Tauri 同量级。风险：核心维护者基本一人，UI 组件生态不如 Tauri/Qt；但功能面小，可控。

## 3. 其他选项简评

- **Electron**：安装器 80–150MB、内存高（自带 Chromium），与"轻量"直接冲突；仅生态最全。
- **PySide6/PyQt6**：Qt 成熟度最高；PySide6 为 LGPL（可闭源动态链接），PyQt6 需 GPL 或商业授权。打包 Qt6 约 +80–150MB，界面用 QWebEngineView 亦可行，但开发效率低于 web 技术且体积不小。
- **Wails v3**：2026-10 正式发布（[中文评测](https://zhuanlan.zhihu.com/p/2099088417279709831)），Go 后端——对纯 Python 团队无收益。
- **Flutter Desktop**：自绘引擎、Windows 支持稳定但桌面属次要平台，Dart 栈对本项目纯属多余。
- **.NET + WebView2**：C#/WinForms+WPF 成熟稳定，但要求团队维护第二语言栈，收益相对 pywebview（底层同用 WebView2）不明显。

## 4. Python CLI 的 Windows 分发

- **PyInstaller**：onedir 优于 onefile——onefile 每次启动解压临时目录，重型依赖实测每次启动 30 秒级（macOS 数据，Windows 因杀软扫描新文件同样有首启开销）；onedir 预热后 ~0.2s（[runcell 实测](https://www.runcell.dev/blog/pyinstaller-vs-nuitka-benchmark)，2026-10-19）。onefile 是杀软误报高发形态（[SO 讨论](https://stackoverflow.com/questions/77257748/pyinstaller-exe-marked-as-virus)、[pythonguis](https://www.pythonguis.com/faq/problems-with-antivirus-software-and-pyinstaller/)）；禁用 UPX 压缩可降误报；签名 exe 同样关键。
- **Nuitka**：产物更小（pandas 单文件 22.6MB vs 35.9MB）但构建时间 5–10 倍，需要 C 工具链，作为进阶优化备选。
- **python-build-standalone / uv**：Astral 维护的可移植 CPython 发行（[博客](https://astral.sh/blog/python-build-standalone)），可随安装包分发"嵌入式 Python + venv"，避开冻结工具的各种坑，代价是目录大、要做路径处理；适合后期演进。
- **本地 OCR**：MinerU 官方说明模型约 2–3GB（[快速入门](https://opendatalab.github.io/MinerU/zh/quick_start/)）；PaddleOCR 3.0 的 PP-OCRv5 模型 <100MB（[技术报告 arXiv:2507.05595](https://arxiv.org/html/2507.05595v1)），但加上 paddle/torch 框架整体会到数百 MB–GB。**结论：OCR 引擎与模型绝不应打进基础安装包**；基础包只做 PDF 文本层提取（pypdf/pdfplumber，几乎零体积），本地 OCR 作为按需下载的插件（安装到 `%LOCALAPPDATA%`），LLM API 审查为核心卖点保持小包。

## 5. 前端与 CLI 通信约定（与壳无关，两方案通用）

- CLI stdout 输出**按行 NDJSON 事件**：`{"event":"progress","stage":"ocr","pct":42}` / `log` / `result` / `error`；人类日志走 stderr。启动时 `sys.stdout.reconfigure(encoding="utf-8")` 或由壳设 `PYTHONUTF8=1`（Windows 默认 GBK 控制台会炸中文）。
- 取消：优先 stdin 写 `{"cmd":"cancel"}`（同步退出），兜底再杀进程树（`taskkill /PID x /T /F`，因 onedir/onefile 都可能有子进程）。
- 退出码：0 成功、1 内部错误、2 参数/文件错误、3 网络/API 失败、130 用户取消；前端只做映射展示，不解析异常文本。
- 并发：默认 CLI 单实例串行（文件锁 `~/.paper-reviewer/lock`），前端排队。

## 6. 对比表

| 方案 | 安装器体积(壳) | 空闲内存 | 技术栈 | 开发成本 | 成熟度 | 许可 |
|---|---|---|---|---|---|---|
| pywebview+PyInstaller | ~20–40MB+CLI | 低(与Tauri同级) | 纯 Python | **最低** | 中(12年历史,单人维护) | BSD |
| Tauri 2+sidecar | <10MB+CLI | ~30–50MB | Rust+前端+Python | 中(三栈+权限/签名坑) | **高** | MIT |
| PySide6 | +80–150MB | 中 | Python+Qt | 中 | 高 | LGPL(仅PySide6) |
| Electron | 80–150MB | 高 | JS+Python | 中 | 高 | MIT |
| Wails v3 | ~10MB | 低 | Go+前端+Python | 高 | 低(v3 新发布) | MIT |
| Flutter Desktop | 数十MB | 中 | Dart | 高 | 中 | BSD |

## 7. 推荐

- **首选：pywebview + PyInstaller onedir**。理由：全项目一种语言，"拉起/监控/取消 CLI"在 Python 内是百行以内的胶水；设置页+进度+日志用静态 HTML 即可；依赖与 Tauri 相同的系统 WebView2，天然轻量、内存低；维护面最小。风险（单人维护、无内置更新器）可用"自写简单更新检查 + Inno Setup 打壳"补足。
- **备选：Tauri 2（shell 插件 spawn sidecar）**。若未来 UI 变复杂（报告预览、多窗口、自动更新、代码签名一条龙）或想彻底规避 pywebview 维护风险，则迁移 Tauri；须预留处理 sidecar 参数策略、黑框、进程树终止、UTF-8 编码四个坑。
- 两者 CLI 侧均用 onedir + NDJSON 事件协议，切换壳时 CLI 零改动。

## 8. 主要参考（均于 2026-12-29 访问）

1. Tauri Sidecar 文档 v2.tauri.app/develop/sidecar/；2. Windows Installer 文档（WebView2 各模式体积）；3. tauri#8591/#11686；4. OpenReplay、gethopp 框架对比实测；5. pywebview changelog（5.4, 2025-01）；6. runcell PyInstaller/Nuitka/cx_Freeze 基准（macOS，机制结论适用、秒数不可照搬）；7. MinerU 快速入门（模型 2–3GB）；8. PaddleOCR 3.0 技术报告 arXiv:2507.05595；9. Astral python-build-standalone 博客；10. Tauri Windows 签名文档与 dawloom 证书成本页。

**不确定项**：pywebview+PyInstaller 空壳体积为社区常见值估算，未做本次实测；Windows 上 onefile 首启秒数与 macOS 数据不同量级，需自测；Tauri 当前精确小版本号未核实（v2 线活跃这一结论已核）。
