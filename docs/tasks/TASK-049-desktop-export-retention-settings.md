# TASK-049: 桌面壳报告导出 UI、留底目录可见化与注入

- 状态：Accepted
- 依赖：TASK-048（CLI 导出参数与事件就绪）、ADR-0017
- 派发对象：`-bqiao` 子代理（桌面壳实现）

## 背景

ADR-0017 §2/§3/§5/§6 已裁定：设置页展示报告留底目录；操作页新增「报告导出」checkbox 与模式联动路径框；Rust 按输入类型注入 CLI 导出参数。本卡只做桌面壳（Rust + 前端 + mock 桥），不改 CLI 业务逻辑。

必读：`RULES.md`、`docs/design.md`、`docs/adr/0017-report-retention-export-batch-display.md`、`docs/tasks/TASK-048-cli-export-fixtures-error-guidance.md`（事件与参数契约）、`desktop/` 现有代码。

## 范围

1. **Rust 设置与注入**：
   - `settings.rs`：Settings 增 `export_enabled: bool`（默认 false）、`export_dir: String`（默认 ""）；旧 settings.dat 缺键按默认迁移（沿用 cache_dir 迁移模式），DPAPI 加密存储不变。
   - `cli.rs`/`lib.rs`：`start_run` 用 `std::fs::metadata` 判定输入路径类型；`export_enabled` 时文件输入注入 `--export-dir <export_dir>`（export_dir 为空则不注入并视为未启用导出），目录输入注入 `--export-in-place`。
   - 新 Tauri command `open_folder(path)`：校验路径存在且为目录后以系统文件管理器打开（Windows `explorer.exe`），非法路径返回错误；供设置页留底目录按钮与 TASK-050 表格按钮复用。
   - 新 Tauri command `path_kind(path)`：返回 `file` / `dir` / `missing`，供前端导出控件模式联动（输入框变化时调用，防抖 ≤300ms）。
2. **设置页留底目录**（ADR-0017 §2）：展示报告留底目录 `%APPDATA%\paper-ethical-reviewer\reports`（只读文本）+「打开文件夹」按钮（调 open_folder）+ 说明文案「所有审查报告均自动留底于此（report.md / report.json / llm_raw.txt），需要时自取」。不新增开关。
3. **操作页导出控件**（ADR-0017 §3）：「报告导出」checkbox 默认不勾选，状态持久化到 settings；勾选后显示路径输入框 +「浏览」按钮（dialog 插件目录选择）：
   - `path_kind` 为 file：路径框可编辑，placeholder「设置导出目录」；
   - 为 dir：路径框与浏览按钮 disabled，placeholder「报告将自动保存在对应文件夹中」；
   - 为 missing：按文件模式可编辑（与现有运行门控一致，运行时再报错）；
   - 路径输入变化实时刷新联动；未勾选时控件隐藏。
4. **事件处理**：`report_exported` → 状态行/提示卡「报告已导出：<path>」；`export_fallback` → 提示卡警示「导出失败（<reason>），报告已留底于留底目录」，不影响运行状态与成功判定。
5. **mock 桥**：`mock.ts` 支持新 commands（open_folder/path_kind/settings 新字段）；回放序列加入 report_exported / export_fallback 演示（可用 URL 参数控制）。
6. **测试**：cargo test 覆盖设置迁移（缺键默认）、导出参数注入（文件/目录/未启用/空目录四分支）、open_folder 路径校验；前端门禁 `tsc --noEmit && vite build` 通过。
7. **文档同步**：`docs/design.md` 桌面壳设置与命令表章节。

## 验收标准

- `cargo test`（desktop/src-tauri）全绿（基线 56 passed，只增不减）；`npm run build`（tsc + vite）零错误。
- 浏览器 mock 走查：勾选/取消导出、文件/文件夹路径联动锁定、留底目录按钮、fallback 提示均有演示路径。
- `git status` 仅含 desktop/ 与文档范围；未动 CLI 源码与 tests/（CLI 侧问题只报告）。

## 禁区

- 不改 CLI 业务逻辑与 discover 契约；不执行 `git commit`/`git push`；不提问，歧义按 ADR-0017 或最合理默认执行并写入「假设与待决」。
- 凭据不落明文；open_folder 不得执行任意命令（仅 explorer 打开已存在目录）。
- 不顺手重构无关 UI。

## 交付报告格式

交付 `scratch/TASK-049-delivery.md`：改动文件清单、cargo/build 结果、mock 走查 URL 与步骤、假设与待决。回复 ≤ 150 字摘要。

## 验收记录

- [2026-12-30] 验收：通过。命令结果：cargo test 63 passed（基线 56，+7）、npm run build（tsc+vite）✓；组长独立浏览器走查（headless Edge CDP）：默认未勾选且控件隐藏、文件模式可编辑 placeholder「设置导出目录」、浏览选目录、report_exported 事件与状态行、文件夹模式锁定 placeholder「报告将自动保存在对应文件夹中」、取消勾选隐藏、export_fallback 警示 toast 且运行仍记成功、留底目录只读显示+说明文案+打开按钮、无控制台错误/外部请求。检查要点：export_args 四分支与 ADR-0017 一致、open_folder 仅 explorer 打开已校验目录、settings serde 默认迁移。备注：新增只读命令 get_reports_dir 为合理补充（假设 1 采纳）；走查脚本选页需按 URL 过滤并等待异步加载（scratch/task049-lead-check.mjs）。提交：e5c1a0d
