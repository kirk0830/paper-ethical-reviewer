# TASK-030: 发布基础——PolyForm Noncommercial 许可 + README + PyInstaller sidecar 打包 + 构建脚本/build.md

- 状态：Accepted
- 依赖：TASK-012（桌面壳已就绪）；与 TASK-029 并行（文件不相交，见禁区）
- 设计依据：`docs/adr/0014-release-engineering-about-page.md` §1§2§5（权威）；design.md §10；用户确认：许可证 PolyForm Noncommercial 1.0.0、分发形态为桌面安装包 exe（Tauri NSIS 含 CLI sidecar）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

让仓库具备对外发布的基础：LICENSE（禁商用）、README.md、CLI 可打包为 `paper-review.exe` 并作为 Tauri sidecar 进入 NSIS 安装包、一键构建脚本与构建指南。**本地验证到 NSIS 安装包产物为止；不 push 远程、不在本机运行安装程序。**

## 禁区

- **不碰 `desktop/src/`、`desktop/index.html`**（TASK-029 正在改）；desktop 侧只允许改 `src-tauri/tauri.conf.json`、新增 `src-tauri/binaries/`、`src-tauri/Cargo.toml`（仅打包必需时）。
- 不改 `docs/` 除 `docs/guide/build.md`（本卡交付物）；不改 RULES/AGENTS/design.md/ADR（组长维护）。
- 不改 CLI 业务语义（src/ 只允许新增打包入口脚本，放 `scripts/`）；不动 forensics 模块。
- 不 git commit/push；不 push 到任何远程；禁止提问；临时脚本/中间产物一律 `scratch/`；不写真实密钥。
- **不在本机运行 NSIS 安装程序**（会写注册表/卸载项）；验证到产物存在 + sidecar 独立冒烟为止。
- Google Python Style（scripts/ 内 Python 同样适用）；测试禁真实网络/付费 API。

## 环境

pixi 管理（`pixi run ...`）。桌面工具链在 `.toolchains/`（Node v22.24.0、rustup/cargo、VS Build Tools）；bash 中跑 npm/cargo 前须 export RUSTUP_HOME/CARGO_HOME/PATH——**精确路径与导出方式读 `docs/tasks/TASK-010-toolchain-install.md` 与 TASK-012 卡**，照抄已验证的写法。

## 现状定位（先读）

