# TASK-047: v0.1.1 打包发布准备、NSIS 简体中文、实机安装与证书注入真实冒烟（ADR-0016）

- 状态：Accepted
- 依赖：TASK-045、TASK-046（均已验收通过并由组长提交）
- 设计依据：**`docs/adr/0016-long-paper-stability-partial-json-progress-cache.md` §8–§10（必读）**，ADR-0014（构建与发布纪律）
- 工作目录：`E:\paper-ethical-reviewer`

## 工具链激活（Git Bash 中执行 Rust/Node 前）

先 `ls .toolchains` 确认实际目录（已知 Node 在 `.toolchains` 下某子目录、rustup/cargo 在 `.toolchains/rustup` 与 `.toolchains/cargo`），再导出 `RUSTUP_HOME`、`CARGO_HOME` 与 `PATH`。不要往 C 盘安装任何工具或全局缓存；npm/cargo 缓存若默认指向 C 盘且构建只增量使用仓库 `desktop/node_modules` 与 `desktop/src-tauri/target` 则沿用。

## 可用测试证书（用户强制规定）

- 用户**已关闭系统环境变量**（`PARATERA_MAAS_URL`、`PARATERA_QIAO_API`、`OPENAI_API_KEY` 等不存在或为空）。**严禁**从 Windows 注册表、PowerShell 用户环境变量或任何历史文件中重新读取密钥来设置环境变量跑测试。
- 唯一凭据来源：`dist/handoff/paper-ethical-reviewer.cert`（便携证书，内含 Paratera LLM base_url/api_key/`DeepSeek-V4.1-Flash-1214`/effort `high`/`400K` 以及 MinerU/PaddleOCR 凭据，TASK-044 已核验 677 B）。开始前先运行 `pixi run paper-review cert inspect --file dist/handoff/paper-ethical-reviewer.cert` 核验（只输出脱敏结构）。
- 所有测试子进程在启动前从进程 env 中**剔除** `PARATERA_*`、`OPENAI_API_KEY`、`PAPER_REVIEW_LLM_*`、`PAPER_REVIEW_OCR_*`、`PAPER_REVIEW_CACHE`（除非测试该变量本身）等变量，确保测试证明的是“纯靠 `--cert` 或桌面导入证书注入”而非环境变量兜底。
- **密钥零泄漏**：任何脚本、日志、报告、提交、截图文字中不得出现真实 api_key/token。内存中解密证书后只在请求头使用；完成后扫描所有 `scratch/` 产物与 `reports/` 新报告，确认证书里的 `api_key` 字符串未出现在任何文本文件中（脚本内断言，打印 PASS/FAIL 布尔值，不打印密钥本身）。

## 允许改动范围

- `pyproject.toml`（仅 `version = "0.1.1"`）、`desktop/package.json`（仅 `version`）、`desktop/src-tauri/tauri.conf.json`（`version = "0.1.1"` + `bundle.windows.nsis`）、`desktop/src-tauri/Cargo.toml`（若 `version` 为独立版本号则改 `0.1.1`）与对应 `desktop/src-tauri/Cargo.lock`（由 cargo 构建自动更新本包版本条目）。
- `docs/guide/`（若 `build.md` 或使用说明文档存在，补充 `--cert`、`--cache-dir`、首次启动选缓存目录与中文安装说明，简洁准确）。
- `README.md`：可在使用部分补一小段 `--cert` 与缓存目录/`--cache-dir` 说明（不改动许可证等无关段落）。
- **不改业务源码**（`src/`、`desktop/src/`、`desktop/src-tauri/src/`）。若本阶段验收发现业务 bug，**停下并在交付报告如实报告失败证据**，由组长决定返工（可加 `TASK-045-fix`/`TASK-046-fix`），不在本卡顺手改业务代码。
- 验收脚本、测试 PDF、本地转发代理、日志全部放 `scratch/task047/`（gitignored）。NSIS 构建产物放仓库既有 `dist/` 或 `desktop/src-tauri/target/release/bundle/nsis/`（gitignored）。**本卡不执行 `git commit`、`git push`、`git tag`**（由组长验收后统一提交并推 `v0.1.1` tag）。

## 实施与验收步骤

### 1. 版本号 0.1.1 与 NSIS 简体中文配置

