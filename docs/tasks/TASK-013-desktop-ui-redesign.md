# TASK-013: 桌面壳界面重设计（Quiet workspace 视觉基线、报告渲染、深色模式、dev 预览桥）

- 状态：Accepted
- 依赖：TASK-012（桌面壳已验收）
- 设计依据：`docs/adr/0007-desktop-ui-redesign.md`（视觉/布局权威）；ADR-0006 §1–5、§7（后端契约，不改）；`docs/design.md` §10
- 工作目录：`E:\paper-ethical-reviewer`
- 视觉基线：Quiet workspace（浅色优先）+ 深色模式；报告阅读区借用 Paper editorial 排版规则（行宽/标题层级），配色仍用工作台令牌。

## 目标

把 `desktop/` 前端从"按钮输入框堆叠"重做为可对外发布的专业工作台界面：完整设计令牌、两栏布局、组件状态、渲染化报告、深色模式、可访问性。**仅改前端**；Rust 后端、CLI、tauri.conf.json、capabilities、窗口尺寸一律不改。所有现有功能语义保持（见"功能保持清单"）。

## 禁区

- 不改 `desktop/src-tauri/**`、`desktop/vite.config.ts`（除非构建必需且说明）、`tauri.conf.json`、`capabilities/`、`src/`（Python）、`tests/`、`docs/`（本卡与 ADR-0007 由组长维护）、`RULES.md`、`AGENTS.md`。
- 不引入 React/Vue/组件库/图标字体/外部 CDN/外链字体；运行时不得有任何网络请求（npm 依赖在构建期打包进产物）。
- 不 `git commit` / `git push`；不改 git 配置；不向任何人提问（歧义按本卡默认执行并写入交付报告"假设与待决"）。
- 不在任何文件/日志/测试输出写入真实 api_key；临时文件只放 `scratch/`。
- Google TypeScript Style Guide；`tsc --noEmit`（strict）必须通过。

## 工具链环境（bash 中先导出）

```bash
export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'
export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'
export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
```

## 新增依赖

```bash
cd desktop && npm install marked dompurify
```

- `marked`（GFM Markdown 解析）、`dompurify`（HTML 净化）。两者自带 TS 类型；若 `dompurify` 类型缺失则 `npm install -D @types/dompurify`。版本取 npm 当前稳定版，写入 package.json + lock。

## 文件清单

修改：`desktop/index.html`、`desktop/src/main.ts`、`desktop/src/style.css`、`desktop/package.json`(+lock)、`desktop/src/types.ts`（如需）。
新增：`desktop/src/bridge.ts`、`desktop/src/mock.ts`、`desktop/src/markdown.ts`、`desktop/src/icons.ts`；可按需再拆 `desktop/src/ui.ts`（toast/模态/焦点管理辅助）。允许合理模块拆分，但保持 vanilla TS。

## 1. 设计令牌（CSS 自定义属性）

全部颜色/圆角/间距/阴影定义为令牌，禁止组件内散落硬编码色值（语义色徽章可引用令牌）。`:root` 浅色默认；`:root[data-theme="dark"]` 覆盖同组令牌。`color-scheme` 随主题。

浅色：
```
--canvas:#F5F7F8; --surface:#FFFFFF; --surface-tint:#E7F3F1;
--text:#202A32; --text-secondary:#546371; --separator:#D8DFE5;
--accent:#11685F; --accent-hover:#0E574F; --on-accent:#FFFFFF;
--focus-ring:rgba(17,104,95,.35);
--danger:#B3261E; --danger-bg:#FBEAE9;
--warning:#B26A00; --warning-bg:#FFF4E0;
--success:#1E7A46; --success-bg:#E6F4EA;
--info:#1D5FA6;  --info-bg:#E8F0FB;
--console-bg:#101820; --console-text:#D5DEE5;
--radius-control:6px; --radius-panel:8px; --radius-modal:12px;
--shadow-overlay:0 12px 32px rgba(16,24,32,.18);
--space-1:4px; --space-2:8px; --space-3:12px; --space-4:16px; --space-5:24px; --space-6:32px;
```
深色：
```
--canvas:#14181B; --surface:#1C2226; --surface-tint:#17322E;
--text:#E6EAED; --text-secondary:#9AA7B0; --separator:#2C353B;
--accent:#3FA796; --accent-hover:#5BBBAB; --on-accent:#0E1A18;
--focus-ring:rgba(63,167,150,.4);
--danger:#F28B82; --danger-bg:#3A2320;
--warning:#FDD663; --warning-bg:#3A3018;
--success:#81C995; --success-bg:#1E3226;
--info:#8AB4F8;  --info-bg:#1E2A3A;
（console 令牌不变；圆角/间距/阴影不变）
```

