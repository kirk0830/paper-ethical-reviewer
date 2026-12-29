# ADR-0007: 桌面壳界面重设计（Quiet workspace 视觉基线、报告渲染与深色模式）

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0006（本 ADR 仅取代其 §6「界面」的视觉与布局部分，后端契约 §1–5、§7 不变）；`docs/design.md` §10；TASK-013

## 背景

- TASK-012 交付的桌面壳功能完整，但界面仅为按钮与输入框自上而下堆叠，无设计系统、无视觉层次，用户反馈"页面好丑，似乎完全没有设计"，要求按前端设计方式重做，达到可对外发布的质量。
- 产品主任务是"操作、监控、管理"：选择论文路径 → 运行审查 → 监控进度 → 阅读报告 → 管理设置。按前端设计方法指引，此类产品适用 **Quiet workspace** 视觉基线（安静、有序、克制强调色的工作台）；报告阅读区借用 **Paper editorial** 的长文排版规则（舒适行宽、清晰标题层级），但配色仍跟随工作台基线，不引入暖色编辑风主题。
- 约束不变：vanilla TypeScript + Vite（不引入 React/Vue，ADR-0006）；无外部 CDN / 外链字体 / 运行时网络请求；Rust 后端与 CLI 契约不改；Google TypeScript Style Guide。

## 决策

1. **视觉基线与令牌**：浅色优先的 Quiet workspace 配色，全部颜色/圆角/间距/阴影以 CSS 自定义属性（design tokens）定义于 `:root`，深色主题经 `:root[data-theme="dark"]` 覆盖同一组令牌实现。基线值：
   - 浅色：canvas `#F5F7F8`、surface `#FFFFFF`、tint `#E7F3F1`；text `#202A32`、secondary `#546371`、separator `#D8DFE5`；accent `#11685F`（深青）、on-accent `#FFFFFF`。
   - 深色：canvas `#14181B`、surface `#1C2226`、tint `#17322E`；text `#E6EAED`、secondary `#9AA7B0`、separator `#2C353B`；accent `#3FA796`、on-accent `#0E1A18`。
   - 语义色（danger/warning/success/info）各配前景与浅底色，深浅两套；严重度徽章 critical/major/minor 与风险等级 high/medium/low/none 复用同一组语义色，且始终"颜色 + 文字标签"成对出现。
   - 圆角：控件 6px、面板 8px、模态 12px；阴影仅用于浮层（模态、toast）；间距刻度 4/8/12/16/24/32px。
   - 字体：系统无衬线栈 `"Segoe UI","Microsoft YaHei","PingFang SC",system-ui,sans-serif`；正文 14px，元信息 12px，面板标题 14px semibold；数值用 tabular-nums。日志控制台固定深色底（`#101820`）+ 等宽字体，不随主题变浅。
2. **布局**：单窗口应用壳。
   - 顶栏（56px）：左侧品牌标识（内联 SVG）+ 产品名；右侧深色/浅色切换图标按钮 + 「设置」按钮。
   - 主区两栏网格：左栏（340–400px）为运行控制——「论文输入」卡片（路径输入 + 选择 PDF/文件夹 + 分组规则提示）与操作按钮（主按钮「开始审查」、次按钮「仅解析文本」、危险描边「取消」），其下「运行状态」卡片（状态徽章 + 三步进度条：文本抽取 → 模型审查 → 报告生成 + 明细键值行 + 运行时不定进度条）。右栏（自适应）为标签页面板：「审查报告」（默认）与「运行日志」，报告写入后自动切到报告页。
   - 窗口宽 < 980px 时退化为单列堆叠，主操作保持可达。窗口尺寸沿用 tauri.conf.json（1100×760，最小 900×640），不改。
