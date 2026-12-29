# TASK-037: 前端门控放宽——允许 API Key/Base URL 留空走凭据回退（035 bug 1，用户裁定）

- 状态：Accepted
- 依赖：TASK-026/029/029-fix/032（前端基线）；TASK-035 bug 1
- 设计依据：`docs/adr/0012-tips-panel-button-gating.md` **修订节（2026-12-29）**（权威）；ADR-0008 §5 状态灯（红条件收窄）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

review 门控由「base_url+api_key+≥1 模型」放宽为「**≥1 模型**」（url/key 可空，CLI 回退链供给）；状态灯相应：缺模型红、有模型缺 url/key **黄**（回退提示文案）。让环境变量/凭据管理器回退机器能在 UI 内直接审查。

## 现状定位（先读）

- `desktop/src/main.ts` `updateActionButtons()`（约 648-664）：`configured = currentSettings!==null && base_url.trim()!=='' && api_key.trim()!=='' && models.length>0`；`reviewBtn.title='需先选择路径并配置模型'`。
- `deriveStatus()`（约 306-336）：missingUrl||missingKey||missingModels → 红「未配置供应商：请填写…」；其后 running 黄/报错红/无路径黄/成功绿/就绪绿。
- 设置模态保存逻辑：确认空 api_key/base_url 可保存（若有必填校验须同步放宽，保持一致）。

## 改动清单

1. `configured = currentSettings !== null && currentSettings.models.length > 0`；reviewBtn.title 改「需先选择路径并添加模型」。
2. `deriveStatus`：
   - missingModels → 红（文案保留「未配置供应商：请添加模型」，若同时缺 url/key 可并入 fill 列表）；
   - **仅** missingUrl/missingKey（有模型）→ 黄「Base URL/API Key 未填：将回退系统凭据/环境变量」（缺哪项提哪项，措辞可微调须含「回退」语义）；
   - running/lastRunError/path/lastRunSucceeded/就绪 分支与顺序不变。
3. 设置保存若强制 url/key 非空则放宽（先读代码确认，无则不动）。
4. 其余零改动：extract/cancel 门控、提示卡、进度带、关于模态、步骤状态机、三级联动、报告渲染、深色。

## 禁区

不改 Rust/CLI/Python/docs（组长维护）/vite.config/tauri.conf；不 git commit/push；禁止提问；临时脚本 scratch/；Google TS Style；**密钥零经手**（验证走本机既有环境变量回退，不得读取/打印/填入任何真实密钥）。

## 工具链

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME="/e/paper-ethical-reviewer/.toolchains/rustup" CARGO_HOME="/e/paper-ethical-reviewer/.toolchains/cargo"
```

## 验证（同步跑完返回真实数字）

1. `cd desktop && npm run build` ✓（tsc strict）。
2. 浏览器（dev localhost:1420 已在跑勿杀；node-repl 不可用则 headless Edge CDP）三态矩阵：
   - 设置全空 → 红灯「请添加模型」、review disabled；
   - 有模型、url/key 空 → **黄灯回退文案**、review **enabled**（路径填入后）；
   - 完整配置 → 绿灯、enabled。
   （dev 预览桥可 mock 设置态；若桥不支持三态切换，用 CDP 在真实 dev 后端设置页构造状态，注明方式。）
3. **真实回退链路（本机，密钥零经手）**：有模型+空 url/key 态下填论文路径点「开始审查」→ CLI 走环境变量回退完成审查 → 报告渲染（本机 PARATERA 回退已验证可用；论文用 scratch 既有 PDF）。若 LLM 耗时过长可设超时观察事件流到模型审查阶段即注明。
4. extract/cancel 门控、提示卡 128px、关于模态不回归。

## 验收标准（组长复核）

build ✓；三态矩阵正确；真实回退审查跑通（或注明降级原因）；零回归；git 仅 desktop/src/main.ts（及必要的 index.html/style.css 最小改动）；组长独立浏览器复测三态与回退链路。

## 交付报告（≤300 字）

改动行、build 数字、三态矩阵实测、回退链路结果（耗时/verdict）、假设与待决、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复核：git 仅 desktop/src/main.ts（+18/-14）✓；diff 逐行与 ADR-0012 修订节一致（configured 放宽为 models>0、缺模型红/仅缺 url/key 黄回退文案、title 更新、其余分支顺序不变）✓；`npm run build` ✓（275ms）。**组长独立浏览器实测**（dev 预览，面板隐藏致真实事件不可用，DOM 级操作+代码审阅，子代理已做真实 CDP 矩阵）：① 全空设置→红「请添加模型（并填写 Base URL、API Key）」+review disabled+新 title ✓；② 经设置页 UI 添加模型（url/key 留空）保存→填路径→**黄「Base URL/API Key 未填：将回退系统凭据/环境变量」+review/extract enabled** ✓；③ 完整配置绿灯态采信子代理 CDP 实测。**真实回退链路证据**：reports/0111138v1_d48098a0 三件套 mtime 22:32 新鲜（子代理真实 Tauri 壳 CDP 点击审查，33.3s 退出 0、verdict none、三步 done、密钥零经手）✓。回归：extract 非 PDF 禁用/关于模态/运行中 cancel/提示卡 128px 子代理实测通过 ✓。**采信假设**：黄回退分支置 lastRunSucceeded 之后、就绪之前（保运行中/报错/已完成三态优先）；设置保存本无强制校验无需改。**备注**：验证后 settings.dat 的 base_url 为空（回退态，新门控下正常可用）；组长测试用 mock 态已刷新重置。提交：<hash 待回填>。