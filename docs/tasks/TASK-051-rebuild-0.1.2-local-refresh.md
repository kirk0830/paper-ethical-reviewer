# TASK-051: 重建 0.1.2 安装包并本机刷新验证（含 048~050 全部改动）

- 状态：Accepted
- 依赖：TASK-048、049、050/050-fix（均已 Accepted）、TASK-047（发布流程范本）
- 派发对象：`-bqiao` 子代理（构建与装机验证）

## 背景

首个用户反馈的三点需求（导出/报错指引/批量展示）已实现并验收，但本机安装版仍为 0.1.1。用户已授权刷新本地安装。本卡重建 sidecar 与 NSIS 安装包、静默装机、真实冒烟与真实窗口验证。**仅本地，不推 tag、不发 GitHub Release、不 git push。**

必读：`RULES.md`、`docs/guide/build.md`、`docs/guide/usage.md`（工具链激活）、`docs/tasks/TASK-047-release-0.1.1-nsis-zh-e2e-cert.md`（流程与取证范本）、`docs/adr/0017-report-retention-export-batch-display.md`。

## 范围

1. **版本号同步 0.1.2**（无单一真源，逐处核对）：`pyproject.toml`、`desktop/package.json`、`desktop/src-tauri/Cargo.toml`、`desktop/src-tauri/tauri.conf.json`、`src/paper_ethical_reviewer/__init__.py`；两处易漏硬编码：`desktop/index.html` 输入区提示文案与关于页 `span.about-version`。`tests/unit/test_cli_config.py` 的 --version 断言随常量自动对齐。完成后全仓 grep `0\.1\.1` 应无源码命中（Cargo.lock 由构建更新、历史文档除外）。
2. **sidecar 重建**：`pixi run pyinstaller scripts/paper-review.spec --noconfirm --distpath scratch/… --workpath scratch/…`；验证产物 exe `review --help` 含 `--export-dir`/`--export-in-place`、`--version` 为 0.1.2；复制到 `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe`。
3. **NSIS 重建**：按 build.md 流程（npm ci/build + tauri build，NSIS 简体中文配置不动）；产物在 `desktop/src-tauri/target/release/bundle/nsis/`。
4. **静默装机**：`/S` 安装（必要时先卸载旧版）；取证：注册表 Uninstall 项 DisplayVersion=0.1.2、主程序 VersionInfo、安装目录 sidecar `--version` 与 `review --help` 新参数（NSIS 包体字节检索不可靠，按 TASK-047 四步取证法）。
5. **CLI 真实冒烟（证书注入，用户已授权）**：凭据一律 `--cert dist/handoff/paper-ethical-reviewer.cert`，不依赖系统环境变量；样本用 `tests/fixtures/batch` 的**scratch 副本**（严禁写入 tests/fixtures 原目录）：
   - 单文件 + `--export-dir scratch/…`：验证导出文件命名 `<stem>-ethical-review-<时间戳>.md`；
   - 批量副本 + `--export-in-place`：验证每篇文件夹内 `paper-ethical-review-<时间戳>.md`；
   - 混合结构目录触发新指引文案（退出码 2）。
   - 密钥不得出现在任何日志/报告/交付物。
6. **真实窗口验证（安装版）**：启动装机版，验证①设置页留底目录显示真实 `%APPDATA%` 路径+打开按钮可用；②勾选「报告导出」输入文件/文件夹路径的联动锁定与 placeholder；③指向 scratch 批量副本真实跑一批（3 篇短样本，证书已配置于设置或经壳注入），验证右列四列表格、显示报告门控与切换、打开文件夹、表格限高独立滚动、进度带篇名。截图存 scratch/ 作为证据。
7. **文档**：`docs/guide/` 如有版本相关说明同步；本卡验收记录由组长填写。

## 验收标准

- 源码版本一致（grep 证据）；pytest 全绿（830 基线）；cargo test 63 基线；npm build 零错误。
- 装机取证三件套（注册表/VersionInfo/sidecar --help）齐全。
- CLI 冒烟三种场景产物与事件证据齐全；真实窗口截图覆盖上述 6 项。
- `git status` 仅版本号文件与 sidecar 二进制（若入库策略允许）及文档；不推远端。

## 禁区

- 不 git commit/push/tag、不发 Release；不写 tests/fixtures 原目录；不改业务逻辑（构建暴露的缺陷只报告，由组长另立卡）；密钥不落文件/日志；不提问，歧义按最合理默认执行并写入「假设与待决」。
- 构建产物与中间文件一律 scratch/ 或既定输出目录；不污染仓库根。

## 交付报告格式

交付 `scratch/TASK-051-delivery.md`：版本同步清单与 grep 证据、构建/装机取证、冒烟产物路径与事件摘要、真实窗口截图清单、假设与待决。回复 ≤ 150 字摘要。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复核：注册表 DisplayVersion=0.1.2、主程序 FileVersion=0.1.2、安装目录 sidecar --version=0.1.2 且 review --help 含 --export-dir/--export-in-place；全仓源码 grep 0.1.1 零命中；pytest 830 passed；导出产物命名实测正确（alpha-paper-ethical-review-<时间戳>.md 与批量三篇 paper-ethical-review-<时间戳>.md）；混合结构新指引文案实测触发（退出码 2）；10 张真实窗口截图齐全，目检 gui-09（四列表格/选中行/报告区独立滚动/进度带篇名）与 gui-04（文件夹模式锁定 placeholder）符合 ADR-0017。密钥扫描 0 命中、settings.dat 字节级还原（sha256 一致）。备注：①README 版本行与 test_cli_config 硬编码断言由子代理一并同步（合理）；②观察项「7 篇短样本 6 篇触发截断抢救」非本卡引入，已另行向用户报告待裁定。提交：a86924e
