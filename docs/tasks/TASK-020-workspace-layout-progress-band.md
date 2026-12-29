# TASK-020: 前端布局微调——状态灯左下、左栏顺序、全宽「工作进度」地铁步骤带、去冗余「就绪」

- 状态：Accepted
- 依赖：TASK-019（当前前端基线）
- 设计依据：`docs/adr/0010-workspace-layout-progress-band.md`（权威）；ADR-0007 视觉令牌；ADR-0008 §4§5（被 0010 修订）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

按 ADR-0010 调整桌面壳主页布局：状态灯移左下、左栏卡片重排、运行按钮置左栏底、运行状态卡改为跨列全宽「工作进度」地铁式横向三步骤带、去除两处冗余「就绪」。仅前端，不改 Rust/Python/数据结构。

## 禁区

不改 `desktop/src-tauri/`、`src/`（Python）、`docs/`（组长维护）、RULES/AGENTS、`vite.config.*`/`tauri.conf.*`/`capabilities/`；不引入框架/CDN/外链字体；运行时零网络；不 git commit/push；禁止提问；临时文件放 `scratch/`；不写真实密钥；Google TypeScript Style；`tsc --noEmit` strict 通过。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 现状定位（先读确认）

- `desktop/index.html`：`.sidebar` 内顺序为 模型与参数卡(31-52) → 论文输入卡(54-92) → `.actions`(94-109) → `.status-card`(111-146)。`.status-card` 含 `card__head`（标题「运行状态」+ `#status-badge`「就绪」）、`#run-progress`、`ol#steps`（三 li：extract/llm/report，各含 `.step__dot`+`.step__label`）、`dl#details`、`p#status-line`「就绪」。`.statusbar`(756-774) 含 `#global-status`（dot+text）与 `.statusbar__credit`。
- `desktop/src/style.css`：`#app`(119-124) `grid-template-rows:56px 1fr auto`；`.workspace`(173) grid 两列；`.sidebar`(182) flex column；`.steps`(515) 3 列 grid、`.step`(524) 横向 dot+label；`.statusbar`(1414) `flex-direction:column;align-items:flex-end`；响应式 979px(1560)、reduced-motion(1592)。
- `desktop/src/main.ts`：`statusBadge`(56)/`statusLine`(60) 引用；`setStatusLine`(257)；`BADGE_TEXT`/`BADGE_ICON`(488-500)、`setBadge`(502-516)；`setBadge` 调用点约 876/956/976/1011-1014 及初始化；`setStatusLine('就绪')`(1918)；`setStep`/`resetSteps`/`finalizeSteps`(528-574) 状态机；`setRunning`(661)。

## 改动清单

### 1. 状态栏横向均衡（style.css `.statusbar`）
- 改 `flex-direction:row; justify-content:space-between; align-items:center; gap:var(--space-3)`。`#global-status` 在左、`.statusbar__credit` 在右（HTML 顺序已是 status 先 credit 后，保持）。署名仍灰色斜体小字靠右。
- 窄屏 ≤979px：允许 `flex-wrap:wrap`，署名仍靠右（`margin-left:auto`）。状态灯六态判定与文字不变。

### 2. 左栏重排 + 按钮置底（index.html `.sidebar` + style.css）
- 把「论文输入」卡移到「模型与参数」卡**之前**（论文输入在上、模型与参数在下）。
- `.actions` 移到左栏最后，并 `margin-top:auto` 固定到左栏底部（sidebar 已是 flex column）。
- 三级联动/禁用/提示/持久化逻辑不变。

### 3. 全宽「工作进度」带（index.html + style.css + main.ts 引用）
- 把 `.status-card` 整段从 `.sidebar` 移出，放到 `</main>`（workspace 结束）与 `<footer class="statusbar">` 之间，作为全宽兄弟节点；类名改 `.progress-band`（保留 card 视觉：surface 背景/分隔边框/圆角，横向内边距与 workspace 对齐）。
- `#app` 网格行改 `56px 1fr auto auto`（顶栏/工作区/工作进度/状态栏）；≤979px 的 `#app` 行同步改 `56px auto auto auto`。
- 标题「运行状态」→「**工作进度**」（`#status-title` 文案；id 可保留）。
- 保留 `#run-progress`（运行中显示）与 `dl#details`。

### 4. 地铁式横向三步骤（style.css `.steps`/`.step`，可微调 index.html li 内顺序）
- 视觉目标（标签在上、圆点在下、圆点间水平连线）：
  ```
  文本抽取         模型审查          报告生成
       o ---- o ---- o
  ```
