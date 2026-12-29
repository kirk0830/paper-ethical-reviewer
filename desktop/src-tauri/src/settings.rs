use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const APP_DIR_NAME: &str = "paper-ethical-reviewer";
pub const SETTINGS_FILE_NAME: &str = "settings.dat";
pub const VALID_EFFORTS: [&str; 5] = ["low", "medium", "high", "xhigh", "max"];
pub const VALID_CONTEXT_WINDOWS: [&str; 3] = ["200K", "400K", "1M"];
pub const DEFAULT_MODEL: &str = "DeepSeek-V4.1-Flash-1214";
pub const DEFAULT_CONTEXT_WINDOW: &str = "400K";

fn default_efforts() -> Vec<String> {
    VALID_EFFORTS
        .iter()
        .map(|effort| (*effort).to_string())
        .collect()
}

fn default_context_windows() -> Vec<String> {
    VALID_CONTEXT_WINDOWS
        .iter()
        .map(|window| (*window).to_string())
        .collect()
}

fn default_models() -> Vec<ModelEntry> {
    vec![ModelEntry {
        name: DEFAULT_MODEL.to_string(),
        efforts: default_efforts(),
        context_windows: default_context_windows(),
    }]
}

fn default_selected_model() -> String {
    DEFAULT_MODEL.to_string()
}

fn default_selected_context_window() -> String {
    DEFAULT_CONTEXT_WINDOW.to_string()
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ModelEntry {
    pub name: String,
    #[serde(default)]
    pub efforts: Vec<String>,
    #[serde(default = "default_context_windows")]
    pub context_windows: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Settings {
    #[serde(default)]
    pub base_url: String,
    #[serde(default)]
    pub api_key: String,
    #[serde(default = "default_models")]
    pub models: Vec<ModelEntry>,
    #[serde(default = "default_selected_model")]
    pub selected_model: String,
    #[serde(default)]
    pub selected_effort: String,
    #[serde(default = "default_selected_context_window")]
    pub selected_context_window: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            base_url: String::new(),
            api_key: String::new(),
            models: default_models(),
            selected_model: default_selected_model(),
            selected_effort: String::new(),
            selected_context_window: default_selected_context_window(),
        }
    }
}

#[derive(Debug, Deserialize)]
struct LegacySettings {
    #[serde(default)]
    base_url: String,
    #[serde(default)]
    api_key: String,
    #[serde(default = "default_legacy_models")]
    models: Vec<String>,
    #[serde(default = "default_selected_model")]
    selected_model: String,
    #[serde(default = "default_efforts")]
    supported_efforts: Vec<String>,
    #[serde(default)]
    selected_effort: String,
}

fn default_legacy_models() -> Vec<String> {
    vec![DEFAULT_MODEL.to_string()]
}

pub fn context_window_tokens(label: &str) -> Option<u32> {
    match label.trim() {
        "200K" => Some(200_000),
        "400K" => Some(400_000),
        "1M" => Some(1_000_000),
        _ => None,
    }
}

pub fn app_data_dir() -> Result<PathBuf, String> {
    let appdata = std::env::var_os("APPDATA")
        .filter(|value| !value.is_empty())
        .ok_or_else(|| "无法读取环境变量 APPDATA".to_string())?;
    Ok(PathBuf::from(appdata).join(APP_DIR_NAME))
}

pub fn default_settings_path() -> Result<PathBuf, String> {
    Ok(app_data_dir()?.join(SETTINGS_FILE_NAME))
}

fn normalize_efforts(raw: &[String]) -> Vec<String> {
    VALID_EFFORTS
        .iter()
        .filter(|valid| raw.iter().any(|value| value.trim() == **valid))
        .map(|valid| (*valid).to_string())
        .collect()
}

fn normalize_context_windows(raw: &[String]) -> Vec<String> {
    let windows: Vec<String> = VALID_CONTEXT_WINDOWS
        .iter()
        .filter(|valid| raw.iter().any(|value| value.trim() == **valid))
        .map(|valid| (*valid).to_string())
        .collect();
    if windows.is_empty() {
        vec![DEFAULT_CONTEXT_WINDOW.to_string()]
    } else {
        windows
    }
}

