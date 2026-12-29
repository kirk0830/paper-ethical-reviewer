use crate::settings::{MineruCred, ModelEntry, OcrConfig, PaddleCred, Settings};
use aes_gcm::aead::consts::U12;
use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::{Aes256Gcm, Nonce};
use serde::Deserialize;
use serde_json::Value;
use sha2::{Digest, Sha256};

pub const MAGIC: &[u8; 8] = b"PERCERT\x01";
pub const NONCE_LEN: usize = 12;
const TAG_LEN: usize = 16;
const KEY_DOMAIN: &[u8] = b"paper-ethical-reviewer-cert-v1";

pub fn key() -> [u8; 32] {
    let digest = Sha256::digest(KEY_DOMAIN);
    digest.into()
}

fn nonce_from_slice(raw: &[u8]) -> Result<Nonce<U12>, String> {
    Nonce::<U12>::try_from(raw).map_err(|_| "证书 nonce 长度无效".to_string())
}

fn cipher() -> Result<Aes256Gcm, String> {
    Aes256Gcm::new_from_slice(&key()).map_err(|_| "初始化证书加密器失败".to_string())
}

pub fn encrypt_plaintext(plaintext: &[u8], nonce: &[u8; NONCE_LEN]) -> Result<Vec<u8>, String> {
    let cipher = cipher()?;
    let nonce_ref = nonce_from_slice(nonce)?;
    let ciphertext = cipher
        .encrypt(
            &nonce_ref,
            Payload {
                msg: plaintext,
                aad: MAGIC,
            },
        )
        .map_err(|_| "证书加密失败".to_string())?;
    let mut data = Vec::with_capacity(MAGIC.len() + NONCE_LEN + ciphertext.len());
    data.extend_from_slice(MAGIC);
    data.extend_from_slice(nonce);
    data.extend_from_slice(&ciphertext);
    Ok(data)
}

pub fn decrypt(data: &[u8]) -> Result<Value, String> {
    if data.len() < MAGIC.len() || !data.starts_with(MAGIC) {
        return Err("证书格式错误：缺少有效的 magic 头".to_string());
    }
    let min_size = MAGIC.len() + NONCE_LEN + TAG_LEN;
    if data.len() < min_size {
        return Err("证书文件被截断：长度不足".to_string());
    }
    let nonce = nonce_from_slice(&data[MAGIC.len()..MAGIC.len() + NONCE_LEN])?;
    let cipher = cipher()?;
    let ciphertext = &data[MAGIC.len() + NONCE_LEN..];
    let plaintext = cipher
        .decrypt(
            &nonce,
            Payload {
                msg: ciphertext,
                aad: MAGIC,
            },
        )
        .map_err(|_| "证书解密失败：数据被篡改或不是有效证书".to_string())?;
    serde_json::from_slice(&plaintext).map_err(|_| "证书内容不是有效的 UTF-8 JSON".to_string())
}

#[derive(Debug, Deserialize)]
struct CertModel {
    name: String,
    #[serde(default)]
    efforts: Vec<String>,
    #[serde(default)]
    context_windows: Vec<String>,
}

#[derive(Debug, Default, Deserialize)]
struct CertLlm {
    #[serde(default)]
    base_url: String,
    #[serde(default)]
    api_key: String,
    #[serde(default)]
    models: Vec<CertModel>,
    #[serde(default)]
    selected_model: String,
    #[serde(default)]
    selected_effort: String,
    #[serde(default)]
    selected_context_window: String,
}

#[derive(Debug, Deserialize)]
struct CertMineru {
    #[serde(default)]
    token: String,
}

impl Default for CertMineru {
    fn default() -> Self {
        Self {
            token: String::new(),
        }
    }
}

#[derive(Debug, Default, Deserialize)]
struct CertPaddle {
    #[serde(default)]
    api_key: String,
    #[serde(default)]
    url: String,
    #[serde(default)]
    model: String,
}

#[derive(Debug, Deserialize)]
struct CertOcr {
    #[serde(default = "default_ocr_mode")]
    mode: String,
    #[serde(default = "default_cloud_provider")]
    cloud_provider: String,
    #[serde(default = "default_fallback_provider")]
    fallback_provider: String,
    #[serde(default)]
    mineru: CertMineru,
    #[serde(default)]
    paddleocr: CertPaddle,
}

impl Default for CertOcr {
    fn default() -> Self {
        Self {
            mode: default_ocr_mode(),
            cloud_provider: default_cloud_provider(),
            fallback_provider: default_fallback_provider(),
            mineru: CertMineru::default(),
            paddleocr: CertPaddle::default(),
        }
    }
}

fn default_ocr_mode() -> String {
    "auto".to_string()
}

fn default_cloud_provider() -> String {
    "mineru".to_string()
}

