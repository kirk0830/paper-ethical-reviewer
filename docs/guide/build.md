# 构建指南（CLI sidecar + 桌面安装包）

本文档说明如何从源码构建 `paper-review.exe`（PyInstaller 单文件）与桌面安装包（Tauri 2 NSIS，内嵌 CLI sidecar）。构建过程不需要任何 API Key 或密钥。

## 1. 产物概览

| 产物 | 路径 | 说明 |
|---|---|---|
| CLI 单文件 exe | `dist/paper-review.exe` | PyInstaller onefile |
| sidecar | `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe` | 按 target triple 命名，不入库 |
| NSIS 安装包 | `desktop/src-tauri/target/release/bundle/nsis/*.exe` | 分发形态，含 sidecar |

安装后 `paper-review.exe` 落在应用安装目录（与主程序同目录），桌面壳的 `find_cli` 第二优先级直接命中，无需额外配置。

## 2. 环境要求

- **Windows 10/11 x64**（本产品仅 Windows 分发）。
- **pixi**：管理 Python 3.12 环境（`pixi.toml`）。
- **Node.js 22 LTS**（`node.exe` / `npm.cmd`）。
- **Rust stable `x86_64-pc-windows-msvc`**（rustup + cargo）。
- **VS Build Tools 2022**（MSVC 链接器 + Windows SDK；Tauri 编译必需）。
- 网络：首次 `pixi install` 与 `npm install` 需要访问 PyPI / npm registry；构建本身离线。

工具链可放在仓库 `.toolchains/`（已被 `.gitignore` 忽略）：`node/node-v*-win-x64/`、`rustup/`、`cargo/`、`vs_buildtools/`。

### 环境变量（bash / Git Bash）

```bash
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
```

可在执行前自检：

```bash
node --version
npm --version
cargo --version
rustc --version
```

## 3. 逐步构建

以下命令均在仓库根目录执行。

### 3.1 准备 pixi 环境

```bash
pixi install
```

`pixi.toml` 已在 `[feature.dev.pypi-dependencies]` 中声明 `pyinstaller`。

### 3.2 构建 CLI 单文件 exe

```bash
pixi run pyinstaller scripts/paper-review.spec --noconfirm \
    --distpath dist --workpath scratch/pyinstaller
```

- 入口脚本：`scripts/pyinstaller_entry.py`（调用 `paper_ethical_reviewer.cli:main`）。
- 打包配置：`scripts/paper-review.spec`（入库），包含：
  - 数据文件 `defaults/default_prompt.md`（内置默认审查提示词）；
  - hidden imports `keyring.backends.Windows`（Windows 凭据管理器 DPAPI 后端）与 `keyring.backends.fail`；
  - `pypdfium2` 的 pdfium 动态库由 PyInstaller 自带的 `hook-pypdfium2` 收集。

产物：`dist/paper-review.exe`（约 38 MB）。

### 3.3 离线冒烟（不联网）

```bash
dist/paper-review.exe --help
dist/paper-review.exe config show
dist/paper-review.exe extract path/to/synthetic.pdf --ocr local --no-cache --out scratch/smoke/out.md
```

`extract --ocr local` 仅走本地 pypdfium2 直提，验证 pdfium 动态库已正确打入 exe。

### 3.4 放置 sidecar

```bash
mkdir -p desktop/src-tauri/binaries
cp dist/paper-review.exe \
    desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe
```

`desktop/src-tauri/tauri.conf.json` 已配置 `bundle.externalBin = ["binaries/paper-review"]`，Tauri 按 target triple 自动匹配并剥离后缀，安装后即为 `paper-review.exe`。

### 3.5 构建 NSIS 安装包

```bash
cd desktop
npm install        # 若已有 package-lock.json 可用 npm ci
npm run tauri build
```

产物位于 `desktop/src-tauri/target/release/bundle/nsis/`。**构建完成后不要在本机运行安装程序**（会写注册表与卸载项）；如需验证请在测试机或虚拟机中安装。

### 3.6 一键脚本