- `pyproject.toml`：hatchling 后端，**无 license 字段**；`[project.scripts] paper-review = "paper_ethical_reviewer.cli:main"`。
- `pixi.toml`：`[feature.dev.dependencies]` 有 pytest/ruff；**无 pyinstaller**。
- `desktop/src-tauri/tauri.conf.json`：`bundle.active=true`、`targets="all"`、**无 externalBin**；`beforeBuildCommand="npm run build"`。
- `desktop/src-tauri/src/cli.rs` `find_cli`：① `PAPER_REVIEW_CLI` 环境变量 → ② **应用 exe 同目录 `paper-review.exe`**（sidecar 落点）→ ③ dev `.pixi/envs/default/Scripts`。
- `.gitignore`：已忽略 dist/*、scratch/、desktop/src-tauri/target/；**未忽略 binaries/**。
- design.md §10 写「PyInstaller onedir + externalBin」——技术上不一致（externalBin 只挂单文件），ADR-0014 §2 已授权工程裁定，见下。

## 实施内容

### 1. LICENSE + pyproject

- 从官方 https://polyformproject.org/licenses/noncommercial/1.0.0/ 获取 **PolyForm Noncommercial 1.0.0 全文**（可用 WebFetch；若该页给的是渲染版，找其纯文本/markdown 源），逐字保留许可正文，不得改写条款；按许可 Notices 要求附版权行（© 2026 kirk0830）。
- `pyproject.toml` 增 license：优先 SPDX 字符串 `license = "PolyForm-Noncommercial-1.0.0"`（需 hatchling 版本支持 PEP 639，先验证 `pixi run python -m hatchling metadata` 或构建不报错）；不支持则退回 `license = {text = "PolyForm Noncommercial 1.0.0"}`。可加 classifier `License :: Other/Proprietary License`。改完须确认 editable 安装/pytest 不受影响。

### 2. README.md（中文为主）

项目简介（学术论文伦理审查：CLI 核心 + Tauri 桌面壳）、功能特性（discover 分组/本地直提+云 OCR 分层/LLM 结构化审查 schema 1.1/可选 seed 重放数值取证**默认关闭**）、快速开始（pixi 安装、`paper-review config test`、`paper-review review <路径>`、桌面壳 dev）、构建（指向 docs/guide/build.md）、**许可证声明：PolyForm Noncommercial 1.0.0，禁止商业使用**、仓库 https://github.com/kirk0830/paper-ethical-reviewer 与 bug 提交（Issues）、v0.1.0 主审查仅支持 PDF 的说明。不写密钥/凭据示例为真实值。

### 3. CLI 打包（PyInstaller）

- `pixi.toml` dev 环境增 pypi 依赖 pyinstaller（`[feature.dev.pypi-dependencies]`），pixi 锁定安装。
- 入口脚本 `scripts/pyinstaller_entry.py`：调用 `paper_ethical_reviewer.cli:main`（含 `if __name__ == "__main__"` 守卫）。
- **onedir/onefile 裁定**：默认 **onefile**（单文件才能挂 externalBin，find_cli ② 直接命中，无需改 Rust）；代价是启动时临时解压（numpy 体积下约 1–3 s），在 build.md 注明取舍。若 onefile 冒烟失败且无法修复，备选 onedir 整目录作 `bundle.resources` + find_cli 增 resources 候选路径（此时才允许改 cli.rs 并补单测），取舍写入交付报告。
- 注意 hidden imports/二进制：`keyring.backends.Windows`（DPAPI 后端）、pypdfium2 的 pdfium 动态库（pypdfium2 自带 PyInstaller hook，必要时 `--collect-binaries pypdfium2`）、numpy/openpyxl/cryptography 常规收集。spec 或命令行参数固化在构建脚本/`scripts/paper-review.spec`（入库），工作目录 `scratch/pyinstaller/`，产物输出 `dist/`。
- **exe 冒烟（离线）**：`paper-review.exe --help`；`paper-review.exe config show`（或等价只读子命令）；对合成 PDF 跑 `extract`（本地 pypdfium2 直提，不走网络）验证 pdfium dll 打包成功。合成 PDF 用 tests/fixtures 既有工厂或 scratch 内自造。

### 4. Tauri sidecar 配置

- sidecar 命名 `paper-review-x86_64-pc-windows-msvc.exe` 放 `desktop/src-tauri/binaries/`（Tauri 打包时按 target triple 剥离后缀，安装后落在应用同目录）。
- `tauri.conf.json`：`bundle.externalBin = ["binaries/paper-review"]`；`bundle.targets` 由 `"all"` 改 `["nsis"]`（本产品仅 Windows 分发，design.md §10 NSIS）。
- `.gitignore` 增 `desktop/src-tauri/binaries/`（exe 产物不入库）。

### 5. 构建脚本 + docs/guide/build.md

- `scripts/build-desktop.ps1`：一键流程 = 环境导出（照 TASK-010/012 已验证写法）→ pixi 安装 → PyInstaller 构建 CLI → 复制/重命名 sidecar 到 binaries/ → `npm ci`（或 npm install）→ `npm run tauri build` → 打印 NSIS 产物路径。脚本内不写死任何密钥。
- `docs/guide/build.md`：环境要求、逐步命令、产物位置（`desktop/src-tauri/target/release/bundle/nsis/*.exe`）、onefile 取舍、常见失败（工具链 PATH、pdfium dll、vite 端口）。

## 验证（同步跑完，返回真实数字）

1. `pixi run ruff check .` ✓、`ruff format --check .` ✓、`pixi run pytest -q` 全绿（基线 638，pyproject/pixi 改动不得破坏）。
2. PyInstaller exe 三项离线冒烟通过（--help / config 只读 / 合成 PDF extract），报告 exe 体积与 extract 输出摘要。
3. **完整 NSIS 构建成功**：`npm run tauri build`（或构建脚本）产出安装包 exe，报告产物路径与体积；确认 externalBin 配置生效（构建日志含 sidecar）。**不运行安装程序。**
4. 若与 TASK-029 的 vite 构建并发冲突（dist/ 写入竞争），desktop 构建放在本卡**最后一步**，失败则等待重试；仍失败在交付报告注明，不得改 029 的文件。

## 验收标准（组长复核）

LICENSE 为 PolyForm Noncommercial 1.0.0 官方全文 + 版权行；pyproject license 有效；README 要素齐全（禁商用声明/仓库/issues/PDF-only 说明）；ruff/fmt/pytest 全绿；exe 离线冒烟三项通过；NSIS 产物存在且含 sidecar；binaries/ 已 gitignore；git 范围限根文件/scripts/desktop/src-tauri 配置/docs/guide/build.md/.gitignore/pixi；组长独立复跑 exe 冒烟与产物检查。

## 交付报告（≤400 字）

完成事项、文件清单、命令真实数字（pytest 数、exe 体积、NSIS 体积）、假设与待决（onefile/onedir 裁定、license 字段形式、targets 收窄）、未做项（workflow 031、关于页 032、不 push、不装机）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复核：git 范围与卡一致（LICENSE/README/pyproject/pixi.toml+lock/.gitignore/scripts×3/docs/guide/build.md/tauri.conf，未碰 desktop/src）✓；LICENSE 为 PolyForm Noncommercial 1.0.0 官方全文（15 个条款节，末节 Use 定义完整）+ Required Notice © 2026 kirk0830 ✓；pyproject SPDX `license = "PolyForm-Noncommercial-1.0.0"` + license-files ✓；tauri.conf targets=["nsis"] + externalBin=["binaries/paper-review"] ✓；binaries/ 已 gitignore ✓。**独立复跑**：ruff check ✓、fmt 77 files ✓、pytest **638 passed** ✓；exe 三项离线冒烟：--help ✓、config show ✓（无敏感值）、extract scratch/smoke/synth.pdf → backend=pypdfium2/pages=1/quality_ok=true ✓（pdfium dll 打包正确；ctrl.pdf 无文本层离线失败属预期行为）。**产物**：dist/paper-review.exe 39,821,969 B；sidecar paper-review-x86_64-pc-windows-msvc.exe 同体积落 binaries/ 与 target/release/ ✓；NSIS `paper-ethical-reviewer_0.1.0_x64-setup.exe` **40,872,882 B** 存在 ✓；未运行安装程序 ✓。**采信假设**：onefile（externalBin 单文件约束，启动解压代价已录 build.md §4）；SPDX 字符串（hatchling PEP 639 验证生效）；targets 收窄 nsis；NSIS 工具首次 GitHub 下载超时→代理+%LOCALAPPDATA%\tauri 缓存重试成功（build.md 排障表已录，031 CI 参考）。**备注**：本安装包前端为 032 合入前状态（打包机制验证为目的，正式 release 构建将含关于页）；docs/guide/README.md 与 design.md §10 遗留 onedir 表述已由组长修正（ADR-0014 裁定为准）。提交：<hash 待回填>。