字体与字号：
- 栈：`"Segoe UI","Microsoft YaHei","PingFang SC",system-ui,sans-serif`；基准 14px/1.5。
- 品牌名 16/24 semibold；面板标题 14/20 semibold；小节标签 12/16 medium（secondary 色）；正文 14/22；元信息 12/16；数值 `font-variant-numeric: tabular-nums`。
- 报告 prose：15px/1.75；h1 22/30、h2 18/26、h3 15/23 semibold；阅读列 `max-width:72ch` 居中；段距 12px；blockquote 左边框 accent；inline code 底 surface-tint；table 边框 separator、表头 surface-tint；hr separator。
- 日志控制台：等宽 `Consolas,"Cascadia Mono","Courier New",monospace` 12/18，固定深色底（不随主题变浅）。

## 2. 布局

`#app` 网格行：顶栏 56px + 主区 1fr，高度 100vh，overflow hidden。

- **顶栏**：surface 底、下边框 separator。左：内联 SVG 品牌标识（24px，accent 色，简洁盾/文档意象）+ 产品名「论文伦理审查」16 semibold（窗口 <1100px 可隐藏副标题）。右：主题切换 ghost 图标按钮（太阳/月亮，aria-label「切换深色模式」/「切换浅色模式」）+「设置」secondary 按钮（齿轮图标 + 文字）。
- **主区**：`display:grid; grid-template-columns:minmax(340px,400px) 1fr; gap:16px; padding:16px 24px;` 两栏各自 `min-height:0`。窗口宽 <980px（媒体查询）退化单列堆叠，左栏内容在上、右栏标签区在下，主操作保持可达；整体可纵向滚动。
- **左栏**（flex column，gap 16，overflow-y auto）：
  1. 卡片「论文输入」：面板标题（文档图标 + 文字）；标签「PDF 文件或文件夹路径」12 secondary；路径 input（36px 高，全宽，placeholder「输入或选择论文 PDF / 文件夹路径」）；按钮行：secondary「选择 PDF」（文件图标）+ secondary「选择文件夹」（文件夹图标）；提示文字 12 secondary：「平铺文件夹视为一篇论文；含子文件夹时每个子目录为一篇（批处理）。」路径为空提交时 input 显示 invalid 态（danger 边框 + aria-invalid + 内联错误提示），不仅靠状态行。
  2. 操作行：primary「开始审查」（播放图标，flex:1）+ secondary「仅解析文本」（扫描/文本图标）+ danger 描边「取消」（停止图标，非运行时 disabled）。运行中 primary/secondary disabled、cancel enabled。
  3. 卡片「运行状态」：标题行 + 状态徽章（就绪=灰 / 运行中=accent 带轻微脉冲 / 已完成=success / 失败=danger / 已取消=warning；徽章均图标+文字）。运行时标题下 3px 不定进度条（accent）。三步步骤条（横向紧凑）：①文本抽取 ②模型审查 ③报告生成，每步图标圆点 + 标签 12；状态 pending（separator）/active（accent 脉冲）/done（success 勾）/error（danger）/skip（secondary，仅解析时②③为 skip）。其下明细键值行（12/16，仅有数据时显示）：当前论文、抽取文件、后端、缓存命中、页数、模型、模式、调用次数、prompt/completion tokens、耗时。