- `pyproject.toml` `version = "0.1.1"`；`desktop/package.json` `"version": "0.1.1"`；`desktop/src-tauri/tauri.conf.json` `"version": "0.1.1"`；检查 `desktop/src-tauri/Cargo.toml` 的 `version` 并同步为 `"0.1.1"`（随后构建自动同步 `Cargo.lock` 中 `paper-ethical-reviewer` 本包版本条目；运行 `pixi install` 使 `pixi.lock` 中本项目版本同步为 0.1.1）。
- `desktop/src-tauri/tauri.conf.json` 的 `bundle` 下添加：
  ```json
  "windows": {
    "nsis": {
      "languages": ["SimpChinese"],
      "displayLanguageSelector": false
    }
  }
  ```
  保持 `"productName": "paper-ethical-reviewer"`、`identifier` 等其他字段不变。用 `python -m json.tool`（pixi 内 python）验证 JSON 合法。

### 2. 全量静态与单元测试门禁（零真实 API）

- `pixi run ruff check .` 与 `pixi run ruff format --check .` 全绿。
- `pixi run pytest -q` 全绿（不得运行任何标记或逻辑为真实 API 的测试，仓库测试均为 mock）。
- `desktop/` 下 `npm run build` 通过；`desktop/src-tauri` 下 `cargo test` 通过。

### 3. 本地构建 sidecar 与 NSIS 安装包（产物名须带 0.1.1）

- 运行仓库 `scripts/build-desktop.ps1`（先读脚本内容，确认它会重新 PyInstaller 打包最新 Python 代码并覆盖 `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe`，且会执行 tauri build NSIS；若脚本含固定 0.1.0 逻辑或 npm ci 清理风险，按 TASK-036 经验处理，保持脚本通用可用——若需改 `scripts/build-desktop.ps1` 仅为版本无关修复请在报告中说明）。
- 构建完成后核验：
  - `desktop/src-tauri/binaries/paper-review-x86_64-pc-windows-msvc.exe --version`（或 `--help`）输出对应 0.1.1；`paper-review review --help` 文本中包含 `--cert` 和 `--cache-dir`。
  - NSIS 安装包生成在 `desktop/src-tauri/target/release/bundle/nsis/paper-ethical-reviewer_0.1.1_x64-setup.exe`（记录字节数）。

### 4. 实机安装验证（中文安装向导 + 非 C 盘缓存目录）

- 本机已有旧版 0.1.0 安装版（TASK-035/042 曾实机安装，当前用户非管理员，`installMode` 为默认 `currentUser`，不需要管理员权限）。请用**静默/交互结合**方式验证：
  - **NSIS 语言与自定义目录静态验证**：NSIS 编译日志（tauri build verbose 或解压安装包 strings 检查）与配置文件确认 `SimpChinese` 生效。更进一步：运行安装程序 `/S`（静默安装，用于自动化覆盖安装到原安装目录，避免弹窗挂住无人值守会话）**之前**，先用 PowerShell 非交互方式或带超时（如 25 秒超时后用 taskkill 关闭）短暂启动安装界面（不带 `/S`）并截屏（若环境支持截图工具/Python PIL 截取屏幕或窗口；若窗口自动化截图不可行，可用 NSIS `/NCRC` 无需或解压 NSIS 包检查语言文件 `LangFile` 与字符串表证明简体中文打包且无 English 语言项），确保无挂起残留安装进程。
  - **静默安装**：执行 `..._0.1.1_x64-setup.exe /S`（等待进程完全退出，检查退出码 0；必要时等待 10–30 秒确认安装目录 `paper-review.exe` 文件修改时间为刚刚且 sidecar 已更新）。
  - 找到安装后的可执行文件路径（通常在 `%LOCALAPPDATA%\paper-ethical-reviewer\paper-ethical-reviewer.exe`，具体先查 `%LOCALAPPDATA%\paper-ethical-reviewer` 或注册表卸载项 `DisplayIcon`，以实际为准），核对同目录 `paper-review.exe` 为新构建 sidecar（用 `(Get-Item ...).LastWriteTime` 和 `--help` 含 `--cert` 双重验证）。
  - 启动安装版 GUI（不带外部 `PAPER_REVIEW_*` 环境变量）：
    1. 若测试机上当前用户已有旧 `settings.dat`（迁移后 `cache_dir_prompted=true`），为验证“新用户首次启动选缓存目录弹窗”，**不要删除用户原有配置**——先把原 `%APPDATA%\paper-ethical-reviewer\settings.dat` 备份到 `scratch/task047/settings.dat.bak`（只复制字节，绝不打印内容），在备份态下让设置不存在（移走 `settings.dat`），启动 GUI 截屏验证**首次启动“选择缓存目录”弹窗出现且为中文**，通过界面或模拟输入选择非 C 盘目录（如 `E:\paper-ethical-reviewer\scratch\task047\cache-e2e`）确认后，验证新 `settings.dat` 生成（用 Rust/CLI 或直接运行一次短审查看 `PAPER_REVIEW_CACHE` 生效证据，或检查设置页缓存目录输入框显示该路径）。
    2. 通过 GUI 设置页/证书导入功能**导入** `dist/handoff/paper-ethical-reviewer.cert`（优先用 GUI 上的“导入证书”按钮 + 文件对话框；若文件对话框自动化困难，可先用 Rust/CLI 已验证的 DPAPI 逻辑在备份后构造好 settings 写入再启动 GUI 验证界面显示“已通过证书进行配置”，并在报告中明确说明哪一步用了界面点击、哪一步用了等效 DPAPI 落盘）。
    3. 跑完桌面测试后：关闭测试 GUI 窗口（确认进程退出、无残留 `paper-review.exe` 子进程），**恢复用户的原始 `settings.dat` 备份**（字节级还原，保护用户已有设置不丢失）。`scratch/task047/settings.dat.bak` 用完删除。

