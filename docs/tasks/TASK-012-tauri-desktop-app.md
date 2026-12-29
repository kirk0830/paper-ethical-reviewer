# TASK-012: Tauri 2 桌面壳实现（界面、DPAPI 加密设置、CLI 拉起与事件流）

- 状态：Accepted
- 依赖：TASK-010（工具链）、TASK-011（CLI 环境变量覆盖）
- 设计依据：`docs/adr/0006-tauri-desktop-shell.md`；`docs/design.md` §8、§10；`docs/guide/usage.md`
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

在 `desktop/` 下实现 Tauri 2 桌面应用：主页面选择论文路径并可「解析」「审查」「取消」，设置以按钮弹出模态页，加密保存配置到 `%APPDATA%\paper-ethical-reviewer\settings.dat`（DPAPI，缺失时启动创建），拉起 CLI 时注入 `PAPER_REVIEW_LLM_*` 环境变量并消费 `--events -` 的 NDJSON 事件流与日志，展示报告。

## 目录与栈

```
desktop/
  package.json  tsconfig.json  vite.config.ts  index.html
  src/main.ts   src/style.css   src/types.ts（可拆 api.ts）
  src-tauri/
    Cargo.toml  build.rs  tauri.conf.json
    capabilities/default.json
    icons/…（由 tauri icon 生成）
    src/main.rs  src/lib.rs  src/settings.rs  src/cli.rs（可拆 runner.rs）
```

- 前端：Vite + **vanilla TypeScript**（不引入 React/Vue）；`npm run build` = `tsc --noEmit && vite build`；`npm run tauri` 走 `tauri` CLI。
- Rust：Tauri 2 + `tauri-plugin-dialog` + `serde` / `serde_json` + DPAPI（`windows-sys` 或 `windows` crate：`CryptProtectData` / `CryptUnprotectData`，用户作用域）+ `base64` 等最小依赖。
- 工具链：按 TASK-010 报告设置 `PATH`（`.toolchains/cargo/bin`、`.toolchains/node/<node>/`）与 `RUSTUP_HOME` / `CARGO_HOME`；crates/npm 下载走网络。

## Rust 后端契约

### 1. 设置（`settings.rs`）

```rust
pub struct Settings {
    pub base_url: String,
    pub api_key: String,
    pub models: Vec<String>,              // 支持的模型列表
    pub selected_model: String,           // 本次模型
    pub supported_efforts: Vec<String>,   // 支持档位子集（low/medium/high/xhigh/max）
    pub selected_effort: String,          // 本次档位，"" = 不设置
}
```

- 文件：`%APPDATA%\paper-ethical-reviewer\settings.dat`（目录不存在则创建）。
- 加密：DPAPI 当前用户作用域加密 UTF-8 JSON 后的原始字节写入；`api_key` 只存在加密内容里。
- 默认值：`base_url=""`、`api_key=""`、`models=["DeepSeek-V4.1-Flash-1214"]`、`selected_model="DeepSeek-V4.1-Flash-1214"`、`supported_efforts=["low","medium","high","xhigh","max"]`、`selected_effort=""`。
- 启动时（`setup`）调用 `ensure_settings_file()`：文件不存在 → 写入默认设置的加密文件；文件存在但解密/解析失败 → 原名改为 `settings.dat.corrupt-<unix_ms>` 备份后重建默认（不崩溃）。
- 校验（保存时）：`base_url` 去空白；`models` 去空白去重、不得为空（若空则报错给前端）；`selected_model` 必填且必须在 `models` 中（否则自动加入）；`supported_efforts` 仅允许五个值、去重保序（顺序按 low→medium→high→xhigh→max）；`selected_effort` 为空或必须在 `supported_efforts` 中。
- 原子写：临时文件 + rename；任何日志/错误中不得出现 `api_key`。

### 2. CLI 拉起（`cli.rs`）