- **右栏**（面板，flex column，min-height 0）：
  - 标签栏 `role=tablist`：「审查报告」（文档图标）/「运行日志」（终端图标）；激活态 accent 下划线 + text 色，非激活 secondary；方向键左右切换、Home/End 首尾。标签栏右侧（报告页激活且已加载时）：ghost 图标按钮「复制报告目录」（复制图标，点击 navigator.clipboard.writeText + toast「已复制」）。
  - `role=tabpanel` 两个，flex:1 overflow auto：
    - **报告页**：顶部 meta 条（paper-id 芯片 + 报告目录文本 12 secondary 截断 + 风险徽章若可提取）；内容 `.prose` 容器（max-width 72ch，margin auto，padding 24 32）渲染净化后 HTML。空状态：居中图标 48 secondary + 标题「尚无审查报告」14 + 提示「在左侧选择论文路径并点击「开始审查」，完成后报告将显示在这里。」12。新报告加载后滚动到顶。
    - **日志页**：控制台深色底、等宽 12/18、padding 12、overflow auto；每行 div，前缀 span 着色（[事件]=info、[错误]=danger、[退出]=warning、[启动]/[取消]/[设置]/[提示]=secondary），正文 span console-text。行数上限 5000（超出删最旧）。智能吸底：仅当用户位于底部附近（scrollTop+clientHeight ≥ scrollHeight−40）才自动滚底；否则显示右下浮钮「回到底部」。空状态「暂无日志」居中 secondary。

## 3. 设置模态

- 遮罩 rgba(16,24,32,.5)；卡片 width 600 / max 92vw / max-height 86vh / radius 12 / shadow-overlay；header（标题「设置」16 semibold + ghost 关闭 X，aria-label「关闭设置」）；body 可滚 padding 20 24 gap 20；footer 上边框 separator、右对齐「取消」secondary +「保存」primary（调用中 disabled + spinner）。
- 三节（小节标签 12 medium secondary）：
  1. **服务连接**：Base URL input（placeholder `https://api.example.com/v1`；helper 12「OpenAI 兼容接口地址；留空则使用 CLI 配置/环境变量兜底。」）；API Key password input + 内嵌眼睛切换按钮（aria-label「显示密钥」/「隐藏密钥」，切换 type；helper 12「加密保存在本机（DPAPI），不会写入日志。」）。
  2. **模型**：支持模型列表（每行名称 + ghost X 删除，aria-label「删除模型 {name}」；列表可滚 max-height 160）；添加行 input + secondary「添加」（Enter 亦添加，去重去空白）；「当前模型」select（选项来自支持列表）。
  3. **推理深度（reasoning effort）**：helper 12「勾选服务支持的档位；「本次档位」决定审查时注入的 reasoning_effort。」；五个 effort 为**真实 checkbox** 的芯片化样式（视觉隐藏原生框但保留可访问性，label 芯片：未选 surface+separator 边框，选中 surface-tint+accent 边框+勾图标）；「本次档位」select（「不设置」+ 已勾选档位，顺序 low→medium→high→xhigh→max）。联动规则保持：取消勾选某档位时若本次档位等于它则重置为「不设置」；未勾选任何档位时本次档位只能「不设置」。
- 错误区 `role=alert`（danger-bg/danger，空时隐藏）。保存校验：模型列表为空 → 错误「支持的模型列表不能为空」；其余校验由后端 save_settings 返回错误时展示于此。
- 行为：打开时 get_settings 填充、焦点入第一个输入；Esc 关闭、遮罩点击关闭、关闭后焦点归还「设置」按钮；Tab 在模态内循环（焦点陷阱）；保存成功 → 关闭 + toast「设置已保存」；保存失败 → 错误区展示、保持打开。关闭时清空 api_key 输入值（保持现有安全行为）。

## 4. 报告渲染（markdown.ts）

- `renderReport(markdown: string): string`：`marked.parse(md, {gfm:true, breaks:false, async:false})` → `DOMPurify.sanitize(html, {USE_PROFILES:{html:true}})` 返回净化 HTML。**严禁未净化 innerHTML**。
- 徽章化（渲染后确定性 DOM 处理，textContent 安全）：遍历 `.prose h3`，若文本以 `[critical]`/`[major]`/`[minor]` 开头，将该前缀替换为 `<span class="badge badge--critical|major|minor">` 徽章（保留其余标题文本）。
- 风险徽章：对原始 markdown 正则 `/risk_level[）)]*\s*[：:]\s*(high|medium|low|none)/i` 提取，映射 高/中/低/无 + danger/warning/info/success 色，置于报告 meta 条；未匹配则不显示（优雅降级）。
- prose 样式覆盖标题/段落/列表/blockquote/code/pre/table/hr/strong/em/a（accent 下划线）/img（max-width 100%）。

