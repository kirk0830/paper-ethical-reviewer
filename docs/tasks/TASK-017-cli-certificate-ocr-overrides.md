# TASK-017: CLI——可移植证书导出/inspect + OCR 会话环境变量覆盖

- 状态：Accepted
- 依赖：TASK-014（env_overrides/设置结构）、TASK-011
- 设计依据：`docs/adr/0009-certificate-ocr-config-tutorials.md` §1（证书格式/密钥）、§3（OCR 覆盖）；`docs/design.md` §7
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

Python CLI 新增：① 可移植证书导出/inspect（AES-256-GCM 内嵌密钥，跨机器可解）；② OCR 会话环境变量覆盖（模式/主备/凭据/url/model），供桌面运行时注入。不改 Rust/前端（018/019 负责）。

## 禁区

不改 `desktop/`、`docs/adr|design|tasks`（组长维护）、RULES/AGENTS；不 git commit/push；禁止提问；临时文件只放 scratch/；**不写真实密钥**（fixture/测试一律 dummy）；Google Python Style；经 pixi run。

## 工具链

pixi 在 PATH 或全路径 `C:\Users\PC\AppData\Local\pixi\bin\pixi.exe`；仓库根执行 `pixi run ...`。新增依赖 `cryptography` 写入 pixi.toml 并 `pixi install`。

## 1. 证书模块 `src/paper_ethical_reviewer/certificate.py`

- 常量：`MAGIC = b"PERCERT\x01"`（8B）；`key() = hashlib.sha256(b"paper-ethical-reviewer-cert-v1").digest()`（32B）。
- `encrypt_payload(payload: dict) -> bytes`：json UTF-8 → AESGCM(key).encrypt(nonce=os.urandom(12), pt, aad=MAGIC) → `MAGIC + nonce + ct||tag`。
- `decrypt_payload(data: bytes) -> dict`：校验 magic 前缀 → nonce=data[8:20] → AESGCM.decrypt(nonce, data[20:], aad=MAGIC) → json.loads；失败抛 CertificateError（明确消息，不含密钥）。
- payload schema（pydantic 或显式校验）：`schema=1`、`llm{base_url,api_key,models[{name,efforts,context_windows}],selected_model,selected_effort,selected_context_window}`、`ocr{mode,cloud_provider,fallback_provider,mineru{token},paddleocr{api_key,url,model}}`。
- `read_desktop_settings(path: Path|None) -> dict`：默认 `%APPDATA%\paper-ethical-reviewer\settings.dat`；Windows 经 ctypes crypt32 `CryptUnprotectData`（CRYPTPROTECT_UI_FORBIDDEN）解密 → json.loads；非 Windows 或文件缺失抛错。仅读取，不写。
- `build_payload(settings: dict) -> dict`：从桌面 settings 取 llm+ocr 组装 payload（缺 ocr 字段用默认 auto/mineru/paddleocr/空凭据）。

## 2. CLI 子命令（cli.py）

- `paper-review cert export --out FILE [--settings PATH]`：read_desktop_settings → build_payload → encrypt_payload → 写 FILE（原子写）；成功打印路径与脱敏摘要；settings 缺失/解密失败退出 2。
- `paper-review cert inspect --file FILE`：decrypt_payload → 打印**脱敏**结构（api_key/token 显示为 `***` 或 已配置/未配置，绝不打印真值）；失败退出 2。
- 注册到 typer app；--help 可见。

## 3. OCR 会话覆盖（env_overrides.py + pipeline）

- 新增常量与覆盖（仅非空生效）：`PAPER_REVIEW_OCR_MODE`→ocr.mode；`_CLOUD_PROVIDER`→ocr.cloud_provider；`_FALLBACK_PROVIDER`→ocr.fallback_provider（值 `none`→空串禁用降级；其它非空→该值）；`_MINERU_TOKEN`→ocr.mineru.token；`_PADDLEOCR_API_KEY`→ocr.paddleocr.api_key；`_PADDLEOCR_URL`→ocr.paddleocr.url；`_PADDLEOCR_MODEL`→ocr.paddleocr.model。
- 凭据覆盖优先于凭据管理器/服务商环境变量：pipeline 构建 OCR 客户端处读取覆盖后 cfg 值（确认现有 get_secret/env 兜底链被覆盖值优先）。
- 校验非法 mode/provider 值忽略保留原值（不抛错）。

## 4. 互通 fixture（供 TASK-018 Rust 解密测试）

- 用 dummy payload（base_url=https://example.invalid、api_key=sk-dummy-cert、models=[{name:"demo-model",efforts:["low","high"],context_windows:["400K"]}]、ocr dummy token/key）经 encrypt_payload 生成 `tests/fixtures/cert-sample.cert`（**入库，dummy 无真实密钥**）。生成脚本放 scratch/，产物复制到 tests/fixtures/。
- 另在 tests/ 留一个已知答案向量测试：固定 nonce=12×0x00、plaintext=b'{"schema":1}'、aad=MAGIC，断言 encrypt 结果 hex 等于常量（该常量由本卡计算并写入测试；TASK-018 Rust 用同一向量断言一致）。把该 hex 向量写入交付报告供 018 核对。

## 5. 测试与文档

- tests/unit：证书 round-trip、magic 错误/截断/篡改 tag 抛错、inspect 脱敏不泄漏、已知答案向量、OCR 覆盖各字段（含 none/非法/空）、read_desktop_settings（Windows 用 ctypes protect 造 blob 再读）。
- tests/fixtures/cert-sample.cert 入库。
- docs/guide/usage.md：§2.3 增补 OCR 环境变量表；新增「证书导出/inspect」小节（命令、格式说明、勿外传提醒）。

## 验证（同步跑完）

`pixi run ruff check .`、`ruff format --check .`、`pytest -q` 全通过；`pixi run paper-review cert --help` 可见 export/inspect。

## 验收标准（组长复核）

ruff/pytest ✓；cert export→inspect  round-trip 实测（用 dummy settings）；fixture 存在且 Rust 侧（018）可解；OCR 覆盖生效；无真实密钥入文件/日志；git status 仅 src/tests/pixi.toml/usage.md。

## 交付报告（≤400 字）

完成事项、文件清单、命令数字、**已知答案 hex 向量**、fixture 路径、假设与待决。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：ruff check/format ✓（49 files）、pytest **432 passed** ✓、`cert --help` 含 export/inspect ✓、fixture `tests/fixtures/cert-sample.cert` 521B ✓。审阅 certificate.py：AES-256-GCM（K=SHA256 域串）、MAGIC/AAD/nonce/截断/篡改校验、pydantic payload 校验、masked_payload 脱敏 api_key/token、ctypes DPAPI protect/unprotect（LocalFree 释放）、read_desktop_settings 只读、build_payload 规范化。实测：ctypes.cast 保持源缓冲区存活（del+gc 后仍读到正确数据，无悬垂指针）；dummy DPAPI settings → cert export → decrypt round-trip 模型/OCR 字段完整；`cert inspect` 输出脱敏（api_key/token=***）无真值。OCR 覆盖 7 变量与 pipeline 优先覆盖值经测试覆盖。**已知答案 hex 向量**（nonce12×0、pt=`{"schema":1}`、aad=MAGIC）：`5045524345525401000000000000000000000000ae5b40d647e3184ee0b6f87f7a75f091d8069e2f6d009511b6e044dd`；fixture sha256 `8b5e296d9ec431edae3dad8cb465d21f42c0eb39a4dc0b2293259c705fc3ff76`。git status 仅 src/tests/pixi.toml/lock/pyproject/usage.md + docs。提交：本次 feat commit。
