use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const APP_DIR_NAME: &str = "paper-ethical-reviewer";
pub const SETTINGS_FILE_NAME: &str = "settings.dat";
pub const VALID_EFFORTS: [&str; 5] = ["low", "medium", "high", "xhigh", "max"];
pub const DEFAULT_MODEL: &str = "DeepSeek-V4.1-Flash-1214";

fn default_models() -> Vec<String> {
    vec![DEFAULT_MODEL.to_string()]
}

fn default_selected_model() -> String {
    DEFAULT_MODEL.to_string()
}

fn default_efforts() -> Vec<String> {
    VALID_EFFORTS
        .iter()
        .map(|effort| (*effort).to_string())
        .collect()
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Settings {
    #[serde(default)]
    pub base_url: String,
    #[serde(default)]
    pub api_key: String,
    #[serde(default = "default_models")]
    pub models: Vec<String>,
    #[serde(default = "default_selected_model")]
    pub selected_model: String,
    #[serde(default = "default_efforts")]
    pub supported_efforts: Vec<String>,
    #[serde(default)]
    pub selected_effort: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            base_url: String::new(),
            api_key: String::new(),
            models: default_models(),
            selected_model: default_selected_model(),
            supported_efforts: default_efforts(),
            selected_effort: String::new(),
        }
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

pub fn validate_and_normalize(settings: Settings) -> Result<Settings, String> {
    let base_url = settings.base_url.trim().to_string();
    let api_key = settings.api_key;

    let mut models: Vec<String> = Vec::new();
    for model in &settings.models {
        let trimmed = model.trim();
        if !trimmed.is_empty() && !models.iter().any(|existing| existing == trimmed) {
            models.push(trimmed.to_string());
        }
    }
    if models.is_empty() {
        return Err("支持的模型列表不能为空".to_string());
    }

    let selected_model = settings.selected_model.trim().to_string();
    if selected_model.is_empty() {
        return Err("当前模型不能为空".to_string());
    }
    if !models.contains(&selected_model) {
        models.push(selected_model.clone());
    }

    let mut supported: Vec<String> = Vec::new();
    for effort in &settings.supported_efforts {
        let trimmed = effort.trim();
        if !VALID_EFFORTS.contains(&trimmed) {
            return Err(format!("不支持的 reasoning effort 档位：{trimmed}"));
        }
        if !supported.iter().any(|existing| existing == trimmed) {
            supported.push(trimmed.to_string());
        }
    }
    let supported_efforts: Vec<String> = VALID_EFFORTS
        .iter()
        .filter(|effort| supported.iter().any(|value| value == **effort))
        .map(|effort| (*effort).to_string())
        .collect();

    let selected_effort = settings.selected_effort.trim().to_string();
    if !selected_effort.is_empty() && !supported_efforts.contains(&selected_effort) {
        return Err(format!(
            "本次 reasoning effort 档位 {selected_effort} 不在支持档位中"
        ));
    }

    Ok(Settings {
        base_url,
        api_key,
        models,
        selected_model,
        supported_efforts,
        selected_effort,
    })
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
    serde_json::from_str::<Settings>(&text).map_err(|_| "设置内容不是有效的 JSON".to_string())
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

    #[test]
    fn default_settings_match_contract() {
        let defaults = Settings::default();
        assert_eq!(defaults.base_url, "");
        assert_eq!(defaults.api_key, "");
        assert_eq!(defaults.models, vec![DEFAULT_MODEL.to_string()]);
        assert_eq!(defaults.selected_model, DEFAULT_MODEL);
        assert_eq!(
            defaults.supported_efforts,
            vec!["low", "medium", "high", "xhigh", "max"]
        );
        assert_eq!(defaults.selected_effort, "");
    }

    #[test]
    fn save_and_load_roundtrip() {
        let dir = temp_dir("roundtrip");
        let path = dir.join(SETTINGS_FILE_NAME);
        let settings = Settings {
            base_url: "https://api.example.com/v1".to_string(),
            api_key: "sk-test-roundtrip-secret".to_string(),
            models: vec!["model-a".to_string(), "model-b".to_string()],
            selected_model: "model-b".to_string(),
            supported_efforts: vec!["low".to_string(), "high".to_string()],
            selected_effort: "high".to_string(),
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
    fn validate_rejects_empty_models() {
        let settings = Settings {
            models: vec!["  ".to_string(), String::new()],
            ..Settings::default()
        };
        let error = validate_and_normalize(settings).expect_err("must reject empty models");
        assert!(error.contains("模型"));
    }

    #[test]
    fn validate_adds_selected_model_to_models() {
        let settings = Settings {
            models: vec![" model-a ".to_string(), "model-a".to_string()],
            selected_model: " model-c ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.models, vec!["model-a", "model-c"]);
        assert_eq!(normalized.selected_model, "model-c");
    }

    #[test]
    fn validate_rejects_invalid_effort() {
        let settings = Settings {
            supported_efforts: vec!["low".to_string(), "ultra".to_string()],
            ..Settings::default()
        };
        let error = validate_and_normalize(settings).expect_err("must reject invalid effort");
        assert!(error.contains("ultra"));
    }

    #[test]
    fn validate_rejects_selected_effort_outside_supported() {
        let settings = Settings {
            supported_efforts: vec!["low".to_string(), "high".to_string()],
            selected_effort: "max".to_string(),
            ..Settings::default()
        };
        let error = validate_and_normalize(settings).expect_err("must reject selected effort");
        assert!(error.contains("max"));
    }

    #[test]
    fn validate_orders_and_dedups_efforts() {
        let settings = Settings {
            supported_efforts: vec![
                "max".to_string(),
                "low".to_string(),
                "max".to_string(),
                "medium".to_string(),
            ],
            selected_effort: "".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.supported_efforts, vec!["low", "medium", "max"]);
    }
}