## 5. 事件 → 状态/步骤映射（保持现有语义）

- startRun：重置步骤为 pending、状态徽章「运行中」、隐藏旧报告（或保留？默认隐藏旧报告并显示空态，与现有行为一致）、切到日志页或保持报告页均可（默认保持报告页，报告写入后自动切报告页）。
- extract_started → 步①active（记录 file）；extract_finished → 步①done（backend/cache_hit/pages）。
- llm_started → 步②active（model）；llm_finished → 步②done（mode/calls/tokens）。
- report_written → 步③done；调用 read_report_markdown 渲染；自动切报告页；meta 条更新 paper-id/dir/风险徽章。
- paper_failed → 当前步 error；状态徽章「失败」（批处理继续，运行态保持到 run_finished）。
- run_finished → 徽章 已完成/失败/已取消（ok/failed/cancelled）；步骤终态化；setRunning(false)。
- run-exit → setRunning(false)；若 run_finished 未先到则据 code/cancelled 更新徽章；日志追加退出信息。
- 仅解析（extract）运行：步①active→done，步②③=skip；run-exit code 0 → 徽章「已完成」+ toast「解析完成」；不加载报告（后端无 extract 预览命令，超出范围）。
- 所有事件仍追加日志（前缀着色）；run-log 追加；状态行文案保持现有中文信息量。

## 6. 深色模式

- 顶栏切换按钮切换 `<html data-theme>`；localStorage 键 `per-theme`（'light'|'dark'）持久化；初始：存储值 ?? `matchMedia('(prefers-color-scheme: dark)')`；无存储偏好时监听系统变化。更新按钮图标与 aria-label。
- `@media (prefers-reduced-motion: reduce)` 关闭脉冲/过渡/进度条动画。

## 7. dev-only 预览桥（bridge.ts + mock.ts）

- `bridge.ts` 导出 `invoke<T>(cmd,args?)`、`listen<T>(event,cb)`、`openDialog(opts)`，main.ts 改为经此调用（替换直接 @tauri-apps 导入）。
- 真实路径：转发 `@tauri-apps/api/core` invoke、`@tauri-apps/api/event` listen、`@tauri-apps/plugin-dialog` open。
- mock 路径条件：`import.meta.env.DEV && !('__TAURI_INTERNALS__' in window)`；经**动态 `import('./mock')`** 加载，确保生产构建 tree-shake 排除 mock。
- `mock.ts`：内存 Settings（默认值同 ADR-0006：models/selected_model=DeepSeek-V4.1-Flash-1214，supported_efforts 五档，selected_effort=''）；监听器注册表；start_review 模拟事件序列（run_started→paper_started→extract_started→extract_finished→llm_started→llm_finished→report_written→paper_finished→run_finished，每步 300–800ms 延时，穿插 run-log 行，结束 run-exit{kind:'review',code:0,cancelled:false}）；start_extract 模拟简化序列 + run-exit{kind:'extract',code:0}；cancel_run → run_finished{cancelled:true}+run-exit{code:130}；read_report_markdown → 返回内置示例报告 Markdown（含结论/risk_level 行、[minor]/[major] 问题、证据、审查局限、运行信息；可用公开 arXiv 示例结构，**不含任何密钥**）；openDialog → 返回假路径（文件 `D:\Downloads\sample-paper.pdf` / 文件夹 `D:\Downloads\papers`）。
- 验收：生产 `dist/assets/*.js` grep 不含 mock 示例报告特征串（如示例 paper-id）与 'mock' 模块内容。

## 8. 图标（icons.ts）

内联 SVG 字符串/工厂（stroke 1.5–1.75，16–20px，currentColor）：品牌标识、齿轮、太阳、月亮、文件、文件夹、播放、扫描/文本、停止/X、眼睛/眼睛闭、加号、删除/X、复制、勾、警告、文档、终端、spinner（CSS 动画）。不引入外部资源。

## 9. 功能保持清单（不得回归）

