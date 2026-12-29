# ADR-0013: 工作进度带紧凑化（标题与步骤同行）+ 运行指标移入提示卡固定高度滚动

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0010（§3 工作进度带）、ADR-0012（§1 提示卡）被本 ADR 修订；TASK-029
- 用户确认（2026-12-29）：运行指标表（当前论文/抽取文件/后端/缓存命中…）移入「提示」卡；提示卡正文固定高度、不足留空、超高滚动（防板块抖动）；工作进度带只留进度，标题与步骤图同行。

## 背景

- 工作进度带内嵌运行指标 dl（10 行），使其臃肿、职责不清；指标随运行增减导致板块高度变化、视觉抖动。
- 工作进度标题单独一行，左侧空荡。

## 决策

### 1. 工作进度带紧凑化（修订 ADR-0010 §3）

- `.progress-band` 改横向 flex：标题「工作进度」（左，固定宽）+ 地铁步骤图（右，flex:1 填充），**同一行**、垂直居中。
- 移除带内运行指标 dl `#details`（移入提示卡）与独立 indeterminate 进度条 `#run-progress`（步骤 active 脉冲已指示运行）；同步清理 main.ts 的 runProgress 引用与 setRunning 对应行。
- 工作进度带职责仅剩进度显示（步骤图）。

### 2. 运行指标移入提示卡 + 固定高度滚动（修订 ADR-0012 §1）

- `#details`（dl）移入提示卡正文 `.tips-body`，与 `#status-line` 并列。
- `.tips-body` **固定高度** + `overflow-y:auto`：内容不足留空、超高出滚动条，**不随内容膨胀**，消除板块抖动。
- **高度细化（用户 2026-12-29 二次反馈，TASK-029-fix）**：15rem/240px 过高，把整个左列撑出滚动条。提示卡正文固定高度应**矮化**（目标约 8rem/128px，以常规窗口高度下左列不出现滚动条为准，实测微调）；**左列自身的固定高度+滚动条机制保留**（用户认可）。即两层滚动：提示卡正文内部滚动为主，左列滚动兜底。
- 占位 `#tips-placeholder` 显隐逻辑扩展：status-line 与 details **均空**时显示占位；任一有内容则隐藏占位（新增 updateTipsPlaceholder 助手，setStatusLine/renderDetails 调用）。
- 提示卡标题「提示」不变；details 样式（.details/.detail）沿用。

### 3. 不变项

- 步骤状态机、状态灯判定、按钮门控（ADR-0012）、三级联动、报告渲染、深色、设置证书教程不变。
- renderDetails/setStep 逻辑不变（仅元素父节点与占位联动变化）。

## 备选方案

| 方案 | 未采用的原因 |
|---|---|
| 指标留在工作进度带 | 用户指出臃肿、职责不清、高度抖动 |
| 提示卡高度自适应 | 内容增减致板块抖动，用户明确要固定高度+滚动 |
| 标题独占一行 | 左侧空荡，用户要求标题与步骤同行 |
| 保留 indeterminate 进度条 | 与步骤脉冲重复，一行紧凑优先 |

## 后果

- 仅前端：index.html（progress-band 横向、details 移入 tips-body、移除 run-progress）、main.ts（runProgress 清理、updateTipsPlaceholder、setRunning）、style.css（progress-band flex 同行、tips-body 固定高度滚动）。
- 不改 Rust/Python/状态机/门控。
- 与 TASK-028 同改 index.html，须串行（028 落地后派发）。