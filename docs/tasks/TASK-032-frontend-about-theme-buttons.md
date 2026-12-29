# TASK-032: 前端关于模态 + topbar 三按钮（主题文案/关于/设置）

- 状态：Accepted
- 依赖：TASK-029-fix（desktop/index.html、main.ts、style.css 刚被 029/029-fix 修改，须基于验收后状态）
- 设计依据：`docs/adr/0014-release-engineering-about-page.md` §4（权威，修订 ADR-0007 topbar）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

topbar 右上改为三按钮 **[主题切换][关于][设置]**：主题按钮文案随当前态显示「夜晚模式」（浅色态，可切深色）/「日光模式」（深色态，可切浅色），moon/sun 图标配合，aria-label 明确；新增「关于」模态，展示仓库链接与 bug 提交引导。

## 禁区

不改工作进度带/提示卡/按钮门控逻辑（029 刚定稿）；不改 Rust/CLI；不引入任何网络请求或外链跳转（运行时零网络、无 shell 插件，URL 一律纯文本可复制）；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/。

## 实施要点

- **关于模态**：复用现有设置模态的模式（焦点陷阱、Esc 关闭、遮罩点击关闭、焦点归还触发按钮）。内容：
  - 项目名「论文伦理审查」+ 一句话简介 + 版本 v0.1.0；
  - GitHub 仓库：`https://github.com/kirk0830/paper-ethical-reviewer`（纯文本，user-select:all，样式沿用 .tutorial-url 等等宽可选中文本类）；
  - bug 引导：「发现 bug？欢迎到仓库 Issues 提交：https://github.com/kirk0830/paper-ethical-reviewer/issues」（同为纯文本）；
  - 许可证：PolyForm Noncommercial 1.0.0（禁止商业使用）；
  - 开发者署名（沿用状态栏既有署名文案）。
- **主题按钮**：保留现有切换逻辑与持久化，仅改文案/图标随态更新（含初始化时按已存主题同步文案）；aria-label 与 title 同步。
- 按钮顺序：主题、关于、设置；样式与现有 topbar 按钮一致，不新增视觉体系。
- Google TypeScript Style；文案中文。

## 验证（返回真实结果）

1. `cd desktop && npm run build` ✓（工具链 PATH 导出照 TASK-010/012 卡）。
2. `cargo test`（src-tauri，若未改 Rust 可跳过并注明）。
3. 自查清单：浅色/深色两态文案正确、关于模态开/关（按钮/Esc/遮罩）、焦点归还、URL 纯文本无跳转、门控与提示卡不受影响。组长将用内置浏览器独立目检。

## 验收标准（组长复核）

build ✓；三按钮顺序与文案符合 ADR-0014 §4；关于模态内容齐全且零网络；模态可达性（焦点陷阱/Esc/归还）；029 成果不回归；git 范围仅 desktop/index.html、src/main.ts、src/style.css；组长浏览器独立目检两态与模态。

## 交付报告（≤300 字）

完成事项、文件清单、build 真实结果、假设与待决、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复核：git 范围仅 desktop/index.html、src/main.ts、src/style.css（tauri.conf 改动属 030 未触碰）✓；`npm run build` ✓（268ms）。**内置浏览器独立目检**（localhost:1420）：topbar 三按钮 [夜晚模式][关于][设置] ✓；主题 DOM 切换 dark↔light 文案/aria 同步、localStorage(per-theme) 持久化、**刷新后按存储态初始化文案正确** ✓；关于模态内容齐全（仓库/Issues URL、PolyForm Noncommercial、v0.1.0、署名）、**a[href]=0**、URL user-select:all ✓；打开焦点落 about-close-btn ✓；Esc/遮罩（target===aboutModal）/关闭按钮/底部按钮四路关闭 ✓；焦点陷阱 Tab 末→首、Shift+Tab 首→末回绕 ✓；**焦点归还 about-btn ✓**（合成 click 不移焦点致初测 false，显式 focus 后确认，代码审阅 openAbout 记录 activeElement 逻辑正确）；不回归：tips-body 128px、门控初始 disabled、进度带 H2+OL ✓。**验证缺口（如实记录）**：本会话内置浏览器真实鼠标事件投递失效（计数探针 clicks=0，activate 后仍 0，疑面板隐藏），组长改用 DOM 级功能验证+代码审阅+命中元素检查（elementFromPoint 命中按钮内 SPAN，无遮挡）；子代理已用 headless Edge CDP 真实事件验证焦点陷阱/Esc/遮罩/持久化，结论一致。提交：<hash 待回填>。