- `.steps` 改横向 flex（三等分），每个 `.step` 纵排：`.step__label` 在上、`.step__dot` 在下（HTML 现为 dot 先 label 后，可用 CSS `order` 或调整 li 内顺序实现 label 在上）。
- 圆点间画水平连线（中性轨道色 `--separator`），串联三个圆点中心；首节点无左线、末节点无右线；已完成段可着主题色（可选，不强制）。连线垂直位置须对准圆点中心（标签行高固定，避免换行错位）。
- 圆点状态色与图标沿用现有 `setStep`（pending/active/done/error/skip），**不改状态机逻辑**，仅布局/连线样式。active 脉冲、reduced-motion 抑制保持。
- 窄屏保持横向（可缩小间距/字号），不堆叠成竖排。

### 5. 去冗余「就绪」（index.html + main.ts + style.css）
- **删除** `#status-badge` 元素、`setBadge` 函数、`BADGE_TEXT`/`BADGE_ICON`、全部 `setBadge(...)` 调用、`statusBadge` 引用；清理因此不再使用的 `RunBadge` 局部变量/类型（若仅此处用）。`card__head` 若只剩标题可简化。
- `#status-line` 改为**运行中动态说明行**：初始 `hidden`、文案清空；`setStatusLine(text)` 设 `hidden = text.length===0`；把初始化 `setStatusLine('就绪')`(1918) 改为 `setStatusLine('')`（隐藏）。运行中各 `setStatusLine(...)` 调用保留（显示动态进度）。空闲不再出现「就绪」。
- 删除/隐藏后确保无残留「就绪」字样于工作进度带；总体状态仅由底部状态栏承载。
- 清理 `.status-badge*` 相关 CSS（不再使用）；`.status-line` 样式保留（作为说明行）。

## 验证（同步跑完，返回最终数字）

1. `cd desktop && npm run build` ✓（tsc --noEmit + vite build）。
2. `cd desktop/src-tauri && cargo test`（应仍 40 passed）+ `cargo fmt --check` ✓。
3. `npm run dev` 起服务 + curl 首页 200（验证后关闭进程）。
4. grep `desktop/dist/assets/` 无 mock 残留。
5. 浏览器（dev 预览桥）结构核对：左栏顺序=论文输入→模型与参数→按钮（置底）；工作进度带全宽位于状态栏上方、标题「工作进度」、三步骤横向标签在上圆点在下有连线；状态栏左下灯+文字、右下署名；工作进度带内无「就绪」徽章/空闲就绪行。点击级交互若浏览器面板可用则验证运行流程步骤推进；不可用则做结构核对并在交付报告注明缺口。

## 验收标准（组长复核）

build/cargo/fmt ✓；布局符合 ADR-0010 五项；状态灯判定/步骤状态机/三级联动/报告渲染/深色模式不回归；git status 仅前端文件（index.html/main.ts/style.css，必要时 types.ts/mock.ts）；dist 无 mock 残留。

## 交付报告（≤400 字）

完成事项、文件清单、命令数字、假设与待决、未验证 GUI 项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`npm run build` ✓（index 29.83 kB / CSS 26.22 kB / JS 140.30 kB，徽章删除后体积下降）、`cargo test` 40 passed ✓、`cargo fmt --check` ✓、dist 无 mock 残留 ✓；git status 仅 3 前端文件（index.html/main.ts/style.css）。代码审阅：`statusBadge/setBadge/BADGE_*/RunBadge/status-badge` 零残留；`setStatusLine` 设 `hidden=text.length===0`、初始化 `setStatusLine('')`；左栏顺序 论文输入→模型与参数→`.actions`（`margin-top:auto` 置底）；`.progress-band` 位于 `</main>` 与模态/状态栏之间、全宽（margin 0 space-5 space-4）、标题「工作进度」、保留 run-progress/details；步骤 li 改标签在上圆点在下，`.steps` flex、`.step` column align-center，地铁连线 `.step::before/::after`（bottom:7px 对准圆心、首节点无左线/末节点无右线）；`#app` 行 `56px 1fr auto auto`（≤979px `56px auto auto auto`）；`.statusbar` row space-between align-center（窄屏 flex-wrap）。子代理内置浏览器（2560×1392）结构核对坐标 + mock 点击运行验证：extract active→done、llm/report done、进度条显隐正常、0 控制台错误、仅 localhost 请求。**采信的假设**：progress-band 用 workspace 水平内边距（符合卡约定）；连线中性轨道色（主题色已完成段为可选未实现）；status-line 运行结束退出文案保留至下次空闲重置（minor，非「就绪」，不阻断）。**未验证项**：像素级截图与真实 Tauri WebView 视觉（内置浏览器无可见视口 NATIVE_BROWSER_VIEWPORT_UNAVAILABLE），由用户运行确认。提交：本次 feat commit。