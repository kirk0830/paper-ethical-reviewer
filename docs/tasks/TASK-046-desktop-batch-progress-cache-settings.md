# TASK-046: 桌面进度带批次节点、部分报告展示与缓存目录设置/首次启动弹窗（ADR-0016）

- 状态：Accepted
- 依赖：TASK-045（已验收通过并提交；其已交付 `llm_plan`/`batch_*`/`merge_*` 事件、部分报告 `paper_failed(partial=true)` 与新 sidecar）
- 设计依据：**`docs/adr/0016-long-paper-stability-partial-json-progress-cache.md` §5、§7（必读）**，ADR-0013（进度带紧凑固定高度不抖动），TASK-045 任务卡 §4/§7 与 ADR-0016 §5.1 的事件字段契约
- 工作目录：`E:\paper-ethical-reviewer`

## 工具链激活（必读）

本机 Rust/Node 不在系统 PATH，工具链安装在 `E:\paper-ethical-reviewer\.toolchains`（E 盘，不占 C 盘）。在 Git Bash 中执行 cargo / npm 前先导出：

```bash
export RUSTUP_HOME=/e/paper-ethical-reviewer/.toolchains/rustup
export CARGO_HOME=/e/paper-ethical-reviewer/.toolchains/cargo
export PATH="/e/paper-ethical-reviewer/.toolchains/node:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
```

（若 `.toolchains` 下子目录名略有出入，先 `ls .toolchains` 与 `ls .toolchains/*` 自行定位 `node.exe`/`cargo.exe` 实际目录再导出；构建产物 target 目录沿用仓库既有 `desktop/src-tauri/target`，勿写 C 盘。）

## 允许改动范围

- 仅限 `desktop/` 下：`index.html`、`src/main.ts`、`src/style.css`、`src/mock.ts`（及 `src/` 下确有必要的新增小模块/类型文件）、`src-tauri/src/settings.rs`、`src-tauri/src/cli.rs`（含对应 `#[cfg(test)]` 测试），以及如需暴露设置读写/路径校验的 `src-tauri/src/lib.rs` 既有 command 结构（先读 `lib.rs` 看现有 settings get/save command 签名，优先复用现有设置保存链路，避免另起接口）。
- 测试：`tests/` 下若有现有桌面契约测试因新增字段需最小同步可改对应测试断言；不得改 `src/`（Python 源码）。如确有 Python 端小问题，写进交付报告交组长，不擅自改。
- **禁止**：`pyproject.toml`、`pixi.toml`、`docs/`、`src/`（Python）、`tauri.conf.json`（NSIS 中文与版本号归 TASK-047）、`package.json` 版本号（归 TASK-047）。

## 现状速查（组长已核实）

- `desktop/index.html` 约 230–243 行：`<ol class="steps" id="steps">` 下固定 3 个 `<li class="step" data-step="extract|llm|report">`，标签分别是 `文本抽取`、`模型审查`、`报告生成`。
- `desktop/src/main.ts` 约 527–585 行：`StepName = 'extract'|'llm'|'report'`（类型定义在文件上部，请自行检索），`stepElement`/`setStep`/`resetSteps`/`markActiveStepError`/`finalizeSteps` 全部写死这 3 个名字；`handleRunEvent`（约 884 行起）处理 `paper_started`/`extract_*`/`llm_started`/`llm_finished`/`report_written`/`paper_finished`/`paper_failed`/`run_finished`。
- `desktop/src/main.ts` 约 957 行：`report_written` 时调用 `showReport(dir, paperId)`（async 函数，请读其失败处理，确保部分报告目录存在 `report.json`/`report.md` 时能正常展示）；运行失败目前会设置 `lastRunError`、`lastRunSucceeded=false`，底部状态灯/按钮恢复逻辑依赖 `run_finished` 与 `setRunning(false)`。
- `tauri-plugin-dialog` 已在 `Cargo.toml`、`lib.rs`（`.plugin(tauri_plugin_dialog::init())`）、`capabilities/default.json`（`"dialog:default"`）和 `package.json`（`@tauri-apps/plugin-dialog`）全部就绪，可直接 `import { open } from '@tauri-apps/plugin-dialog'`（先 grep 前端是否已有 `open(` 用法可复用其导入与调用方式）。
- Rust `Settings` 在 `settings.rs` 约 106 行（`#[serde(default)]` 字段逐个默认值 + `validate_and_normalize` / `load_settings_from` 迁移链），`cli.rs` 约 124–150 行用 `push_non_empty(&mut vars, ENV_..., &settings...)` 注入子进程环境。