### 5. 证书注入真实 LLM 冒烟（总运行预算严格 **3–5 次**，目标 4 次）

- 测试样本：选择本地已有的 ≥20 页真实 PDF（此前 TASK-040/043 用过的 22 页 arXiv 样本 `0111138v1` 若在 `scratch/` 或 `tests/` 外已下载样本目录中，先 `Glob`/`ls` 找；找不到时用项目内其他 ≥16 页 PDF 或自造 20 页多图多表合成 PDF，优先用真实论文 PDF）。确保走 map-reduce 分批（视觉默认开，>8 页即 3 批以上）。
- 缓存目录统一显式用 `--cache-dir E:\paper-ethical-reviewer\scratch\task047\cache`（非 C 盘），报告输出 `--out E:\paper-ethical-reviewer\scratch\task047\reports`。
- **运行 1（CLI `--cert` 正常长论文分批）**：子进程干净环境（无系统凭据 env）执行：
  `pixi run paper-review review <PDF> --cert dist/handoff/paper-ethical-reviewer.cert --cache-dir <上述目录> --out <上述目录> --events <events-run1.ndjson>`
  - 断言退出码 0；`report.json` 生成、`run.mode == "map-reduce"`、`run.partial == False`、`run.map_reduce.planned_batches >= 2`；`events-run1.ndjson` 中依次含 `llm_plan`、`batch_started`/`batch_finished`（全部 `ok` 或 `cached`）、`merge_started`/`merge_finished`；`limitations` 无“未提供全文/仅部分页面”伪影。
- **运行 2（mock 转发代理注入故障 → 部分报告失败 + 断点续跑）**：
  - 写一个本地 HTTP 转发代理脚本 `scratch/task047/proxy_inject.py`（用标准库 `http.server` + `httpx`，监听 `127.0.0.1:<随机空闲端口>`）：收到 `/chat/completions` POST 时，判断请求 user 消息里某特征页锚点（如 `<!-- page: 9 -->`，先读运行 1 的 `report.json` 中 `map_reduce` 批次页集选第 2 批起始页 N）**且**请求头带测试标记或本次专用条件 → 对该批**前 3 次尝试**返回 HTTP 502（或返回 `finish_reason="length"` 的半截 JSON `{"verdict": {"risk_level": "low", "summary": "正在分析` 以同时真实测试截断恢复链——推荐返回**不可恢复的残缺 JSON 或 500**，测试部分交付；建议策略：对第 2 批主调用及 `max_tokens==16000` 重发都返回 HTTP 500，使 client 自身 max_retries=3 快速失败，把时间控制在 30 秒内；注意 client 对 500 会重试 max_retries 次+二分？按 TASK-045 契约普通 500 不二分直接该批失败，正合适）。对 merge 请求（system 为 `MERGE_SYSTEM_PROMPT` 特征）与非目标批次请求，原样透明转发到真实 `https://llmapi.paratera.com/chat/completions`（带客户端原 Authorization 头），把响应原样回传并记录每次命中的转发状态码（日志只记序号、状态码、是否目标批，**不记请求体/密钥**）。
  - **运行 2a**：通过 `--base-url http://127.0.0.1:<port>` 显式指定代理地址（它覆盖证书中的 base_url，符合 `--base-url` 优先于 `--cert` 契约；若 TASK-045 实现中 `--base-url` 与 `--cert` 优先级不同，以 TASK-045 已验收的 `--base-url` 优先为准并在报告写明）+ `--cert` 运行同一篇论文。预期：第 2 批失败（或按预期注入失败），其余批成功 → 退出码 **1**、生成部分报告、`run.partial == True`、`failed_batches` 含第 2 批页码、limitations 含未覆盖说明、报告目录 `report.json`/`report.md` 齐全。
  - **运行 2b（紧接断点续跑，总计运行 3）**：关闭代理（不再故障注入）或直接正常 `--cert` 不带 `--base-url` 重跑同一篇同一 `--cache-dir`：预期**第 1、3 批命中检查点**（`batch_finished` 出现 `status="cached"`，`run.map_reduce.cache_hits >= 1`），只真实调用缺失的第 2 批和 merge，退出码 0、最终生成 `partial=False` 的完整报告。
