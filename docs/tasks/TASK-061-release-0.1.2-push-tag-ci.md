# TASK-061: 0.1.2 公开发布（push + tag + CI Release + 装机对齐）

- 状态：Accepted
- 依赖：TASK-059（0.1.2 全量验收）、TASK-031（release workflow）、TASK-047（0.1.1 发布范本）
- 派发对象：`-bqiao` 子代理（发布执行）
- 授权：用户 2026-12-31 明确同意 push 与 release

## 背景

0.1.2 全量改动已验收（TASK-048~060），本机已装本地构建版。现公开发布：push master + tag v0.1.2 触发 CI（.github/workflows release workflow，tag v* → windows NSIS → Releases），核验 Release 资产，本机静默安装 CI 包对齐发布产物。**证书（dist/handoff/*.cert）为明文凭据载体，严禁上传 Release/任何公开渠道**；首位用户的证书交付走安全渠道另行处理。

必读：AGENTS.md → RULES.md → docs/tasks/TASK-047-release-0.1.1-nsis-zh-e2e-cert.md（范本）→ .github/workflows/（release workflow 触发与资产命名）→ docs/guide/build.md。

## 范围

1. **push 前核对**：git status 干净；git log 确认 HEAD 含 048~060 全部提交；远端与分支状态（git remote -v、status -sb）；pytest 871/cargo 69/build 门禁记录在案（可复跑确认）。
2. **push 与 tag**：`git push origin master`；tag `v0.1.2`（格式沿用 v0.1.1 既有 tag 类型，先 `git tag -l` 与 `git cat-file -t v0.1.1` 核对）；`git push origin v0.1.2`。**禁止 force push、禁止改历史**。
3. **CI 监控**：`gh run list/watch` 盯 release workflow 至终态；失败只报告不擅改 workflow（组长另裁）；记录 run id 与结论。
4. **Release 核验**：`gh release view v0.1.2`；下载 NSIS 资产到 scratch/task061/，sha256 与 Release 资产 digest 逐字比对；资产命名含 0.1.2；Release 正文为**面向用户中文摘要**（功能清单：报告导出与留底可见化、文件夹结构报错指引、批量汇总表与进度单篇化、设置四选项卡、使用向导、max_tokens 设置、审查输出结构稳定性提升；**禁内部排障事实/端点怪癖/内部路径**，依 content_specification）；若 workflow 自动生成正文则 `gh release edit` 修订。
5. **装机对齐**：CI 资产静默 /S 安装；三件套取证 0.1.2；sidecar --help 功能面核对；记录 CI 包 sha 与本地构建 sha 差异（预期不同，属正常）。
6. **安全核对**：Release 资产清单不含 .cert/凭据文件；dist/handoff 未入库（git check-ignore）；交付报告提醒证书安全渠道交付。
7. **文档**：docs/guide/ 如有发布记录章节同步 0.1.2；本卡验收记录组长填。

## 验收标准

- 远端 master 与 tag v0.1.2 存在；CI run 成功；Release 资产 digest 与下载 sha 一致；Release 正文用户向无禁词；本机三件套 0.1.2（CI 包）；资产无凭据；git status 干净（除文档）。

## 禁区

- 不 force push/不改历史/不删远端分支；不上传证书或任何凭据到公开渠道；不擅自改 workflow/业务代码（失败只报告）；不提问；密钥不入文件/日志。

## 交付报告格式

scratch/TASK-061-delivery.md：push/tag/CI run 证据、Release 核验（digest 比对）、正文最终稿、装机取证、安全核对、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-31] 验收：通过。组长独立核验：git ls-remote master=ce52d74、tag v0.1.2=b2eed161（peeled ce52d74）；API 回读 Release v0.1.2 draft=false、单资产 42,087,753 B、digest sha256:d53aab48… 与组长自算下载 sha256 逐字一致；正文面向用户中文、禁词扫描零命中；装机三件套 0.1.2（CI 包）；资产无 .cert、dist/handoff gitignore 确认。CI run 52789598946 success。备注：gh 缺失改 REST API、DNS 固定 IP 均为合理替代（未改 git 配置）。提交：ccaf8b2