## 接口与行为契约

### 1. Rust 设置与 `PAPER_REVIEW_CACHE` 注入

- `Settings` 新增：
  - `#[serde(default)] pub cache_dir: String`
  - `#[serde(default = "default_cache_dir_prompted")] pub cache_dir_prompted: bool`（`fn default_cache_dir_prompted() -> bool { true }`）。
  - `Default` impl 与 `migrate_legacy`（legacy 迁移出的新 Settings）中显式设 `cache_dir: String::new()`、`cache_dir_prompted: true` 还是 `false`？按 ADR：**新建默认设置/无旧文件首次启动时应为 `false`**，老用户升级（已有 settings.dat 但旧 JSON 里没有 `"cache_dir"` 键）应为 `true`。落法：
    - `Settings` 的 `Default` 实现中 `cache_dir = ""`、`cache_dir_prompted = false`。
    - `serde(default = ...)` 的反序列化默认用 `true` 会导致新建 `Settings::default()` 走 Default 是 false、JSON 反序列化缺字段是 true，正合所需：在 `load_settings_from` 成功 `serde_json::from_str::<Settings>(&text)` 分支，先解析 `serde_json::Value` 检查原 JSON 顶层是否包含 `"cache_dir"` 键——若**不含**则强制 `settings.cache_dir_prompted = true`（兼容既有老 settings.dat 升级不弹窗；也兼容 migration 测试里的旧 JSON）。若原 JSON **含** `"cache_dir"` 键，则以解析出的 `cache_dir_prompted` 为准。
    - 确认 `lib.rs` 在首次无 `settings.dat` 时调 `Settings::default()` 创建并落盘的逻辑，使其保持 `cache_dir_prompted=false`（读代码验证，若它走 `load_settings_from` 空文件分支需相应保证首次默认 false）。
  - `validate_and_normalize` 中对 `cache_dir` 做 `trim()`（保留路径内部反斜杠；空串保持空串），`cache_dir_prompted` 不动；若设置了非空 `cache_dir` 且 `cache_dir_prompted` 为 false，规范化为 true（已明确配置目录视为已完成确认）。
- `cli.rs`：新增 `pub const ENV_CACHE_DIR: &str = "PAPER_REVIEW_CACHE";`，在构造子进程 env 处加 `push_non_empty(&mut vars, ENV_CACHE_DIR, &settings.cache_dir);`（与现有 `PAPER_REVIEW_LLM_*` 一致仅非空注入；不删除父进程其他变量，因为 Rust `Command` 默认继承父环境，但空值不覆盖用户显式设置）。
- 确认导入 `.cert` 的函数不重置 `cache_dir` 与 `cache_dir_prompted`（导入证书只更新 LLM/OCR/证书标记字段，先读 `import_cert` 相关代码，若它整体替换 Settings 则从旧 settings 保留这两个字段）。写 Rust 单测覆盖。
- Rust 单测至少覆盖：旧 JSON 无 `cache_dir` → 迁移后 `cache_dir_prompted==true`；`Settings::default()` → `cache_dir_prompted==false`；显式保存 `cache_dir="E:\\cache-test"` → 序列化/读取保持且 `cache_dir_prompted==true`；`push_non_empty` 对 `cache_dir` 非空注入 `PAPER_REVIEW_CACHE`、空串不注入；导入测试证书后 `cache_dir` 保留。

### 2. 前端进度带：动态节点与事件处理（`main.ts`、`index.html`、`style.css`）

