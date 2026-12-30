# TASK-056: 桌面 max_tokens 设置项与帮助信息

- 状态：Accepted
- 依赖：TASK-052（设置选项卡）、TASK-055（参数契约与实测数值）
- 派发对象：`-bqiao` 子代理（桌面壳）

## 背景

ADR-0019 §2：主模型配置选项卡加「max_tokens（最大token输出量）」textbox + 旁边帮助信息（经典值/最大值/推理额度说明）。数值以 TASK-055 实测事实表为据。

必读：AGENTS.md → RULES.md → docs/adr/0019-max-tokens-setting-help.md → scratch/TASK-055-delivery.md（实测数值）→ docs/tasks/TASK-052-delivery.md（选项卡结构）→ desktop/src-tauri/src/settings.rs、cli.rs → desktop/src/main.ts、types.ts、mock.ts、index.html。

## 范围

1. **Rust**：Settings 增 `max_tokens: String`（默认 ""，serde(default) 迁移、validate 校验空或正整数）；session_env 经 push_non_empty 注入 `PAPER_REVIEW_LLM_MAX_TOKENS`；cargo 单测（迁移/校验/注入）。
2. **前端**：主模型配置选项卡内 textbox，标签「max_tokens（最大token输出量）」；**旁边**帮助信息（hint 文本或 ⓘ 悬浮），**按 055 实测口径**（ADR-0019 授权数值以实测为准）：
   - 经典值 4096–8192 为经验参考（非本端点实测）；推理模型思考 token 计入本额度（协议事实）；
   - 本端点（DeepSeek-V4.1-Flash-1214 @ Paratera）实测上限 **393216**；超过后服务端返回 HTTP 200、响应体 `null`（无报错文本），客户端报「LLM 响应不是 JSON 对象」；
   - 留空 = 不传、跟随服务端默认（实测仅知下界 ≥1735，精确默认未测定，**不得写具体默认值**）；
   - **不得断言「默认 4K 导致截断」**：055 实测 salvage 主因是结构不符而非长度截断，与 max_tokens 大小无必然关系。
   字段错误提示；保存持久化；mock 桥同步字段。
3. **文案对齐（组长验收 052 时补充）**：文件模式导出提示「仅导出 report.md 到指定目录；report.json / llm_raw.txt 只留底不导出。」改为「仅导出审查报告到指定目录；report.json / llm_raw.txt 只留底不导出。」（导出副本并非 report.md 命名，与 ADR-0018 §2 同理）。
4. **分割线（用户约定 2026-12-30，硬验收项）**：四个选项卡内不同设置组之间加全宽分割线（hr 样式，等同 markdown ---- 渲染效果；如通用卡的证书条/缓存与存储/报告留底目录之间，主模型卡的服务连接/已添加之间，OCR 卡的模式/主备凭据/高级之间，高级卡的视觉/取证之间）。样式与现有分隔色一致，不引入新依赖。
4. **门禁与走查**：cargo test（基线 63 只增）、npm run build ✓；CDP 走查：输入/清空/非法值校验、保存后重开保留、帮助信息可见且数值与 055 一致；既有设置功能零回归。
4. **文档**：design.md §10 同步。

## 验收标准

- 门禁全绿；走查证据存 scratch/；git status 仅 desktop/ 与 docs/design.md。

## 禁区

- 不改 CLI 业务逻辑（055 已实现）；不引入依赖；不 commit/push；不提问；帮助信息数值不得臆造（必须引 055 实测）。

## 交付报告格式

scratch/TASK-056-delivery.md：改动清单、门禁结果、走查实测、帮助信息最终文案、假设与待决。回复 ≤150 字。

## 验收记录

- [2026-12-30] 验收：通过。组长独立复跑：cargo test 69 passed（基线 63，+6）、npm run build ✓；**内置浏览器目检**主模型卡：输出额度节、max_tokens（最大token输出量）标签与 textbox、四段帮助信息数值与 055 实测一致（393216/HTTP 200 null/≥1735/经验参考标注/结构根因）、服务连接/输出额度/已添加间全宽分割线可见。交付 CDP 证据：非法值校验与跨卡切回聚焦、合法/边界保存重开、四卡分割线宽度等于面板宽、导出文案对齐、旧脚本回归、控制台零异常。备注：max_tokens 不在证书锁定范围（证书不含该字段）为合理默认；cargo fmt 4 处历史遗留 diff 不属本卡。提交：522bf5a
