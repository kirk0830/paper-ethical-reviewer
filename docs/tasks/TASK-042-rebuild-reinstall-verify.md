# TASK-042: 重建安装包并重装验证（带 037/040/040-fix/041 全部修复）

- 状态：Pending（待 TASK-041 验收后派发）
- 依赖：TASK-037/040/040-fix/041（门控放宽 + 多模态 + 伪影修复 + 桌面视觉设置）
- 设计依据：ADR-0014 §2（构建）、ADR-0015（多模态）、ADR-0012 修订（门控）；docs/guide/credentials-and-gating.md
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

用户桌面安装版仍是 035 时期构建（22:21，早于 037 门控修复），现旧严格门控误报「未配置」。重建 NSIS（含全部最新修复与多模态）→ 静默升级安装 → 真实窗口核验：黄灯回退态按钮可点、视觉设置节在位、真实审查（含视觉）跑通。

## 步骤（概要，派发前细化）

1. `scripts/build-desktop.ps1` 重建（先 `-PrecheckOnly` 确认 dev server 占用处理；NSIS 工具已缓存）。
2. 静默升级安装 `/S`（覆盖旧版；用户已授权装机）；核验 exe 时间戳更新、sidecar 同目录。
3. CDP（WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222）核验：设置「视觉审查」节（默认开/150）、门控黄灯回退态（settings url/key 空+有模型）按钮 enabled、关于页、提示卡 128px 不回归。
4. 真实审查一次（视觉开，论文用 0111138v1 或 scratch PDF；密钥零经手）：报告生成、limitations 无「仅部分页面」伪影（040-fix 生效）、run_meta.vision 批次。
5. 窗口保留供用户目检；报告验证矩阵。

## 禁区

不改业务代码（发现 bug 只报告）；不 git commit/push；禁止提问；密钥零落地；临时脚本 scratch/。

## 备注

占位卡，派发前补全验证数字要求与验收标准。