- 重构步骤节点操作以支持动态 `llm` 阶段节点，建议把当前活动节点列表保存在一个数组变量（例如 `activeStepKeys: string[]`）或直接查询 `stepsEl.querySelectorAll('li.step')`：
  - 保持 DOM `data-step` 初始 `extract`、`llm`、`report` 可用；动态生成批次节点时 `data-step` 用 `llm-1`…`llm-n`，合并节点用 `merge`。`setStep` 改为按元素或按 `data-step` 字符串键查找（找不到时安全跳过并返回 false，不再抛 `Error` 炸掉整个 `handleRunEvent`——现有 `stepElement` 抛错改为容错查找或确保调用前已建好节点）。
  - `resetSteps(kind)`：先把 `#steps` 恢复为初始 3 个静态节点（可在 TS 里维护 `resetBaseSteps()` 通过 `innerHTML` 重建与 `index.html` 完全一致的 3 个 `<li>` 结构，注意图标/dot span 一致），再执行原 pending/skip 逻辑；`paper_started`（review 模式）与 `resetSteps('review')` 天然使多篇批处理每篇都回到 3 节点再按本篇 `llm_plan` 重建。
- 收到事件处理规则（严格按 ADR-0016 §5.2）：
  - `llm_started`：保留更新 `model` 明细与状态行“正在准备 LLM 审查：模型 X”（**不要**立即把单一 `llm` 标为最终 done 之外的冲突态；若此前已建动态批次节点，把第一个未 done 批次置 active；single 未收到 `llm_plan` 时按原逻辑把 `llm` 标 active）。为兼容后端时序（TASK-045 在 `llm_started` 后发 `llm_plan`），收到 `llm_plan`：
    - `mode === 'map-reduce'` 且 `Number(batches) >= 1`：用 n 个 `<li class="step" data-step="llm-{i}" data-state="pending"><span class="step__label">审查（{i}/{n}）</span><span class="step__dot"></span></li>`（i=1..n，全角括号）+ 1 个 `<li class="step" data-step="merge" data-state="pending"><span class="step__label">合并</span><span class="step__dot"></span></li>` 替换当前 `#steps` 中的 `llm` 节点（保留前面 `extract` 节点与后面 `report` 节点，即顺序为：`文本抽取` → `审查（1/n）`…`审查（n/n）` → `合并` → `报告生成`）。`runDetails.mode` 记为 `map-reduce` 并 renderDetails。
    - `mode === 'single'`：确保回到单 `模型审查` 节点且 active（若尚未 active），删除 merge 节点（正常 single 不会已建，防御处理）。
  - `batch_started`：`index`（1..n）节点 `data-step="llm-{index}"` 置 `active`，`merge` 仍 `pending`；`runDetails.mode = 'map-reduce'`；`runDetails` 新增一项展示当前批次（在 `DETAIL_ROWS` 与 `RunDetails` 类型、`clearPerPaperDetails` 中同步加 `batch` 键，标签 `'当前批次'`，值为 `第 i/n 批（document 第…页）`）；状态行 `正在审查第 i/n 批（${document}${pagesDesc}）`。调用横向滚动跟随（见样式）。
  - `batch_progress`：对应 `llm-{index}` 节点**保持 `active`**，不增删节点、不改 n；`detail` 文本非空时 `setStatusLine(detail)`（可在前缀加 `第 i/n 批：` 若 detail 未含批次号）；`runDetails.batch` 同步更新为当前 phase 简述。
  - `batch_finished`：`status` 为 `ok` → `done`；`cached` → `done`（appendLog 一条“第 i/n 批命中批次缓存，未重复消耗 tokens”）；`salvaged` → `done`（appendLog 一条“第 i/n 批经容错抢救保留部分内容，详见报告审查局限”）；`failed` → `error`（appendLog 一条“第 i/n 批审查失败，继续后续批次”）。同时更新 `runDetails.batch` 为完成态摘要。
  - `merge_started`：`data-step="merge"` 置 `active`，状态行 `正在合并各批次审查结果（成功 ${succeeded}/${total} 批）`。
  - `merge_finished`：`merge` 置 `done`，状态行 `合并完成${fallback ? '（已采用规则兜底合并）' : ''}`。
  - `llm_finished`：更新 `mode`/`calls`/`tokens` 明细照旧；**若当前处于 map-reduce 动态节点模式**，把仍非 `done`/`error` 的批次与 `merge` 节点收尾为 `done`（防御漏事件），**不要**强行调用只针对旧 `'llm'` 的 `setStep` 导致抛错。
  - `report_written`：照旧 `setStep('report', 'done')` + `await showReport(dir, paperId)`，状态行改为先设 `报告已写入：${paperId}`（注意若随后 `paper_failed(partial=true)` 到来会被覆盖为部分完成提示，符合预期）。
  - `paper_failed`：
    - 若 `payload.partial === true`（部分交付）：**不调用** `markActiveStepError()`，**不清空已显示的 `report` 面板、不把 `done` 的批次/合并/报告节点改错**。把仍处于 `active` 的节点标 `done`（或 `report` 已 done 保持）；`lastRunError = '部分审查完成（存在未覆盖页）：' + paperId + '：' + error`；`lastRunSucceeded = false`；`setStatusLine(lastRunError)`；appendLog 明确写“已生成部分报告，失败详情见报告审查局限”。
    - 若 `partial` 非 true（整篇失败）：先调用 `markActiveStepError()` 把当前 active 节点（批次或 merge 或 extract/llm）标 `error`，再按原逻辑设置 `lastRunError`/`lastRunSucceeded`/`setStatusLine`。
  - `run_finished`：`finalizeSteps(failed, cancelled)` 内部逻辑核对：只处理 `dataset.state === 'active'` 的节点（cancelled→skip、failed>0→error、else→done），因此部分交付时仍 active 的节点若已被上面收尾为 done 则保持不动；若 `partial=true` 的 `paper_failed` 已把状态行设为部分完成提示，而 `run_finished` 随后会把它覆盖成 `运行结束：成功 0 篇，失败 1 篇`——为保留部分交付信息，允许 `run_finished` 在 `failed>0 && lastRunError` 含“部分审查完成”时把状态行写为 `运行结束：部分审查完成，失败 ${failed} 篇（报告已生成，含未覆盖页）`（非 partial 时维持原汇总文案）。`lastRunSucceeded` 仍必须为 `false`。
