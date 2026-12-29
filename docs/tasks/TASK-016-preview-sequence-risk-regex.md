# TASK-016: 修复 dev 预览事件乱序与风险徽章正则健壮性

- 状态：Accepted
- 依赖：TASK-015
- 设计依据：ADR-0007（dev 预览桥）、ADR-0008；组长交互验收发现
- 工作目录：`E:\paper-ethical-reviewer`

## 背景（组长浏览器交互验收实测发现，两处小缺陷）

1. **mock 事件乱序**：`desktop/src/mock.ts` 的 `runReviewSequence`/`runExtractSequence` 用 `for (const [delay, action] of steps) later(delay, action)`，`later` 为 `setTimeout(delay)` **绝对延时**，导致各事件几乎同时/乱序触发（run_finished 先于 extract/llm），预览中运行状态与步骤条跳变、不能代表真实 CLI 的顺序事件流。真实 CLI 经 stdout 顺序发事件，不受影响；仅 dev 预览失真。
2. **风险徽章正则不兼容 Markdown 加粗**：`desktop/src/markdown.ts` `extractRisk` 正则 `/risk_level[）)]*\s*[：:]\s*(...)/i` 无法匹配 mock 示例的 `**风险等级（risk_level）**：medium`（`）` 与 `：` 之间有 `**`），预览风险徽章不显示。真实 CLI report.md 为无加粗的 `- 风险等级（risk_level）：low（低）`，当前可匹配；需兼容两种。

## 修复（仅两处，其余不动）

1. `mock.ts`：把序列延时改为**累计**调度（维护一个递增 offset，`later(offset += delay, action)` 或等价），保证事件按 run_started→paper_started→extract_started→extract_finished→llm_started→llm_finished→report_written→paper_finished→run_finished→run-exit 顺序触发；extract 序列同理。保持各步延时量级（300–800ms）与取消逻辑（clearTimers/cancelled）不变。
2. `markdown.ts`：`extractRisk` 正则容忍 `）`/`)` 与 `：`/`:` 之间的可选 Markdown 强调符与空白，例如 `/risk_level[）)]*\**\s*[：:]\s*(high|medium|low|none)/i`；确保真实无加粗格式与 mock 加粗格式均能提取。

## 禁区

不改其它文件/逻辑；不改 src-tauri、Python、docs（本卡由组长维护）、RULES/AGENTS；不引入依赖；不 git commit/push；禁止提问；临时文件只放 scratch/；不写真实密钥。

## 工具链

export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"

## 验证（同步跑完）

1. `cd desktop && npm run build` 通过。
2. `npm run dev` 起 Vite（1420），curl 200；说明预览事件顺序与风险徽章待组长浏览器复核。
3. grep dist 无 mock 残留。

## 交付报告（≤150 字）

两处改动确认、npm build 结果、有无其它改动（应无）。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑 `npm run build` ✓、dist 无 mock 残留 ✓、`git status` 仅 mock.ts/markdown.ts + docs（组长维护）。审阅：mock 两序列改累计 offset 调度（`offset += delay; later(offset, action)`），取消逻辑不变；`extractRisk` 正则 `/risk_level[）)]*\**\s*[：:]\s*(high|medium|low|none)/i`。浏览器实测：运行中 @1.6s 黄灯「运行中」+ 步骤 extract:done / llm:active / report:pending（顺序正确，不再乱序）；完成 @4.6s 绿灯「已完成」+ 三步全 done + 风险徽章「风险：中」正常显示（加粗格式兼容）+ major/major/minor 徽章；深色态截图正常。提交：本次 `fix` commit。
