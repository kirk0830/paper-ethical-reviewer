# TASK-048: CLI 导出参数、batch 测试夹具与文件夹报错指引

- 状态：Accepted
- 依赖：TASK-045、ADR-0017
- 派发对象：`-bqiao` 子代理（后端实现）

## 背景

首个用户反馈：文件夹输入报错、报告无导出入口、批量测试夹具缺失。用户裁定（ADR-0017，Accepted）：discover 契约不变仅改进报错文案；新增 CLI 导出参数与事件；建 batch 夹具补齐三种输入模式测试。本卡只做后端（CLI + tests + design.md 同步），桌面壳由 TASK-049/050 承接。

必读：`RULES.md`、`docs/design.md`、`docs/adr/0017-report-retention-export-batch-display.md`、`tests/README.md`。

## 范围

1. **混合结构报错指引**：`src/paper_ethical_reviewer/discover.py` L251-L252 的「混合结构」错误文案改为 ADR-0017 §1 的完整指引文案（两种合法结构）。其余 discover 报错不动。同步修正断言旧文案的既有测试（`tests/unit/test_discover.py` 混合结构用例附近）。
2. **batch 夹具**：`tests/fixtures/batch/paper-1/`、`paper-2/`、`paper-3/`，每目录含自造短正文 PDF + SI PDF（各 1 页、数句话即可，避免 token 浪费）。用 `tests/fixtures/pdf_factory.py` 生成；SI 文件名须命中 `_is_si_stem` 词表（如 `supporting_information.pdf`）；三篇正文内容互不相同（paper-id 不同）。附可复现生成脚本 `tests/fixtures/make_batch_fixtures.py`，生成产物（小 PDF）一并入库。夹具目录本身不得被测试写入（测试复制到 `tmp_path` 再用）。
3. **CLI 导出参数**：`review` 子命令新增互斥选项 `--export-dir DIR` 与 `--export-in-place`（`cli.py`）：
   - `--export-dir`：仅接受单文件输入；输入为目录时报错退出码 2。
   - `--export-in-place`：仅接受目录输入；输入为文件时报错退出码 2。
   - 两选项同传报错退出码 2。
4. **导出写入逻辑**（`pipeline.py`，`write_report` 成功之后）：
   - 命名与位置严格按 ADR-0017 §4：文件夹/批量 → 每篇源文件夹内 `paper-ethical-review-<YYYYMMDD-HHMMSS>.md`（本地时间）；单文件 → 导出目录内 `<正文stem安全化>-ethical-review-<timestamp>.md`。stem 安全化复用 discover `_sanitize_name`。同名冲突追加 `-2`、`-3`。
   - 导出内容仅 report.md 副本；partial 报告同样导出。全批失败（无 report.md）时不导出、不发事件。
   - 写入失败（权限/只读/路径失效）：留底不受影响，发 `export_fallback`，该篇仍记成功，不中断后续篇。
5. **新事件**（`events.py` / `pipeline.py`）：`report_exported` `{paper_id, path}`；`export_fallback` `{paper_id, reason}`。均在 `report_written` 之后发。
6. **事件补充（供 TASK-050 用）**：确认 `paper_started`（或 `run_started` 的 papers 列表）携带每篇源目录绝对路径字段 `source_dir`；若现有事件已有等价字段则复用并在交付报告注明，缺失则 additive 补上，不改既有字段语义。
7. **测试**：
   - 单元：导出命名（三种模式、时间戳格式、冲突后缀、stem 安全化）、参数互斥与类型不匹配报错、混合结构新文案。
   - 集成（fake LLM，`httpx.MockTransport`，禁真实 API）：用 batch 夹具覆盖三种输入模式跑通 pipeline；`--export-in-place` 批量逐篇落盘、单文件夹落盘；`--export-dir` 单文件落盘；写入失败回退（monkeypatch 写入抛 PermissionError）发 `export_fallback` 且该篇 ok；夹具 discover 分组正确（3 篇、角色正文/SI 正确）。
8. **文档同步**：`docs/design.md` CLI 参数、事件表、报告输出相关章节按本卡更新。

## 验收标准

- `pixi run ruff check .` 与 `pixi run ruff format --check .` 全绿。
- `pixi run pytest -q` 全部通过（基线 810 passed，只增不减、零回归）。
- 三种输入模式 + 导出成功/回退均有测试证据；混合结构新文案有断言。
- `git status` 仅含本卡范围文件；未动 `desktop/`。

## 禁区

- 不改 discover 分组契约（只改错误文案）；不动桌面壳；不执行 `git commit`/`git push`；不提问，歧义按 ADR-0017 或最合理默认执行并写入「假设与待决」。
- 测试禁真实网络/付费 API；禁真实论文 PDF；临时文件一律 `scratch/` 或 `tmp_path`。
- 密钥不入文件/日志/事件。

## 交付报告格式

交付 `scratch/TASK-048-delivery.md`：改动文件清单、测试新增数与 pytest 结果、事件字段最终形态（含 source_dir 结论）、假设与待决。回复 ≤ 150 字摘要。

## 验收记录

- [2026-12-30] 验收：通过。命令结果：ruff check ✓、ruff format ✓（88 files）、pytest 830 passed（基线 810，+20，零回归）；检查要点：混合结构新指引文案与断言一致、--export-dir/--export-in-place 互斥与类型校验退出码 2、导出命名/冲突后缀/回退链符合 ADR-0017 §4/§5、paper_started additive 增 source_name/source_dir、batch 夹具三篇齐全且生成脚本可复现、未动 desktop/。备注：pipeline 跨模块引用 discover._sanitize_name（私有名），不阻断，后续可提为公共工具。提交：9a4b441