fn default_fallback_provider() -> String {
    "paddleocr".to_string()
}

#[derive(Debug, Deserialize)]
struct CertPayload {
    #[serde(default)]
    llm: CertLlm,
    #[serde(default)]
    ocr: CertOcr,
}

fn require_object(parent: &Value, key: &str) -> Result<(), String> {
    match parent.get(key) {
        None => Ok(()),
        Some(Value::Object(_)) => Ok(()),
        Some(_) => Err(format!("证书载荷校验失败：字段 {key} 必须为 JSON 对象")),
    }
}

fn validate_payload_shape(payload: &Value) -> Result<(), String> {
    require_object(payload, "llm")?;
    require_object(payload, "ocr")?;
    if let Some(llm) = payload.get("llm") {
        if let Some(models) = llm.get("models") {
            let Some(entries) = models.as_array() else {
                return Err("证书载荷校验失败：models 必须为数组".to_string());
            };
            if entries.iter().any(|entry| !entry.is_object()) {
                return Err("证书载荷校验失败：models 元素必须为对象".to_string());
            }
        }
    }
    if let Some(ocr) = payload.get("ocr") {
        require_object(ocr, "mineru")?;
        require_object(ocr, "paddleocr")?;
    }
    Ok(())
}

pub fn apply_payload(settings: &mut Settings, payload: &Value) -> Result<(), String> {
    if !payload.is_object() {
        return Err("证书载荷必须为 JSON 对象".to_string());
    }
    if payload.get("schema").and_then(Value::as_u64) != Some(1) {
        return Err("不支持的证书 schema 版本".to_string());
    }
    validate_payload_shape(payload)?;
    let cert: CertPayload = serde_json::from_value(payload.clone())
        .map_err(|err| format!("证书载荷校验失败：{err}"))?;

    settings.base_url = cert.llm.base_url;
    settings.api_key = cert.llm.api_key;
    settings.models = cert
        .llm
        .models
        .into_iter()
        .map(|entry| ModelEntry {
            name: entry.name,
            efforts: entry.efforts,
            context_windows: entry.context_windows,
        })
        .collect();
    settings.selected_model = cert.llm.selected_model;
    settings.selected_effort = cert.llm.selected_effort;
    settings.selected_context_window = cert.llm.selected_context_window;
    settings.ocr = OcrConfig {
        mode: cert.ocr.mode,
        cloud_provider: cert.ocr.cloud_provider,
        fallback_provider: cert.ocr.fallback_provider,
        mineru: MineruCred {
            token: cert.ocr.mineru.token,
        },
        paddleocr: PaddleCred {
            api_key: cert.ocr.paddleocr.api_key,
            url: cert.ocr.paddleocr.url,
            model: cert.ocr.paddleocr.model,
        },
    };
    settings.cert_installed = true;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;
    use std::path::PathBuf;

    const KNOWN_VECTOR_HEX: &str = concat!(
        "5045524345525401",
        "000000000000000000000000",
        "ae5b40d647e3184ee0b6f87f7a75f091d8069e2f6d009511b6e044dd"
    );

    fn to_hex(bytes: &[u8]) -> String {
        bytes.iter().map(|byte| format!("{byte:02x}")).collect()
    }

    fn from_hex(text: &str) -> Vec<u8> {
        (0..text.len())
            .step_by(2)
            .map(|index| u8::from_str_radix(&text[index..index + 2], 16).expect("hex pair"))
            .collect()
    }

    fn fixture_bytes() -> Vec<u8> {
        let path =
            PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/cert-sample.cert");
        fs::read(&path).unwrap_or_else(|err| panic!("read fixture {}: {err}", path.display()))
    }

    #[test]
    fn key_matches_sha256_domain() {
        let expected = Sha256::digest(b"paper-ethical-reviewer-cert-v1");
        assert_eq!(key(), <[u8; 32]>::from(expected));
        assert_eq!(MAGIC, b"PERCERT\x01");
    }

    #[test]
    fn known_answer_vector_encrypts_to_expected_hex() {
        let data = encrypt_plaintext(b"{\"schema\":1}", &[0u8; NONCE_LEN]).expect("encrypt");
        assert_eq!(to_hex(&data), KNOWN_VECTOR_HEX);
    }

    #[test]
    fn known_answer_vector_decrypts_to_schema_one() {
        let payload = decrypt(&from_hex(KNOWN_VECTOR_HEX)).expect("decrypt vector");
        assert_eq!(payload, json!({ "schema": 1 }));
    }

    #[test]
    fn decrypts_python_fixture_and_applies_payload() {
        let payload = decrypt(&fixture_bytes()).expect("decrypt fixture");
        let mut settings = Settings::default();
        apply_payload(&mut settings, &payload).expect("apply payload");
        assert!(settings.cert_installed);
        assert_eq!(settings.base_url, "https://example.invalid");
        assert_eq!(settings.api_key, "sk-dummy-cert");
        assert_eq!(
            settings.models,
            vec![ModelEntry {
                name: "demo-model".to_string(),
                efforts: vec!["low".to_string(), "high".to_string()],
                context_windows: vec!["400K".to_string()],
            }]
        );
        assert_eq!(settings.selected_model, "demo-model");
        assert_eq!(settings.selected_effort, "low");
        assert_eq!(settings.selected_context_window, "400K");
        assert_eq!(settings.ocr.mode, "auto");
        assert_eq!(settings.ocr.cloud_provider, "mineru");
        assert_eq!(settings.ocr.fallback_provider, "paddleocr");
        assert_eq!(settings.ocr.mineru.token, "dummy-mineru-token");
        assert_eq!(settings.ocr.paddleocr.api_key, "dummy-paddleocr-key");
        assert_eq!(settings.ocr.paddleocr.url, "https://example.invalid/paddle");
        assert_eq!(settings.ocr.paddleocr.model, "demo-ocr-model");
    }

    #[test]
    fn decrypt_rejects_missing_magic() {
        let mut data = fixture_bytes();
        data[0] = b'X';
        let err = decrypt(&data).expect_err("bad magic must fail");
        assert!(err.contains("magic"));
    }

    #[test]
    fn decrypt_rejects_truncated_bytes() {
        let data = fixture_bytes();
        let err = decrypt(&data[..MAGIC.len() + NONCE_LEN + TAG_LEN - 1])
            .expect_err("truncated must fail");
        assert!(!err.is_empty());
    }

    #[test]
    fn decrypt_rejects_tampered_ciphertext_without_leaking_key() {
        let mut data = fixture_bytes();
        let last = data.len() - 1;
        data[last] ^= 0xff;
        let err = decrypt(&data).expect_err("tampered must fail");
        assert!(err.contains("解密失败"));
        let key_hex = to_hex(&key());
        assert!(!err.contains(&key_hex));
    }

    #[test]
    fn apply_payload_rejects_wrong_schema_and_bad_types() {
        let mut settings = Settings::default();
        assert!(apply_payload(&mut settings, &json!({ "schema": 2 })).is_err());
        assert!(apply_payload(&mut settings, &json!({ "llm": {} })).is_err());
        assert!(apply_payload(&mut settings, &json!([1, 2])).is_err());
        assert!(apply_payload(
            &mut settings,
            &json!({ "schema": 1, "llm": { "base_url": 123 } })
        )
        .is_err());
        assert!(!settings.cert_installed);
    }

    #[test]
    fn apply_payload_keeps_settings_untouched_on_error() {
        let mut settings = Settings {
            base_url: "https://keep.example/v1".to_string(),
            api_key: "sk-keep".to_string(),
            ..Settings::default()
        };
        let before = settings.clone();
        let err = apply_payload(&mut settings, &json!({ "schema": 1, "ocr": [] }))
            .expect_err("bad type must fail");
        assert!(err.contains("校验失败"));
        assert_eq!(settings, before);
    }

    #[test]
    fn apply_payload_normalizes_models_and_ocr_choices() {
        let mut settings = Settings::default();
        let payload = json!({
            "schema": 1,
            "llm": {
                "base_url": "  https://norm.example/v1  ",
                "models": [
                    { "name": " m1 ", "efforts": ["high", "bogus"], "context_windows": ["1M", "9M"] },
                    { "name": "m1", "efforts": ["low"], "context_windows": ["200K"] }
                ],
                "selected_model": "m1",
                "selected_effort": "bogus",
                "selected_context_window": "9M"
            },
            "ocr": {
                "mode": "bogus",
                "cloud_provider": "bogus",
                "fallback_provider": "bogus",
                "paddleocr": { "url": "  https://ocr.example  ", "model": "  model-x  " }
            }
        });
        apply_payload(&mut settings, &payload).expect("apply");
        let normalized = crate::settings::validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.base_url, "https://norm.example/v1");
        assert_eq!(normalized.models.len(), 1);
        assert_eq!(normalized.models[0].name, "m1");
        assert_eq!(normalized.models[0].efforts, vec!["high"]);
        assert_eq!(normalized.models[0].context_windows, vec!["1M"]);
        assert_eq!(normalized.selected_model, "m1");
        assert_eq!(normalized.selected_effort, "");
        assert_eq!(normalized.selected_context_window, "1M");
        assert_eq!(normalized.ocr.mode, "auto");
        assert_eq!(normalized.ocr.cloud_provider, "mineru");
        assert_eq!(normalized.ocr.fallback_provider, "paddleocr");
        assert_eq!(normalized.ocr.paddleocr.url, "https://ocr.example");
        assert_eq!(normalized.ocr.paddleocr.model, "model-x");
    }
}
