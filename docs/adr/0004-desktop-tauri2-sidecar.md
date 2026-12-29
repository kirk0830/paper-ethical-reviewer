# ADR-0004: 桌面壳采用 Tauri 2 + sidecar，CLI 用 PyInstaller onedir 分发

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §10；ADR-0001；`docs/research/desktop-packaging.md`

## 背景

- 需要为 Windows 10/11 科研人员提供轻量、成熟的桌面程序，且实质操作是拉起并监控 Python CLI。
- 调研推荐 pywebview + PyInstaller onedir（纯 Python 栈、成本最低）；用户评估后选择 Tauri 2 + sidecar。
- Tauri 2 已知坑：sidecar 参数需在 capabilities 中声明且按数组传递、黑框控制台窗口、子进程树终止不彻底、UTF-8 编码。

## 决策

- 桌面壳采用 **Tauri 2**（WebView2，安装器壳 <10MB），通过 `bundle.externalBin` 挂载 sidecar `paper-review.exe`。
- Python CLI 用 **PyInstaller onedir** 分发（不用 onefile，降低启动开销与杀软误报），产物按 target triple 重命名。
- 壳通过 `paper-review review ... --events -` 启动 CLI 并读取 NDJSON 事件流；取消优先向 stdin 写 `{"cmd":"cancel"}`，兜底 `taskkill /PID <pid> /T /F`。
- 设置页通过 `paper-review config set` 与 `config set-key --stdin` 写配置与凭据管理器，不在前端重复实现。
- 基础安装包只含轻量 CLI；OCR 引擎与模型不进包，本地 OCR 作为后期插件按需下载。
- 壳的开发在 CLI 跑通之后进行。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| pywebview + PyInstaller onedir | 调研推荐、成本最低；用户选择 Tauri 2 |
| Electron | 安装包 80–150MB、内存高，与轻量目标冲突 |
| PySide6 / PyQt6 | 体积 +80–150MB，开发效率低于 Web 技术 |

## 后果

- 需维护 Rust + Web 前端 + Python 三套栈，开发时注意 WebView2 安装模式、权限声明、签名与 SmartScreen。
- CLI 侧协议独立于壳，CLI 先行开发不受影响。
