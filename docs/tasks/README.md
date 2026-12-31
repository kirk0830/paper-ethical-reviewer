# docs/tasks/ 任务卡体系

任务卡是组长切分给子代理的工作单元，入库留痕，作为验收依据。

## 规则

- 命名：`TASK-NNN-kebab-case.md`，编号三位递增。
- 状态：`Pending` → `In Progress` → `Review`（子代理已交付、待验收）→ `Accepted` / `Rework`。
- 按依赖顺序**一次只派一张**；验收通过并提交后再派下一张（同一仓库串行写入，避免冲突）。
- **子代理禁止提问**：任务卡与派发 prompt 必须自包含；歧义按任务卡约定或最合理默认执行，并写入交付报告"假设与待决"。
- 子代理不执行 `git commit` / `git push`，不改 git 配置；由组长验收后提交。
- 验收由组长独立运行 lint / 测试、检查 `git diff` 与关键文件完成，不以子代理自述为准。
- 验收不通过：在本卡"验收记录"写明不通过项；重新派发新子代理（不可续跑，须写明剩余范围）或追加 `TASK-NNN-fix` 卡。

## 验收记录格式

每张卡验收后在本卡末尾追加：

```
- [YYYY-MM-DD] 验收：通过/不通过。命令结果：ruff ✓、pytest N passed；检查要点：…；提交：<hash>
```

## 索引

