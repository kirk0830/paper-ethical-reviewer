# TASK-015: 前端——按模型设置页、主页模型与参数三级联动、底部状态栏与署名

- 状态：Accepted
- 依赖：TASK-014（后端新 Settings 结构与上下文窗口注入）、TASK-013（界面基线）
- 设计依据：`docs/adr/0008-per-model-settings-status-bar.md`（§3 设置页、§4 主页联动、§5 状态栏）；ADR-0007（视觉令牌/组件基线）
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

按 ADR-0008 重做前端设置与主页模型选择，新增底部状态栏。仅改 `desktop/` 前端（index.html、src/*.ts、src/style.css）；不改 Rust 后端、CLI、tauri.conf.json、capabilities、docs（本卡与 ADR 由组长维护）。沿用 ADR-0007 设计令牌与组件风格。

## 禁区

- 不改 `desktop/src-tauri/**`、`vite.config.ts`、`tauri.conf.json`、`capabilities/`、Python `src/`、`tests/`、`docs/`、`RULES.md`、`AGENTS.md`。
- 不引入 React/Vue/组件库/图标字体/CDN/外链字体；运行时零网络请求；不 `git commit`/`git push`；不改 git 配置；禁止提问（歧义按本卡默认执行并写入"假设与待决"）；临时文件只放 `scratch/`；不写真实 api_key。
- Google TypeScript Style Guide；`tsc --noEmit`（strict）通过。

## 工具链环境

```bash
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
```

## 0. 后端契约（TASK-014 已实现，先读 desktop/src-tauri/src/settings.rs 确认）

```ts
interface ModelEntry { name: string; efforts: string[]; context_windows: string[]; }
interface Settings {
  base_url: string; api_key: string;
  models: ModelEntry[];
  selected_model: string;
  selected_effort: string;            // ""=不设置
  selected_context_window: string;    // "200K"|"400K"|"1M"
}
```
- effort 合法值 low/medium/high/xhigh/max（可空数组）；context 合法值 200K/400K/1M（每模型非空）。
- Tauri 命令不变：get_settings/save_settings/start_extract/start_review/cancel_run/read_report_markdown；事件 run-event/run-log/run-exit 不变。上下文窗口由 Rust 按 selected_context_window 注入，前端只需持久化选择。

## 1. types.ts 与 mock.ts

- types.ts：新增 `ModelEntry`，`Settings` 改为上述结构；新增 `ALL_EFFORTS`（保留）、`CONTEXT_WINDOWS = ['200K','400K','1M']`、`DEFAULT_CONTEXT_WINDOW='400K'`。
- mock.ts：内存 Settings 改为新结构（默认模型 efforts 五档、context_windows 三项、selected_context_window='400K'）；`save_settings` 按新结构校验/存储（模型名去重、efforts/context 合法值过滤、selected_* 归属校验，模拟后端规则）；get_settings 返回新结构；其余模拟事件序列/示例报告不变。

## 2. 设置模态重做（index.html + main.ts + style.css）

保留 ADR-0007 模态外壳（遮罩/卡片/header 关闭/body 滚动/footer、Esc/遮罩关闭、焦点陷阱与归还、保存 spinner+toast、错误 role=alert）。内容改为两节：

### 2.1 供应商节（单供应商）
- 小节标签「服务连接」+ 备注文字「当前仅支持一个供应商」（12 secondary）。
- Base URL 输入（设置后保持显示，placeholder https://api.example.com/v1，helper「OpenAI 兼容接口地址；留空则使用 CLI 配置/环境变量兜底。」）。
- API Key 密码态输入 + 眼睛切换（aria-label 显示/隐藏密钥，helper「加密保存在本机（DPAPI），不会写入日志。」）。

### 2.2 模型节
- 标题行：左「已添加」（小节标签），右「添加模型」按钮（secondary，加号图标）——位于表格右上角。
- 表格（语义 table 或 role=table 行列）：表头 模型名称 / 思考强度 / 上下文窗口 / 操作；每行：
  - 列1 模型名（mono 芯片或文本）；
  - 列2 该模型 efforts 胶囊（多个小徽章；空则显示「无」灰字）；
  - 列3 该模型 context_windows 胶囊（200K/400K/1M 小徽章）；
  - 列4 编辑（铅笔图标，aria-label「编辑模型 {name}」）+ 删除（X/垃圾桶图标，aria-label「删除模型 {name}」）ghost 图标按钮。
  - 删除：从 models 移除；若删的是 selected_model 则 selected_model 取剩余首个或 ""，并联动重置 selected_effort/selected_context_window；即时持久化（save_settings）或随设置保存提交（按"编辑/删除即更新模态内草稿，设置保存时统一提交"实现，见 2.4）。
  - 空列表：空态行「尚未添加模型，点击右上角「添加模型」」。
- 表格可滚（max-height 约 240px），行高对齐、分隔线 separator。

### 2.3 添加/编辑模型小页面（嵌套模态）
- 独立小模态（叠在设置模态之上，更高 z-index；同样遮罩/Esc/焦点管理），标题「添加模型」或「编辑模型」。
- 第1行：模型代号输入（label「模型代号（model-name）」，placeholder 如 DeepSeek-V4.1-Flash-1214，必填去空白）。
- 第2行：思考强度多选（label「思考强度（reasoning effort）」，low/medium/high/xhigh/max 芯片化真实 checkbox，可全不选=该模型不支持思考强度；helper「勾选该模型支持的档位」）。
- 第3行：折叠区「高级选项」（可展开/收起，默认收起，按钮 aria-expanded）——内含上下文窗口多选（label「上下文窗口」，200K/400K/1M 芯片化真实 checkbox，**默认勾选 400K**；helper「该模型支持的上下文长度，默认 400K」）。
- 左下角按钮：「保存」（primary）+「清空」（secondary）。保存：校验模型名非空、context_windows 至少一项（若全不选则默认补 400K 或提示——按"全不选自动用 400K"处理）；新增或更新（编辑按原名匹配，改名视为更新该行）草稿 models 一行，关闭小页面回到设置模态并刷新表格。清空：重置小页面表单（名空、effort 全不选、context 仅 400K 勾选、高级选项收起），不关闭、不影响表格。
- 编辑：打开时回填该模型 name/efforts/context_windows，高级选项若有非默认 context 可展开。

### 2.4 设置保存
- 设置模态「保存」：提交 base_url/api_key/models（草稿）+ 当前 selected_model/selected_effort/selected_context_window（来自主页选择，保持不被设置模态覆盖）；调用 save_settings；成功关闭+toast「设置已保存」；失败错误区展示。
- 设置模态「取消」/关闭：丢弃草稿，不影响已保存设置与主页选择。
- 移除旧设置模态中的"当前模型/本次档位"下拉与全局 effort 组（选择移至主页）。

## 3. 主页「模型与参数」卡片（左栏，置于论文输入卡片之上）

- 新卡片标题「模型与参数」（滑块/芯片图标）。三个纵向下拉框（select，label 关联）：
  1. 「模型」：选项 = settings.models 的 name；
  2. 「思考强度」：选项 = 「不设置」(value "") + 所选模型 efforts；
  3. 「上下文窗口」：选项 = 所选模型 context_windows。
- 联动逻辑：
  - 切换模型→重填思考强度/上下文选项；思考强度重置 ""、上下文重置 "400K"（若该模型支持否则首项）；更新 selected_model/effort/context 并 save_settings 持久化。
  - 切换思考强度/上下文→更新对应 selected_* 并 save_settings。
  - 无模型：三下拉禁用 + 卡片内提示「请先在设置中添加模型」（12 secondary）。
- 初始化与设置保存后：从 get_settings 同步三下拉的选项与选中值。
- 下拉样式沿用 ADR-0007 select 令牌；卡片用 .card 风格。

## 4. 底部状态栏（状态灯 + 署名）

- `#app` 网格行改 `56px 1fr auto`；新增底部状态栏（常驻，surface 底、上边框 separator、padding 8px 24px），内容右对齐竖排两行：
  - 上行：状态灯圆点（10px，红/黄/绿，配文字）+ 状态文字（12/16）；
  - 下行：署名 `Developer: kirk0830 <yike.huang@aliyun.com>`（11px，灰色 var(--text-secondary)，斜体）。
- 状态判定（优先级高→低，实现为纯函数 deriveStatus(state)）：
  1. 红：未配置（base_url 空 或 api_key 空 或 models 空）→「未配置供应商：请填写 Base URL、API Key 并添加模型」（可按缺项细化文案）；
  2. 黄：running →「运行中」；
  3. 红：lastRunError 非空 →「运行报错：{error}」；
  4. 黄：路径空 →「待开始，请选择文件/文件夹」；
  5. 绿：lastRunSucceeded →「已完成」；
  6. 绿：其余（已选路径且空闲）→「就绪，点击即可开始」。
- 状态来源：初始化 get_settings 得配置态；路径输入变化、运行开始/结束/失败/取消、设置保存后重新计算。lastRunError 在开始新运行或更改路径时清除；lastRunSucceeded 在 run_finished ok>0&&failed==0&&!cancelled 或 run-exit code 0 置位，新运行开始清除。
- 状态灯颜色令牌：红 var(--danger)、黄 var(--warning)、绿 var(--success)；圆点 + 文字成对（不单独靠颜色）；状态区 role=status aria-live=polite。
- 运行状态卡片内徽章/步骤条保留，与底部全局状态灯并存（卡片=运行进度，底部=全局就绪/配置态）。

## 5. 功能保持（不得回归）

- 路径校验（空/解析仅 .pdf，invalid 态）、单实例运行/取消、事件全覆盖、report_written 渲染报告（净化/徽章/风险）、报告/日志标签页与键盘、日志智能吸底、深色模式（含 theme-switching 过渡抑制）、toast、设置模态焦点管理、对话框 open。
- 报告渲染、markdown.ts、bridge.ts、icons.ts、ui.ts 既有正确逻辑保持；新增图标（铅笔/垃圾桶/滑块/状态灯如需）加入 icons.ts。

## 6. 可访问性与响应式

- 新增表格/下拉/嵌套模态/状态栏均键盘可达、focus-visible、aria-label/role 完备；嵌套模态焦点陷阱独立、Esc 先关小页面再关设置模态；状态灯文字成对。
- 窄于 980px 单列时「模型与参数」卡片随左栏堆叠；底部状态栏常驻可见；署名与状态文字不溢出（必要时换行/截断）。

## 验证（同步跑完再返回）

1. `cd desktop && npm run build`（tsc --noEmit + vite build）通过。
2. `cd desktop/src-tauri && cargo test`（应仍全通过，后端未改）、`cargo fmt --check`。
3. `npm run dev` 起 Vite，curl http://localhost:1420 返回 200；说明纯浏览器 mock 模式可预览（无法截图/点击则说明，视觉与交互验收由组长做）。
4. grep 生产 dist 无 mock 残留。
5. 自查 visual-review 清单并记录已检查/未验证项。

## 验收标准（组长独立复核）

1. npm run build ✓、cargo test 全通过 ✓、cargo fmt ✓、dist 无 mock 残留 ✓。
2. `git status --short` 仅 desktop/ 前端改动（node_modules/dist/target 已忽略）。
3. 组长经 dev 预览复核：设置页供应商节/模型表格/添加编辑小页面（高级选项折叠、默认 400K、保存/清空）、主页三级联动（切换模型重置档位/上下文、无模型禁用）、底部状态灯六态判定与署名、深色/窄屏、键盘可达；报告渲染与运行流程不回归。
4. 交付报告 ≤400 字：完成事项、文件清单、命令结果数字、假设与待决、未验证 GUI 项。

## 交付报告格式（≤400 字）

完成事项、新增/修改文件清单、命令结果摘要、关键设计决策、假设与待决（含未验证 GUI 行为）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：`npm run build` ✓（17 模块，CSS 23.25 kB / JS 136.19 kB）、`cargo test` 24 passed ✓、`cargo fmt --check` ✓、dist 无 mock 残留 ✓；`git status` 仅 6 个前端文件。代码审阅：types.ts 新结构 + CONTEXT_WINDOWS/DEFAULT_CONTEXT_WINDOW；main.ts `deriveStatus` 纯函数六态优先级正确（红未配置含缺项细化 → 黄运行中 → 红报错 → 黄未选路径 → 绿已完成 → 绿就绪）、`renderHomeControls` 三级联动（无模型禁用+提示、切换模型重置 effort ""/context 400K 或首项）、`persistSelection` 串行保存+refresh、模型表格 createPills/编辑删除（删除所选联动重置）、嵌套模态 resetModelForm/saveModelForm（重名校验、context 空补 400K、efforts 过滤）/clearModelForm/高级选项折叠/独立焦点陷阱/Esc stopPropagation 逐层关闭/焦点归还、saveSettings 提交+refresh、运行态 lastRunError/lastRunSucceeded 联动与 clearRunOutcome；index.html 模型参数卡/供应商节+备注/已添加表格/嵌套小页面左下保存清空/底部状态栏+署名；style.css 状态灯三色映射语义令牌、表格 sticky/胶囊/嵌套 z-index 150/高级面板/署名斜体/响应式。浏览器实测初始态：三行网格 56/1061/49、模型下拉默认 DeepSeek、effort 不设置+五档、context 200K/400K/1M 默认 400K、状态灯红 #b3261e +「未配置供应商：请填写 Base URL、API Key」、署名 italic #546371、控制台 0 error/warn。未验证项：设置/嵌套模态打开后的表格渲染与交互、三级联动实际点击、状态灯六态切换需可见浏览器面板（当前关闭，指针点击不可用），以代码审阅为准；真实窗口交互由用户运行 `npm run tauri dev` 最终确认。提交：本次 `feat` commit。