- CLI 定位 `find_cli()`：`PAPER_REVIEW_CLI`（文件存在）→ 当前 exe 同目录 `paper-review.exe`（打包 sidecar）→ 开发回退：从 `current_exe` 与 `cwd` 向上逐级查找 `.pixi/envs/default/Scripts/paper-review.exe`；找不到返回明确错误。
- 命令构造：
  - 解析：`["extract", <path>, "--out", <reports>/extract/<stem>.md]`
  - 审查：`["review", <path>, "--out", <reports>, "--events", "-"]`
  - `<reports>` = `%APPDATA%\paper-ethical-reviewer\reports`（目录不存在先创建）；`<stem>` 为 PDF 文件名去扩展名。
- 子进程环境：继承父环境；设置 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`；仅当非空时注入：`PAPER_REVIEW_LLM_BASE_URL`、`PAPER_REVIEW_LLM_API_KEY`、`PAPER_REVIEW_LLM_MODEL`、`PAPER_REVIEW_LLM_REASONING_EFFORT`（来自当前 Settings）。
- spawn：`std::process::Command`，参数用 `OsStr` 数组（不经 shell，支持空格/中文路径）；`creation_flags(0x08000000)`（CREATE_NO_WINDOW）；stdout/stderr piped，stdin null。
- 读流：stdout 每行尝试 `serde_json::from_str::<Value>`，成功则 `emit("run-event", value)`，失败作为日志；stderr 每行 `emit("run-log", line)`；进程退出 `emit("run-exit", {kind, code, cancelled})`，并更新运行状态。
- 单实例运行：有任务运行时再次启动返回错误；`cancel()`：设置 cancelled 标志并对子进程执行 `taskkill /PID <pid> /T /F`。
- 事件发射至少覆盖：`run-event`（CLI NDJSON 原样）、`run-log`（字符串行，含 stdout 非 JSON 行与 stderr）、`run-exit`（JSON `{kind, code, cancelled}`）。

### 3. Tauri 命令（`lib.rs` 注册）

```rust
get_settings() -> Settings
save_settings(settings: Settings) -> Result<(), String>
start_extract(path: String) -> Result<(), String>
start_review(path: String) -> Result<(), String>
cancel_run() -> Result<(), String>
read_report_markdown(report_dir: String) -> Result<String, String>   // 读 <report_dir>/report.md，限制为已存在文件
```

- 注入 `tauri-plugin-dialog` 供前端打开文件/文件夹选择器（capabilities 配好 `dialog:default` 或最小权限）。
- `tauri.conf.json`：`productName = "paper-ethical-reviewer"`，窗口标题「论文伦理审查」，identifier 形如 `com.paperethical.reviewer`，窗口约 1100×760（可缩放，最小 900×640），`frontendDist = "../dist"`，`devUrl = "http://localhost:1420"`，`beforeDevCommand` 起 Vite。图标由 `tauri icon` 从自造简易 PNG 生成（纯 Python 标准库生成源图即可）。

## 前端契约（中文 UI）

- 主页面：标题；「设置」按钮（打开模态）；路径输入框 + 「选择文件」（PDF 过滤）+「选择文件夹」；「解析」「审查」「取消」按钮；状态行；可滚动日志区；报告区（默认隐藏，`report_written` 事件后调用 `read_report_markdown` 显示原文 `<pre>`，并显示报告目录）。
- 按钮行为：
  - 「解析」：要求路径为非空且为 `.pdf` 文件（前端先校验并提示），调用 `start_extract`；运行中禁用，显示「取消」。
  - 「审查」：路径可为 PDF 或文件夹，调用 `start_review`。
  - 「取消」：调用 `cancel_run`。
  - 监听 `run-event`：把 `event` 字段映射为可读状态（如 `extract_finished` 显示 backend/缓存命中/页数，`llm_started`/`llm_finished` 显示模型与 token，`report_written` 加载报告，`paper_failed` 显示错误，`run_finished` 恢复按钮）；同时把事件简要追加到日志。
  - `run-log` 追加日志；`run-exit` 恢复按钮并显示退出码/已取消。
- 设置模态：Base URL、API Key（`type=password`）、支持模型列表（显示各项 + 删除按钮 + 输入框 +「添加」）、当前模型下拉（来自支持列表）、reasoning effort 支持档位复选框（low / medium / high / xhigh / max）、本次档位下拉（「不设置」+ 已勾选档位）。「保存」调用 `save_settings` 成功后关闭并提示；「取消」直接关闭。打开时调用 `get_settings` 填充；未勾选任何档位时本次档位只能为「不设置」。
- 样式简洁清晰即可（无外部 CDN、无外链字体）。

## 测试与验证

- Rust `cargo test`（在 `desktop/src-tauri`）：
  - settings：默认值、加密保存→读取往返（临时路径注入或可测函数参数化路径）、文件缺失时 `ensure` 创建、损坏文件备份重建、校验规则（空模型列表拒绝、selected_model 自动纳入、非法 effort 拒绝、selected_effort 不在 supported 中拒绝）、序列化 JSON 中无明文泄漏（加密后再读应无法直接看到 api_key 子串——对密文文件做字节检查）。
  - cli：命令参数构造（extract/review 的 args 与 reports 路径）、环境变量注入（空值不注入、非空注入）、stdout 行解析（NDJSON 与普通行分流）；如可行用本机 `.pixi` CLI 对自造 PDF 做一次真实 `extract` 子进程冒烟（离线、走本地 pypdfium2，不联网）。
- 前端：`npm run build`（tsc + vite）通过；`cargo build`（debug）通过；`tauri.conf.json` 与 capabilities 可被 Tauri 正确加载。
- 尝试 `npm run tauri dev` 启动数秒确认进程存活/无恐慌后关闭（无法截图则说明），或说明未做 GUI 手动验证的部分。

## 验收标准

1. `desktop` 下 `npm run build`、`cargo test`、`cargo build`（debug）全部成功；Rust 代码 `cargo fmt --check`（或已格式化）与 `cargo clippy`（若工具链含 clippy，警告可接受但需报告）。
2. `git status --short` 仅含 `desktop/` 下新增文件（`target/`、`node_modules/`、`dist/` 已被忽略）。
3. 交付报告包含：运行方式（所需 PATH/环境变量导出 + `npm run tauri dev`）、Rust/前端测试结果、已知问题与未验证项。
4. 不修改 `docs/`、`src/`、`tests/`、`RULES.md`、`AGENTS.md`；不 `git commit` / `git push`；不向任何人提问（**子代理禁止提问**）；临时文件只放 `scratch/`；不得在文件/日志/测试输出中写入真实 api_key。

## 交付报告格式（≤ 400 字）

完成事项、新增文件清单、命令结果摘要（npm build / cargo test / cargo build 数字）、运行步骤、假设与待决（含未手动验证的 GUI 行为）。

## 验收记录

- [2026-12-29] 验收：通过（组长接管验收：子代理在等待后台 cargo 编译时停止且未再返回最终报告）。组长独立复跑：`desktop/` 下 `npm run build` ✓（tsc + vite，dist 产物 8.8 kB JS）；`cargo fmt --check` ✓；`cargo test` 16 passed（settings 默认值/DPAPI 往返/密文不含 api_key/缺失创建/损坏备份重建/校验规则 + cli 参数与环境注入/NDJSON 解析/本地 CLI 真实 `extract` 冒烟）；`cargo build` 产物 `desktop/src-tauri/target/debug/paper-ethical-reviewer.exe`（13.6 MB）存在；审阅 `settings.rs`（DPAPI `CryptProtectData`/`CryptUnprotectData`、`%APPDATA%\paper-ethical-reviewer\settings.dat`、原子写、损坏备份）、`cli.rs`（CLI 定位顺序、参数构造、仅非空 `PAPER_REVIEW_LLM_*` 注入、`CREATE_NO_WINDOW`）、`lib.rs`（单实例运行、事件转发、`taskkill /T /F` 取消、`read_report_markdown`）与 `main.ts` / `index.html`（设置模态、模型列表增删、effort 多选联动、报告预览）均符合 ADR-0006 与任务卡。未做项：GUI 手动交互（点按钮/看窗）未由组长实际验证，需用户运行 `npm run tauri dev` 目视确认；`cargo clippy` 未执行（minimal 工具链未装 clippy）。
