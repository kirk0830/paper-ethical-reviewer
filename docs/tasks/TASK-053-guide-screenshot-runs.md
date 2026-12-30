# TASK-053: 三模式教程截图采集（组长内置浏览器代截，用户授权）

- 状态：Accepted
- 依赖：TASK-052、TASK-056（最终 UI：新文案/四卡/max_tokens/分割线就位）
- 执行者：**组长本人**（用户 2026-12-30 明确授权：替教程子代理在开工前用内置浏览器截图）；不派子代理

## 背景

ADR-0018 §3 使用向导需三模式图文并茂截图。原方案为子代理 tauri dev 真实窗口运行；用户建议改由组长用内置浏览器代截（更方便）。dev 预览 mock 桥纯浏览器侧：不读写真实 settings.dat、不调真实 LLM、不弹真实资源管理器——零用户数据风险，无需备份还原。截图为**演示数据**，054 教程须注明「截图为演示数据」。

必读：docs/adr/0018-settings-tabs-usage-guide-wording.md §3 → docs/adr/0017-report-retention-export-batch-display.md → in-app-browser skill → scratch/TASK-052-delivery.md（新 ID 清单）→ scratch/TASK-056-delivery.md（max_tokens 与分割线）。

## 范围

1. **环境**：vite dev（localhost:1420，组长自启自用）+ 内置浏览器（node_repl + in-app-browser SDK，复用用户已开面板）；1440×900 级视口。
2. **三模式流程与截图**（mock 序列）：
   - 简单模式：默认单篇序列，输入 `D:\Downloads\sample-paper.pdf`，勾选导出（`?mockExport=ok` 或 mock 设置 export_enabled）→ ①输入+导出控件（新文案、可编辑态）②运行中进度带③完成报告④导出成功状态行/日志（含导出路径与命名）；
   - 经典模式：输入文件夹路径（mock path_kind=dir，单篇序列）→ ①输入+导出锁定态 placeholder②运行中完成报告④导出成功状态行（文件夹命名规则）；
   - 高级模式：`?mockBatch=1`（3 篇含失败/partial）→ ①运行中四列表格门控态②完成态表格+选中行+报告区③报告切换④某篇「打开文件夹」日志；
   - 补充：⑤设置通用卡（留底目录+打开按钮+**分割线**）⑥主模型卡（max_tokens textbox+帮助信息+分割线）。
   - 「导出落盘」与「混合结构报错」两步不用浏览器截图：落盘以目录清单文本块呈现（可引 scratch/task051 真实冒烟产物路径）；混合结构报错文案直接引 `scratch/task051/smoke/mixed.log` 实测原文做文本块。
3. **产物**：PNG ≥14 张存 `scratch/task053/shots/` + `manifest.json`（文件名/模式/步骤/要点/来源=dev 预览演示数据）。
4. **复核**：截图不得含密钥明文；控制台无异常；真实 settings.dat 零触碰（mock 浏览器侧）。

## 验收标准

- 截图清单与 manifest 齐全、覆盖三模式全流程与两个设置卡；054 可直接消费；git status 零代码改动。

## 禁区

- 不改代码/不 commit/push；不碰真实 settings.dat；不调真实 LLM；不提问。

## 交付报告格式

scratch/TASK-053-delivery.md：截图清单与 manifest 路径、每模式流程摘要、演示数据声明、假设与待决。

## 验收记录

- [2026-12-30] 验收：通过（组长自执行自验收，用户授权代截）。14 张 PNG + manifest.json 齐全，覆盖三模式全流程与两设置卡；目检 09 终态表格（三行状态色/门控/进度带批次节点）与 01/05 导出联动态确认有效；控制台 error 0；真实 settings 零触碰。过程缺陷（mock 重载丢证书态致空转截图）已修复重截并记录。文本块素材（落盘清单/混合结构报错原文）已备。
