# TASK-053: 三种输入模式真实运行截图采集（使用向导素材）

- 状态：Pending
- 依赖：TASK-052（新文案/新设置页）、TASK-056（max_tokens 设置项就位；截图须反映最终 UI）
- 派发对象：`-bqiao` 子代理（运行与截图，不改代码）

## 背景

ADR-0018 §3：使用向导需图文并茂，截图来自单文件/单文件夹/批量三种输入各一次真实运行的过程截屏。本卡只运行与截图，产物在 scratch/task053/，不改任何仓库代码。

必读：AGENTS.md → RULES.md → docs/adr/0018-settings-tabs-usage-guide-wording.md §3 → docs/adr/0017-report-retention-export-batch-display.md（导出/表格行为）→ docs/guide/build.md（工具链）→ scratch/TASK-051-delivery.md §5（真实窗口 CDP 驱动与 settings 保护范本）。

## 范围

1. **环境**：用 `npm run tauri dev` 起真实窗口（前端含 052/056 新 UI；CLI 经 find_cli 命中 pixi 环境）；工具链按 build.md 激活。用户 settings.dat 已含证书——**启动前备份、结束后字节级还原**（sha256 校验，范本 TASK-051）；测试中如需改设置（勾选导出、按 TASK-055 实测推荐值设置 max_tokens 以力求报告无截断抢救标注）结束一律还原。
2. **样本**：tests/fixtures/batch 的 scratch 副本构造三种输入：single/（仅正文 PDF）、classic/（正文+SI 平铺）、batch/（三个子文件夹）。严禁写入夹具原目录。
3. **运行与截图**（每种模式一次完整真实运行，证书凭据来自设置，零系统环境变量）：
   - 简单模式：输入单文件 + 勾选导出 + 选定导出目录 → 截①输入与导出控件（新文案）②运行中进度带③完成报告④资源管理器中导出文件（命名含正文前缀）；
   - 经典模式：输入 classic 文件夹（导出锁定态）→ 截①输入与锁定 placeholder②运行中③完成报告④文件夹内 paper-ethical-review-<时间戳>.md；
   - 高级模式：输入 batch 根目录 → 截①运行中四列表格（门控态）②完成态表格+选中行+报告区③报告切换④某篇文件夹内导出文件；
   - 另截⑤设置页通用设置卡（留底目录+打开按钮）⑥混合结构报错提示（构造 mixed 目录触发，退出码 2 的日志/状态展示）。
   - 截图窗口统一尺寸（建议 1440×900），PNG 存 scratch/task053/shots/，manifest.json 记录每张文件名/模式/步骤/要点。
4. **如实记录**：若报告出现截断抢救标注，记录于交付报告（不隐瞒不修饰）；密钥不得入镜（避免截 API Key 明文区域；证书锁定态可截）。
5. **清理**：关闭应用与资源管理器窗口、无残留进程；settings 还原证据。

## 验收标准

- 三种模式运行成功证据（事件/日志）+ 截图清单齐全（≥14 张）+ manifest.json；settings 还原 sha256 一致；git status 零代码改动。

## 禁区

- 不改代码/不 commit/push；不写夹具原目录；不提问；真实 LLM 调用仅限短样本（已授权证书测试）。

## 交付报告格式

scratch/TASK-053-delivery.md：运行结果摘要、截图清单与 manifest 路径、截断观察、settings 还原证据、假设与待决。回复 ≤150 字。