pub fn validate_and_normalize(settings: Settings) -> Result<Settings, String> {
    let base_url = settings.base_url.trim().to_string();
    let api_key = settings.api_key;

    let mut models: Vec<ModelEntry> = Vec::new();
    for entry in &settings.models {
        let name = entry.name.trim();
        if name.is_empty() || models.iter().any(|existing| existing.name == name) {
            continue;
        }
        models.push(ModelEntry {
            name: name.to_string(),
            efforts: normalize_efforts(&entry.efforts),
            context_windows: normalize_context_windows(&entry.context_windows),
        });
    }

    let (selected_model, selected_effort, selected_context_window) = if models.is_empty() {
        (String::new(), String::new(), String::new())
    } else {
        let requested_model = settings.selected_model.trim();
        let model = models
            .iter()
            .find(|entry| entry.name == requested_model)
            .unwrap_or(&models[0]);

        let requested_effort = settings.selected_effort.trim();
        let selected_effort = if !requested_effort.is_empty()
            && model
                .efforts
                .iter()
                .any(|effort| effort == requested_effort)
        {
            requested_effort.to_string()
        } else {
            String::new()
        };

        let requested_window = settings.selected_context_window.trim();
        let selected_context_window = if model
            .context_windows
            .iter()
            .any(|window| window == requested_window)
        {
            requested_window.to_string()
        } else if model
            .context_windows
            .iter()
            .any(|window| window == DEFAULT_CONTEXT_WINDOW)
        {
            DEFAULT_CONTEXT_WINDOW.to_string()
        } else {
            model.context_windows[0].clone()
        };

        (model.name.clone(), selected_effort, selected_context_window)
    };

    Ok(Settings {
        base_url,
        api_key,
        models,
        selected_model,
        selected_effort,
        selected_context_window,
    })
}

fn migrate_legacy(legacy: LegacySettings) -> Settings {
    let efforts = normalize_efforts(&legacy.supported_efforts);
    let context_windows = default_context_windows();
    let models = legacy
        .models
        .iter()
        .map(|name| ModelEntry {
            name: name.clone(),
            efforts: efforts.clone(),
            context_windows: context_windows.clone(),
        })
        .collect();
    Settings {
        base_url: legacy.base_url,
        api_key: legacy.api_key,
        models,
        selected_model: legacy.selected_model,
        selected_effort: legacy.selected_effort,
        selected_context_window: DEFAULT_CONTEXT_WINDOW.to_string(),
    }
}

#[cfg(windows)]
fn protect_bytes(plain: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptProtectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    let input = CRYPT_INTEGER_BLOB {
        cbData: plain.len() as u32,
        pbData: plain.as_ptr() as *mut u8,
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptProtectData(
            &input,
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut output,
        )
    };
    if ok == 0 {
        let code = std::io::Error::last_os_error()
            .raw_os_error()
            .unwrap_or_default();
        return Err(format!("DPAPI 加密失败（错误码 {code}）"));
    }
    if output.pbData.is_null() || output.cbData == 0 {
        return Err("DPAPI 加密返回空结果".to_string());
    }
    let encrypted =
        unsafe { std::slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec() };
    unsafe {
        LocalFree(output.pbData as _);
    }
    Ok(encrypted)
}

#[cfg(windows)]
fn unprotect_bytes(cipher: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CryptUnprotectData, CRYPTPROTECT_UI_FORBIDDEN, CRYPT_INTEGER_BLOB,
    };

    let input = CRYPT_INTEGER_BLOB {
        cbData: cipher.len() as u32,
        pbData: cipher.as_ptr() as *mut u8,
    };
    let mut output = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptUnprotectData(
            &input,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut output,
        )
    };
    if ok == 0 {
        let code = std::io::Error::last_os_error()
            .raw_os_error()
            .unwrap_or_default();
        return Err(format!("DPAPI 解密失败（错误码 {code}）"));
    }
    if output.pbData.is_null() || output.cbData == 0 {
        return Err("DPAPI 解密返回空结果".to_string());
    }
    let plain =
        unsafe { std::slice::from_raw_parts(output.pbData, output.cbData as usize).to_vec() };
    unsafe {
        LocalFree(output.pbData as _);
    }
    Ok(plain)
}

#[cfg(not(windows))]
fn protect_bytes(_plain: &[u8]) -> Result<Vec<u8>, String> {
    Err("当前平台不支持 Windows DPAPI".to_string())
}

#[cfg(not(windows))]
fn unprotect_bytes(_cipher: &[u8]) -> Result<Vec<u8>, String> {
    Err("当前平台不支持 Windows DPAPI".to_string())
}