- **运行 4（桌面导入证书真实审查）**：用已安装 0.1.1 桌面端（其内部 sidecar 即刚构建的 0.1.1）在 GUI 导入证书后，对**同一篇长论文**点击「审查」（沿用首次启动弹窗选的非 C 盘缓存目录，可把上面 `--cache-dir` 也设为桌面 `cache_dir` 以观察缓存命中加速，或让桌面独立缓存目录实跑全新批次以真实检验桌面链路 token 与视觉审查——推荐让桌面用独立非 C 盘目录 `scratch/task047/cache-desktop` 实跑一次，证明桌面全流程端到端真实可用）。观察进度带出现 `审查（1/n）`…与 `合并` 节点并依次点亮（用 PowerShell/截图工具截 1–2 张运行中或完成后的窗口图保存到 `scratch/task047/desktop-progress.png`），完成后报告可正常渲染、无“未提供全文”伪影。
- 冒烟收尾：用脚本遍历 `scratch/task047` 与本次新生成的 `reports/`，断言内存解密证书得到的 `api_key` 与 `mineru.token` 子串（长度 ≥8 才检查）在**任何文件字节中都不出现**（仅输出“密钥泄漏扫描：0 命中”）。删除任何存有临时明文 settings 的备份文件，恢复用户原始 `settings.dat`，关闭所有测试拉起的 GUI/CLI/proxy 进程。

## 验收标准

1. 版本号 4 处（含 Cargo.toml/lock 与 pixi.lock）一致为 `0.1.1`；`tauri.conf.json` 含 `nsis.languages=["SimpChinese"]`、`displayLanguageSelector=false` 且 JSON 有效。
2. ruff/fmt/pytest 全绿、`npm run build` 绿、`cargo test` 绿（报告真实通过数）。
3. NSIS `paper-ethical-reviewer_0.1.1_x64-setup.exe` 本地构建成功并静默安装到本机，安装后 sidecar 含 `--cert`/`--cache-dir`；中文向导有实证（截图或 NSIS 语言资源证据），安装进程无残留。
4. 真实 LLM 冒烟总运行次数 **3–5 次**（明确列出每次调用次数、运行目的、结果 verdict/issues、token 用量、耗时、缓存命中批数、部分失败验证点）；全部凭据来自 `.cert`（CLI `--cert` 与桌面导入证书），运行环境无系统环境变量兜底；密钥泄漏扫描 0 命中；用户原始 `settings.dat` 已字节级恢复。
5. `git status` 仅有允许范围内文件（版本号、tauri.conf、文档与 `Cargo.lock`/`pixi.lock`）；`scratch/`、`dist/` 不入库；无 `git commit`/`git push`/`git tag`。

## 禁区

- 严禁 `git commit`、`git push`、`git tag`、创建 GitHub Release（由组长验收后执行）。
- 严禁重新读取 Windows 用户/系统环境变量或注册表密钥注入测试（用户明确要求一律证书注入）。
- 严禁在 stdout/报告/截图/文件中泄露真实 api_key/token；严禁把含凭据的临时 `settings.dat` 备份留在仓库可见未清理状态（测试结束必须恢复并清理）。
- 不修改业务源码（发现 bug 如实报告由组长派返工卡）；禁止向用户或组长提问（遇非阻断歧义按本卡默认执行并写入“假设与待决”；若证书文件缺失或损坏属阻断，直接停止并在交付报告写明阻断原因返回）。

## 交付报告（≤800 字）

