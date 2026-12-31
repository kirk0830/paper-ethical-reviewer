# ADR-0023: 版本号单一真相源（`__version__`）+ 派生同步 + 一致性门禁

- 状态：Accepted
- 日期：2026-12-31
- 关联：ADR-0014（发布工程）、TASK-063（九处手工同步现状）

## 背景

用户质疑（2026-12-31）：「版本号九处同步有点恐怖，真相源难道不应该唯一吗？」组长核代码确认现状为**一份真真相 + 八份手工副本 + 零一致性门禁**：运行时真真相是 `src/paper_ethical_reviewer/__init__.py::__version__`（CLI `--version` 直接读它）；其余为生态强制字段（Cargo.toml / package.json / tauri.conf.json / pyproject.toml）与纯手工副本（test 断言字面量、index.html 输入提示版本串、README 行）。0.1.2 发布曾漏同步关于页与输入提示。用户裁定：**现在插卡重构，0.1.3 带单源出门**；输入提示**去版本化**。

## 决策

### 1. 唯一真相源

`src/paper_ethical_reviewer/__init__.py::__version__`。改版本只改这一行。

### 2. 派生关系

- **pyproject.toml**：构建后端为 hatchling；改 `[project] dynamic = ["version"]` + `[tool.hatch.version] path = "src/paper_ethical_reviewer/__init__.py"`，删除静态 `version`。pixi 以 editable 安装本项目，dynamic 解析须实测确认。
- **test_cli_config.py**：断言去掉硬编码字面量，只比 `result.stdout.strip() == __version__`。
- **index.html 输入区提示**：去版本化（「注意：主审查仅支持 PDF 文件…」）；PDF-only 为长期约束，与版本号无关。
- **scripts/sync_version.py + pixi task `sync-version`**：从 `__version__` 派生写入 `desktop/package.json`、`desktop/src-tauri/Cargo.toml`、README「当前版本」行；幂等（重复运行无 diff）。
- **tauri.conf.json**：`version` 改路径形式 `"../package.json"`（本机 Tauri CLI config schema 核实支持「path to a package.json file containing the version field」），不再手填；相对解析以构建 + 装机取证（DisplayVersion/FileVersion）为准。

### 3. 一致性门禁

新增 `tests/unit/test_version_single_source.py`：读 pyproject（dynamic + hatch path）、package.json、Cargo.toml、tauri.conf（路径形式）、README 行，断言均等于 `__version__`；并断言 index.html 输入提示与 test_cli_config 不含版本字面量。**任何漂移过不了 pytest**。

### 4. 发布流程

改 `__version__` 一行 → `pixi run sync-version` → 门禁兜底 → 构建 / 装机 / 发布。人肉 touchpoint 从九处降为一处。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 根 VERSION 文件作真相 | 多一个文件；Python 运行时读取需打包包含与回退逻辑，不如 `__version__` attr idiomatic |
| 仅维护同步清单文档、不加门禁 | 治标；0.1.2 漏同步已证明人肉清单不可靠 |
| 发布后再重构 | 用户裁定现在插卡，0.1.3 带单源出门 |

## 后果

- TASK-063 的构建产物与装机验证因构建输入变化而失效，由 TASK-065 重建 / 重装 / 复验取代；063 验收记录保留（其当时方案下成立）。
- Cargo.toml / package.json 的字面量字段仍存在（cargo/npm 强制），但由脚本写入 + 门禁断言，**不再是手工真相源**。
- 使用向导截图的顶栏与输入提示文案与实 UI 的差异沿用 ADR-0022 后果节（重截另行裁定）。
- hatchling dynamic version 与 tauri.conf 路径形式均为本仓库首次使用，须以实测（editable 安装版本解析、NSIS 取证 0.1.3）而非文档推断为准。