# TASK-031: GitHub release workflow（tag v* → windows NSIS 构建 → Releases）

- 状态：Pending（待 TASK-030 验收后派发）
- 依赖：TASK-030（本地已验证的 PyInstaller spec 与 NSIS 构建命令是 workflow 的依据）
- 设计依据：`docs/adr/0014-release-engineering-about-page.md` §3§5（权威）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

新增 `.github/workflows/release.yml`：push tag `v*` 时在 `windows-latest` 上构建含 CLI sidecar 的 NSIS 安装包，并发布到该仓库的 GitHub Releases。**本卡只写 workflow 与静态/本地等价验证；不 push、不打 tag**（发布纪律：用户确认本地调通后才推）。

## 禁区

不改 CLI/前端/Rust 业务代码；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；workflow 不含任何真实密钥（构建无需 API key，GITHUB_TOKEN 由平台注入）。

## 实施要点

- 触发：`on: push: tags: ["v*"]`；`permissions: contents: write`。
- 步骤（以 TASK-030 交付的构建脚本/spec 为准，CI 无 pixi/.toolchains，用等价命令）：
  1. actions/checkout@v4。
  2. actions/setup-python@v5（3.12）→ `pip install -e . pyinstaller`（依赖走 pyproject）。
  3. `pyinstaller scripts/paper-review.spec`（030 固化的 spec，路径须可移植）→ 产物 `dist/paper-review.exe` 复制为 `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe`。
  4. actions/setup-node@v4（Node 22，cache npm，cache-dependency-path desktop/package-lock.json）→ desktop 下 `npm ci`。
  5. Rust：dtolnay/rust-toolchain@stable（msvc 目标，windows-latest 自带 VS Build Tools）+ Swatinem/rust-cache@v2（workspaces desktop/src-tauri）。
  6. desktop 下 `npm run tauri build`（beforeBuildCommand 自动 vite build；bundle targets 已为 nsis）。
  7. softprops/action-gh-release@v2：files 为 `desktop/src-tauri/target/release/bundle/nsis/*.exe`，name 用 tag，generate_release_notes: true。
- 若 030 实际裁定与上述有出入（如 onedir/resources），以 030 验收后的真实构建流程为准调整 workflow，并在交付报告注明差异。

## 验证（返回真实结果）

1. YAML 可解析（python yaml.safe_load）；action 名称/版本、路径、产物 glob 与 030 实际产物逐一核对。
2. **spec 可移植性等价验证**：在 scratch 干净目录用 `pyinstaller scripts/paper-review.spec` 复跑一次（模拟 CI 无 pixi 环境，pip 装的依赖），确认产物 exe 冒烟 --help 通过。
3. 不实际触发 tag push；workflow 首跑为最佳努力，风险写入交付报告。

## 验收标准（组长复核）

workflow 触发/权限/步骤完整；产物路径与 030 实测一致；无密钥；spec 可移植性验证通过；git 范围仅 .github/workflows/（及必要的最小修正）；组长独立 YAML 解析与步骤核对。

## 交付报告（≤300 字）

文件清单、与 030 构建流程的差异、验证真实结果、假设与待决、未做项（不 push/不打 tag/首跑未实测）。