| 任务卡 | 标题 | 依赖 | 状态 |
|---|---|---|---|
| [TASK-001](TASK-001-scaffold-config-credentials-events.md) | 项目骨架、pixi 环境、配置、凭据、事件与 config 子命令 | 无 | Accepted |
| [TASK-002](TASK-002-discover.md) | 输入发现与分组（discover.py） | TASK-001 | Accepted |
| [TASK-003](TASK-003-extract-local-cache.md) | 本地文本层抽取（pypdfium2）、质量检测与 sha256 缓存 | TASK-001 | Accepted |
| [TASK-004](TASK-004-llm-review.md) | LLM 层：schema、提示词、客户端、单次/分段审查 | TASK-001 | Accepted |
| [TASK-005](TASK-005-cloud-ocr.md) | 云端 OCR 适配器（MinerU 主 / PaddleOCR 备）与抽取编排 | TASK-001、003 | Accepted |
| [TASK-006](TASK-006-report-pipeline-cli.md) | 报告渲染、pipeline、review/extract/config test 子命令与集成测试 | TASK-002~005 | Accepted |
| [TASK-007](TASK-007-prompt-adaptation-schema-1.1-env.md) | 提示词适配、输出 schema 1.1 与环境变量接入 | TASK-001~006 | Accepted |
| [TASK-008](TASK-008-real-e2e-smoke.md) | 真实链路冒烟（PaddleOCR 云识别 + DeepSeek 审查） | TASK-007 | Accepted |
| [TASK-009](TASK-009-schema-strict-extra-forbid.md) | 加固 schema 解析（extra=forbid、必填 issues/limitations），修复静默丢字段 | TASK-007 | Accepted |
| [TASK-010](TASK-010-toolchain-install.md) | 安装桌面壳工具链（Node / Rust / VS Build Tools）到 `.toolchains/`（E 盘） | 无 | Accepted |
| [TASK-011](TASK-011-cli-env-overrides.md) | CLI 会话环境变量覆盖 `PAPER_REVIEW_LLM_*`（桌面壳注入用） | TASK-007 | Accepted |
| [TASK-012](TASK-012-tauri-desktop-app.md) | Tauri 2 桌面壳实现（界面、加密设置、CLI 拉起与事件流） | TASK-010、011 | Accepted |
| [TASK-013](TASK-013-desktop-ui-redesign.md) | 桌面壳界面重设计（Quiet workspace 基线、报告渲染、深色模式、dev 预览桥） | TASK-012 | Accepted |
| [TASK-014](TASK-014-backend-model-settings-context-window.md) | 后端：CLI 上下文窗口覆盖 + Rust 按模型设置数据模型/迁移/注入 | TASK-011、012 | Accepted |
| [TASK-015](TASK-015-frontend-model-settings-status-bar.md) | 前端：按模型设置页、主页三级联动、底部状态栏与署名 | TASK-013、014 | Accepted |
| [TASK-016](TASK-016-preview-sequence-risk-regex.md) | 修复 dev 预览事件乱序与风险徽章正则健壮性 | TASK-015 | Accepted |
| [TASK-017](TASK-017-cli-certificate-ocr-overrides.md) | CLI：可移植证书导出/inspect + OCR 会话环境变量覆盖 | TASK-011、014 | Accepted |
| [TASK-018](TASK-018-rust-cert-ocr-settings.md) | Rust：证书导入/卸载、OCR 设置字段与注入、去 hardcode | TASK-017 | Accepted |
| [TASK-019](TASK-019-frontend-ocr-cert-tutorials.md) | 前端：OCR 节、证书导入/卸载锁定、API 教程三 tab | TASK-018 | Accepted |
| [TASK-020](TASK-020-workspace-layout-progress-band.md) | 前端布局：状态灯左下、左栏重排、全宽工作进度地铁步骤带、去冗余就绪 | TASK-019 | Accepted |
| [TASK-021](TASK-021-forensics-replay-core.md) | 取证重放算法核心（numpy+假设 schema+仿射匹配+统计评分+单元测试） | 无（ADR-0011） | Accepted |
| [TASK-022](TASK-022-forensics-sandbox.md) | 取证重放受约束子进程沙箱（python -I -E + Job Object + 护栏 + sha256 缓存） | TASK-021 | Accepted |
| [TASK-023](TASK-023-frontend-help-urls-pdf-note.md) | 前端：教程面板补配置网址 + 论文输入卡 PDF-only 提示（与 022 并行） | TASK-020 | Accepted |
| [TASK-024](TASK-024-forensics-si-acquisition.md) | 取证数值提取框架 + SI/数据文件直读（xlsx/csv/txt，openpyxl） | TASK-021、022 | Accepted |
| [TASK-025](TASK-025-forensics-pdf-acquisition.md) | 取证 PDF 数值提取（文本层表格双通道 + 矢量层 spike） | TASK-024 | Accepted |
| [TASK-026](TASK-026-frontend-tips-panel-gating.md) | 前端：提示板块独立承载消息栏 + 运行按钮就绪门控（ADR-0012） | TASK-020、023 | Accepted |
| [TASK-027](TASK-027-forensics-config-discover.md) | 取证配置与发现接入（ForensicsConfig + CLI/env + discover SI 数据文件） | TASK-024、025 | Accepted |
| [TASK-028](TASK-028-forensics-pipeline-stage.md) | 取证 pipeline stage 编排（acquire→重放→披露→分级→issues + 复现包 + 改 PDF 提示） | TASK-021~027 | Accepted |
| [TASK-029](TASK-029-frontend-progress-compact-tips-scroll.md) | 前端：工作进度紧凑（标题步骤同行）+ 指标移入提示卡固定高度滚动（ADR-0013） | TASK-026、028 | Accepted |
| [TASK-029-fix](TASK-029-fix-frontend-tips-height.md) | 前端小修：提示卡正文矮化 15rem→8rem，左列滚动保留（用户二次反馈） | TASK-029 | Accepted |
| [TASK-030](TASK-030-release-foundation-license-readme-packaging.md) | 发布基础：PolyForm Noncommercial 许可 + README + PyInstaller sidecar 打包 + 构建脚本/build.md（ADR-0014，与 029 并行） | TASK-012 | Accepted |
| [TASK-031](TASK-031-github-release-workflow.md) | GitHub release workflow（tag v* → windows NSIS → Releases，ADR-0014） | TASK-030 | Accepted |
| [TASK-032](TASK-032-frontend-about-theme-buttons.md) | 前端：关于模态 + topbar 三按钮（主题文案/关于/设置，ADR-0014） | TASK-029-fix | Accepted |
| [TASK-033](TASK-033-forensics-vlm-fallback.md) | 取证 VLM 兜底转录通道（k=3 自一致 + 跨通道校验，封顶 B 级，ADR-0011） | TASK-028、039 | Accepted |
| [TASK-043](TASK-043-mapreduce-text-split-cost.md) | map-reduce 按批切分文本降本（040 成本事实，用户知情批准） | TASK-040-fix | Accepted |
| [TASK-044](TASK-044-cert-handoff-export.md) | 证书导出交付（随安装包发导师）+ 固定密钥安全发现报告 | TASK-017、018 | Accepted |
| [TASK-034](TASK-034-desktop-forensics-ui.md) | 桌面壳取证 UI（启用开关、视觉端点、教程/证据说明，ADR-0011） | TASK-033、041 | Accepted |
| [TASK-035](TASK-035-desktop-install-e2e-verification.md) | 装机实测：重建 NSIS（含 032）→ 静默安装 → 真实窗口全链路验证（用户授权装机） | TASK-030、031、032 | Accepted |
| [TASK-036](TASK-036-build-script-robustness.md) | 构建脚本加固：UTF-8 BOM（PS 5.1 兼容）+ npm ci 占用防护（035 bug 2/3） | TASK-035 | Accepted |
| [TASK-037](TASK-037-frontend-gating-credential-fallback.md) | 前端门控放宽：url/key 可空走凭据回退 + 状态灯黄灯回退提示（035 bug 1，ADR-0012 修订） | TASK-026、035 | Accepted |
| [TASK-038](TASK-038-multimodal-vision-probe.md) | 多模态主审查立项探测：端点视觉实证 + 渲染 DPI/token 成本实测（用户裁定立项） | 无 | Accepted |
| [TASK-039](TASK-039-multimodal-render-client-plumbing.md) | 多模态基础：全页渲染 + client 图像支持 + 分批 + 缓存 + 配置/CLI/env（ADR-0015） | TASK-038 | Accepted |
| [TASK-040](TASK-040-multimodal-prompt-fallback-smoke.md) | 多模态提示词重写 + 自动回退 + json_object 验证 + 真实冒烟（ADR-0015） | TASK-039 | Accepted |
| [TASK-040-fix](TASK-040-fix-mapreduce-coverage-artifact.md) | map-reduce 批间视角伪影修复：批次上下文注入 + merge 全篇调和（040 冒烟发现） | TASK-040 | Accepted |
| [TASK-041](TASK-041-desktop-vision-settings.md) | 桌面壳视觉审查设置 UI 与注入（ADR-0015） | TASK-040 | Accepted |
| [TASK-042](TASK-042-rebuild-reinstall-verify.md) | 重建安装包并重装验证（带 037/040/fix/041 全部修复，解用户安装版滞后） | TASK-041 | Accepted |
| [TASK-045](TASK-045-long-paper-backend-stability.md) | 长论文后端稳定性：批次容错/恢复链/partialjson 抢救/批次检查点/缓存目录 env 与 `--cache-dir`/`--cert`（ADR-0016） | TASK-043、044 | Accepted |
| [TASK-046](TASK-046-desktop-batch-progress-cache-settings.md) | 桌面批次进度带动态节点与 partial 展示、Rust `cache_dir` 设置/首次弹窗/环境注入（ADR-0016） | TASK-045 | Accepted |
| [TASK-047](TASK-047-release-0.1.1-nsis-zh-e2e-cert.md) | 版本 0.1.1、NSIS 简体中文、全量打包安装验收与证书注入真实冒烟（ADR-0016） | TASK-045、046 | Accepted |
| [TASK-048](TASK-048-cli-export-fixtures-error-guidance.md) | CLI 导出参数/事件、batch 测试夹具、混合结构报错指引（ADR-0017） | TASK-045 | Accepted |
| [TASK-049](TASK-049-desktop-export-retention-settings.md) | 桌面壳导出 UI 与模式联动、留底目录可见化、Rust 注入/open_folder（ADR-0017） | TASK-048 | Accepted |
| [TASK-050](TASK-050-desktop-batch-table-progress.md) | 桌面壳批量汇总表四列与进度带单篇化、mockBatch 演示（ADR-0017） | TASK-048、049 | Accepted |
| [TASK-050-fix](TASK-050-fix-batch-panel-fixed-height.md) | 批量表格与报告区各自固定高度独立滚动（用户补充裁定）+ 几何走查 + design 同步 | TASK-050 | Accepted |
| [TASK-051](TASK-051-rebuild-0.1.2-local-refresh.md) | 重建 0.1.2 sidecar+NSIS、静默装机刷新、证书注入冒烟与真实窗口验证（仅本地，不发布） | TASK-048~050 | Accepted |
| [TASK-052](TASK-052-settings-tabs-export-wording.md) | 设置页四选项卡（左侧纵向加宽）与导出文案修正（ADR-0018） | TASK-049、050 | Accepted |
| [TASK-053](TASK-053-guide-screenshot-runs.md) | 三模式教程截图采集（组长内置浏览器代截，用户授权；演示数据声明） | TASK-052、056 | Accepted |
| [TASK-054](TASK-054-usage-guide-modal.md) | 使用向导按钮与三选项卡图文模态（ADR-0018） | TASK-052、053 | Accepted |
| [TASK-055](TASK-055-max-tokens-probe-backend.md) | 截断排查实测（证书探针）与 max_tokens 参数化 CLI/env/配置（ADR-0019，与 052 并行） | TASK-045 | Accepted |
| [TASK-056](TASK-056-desktop-max-tokens-setting.md) | 桌面 max_tokens textbox 与经典值/最大值帮助信息、Rust 注入（ADR-0019） | TASK-052、055 | Accepted |
| [TASK-057](TASK-057-single-nested-lift-salvage-cause.md) | single 嵌套上移与抢救原因标注区分（ADR-0020，与 056 并行） | TASK-055 | Accepted |
| [TASK-058](TASK-058-boundary-contract-probe-unified-ingest.md) | 端点 json_schema 探针 + 摄入统一归一化→校验（ADR-0021，根因闭环） | TASK-057 | Accepted |
| [TASK-059](TASK-059-rebuild-0.1.2-inplace-full.md) | 原地重建 0.1.2 全量改动并装机刷新+真实窗口验证（仅本地，发布稍后再定） | TASK-048~058、060 | Accepted |
| [TASK-060](TASK-060-user-facing-copy-sanitize.md) | 用户可见文案去内部化：max_tokens 帮助重写+泄露审计（用户纠正） | TASK-056、054 | Accepted |
| [TASK-061](TASK-061-release-0.1.2-push-tag-ci.md) | 0.1.2 公开发布：push+tag+CI Release 核验+装机对齐（用户授权；证书不进公开渠道） | TASK-059 | Accepted |
| [TASK-062](TASK-062-update-check-about-tab.md) | 更新检查 + 关于并入设置选项卡 + 顶栏条件链接（ADR-0022） | ADR-0022 | Accepted |
| [TASK-063](TASK-063-rebuild-0.1.3-install-verify.md) | 版本号同步 0.1.3 + 重建装机 + 更新检查真实窗口验证（负向路径） | TASK-062 | Accepted |
| [TASK-064](TASK-064-release-0.1.3-push-tag-ci.md) | 0.1.3 公开发布：push+tag+CI Release + 正向更新验证（用户授权） | TASK-065 | In Progress |
| [TASK-065](TASK-065-version-single-source-rebuild.md) | 版本号单源化重构 + 重建装机复验（ADR-0023，0.1.3 带单源出门） | ADR-0023 | Accepted |

