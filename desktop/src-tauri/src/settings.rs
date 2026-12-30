use serde::{Deserialize, Serialize};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const APP_DIR_NAME: &str = "paper-ethical-reviewer";
pub const SETTINGS_FILE_NAME: &str = "settings.dat";
pub const VALID_EFFORTS: [&str; 5] = ["low", "medium", "high", "xhigh", "max"];
pub const VALID_CONTEXT_WINDOWS: [&str; 3] = ["200K", "400K", "1M"];
pub const DEFAULT_CONTEXT_WINDOW: &str = "400K";
pub const VALID_OCR_MODES: [&str; 3] = ["auto", "always", "local"];
pub const VALID_CLOUD_PROVIDERS: [&str; 2] = ["mineru", "paddleocr"];
pub const VALID_FALLBACK_PROVIDERS: [&str; 3] = ["", "mineru", "paddleocr"];
pub const DEFAULT_OCR_MODE: &str = "auto";
pub const DEFAULT_CLOUD_PROVIDER: &str = "mineru";
pub const DEFAULT_FALLBACK_PROVIDER: &str = "paddleocr";
pub const VALID_VISION_DPIS: [u32; 3] = [100, 150, 200];
pub const DEFAULT_VISION_DPI: u32 = 150;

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

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ModelEntry {
    pub name: String,
    #[serde(default)]
    pub efforts: Vec<String>,
    #[serde(default = "default_context_windows")]
    pub context_windows: Vec<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct MineruCred {
    #[serde(default)]
    pub token: String,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PaddleCred {
    #[serde(default)]
    pub api_key: String,
    #[serde(default)]
    pub url: String,
    #[serde(default)]
    pub model: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OcrConfig {
    #[serde(default = "default_ocr_mode")]
    pub mode: String,
    #[serde(default = "default_cloud_provider")]
    pub cloud_provider: String,
    #[serde(default = "default_fallback_provider")]
    pub fallback_provider: String,
    #[serde(default)]
    pub mineru: MineruCred,
    #[serde(default)]
    pub paddleocr: PaddleCred,
}

fn default_ocr_mode() -> String {
    DEFAULT_OCR_MODE.to_string()
}

fn default_cloud_provider() -> String {
    DEFAULT_CLOUD_PROVIDER.to_string()
}

fn default_fallback_provider() -> String {
    DEFAULT_FALLBACK_PROVIDER.to_string()
}

fn default_vision_enabled() -> bool {
    true
}

fn default_vision_dpi() -> u32 {
    DEFAULT_VISION_DPI
}

fn default_cache_dir_prompted() -> bool {
    true
}

impl Default for OcrConfig {
    fn default() -> Self {
        Self {
            mode: default_ocr_mode(),
            cloud_provider: default_cloud_provider(),
            fallback_provider: default_fallback_provider(),
            mineru: MineruCred::default(),
            paddleocr: PaddleCred::default(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Settings {
    #[serde(default)]
    pub base_url: String,
    #[serde(default)]
    pub api_key: String,
    #[serde(default)]
    pub models: Vec<ModelEntry>,
    #[serde(default)]
    pub selected_model: String,
    #[serde(default)]
    pub selected_effort: String,
    #[serde(default)]
    pub selected_context_window: String,
    #[serde(default)]
    pub max_tokens: String,
    #[serde(default)]
    pub ocr: OcrConfig,
    #[serde(default = "default_vision_enabled")]
    pub vision_enabled: bool,
    #[serde(default = "default_vision_dpi")]
    pub vision_dpi: u32,
    #[serde(default)]
    pub forensics_enabled: bool,
    #[serde(default)]
    pub forensics_vision_base_url: String,
    #[serde(default)]
    pub forensics_vision_model: String,
    #[serde(default)]
    pub cert_installed: bool,
    #[serde(default)]
    pub cache_dir: String,
    #[serde(default = "default_cache_dir_prompted")]
    pub cache_dir_prompted: bool,
    #[serde(default)]
    pub export_enabled: bool,
    #[serde(default)]
    pub export_dir: String,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            base_url: String::new(),
            api_key: String::new(),
            models: Vec::new(),
            selected_model: String::new(),
            selected_effort: String::new(),
            selected_context_window: String::new(),
            max_tokens: String::new(),
            ocr: OcrConfig::default(),
            vision_enabled: true,
            vision_dpi: DEFAULT_VISION_DPI,
            forensics_enabled: false,
            forensics_vision_base_url: String::new(),
            forensics_vision_model: String::new(),
            cert_installed: false,
            cache_dir: String::new(),
            cache_dir_prompted: false,
            export_enabled: false,
            export_dir: String::new(),
        }
    }
}

#[derive(Debug, Deserialize)]
struct LegacySettings {
    #[serde(default)]
    base_url: String,
    #[serde(default)]
    api_key: String,
    #[serde(default)]
    models: Vec<String>,
    #[serde(default)]
    selected_model: String,
    #[serde(default = "default_efforts")]
    supported_efforts: Vec<String>,
    #[serde(default)]
    selected_effort: String,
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

fn choice(value: &str, valid: &[&str], default: &str) -> String {
    let trimmed = value.trim();
    if valid.contains(&trimmed) {
        trimmed.to_string()
    } else {
        default.to_string()
    }
}

fn normalize_max_tokens(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(String::new());
    }
    match trimmed.parse::<u64>() {
        Ok(value) if value > 0 => Ok(value.to_string()),
        _ => Err("max_tokens 必须为空或正整数".to_string()),
    }
}

fn normalize_vision_dpi(value: u32) -> u32 {
    if VALID_VISION_DPIS.contains(&value) {
        value
    } else {
        DEFAULT_VISION_DPI
    }
}

fn normalize_ocr(ocr: OcrConfig) -> OcrConfig {
    OcrConfig {
        mode: choice(&ocr.mode, &VALID_OCR_MODES, DEFAULT_OCR_MODE),
        cloud_provider: choice(
            &ocr.cloud_provider,
            &VALID_CLOUD_PROVIDERS,
            DEFAULT_CLOUD_PROVIDER,
        ),
        fallback_provider: choice(
            &ocr.fallback_provider,
            &VALID_FALLBACK_PROVIDERS,
            DEFAULT_FALLBACK_PROVIDER,
        ),
        mineru: MineruCred {
            token: ocr.mineru.token,
        },
        paddleocr: PaddleCred {
            api_key: ocr.paddleocr.api_key,
            url: ocr.paddleocr.url.trim().to_string(),
            model: ocr.paddleocr.model.trim().to_string(),
        },
    }
}

pub fn validate_and_normalize(settings: Settings) -> Result<Settings, String> {
    let base_url = settings.base_url.trim().to_string();
    let api_key = settings.api_key;
    let max_tokens = normalize_max_tokens(&settings.max_tokens)?;
    let ocr = normalize_ocr(settings.ocr);
    let vision_enabled = settings.vision_enabled;
    let vision_dpi = normalize_vision_dpi(settings.vision_dpi);
    let forensics_enabled = settings.forensics_enabled;
    let forensics_vision_base_url = settings.forensics_vision_base_url.trim().to_string();
    let forensics_vision_model = settings.forensics_vision_model.trim().to_string();
    let cert_installed = settings.cert_installed;
    let cache_dir = settings.cache_dir.trim().to_string();
    let cache_dir_prompted = settings.cache_dir_prompted || !cache_dir.is_empty();
    let export_enabled = settings.export_enabled;
    let export_dir = settings.export_dir.trim().to_string();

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
        max_tokens,
        ocr,
        vision_enabled,
        vision_dpi,
        forensics_enabled,
        forensics_vision_base_url,
        forensics_vision_model,
        cert_installed,
        cache_dir,
        cache_dir_prompted,
        export_enabled,
        export_dir,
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
        max_tokens: String::new(),
        ocr: OcrConfig::default(),
        vision_enabled: true,
        vision_dpi: DEFAULT_VISION_DPI,
        forensics_enabled: false,
        forensics_vision_base_url: String::new(),
        forensics_vision_model: String::new(),
        cert_installed: false,
        cache_dir: String::new(),
        cache_dir_prompted: true,
        export_enabled: false,
        export_dir: String::new(),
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
    if let Ok(mut settings) = serde_json::from_str::<Settings>(&text) {
        // Old settings.dat files predate cache_dir: treat them as already prompted so
        // upgrading users are not interrupted by the first-launch dialog.
        let has_cache_key = serde_json::from_str::<serde_json::Value>(&text)
            .ok()
            .and_then(|value| {
                value
                    .as_object()
                    .map(|object| object.contains_key("cache_dir"))
            })
            .unwrap_or(false);
        if !has_cache_key {
            settings.cache_dir_prompted = true;
        }
        // Old settings.dat files predate export fields: serde defaults give
        // export_enabled=false / export_dir="".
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

pub fn import_certificate_at(settings_path: &Path, cert_path: &Path) -> Result<Settings, String> {
    let raw = fs::read(cert_path).map_err(|err| format!("读取证书文件失败：{err}"))?;
    let payload = crate::certificate::decrypt(&raw)?;
    let mut next =
        load_settings_from(settings_path).or_else(|_| ensure_settings_file(settings_path))?;
    crate::certificate::apply_payload(&mut next, &payload)?;
    save_settings_to(settings_path, &next)
}

pub fn uninstall_certificate_at(settings_path: &Path) -> Result<Settings, String> {
    let mut current =
        load_settings_from(settings_path).or_else(|_| ensure_settings_file(settings_path))?;
    current.cert_installed = false;
    save_settings_to(settings_path, &current)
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
        assert!(defaults.models.is_empty());
        assert_eq!(defaults.selected_model, "");
        assert_eq!(defaults.selected_effort, "");
        assert_eq!(defaults.selected_context_window, "");
        assert_eq!(defaults.max_tokens, "");
        assert_eq!(defaults.ocr, OcrConfig::default());
        assert_eq!(defaults.ocr.mode, "auto");
        assert_eq!(defaults.ocr.cloud_provider, "mineru");
        assert_eq!(defaults.ocr.fallback_provider, "paddleocr");
        assert_eq!(defaults.ocr.mineru.token, "");
        assert_eq!(defaults.ocr.paddleocr.api_key, "");
        assert_eq!(defaults.ocr.paddleocr.url, "");
        assert_eq!(defaults.ocr.paddleocr.model, "");
        assert!(defaults.vision_enabled);
        assert_eq!(defaults.vision_dpi, 150);
        assert!(!defaults.forensics_enabled);
        assert_eq!(defaults.forensics_vision_base_url, "");
        assert_eq!(defaults.forensics_vision_model, "");
        assert!(!defaults.cert_installed);
        assert_eq!(defaults.cache_dir, "");
        assert!(!defaults.cache_dir_prompted);
        assert!(!defaults.export_enabled);
        assert_eq!(defaults.export_dir, "");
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
            max_tokens: "16000".to_string(),
            ocr: OcrConfig {
                mode: "local".to_string(),
                cloud_provider: "paddleocr".to_string(),
                fallback_provider: String::new(),
                mineru: MineruCred {
                    token: "dummy-token".to_string(),
                },
                paddleocr: PaddleCred {
                    api_key: "dummy-key".to_string(),
                    url: "https://paddle.example".to_string(),
                    model: "ocr-model".to_string(),
                },
            },
            vision_enabled: false,
            vision_dpi: 200,
            forensics_enabled: true,
            forensics_vision_base_url: "https://vision.example/v1".to_string(),
            forensics_vision_model: "vision-model".to_string(),
            cert_installed: true,
            cache_dir: r"E:\cache-test".to_string(),
            cache_dir_prompted: true,
            export_enabled: true,
            export_dir: r"E:\exports".to_string(),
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
        assert_eq!(migrated.max_tokens, "");
        assert_eq!(migrated.ocr, OcrConfig::default());
        assert!(migrated.vision_enabled);
        assert_eq!(migrated.vision_dpi, 150);
        assert!(!migrated.forensics_enabled);
        assert_eq!(migrated.forensics_vision_base_url, "");
        assert_eq!(migrated.forensics_vision_model, "");
        assert!(!migrated.cert_installed);
        assert_eq!(migrated.cache_dir, "");
        assert!(migrated.cache_dir_prompted);
        assert!(!migrated.export_enabled);
        assert_eq!(migrated.export_dir, "");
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
        assert!(loaded.models.is_empty());
        assert_eq!(loaded.selected_model, "");
        assert_eq!(loaded.selected_context_window, "");
        assert_eq!(loaded.ocr, OcrConfig::default());
        assert!(loaded.vision_enabled);
        assert_eq!(loaded.vision_dpi, 150);
        assert!(!loaded.forensics_enabled);
        assert_eq!(loaded.forensics_vision_base_url, "");
        assert_eq!(loaded.forensics_vision_model, "");
        assert!(!loaded.cert_installed);
        assert_eq!(loaded.cache_dir, "");
        assert!(loaded.cache_dir_prompted);
        assert!(!loaded.export_enabled);
        assert_eq!(loaded.export_dir, "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_old_settings_without_max_tokens_defaults_empty() {
        let dir = temp_dir("old-no-max-tokens");
        let path = dir.join(SETTINGS_FILE_NAME);
        let old_json = r#"{
            "base_url": "https://old.example/v1",
            "api_key": "sk-test-old-secret",
            "selected_model": "model-a"
        }"#;
        write_plain_settings(&path, old_json);

        let loaded = load_settings_from(&path).expect("load old settings");
        assert_eq!(loaded.max_tokens, "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_max_tokens_accepts_blank_and_positive_integer() {
        let blank = Settings {
            max_tokens: "   ".to_string(),
            ..Settings::default()
        };
        assert_eq!(validate_and_normalize(blank).expect("blank").max_tokens, "");

        let empty = Settings::default();
        assert_eq!(validate_and_normalize(empty).expect("empty").max_tokens, "");

        let positive = Settings {
            max_tokens: " 16000 ".to_string(),
            ..Settings::default()
        };
        assert_eq!(
            validate_and_normalize(positive)
                .expect("positive")
                .max_tokens,
            "16000"
        );

        let boundary = Settings {
            max_tokens: "393216".to_string(),
            ..Settings::default()
        };
        assert_eq!(
            validate_and_normalize(boundary)
                .expect("boundary")
                .max_tokens,
            "393216"
        );
    }

    #[test]
    fn validate_max_tokens_rejects_non_positive_or_non_integer() {
        for invalid in ["0", "-1", "abc", "1.5", "1 6000", "1e4", "+0"] {
            let settings = Settings {
                max_tokens: invalid.to_string(),
                ..Settings::default()
            };
            let err = validate_and_normalize(settings)
                .expect_err(&format!("max_tokens {invalid:?} must fail"));
            assert_eq!(err, "max_tokens 必须为空或正整数");
        }
        let dir = temp_dir("max-tokens-invalid-save");
        let path = dir.join(SETTINGS_FILE_NAME);
        let settings = Settings {
            max_tokens: "0".to_string(),
            ..Settings::default()
        };
        assert!(save_settings_to(&path, &settings).is_err());
        assert!(!path.exists());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn save_and_load_preserves_max_tokens() {
        let dir = temp_dir("max-tokens-roundtrip");
        let path = dir.join(SETTINGS_FILE_NAME);
        let settings = Settings {
            max_tokens: " 32000 ".to_string(),
            ..Settings::default()
        };
        let saved = save_settings_to(&path, &settings).expect("save settings");
        assert_eq!(saved.max_tokens, "32000");
        let loaded = load_settings_from(&path).expect("load settings");
        assert_eq!(loaded.max_tokens, "32000");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn import_certificate_keeps_max_tokens() {
        let dir = temp_dir("cert-keep-max-tokens");
        let path = dir.join(SETTINGS_FILE_NAME);
        let existing = Settings {
            max_tokens: "16000".to_string(),
            ..Settings::default()
        };
        save_settings_to(&path, &existing).expect("seed settings");

        let imported = import_certificate_at(&path, &fixture_cert_path()).expect("import");
        assert_eq!(imported.max_tokens, "16000");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_old_settings_without_export_fields_uses_defaults() {
        let dir = temp_dir("old-no-export");
        let path = dir.join(SETTINGS_FILE_NAME);
        let old_json = r#"{
            "base_url": "https://old.example/v1",
            "api_key": "sk-test-old-secret",
            "cache_dir": "",
            "cache_dir_prompted": true
        }"#;
        write_plain_settings(&path, old_json);

        let loaded = load_settings_from(&path).expect("load old settings");
        assert!(!loaded.export_enabled);
        assert_eq!(loaded.export_dir, "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_trims_export_dir_and_keeps_toggle() {
        let trimmed = Settings {
            export_enabled: true,
            export_dir: r"  E:\exports  ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(trimmed).expect("validate");
        assert!(normalized.export_enabled);
        assert_eq!(normalized.export_dir, r"E:\exports");

        let blank = Settings {
            export_enabled: true,
            export_dir: "   ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(blank).expect("validate");
        assert!(normalized.export_enabled);
        assert_eq!(normalized.export_dir, "");
    }

    #[test]
    fn load_old_settings_without_vision_fields_fills_defaults() {
        let dir = temp_dir("old-no-vision");
        let path = dir.join(SETTINGS_FILE_NAME);
        let old_json = r#"{
            "base_url": "https://old.example/v1",
            "api_key": "sk-test-old-secret",
            "models": [
                {"name": "model-a", "efforts": ["low"], "context_windows": ["400K"]}
            ],
            "selected_model": "model-a",
            "selected_effort": "low",
            "selected_context_window": "400K",
            "ocr": {
                "mode": "auto",
                "cloud_provider": "mineru",
                "fallback_provider": "paddleocr",
                "mineru": {"token": ""},
                "paddleocr": {"api_key": "", "url": "", "model": ""}
            },
            "cert_installed": false
        }"#;
        write_plain_settings(&path, old_json);

        let loaded = load_settings_from(&path).expect("load old settings");
        assert_eq!(loaded.selected_model, "model-a");
        assert!(loaded.vision_enabled);
        assert_eq!(loaded.vision_dpi, 150);
        assert!(!loaded.forensics_enabled);
        assert_eq!(loaded.forensics_vision_base_url, "");
        assert_eq!(loaded.forensics_vision_model, "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_trims_forensics_vision_fields_and_keeps_toggle() {
        let settings = Settings {
            forensics_enabled: true,
            forensics_vision_base_url: "  https://vision.example/v1  ".to_string(),
            forensics_vision_model: "  vision-model  ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert!(normalized.forensics_enabled);
        assert_eq!(
            normalized.forensics_vision_base_url,
            "https://vision.example/v1"
        );
        assert_eq!(normalized.forensics_vision_model, "vision-model");

        let blank = Settings {
            forensics_vision_base_url: "   ".to_string(),
            forensics_vision_model: "  ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(blank).expect("validate");
        assert!(!normalized.forensics_enabled);
        assert_eq!(normalized.forensics_vision_base_url, "");
        assert_eq!(normalized.forensics_vision_model, "");
    }

    #[test]
    fn load_settings_without_forensics_fields_keeps_disabled() {
        let dir = temp_dir("no-forensics");
        let path = dir.join(SETTINGS_FILE_NAME);
        let old_json = r#"{
            "base_url": "https://old.example/v1",
            "api_key": "sk-test-old-secret",
            "vision_enabled": true,
            "vision_dpi": 150,
            "cert_installed": false
        }"#;
        write_plain_settings(&path, old_json);

        let loaded = load_settings_from(&path).expect("load old settings");
        assert!(!loaded.forensics_enabled);
        assert_eq!(loaded.forensics_vision_base_url, "");
        assert_eq!(loaded.forensics_vision_model, "");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_vision_dpi_keeps_valid_and_falls_back_to_default() {
        for valid in [100, 150, 200] {
            let settings = Settings {
                vision_dpi: valid,
                vision_enabled: false,
                ..Settings::default()
            };
            let normalized = validate_and_normalize(settings).expect("validate");
            assert_eq!(normalized.vision_dpi, valid);
            assert!(!normalized.vision_enabled);
        }
        for invalid in [0, 72, 96, 300, 600] {
            let settings = Settings {
                vision_dpi: invalid,
                ..Settings::default()
            };
            let normalized = validate_and_normalize(settings).expect("validate");
            assert_eq!(normalized.vision_dpi, 150);
            assert!(normalized.vision_enabled);
        }
        let dir = temp_dir("vision-save-normalize");
        let path = dir.join(SETTINGS_FILE_NAME);
        let saved = save_settings_to(
            &path,
            &Settings {
                vision_enabled: false,
                vision_dpi: 250,
                ..Settings::default()
            },
        )
        .expect("save");
        assert!(!saved.vision_enabled);
        assert_eq!(saved.vision_dpi, 150);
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

    #[test]
    fn default_settings_require_cache_dir_prompt() {
        let defaults = Settings::default();
        assert_eq!(defaults.cache_dir, "");
        assert!(!defaults.cache_dir_prompted);
    }

    #[test]
    fn load_old_json_without_cache_dir_marks_prompted() {
        let dir = temp_dir("old-no-cache-dir");
        let path = dir.join(SETTINGS_FILE_NAME);
        let old_json = r#"{
            "base_url": "https://old.example/v1",
            "api_key": "sk-test-old-secret",
            "models": [
                {"name": "model-a", "efforts": ["low"], "context_windows": ["400K"]}
            ],
            "selected_model": "model-a",
            "selected_effort": "low",
            "selected_context_window": "400K",
            "vision_enabled": true,
            "vision_dpi": 150,
            "forensics_enabled": false,
            "forensics_vision_base_url": "",
            "forensics_vision_model": "",
            "cert_installed": false
        }"#;
        write_plain_settings(&path, old_json);

        let loaded = load_settings_from(&path).expect("load old settings");
        assert_eq!(loaded.cache_dir, "");
        assert!(loaded.cache_dir_prompted);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn load_json_with_cache_dir_key_respects_prompt_flag() {
        let dir = temp_dir("cache-key-present");
        let path = dir.join(SETTINGS_FILE_NAME);
        write_plain_settings(&path, r#"{"cache_dir": "", "cache_dir_prompted": false}"#);
        let loaded = load_settings_from(&path).expect("load new settings");
        assert_eq!(loaded.cache_dir, "");
        assert!(!loaded.cache_dir_prompted);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn ensure_new_settings_file_keeps_cache_prompt_false() {
        let dir = temp_dir("ensure-cache-prompt");
        let path = dir.join(SETTINGS_FILE_NAME);
        let created = ensure_settings_file(&path).expect("ensure settings");
        assert!(!created.cache_dir_prompted);
        let reloaded = load_settings_from(&path).expect("reload settings");
        assert_eq!(reloaded.cache_dir, "");
        assert!(!reloaded.cache_dir_prompted);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn save_and_load_preserves_cache_dir_and_marks_prompted() {
        let dir = temp_dir("cache-dir-roundtrip");
        let path = dir.join(SETTINGS_FILE_NAME);
        let settings = Settings {
            cache_dir: r"E:\cache-test".to_string(),
            ..Settings::default()
        };
        let saved = save_settings_to(&path, &settings).expect("save settings");
        assert_eq!(saved.cache_dir, r"E:\cache-test");
        assert!(saved.cache_dir_prompted);
        let loaded = load_settings_from(&path).expect("load settings");
        assert_eq!(loaded.cache_dir, r"E:\cache-test");
        assert!(loaded.cache_dir_prompted);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_trims_cache_dir_and_derives_prompt_flag() {
        let trimmed = Settings {
            cache_dir: r"  E:\cache-test  ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(trimmed).expect("validate");
        assert_eq!(normalized.cache_dir, r"E:\cache-test");
        assert!(normalized.cache_dir_prompted);

        let blank = Settings {
            cache_dir: "   ".to_string(),
            ..Settings::default()
        };
        let normalized = validate_and_normalize(blank).expect("validate");
        assert_eq!(normalized.cache_dir, "");
        assert!(!normalized.cache_dir_prompted);

        let prompted_without_dir = Settings {
            cache_dir: String::new(),
            cache_dir_prompted: true,
            ..Settings::default()
        };
        let normalized = validate_and_normalize(prompted_without_dir).expect("validate");
        assert_eq!(normalized.cache_dir, "");
        assert!(normalized.cache_dir_prompted);
    }

    #[test]
    fn import_certificate_keeps_cache_dir_settings() {
        let dir = temp_dir("cert-keep-cache");
        let path = dir.join(SETTINGS_FILE_NAME);
        let existing = Settings {
            base_url: "https://old.example/v1".to_string(),
            cache_dir: r"D:\paper-review-cache".to_string(),
            cache_dir_prompted: true,
            ..Settings::default()
        };
        save_settings_to(&path, &existing).expect("seed settings");

        let imported = import_certificate_at(&path, &fixture_cert_path()).expect("import");
        assert!(imported.cert_installed);
        assert_eq!(imported.cache_dir, r"D:\paper-review-cache");
        assert!(imported.cache_dir_prompted);
        let reloaded = load_settings_from(&path).expect("reload");
        assert_eq!(reloaded.cache_dir, r"D:\paper-review-cache");
        assert!(reloaded.cache_dir_prompted);
        let _ = fs::remove_dir_all(&dir);
    }

    fn fixture_cert_path() -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/cert-sample.cert")
    }

    #[test]
    fn validate_trims_ocr_choices_and_paddle_fields() {
        let settings = Settings {
            ocr: OcrConfig {
                mode: " always ".to_string(),
                cloud_provider: " paddleocr ".to_string(),
                fallback_provider: " mineru ".to_string(),
                mineru: MineruCred {
                    token: " tok ".to_string(),
                },
                paddleocr: PaddleCred {
                    api_key: " key ".to_string(),
                    url: "  https://ocr.example/v1  ".to_string(),
                    model: "  ocr-model  ".to_string(),
                },
            },
            ..Settings::default()
        };
        let normalized = validate_and_normalize(settings).expect("validate");
        assert_eq!(normalized.ocr.mode, "always");
        assert_eq!(normalized.ocr.cloud_provider, "paddleocr");
        assert_eq!(normalized.ocr.fallback_provider, "mineru");
        assert_eq!(normalized.ocr.mineru.token, " tok ");
        assert_eq!(normalized.ocr.paddleocr.api_key, " key ");
        assert_eq!(normalized.ocr.paddleocr.url, "https://ocr.example/v1");
        assert_eq!(normalized.ocr.paddleocr.model, "ocr-model");
    }

    #[test]
    fn validate_ocr_falls_back_on_invalid_and_keeps_empty_fallback() {
        let invalid = Settings {
            ocr: OcrConfig {
                mode: "bogus".to_string(),
                cloud_provider: "azure".to_string(),
                fallback_provider: "notreal".to_string(),
                ..OcrConfig::default()
            },
            ..Settings::default()
        };
        let normalized = validate_and_normalize(invalid).expect("validate");
        assert_eq!(normalized.ocr.mode, "auto");
        assert_eq!(normalized.ocr.cloud_provider, "mineru");
        assert_eq!(normalized.ocr.fallback_provider, "paddleocr");

        let disabled = Settings {
            ocr: OcrConfig {
                fallback_provider: String::new(),
                ..OcrConfig::default()
            },
            ..Settings::default()
        };
        let normalized = validate_and_normalize(disabled).expect("validate");
        assert_eq!(normalized.ocr.fallback_provider, "");
    }

    #[test]
    fn import_certificate_merges_persists_and_marks_installed() {
        let dir = temp_dir("cert-import");
        let path = dir.join(SETTINGS_FILE_NAME);
        let existing = Settings {
            base_url: "https://old.example/v1".to_string(),
            api_key: "sk-old-secret".to_string(),
            models: vec![model_entry("old-model", &["low"], &["200K"])],
            selected_model: "old-model".to_string(),
            selected_context_window: "200K".to_string(),
            ..Settings::default()
        };
        save_settings_to(&path, &existing).expect("seed settings");

        let imported = import_certificate_at(&path, &fixture_cert_path()).expect("import");
        assert!(imported.cert_installed);
        assert_eq!(imported.base_url, "https://example.invalid");
        assert_eq!(imported.api_key, "sk-dummy-cert");
        assert_eq!(
            imported.models,
            vec![model_entry("demo-model", &["low", "high"], &["400K"])]
        );
        assert_eq!(imported.selected_model, "demo-model");
        assert_eq!(imported.selected_effort, "low");
        assert_eq!(imported.selected_context_window, "400K");
        assert_eq!(imported.ocr.mode, "auto");
        assert_eq!(imported.ocr.cloud_provider, "mineru");
        assert_eq!(imported.ocr.fallback_provider, "paddleocr");
        assert_eq!(imported.ocr.mineru.token, "dummy-mineru-token");
        assert_eq!(imported.ocr.paddleocr.api_key, "dummy-paddleocr-key");
        assert_eq!(imported.ocr.paddleocr.url, "https://example.invalid/paddle");
        assert_eq!(imported.ocr.paddleocr.model, "demo-ocr-model");

        let reloaded = load_settings_from(&path).expect("reload");
        assert_eq!(reloaded, imported);
        let raw = fs::read(&path).expect("read ciphertext");
        assert!(!raw
            .windows(b"sk-dummy-cert".len())
            .any(|window| window == b"sk-dummy-cert"));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn import_certificate_failure_keeps_existing_settings() {
        let dir = temp_dir("cert-import-fail");
        let path = dir.join(SETTINGS_FILE_NAME);
        let existing = Settings {
            base_url: "https://keep.example/v1".to_string(),
            api_key: "sk-keep-secret".to_string(),
            ..Settings::default()
        };
        save_settings_to(&path, &existing).expect("seed settings");
        let before = fs::read(&path).expect("read before");

        let bad_cert = dir.join("bad.cert");
        fs::write(&bad_cert, b"PERCERT\x01not-a-real-cert").expect("write bad cert");
        assert!(import_certificate_at(&path, &bad_cert).is_err());
        assert!(import_certificate_at(&path, &dir.join("missing.cert")).is_err());

        let after = fs::read(&path).expect("read after");
        assert_eq!(before, after);
        assert_eq!(load_settings_from(&path).expect("reload"), existing);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn uninstall_certificate_keeps_values_and_unlocks() {
        let dir = temp_dir("cert-uninstall");
        let path = dir.join(SETTINGS_FILE_NAME);
        let imported = import_certificate_at(&path, &fixture_cert_path()).expect("import");
        assert!(imported.cert_installed);

        let uninstalled = uninstall_certificate_at(&path).expect("uninstall");
        assert!(!uninstalled.cert_installed);
        assert_eq!(uninstalled.base_url, imported.base_url);
        assert_eq!(uninstalled.api_key, imported.api_key);
        assert_eq!(uninstalled.models, imported.models);
        assert_eq!(uninstalled.selected_model, imported.selected_model);
        assert_eq!(
            uninstalled.selected_context_window,
            imported.selected_context_window
        );
        assert_eq!(uninstalled.ocr, imported.ocr);

        let reloaded = load_settings_from(&path).expect("reload");
        assert_eq!(reloaded, uninstalled);
        let _ = fs::remove_dir_all(&dir);
    }
}