- 样式与横向稳定性（`style.css`）：
  - 现有 `.steps`（约 482 行）与响应式（约 1571 行）检查：保证 `.progress-band` 和 `#steps` **固定单行高度不增高、不折行**，`.steps { display: flex; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: thin; }`，`.step { flex: 0 0 auto; white-space: nowrap; }`。检查 `.step::before`/`.step::after` 伪元素连线在动态多个 `<li>` 与横向滚动下不错位（若伪元素按固定宽度画线，横向 overflow 下确保连线宽度跟随节点宽度或用现有 flex 布局验证视觉正常）。
  - 横向平滑跟随函数 `scrollActiveStepIntoBand(element)`：计算 `element.offsetLeft` 相对 `stepsEl` 可视中心的目标 `scrollLeft`（`target = element.offsetLeft - (stepsEl.clientWidth - element.offsetWidth)/2`），仅写 `stepsEl.scrollLeft = Math.max(0, target)`（或 `stepsEl.scrollTo({ left: ..., behavior: 'smooth' })`，仅横向容器，**禁用** `element.scrollIntoView()` 以免页面纵向跳动）。
- `desktop/src/mock.ts`：
  - 读 mock 现有 `emit('run-event', ...)` 结构（注意 mock 里事件对象外层字段名与真实 Tauri emit 载荷一致，先读 `main.ts` 订阅 `run-event` 的代码确认 payload 形状）。
  - 模拟 map-reduce 3 批流程：`llm_started` → `llm_plan {mode:'map-reduce', batches:3}` → 依次 `batch_started(1..3)`、对第 2 批发 `batch_progress(phase:'split', detail:'第 2/3 批正在二分降批…')` 再完成、随后 `merge_started`/`merge_finished` → `llm_finished`（放在 merge_finished 之后或按后端实际顺序对齐）→ `report_written` → `paper_finished(status='ok')` → `run_finished`。保留原 mock 调用方按钮交互不破坏；若方便，在 mock 中加一个 URL 查询参数（如 `?mockPartial=1`）演示“第 2 批失败 → 其余成功 → 部分报告 → paper_failed(partial=true)”分支，供组长用内置浏览器无头预览核验。

