# ADR-0014: 发布工程（PolyForm Noncommercial 许可 + README + PyInstaller sidecar 打包 + tag release workflow）与关于页

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0004（Tauri sidecar）、ADR-0007（topbar 视觉）；design.md §10（PyInstaller onedir + NSIS）；TASK-030/031/032
- 用户确认（2026-12-29）：远程仓库 https://github.com/kirk0830/paper-ethical-reviewer ；许可证选 PolyForm Noncommercial 1.0.0（禁商用）；release 构建桌面安装包 exe（Tauri NSIS 含 CLI sidecar）；topbar 右上改 [夜晚/日光模式][关于][设置]，关于页给仓库链接并提示提交 bug 到 issue；**本地调通测试无误后再 push**（暂不推）。

## 决策

### 1. 许可证与 README

- **LICENSE**：PolyForm Noncommercial 1.0.0 全文（禁止商业使用，允许个人/研究/非营利使用、修改、分发，须保留许可与版权声明）。pyproject.toml license 字段同步。
- **README.md**：项目简介（学术论文伦理审查工具，CLI 核心 + Tauri 桌面壳）、功能特性（文本抽取/云 OCR/LLM 审查/可选 seed 重放取证）、安装与使用（证书导入/配置）、构建（pixi + PyInstaller + Tauri）、许可证声明（非商用）、仓库链接与 bug 提交（issues）、开发者署名。中文为主。

### 2. CLI 打包与 sidecar（design.md §10 落地）

- PyInstaller 把 CLI 打成 `paper-review.exe`。**onedir vs onefile 工程裁定**：externalBin 适配单文件（onefile 简单但启动慢/临时解压）；onedir 须整目录作 resources 并由 find_cli 指向。子代理调研后选定可行方案并**本地验证产出 NSIS 安装包**（默认倾向 onefile 挂 externalBin，或 onedir 作 resources，以能跑通为准，注明取舍）。
- sidecar 按 target triple（x86_64-pc-windows-msvc）命名挂 `bundle.externalBin`（或 resources）；安装后 `paper-review.exe` 落在应用同目录，供 `find_cli` 第二优先级命中。
- 构建脚本（如 `scripts/build-desktop.ps1` 或 pixi task）：PyInstaller CLI → 放置 sidecar → `npm run tauri build`（NSIS）。
- `docs/guide/build.md`：完整构建步骤（环境/PyInstaller/sidecar/Tauri/产物）。

### 3. GitHub release workflow

- `.github/workflows/release.yml`：触发 `push tags: v*`；runner `windows-latest`；步骤：checkout → setup Node → setup Rust（stable-msvc）→ setup Python/pixi → PyInstaller 构建 CLI sidecar → `npm ci` + `npm run tauri build`（NSIS）→ 上传安装包到 GitHub Releases（softprops/action-gh-release 或等价，tag 名作 release 名）。
- 产物：NSIS 安装包 exe（含 sidecar）。workflow 以本地验证过的构建命令为准；首次 tag push 实测前为最佳努力。

### 4. 关于页与 topbar（修订 ADR-0007 topbar）

- topbar 右上三按钮：**[主题切换（夜晚模式/日光模式）][关于][设置]**。主题按钮文案随当前态显示（如浅色态显示「夜晚模式」表示可切到深色，深色态显示「日光模式」；图标 moon/sun 配合），aria-label 明确。
- **关于模态**：点击「关于」弹出，含项目名/简介、GitHub 仓库链接（https://github.com/kirk0830/paper-ethical-reviewer ，纯文本可复制，零网络不外跳）、提示「发现 bug？欢迎到仓库 Issues 提交」（附 issues 链接文本）、许可证（PolyForm Noncommercial 非商用）、开发者署名。焦点陷阱/Esc/遮罩关闭/焦点归还沿用现有模态模式。

### 5. 发布纪律

- **暂不 push**：本地调通、测试无误后由用户确认再 push 到远程并打 tag 触发 release。
- 不提交密钥/凭据；workflow 不含真实密钥（构建无需 API key）。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| CC BY-NC / BY-NC-SA | 偏内容创作，软件专利/源码条款弱；用户选定 PolyForm Noncommercial |
| 仅构建 CLI exe | 用户选定桌面安装包（含 sidecar）为分发形态 |
| 立即 push | 用户要求本地调通测试后再推 |
| 关于页外链跳转 | 运行时零网络、无 shell 插件，纯文本可复制 |

## 后果

- 新增 LICENSE/README/build.md/scripts/build-desktop/.github/workflows/release.yml；改 pyproject license、tauri.conf bundle、topbar/关于模态（前端）。
- 打包（PyInstaller sidecar）为新增实现，须本地验证 NSIS 产物；workflow 首 tag 前最佳努力。
- 分卡：TASK-030（许可/README/打包/构建脚本/build.md）、TASK-031（workflow）、TASK-032（关于页+主题文案，029 后）；取证 VLM/桌面 UI 顺延。