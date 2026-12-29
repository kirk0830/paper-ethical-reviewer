# TASK-010: 安装桌面壳工具链到项目 `.toolchains/`（E 盘）

- 状态：Accepted
- 依赖：无
- 设计依据：ADR-0006；`RULES.md` §5、§7
- 工作目录：`E:\paper-ethical-reviewer`（Windows，bash shell；当前非管理员）

## 目标

在 `E:\paper-ethical-reviewer\.toolchains\`（已被 `.gitignore` 忽略）安装 Tauri 2 开发所需工具链，**不要安装到 C 盘**（VS 安装器少量系统组件与缓存可能仍写入 C 盘，需在报告中如实说明）：

- **Node.js 22 LTS**（portable zip）→ `.toolchains\node\node-v22.<x>-win-x64\`（含 `node.exe`、`npm.cmd`、`npx.cmd`）
- **Rust**（rustup + stable `x86_64-pc-windows-msvc`）→ `RUSTUP_HOME=.toolchains\rustup`、`CARGO_HOME=.toolchains\cargo`（`cargo.exe` 在 `.toolchains\cargo\bin\`）
- **VS Build Tools 2022**（工作负载 `Microsoft.VisualStudio.Workload.VCTools`，`--includeRecommended`）→ `--installPath "E:\paper-ethical-reviewer\.toolchains\vs_buildtools"`（需要管理员权限：UAC 弹窗会出现在用户桌面，请等待用户点击同意，**不要反复弹窗**；安装本身可能耗时 10–40 分钟）

## 步骤提示

1. 创建目录：`mkdir -p .toolchains/node .toolchains/rustup .toolchains/cargo .toolchains/tmp .toolchains/vs_buildtools`；下载与安装期间尽量把 `TMP`/`TEMP` 指到 `.toolchains/tmp`，减少 C 盘占用。
2. Node：从 `https://nodejs.org/dist/latest-v22.x/` 选择 win-x64 zip 下载到 `.toolchains/tmp`，解压到 `.toolchains/node/`。
3. Rust：下载 `https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe` 到 `.toolchains/tmp`，以环境变量 `RUSTUP_HOME=E:\paper-ethical-reviewer\.toolchains\rustup`、`CARGO_HOME=E:\paper-ethical-reviewer\.toolchains\cargo` 运行：
   `rustup-init.exe -y --no-modify-path --profile minimal --default-host x86_64-pc-windows-msvc --default-toolchain stable`
4. VS Build Tools：下载 `https://aka.ms/vs/17/release/vs_BuildTools.exe` 到 `.toolchains/tmp`，从 PowerShell 以管理员身份静默安装（UAC 会弹出，请用户确认；用 `Start-Process -Verb RunAs -Wait` 或后台启动后轮询）：
   `vs_BuildTools.exe --quiet --wait --norestart --nocache --installPath "E:\paper-ethical-reviewer\.toolchains\vs_buildtools" --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended`
   若 `--nocache` 不生效导致缓存写入 C 盘，忽略并在报告说明。
5. 验证（把结果记入交付报告）：
   - `node.exe --version`（v22.x）、`npm.cmd --version`、`npm.cmd view @tauri-apps/cli version`（验证 npm registry 可达）；
   - 用上述 RUSTUP_HOME/CARGO_HOME/env 运行 `cargo --version`、`rustc --version`、`rustup show`（默认 host 为 `x86_64-pc-windows-msvc`）；
   - **链接器实测**：在 `scratch/hello_rs/main.rs` 写 `fn main(){println!("hello");}`，用 `rustc main.rs -o hello.exe` 编译并运行输出 hello（验证 MSVC 链接器与 Windows SDK 可用）。若链接失败，排查 `vswhere`/`link.exe`/`LIB` 并记录使其可用的具体环境变量或 PATH 设置（可把定位方法写清楚），不要跳过。
6. 清理：删除 `.toolchains/tmp` 下已安装完的安装包与临时文件（保留安装结果）；不删除 `.toolchains` 内的工具链本体。

## 交付报告格式（≤ 350 字）

1. 各项安装路径与版本（Node、npm、cargo、rustc、VS Build Tools / cl.exe 路径）；
2. 链接器实测结果；
3. 后续任务（TASK-012）需要的环境变量 / PATH 导出命令（可直接复制的 bash 片段）；
4. C 盘残留说明（哪些组件/缓存仍在 C 盘、约多少空间）、UAC 过程、遗留问题。

## 验收标准（组长复核）

- `.toolchains/node/.../node.exe --version`、`.toolchains/cargo/bin/cargo.exe --version` 可执行；
- `scratch/hello_rs/main.rs` 能以 MSVC 工具链编译并运行成功；
- `git status --short` 干净（`.toolchains/` 已被忽略，`scratch/` 不入库）。

## 禁区

- 不把任何工具链或缓存有意安装到 C 盘（系统组件不可避免的除外，须报告）；不改 `RULES.md`/`AGENTS.md`/`docs/`/`src/`/`tests/`；不 `git commit`；不向任何人提问（**子代理禁止提问**），遇 UAC/网络/依赖问题按最合理方式重试并如实报告。

## 验收记录

- [2026-12-29] 验收：通过。组长复跑确认：Node v22.24.0 / npm 10.9.9（`.toolchains/node/node-v22.24.0-win-x64`）、cargo 1.101.0 / rustc 1.101.0（host `x86_64-pc-windows-msvc`，`.toolchains/cargo/bin`）、VS Build Tools 2022 17.14.47（MSVC 14.44.35207，`cl.exe` / `link.exe` 在 `.toolchains/vs_buildtools/VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/`）；`scratch/hello_rs/hello.exe` 运行输出 `hello`，链接器实测通过；工具链体积约 4.1 GB 均在 E 盘 `.toolchains/`；C 盘因 Windows SDK / Package Cache 等系统组件不可避免占用约 5 GB（已如实报告）；UAC 过程正常，`git status` 干净。

后续任务环境导出：

```bash
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
```
