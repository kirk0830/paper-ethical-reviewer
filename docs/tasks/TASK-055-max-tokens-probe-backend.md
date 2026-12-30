# TASK-055: 截断排查实测与 max_tokens 参数化（后端）

- 状态：Pending
- 依赖：ADR-0019、TASK-045（恢复链契约）
- 派发对象：`-bqiao` 子代理（后端；与 TASK-052 并行，范围不重叠）

## 背景

ADR-0019 背景所述截断机制待实测证实并参数化。本卡只做 CLI/配置/测试/文档，不动 desktop/（052 正在改）。

必读：AGENTS.md → RULES.md → docs/adr/0019-max-tokens-setting-help.md → docs/adr/0016-long-paper-stability-partial-json-progress-cache.md → src/paper_ethical_reviewer/llm/client.py 与 llm/review.py、config.py、env_overrides.py、cli.py。

## 范围

1. **实测排查**（证书注入 `--cert dist/handoff/paper-ethical-reviewer.cert`，零系统环境变量，样本用 tests/fixtures/batch 的 scratch 副本，**--no-cache** 防检查点复用）：
   - effort=high 下同一短样本分别以 max_tokens 未设置/6000/16000/32000 运行（经临时手段注入参数，如 env PAPER_REVIEW_LLM_MAX_TOKENS 若已实现，否则先实现再测）；记录每次 finish_reason、usage（completion/reasoning token）、是否 salvaged；
   - 探测端点输出上限：超大 max_tokens（如 1000000）请求的报错文本；
   - 事实表（含「服务端默认额度推断」）写入交付报告，供 056 帮助信息引用。密钥不得入报告。
2. **参数化**：`[llm] max_tokens` 可选正整数（config.py 校验）；CLI `--max-tokens`；env `PAPER_REVIEW_LLM_MAX_TOKENS`（env_overrides.py）；优先级 CLI > env > 配置；ReviewEngine 首次调用显式携带设置值，未设置不传；恢复链重发预算不变（ADR-0016）。
3. **测试**：单元（payload 携带/省略、配置校验、env 优先级、CLI 转发）；集成（fake LLM 断言请求体 max_tokens；设置后恢复链行为不回归）。
4. **文档**：design.md §5/§8 同步参数与优先级。

## 验收标准

- ruff check/format ✓；pytest 全绿（基线 830 只增不减）；实测事实表齐全；git status 仅 src/tests/docs 范围。

## 禁区

- 不动 desktop/；不改恢复链顺序与预算；不 commit/push；不提问；真实调用仅限短样本探测（已授权）；密钥不入文件/日志。

## 交付报告格式

scratch/TASK-055-delivery.md：实测事实表（各预算档 finish_reason/usage/salvaged + 端点上限报错原文）、改动清单、测试结果、假设与待决。回复 ≤150 字。
