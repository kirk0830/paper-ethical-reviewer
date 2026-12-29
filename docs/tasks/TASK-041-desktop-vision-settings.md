# TASK-041: 桌面壳视觉审查设置（开关/DPI + 注入 + 教程文案）

- 状态：Accepted
- 依赖：TASK-040/040-fix（多模态 CLI 侧完整）；ADR-0008/0018 设置模式先例
- 设计依据：`docs/adr/0015-multimodal-main-review.md` §3（权威）；ADR-0012 修订（门控）/0013（提示卡）成果不得回归
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

桌面壳支持视觉审查配置：设置模态新增「视觉审查」节（启用开关默认开、DPI 档位 100/150/200 默认 150），Rust 设置模型/迁移/注入 `PAPER_REVIEW_VISION_ENABLED/DPI`，教程文案补视觉说明与回退行为。单请求图像上限不做 UI（CLI/配置高级项，env 暂无该键不改 env_overrides）。

## 禁区

不改 Python CLI（040-fix 刚定稿）；不改工作进度带/提示卡/门控/关于模态/三级联动逻辑（029/032/037 成果）；不引入网络/外链；不改 docs/（组长维护）；不 git commit/push；禁止提问；临时脚本 scratch/；Google TS Style + Rust 既有风格；密钥零经手。

## 现状定位（先读）

- `desktop/src-tauri/src/settings.rs`（或等价）：DPAPI 设置模型/迁移先例（按模型设置 014、OCR 018）；`cli.rs` 注入先例（push_non_empty、PAPER_REVIEW_OCR_*）。
- `desktop/index.html` 设置模态：OCR 节/证书节结构；`main.ts` 设置读写/applySettingsToModal；`style.css` 节样式。
- env 键名以 `src/paper_ethical_reviewer/env_overrides.py` 实际为准（PAPER_REVIEW_VISION_ENABLED/DPI）。

## 改动清单

1. **Rust**：设置结构增 vision_enabled（默认 true）/vision_dpi（默认 150，校验 100/150/200）；旧 settings.dat 迁移补默认（沿用既有迁移模式）；运行注入 push_non_empty 两键；cargo 单测（迁移/注入/默认）。
2. **前端**：设置模态新增「视觉审查」节（开关 + DPI 下拉，样式沿用既有节）；保存/读取/回填联动；教程面板补一段：视觉审查默认开启、渲染全页@150DPI、端点拒图自动回退纯文本并记 limitations、成本提示（token 增幅）；主页不新增常驻控件（门控/提示卡不动）。
3. **状态栏/提示**：vision 回退发生时 CLI limitations 已含原因，报告渲染可见即可，不新增前端特判。

## 验证（同步跑完返回真实数字）

1. `cargo test`（基线 40+新增）+ `cargo fmt --check` ✓。
2. `cd desktop && npm run build` ✓（tsc strict）。
3. 浏览器（dev localhost:1420 勿杀；node-repl 不可用则 headless CDP）：设置节开关/DPI 默认值、修改保存重开回填、旧设置迁移（构造无 vision 字段的 settings 态）；门控/提示卡 128px/关于模态/进度带不回归。
4. 注入验证：cargo 单测断言 env 键值；如便利可 dry-run 打印注入键名（**不打印密钥值**）。

## 验收标准（组长复核）

cargo/build ✓；设置节功能与迁移正确；注入键名与 env_overrides 一致；教程文案准确（默认开/回退/成本）；029/032/037 零回归；git 仅 desktop/（src-tauri + 前端）；组长独立复跑测试与浏览器目检。

## 交付报告（≤300 字）

完成事项、文件清单、命令真实数字、迁移/注入/目检结果、假设与待决、未做项。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长独立复跑：cargo fmt ✓、cargo test **44 passed**（40+4，含 env 键名/_VISION_DPIS 一致性断言）✓、npm run build ✓（320ms）；git 仅 6 文件（settings.rs/cli.rs/index.html/main.ts/mock.ts/types.ts）✓。**组长内置浏览器独立抽查**（dev localhost:1420）：设置模态「视觉审查」节在位、vision-enabled-input 默认 checked=true、vision-dpi-select 默认 150 ✓；提示卡 128px、关于按钮在位不回归 ✓。子代理 CDP 实测采信：改关/200 保存重开回填正确、恢复开/150 正确、门控黄灯/进度带/关于模态零回归、外部请求 0/控制台错误 0。**采信假设**：开关沿用 .chip-check 样式未改 CSS；enabled 恒注入 true/false、DPI 注入数字字符串（push_non_empty 非空即注入，env_overrides 解析）。**未做**：图像上限 UI（卡排除）。提交：<hash 待回填>。