# TASK-054: 使用向导按钮与三选项卡图文模态

- 状态：Accepted
- 依赖：TASK-052（顶栏/设置新 UI）、TASK-053（截图素材与 manifest）
- 派发对象：`-bqiao` 子代理（桌面前端）

## 背景

ADR-0018 §3：顶栏加「使用向导」按钮，模态三横向选项卡图文并茂教程。截图素材已由 TASK-053 采集（scratch/task053/shots/ + manifest.json）。

必读：AGENTS.md → RULES.md → docs/adr/0018-settings-tabs-usage-guide-wording.md → docs/adr/0017-report-retention-export-batch-display.md（教程内容依据）→ scratch/TASK-053-delivery.md 与 manifest → desktop/index.html（topbar/关于模态范本）→ desktop/src/main.ts、style.css。

## 范围

1. **顶栏**：按钮顺序 [夜晚模式] [使用向导] [关于] [设置]；使用向导按钮风格与关于/设置一致。
2. **向导模态**：三横向选项卡「简单模式（仅正文PDF）」「经典模式（正文PDF+SI）」「高级模式（批量审查）」；内容区固定高度独立滚动（TASK-029/050-fix 教训）；每卡教程含：输入结构要求（平铺/子文件夹规则）、操作步骤（选路径→导出选项→开始→看报告）、导出与留底行为说明；高级模式含批量表格用法与混合结构报错警示（用 053 截图⑥）。
3. **图片资源**：从 053 素材挑选（每卡 3-5 张；053 为组长内置浏览器代截的 dev 预览演示数据截图），复制到 desktop/src/assets/guide/ 经 Vite import 入库（PNG 自造样本截图，.gitattributes 已标记 binary）；配简短图注；**教程须注明「截图为演示数据」**；懒加载或合理压缩尺寸控制体积。「导出落盘」用目录清单文本块、「混合结构报错」引 053 提供的实测文案文本块（来源 scratch/task051/smoke/mixed.log）。
4. **文案**：中文、术语先定义（SI=补充材料等）；与 ADR-0017 行为一致，不夸大（导出仅审查报告副本、留底三件套）。
5. **门禁与走查**：npm run build 零错误；CDP 走查：按钮顺序、三卡切换、图片全部加载（无 404/破图）、内容滚动独立、关于/设置/夜晚模式零回归；控制台无异常。
6. **文档**：docs/design.md §10 同步向导条目。

## 验收标准

- build ✓；走查证据存 scratch/；git status 仅 desktop/ 与 docs/design.md；图片资源入库且构建产物含图。

## 禁区

- 不改 Rust/CLI；不引入 npm 依赖；不 commit/push；不提问；不顺手重构无关 UI；截图不得含密钥明文（挑选时复核）。

## 交付报告格式

scratch/TASK-054-delivery.md：改动清单、选用截图清单、build 与走查实测、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复跑 npm run build ✓；内置浏览器结构检查：顶栏顺序[夜晚模式][使用向导][关于][设置]、三横向选项卡、声明条、12 图（4/3/5）、各卡 4 条全宽分割线、高级卡 2 文本块、独立滚动可到底；隐藏面板下 lazy 图不触发属环境特性，eager 验证 12/12 HTTP 200 资源有效；目检子代理证据截图（高级卡顶部）排版/文本块/警示块符合契约。交付 CDP 证据：键盘导航/焦点回归/暗色/关于设置零回归/控制台 0。备注：design.md §10 条目被并行提交 a7ea5e6 顺带入库（归属混记，内容无误）；13/14 设置截图未进向导属范围正确。提交：5884995