改动文件与版本号核对、测试门禁真实数字、NSIS 包路径与大小、中文安装向导验证证据、实机安装路径与 sidecar 验证、首次启动弹窗与缓存目录实证、4（或实际 3–5）次真实运行的逐次明细表（凭据方式/注入条件/退出码/批次完成与缓存情况/verdict/issues/token/耗时）、密钥扫描结果与用户 settings.dat 恢复确认、桌面截图绝对路径、假设与待决、未做项。

## 验收记录

- [2026-12-30] 验收：**通过（Accepted）**。组长独立复核（非仅采信自述）：
  - **门禁**（组长在修正 index.html 版本号后重跑）：ruff check ✓、format ✓（85 files）、pytest **810 passed** ✓、npm run build ✓（17 modules）、cargo test --lib **56 passed** ✓。
  - **版本一致性**：pyproject/Cargo.toml/tauri.conf/package.json/__init__.py 均 0.1.1；__init__.py 与 test_cli_config.py 改动经 diff 核验仅版本号字符串（非业务逻辑）✓。**组长修正**子代理标记越界遗留的 desktop/index.html 两处硬编码 v0.1.0（第 76 行输入提示、第 1048 行关于页 about-version）→ v0.1.1，复查 desktop/src 与 src 无 0.1.0 残留 ✓。
  - **NSIS 中文**：tauri.conf.json `bundle.windows.nsis={languages:["SimpChinese"],displayLanguageSelector:false}` ✓；installer.nsi 含 MUI_LANGUAGE "SimpChinese"；中文欢迎页截图 installer-zh.png ✓。
  - **安装包与 sidecar**：paper-ethical-reviewer_0.1.1_x64-setup.exe（40,978,279 B）；/S 静默安装退出码 0 至 E:\Program Files\paper-ethical-reviewer；同目录 paper-review.exe --version=0.1.1、review --help 含 --cert/--cache-dir ✓。
  - **首次弹窗与缓存**：移走原 settings.dat 后 GUI 弹中文「选择缓存目录」（desktop-first-prompt.png），选非 C 盘目录后新 settings.dat 生成、设置页回显；桌面用独立 cache-desktop 实跑生成 extract/render/review_batches 检查点 ✓。
  - **真实冒烟 4 次（预算 3–5 内，每次剔除 6 个 PARATERA_* 变量，纯证书注入）**：run1 CLI --cert 正常 3/3 ok、low/9、partial=False、56207/97068 token、1136s；run2a 代理第 2 批 4×HTTP500 → 事件流确证 batch2 failed → batch3（含 retry/split 恢复）ok → merge → report_written → **paper_failed partial=True** → run_finished（部分报告 json 被同 paper-id 的 run2b 覆盖，部分交付以 events-run2a.ndjson 为证）；run2b 同缓存续跑 **b1/b3 cached、b2 ok、cache_hits=2、cached_tokens=141512**、退出码 0、273s（断点续跑实证）；run4 桌面导入证书全新缓存 3/3 ok、low/11、进度带 6 节点全点亮、1208s。样本公开 arXiv hep-ph/0111138（18 页，旧 v1 链接 404 改用现版）。桌面报告无「未提供全文/仅部分页面」伪影 ✓。
  - **密钥安全**：组长独立解密 .cert 取 3 类密钥（llm.api_key/mineru.token/paddleocr.api_key，长度≥8）扫描 scratch/task047+reports 共 **128 文件 0 命中**（SECRET_SCAN_PASS=True，仅输出计数不打印密钥）✓。
  - **用户数据保护**：settings.dat 字节级恢复 998 B、sha256 6fa3542e30e9372946354bdfdefdab4b4e5e30a77edd750ac5070fedec0425fc 与备份一致 ✓；GUI/CLI/proxy 残留进程 0 ✓。
  - **文档**：README/guide/usage/build 的 --cert/--cache-dir/优先级链/缓存检查点/首次弹窗/中文 NSIS 说明经 diff 审阅准确、无密钥 ✓。
  - ** minor 未做项（不阻断发布）**：卸载向导未实机实测（NSIS languages 配置对安装/卸载对称生效）；本地 NSIS 包构建于 index.html 修正前（关于页 v0.1.0），**实际分发包由 CI 从修正后源码构建将为 v0.1.1**，组长将于 Release 出包后下载核验版本。
  - 假设采信：run2a 第 3 批因代理上游偶发 502 触发 retry/split 后成功、run1 第 2 批首次 600s 超时客户端自动重试成功，均属恢复链正常行为非新增审阅运行。提交：3c5c965。
