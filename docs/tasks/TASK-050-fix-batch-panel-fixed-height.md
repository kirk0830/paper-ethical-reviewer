# TASK-050-fix: 批量表格与报告区各自固定高度、独立滚动

- 状态：Accepted
- 依赖：TASK-050 首轮交付（已在工作区，未提交，保留并在其上修改）
- 派发对象：`-bqiao` 子代理（桌面壳前端）

## 背景

TASK-050 首轮交付功能走查通过，但**高度稳定硬验收项未实现**：任务卡在子代理开工后补充了用户裁定（提交 b44a48d，见 TASK-050 卡范围 1 末条与验收标准第 2 条），首轮实现仍是「表格 sticky + 与报告共用 panel-report 单一滚动容器、表格无高度上限」（交付报告假设 5）。批量篇数多时表格挤占报告区，滚动报告时表格随容器滚动，违反用户「页面不得再抖动」的要求。本卡只做剩余范围。

必读：`RULES.md`、`docs/adr/0017-report-retention-export-batch-display.md` §7、`docs/tasks/TASK-050-desktop-batch-table-progress.md`（含补充条款）、`scratch/TASK-050-delivery.md`、`desktop/src/style.css`（.tabpanel / .batch-table-wrap / .report-view）、`desktop/index.html`（#panel-report 结构）。

## 剩余范围（仅此三项）

1. **高度与滚动重构**（用户裁定，硬验收项）：
   - `#panel-report` 改 flex 纵向布局（`display:flex; flex-direction:column; overflow:hidden`），自身不再滚动。
   - 表格容器 `#batch-table-wrap`：`flex:none`，`max-height ≈ 14rem`（行数少时自适应收缩），`overflow-y:auto` 独立纵向滚动；表头在容器内 sticky；保留既有横向滚动与固定列宽。
   - 报告浏览区（report-empty / report-batch-empty / report-view）包进一个滚动容器（如 `#report-scroll`，`flex:1; min-height:0; overflow-y:auto`），占右列剩余高度、独立纵向滚动。
   - 二者滚动互不影响：滚动报告时表格保持可见；表格行数、报告长短变化不得引起右列以外任何板块位移（TASK-029 教训）。
   - 单篇模式（表格隐藏）报告区滚动行为与现状一致；`?mockPartial=1`、导出控件、提示卡等既有行为零回归。
2. **几何走查证据**：扩展或新写 CDP 脚本（scratch/，参考 task050-cdp-check.mjs 与 task049-lead-check.mjs 的选页/等待写法），在 `?mockBatch=1` 下实测并输出：
   - 运行中与结束后，左列、进度带、表格容器的 `getBoundingClientRect()` 前后一致；
   - 报告区 scrollTop 变化时表格容器 rect 与其 scrollTop 不变；
   - 表格行数多时（可用 mock 或临时注入行）表格容器高度 ≤ 上限且出现纵向滚动；
   - 切换长/短报告（paper-1 与 paper-3）其他板块零位移。
3. **文档同步**：`docs/design.md` §10 补 TASK-050/050-fix 条目（批量表格四列、门控、进度带单篇化、固定高度独立滚动）。

## 验收标准

- `npm run build`（tsc --noEmit + vite build）零错误。
- 上述几何走查证据齐全（输出存 scratch/）；首轮功能走查（task050-cdp-check.mjs）复跑仍通过。
- `git status` 仅 desktop/ 与 docs/design.md；首轮未提交改动保留，不推倒重写。

## 禁区

- 不改 CLI 与 Rust；不动首轮已实现的事件接线/门控逻辑（除非布局重构必需的最小改动）；不引入新依赖；不执行 git commit/push；不提问，歧义按任务卡或最合理默认执行并写入「假设与待决」。

## 交付报告格式

交付 `scratch/TASK-050-fix-delivery.md`：改动文件清单、build 结果、几何走查实测输出摘要、假设与待决。回复 ≤ 150 字摘要。

## 验收记录

- [2026-12-30] 验收：通过（与 TASK-050 合并验收，证据见 TASK-050 卡返工后验收记录）。检查要点：panel-report flex 纵向自身不滚动、表格 flex:none max-height:14rem 独立纵滚、report-scroll flex:1 min-height:0 独立纵滚、状态文本固定 40px 行高消除横向滚动条出现时的 10px 行高抖动、窄屏响应式保留、design.md §10 已同步、main.ts 仅 3 处滚动复位引用最小改动。提交：ef874a2