pub fn load_settings_from(path: &Path) -> Result<Settings, String> {
    let raw = fs::read(path).map_err(|err| format!("读取设置文件失败：{err}"))?;
    let plain = unprotect_bytes(&raw)?;
    let text = String::from_utf8(plain).map_err(|_| "设置内容不是有效的 UTF-8".to_string())?;
    if let Ok(settings) = serde_json::from_str::<Settings>(&text) {
        return validate_and_normalize(settings);
    }
    if let Ok(legacy) = serde_json::from_str::<LegacySettings>(&text) {
        return validate_and_normalize(migrate_legacy(legacy));
    }
    Err("设置内容不是有效的 JSON".to_string())
}

fn write_atomic(path: &Path, data: &[u8]) -> Result<(), String> {
    let parent = path
        .parent()
        .filter(|value| !value.as_os_str().is_empty())
        .ok_or_else(|| "设置文件路径无效".to_string())?;
    fs::create_dir_all(parent).map_err(|err| format!("创建设置目录失败：{err}"))?;
    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or(SETTINGS_FILE_NAME);
    let tmp_path = parent.join(format!("{file_name}.tmp-{}", std::process::id()));
    fs::write(&tmp_path, data).map_err(|err| format!("写入临时设置文件失败：{err}"))?;
    fs::rename(&tmp_path, path).map_err(|err| {
        let _ = fs::remove_file(&tmp_path);
        format!("替换设置文件失败：{err}")
    })
}

pub fn save_settings_to(path: &Path, settings: &Settings) -> Result<Settings, String> {
    let normalized = validate_and_normalize(settings.clone())?;
    let plain = serde_json::to_vec(&normalized).map_err(|err| format!("序列化设置失败：{err}"))?;
    let encrypted = protect_bytes(&plain)?;
    write_atomic(path, &encrypted)?;
    Ok(normalized)
}

fn unix_ms() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_millis())
        .unwrap_or_default()
}

fn backup_corrupt_file(path: &Path) -> Result<PathBuf, String> {
    let file_name = path
        .file_name()
        .and_then(|value| value.to_str())
        .unwrap_or(SETTINGS_FILE_NAME);
    let backup_name = format!("{file_name}.corrupt-{}", unix_ms());
    let backup_path = path.with_file_name(backup_name);
    fs::rename(path, &backup_path).map_err(|err| format!("备份损坏设置文件失败：{err}"))?;
    Ok(backup_path)
}

