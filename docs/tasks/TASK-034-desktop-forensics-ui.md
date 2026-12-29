# TASK-034: 桌面壳取证 UI（启用开关 + 视觉端点配置 + 教程/证据说明）

- 状态：Accepted
- 依赖：TASK-033（VLM 通道已验收）、TASK-041（设置节先例）；ADR-0011 §7（env 注入键）
- 设计依据：`docs/adr/0011-seed-replay-forensics.md` §1§6§7（权威）；ADR-0008/0018/041 设置模式先例
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

桌面壳支持可选数值取证配置与说明：设置模态新增「数值取证（可选）」节——**启用开关（默认关）** + 视觉端点可选字段（base_url/model，留空回退主 LLM）；Rust 设置模型/迁移/注入既有 env 键（`PAPER_REVIEW_FORENSICS_ENABLED`、`PAPER_REVIEW_FORENSICS_VISION_BASE_URL/MODEL`，027 已定义）；教程补取证说明（默认关闭、A/B/C 分级含义、措辞纪律「精确吻合/巧合概率」不写造假、复现包位置 reports/<paper-id>/forensics/、视觉端点留空回退主 LLM、seed/time/max_pages 为 CLI/config 高级项）。

## 范围界定（组长定）

- **UI 只做有 env 键的字段**：enabled + vision base_url/model。seed_budget/time_budget_s/max_pages **不做 UI**（无 env 键；教程注明 CLI `config set forensics.*` 高级配置），不改 Python env_overrides。
- **证据展示不新增报告管道**：取证 issue 经既有 schema 渲染（category=rng_seed_replay、evidence_grade 徽章已有）；复现包位置以教程文案说明，不在报告面板新增控件。
- 主页不新增常驻控件；门控/提示卡/进度带/关于/视觉节（029/032/037/041）零回归。

## 禁区

不改 Python CLI/forensics 模块；不改 render/主审查语义；不引入网络/外链；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；Google TS Style + Rust 既有风格；密钥零经手（视觉端点字段不含密钥——密钥走凭据管理器）。

## 现状定位（先读）

settings.rs/cli.rs（041 视觉节迁移/注入先例）、index.html 设置模态、main.ts 设置读写/mock.ts/types.ts、env_overrides.py 键名核对、教程面板结构。

## 验证（同步跑完返回真实数字）

1. cargo test（基线 44+新增：迁移默认关/注入键名一致性/旧 settings 兼容）+ cargo fmt --check ✓。
2. npm run build ✓（tsc strict）。
3. 浏览器（dev 勿杀；CDP 或 DOM 级）：取证节默认关、开启+填端点保存重开回填、关闭态注入断言（cargo）；门控/提示卡 128px/视觉节/关于不回归。
4. 教程文案核对：默认关/分级/措辞/复现包路径/回退/高级项六要素。

## 验收标准（组长复核）

cargo/build ✓；默认关+迁移+注入正确；教程六要素；零回归；git 仅 desktop/；组长独立复跑与目检。

## 交付报告（≤300 字）

完成事项、文件清单、命令真实数字、目检结果、假设与待决、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：cargo fmt ✓、cargo test **48 passed**（44+4，含注入键名一致性/关闭态注入 false 断言）✓、npm run build ✓（340ms）；git 仅 desktop 6 文件 ✓。**组长内置浏览器独立抽查**：设置「数值取证」节在位、forensics-enabled-input 默认 **unchecked**、vision base_url/model 默认空 ✓；教程 **4 tab**（LLM/PaddleOCR/MinerU/数值取证说明）、取证面板含「复现包」「巧合概率」✓；提示卡 128px 不回归 ✓。子代理 CDP 实测采信：开启+填端点保存重开回填一致、取消清空恢复默认关、主页无取证常驻节点、视觉节开/150 不变、外部请求 0/控制台 0。**采信假设**：取证字段不随证书锁定（证书载荷不含取证配置，与 LLM/OCR 锁定区分）；enabled 恒注入 true/false。**未做**：证书取证字段扩展（ADR 可选）、真实 Tauri 联调（cargo+mock 覆盖，042 重装时一并验）。提交：<hash 待回填>。