### 3. 前端首次启动选缓存目录弹窗与设置页入口

- 先读 `index.html` 中 `settings-modal` 的结构与设置表单字段、`main.ts` 中加载设置/保存设置的函数与 Rust command 名（如 `get_settings`/`save_settings` 等，以实际代码为准）。
- `Settings` TypeScript 类型同步加 `cache_dir: string` 与 `cache_dir_prompted: boolean`。
- **设置页入口**：在设置模态中合适分组（如 OCR/视觉设置区块附近或独立“缓存与存储”小节）新增一行：label `缓存目录`，文本输入框 `id="cache-dir-input"`（placeholder `留空则使用系统默认缓存目录（%LOCALAPPDATA%\\...）`）+ 按钮 `浏览…`（`id="cache-dir-browse-btn"`，`type="button"`）。保存设置时把 trim 后的值写入 `cache_dir`（若用户显式修改并保存，同时把 `cache_dir_prompted` 置 true）。浏览按钮调用 `open({ directory: true, multiple: false, title: '选择缓存目录' })`，返回字符串路径则填入输入框（返回 null 取消则不改动）。
- **首次启动弹窗**：新增独立 modal `id="cache-dir-modal"`（复用现有 `.modal`/`.modal-card` 类名与交互风格），内容：
  - 标题：`选择缓存目录`
  - 说明正文：告知缓存用于存放 OCR 文本结果、页面渲染图像和分批审查断点续跑中间文件；默认位于系统盘（C 盘）用户目录，若担心占用 C 盘空间，建议选择 D 盘/E 盘等数据盘中的文件夹（如 `D:\paper-review-cache`）。
  - 输入框 `id="first-cache-dir-input"` + `浏览…` 按钮 `id="first-cache-dir-browse-btn"`。
  - 底部三按钮（或两主一辅）：`确认所选目录`（`id="first-cache-dir-confirm-btn"`，输入为空时禁用或提示必填，避免与默认按钮混淆）、`使用默认缓存目录`（`id="first-cache-dir-default-btn"`）、右上关闭按钮可省略（首次启动要求做一次明确选择，避免 Escape 误关后下次状态不明；Esc 若触发默认选择或不做关闭，选一种写清楚）。
  - 触发时机：应用启动初始化加载设置完成后，若 `settings.cache_dir_prompted === false`，显示该 modal（并隐藏/不遮挡主要交互；确保只在 `false` 时弹一次）。点击 `确认所选目录`：把输入路径写入 `cache_dir`、`cache_dir_prompted = true`，调用与设置保存相同的持久化 command 写入 `settings.dat`（同时保持其他设置字段不变，先读最新 settings 对象再改这两个字段，避免覆盖启动期间其他变更），保存成功关闭 modal 并刷新底部状态栏/设置输入框显示。点击 `使用默认缓存目录`：`cache_dir = ""`、`cache_dir_prompted = true` 保存后关闭。保存失败在 modal 内显示错误文本不静默关闭。
  - mock 桥：若 `mock.ts` 模拟 settings 读写（检查是否有 mock `get_settings`/`save_settings`），补默认字段且支持通过 URL 参数（如 `?firstCache=1`）预览首次弹窗；默认普通预览不弹窗以免挡住 mock 演示（或默认演示也可，但要能在报告中说明）。

## 验收标准

1. 前端构建：`cd desktop && npm run build`（含 `tsc --noEmit`）零错误通过。
2. Rust 测试与静态检查（导出工具链 PATH 后）：
   - `cd desktop/src-tauri && cargo test` 全通过（含新增缓存目录/迁移/证书导入保留测试与原有全部测试）。
   - `cargo fmt --check` 通过（或 `cargo fmt` 仅格式化改动文件后通过），`cargo clippy` 若环境已有则跑并确保无新增 warning 导致失败（若耗时过长在报告中说明实际执行结果）。