pub fn ensure_settings_file(path: &Path) -> Result<Settings, String> {
    if !path.exists() {
        let defaults = Settings::default();
        return save_settings_to(path, &defaults);
    }
    match load_settings_from(path) {
        Ok(settings) => Ok(settings),
        Err(_) => {
            backup_corrupt_file(path)?;
            let defaults = Settings::default();
            save_settings_to(path, &defaults)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "paper-review-settings-test-{name}-{}-{}",
            std::process::id(),
            unix_ms()
        ));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    fn model_entry(name: &str, efforts: &[&str], context_windows: &[&str]) -> ModelEntry {
        ModelEntry {
            name: name.to_string(),
            efforts: efforts.iter().map(|value| (*value).to_string()).collect(),
            context_windows: context_windows
                .iter()
                .map(|value| (*value).to_string())
                .collect(),
        }
    }

    fn write_plain_settings(path: &Path, text: &str) {
        let encrypted = protect_bytes(text.as_bytes()).expect("protect settings");
        fs::write(path, encrypted).expect("write settings file");
    }

    #[test]
    fn default_settings_match_contract() {
        let defaults = Settings::default();
        assert_eq!(defaults.base_url, "");
        assert_eq!(defaults.api_key, "");
        assert_eq!(
            defaults.models,
            vec![model_entry(
                DEFAULT_MODEL,
                &["low", "medium", "high", "xhigh", "max"],
                &["200K", "400K", "1M"],
            )]
        );
        assert_eq!(defaults.selected_model, DEFAULT_MODEL);
        assert_eq!(defaults.selected_effort, "");
        assert_eq!(defaults.selected_context_window, "400K");
    }

    #[test]
    fn save_and_load_roundtrip() {
        let dir = temp_dir("roundtrip");
        let path = dir.join(SETTINGS_FILE_NAME);
        let settings = Settings {
            base_url: "https://api.example.com/v1".to_string(),
            api_key: "sk-test-roundtrip-secret".to_string(),
            models: vec![
                model_entry("model-a", &["low", "high"], &["200K", "400K"]),
                model_entry("model-b", &[], &["1M"]),
            ],
            selected_model: "model-b".to_string(),
            selected_effort: "".to_string(),
            selected_context_window: "1M".to_string(),
        };
        let saved = save_settings_to(&path, &settings).expect("save settings");
        assert_eq!(saved, settings);
        let loaded = load_settings_from(&path).expect("load settings");
        assert_eq!(loaded, settings);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ciphertext_does_not_leak_api_key() {
        let dir = temp_dir("ciphertext");
        let path = dir.join(SETTINGS_FILE_NAME);
        let secret = "sk-test-ciphertext-secret-99887766";
        let settings = Settings {
            api_key: secret.to_string(),
            ..Settings::default()
        };
        save_settings_to(&path, &settings).expect("save settings");
        let raw = fs::read(&path).expect("read ciphertext");
        let needle = secret.as_bytes();
        assert!(!raw.windows(needle.len()).any(|window| window == needle));
        assert!(!raw
            .windows(b"api_key".len())
            .any(|window| window == b"api_key"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ensure_creates_file_when_missing() {
        let dir = temp_dir("ensure-create");
        let path = dir.join(SETTINGS_FILE_NAME);
        assert!(!path.exists());
        let settings = ensure_settings_file(&path).expect("ensure settings");
        assert_eq!(settings, Settings::default());
        assert!(path.is_file());
        let reloaded = load_settings_from(&path).expect("reload settings");
        assert_eq!(reloaded, Settings::default());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ensure_backs_up_corrupt_file_and_recreates_default() {
        let dir = temp_dir("ensure-corrupt");
        let path = dir.join(SETTINGS_FILE_NAME);
        fs::write(&path, b"not-a-valid-dpapi-blob").expect("write corrupt file");
        let settings = ensure_settings_file(&path).expect("ensure settings");
        assert_eq!(settings, Settings::default());
        assert!(path.is_file());
        let backups: Vec<PathBuf> = fs::read_dir(&dir)
            .expect("list dir")
            .filter_map(|entry| entry.ok())
            .map(|entry| entry.path())
            .filter(|entry| {
                entry
                    .file_name()
                    .and_then(|name| name.to_str())
                    .map(|name| name.starts_with("settings.dat.corrupt-"))
                    .unwrap_or(false)
            })
            .collect();
        assert_eq!(backups.len(), 1);
        let reloaded = load_settings_from(&path).expect("reload settings");
        assert_eq!(reloaded, Settings::default());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_migrates_legacy_format() {
        let dir = temp_dir("legacy");
        let path = dir.join(SETTINGS_FILE_NAME);
        let legacy_json = r#"{
            "base_url": "https://legacy.example/v1",
            "api_key": "sk-test-legacy-secret",
            "models": ["model-a", "model-b"],
            "selected_model": "model-b",
            "supported_efforts": ["high", "low", "high", "bogus"],
            "selected_effort": "high"
        }"#;
        write_plain_settings(&path, legacy_json);

        let migrated = load_settings_from(&path).expect("migrate legacy");
        assert_eq!(migrated.base_url, "https://legacy.example/v1");
        assert_eq!(migrated.api_key, "sk-test-legacy-secret");
        assert_eq!(
            migrated.models,
            vec![
                model_entry("model-a", &["low", "high"], &["200K", "400K", "1M"]),
                model_entry("model-b", &["low", "high"], &["200K", "400K", "1M"]),
            ]
        );
        assert_eq!(migrated.selected_model, "model-b");
        assert_eq!(migrated.selected_effort, "high");
        assert_eq!(migrated.selected_context_window, "400K");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_migrates_legacy_with_selected_effort_outside_supported() {
        let dir = temp_dir("legacy-effort");
        let path = dir.join(SETTINGS_FILE_NAME);
        let legacy_json = r#"{
            "models": ["model-a"],
            "selected_model": "model-a",
            "supported_efforts": ["low"],
            "selected_effort": "max"
        }"#;
        write_plain_settings(&path, legacy_json);

        let migrated = load_settings_from(&path).expect("migrate legacy");
        assert_eq!(
            migrated.models,
            vec![model_entry("model-a", &["low"], &["200K", "400K", "1M"])]
        );
        assert_eq!(migrated.selected_effort, "");
        assert_eq!(migrated.selected_context_window, "400K");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_new_format_with_missing_fields_uses_defaults() {
        let dir = temp_dir("partial-new");
        let path = dir.join(SETTINGS_FILE_NAME);
        write_plain_settings(&path, r#"{"base_url": "https://x.example/v1"}"#);
        let loaded = load_settings_from(&path).expect("load partial new");
        assert_eq!(loaded.base_url, "https://x.example/v1");
        assert_eq!(loaded.models, Settings::default().models);
        assert_eq!(loaded.selected_model, DEFAULT_MODEL);
        assert_eq!(loaded.selected_context_window, "400K");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_dedups_and_trims_model_names() {
        let settings = Settings {
            models: vec![
                model_entry(" model-a ", &["low"], &["400K"]),
                model_entry("model-a", &["high"], &["1M"]),
                model_entry("   ", &["low"], &["400K"]),
                model_entry("model-b", &[], &["200K"]),
            ],
            selected_model: " model-b ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(
            normalized.models,
            vec![
                model_entry("model-a", &["low"], &["400K"]),
                model_entry("model-b", &[], &["200K"]),
            ]
        );
        assert_eq!(normalized.selected_model, "model-b");
    }

    #[test]
    fn validate_drops_invalid_efforts_and_context_windows() {
        let settings = Settings {
            models: vec![model_entry(
                "model-a",
                &["max", "ultra", "low", "max"],
                &["1M", "2M", "200K", "1M"],
            )],
            selected_model: "model-a".to_string(),
            selected_effort: "low".to_string(),
            selected_context_window: "1M".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(
            normalized.models,
            vec![model_entry("model-a", &["low", "max"], &["200K", "1M"])]
        );
        assert_eq!(normalized.selected_effort, "low");
        assert_eq!(normalized.selected_context_window, "1M");
    }

    #[test]
    fn validate_fills_default_context_window_when_empty_or_invalid() {
        let settings = Settings {
            models: vec![
                model_entry("model-a", &["low"], &[]),
                model_entry("model-b", &[], &["bogus"]),
            ],
            selected_model: "model-a".to_string(),
            selected_context_window: "".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.models[0].context_windows, vec!["400K"]);
        assert_eq!(normalized.models[1].context_windows, vec!["400K"]);
        assert_eq!(normalized.selected_context_window, "400K");
    }

    #[test]
    fn validate_falls_back_to_first_model_when_selected_missing() {
        let settings = Settings {
            models: vec![
                model_entry("model-a", &["low"], &["400K"]),
                model_entry("model-b", &["high"], &["1M"]),
            ],
            selected_model: "model-c".to_string(),
            selected_effort: "".to_string(),
            selected_context_window: "1M".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.selected_model, "model-a");
        // model-a only supports 400K, so 1M falls back to its default.
        assert_eq!(normalized.selected_context_window, "400K");
    }

    #[test]
    fn validate_clears_selected_effort_not_in_selected_model() {
        let settings = Settings {
            models: vec![model_entry("model-a", &["low"], &["400K"])],
            selected_model: "model-a".to_string(),
            selected_effort: "max".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.selected_effort, "");
    }

    #[test]
    fn validate_selected_context_window_fallback_order() {
        let without_default = Settings {
            models: vec![model_entry("model-a", &["low"], &["200K", "1M"])],
            selected_model: "model-a".to_string(),
            selected_context_window: "400K".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(without_default).expect("validate");
        assert_eq!(normalized.selected_context_window, "200K");

        let with_default = Settings {
            models: vec![model_entry("model-a", &["low"], &["1M", "400K", "200K"])],
            selected_model: "model-a".to_string(),
            selected_context_window: "bogus".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(with_default).expect("validate");
        assert_eq!(
            normalized.models[0].context_windows,
            vec!["200K", "400K", "1M"]
        );
        assert_eq!(normalized.selected_context_window, "400K");
    }

    #[test]
    fn validate_allows_empty_models_and_clears_selection() {
        let settings = Settings {
            models: vec![],
            selected_model: "ghost".to_string(),
            selected_effort: "high".to_string(),
            selected_context_window: "1M".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert!(normalized.models.is_empty());
        assert_eq!(normalized.selected_model, "");
        assert_eq!(normalized.selected_effort, "");
        assert_eq!(normalized.selected_context_window, "");
    }

    #[test]
    fn validate_trims_base_url() {
        let settings = Settings {
            base_url: "  https://api.example.com/v1  ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.base_url, "https://api.example.com/v1");
    }

    #[test]
    fn context_window_tokens_mapping() {
        assert_eq!(context_window_tokens("200K"), Some(200_000));
        assert_eq!(context_window_tokens("400K"), Some(400_000));
        assert_eq!(context_window_tokens("1M"), Some(1_000_000));
        assert_eq!(context_window_tokens(""), None);
        assert_eq!(context_window_tokens("2M"), None);
        assert_eq!(context_window_tokens("128000"), None);
    }
}
