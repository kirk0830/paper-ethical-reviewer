# 凭证与门控机制（两层独立）

用户常问：「环境变量明明有，为什么 installed 版还报未配置、按钮不可点？」本文说清整套机制。

## 第 1 层：UI 门控（按钮交互性）

前端只读 Rust 设置（`%APPDATA%\paper-ethical-reviewer\settings.dat`，DPAPI 加密），**不探测环境变量/凭据管理器**。

- **037 之前（旧严格门控）**：`base_url + api_key + ≥1 模型` 三者全非空才启用「开始审查」。设置缺 url/key 即红灯禁用，即使运行时凭据回退可用——此为 035 装机实测 bug 1。
- **037 起（ADR-0012 修订）**：有 ≥1 模型即可启用；url/key 空 → 黄灯「Base URL/API Key 未填：将回退系统凭据/环境变量」。真正的凭据可用性在运行时由 CLI 判定，失败落「提示」卡。

**安装版滞后**：installed exe 是构建时快照。035 装机（22:21）早于 037 提交（22:34），故旧安装版仍现严格门控；重建重装后消失（TASK-042）。

## 第 2 层：运行时凭证解析（CLI 优先级链）

从高到低（`credentials.py` / `pipeline.py` / `env_overrides.py`）：

1. **CLI 命令行参数**（最高）。
2. **`PAPER_REVIEW_LLM_*` 会话环境变量**：桌面壳从 settings.dat 经 `push_non_empty` 注入（只注入非空字段）。**用户手动输入与证书导入都写入同一 settings.dat**，属同一层（后写覆盖）——即「用户输入 ≈ 证书 > 环境变量」。
3. **CLI config.toml + Windows 凭据管理器**（`paper-review config set / set-key` 写入）。
4. **服务商环境变量**（最低）：base_url → `PARATERA_MAAS_URL`；密钥 → `OPENAI_API_KEY` → `PARATERA_QIAO_API`；OCR → `PADDLE_OCR_*` / `MINERU_API_KEY`。

本机实例：settings url/key 空 → 第 2 层不注入 → 落第 4 层 Paratera 环境变量 → 审查跑通（037/040 真实链路实证）。

## 排查清单

- 按钮禁用但环境变量在 → 先看安装版是否早于 037（比对 exe 时间戳与提交时间）；dev 预览（localhost:1420）跑的是最新代码。
- 设置页有模型但红灯 → 旧门控；升级后应为黄灯回退提示。
- 运行报凭证错误 → 按第 2 层链逐层查：settings 注入值 → config.toml/凭据管理器 → 服务商环境变量（Windows 用户级变量 Git Bash 不可见，须 PowerShell `[Environment]::GetEnvironmentVariable(name,'User')` 核实）。