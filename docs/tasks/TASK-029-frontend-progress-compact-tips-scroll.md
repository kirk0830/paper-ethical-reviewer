# TASK-029: 前端——工作进度带紧凑化（标题步骤同行）+ 运行指标移入提示卡固定高度滚动

- 状态：Accepted
- 依赖：TASK-026（提示卡/门控基线）、TASK-028（同改 index.html，须 028 落地后派发）
- 设计依据：`docs/adr/0013-progress-band-compact-tips-scroll.md`（权威）；ADR-0007 令牌
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

工作进度带只留进度：标题「工作进度」与地铁步骤图**同行**（横向 flex），移除带内运行指标 dl 与独立 indeterminate 进度条。运行指标 dl `#details` 移入「提示」卡正文，正文**固定高度+overflow 滚动**（不足留空、超高滚动条，防抖动）。占位显隐联动 status-line 与 details。仅前端。

## 禁区

不改 `desktop/src-tauri/`、`src/`（Python）、`docs/`（组长维护）、RULES/AGENTS、vite.config/tauri.conf/capabilities；不引入框架/CDN/外链字体；运行时零网络；不 git commit/push；禁止提问；临时文件 scratch/；Google TS Style；tsc --noEmit strict。不改步骤状态机/状态灯判定/按钮门控/三级联动/报告渲染/深色/设置证书教程。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 现状定位（先读，注意 028 可能已改 .input-note）

- `desktop/index.html`：`.progress-band`（约 219-239）含 `h2#status-title`「工作进度」+ `#run-progress`(221-223) + `ol#steps`(224-237) + `dl#details`(238)。提示卡 `.tips-card`（约 97-109）含标题「提示」+ `#tips-placeholder` + `#status-line`。
- `desktop/src/main.ts`：`runProgress` 引用(57)、`detailsEl`(59)、`tipsPlaceholder`(59 附近)、`setStatusLine`(256-259)、`renderDetails`(约 590-608，detailsEl.hidden=count===0)、`setRunning`(651-656，含 runProgress.hidden=!value)。

## 改动清单

### 1. 工作进度带紧凑化（index.html + style.css + main.ts）
- `.progress-band` 内仅留 `h2#status-title`「工作进度」+ `ol#steps`；**删除 `#run-progress` 与 `dl#details`**（details 移入提示卡）。
- style.css：`.progress-band` 改 `display:flex; flex-direction:row; align-items:center; gap:var(--space-4)`；标题 `flex:none`；`.steps` `flex:1`（保持地铁横向与连线）。一行紧凑，窄屏可换行但标题与步骤尽量同行。
- main.ts：删除 `runProgress` 引用与 `setRunning` 中 `runProgress.hidden=!value` 行（步骤 active 脉冲指示运行）；清理 `.progress`/`.progress__bar` 无用 CSS（若仅此处用）。

### 2. 运行指标移入提示卡 + 固定高度滚动（index.html + style.css + main.ts）
- 提示卡 `.tips-card` 内新增正文容器 `<div class="tips-body">`，包裹 `#tips-placeholder`、`#status-line`，并把 `dl#details` 移入（置于 status-line 之后）。
- style.css：`.tips-body { height:15rem; overflow-y:auto; display:flex; flex-direction:column; gap:var(--space-2); }`（固定高度，不足留空、超高滚动；高度值可微调但须固定不随内容变）。`.details`/`.detail` 样式沿用。
- main.ts：新增 `updateTipsPlaceholder()`：`tipsPlaceholder.hidden = !statusLine.hidden || !detailsEl.hidden`（任一有内容则隐占位）；`setStatusLine` 与 `renderDetails` 末尾调用它。renderDetails/setStep 逻辑不变。

## 验证（同步跑完，返回真实数字）

1. `cd desktop && npm run build` ✓。
2. `cd desktop/src-tauri && cargo test`（应仍 40 passed）+ `cargo fmt --check` ✓。
3. `npm run dev` + curl 200（验证后关闭，勿杀他人服务）；grep dist 无 mock 残留。
4. 浏览器（dev 预览桥，面板可用则点击级）：工作进度带标题与步骤同行、无指标表/无独立进度条；提示卡含 status-line+details、固定高度、运行后指标超高出滚动条且板块不抖动；空闲占位、运行中消息+指标、占位联动正确；门控/状态灯/报告不回归。面板不可用则结构核对+代码审阅注明缺口。

## 验收标准（组长复核）

build/cargo/fmt ✓；工作进度带一行（标题+步骤）、无 details/run-progress；details 在提示卡固定高度滚动；占位联动正确；防抖动（高度固定）；不回归既有功能；git 仅前端文件。

## 交付报告（≤350 字）

完成事项、文件清单、命令数字、假设与待决（固定高度值）、未验证 GUI 项。

## 用户细化反馈（2026-12-29，交付后、验收前）

用户目检 dev 预览后指出：「提示」板块高度太高（15rem/240px），把整个左列撑出了滚动条。要求：① 左列自身的固定高度+滚动条机制**保留**（用户认可）；② 「提示」卡正文给**更矮的固定高度+内部滚动条**。→ 本卡按原契约验收，高度矮化另派 TASK-029-fix（ADR-0013 §2 已补细化条款）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：`npm run build` ✓（tsc strict + vite 295ms）、`cargo fmt --check` ✓、`cargo test` **40 passed** ✓；git 范围仅 desktop/index.html、src/main.ts、src/style.css ✓。**内置浏览器几何实测**（localhost:1420，innerH=1209）：进度带高 74px、子元素仅 H2#status-title+OL#steps、标题与步骤 centerY 均 1123（同行）✓；#run-progress 已移除 ✓；dl#details 已在 .tips-body 内 ✓；.tips-body 固定 240px、overflow-y:auto ✓；空闲占位可见 ✓。**运行态模拟**（注入 10 行指标）：左列溢出 9px（出现滚动条，即用户反馈点）；高度扫描 240→96px：≤200px 时左列溢出归零。**用户细化反馈**（见上节）另派 TASK-029-fix 矮化至 8rem/128px，本卡按原契约（15rem 为卡默认）验收。提交：<hash 待回填>。