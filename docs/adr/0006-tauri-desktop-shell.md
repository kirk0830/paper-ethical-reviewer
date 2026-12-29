# ADR-0006: Tauri 2 桌面壳：界面结构、加密设置与 CLI 会话环境变量注入

- 状态：Accepted
- 日期：2026-12-29
- 关联：`docs/design.md` §8、§10；ADR-0004；TASK-010、TASK-011、TASK-012

## 背景

- 用户已选定 Tauri 2 + sidecar 方案（ADR-0004）；CLI 是唯一业务核心。
- 需要 Windows 桌面 UI：主页面选择论文路径，点击「解析」「审查」按钮；「设置」是一个按钮，点击弹出设置小页面（模态）。
- base url、api key、model name 由用户提供；点击解析/审查时，**以环境变量注入 CLI 子进程**的方式启动。
- 用户可选择在 settings 中把 base url 与 api key **加密保存**为持久化文件（位于 `%APPDATA%`）；启动时若文件不存在则创建。
- reasoning effort 以 **checkbox 多选组**维护"支持的档位"（`low, medium, high, xhigh, max`），并可指定本次使用的档位；"支持的模型"为可编辑列表，均需保存。
- 当前环境：WebView2 运行时已装；Rust / Node / MSVC Build Tools 缺失，用户要求工具链安装到项目目录（E 盘）而非 C 盘。

## 决策

1. **工程位置**：`desktop/`（Vite + TypeScript 前端，vanilla TS；`desktop/src-tauri/` Rust 后端），使用官方 `@tauri-apps/cli` 与 `tauri-plugin-dialog`（文件/文件夹选择）。
2. **CLI 进程管理**：Rust 后端用 `std::process::Command` 直接 spawn CLI（不经 shell 插件）：`CREATE_NO_WINDOW` 防黑框；stdout 按行读 NDJSON 转发为 Tauri 事件；stderr 按行转发为日志事件；取消优先 `taskkill /PID <pid> /T /F` 杀进程树，兜底关闭句柄。
3. **CLI 定位顺序**：环境变量 `PAPER_REVIEW_CLI` → 打包 sidecar（exe 同级）→ 开发回退 `<repo>/.pixi/envs/default/Scripts/paper-review.exe`；都找不到时报错并提示。
4. **启动参数与注入**：
   - 解析：`extract <pdf> --out <reports>/extract/<stem>.md`；审查：`review <path> --out <reports> --events -`。
   - 子进程继承父环境，额外注入（仅非空值设置）：`PAPER_REVIEW_LLM_BASE_URL`、`PAPER_REVIEW_LLM_API_KEY`、`PAPER_REVIEW_LLM_MODEL`、`PAPER_REVIEW_LLM_REASONING_EFFORT`，并设 `PYTHONUTF8=1`。
   - `reports` 根目录 = `%APPDATA%\paper-ethical-reviewer\reports`。
   - CLI 侧优先级（TASK-011）：命令行参数 > `PAPER_REVIEW_LLM_*` 环境变量 > `config.toml` / 凭据管理器 / 服务商环境变量（`PARATERA_*`、`PADDLE_OCR_*` 等）。api key 不经命令行参数传递。
5. **加密设置**：`%APPDATA%\paper-ethical-reviewer\settings.dat`，内容为 Windows DPAPI（`CryptProtectData`，当前用户绑定）加密的 UTF-8 JSON：
   ```json
   {"base_url": "", "api_key": "", "models": ["DeepSeek-V4.1-Flash-1214"],
    "selected_model": "DeepSeek-V4.1-Flash-1214",
    "supported_efforts": ["low", "medium", "high", "xhigh", "max"],
    "selected_effort": ""}
   ```
   - 启动时文件不存在 → 创建默认内容的加密文件；解密失败 → 原文件改名 `settings.dat.corrupt-<时间戳>` 备份后重建默认。
   - `api_key` 绝不出现在日志/事件/错误信息中（回传前端仅用于设置页编辑）。
6. **界面**：单窗口主页面：路径输入框 + 浏览（文件/文件夹）、「解析」「审查」「取消」按钮、「设置」按钮、进度/日志面板、报告 Markdown 预览。设置弹窗：Base URL、API Key（密码框）、支持模型列表（增删）+ 当前模型下拉、reasoning effort 支持档位复选组（low/medium/high/xhigh/max）、本次档位下拉（不设置 + 已勾选档位）、保存/取消。「解析」仅接受单个 PDF；「审查」接受 PDF 文件或文件夹。
7. **工具链**：安装在 `E:\paper-ethical-reviewer\.toolchains\`（gitignored）：portable Node 22 LTS、rustup（`RUSTUP_HOME`/`CARGO_HOME` 指向 `.toolchains`）+ stable MSVC 工具链、VS Build Tools 2022（VCTools 工作负载，`--installPath` 指向 `.toolchains\vs_buildtools`，需 UAC 授权；Windows SDK 等少量系统组件仍可能写入 C 盘）。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| `tauri-plugin-shell` spawn sidecar | 需 capabilities 参数策略与权限声明，进程树终止有已知问题；`std::process::Command` 更直接可控 |
| 通过 CLI 参数传 api key | 会暴露在进程命令行中；环境变量注入更隐蔽（并非绝对安全） |
| 用 `config set-key` 写系统凭据管理器作为唯一存储 | 用户明确要求加密文件持久化，且需要保存支持模型/effort 档位等非密钥配置 |
| 前端框架 React/Vue | 界面仅三块功能，vanilla TS + Vite 依赖最少、符合 Google TS 风格要求 |

## 后果

- 需要新增 CLI 侧 `PAPER_REVIEW_LLM_*` 覆盖层（TASK-011）。
- 首次构建需安装工具链并处理 UAC；Rust 首次编译依赖较多、耗时较长。
- 打包分发（PyInstaller onedir sidecar + NSIS 安装器）留待后续任务。
