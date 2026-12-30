# TASK-060: 用户可见文案去内部化（max_tokens 帮助信息重写 + 泄露审计）

- 状态：Accepted
- 依赖：TASK-056（帮助信息现状）、TASK-054（向导文本块）
- 派发对象：`-bqiao` 子代理（桌面前端）

## 背景

用户指出 056 的 max_tokens 帮助信息是「垃圾信息+信息泄露」：把端点实测上限 393216、超上限 HTTP 200 响应体 null、客户端报错原文、salvage 结构根因等**内部排障事实**写进了面向外部用户的设置页帮助。组长认错：实测事实只应留在 docs/design.md、ADR、交付报告（已在），UI 只给可操作指引。059 重建已叫停待本卡。

必读：AGENTS.md → RULES.md → 本卡 → desktop/index.html（#max-tokens-hint）→ desktop/src/main.ts（帮助文案若在此）→ 向导文本块（guide-code：导出落盘清单/混合结构报错）。

## 范围

1. **max_tokens 帮助信息重写**（#max-tokens-hint，替换全部现有四段）为简洁用户指引，建议文案（可微调措辞不得加内部事实）：
   「控制模型单次回复的最大 token 数（含推理思考）。留空 = 跟随服务端默认；一般 4096–8192 足够，思考强度高时建议调大（如 16000）；设置过大可能超出模型上限导致请求失败。」
   **禁止出现**：供应商/端点名、模型名、393216、HTTP 200/null、报错原文、salvage/抢救/schema 等内部机制词、≥1735 等实测下界。
2. **用户可见文案泄露审计**：全桌面用户可见字符串（设置/向导/提示/状态行/关于）排查内部信息：
   - 向导「导出落盘」目录清单文本块含 `E:\paper-ethical-reviewer\scratch\task051\…` 内部路径 → 改为示例路径（如 `D:\Downloads\exports\…`、`D:\Downloads\batch\paper-1\…`）并标「示例」；
   - 混合结构报错文本块保留指引正文（用户可操作），去除内部路径后缀（若仍有）；
   - 其余如发现内部路径/机制词/凭据相关字样一并 sanitize；留底说明中 report.md/report.json/llm_raw.txt 为真实留底文件名**保留**。
3. **内部事实归档确认**：确认 393216/HTTP 200 null/默认下界/salvage 根因已在 docs/design.md §5 或 ADR-0019/0021 与交付报告中有载（只确认不重复写）；若 design.md 缺则补一句内部备注。
4. **门禁与走查**：npm run build ✓；CDP/内置浏览器结构检查帮助新文案无禁词、向导文本块无内部路径；既有功能零回归；证据存 scratch/。

## 验收标准

- build ✓；帮助文案与审计结果清单存 scratch/；git status 仅 desktop/ 与 docs/design.md（若补备注）。

## 禁区

- 不改 Rust/CLI/后端；不引入依赖；不 commit/push；不提问；不把内部事实以任何形式写回用户可见文案。

## 交付报告格式

scratch/TASK-060-delivery.md：新帮助文案、审计发现与修改清单、build/走查结果、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复跑 npm run build ✓；内置浏览器独立禁词扫描：#max-tokens-hint 单段可操作指引、设置模态与向导全文禁词（393216/HTTP 200/salvage/抢救/schema/1735/Paratera/DeepSeek/scratch/task051/export-out/batch-run）零命中；直查 guide-code 两块为 D:\Downloads 示例路径、混合结构块标「示例」且指引完整；留底三文件名保留。内部事实归档确认 design.md §5 已载并注明仅内部存档。提交：231941a
