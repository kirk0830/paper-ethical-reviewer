# TASK-014: 后端——CLI 上下文窗口环境变量覆盖 + Rust 按模型设置数据模型/迁移/注入

- 状态：Accepted
- 依赖：TASK-011（CLI 环境变量覆盖）、TASK-012（Rust 设置/CLI 拉起）
- 设计依据：`docs/adr/0008-per-model-settings-status-bar.md`（§1 数据模型、§2 上下文窗口贯通）；`docs/design.md` §7、§10
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

打通上下文窗口到 CLI，并把 Rust 设置数据结构从"模型名数组 + 全局 effort"重构为"按模型保存 efforts/context_windows"，含旧格式迁移与注入。仅改 Python CLI 的 env_overrides 与 Rust 设置/CLI 模块及其测试、usage.md §2.3；不改前端（TASK-015 负责）、不改报告 schema、不改 DPAPI 加密机制。

## 禁区

- 不改 `desktop/`（前端）、`docs/adr/`、`docs/design.md`、`docs/tasks/`（本卡由组长维护）、`RULES.md`、`AGENTS.md`；不改报告输出 schema 与 pipeline 审查逻辑。
- 不 `git commit`/`git push`；不改 git 配置；不向任何人提问（歧义按本卡默认执行并写入交付报告"假设与待决"）；临时文件只放 `scratch/`；不在文件/日志/测试输出写真实 api_key。
- Python 遵循 Google Python Style Guide（≤80 列、类型标注、Google docstring），经 `pixi run`；Rust 遵循 `cargo fmt`。

## 工具链环境

```bash
# Python（pixi）
# pixi 在 PATH 或用全路径 C:\Users\PC\AppData\Local\pixi\bin\pixi.exe
# Rust/Node
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
```

## 第一部分：Python CLI 上下文窗口覆盖

文件：`src/paper_ethical_reviewer/env_overrides.py`（先读现有实现）。

1. 新增常量 `ENV_LLM_CONTEXT_WINDOW = "PAPER_REVIEW_LLM_CONTEXT_WINDOW"`。
2. `apply_env_overrides`：在现有字符串字段覆盖之外，读取该变量，`strip()` 后若非空且能解析为**正整数**（>0）则覆盖 `data["llm"]["context_window"]`（int）；空/纯空白/非法整数/非正数则保留原值，不抛错。
3. `review` 子命令已调用 `apply_env_overrides`，无需改 cli.py 逻辑（确认即可）；`config test` 不需要上下文窗口。
4. 测试（`tests/unit/` 现有 env_overrides 测试文件内补充）：
   - 合法正整数（如 "400000"）覆盖 context_window；
   - 空串/纯空白/缺失保留原值；
   - 非法（"abc"、"0"、"-5"、"12.5"）保留原值不抛错；
   - 与现有 base_url/model/reasoning_effort 覆盖共存。
5. `docs/guide/usage.md` §2.3 环境变量表与优先级说明增补 `PAPER_REVIEW_LLM_CONTEXT_WINDOW`（覆盖 `llm.context_window`，正整数 token 数，影响 map-reduce 分段；空/非法不生效）。

## 第二部分：Rust 设置数据模型（`desktop/src-tauri/src/settings.rs`，先读现有实现）

### 数据结构（取代旧 Settings）

```rust
pub struct ModelEntry {
    pub name: String,
    pub efforts: Vec<String>,           // 支持子集，保序，合法值 low/medium/high/xhigh/max，可空
    pub context_windows: Vec<String>,   // 支持子集，保序，合法值 200K/400K/1M，非空
}
pub struct Settings {
    pub base_url: String,
    pub api_key: String,
    pub models: Vec<ModelEntry>,
    pub selected_model: String,
    pub selected_effort: String,            // ""=不设置
    pub selected_context_window: String,    // 如 "400K"
}
```

- 常量：`VALID_EFFORTS = ["low","medium","high","xhigh","max"]`（保留）；新增 `VALID_CONTEXT_WINDOWS = ["200K","400K","1M"]`；`DEFAULT_MODEL = "DeepSeek-V4.1-Flash-1214"`（保留）；`DEFAULT_CONTEXT_WINDOW = "400K"`。
- 上下文标签→token 映射函数 `pub fn context_window_tokens(label: &str) -> Option<u32>`：200K→200000、400K→400000、1M→1000000，其它 None。（供 cli.rs 注入用。）
- 默认 Settings：models=[ModelEntry{name:DEFAULT_MODEL, efforts:五档全, context_windows:三项全}]，selected_model=DEFAULT_MODEL，selected_effort=""，selected_context_window="400K"，base_url/api_key 空。
- serde：字段缺省用 `#[serde(default)]` 合理兜底（models 缺省默认列表、selected_context_window 缺省 "400K" 等），保证旧文件部分字段缺失也能解析或走迁移。

### 校验与规范化 `validate_and_normalize`

- base_url 去空白。
- models：每项 name 去空白、非空；按 name 去重（保序，保留首次）；efforts 仅允许 VALID_EFFORTS、去重并按 low→medium→high→xhigh→max 保序，可空；context_windows 仅允许 VALID_CONTEXT_WINDOWS、去重并按 200K→400K→1M 保序，**规范化后非空**（若空则补 ["400K"] 或报错——按"补默认 400K"处理）。
- selected_model：models 非空时必须在 models 中（否则取首个模型 name）；models 空则 ""。
- selected_effort：空 或 属于 selected_model.efforts（否则置 ""）。
- selected_context_window：属于 selected_model.context_windows（否则取 "400K" 若支持否则首项）；models 空则 ""。
- 任何错误返回 `Result<_, String>` 给前端；api_key 不出现在错误/日志。

