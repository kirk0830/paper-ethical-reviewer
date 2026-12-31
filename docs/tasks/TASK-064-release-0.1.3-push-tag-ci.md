# TASK-064: 0.1.3 公开发布（push + tag + CI Release + 正向更新验证）

- 状态：In Progress
- 依赖：TASK-065 Accepted（单源化重构与重建复验取代 063 产物）；TASK-061（0.1.2 发布范本）
- 派发对象：`computational-chemistry-researcher-bqiao`
- 授权：用户 2026-12-31 裁定「0.1.3 验收后立即 push+tag+Release」

## 背景

0.1.3 迭代第三卡：公开发布并做**正向更新检查端到端验证**。发布后远端最新为 v0.1.3；为验证「有新版本可用」链接真实出现，构建**仅本地测试用**的 0.1.2 版本号标记包（含 0.1.3 全部代码）：临时把 tauri.conf.json 的 version 改为 0.1.2 → npm build + tauri build（产物与日志在 scratch/task064/，不入库不分发）→ 构建完成后**字节级还原** tauri.conf.json（sha256 校验）。用该测试包静默装机后，壳自报 0.1.2 < remote 0.1.3，链接应出现。验证完毕恢复 0.1.3 正式安装（CI 资产或本地 NSIS）。

必读：AGENTS.md → RULES.md → docs/tasks/TASK-061-release-0.1.2-push-tag-ci.md（发布范本，含 gh 缺失改 REST API、DNS 固定 IP 的合理替代）→ docs/adr/0022-update-check-about-in-settings.md → scratch/TASK-063-delivery.md。

## 范围

1. **push 前核对**：git status 干净；HEAD 含 062/063 全部提交；版本号九处 0.1.3；门禁记录在案（可复跑）。
2. **push 与 tag**：`git push origin master`；annotated tag `v0.1.3`（沿用 v0.1.2 类型）；`git push origin v0.1.3`。禁止 force push、禁止改历史。
3. **CI 监控**：release workflow 盯至终态；失败只报告不擅改；记录 run id 与结论。
4. **Release 核验**：资产命名含 0.1.3；下载 NSIS 到 scratch/task064/，sha256 与资产 digest 逐字比对；正文为**面向用户中文摘要**（本版本功能：应用内更新检查——启动自动检查与手动检查、顶栏「有新版本可用」提示、关于页并入设置、最新版本信息与发行说明展示、前往下载页；禁内部排障事实/端点细节/内部路径，依 content_specification）；workflow 自动生成正文则 API PATCH 修订。
5. **正向更新验证（测试包）**：按背景节构建 0.1.2 标记测试包并装机；真实窗口验证：①顶栏「有新版本可用」链接出现（灰色下划线、夜晚模式左侧）；②点击→设置打开且关于选项卡激活；③「最新版本：0.1.3」+ v0.1.3 release note 渲染；④「前往下载页」打开系统浏览器至 v0.1.3 Release 页（取证后关闭）；⑤截图存 scratch/task064/。tauri.conf.json 还原 sha 校验记录在案。
6. **恢复正式安装**：静默安装 0.1.3（CI 资产优先）；三件套取证 0.1.3；确认真实窗口顶栏无更新链接（local=remote）。
7. **安全核对**：Release 资产无 .cert/凭据；dist/handoff 未入库；测试包不入库不分发；密钥不入文件/日志。提醒：首位用户证书仍走安全渠道交付。
8. **文档**：docs/guide/ 如有发布记录章节同步 0.1.3；本卡验收记录组长填。

## 验收标准

远端 master 与 tag v0.1.3 存在；CI 成功；资产 digest 与下载 sha 一致；正文用户向无禁词；正向五项验证证据齐全；tauri.conf.json 还原一致；本机最终三件套 0.1.3 且无更新链接；资产无凭据；git status 干净（除文档）。

## 禁区

- 不 force push/不改历史/不删远端分支；不上传证书或任何凭据到公开渠道；不擅自改 workflow/业务代码（失败只报告）；测试包不入库不分发；不提问；密钥不入文件/日志。

## 交付报告格式

scratch/TASK-064-delivery.md：push/tag/CI 证据、Release 核验（digest 比对）、正文最终稿、正向验证五项证据、测试包构建与版本文件还原证据、恢复安装取证、安全核对、假设与待决。回复 ≤150 字。