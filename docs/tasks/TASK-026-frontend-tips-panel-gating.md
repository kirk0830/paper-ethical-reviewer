# TASK-026: 前端——「提示」板块独立承载消息栏 + 运行按钮就绪门控

- 状态：Pending
- 依赖：TASK-020/023（当前前端基线）
- 设计依据：`docs/adr/0012-tips-panel-button-gating.md`（权威）；ADR-0007 令牌；ADR-0008 §5 状态灯判定不变
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

把可变消息栏 `#status-line` 从「工作进度」带移到左栏新增「提示」卡（模型与参数之下、按钮之上）；工作进度带只留进度。运行按钮按就绪条件门控（未就绪禁用＋主动引导）。提示卡空闲显示静态占位。仅前端。

## 禁区

不改 `desktop/src-tauri/`、`src/`（Python）、`docs/`（组长维护）、RULES/AGENTS、vite.config/tauri.conf/capabilities；不引入框架/CDN/外链字体；运行时零网络；不 git commit/push；禁止提问；临时文件 scratch/；Google TS Style；tsc --noEmit strict 通过。不改状态灯六态判定/步骤状态机/三级联动/报告渲染/深色/设置证书教程。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 现状定位（先读）

- `desktop/index.html`：左栏 `.sidebar`（论文输入→模型与参数→`.actions`）；`.progress-band`（约 202-229）含 `#run-progress`/`ol#steps`/`dl#details`/`p#status-line`。
- `desktop/src/main.ts`：`statusLine` 引用(58)、`setStatusLine`(255-257，hidden=text==='')；`setRunning`(630-637，reviewBtn/extractBtn.disabled=value、cancelBtn.disabled=!value)；`startRun`(763-812，路径校验 showPathError+setStatusLine)；`deriveStatus`(289)/`updateGlobalStatus`(326)；`refreshSettings`(442)；pathInput input(1565)、browse handlers、reviewBtn/extractBtn click(1606-1611)、init(1855)。

## 改动清单

### 1. 新增「提示」卡 + 移动 status-line（index.html）
- 左栏 `.sidebar` 内、模型与参数卡之后、`.actions` 之前新增 `<section class="card tips-card" aria-labelledby="tips-title">`：标题「提示」（`#tips-title`）；内含静态占位 `<p id="tips-placeholder" class="hint tips-placeholder">运行进度、错误与操作提示将显示在此。</p>` 与移入的 `<p id="status-line" class="status-line" role="status" aria-live="polite" hidden></p>`。
- 从 `.progress-band` 删除 `#status-line`（工作进度带仅留标题+run-progress+steps+details）。

### 2. 占位切换（main.ts setStatusLine）
- `setStatusLine(text)`：设 statusLine.textContent=text、hidden=(text==='')；同步 `tipsPlaceholder.hidden = text.length>0`（有消息隐藏占位，无消息显示占位）。
- 初始化保持 `setStatusLine('')`（空闲显示占位）。

### 3. 运行按钮就绪门控（main.ts）
- 新增 `updateActionButtons()`：
  - `const path = pathInput.value.trim(); const hasPath = path.length>0; const isPdf = hasPath && path.toLowerCase().endsWith('.pdf');`
  - `const configured = currentSettings!==null && currentSettings.base_url.trim()!=='' && currentSettings.api_key.trim()!=='' && currentSettings.models.length>0;`
  - `reviewBtn.disabled = running || !hasPath || !configured;`
  - `extractBtn.disabled = running || !isPdf;`
  - `cancelBtn.disabled = !running;`
  - 可加 aria-disabled/title 说明禁用原因（如 review 禁用时 title「需先选择路径并配置模型」）。
- `setRunning(value)`：设 running=value、runProgress.hidden=!value、updateGlobalStatus()，按钮 disabled 改由 `updateActionButtons()` 统一设置（不再直接赋值）。
- 调用点：pathInput input 事件、browse 文件/文件夹选定后、`refreshSettings` 末尾、`setRunning`、init 读取设置后。确保 settings 异步刷新后门控正确。
- `startRun` 既有路径校验保留为防御兜底（门控后 rarely 触发）；其 setStatusLine 消息现落在「提示」卡。

### 4. 样式（style.css）
- `.tips-card` 沿用 card 令牌；`.tips-placeholder` muted 小字（--text-secondary）；`.status-line` 样式保留。提示卡在左栏正常堆叠，窄屏正常。

## 验证（同步跑完，返回真实数字）

1. `cd desktop && npm run build` ✓。
2. `cd desktop/src-tauri && cargo test`（应仍 40 passed）+ `cargo fmt --check` ✓。
3. `npm run dev` + curl 200（验证后关闭）；grep dist 无 mock 残留。
4. 浏览器（dev 预览桥）核对：左栏顺序 论文输入→模型与参数→提示→按钮；提示卡空闲显示占位；工作进度带无 status-line；空路径+未配置时 review/extract 灰禁；mock 导入证书+选 PDF 后 review 启用、extract（单 PDF）启用；运行中两按钮禁、取消启用；运行消息显示在提示卡而非工作进度带；状态灯判定不变。点击级若面板不可用则结构核对+代码审阅并注明缺口。

## 验收标准（组长复核）

build/cargo/fmt ✓；提示卡位置/占位/status-line 迁移正确；工作进度带纯进度；按钮门控条件正确（review=路径+配置，extract=单 PDF，cancel=运行中）且在各调用点重算；主动引导靠状态灯/模型 hint/灰禁；不回归既有功能；git status 仅前端文件。

## 交付报告（≤350 字）

完成事项、文件清单、命令数字、假设与待决、未验证 GUI 项。

## 验收记录

（组长验收后追加）