3. 代码审阅检查点（组长将独立核对）：
   - `llm_plan` 正确替换为 `审查（1/n）`…`审查（n/n）` + `合并`；`batch_progress` 不改变节点数与 `n`；某批 `failed` 显示 `error` 但后续 `batch_started` 正常流转；`paper_failed(partial=true)` 保留报告与已完成节点，且 `run_finished` 后 `lastRunSucceeded` 仍为 false；`resetSteps`/`paper_started` 能把上一篇动态节点清回 3 个静态节点。
   - 未引入任何新 npm 或 cargo 依赖（除非绝对必要并已在报告说明——本卡设计零新依赖）。
4. 若仓库有浏览器预览能力（组长会自行复核），mock 正常 3 批流程与 `?mockPartial=1` 流程能无 JS 报错跑完。
5. `git status` 仅含 `desktop/` 允许文件（以及必要时 `tests/` 同步断言），无构建产物、target、node_modules 入库（它们本已 gitignore，核对确认）。

## 禁区

- 不 `git commit` / `git push`，不改 git 配置。
- 禁止提问；遇歧义按 ADR-0016 与本卡默认执行并记入“假设与待决”。
- 不改 `src/`（Python）、不改 `tauri.conf.json`、不改 `package.json`/`Cargo.toml` 版本号与依赖、不改 `docs/`。
- 首次弹窗、设置页或 Rust 测试中禁止打印或落盘真实密钥（settings 测试一律用假 `sk-test-*`）。

## 交付报告（≤500 字）

改动文件清单、Rust 设置迁移与 `cache_dir_prompted` 规则实现摘要、`npm run build` 与 `cargo test` 真实数字、mock 演示覆盖的场景（含 URL 参数）、假设与待决、未做项（如未实机 GUI 验证需明确写）。

## 验收记录

- [2026-12-30] 验收：**通过（Accepted）**。组长独立复核：`npm run build`（tsc --noEmit 零错误 + vite 17 modules）✓；`cargo fmt --check` ✓、`cargo test --lib` **56 passed**（含新增 7 项缓存目录/迁移/证书保留/注入测试）✓；改动仅 desktop/ 7 文件（index.html/main.ts/mock.ts/style.css/types.ts/settings.rs/cli.rs），零新依赖、未改 src//docs//tauri.conf/版本号 ✓。**代码核验**：Settings.cache_dir/cache_dir_prompted 迁移规则正确（Default false 新用户弹窗、旧 JSON 无 cache_dir 键强制 true 老用户不打扰、legacy 迁移 true、非空目录规范化 prompted=true）；cli.rs push_non_empty 仅非空注入 PAPER_REVIEW_CACHE；证书导入保留两字段（单测证实）；applyBatchPlan 生成 审查（i/n）+合并 节点、batch_progress 保持 active 不增删节点、batch_finished failed→error 其余继续、paper_failed(partial=true) 不清报告不改 done 节点、run_finished/run-exit 保留部分完成失败语义、scrollActiveStepIntoBand 仅横向 scrollTo 不用 scrollIntoView ✓。**组长内置浏览器实跑 mock 三场景**（dev 1420）：① 正常 3 批 map-reduce 进度带动态渲染 文本抽取→审查（1/3）（2/3）（3/3）→合并→报告生成，全 done、报告加载、退出码 0；② ?mockPartial=1 第 2 批 error 红点、第 1/3 批与合并/报告 done、部分报告（含未覆盖页警示）保留加载、全局状态“运行报错：部分审查完成”、退出码 1 部分语义贯穿 run-exit；③ ?firstCache=1 弹窗标题/说明/空值禁用确认/使用默认按钮齐全，点默认后持久化关闭。三场景控制台 error 均 0 命中；split/retry 全程节点数稳定 6 ✓。假设采信：设置页仅目录变化或原 prompted=false 才置 true；全批失败 markActiveStepError 兜底 merge 置 error；Esc 不关闭首次弹窗；run-exit 保留部分完成语义。未做项：实机 GUI/安装包验证归 TASK-047（浏览器截图需面板可见，本卡以结构+实跑事件验证为准）。提交：见本卡提交哈希。