PowerShell 脚本串联上述全部步骤（环境导出、pixi、PyInstaller、sidecar、npm、Tauri 构建并打印安装包路径）：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build-desktop.ps1
```

## 4. onefile 取舍

当前采用 **PyInstaller onefile**：

- 优点：单文件可直接挂 Tauri `bundle.externalBin`；安装后落在应用同目录，`find_cli` 第二优先级（应用 exe 同目录 `paper-review.exe`）直接命中，无需改 Rust。
- 代价：启动时把内嵌依赖（numpy、cryptography、openpyxl、pdfium 等）解压到临时目录，冷启动约 1–3 s；exe 体积约 38 MB。
- 备选：onedir 启动更快，但 `externalBin` 只接受单文件，需把整目录作为 `bundle.resources` 并在 `cli.rs` 的 `find_cli` 增加资源目录候选路径（须补单测）。

## 5. 常见失败与排查

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `cargo` / `node` 找不到或版本不对 | 未导出工具链环境变量或 PATH 顺序不对 | 按第 2 节导出 `RUSTUP_HOME` / `CARGO_HOME` / `PATH` 后重开终端 |
| `link.exe` 未找到、`error: linker ... not found` | 未装 VS Build Tools 或缺 MSVC 组件 | 确认 `.toolchains/vs_buildtools/VC/Tools/MSVC/.../bin/Hostx64/x64/link.exe` 存在，重装 `Microsoft.VisualStudio.Workload.VCTools` |
| exe 运行 `extract` 报 pdfium 库加载失败 | pdfium 动态库未打入 | 确认 `pyinstaller-hooks-contrib` 已安装（`hook-pypdfium2` 可用），或在 spec 中显式收集 `pypdfium2` 二进制 |
| exe 运行报 `No module named 'keyring.backends.Windows'` | hidden import 缺失 | 保留 spec 中的 `hiddenimports` 并重建 |
| `npm run tauri build` 报前端构建失败 / 端口占用 | `vite` 端口 1420 被占用或 `desktop/dist` 并发写入 | 关闭占用进程或等待其它构建结束后重试；`beforeBuildCommand` 仅做构建不启 dev server，端口冲突多见于 `tauri dev` |
| Tauri 报 `externalBin` 文件不存在 | `binaries/paper-review-x86_64-pc-windows-msvc.exe` 未生成或命名不符 | 确认第 3.4 步已复制且 target triple 与本机 Rust host 一致（`rustc -vV` 的 `host:`） |
| NSIS 构建下载工具失败（`timeout: global`） | 网络无法直连 GitHub Release（NSIS / `nsis_tauri_utils.zip`、WebView2 bootstrapper） | 为构建进程设置代理（如 `HTTPS_PROXY=http://127.0.0.1:<port>`）后重试；Tauri 将工具缓存在 `%LOCALAPPDATA%\tauri\`，已缓存时复用 |
| PowerShell 5.1 解析 `build-desktop.ps1` 报语法错误 | 脚本含中文注释，无 BOM 的 UTF-8 被 PS 5.1 按 ANSI 解析 | 脚本已保存为 **UTF-8 with BOM**（勿去掉 BOM）；或改用 pwsh 7 |
| `npm ci` 报 EPERM 或中途失败、node_modules 损坏 | dev server（vite/esbuild，端口 1420）占用依赖文件 | 脚本已内置占用预检（命中即退出并提示停 dev server）；可先跑 `build-desktop.ps1 -PrecheckOnly` 干跑预检；失败后删除 `desktop/node_modules` 重试或改用 `npm install` |

## 6. 安装位置与卸载行为（TASK-035 实测，用户裁定）

- **交互安装器带目录选择页**（NSIS `MUI_PAGE_DIRECTORY`），可浏览选择任意盘符/目录（如 `D:\paper-ethical-reviewer`），缓解 C 盘空间压力；静默安装用 `/S /D=<目录>` 指定。
- **安装向导语言**（v0.1.1 起）：`tauri.conf.json` 配置 `bundle.windows.nsis.languages = ["SimpChinese"]`、`displayLanguageSelector = false`，安装/卸载向导固定简体中文且不弹语言选择框。首次启动桌面端会弹「选择缓存目录」窗口（默认建议非系统盘），缓存目录可在设置页修改。
- 默认安装目录 `%LOCALAPPDATA%\paper-ethical-reviewer`，CLI 配置/缓存位于其子目录 `paper-ethical-reviewer\`（platformdirs 路径）。**默认安装下卸载会连带清除 CLI 配置与缓存**——用户裁定此为期望的「卸载干净」行为，保留不改。
- 审查报告位于 `%APPDATA%\paper-ethical-reviewer\reports\`（Roaming），**不随卸载删除**；安装到其他盘符时 CLI 配置/缓存仍在 C 盘原路径，卸载只清安装目录。
