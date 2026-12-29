# TASK-029-fix: 提示卡正文矮化（15rem→8rem），左列滚动保留

- 状态：Accepted
- 依赖：TASK-029（已验收）；与 TASK-030 并行（030 只改根文件/src-tauri 配置，不碰前端）
- 设计依据：`docs/adr/0013-progress-band-compact-tips-scroll.md` §2 高度细化条款（用户 2026-12-29 二次反馈，权威）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

用户反馈：「提示」板块 240px 太高，把左列撑出滚动条。把 `.tips-body` 固定高度由 `15rem` 改为 **`8rem`（128px）**，`overflow-y:auto` 与其余机制不变。左列自身的固定高度+滚动条**保留**（用户认可，兜底）。组长已实测：当前窗口 innerH=1209 运行态左列溢出 9px，高度 ≤200px 即归零；128px 留 112px 余量。

## 禁区

只改 `desktop/src/style.css` 的 `.tips-body` 高度值（若 8rem 实测仍撑出左列滚动，可再下调至 7rem/6rem 并在报告注明实测依据；不得改为自适应/max-height 随内容变）。不改 index.html/main.ts/Rust/Python/docs（组长维护）；不动进度带/门控/占位联动/状态机；不 git commit/push；禁止提问；临时文件 scratch/。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 验证（同步跑完，返回真实数字）

1. `cd desktop && npm run build` ✓。**注意**：TASK-030 可能并发跑 vite/tauri 构建，本卡构建放最后，遇 dist/ 竞争等待约 60s 重试。
2. 浏览器（dev localhost:1420，勿杀他人服务）：空闲态 .tips-body clientHeight=128、左列 scrollHeight==clientHeight（溢出 0）；模拟运行态（向 #details 注入 10 行 .detail 后 hidden=false）：tips-body scrollHeight>clientHeight 出**内部**滚动条、左列溢出仍 0（innerH≥1209 时）；占位联动不回归。测完恢复空闲态（清空 details 并 hidden=true）。
3. 面板不可用则 DOM/几何 evaluateScript 实测代替，注明缺口。

## 验收标准（组长复核）

build ✓；.tips-body 固定 128px（或实测更矮值）+内部滚动；左列机制保留且常规窗口不滚动；其余零回归；git 仅 style.css（或最小前端文件）；组长独立浏览器复测。

## 交付报告（≤200 字）

改动行、build 结果、空闲/运行态几何数字、假设与待决。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复核：git diff 仅 style.css `.tips-body` height 15rem→8rem 一行 ✓；`npm run build` ✓（314ms）。**内置浏览器独立几何实测**（localhost:1420，innerH=1209）：空闲 tips-body clientH=scrollH=128、左列溢出 0、占位可见 ✓；模拟运行态（10 行指标）scrollH=236>clientH=128 出**内部**滚动条、左列溢出仍 0 ✓；恢复空闲后占位可见、溢出 0 ✓。子代理假设采信：其会话 node-repl 不可用，改 headless Edge CDP 实测（组长已用内置浏览器独立复测，结论一致）。提交：<hash 待回填>。