### 旧格式迁移

- 读取解密后的 JSON：先尝试新格式 `Settings` 解析；失败则尝试旧格式结构（`models: Vec<String>`、`supported_efforts: Vec<String>`、`selected_effort: String`、`selected_model: String`、base_url、api_key），转换为新 Settings：每个旧模型名→`ModelEntry{name, efforts: 旧 supported_efforts（规范化）, context_windows: ["200K","400K","1M"]}`，selected_context_window="400K"，再 validate_and_normalize。
- 新格式与旧格式皆解析失败 → 走现有损坏备份重建（`settings.dat.corrupt-<unix_ms>` + 默认重建）。
- `ensure_settings_file`：文件不存在→写默认加密文件（保持）。

### 加密/存储不变

DPAPI（CryptProtectData/CryptUnprotectData，用户作用域，CRYPTPROTECT_UI_FORBIDDEN）、`%APPDATA%\paper-ethical-reviewer\settings.dat`、原子写（临时+rename）保持。

### 测试（更新现有 settings 测试）

- 新格式默认值、加密保存→读取往返（含 ModelEntry 嵌套）、密文字节不含 api_key 子串。
- 缺失创建、损坏备份重建。
- **迁移**：构造旧格式 JSON（models 字符串数组 + supported_efforts）加密写入→读取应迁移为 ModelEntry（efforts=旧 supported_efforts，context_windows 三项，selected_context_window="400K"）。
- 校验：模型名去重、非法 effort/context 值剔除、context_windows 空补 400K、selected_model 自动纳入/取首、selected_effort 不在所选模型 efforts 中置空、selected_context_window 不在所选模型 context_windows 中取默认。
- context_window_tokens 映射正确、非法 None。

## 第三部分：Rust CLI 注入（`desktop/src-tauri/src/cli.rs`，先读现有实现）

- 新增常量 `pub const ENV_CONTEXT_WINDOW: &str = "PAPER_REVIEW_LLM_CONTEXT_WINDOW";`
- `session_env`：当 `settings.selected_context_window` 非空且 `context_window_tokens` 返回 Some 时，注入 `(ENV_CONTEXT_WINDOW, tokens.to_string())`；空/非法不注入。其余注入（PYTHONUTF8/PYTHONIOENCODING + 四个 PAPER_REVIEW_LLM_*）保持。
- 测试：session_env 在 selected_context_window="400K" 时注入 "400000"、"1M"→"1000000"、空时不注入；现有参数构造/环境注入/NDJSON 解析/本地 extract 冒烟测试保持通过。
- `lib.rs` 命令签名不变（get_settings/save_settings 返回新 Settings 结构即可，前端 TASK-015 适配）；read_report_markdown 不变。

## 验证（同步跑完再返回）

1. Python：`pixi run ruff check .`、`pixi run ruff format --check .`、`pixi run pytest -q` 全通过（含新增 env_overrides 测试）。
2. Rust：`cd desktop/src-tauri && cargo test`（全部通过，含新增迁移/校验/注入测试）、`cargo fmt --check`。
3. 不改前端，`desktop` 前端无需构建（TASK-015 负责）。

## 验收标准（组长独立复核）

1. ruff check/format ✓、pytest 全通过 ✓、cargo test 全通过 ✓、cargo fmt ✓。
2. `git status --short` 仅含 `src/paper_ethical_reviewer/env_overrides.py`、`tests/`、`desktop/src-tauri/src/{settings,cli}.rs`（及 lib.rs 如需）、`docs/guide/usage.md` 改动；无前端/docs 其它改动。
3. 数据结构/迁移/校验/注入符合 ADR-0008 §1§2；api_key 不泄漏。
4. 交付报告 ≤400 字：完成事项、文件清单、命令结果数字（pytest N passed / cargo test N passed）、假设与待决。

## 交付报告格式（≤400 字）

完成事项、修改文件清单、命令结果摘要（ruff/pytest/cargo test/cargo fmt 数字）、假设与待决。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：`pixi run ruff check .` ✓、`ruff format --check .` ✓（45 files）、`pytest -q` 379 passed ✓、`cargo test` 24 passed ✓、`cargo fmt --check` ✓。`git status` 仅 env_overrides.py / test_env_overrides.py / usage.md / settings.rs / cli.rs + docs（组长维护）。审阅：env_overrides `_positive_int` 正整数解析（`1e6`/`0`/`-5`/`abc` 均保留原值不抛错）+ context_window 覆盖；settings.rs `ModelEntry`/`Settings` 新结构 + serde 缺省 + normalize（去重保序/合法值过滤/context 空补 400K）+ validate（名去重去空、selected_model 回退首项、selected_effort/context 归属校验与回退 requested→400K→首项）+ `migrate_legacy`（字符串模型→ModelEntry，efforts=旧 supported_efforts 规范化，context 三项，selected_context_window=400K）+ load 新格式→旧格式→损坏备份重建 + DPAPI/原子写/ensure 不变 + 16 项测试（含迁移两项、密文无 api_key、校验各规则、映射）；cli.rs `ENV_CONTEXT_WINDOW` + session_env 按 `context_window_tokens` 注入（400K→400000、1M→1000000、200K→200000，空/非法不注入）+ 注入测试。符合 ADR-0008 §1§2。假设认可：空白模型名剔除、允许空 models（前端红灯提示）、context_windows serde 缺省补三项/规范化空补 400K、迁移在 load 内完成不即时写回（下次保存序列化新格式）。提交：本次 `feat` commit。
