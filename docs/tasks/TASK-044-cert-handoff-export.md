# TASK-044: 证书导出交付（供用户随安装包发导师）+ 固定密钥安全发现报告

- 状态：In Progress
- 依赖：TASK-017/018（证书导出/导入机制）；用户 2026-12-30 请求
- 设计依据：certificate.py（AES-256-GCM、key()=SHA256 固定域串）、cli.py cert export/inspect
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

产出一个**含本机可用凭据**的便携证书文件，与安装包一起供用户发导师；全程密钥零打印零落地（除 DPAPI 加密临时设置与加密证书本身）。

## 步骤

1. **临时设置构造**（scratch 脚本，内存经手）：读现有 settings.dat（DPAPI 解密，certificate.py 既有函数）→ 补齐：llm.base_url=解析链值（PARATERA_MAAS_URL 用户环境变量，PowerShell 读取注入）、llm.api_key=credentials 解析链值、models/selected_model 保留现值（DeepSeek-V4.1-Flash-1214）、ocr.mineru.token=MINERU_API_KEY、ocr.paddleocr.key/url/model=PADDLE_OCR_* （env 用户级，PowerShell 读取注入进程 env，**不打印值**）→ DPAPI 加密写 scratch 临时 settings 文件。
2. `pixi run paper-review cert export --settings <临时> --out dist/handoff/paper-ethical-reviewer.cert`（dist/ 已 gitignore）。
3. `cert inspect` 脱敏结构核验（llm/ocr 字段非空、models 在位）；**删除临时 settings**。
4. **安装包**：若 CI release 已成功（查 GitHub API actions/runs 结论），下载 release asset NSIS 到 dist/handoff/；否则复制本地 desktop/src-tauri/target/release/bundle/nsis/paper-ethical-reviewer_0.1.0_x64-setup.exe 到 dist/handoff/ 并注明为 23:23 构建（缺 034/043，CI 版就绪后替换）。
5. 报告两文件绝对路径 + 证书脱敏结构 + 体积。

## 安全发现（只报告不修）

certificate.py key() 为固定域串 SHA-256（无口令）→ 证书等同明文凭据载体；建议后续口令保护修复卡。交付报告须含此发现与「导师导入即获得用户密钥」警示。

## 禁区

密钥零打印/零写入日志/报告/CDP；临时 settings 用后即删；不 git commit/push（dist/handoff 已 gitignore）；不改业务代码；禁止提问；不改 docs/。

## 交付报告（≤250 字）

两文件绝对路径与体积、证书脱敏结构摘要、安装包来源（CI/本地）、安全发现、假设与待决。