3. **报告渲染**：不再用 `<pre>` 展示原始 Markdown。引入 `marked`（GFM）+ `DOMPurify`（npm 依赖，非 CDN）：`marked.parse → DOMPurify.sanitize → innerHTML`，严禁未净化内容直接 innerHTML。阅读列 max-width 72ch 居中，编辑式标题层级与 1.75 行高；渲染后对 h3 中 `[critical]/[major]/[minor]` 前缀做确定性徽章化，对结论区 `risk_level` 做正则提取生成风险徽章（提取失败则不显示，优雅降级）。
4. **组件与状态**：按钮（primary/secondary/ghost/danger，含 hover/active/disabled/focus-visible/loading）；输入控件 36px 高、聚焦环；状态徽章（就绪/运行中/已完成/失败/已取消）；步骤条（pending/active/done/error/skip）；toast（保存成功/错误/复制成功，3s 自动消失，role=status）；设置模态分三节（服务连接/模型/推理深度），API Key 密码框带显示/隐藏切换，模型列表可增删，effort 为真实 checkbox 的芯片化样式，本次档位下拉与勾选联动；模态支持 Esc/遮罩关闭、焦点进入与归还、Tab 循环。日志控制台按前缀着色、上限 5000 行、智能吸底（用户上滚时不强制拉回，提供「回到底部」浮钮）。空状态：报告页与日志页各有图标 + 文案 + 下一步提示。
5. **深色模式**：顶栏切换，`localStorage` 持久化（键 `per-theme`），无存储偏好时跟随 `prefers-color-scheme`；尊重 `prefers-reduced-motion`（关闭脉冲/过渡动画）。
6. **开发态浏览器预览桥（dev-only mock）**：新增 `src/bridge.ts` 统一封装 invoke/listen/openDialog；当 `import.meta.env.DEV` 且 window 无 `__TAURI_INTERNALS__` 时经**动态 import** 加载 `src/mock.ts`（内存设置、模拟事件序列、示例报告 Markdown、模拟对话框），使纯浏览器（Vite dev server）即可完整预览与视觉验收；生产构建经 tree-shaking 不包含 mock 内容（验收时 grep dist 确认）。此桥不改变任何 Tauri 命令契约。
7. **可访问性**：全部交互元素键盘可达、focus-visible 可见；图标按钮有 aria-label；模态 role=dialog aria-modal；标签页 role=tablist/tab/tabpanel + 方向键切换；状态区 role=status、错误区 role=alert；颜色不单独承载语义（徽章均带文字）。
8. **图标**：内联 SVG（stroke 1.5–1.75，16–20px），集中于 `src/icons.ts`，不引入图标字体或外部资源。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 维持现状仅微调配色 | 无布局层次与组件状态，达不到"可对外发布"要求 |
| 整站暖色编辑风（Paper editorial 配色） | 主任务是操作/监控而非长文浏览，暖色纸张感削弱工作台的可读密度与状态辨识 |
| 引入 React/Vue + 组件库 | ADR-0006 已定 vanilla TS；界面规模不需要框架，依赖最小化 |
| 报告继续 `<pre>` 原文 | 长报告可读性差，无标题层级/徽章/表格样式，是"丑"的主要来源之一 |
| 外部 CDN 字体/图标/markdown 库 | 违反离线约束（无运行时网络请求） |
| 不做 dev mock，仅靠 Tauri 窗口目视 | 组长无法在浏览器中独立做视觉验收；dev-only 桥成本低且生产无残留 |

## 后果

- 新增 npm 依赖 `marked`、`dompurify`（均自带 TS 类型；若缺则补 `@types/dompurify`）。
- `main.ts` 重构为经 bridge 调用 Tauri API；`index.html`/`style.css` 重写；新增 `bridge.ts`、`mock.ts`、`markdown.ts`、`icons.ts`（可按需再拆 ui 辅助模块）。
- Rust 后端、CLI、tauri.conf.json、capabilities 均不改；`cargo test` 应保持 16 passed。
- 视觉验收由组长经 Vite dev server + 内置浏览器按 visual-review 清单执行（层次/构图/一致性/可用性/深浅两态/窄宽两态）；Tauri 真实窗口交互仍由用户最终确认。
- 打包分发（PyInstaller sidecar + NSIS）仍留待后续任务，不受本 ADR 影响。
