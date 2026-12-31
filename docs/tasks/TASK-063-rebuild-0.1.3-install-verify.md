# TASK-063: 版本号同步 0.1.3 + 重建装机 + 更新检查真实窗口验证

- 状态：Accepted
- 依赖：TASK-062 Accepted
- 派发对象：`computational-chemistry-researcher-bqiao`

## 背景

0.1.3 迭代第二卡：把更新检查功能（TASK-062）做成可安装产物并装机验证。本卡**不 push、不 tag、不发 Release**（TASK-064 另行执行，用户已授权发布节奏）。此时远端最新 Release 仍为 v0.1.2，本机装 0.1.3 后「检查更新」应判为**已是最新版本**（remote ≤ local），顶栏无更新链接——这是本卡的真实负向验证路径；正向路径（链接出现）在 TASK-064 发布后用测试包验证。

必读：AGENTS.md → RULES.md → docs/guide/build.md → docs/tasks/TASK-059-rebuild-0.1.2-inplace-full.md（重建范本）→ scratch/TASK-062-delivery.md（更新检查实现与走查机制）。

## 范围

### 1. 版本号同步 0.1.3（九处清单，逐一核对）

`pyproject.toml`、`desktop/package.json`、`desktop/src-tauri/Cargo.toml`、`desktop/src-tauri/tauri.conf.json`、`src/paper_ethical_reviewer/__init__.py` 的 `__version__`、`README.md`「当前版本」行、`tests/unit/test_cli_config.py` 的 `--version` 硬编码断言、`desktop/index.html` 主审查输入区提示中的版本串。关于页版本已动态化（get_app_version），确认无新硬编码。Cargo.lock 本包条目由构建自动更新。完成后全仓 grep `0.1.2` 零残留（排除 .git/.pixi/node_modules/target/scratch/dist/docs 历史文档与 Cargo.lock 依赖项）。

### 2. 重建与门禁

- sidecar：`pixi run pyinstaller scripts/paper-review.spec`（distpath/workpath 在 scratch/task063/）；`--version`=0.1.3、`review --help` 五参数（--export-dir/--export-in-place/--max-tokens/--cert/--cache-dir）齐全；复制到 desktop/src-tauri/binaries/ 既定名。
- NSIS：npm run build + tauri build（SimpChinese 配置不动）；产物路径与 sha256 记录。
- 门禁复跑：pytest 871 基线、cargo（062 后新基线）、ruff check/format、npm build 零错误。

### 3. 静默装机与取证

/S 就地覆盖；三件套取证 0.1.3（注册表 DisplayVersion、主程序 VersionInfo、安装目录 sidecar --version/--help）。

### 4. 真实窗口验证（安装版 0.1.3，证书已导入的用户 settings）

用户 settings.dat 先备份后字节级还原（sha256 校验）。截图存 scratch/task063/：

1. 顶栏三按钮 [夜晚模式][使用向导][设置]，无关于按钮、无更新链接（remote v0.1.2 ≤ local 0.1.3）。
2. 设置五选项卡，关于选项卡：原关于内容完整（版本动态显示 v0.1.3）+ 全宽分割线 + 「获取最新版本」section 布局（第一行左「最新版本」右「检查更新」）。
3. 启动静默检查已发生（无打扰）；手动「检查更新」→ 成功态「已是最新版本」，最新版本行显示 0.1.2，release note 渲染 v0.1.2 正文（Markdown 排版正确、无风险徽章）。
4. 「前往下载页」点击 → 系统浏览器打开 v0.1.2 Release 页（取证浏览器进程/URL 后关闭）。
5. release note 内锚点（如有）点击不导航应用窗口。
6. 设置面板长 note 滚动稳定（导航/模态几何不动）。
7. 网络失败降级：若真实检查失败，如实记录实际表现（不 toast、不阻塞、关于 tab 显示失败文案可重试）；失败态 UI 以 062 dev 走查证据为准，不强制断网复现。

### 5. CLI 快速冒烟

安装目录 sidecar 单文件真实审查一次（--cert dist/handoff/paper-ethical-reviewer.cert，scratch 副本样本，零系统环境变量注入）：退出码 0、报告生成、llm_finished calls=1。确认版本号改动未破坏 sidecar。

## 验收标准

九处版本同步且 grep 零残留；三件套取证 0.1.3；七项窗口验证证据齐全（负向路径：无链接+已是最新版本）；settings 还原 sha 一致；门禁全过；不推远端；git status 仅版本号文件与 sidecar 二进制（若入库策略允许）。

## 禁区

- 不 commit/push/tag/Release；不改业务逻辑（缺陷只报告）；不写夹具原目录；密钥不入文件/日志/截图；不提问；构建产物在 scratch/ 或既定输出目录；测试包/临时版本标记不得遗留到工作区。

## 交付报告格式

scratch/TASK-063-delivery.md：版本同步清单与 grep 证据、构建/装机取证、七项窗口验证与截图清单、CLI 冒烟证据、settings 还原证据、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-31] 验收：通过。组长独立复跑：cargo 71 passed、npm build 零错误、pytest 871 passed、ruff 过；独立三件套取证 0.1.3（注册表 DisplayVersion、主程序 FileVersion、安装目录 sidecar --version）；独立 grep 0.1.2 残留仅 mock.ts dev 演示数据与 lib.rs 单测 URL 夹具（合理保留，假设 1 采纳）；截图 gui-05 目检负向路径符合裁定（顶栏三按钮无链接、关于 v0.1.3 动态、「最新版本：0.1.2（已是最新版本）」+ v0.1.2 note Markdown 渲染、分割线全宽、第一行左版本右按钮）；settings.dat 还原 sha 一致；CLI 冒烟 exit 0、calls=1、无抢救；密钥扫描 0 命中。假设 3（/S 须 PowerShell 防 MSYS 路径转换）合理采纳。提交：230702c