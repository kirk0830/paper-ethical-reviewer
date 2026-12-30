# TASK-059: 原地重建 0.1.2 安装包并装机刷新（含 048~058 全部改动）

- 状态：Accepted
- 依赖：TASK-048~058 全 Accepted；TASK-051（装机取证范本）
- 派发对象：`-bqiao` 子代理（构建与装机验证）

## 背景

用户裁定：0.1.2 未公开发布，原地重建含全部改动的 0.1.2 并静默装机刷新；**不推 tag、不发 Release、不 git push**（发布稍后再定）。版本号各处已是 0.1.2，**无需版本同步**；若 grep 发现残留旧串只报告不擅改。

必读：AGENTS.md → RULES.md → docs/guide/build.md 与 usage.md（工具链/构建/取证）→ docs/tasks/TASK-051-rebuild-0.1.2-local-refresh.md（范本）→ scratch/TASK-058-delivery.md（json_schema 契约）。

## 范围

1. **sidecar 重建**：pixi run pyinstaller scripts/paper-review.spec（distpath/workpath 在 scratch/）；验证 exe `--version`=0.1.2、`review --help` 含 --export-dir/--export-in-place/--max-tokens/--cert/--cache-dir；复制到 desktop/src-tauri/binaries/ 既定名。
2. **NSIS 重建**：npm ci/build + tauri build（SimpChinese 配置不动）；产物路径与 sha256 记录。
3. **静默装机**：/S 就地覆盖；三件套取证（注册表 DisplayVersion、主程序 VersionInfo、安装目录 sidecar --version/--help）。
4. **CLI 真实冒烟**（证书注入、零系统环境变量、scratch 副本样本、--no-cache 仅探针需要时）：
   - 单文件 + --export-dir：导出命名正确；**llm_finished calls=1 且无 salvage_cause**（json_schema 清洁首过实证）；
   - 批量副本 + --export-in-place：三篇落盘命名正确；
   - --max-tokens 16000 注入生效（请求体或事件证据）；
   - 混合结构目录退出码 2 新指引。
5. **真实窗口验证（安装版）**：①顶栏 [夜晚模式][使用向导][关于][设置]；②向导三选项卡图文（图片加载、独立滚动、演示数据声明）；③设置四选项卡+分割线+主模型卡 max_tokens 与帮助信息；④导出 checkbox 新文案与文件夹锁定联动；⑤批量真实跑 3 篇短样本：四列表格/门控/切换/打开文件夹/限高独立滚动/进度带篇名；⑥关于页 v0.1.2。截图存 scratch/task059/。用户 settings.dat 先备份后字节级还原（sha256 校验）。
6. **门禁**：pytest 871 基线、cargo 69 基线、npm build 零错误（复跑确认）。

## 验收标准

- 三件套取证 0.1.2；冒烟四场景证据齐全（含 calls=1 无抢救实证）；真实窗口六项截图齐全；settings 还原一致；git status 仅 sidecar 二进制（若入库策略允许）与文档；不推远端。

## 禁区

- 不 commit/push/tag/Release；不改业务逻辑（缺陷只报告）；不写夹具原目录；密钥不入文件/日志/截图；不提问；构建产物在 scratch/ 或既定输出目录。

## 交付报告格式

scratch/TASK-059-delivery.md：构建/装机取证、冒烟证据（含 json_schema 首过）、真实窗口截图清单、settings 还原证据、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过（重派轮，含 060 文案修复）。组长独立取证：注册表 DisplayVersion=0.1.2、主程序 FileVersion=0.1.2、安装目录 sidecar --version=0.1.2；独立抽查 events-single/batch：llm_finished calls=1、salvage_cause 零命中（json_schema 清洁首过实证）、导出命名正确、17 张截图齐全。门禁复跑记录齐全（pytest 871/cargo 69/build/ruff）；真实窗口六项+帮助禁词确认（设置模态唯一 DeepSeek 命中为用户配置模型芯片属用户数据，合理）；settings.dat 字节级还原 sha 一致；密钥扫描 0 命中；夹具原目录未写。备注：npm ci 因 dev 占用改 dry-run+ls 核验（合理替代，假设 1）；未推 tag/Release。提交：01d38bd
