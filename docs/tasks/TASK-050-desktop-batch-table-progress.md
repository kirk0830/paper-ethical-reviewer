# TASK-050: 桌面壳批量汇总表与进度带单篇化

- 状态：Accepted
- 依赖：TASK-049（open_folder 命令、导出 UI 就绪）、TASK-048（source_dir 事件字段）、ADR-0017
- 派发对象：`-bqiao` 子代理（桌面壳前端实现）

## 背景

ADR-0017 §7 已裁定批量展示方案：右列上方四列汇总表；「显示报告」完成后才可点；「打开文件夹」常开；底部进度带改为当前单篇进度；批量时 report_written 不自动覆盖报告区。本卡为前端为主（含 mock 桥），不改 CLI。

必读：`RULES.md`、`docs/adr/0017-report-retention-export-batch-display.md` §7、`desktop/src/main.ts`（handleRunEvent、showReport、步骤带）、`desktop/src/mock.ts`。

## 范围

1. **批量汇总表**：`run_started` count > 1 时在右列报告区上方渲染表格，四列：
   - 文件夹名称：论文 source_name（run_started papers / paper_started）；
   - 审查状态：复用步骤带节点文案（当前篇实时刷新，如「正在审查第 2/3 批」；完成篇定格「报告已写入」/「论文处理失败：…」/ partial 文案）。**列宽固定**，状态单元格溢出横向滚动（用户裁定）；
   - 「显示报告」按钮：该篇 `report_written` 后才 enabled；点击调既有 `read_report_markdown` 渲染该篇报告（用事件携带的报告路径/paper_id 定位）；
   - 「打开文件夹」按钮：调 TASK-049 的 `open_folder`，路径取该篇 `source_dir`（TASK-048 已保证事件携带）；始终 enabled。
   - 行状态与步骤带颜色语义一致（done/error/partial 区分）。
   - **高度稳定（用户补充裁定，2026-12-30，硬验收项）**：表格容器固定高度上限（建议 max-height ≈ 14rem，行数少时自适应收缩）+ 独立纵向滚动条（overflow-y: auto）；报告浏览区占右列剩余高度、独立纵向滚动。二者各自滚动互不影响：滚动报告时表格保持可见，表格行数/报告长度变化不得引起右列以外任何板块位移（参照 TASK-029 抖动教训）。实现提示：panel-report 改 flex 纵向布局（表格 flex:none + 报告区 flex:1 min-height:0 overflow-y:auto），替代当前 sticky + 单一滚动容器方案；表头在表格容器内 sticky。
2. **报告区行为**：批量模式下 `report_written` 不自动刷新报告区；报告区默认提示「点击表格中的『显示报告』查看对应报告」；单篇模式行为完全不变。切换新运行时清空旧表格与选择。
3. **进度带单篇化**：批量时进度带标题显示当前运行篇名（paper_started 驱动，现有重置逻辑保留），定位为单篇进度；全局批次结果仍由状态行「运行结束：成功 X 篇，失败 Y 篇」承担。单篇模式不变。
4. **mock 桥**：新增 `?mockBatch=1` 演示序列：3 篇（含 1 篇失败或 partial），完整事件序（run_started→逐篇 paper_started/…/report_written→run_finished），供浏览器走查表格按钮门控与报告切换。
5. **门禁**：`tsc --noEmit && vite build` 零错误；不引入新依赖。

## 验收标准

- 浏览器 mock 走查（组长独立复核）：mockBatch 下表格四列齐全、状态随事件刷新、显示报告门控正确、点击切换报告、打开文件夹调用正确路径、进度带显示当前篇名、失败篇文案正确。
- 高度稳定走查：批量运行中/完成后，表格与报告区各自独立滚动；滚动报告区时表格不动；切换长短报告、表格行数变化时左列与底部板块零位移（可用 CDP 测量关键板块 getBoundingClientRect 前后一致）。
- 单篇模式（现有 mock 序列）行为零回归。
- `git status` 仅含 desktop/ 范围。

## 禁区

- 不改 CLI 与 Rust 业务逻辑（open_folder 缺失等依赖问题只报告）；不执行 `git commit`/`git push`；不提问，歧义按 ADR-0017 或最合理默认执行并写入「假设与待决」。
- 不顺手重构无关 UI；不引入新 npm 依赖。

## 交付报告格式

交付 `scratch/TASK-050-delivery.md`：改动文件清单、build 结果、mock 走查 URL 与步骤、假设与待决。回复 ≤ 150 字摘要。

## 验收记录

- [2026-12-30] 首轮验收：不通过。命令结果：npm run build ✓（组长独立复跑）；功能面（四列表格、门控、报告切换、进度带篇名、mockBatch/单篇回归）交付走查证据齐全。不通过项：高度稳定硬验收项（范围 1 末条，用户补充裁定 b44a48d）未实现——表格 sticky 无高度上限、与报告共用单一滚动容器（交付报告假设 5）；子代理开工早于任务卡修订，属预期返工。另 design.md §10 未同步。返工卡：TASK-050-fix（剩余范围：高度/滚动重构 + 几何走查证据 + 文档同步），首轮改动保留在工作区。
- [2026-12-30] 返工后验收：通过（与 TASK-050-fix 合并验收）。组长独立复跑：npm run build ✓；task050fix-cdp-check.mjs 几何实测——运行中/结束左列、进度带、表格容器、报告区、状态栏 rect 全一致；报告区 scrollTop=240 时表格 scrollTop=0 且可见；注入至 15 行表格封顶 224px（14rem）出纵向滚动、表头 sticky、报告区 scrollTop 不受影响；长短报告切换零位移；单篇模式表格隐藏、报告区独立滚动。task050-cdp-check.mjs 功能复跑——四列齐全、paper-1 done/报告可点、paper-2 error/报告禁用、paper-3 partial/报告可点、进度带篇名、打开文件夹路径正确、单篇与 mockPartial 零回归、控制台异常 0。提交：ef874a2
