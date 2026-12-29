# ADR-0009: 可移植证书导入/导出、OCR 运行时配置、API 配置教程与去 hardcode

- 状态：Accepted
- 日期：2026-12-29
- 关联：ADR-0006（设置/注入）、ADR-0008（按模型设置/状态栏）；`docs/design.md` §7、§10；`docs/research/ocr-options.md`；TASK-017/018/019
- 用户确认（2026-12-29）：证书用内嵌密钥对称加密（跨机器可解、一键导入）；分发者用 **CLI 子命令**导出证书；OCR 设置暴露**凭据+主备+模式**；导入后 API 输入框**只读锁定**显示「已通过证书进行配置」，但提供「卸载证书」出口回到可编辑手动配置。

## 背景

- 桌面壳目前不支持配置 OCR（MinerU/PaddleOCR）凭据与主备/模式，也不能运行时修改；导师/他人拿到安装包后不知去哪申请 API。
- 分发场景：作者把"安装包 + 当前配置的证书文件"发给导师；导师导入证书后 base url/api key 无需再管，DeepSeek 成为默认选项，所有 API 配置框显示「已通过证书进行配置」；并被告知不要外传证书。
- 证书需跨机器/跨用户可解 → 不能用绑定本机的 DPAPI；须用应用内嵌密钥的可移植对称加密。威胁模型为"防随意转发/直读证书文件"，非强对抗破解（密钥在应用内）。
- 完成后把 DeepSeek-V4.1-Flash-1214 等供应商信息从产品 hardcode 移除：全新安装未导入证书时模型列表为空、状态灯红、引导导入或看教程。

## 决策

### 1. 证书二进制格式与共享密钥（Python 导出 / Rust 导入必须互通）

- 密钥派生（两侧一致）：`K = SHA-256(b"paper-ethical-reviewer-cert-v1")`（32 字节）。Python 用 `hashlib`，Rust 用 `sha2`。属混淆性内嵌密钥，非用户凭据。
- 算法：AES-256-GCM。nonce 12 字节随机；AAD = magic；tag 16 字节附于密文末。
- 文件布局：`magic(8B = b"PERCERT\x01") || nonce(12B) || ciphertext||tag`。扩展名 `.cert`。
- 明文为 UTF-8 JSON payload：
  ```jsonc
  {
    "schema": 1,
    "llm": {
      "base_url": "...", "api_key": "...",
      "models": [{"name":"...","efforts":[...],"context_windows":[...]}],
      "selected_model": "...", "selected_effort": "...", "selected_context_window": "..."
    },
    "ocr": {
      "mode": "auto|always|local",
      "cloud_provider": "mineru|paddleocr",
      "fallback_provider": "mineru|paddleocr|",
      "mineru": {"token": "..."},
      "paddleocr": {"api_key": "...", "url": "...", "model": "..."}
    }
  }
  ```
- Python 侧用 `cryptography`（AESGCM）；Rust 侧用 `aes-gcm` + `sha2`。新增依赖：Python `cryptography`；Rust `aes-gcm`、`sha2`。
- 导出 CLI：`paper-review cert export --out FILE [--settings PATH]`。读取桌面 `settings.dat`（默认 `%APPDATA%\paper-ethical-reviewer\settings.dat`，Windows 经 ctypes `CryptUnprotectData` 解密）取 llm+ocr 全量配置组装 payload；文件缺失报错退出 2。另提供 `paper-review cert inspect --file FILE` 解密并打印**脱敏**结构（不含密钥值）供校验/测试。
- 导入（Rust/桌面）：读 `.cert`→校验 magic→AES-GCM 解密→解析 payload→校验→合并进 Settings→`cert_installed=true`→DPAPI 持久化。解密/解析失败给明确错误，不破坏现有设置。

### 2. 设置 schema 扩展（Rust Settings，DPAPI 存储不变）

新增：
```jsonc
"ocr": {
  "mode": "auto", "cloud_provider": "mineru", "fallback_provider": "paddleocr",
  "mineru": {"token": ""},
  "paddleocr": {"api_key": "", "url": "", "model": ""}
},
"cert_installed": false
```
- 校验：mode ∈ auto/always/local；cloud_provider ∈ mineru/paddleocr；fallback_provider ∈ mineru/paddleocr/""；url/model 去空白。
- **去 hardcode**：移除 `DEFAULT_MODEL` 常量与默认模型条目；默认 `models=[]`、`selected_model=""`、`selected_effort=""`、`selected_context_window=""`。保留 VALID_EFFORTS/VALID_CONTEXT_WINDOWS（协议常量）。CLI 环境变量兜底（PARATERA_* 等变量名）保留。
- **证书锁定**：`cert_installed=true` 时，LLM base_url/api_key 与 OCR mineru.token/paddleocr.api_key/url/model 输入框只读禁用并显示「已通过证书进行配置」；模型表格与 OCR mode/主备 select 仍可编辑。
- **卸载证书**：按钮「卸载证书」→ `cert_installed=false`、解锁输入框、**保留当前值作为可编辑草稿**、清除证书来源标记；持久化。二次确认防误触。

