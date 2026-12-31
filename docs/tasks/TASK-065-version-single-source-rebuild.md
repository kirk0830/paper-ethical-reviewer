# TASK-065: 版本号单源化重构 + 重建装机复验（ADR-0023，0.1.3 带单源出门）

- 状态：Accepted
- 依赖：ADR-0023（Accepted）；TASK-063（其构建产物由本卡重建取代）
- 派发对象：`computational-chemistry-researcher-bqiao`
- 授权：用户 2026-12-31 裁定「现在插卡，0.1.3 带单源出门」+「输入提示去版本化」

## 背景

版本号现状为一份真真相（`__init__.__version__`）+ 八份手工副本 + 零门禁。本卡按 ADR-0023 单源化：改版本只改一行，其余派生 + 门禁兜底。**版本值保持 0.1.3 不变**（本卡是 plumbing 重构，不是升版本）。因构建输入变化，TASK-063 的 sidecar/NSIS/装机验证失效，本卡须重建 + 重装 + 复验负向路径。本卡不 push、不 tag、不发 Release（TASK-064 在本卡之后）。

必读：AGENTS.md → RULES.md → docs/adr/0023-version-single-source.md → docs/tasks/TASK-063-rebuild-0.1.3-install-verify.md（重建/取证范本）→ docs/guide/build.md → pyproject.toml（hatchling 后端）→ pixi.toml（editable 安装与 tasks）。

## 范围

### 1. 单源化改动

- `pyproject.toml`：`[project]` 删静态 `version`、加 `dynamic = ["version"]`；加 `[tool.hatch.version] path = "src/paper_ethical_reviewer/__init__.py"`。**实测**：pixi editable 环境下 `importlib.metadata.version("paper-ethical-reviewer")` 与 `pixi run paper-review --version` 均为 0.1.3。
- `tests/unit/test_cli_config.py`：断言去字面量，只比 `__version__`。
- `desktop/index.html` 输入区提示去版本化：「注意：主审查仅支持 PDF 文件，SI 若为 Microsoft Word 文档等格式请先手动转为 PDF 再使用。可选数值取证（默认关闭）可直接读取 xlsx/csv/txt 补充材料数据文件，无需转换。」（其余文案不动）。
- `scripts/sync_version.py`（新）+ pixi task `sync-version`：从 `__version__` 派生写 `desktop/package.json`、`desktop/src-tauri/Cargo.toml`、README「当前版本」行；保留各文件其余字段与格式；**幂等**（连跑两次 git diff 为空）。
- `desktop/src-tauri/tauri.conf.json`：`version` 改 `"../package.json"`（路径形式）。
- `tests/unit/test_version_single_source.py`（新，门禁）：断言 package.json / Cargo.toml / README 行 / pyproject（dynamic+hatch path 指向 `__init__.py`）均等于 `__version__`；tauri.conf version 为路径形式且指向 desktop/package.json；index.html 输入提示与 test_cli_config 不含版本字面量。**自证门禁有效**：临时扰动某一 manifest → 该测试失败 → 还原 → 通过（证据入交付报告）。

### 2. 门禁与重建

- 复跑：pytest（871 + 新增门禁）、cargo 71、ruff check/format、npm build 零错误。
- sidecar 重建（pixi run pyinstaller scripts/paper-review.spec，scratch/task065/）→ `--version`=0.1.3 + review --help 五参数 → 复制 binaries 既定名。
- NSIS 重建（npm run build + tauri build，SimpChinese 不动）。**关键取证：tauri.conf 路径形式真实解析**——NSIS 产物装机后 DisplayVersion/FileVersion 必须 0.1.3（若路径解析失败会回退 Cargo.toml 或报错，须如实报告）。

### 3. 重装与复验（负向路径，范本 063）

- 静默 /S（PowerShell Start-Process 防 MSYS 吞 /S）；三件套取证 0.1.3。
- 真实窗口（截图 scratch/task065/）：顶栏三按钮无更新链接；关于选项卡 v0.1.3 动态 + 全宽分割线 + section 布局；手动检查→「已是最新版本」+ 0.1.2 + v0.1.2 note 渲染；「前往下载页」开系统浏览器至 v0.1.2 Release（取证后关闭）；输入提示去版本化文案可见；设置面板滚动几何稳定。settings.dat 备份/字节级还原 sha 校验。
- CLI 冒烟：安装目录 sidecar 单文件（--cert，scratch 副本，清会话残留 env）exit 0、calls=1、无抢救。

## 验收标准

单源六项改动齐全且 editable/CLI 版本解析实测 0.1.3；sync-version 幂等；门禁自证（扰动→失败→还原→通过）；门禁全过；NSIS 路径形式取证 0.1.3；三件套 0.1.3；负向窗口六项 + 去版本化提示证据；settings 还原一致；冒烟 calls=1；git status 仅本卡改动；不推远端。

## 禁区

- 不 commit/push/tag/Release；不改业务逻辑（缺陷只报告）；版本值保持 0.1.3；不写夹具原目录；密钥不入文件/日志/截图；不提问；构建产物在 scratch/task065/ 或既定输出目录；门禁自证的临时扰动必须还原。

## 交付报告格式

scratch/TASK-065-delivery.md：单源改动清单、editable/CLI 版本解析实测、sync 幂等证据、门禁自证记录、门禁结果、重建/装机取证（含路径形式解析证明）、负向窗口与去版本化提示截图清单、settings 还原、冒烟证据、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-31] 验收：通过。组长独立复跑：cargo 71 passed、pytest 880 passed（871+9 门禁）、ruff check+format（90 files）、npm build 零错误；独立三件套取证 0.1.3；独立实测 importlib.metadata 与 paper-review --version 均 0.1.3（hatchling dynamic 解析生效）；sync-version 连跑两次 unchanged 且派生文件 git diff 空（幂等）；组长独立门禁自证：扰动 package.json→2 failed→还原 sha 一致→9 passed；单源六项改动逐一核查（pyproject dynamic+hatch path、tauri.conf "../package.json"、test 去字面量、提示去版本化、sync 脚本+pixi task、门禁单测）；截图 gui-01 目检顶栏三按钮无链接+去版本化提示；子代理受控实验证明路径形式真实解析（package.json 0.1.4→安装包 0.1.4 而 exe VersionInfo 取 Cargo.toml 0.1.3；sync 同源写两处保持锁定，假设 1 采纳）；settings.dat 还原 sha 一致；冒烟 exit 0、calls=1、无抢救；密钥扫描 0 命中。假设 2（检查中瞬时态未截到，062 dev 走查已覆盖）合理采纳。提交：e5893cd