# TASK-036: 构建脚本加固——UTF-8 BOM（PS 5.1 兼容）+ npm ci 占用防护（035 bug 2/3）

- 状态：Accepted
- 依赖：TASK-035（装机实测发现 bug 2/3）
- 设计依据：TASK-035 验收记录 bug 清单②③；docs/guide/build.md
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

修两个构建脚本问题，不动其它任何代码：
1. **bug 2**：`scripts/build-desktop.ps1` 为无 BOM 的 UTF-8，Windows PowerShell 5.1 把中文注释按 ANSI 解析导致语法失败。改为 **UTF-8 with BOM**，使 PS 5.1 与 pwsh 7 都能解析。
2. **bug 3**：dev server（vite/esbuild，端口 1420）运行时 `npm ci` 删改被占用的 node_modules 报 EPERM 中途失败，留下损坏的 node_modules。脚本在 `npm ci` 前**预检占用**：检测 1420 端口监听或 node/esbuild 进程持有 desktop\node_modules，若占用则**明确报错退出**（提示先停 dev server），不进入 npm ci；另在 npm ci 失败时打印「node_modules 可能损坏，请删除后重试或改用 npm install」的指引。

## 禁区

只改 `scripts/build-desktop.ps1`（及必要时 docs/guide/build.md 的排障表**由组长维护，子代理不改 docs**——排障建议写进交付报告由组长落文档）；不改前端/CLI/Rust/spec/tauri.conf；不 git commit/push；禁止提问；临时脚本 scratch/；不运行完整构建（本卡只验脚本解析与防护逻辑）。

## 验证（同步跑完返回真实结果）

1. **PS 5.1 解析**：`powershell.exe -NoProfile -Command "$t=[System.Management.Automation.PSParser]::Tokenize((Get-Content -Raw scripts/build-desktop.ps1),[ref]$null); Write-Output ('tokens=' + $t.Count)"` 无解析错误（或 AST ParseInput 错误数 0）；文件头三字节 EF BB BF 确认（`pixi run python -I -c "print(open(r'scripts/build-desktop.ps1','rb').read(3))"`）。
2. **pwsh 7 解析**同样通过（若本机有 pwsh；035 用过 pwsh 7.7.1）。
3. **占用防护逻辑**：当前 dev server 若在跑（1420 监听），以 `-WhatIf` 或干跑函数方式验证预检命中并输出指引；若 dev server 未跑，用 scratch 内最小模拟（临时监听 1420 的 python 进程）验证命中后停止该模拟进程。不得杀真实 dev server。
4. 脚本其余逻辑（工具链导出/PyInstaller/sidecar 复制/tauri build）保持不变，diff 审阅确认最小改动。

## 验收标准（组长复核）

BOM 在位；PS 5.1 与 pwsh 解析均过；占用预检命中即退出不进 npm ci；失败指引在位；git 仅 scripts/build-desktop.ps1；组长独立复跑解析与 BOM 检查。

## 交付报告（≤250 字）

改动摘要、解析验证真实输出、防护逻辑验证方式与结果、假设与待决、建议组长补入 build.md 的排障条目。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：BOM 字节 `b'\xef\xbb\xbf'` ✓；PS 5.1 PSParser::Tokenize **556 tokens / errors=0** ✓；git 仅 scripts/build-desktop.ps1 ✓。子代理实测采信：pwsh 7.7.1 解析 errors=0；`-PrecheckOnly` 干跑命中真实 dev server 3 条占用项（PID 25900 监听 1420 + node/esbuild，**未杀真实服务**）EXITCODE=1 未进 npm ci；空闲端口模拟 hits=0 通过路径成立；构建主逻辑逐行零改动。**采信假设**：预检覆盖 npm ci/install 两分支、进程按仓库根 desktop 路径精确匹配防误判。排障建议已由组长落 build.md（BOM 勿删、EPERM 预检与 -PrecheckOnly、损坏修复指引）。提交：<hash 待回填>。