### 3. OCR 运行时注入（CLI 会话环境变量覆盖 + Rust 注入）

- CLI `env_overrides.py` 新增 OCR 覆盖（仅非空生效）：
  `PAPER_REVIEW_OCR_MODE`→ocr.mode；`PAPER_REVIEW_OCR_CLOUD_PROVIDER`→ocr.cloud_provider；`PAPER_REVIEW_OCR_FALLBACK_PROVIDER`→ocr.fallback_provider（空串表示禁用降级，需区分"未设置"与"显式空"：约定值 `none` 表示禁用降级）；`PAPER_REVIEW_OCR_MINERU_TOKEN`→ocr.mineru.token 凭据；`PAPER_REVIEW_OCR_PADDLEOCR_API_KEY`→ocr.paddleocr.api_key 凭据；`PAPER_REVIEW_OCR_PADDLEOCR_URL`/`_MODEL`→对应字段。
  凭据覆盖优先于凭据管理器与服务商环境变量；pipeline 构建 OCR 客户端时读取覆盖后的值。
- Rust `session_env` 按 settings.ocr 非空注入上述变量（fallback 空→注入 `none`）。
- 优先级沿用：命令行 > 会话环境变量 > config.toml/凭据管理器/服务商环境变量。usage.md §2.3 增补。

### 4. 设置页 UI（前端）

- 新增「OCR 文本化」节：模式 select(auto/always/local)、主供应商 select(mineru/paddleocr)、备用 select(不降级/mineru/paddleocr)、MinerU token 密码框+眼睛、PaddleOCR API key 密码框+眼睛、PaddleOCR url/model 输入（可折叠高级）。
- 供应商节与 OCR 节顶部：「导入证书」按钮（文件选择 .cert）+「导出证书」提示指向 CLI（或者仅导入；导出走 CLI）+ `cert_installed` 时显示「卸载证书」按钮与徽章「已导入证书」。
- 证书锁定态输入框显示「已通过证书进行配置」（disabled）。
- 灰色下划线可点击链接「没有证书文件？如何配置API？」→ 教程模态：上方横向三 tab「以Deepseek为例配置LLM供应商」「PaddleOCR API配置教程」「MinerU API配置教程」。每 tab 先介绍该配置用途再给简要步骤；PaddleOCR/MinerU tab 含开发机构、优点、二者可互替说明。
  - 事实依据（docs/research/ocr-options.md）：MinerU＝上海人工智能实验室/OpenDataLab，学术版面/公式/表格强、扫描件自动校正、mineru.net 每日 1000 页免费高优先；PaddleOCR＝百度 PaddlePaddle 生态，中文/扫描件顶级、官网 API 每日 20000 页免费；两者同为"提交→轮询→下载"云 OCR，可互为主备。
  - LLM tab 以 DeepSeek 为例：OpenAI 兼容 base_url + api key + 模型名；指向平台控制台申请 key。
- 教程模态独立焦点管理/Esc/遮罩关闭；tab 键盘可达。

### 5. 状态灯与默认态

- 未导入证书且未手动配置：models 空 → 红灯「未配置供应商…」+ 教程链接引导。导入证书后 models 含 DeepSeek 且为默认选中 → 正常黄/绿流程。
- dev mock 默认 models 亦为空（忠实反映全新安装），预览经 UI 配置或导入模拟证书验证。

## 备选方案

| 方案 | 未采用原因 |
|---|---|
| 证书用 DPAPI | 绑定本机本用户，导师机器解不开 |
| 口令保护证书 | 导入需输口令，与"都不用管"冲突（用户已选内嵌密钥） |
| 桌面导出按钮 | 用户已选 CLI 子命令 |
| OCR 仅凭据 | 用户要求运行时可改主备/模式 |
| 证书锁定无出口 | 用户明确要"卸载证书"出口，避免焊死 |
| 保留 DeepSeek hardcode | 用户要求移除，改由证书/手动提供 |

## 后果

- 新增依赖：Python `cryptography`；Rust `aes-gcm`、`sha2`。
- 三层改动切三卡串行：TASK-017（CLI：证书导出/inspect + OCR 会话覆盖 + 测试 + usage.md）、TASK-018（Rust：settings ocr/cert 字段 + 导入/卸载 + aes-gcm 解密 + session_env OCR 注入 + 去 DEFAULT_MODEL + 测试）、TASK-019（前端：OCR 节 + 导入/卸载 + 锁定 + 教程三 tab + mock/默认空）。
- 证书密钥为混淆性内嵌，安全性限于防随意转发；文档与教程须提醒勿外传证书。
- 去 hardcode 后全新安装为"未配置"态，依赖证书或手动配置或教程自助。