- 路径校验：空路径提示；「仅解析文本」要求 .pdf 后缀（前端校验 + invalid 态）。
- 单实例运行：运行中禁用启动按钮、启用取消；取消调用 cancel_run。
- 设置：get_settings 填充、save_settings 提交、模型增删去重、当前模型 select、effort 多选联动、本次档位下拉、错误展示、关闭清空 api_key。
- 事件监听 run-event/run-log/run-exit 全覆盖；report_written 加载报告；批处理单篇失败不中断。
- 对话框 open（PDF 过滤 / 文件夹）。
- 所有现有中文文案信息量不减（可优化措辞）。

## 10. 可访问性

键盘全可达；focus-visible 可见聚焦环（--focus-ring）；图标按钮 aria-label；模态 role=dialog aria-modal + 焦点陷阱 + 归还；标签页 role=tablist/tab/tabpanel + aria-selected + 方向键；状态 role=status、错误 role=alert；徽章颜色+文字成对；对比度满足 WCAG AA（正文 ≥4.5:1）。

## 测试与验证（子代理执行）

1. `cd desktop && npm install && npm run build`（tsc --noEmit + vite build）通过。
2. `cd desktop/src-tauri && cargo test`（应仍 16 passed，后端未改）；`cargo fmt --check` 通过。
3. `cd desktop && npm run dev` 起 Vite（端口 1420），curl http://localhost:1420 返回 200；说明纯浏览器 mock 模式可用（无法截图则说明，视觉验收由组长做）。
4. grep 生产 dist 产物确认无 mock 残留。
5. 自查 visual-review 清单（层次/构图/一致性/可用性）并在交付报告记录已检查项与未验证项。

## 验收标准（组长独立复核）

1. npm run build ✓；cargo test 16 passed ✓；cargo fmt --check ✓。
2. `git status --short` 仅含 desktop/ 下改动 + 组长维护的 docs/（ADR-0007、design.md、本卡、tasks/README）；node_modules/dist/target 已忽略。
3. 组长经 Vite dev + 内置浏览器按 visual-review 做视觉验收：浅色/深色、宽/窄（<980px）、空态、模拟运行全流程、报告渲染（徽章/表格/长文）、设置模态（增删模型/effort 联动/保存/错误/Esc/焦点）、日志吸底、toast、键盘可达与聚焦环。发现实质问题在本卡验收记录写明并派 fix。
4. 生产产物无 mock 残留；无 CDN/外链/运行时网络；无密钥入文件/日志。
5. 交付报告 ≤400 字：完成事项、文件清单、命令结果数字、所用视觉基线（Quiet workspace）、假设与待决、未手动验证的 GUI 项。

## 交付报告格式（≤400 字）

完成事项、新增/修改文件清单、命令结果摘要（npm build / cargo test / cargo fmt / dev server / grep）、视觉基线与关键设计决策、假设与待决（含未验证 GUI 行为）。

## 验收记录

- [2026-12-29] 组长独立验收：**不通过（一项关键缺陷）**。
  - 通过项：`npm run build` ✓（tsc strict + vite，16 模块，129.95 kB JS）；`cargo test` 16 passed ✓；`cargo fmt --check` ✓；dist 无 mock 残留 ✓。代码审阅：markdown.ts（marked→DOMPurify 净化→innerHTML，h3 徽章化 textContent 安全，risk 正则提取）、bridge.ts（DEV 守卫 + 动态 import mock）、main.ts（主题/步骤/徽章/标签/模态焦点陷阱/事件映射/功能保持）、ui.ts（toast/trapFocus）、mock.ts（完整事件序列 + 示例报告，无密钥）、index.html（语义结构 + aria）、style.css（令牌与 ADR-0007 一致、`[hidden]{display:none!important}`、prose/console/modal/响应式 979px 单列/reduced-motion）均符合契约。浏览器模块级实测：renderReport 剥离 `<script>`、表格/引用/加粗渲染、`[major]`→badge--major、extractRisk medium→风险：中，全部正确；控制台 0 error/warn。
  - **不通过项（根因）**：`desktop/src/main.ts` 未 `import './style.css'`，`index.html` 亦无 `<link rel=stylesheet>`，全仓库无任何 CSS 引入（grep 证实）。浏览器实测 `document.styleSheets.length===0`、`--accent` 等令牌计算值为空、`#app` grid 未生效、body 字体为浏览器默认 "Noto Sans SC" 而非设计字体栈——**整套样式从未加载**，页面呈现为无样式默认 HTML。此即用户"页面好丑、只有按钮输入框堆叠"的根本原因（自 TASK-012 起即存在，非本次重设计引入）。
  - 修复范围（剩余工作，仅一项）：在 `desktop/src/main.ts` 顶部加入 `import './style.css';`，使 Vite 打包/开发态加载样式表；其余文件不动。修复后 `npm run build` 通过，且开发态页面 `document.styleSheets.length>0`、`--accent` 计算值非空、`#app` grid-template-rows 生效、body 字体为设计栈。
  - 未验证项：像素级截图与指针交互需用户打开内置浏览器面板（当前关闭，screenshot/ax.click 因 NATIVE_BROWSER_VIEWPORT_UNAVAILABLE 不可用）；CSS 修复后由组长复核计算样式与结构，真实窗口交互仍由用户最终确认。

