# TASK-018: Rust——证书导入/卸载、OCR 设置字段与注入、去 DEFAULT_MODEL hardcode

- 状态：Accepted
- 依赖：TASK-017（证书格式/fixture/已知答案向量）、TASK-014
- 设计依据：`docs/adr/0009-certificate-ocr-config-tutorials.md` §1§2§3；TASK-017 交付的 hex 向量与 `tests/fixtures/cert-sample.cert`
- 工作目录：`E:\paper-ethical-reviewer`

## 目标

Rust 后端：解密导入可移植证书并持久化、卸载证书出口、Settings 增加 OCR 与 cert_installed、session_env 注入 OCR 环境变量、移除 DeepSeek hardcode 默认。不改 Python/前端。

## 禁区

不改 `src/`(Python)、`desktop/` 前端、docs（组长维护）、RULES/AGENTS；不 git commit/push；禁止提问；临时文件 scratch/；不写真实密钥；cargo fmt。

## 工具链

export RUSTUP_HOME='E:\paper-ethical-reviewer\.toolchains\rustup'; export CARGO_HOME='E:\paper-ethical-reviewer\.toolchains\cargo'; export PATH="/e/paper-ethical-reviewer/.toolchains/node/node-v22.24.0-win-x64:/e/paper-ethical-reviewer/.toolchains/cargo/bin:$PATH"
新增 crate：`aes-gcm`、`sha2`（Cargo.toml）。

## 1. 证书解密 `desktop/src-tauri/src/certificate.rs`

- `key() = sha2::Sha256(b"paper-ethical-reviewer-cert-v1")` 32B；`MAGIC=b"PERCERT\x01"`。
- `decrypt(data:&[u8]) -> Result<serde_json::Value,String>`：校验 magic→nonce=data[8:20]→Aes256Gcm::decrypt(nonce, data[20..], aad=MAGIC)→serde_json 解析；错误明确不含密钥。
- `apply_payload(settings:&mut Settings, payload:&Value)`：校验 schema=1 与字段类型→合并 llm(base_url/api_key/models/selected_*) 与 ocr→`cert_installed=true`。models/efforts/context 走现有 validate_and_normalize。
- 互通测试：解密 `../../tests/fixtures/cert-sample.cert`（TASK-017 产物）成功且字段匹配 dummy；已知答案向量（nonce 12×0、plaintext `{"schema":1}`、aad=MAGIC）加密结果 hex 等于 TASK-017 交付常量（Rust 侧 encrypt 同向量断言）。

## 2. Settings 扩展（settings.rs）

- 新增 `OcrConfig{mode,cloud_provider,fallback_provider,mineru:MineruCred{token},paddleocr:PaddleCred{api_key,url,model}}`（serde default：auto/mineru/paddleocr/空）；Settings 增 `ocr:OcrConfig`、`cert_installed:bool`(default false)。
- **去 hardcode**：删除 `DEFAULT_MODEL` 常量与 default_models 默认条目；Default：models=[]、selected_model=""、selected_effort=""、selected_context_window=""。保留 VALID_EFFORTS/VALID_CONTEXT_WINDOWS/default_context_windows 供 normalize。
- validate_and_normalize：ocr mode∈auto/always/local、cloud∈mineru/paddleocr、fallback∈mineru/paddleocr/""（非法回退默认）；url/model trim；models 空时 selected_* 清空（现有逻辑）。
- 迁移：legacy→新格式时 ocr 用默认、cert_installed=false（现有迁移路径补充）。
- DPAPI/原子写/ensure 不变。

## 3. 命令（lib.rs）与注入（cli.rs）

- `import_certificate(path:String) -> Result<Settings,String>`：读文件→certificate::decrypt→apply_payload→validate→save_settings_to→返回 normalized。失败不破坏现有设置。
- `uninstall_certificate() -> Result<Settings,String>`：读当前→cert_installed=false（**保留当前值**作可编辑草稿）→save→返回。
- get_settings/save_settings 返回含 ocr/cert_installed 的新结构。
- cli.rs session_env：按 settings.ocr 非空注入 `PAPER_REVIEW_OCR_MODE/_CLOUD_PROVIDER/_FALLBACK_PROVIDER(空→"none")/_MINERU_TOKEN/_PADDLEOCR_API_KEY/_PADDLEOCR_URL/_PADDLEOCR_MODEL`。
- capabilities 如需文件读取权限由前端 dialog 提供路径，import 只读给定路径（限制存在文件）。

## 4. 测试

fixture 解密、已知答案向量、import 合并+持久化+cert_installed、uninstall 保留值+解锁、ocr 校验、defaults models 空、session_env OCR 注入（含 none）、现有测试保持（更新受 DEFAULT_MODEL 移除影响者）。

## 验证（同步跑完）

`cargo test` 全通过、`cargo fmt --check`；`cargo build` 通过。

## 验收标准（组长复核）

cargo test/fmt/build ✓；fixture 与 Python 互通 ✓；import/uninstall 语义正确；OCR 注入正确；无 DEFAULT_MODEL 残留；git status 仅 src-tauri + Cargo.*。

## 交付报告（≤400 字）

完成事项、文件清单、cargo test 数字、互通测试结果、假设与待决。

## 验收记录

- [2026-12-29] 验收：**通过（Accepted）**。组长复跑：`cargo test` **40 passed** ✓、`cargo fmt --check` ✓、`cargo build` ✓；`grep DEFAULT_MODEL|DeepSeek-V4.1 src/` 零残留 ✓；git status 仅 src-tauri（certificate.rs 新增 + settings/cli/lib/Cargo.*）。审阅 certificate.rs：SHA-256 域串密钥、MAGIC/nonce/AAD、AES-256-GCM 加解密、**已知答案向量与 TASK-017 Python hex 逐字节一致**、fixture（../../tests/fixtures/cert-sample.cert）解密+apply_payload 字段全匹配 dummy、篡改/截断/magic 拒绝且错误不泄漏密钥、schema/类型校验失败保持原设置不变、normalize 模型与 OCR 选择。settings.rs 增 OcrConfig/cert_installed、默认 models 空、OCR 校验回退；lib.rs import/uninstall 命令；cli.rs session_env 注入 7 个 OCR 变量（fallback 空→none）。提交：本次 feat commit。