- [2026-12-29] CSS 引入修复后组长复核：`import './style.css'` 已加入 main.ts 第 1 行；npm run build ✓（17 模块，dist/assets/index-*.css 20.01 kB，dist/index.html 含 stylesheet link）；浏览器实测 styleSheets=1、--accent=#11685f、#app grid 56px/639px、两栏 400px/814px、设计字体栈、主按钮深青、控制台深色底——浅色设计系统全部生效。深色令牌集正确（accent #3fa796 等），响应式 979px 与 reduced-motion 规则均在，报告渲染管线模块级实测正确。
  - **第二项缺陷（深色模式过渡卡滞）**：干净单次切换深色后，带 `transition` 且依赖 `var()` 的既有元素卡在浅色值——主按钮背景仍 #11685f（应 #3fa796）、次按钮边框仍 #d8dfe5（应 #2c353b），而 body 背景（无过渡）正常变深；新建同类探针按钮（无过渡历史）则正确。根因：主题属性切换改变自定义属性时，Chromium/WebView2 对"依赖 var() 且带 transition"的属性过渡插值卡滞。实测修复法：切换瞬间临时全局禁用过渡并强制重排后，主按钮 #3fa796、边框 #2c353b 均正确。
  - 修复范围（剩余工作，仅两处）：① style.css 增加 `:root.theme-switching *,::before,::after{transition:none!important}`；② main.ts `applyTheme` 在改 `dataset.theme` 前加 `theme-switching` 类、改后 `void root.offsetWidth` 强制重排、再移除该类。其余不动。修复后深色下既有按钮背景/边框须等于深色令牌值。

- [2026-12-29] 复验：**通过（Accepted）**。两处缺陷修复后组长独立复跑：`npm run build` ✓（17 模块，CSS 20.12 kB / JS 130.05 kB，dist/index.html 含 `rel="stylesheet"` link）；`cargo test` 16 passed ✓；`cargo fmt --check` ✓；dist 无 mock 残留 ✓；`import './style.css'` 位于 main.ts:1 ✓；theme-switching 抑制规则（style.css）与 applyTheme 四步（main.ts）均在 ✓。浏览器计算样式实测：浅色 styleSheets=1、--accent=#11685f、#app grid 56px/639px、两栏 400px/814px、设计字体栈、主按钮深青、控制台深色底全部生效；深色切换后主按钮 rgb(63,167,150)=#3fa796、次按钮边框 rgb(44,53,59)=#2c353b、body 深色底，切回浅色恢复 #11685f；报告渲染管线（DOMPurify 净化/徽章/风险提取）模块级正确，控制台 0 error/warn。`git status` 仅 desktop/ 与 docs/（design.md、tasks/README、ADR-0007、本卡）预期改动。未验证项：像素截图与指针交互需内置浏览器面板可见（当前关闭，NATIVE_BROWSER_VIEWPORT_UNAVAILABLE）；真实 Tauri 窗口交互由用户运行 `npm run tauri dev` 最终确认。提交：本次 `feat(desktop)` commit。
