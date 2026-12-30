use crate::settings::{self, Settings};
use serde_json::Value;
use std::env;
use std::ffi::{OsStr, OsString};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

pub const CLI_ENV_OVERRIDE: &str = "PAPER_REVIEW_CLI";
pub const CLI_EXE_NAME: &str = "paper-review.exe";
pub const ENV_BASE_URL: &str = "PAPER_REVIEW_LLM_BASE_URL";
pub const ENV_API_KEY: &str = "PAPER_REVIEW_LLM_API_KEY";
pub const ENV_MODEL: &str = "PAPER_REVIEW_LLM_MODEL";
pub const ENV_REASONING_EFFORT: &str = "PAPER_REVIEW_LLM_REASONING_EFFORT";
pub const ENV_CONTEXT_WINDOW: &str = "PAPER_REVIEW_LLM_CONTEXT_WINDOW";
pub const ENV_MAX_TOKENS: &str = "PAPER_REVIEW_LLM_MAX_TOKENS";
pub const ENV_OCR_MODE: &str = "PAPER_REVIEW_OCR_MODE";
pub const ENV_OCR_CLOUD_PROVIDER: &str = "PAPER_REVIEW_OCR_CLOUD_PROVIDER";
pub const ENV_OCR_FALLBACK_PROVIDER: &str = "PAPER_REVIEW_OCR_FALLBACK_PROVIDER";
pub const ENV_OCR_MINERU_TOKEN: &str = "PAPER_REVIEW_OCR_MINERU_TOKEN";
pub const ENV_OCR_PADDLEOCR_API_KEY: &str = "PAPER_REVIEW_OCR_PADDLEOCR_API_KEY";
pub const ENV_OCR_PADDLEOCR_URL: &str = "PAPER_REVIEW_OCR_PADDLEOCR_URL";
pub const ENV_OCR_PADDLEOCR_MODEL: &str = "PAPER_REVIEW_OCR_PADDLEOCR_MODEL";
pub const ENV_VISION_ENABLED: &str = "PAPER_REVIEW_VISION_ENABLED";
pub const ENV_VISION_DPI: &str = "PAPER_REVIEW_VISION_DPI";
pub const ENV_FORENSICS_ENABLED: &str = "PAPER_REVIEW_FORENSICS_ENABLED";
pub const ENV_FORENSICS_VISION_BASE_URL: &str = "PAPER_REVIEW_FORENSICS_VISION_BASE_URL";
pub const ENV_FORENSICS_VISION_MODEL: &str = "PAPER_REVIEW_FORENSICS_VISION_MODEL";
pub const ENV_CACHE_DIR: &str = "PAPER_REVIEW_CACHE";
pub const OCR_FALLBACK_DISABLED: &str = "none";
#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

pub fn find_cli() -> Result<PathBuf, String> {
    if let Some(value) = env::var_os(CLI_ENV_OVERRIDE) {
        let candidate = PathBuf::from(value);
        if candidate.is_file() {
            return Ok(candidate);
        }
    }

    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join(CLI_EXE_NAME);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }

    let mut roots: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            roots.push(dir.to_path_buf());
        }
    }
    if let Ok(cwd) = env::current_dir() {
        roots.push(cwd);
    }

    for root in roots {
        for ancestor in root.ancestors() {
            let candidate = dev_cli_path(ancestor);
            if candidate.is_file() {
                return Ok(candidate);
            }
        }
    }

    Err(format!(
        "未找到 paper-review CLI：请设置环境变量 {CLI_ENV_OVERRIDE}，或将 {CLI_EXE_NAME} 放在应用同目录 / 仓库 .pixi/envs/default/Scripts/ 下"
    ))
}

fn dev_cli_path(root: &Path) -> PathBuf {
    root.join(".pixi")
        .join("envs")
        .join("default")
        .join("Scripts")
        .join(CLI_EXE_NAME)
}

pub fn reports_dir() -> Result<PathBuf, String> {
    Ok(settings::app_data_dir()?.join("reports"))
}

pub fn extract_output_path(reports_dir: &Path, pdf: &Path) -> PathBuf {
    let mut file_name = pdf
        .file_stem()
        .map(OsStr::to_os_string)
        .unwrap_or_else(|| OsString::from("paper"));
    file_name.push(".md");
    reports_dir.join("extract").join(file_name)
}

pub fn extract_args(pdf: &Path, reports_dir: &Path) -> Vec<OsString> {
    vec![
        OsString::from("extract"),
        pdf.as_os_str().to_os_string(),
        OsString::from("--out"),
        extract_output_path(reports_dir, pdf).into_os_string(),
    ]
}

pub fn review_args(path: &Path, reports_dir: &Path) -> Vec<OsString> {
    vec![
        OsString::from("review"),
        path.as_os_str().to_os_string(),
        OsString::from("--out"),
        reports_dir.as_os_str().to_os_string(),
        OsString::from("--events"),
        OsString::from("-"),
    ]
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InputKind {
    File,
    Dir,
    Missing,
}

impl InputKind {
    pub fn as_str(self) -> &'static str {
        match self {
            InputKind::File => "file",
            InputKind::Dir => "dir",
            InputKind::Missing => "missing",
        }
    }
}

pub fn input_kind(path: &Path) -> InputKind {
    match std::fs::metadata(path) {
        Ok(meta) if meta.is_dir() => InputKind::Dir,
        Ok(_) => InputKind::File,
        Err(_) => InputKind::Missing,
    }
}

pub fn path_kind_str(path: &Path) -> &'static str {
    input_kind(path).as_str()
}

pub fn export_args(kind: InputKind, settings: &Settings) -> Vec<OsString> {
    if !settings.export_enabled {
        return Vec::new();
    }
    match kind {
        InputKind::Dir => vec![OsString::from("--export-in-place")],
        InputKind::File | InputKind::Missing => {
            let dir = settings.export_dir.trim();
            if dir.is_empty() {
                Vec::new()
            } else {
                vec![OsString::from("--export-dir"), OsString::from(dir)]
            }
        }
    }
}

pub fn review_args_with_export(
    path: &Path,
    reports_dir: &Path,
    settings: &Settings,
) -> Vec<OsString> {
    let mut args = review_args(path, reports_dir);
    args.extend(export_args(input_kind(path), settings));
    args
}

fn push_non_empty(vars: &mut Vec<(String, String)>, name: &str, value: &str) {
    if !value.trim().is_empty() {
        vars.push((name.to_string(), value.to_string()));
    }
}

pub fn session_env(settings: &Settings) -> Vec<(String, String)> {
    let mut vars = vec![
        ("PYTHONUTF8".to_string(), "1".to_string()),
        ("PYTHONIOENCODING".to_string(), "utf-8".to_string()),
    ];
    push_non_empty(&mut vars, ENV_BASE_URL, &settings.base_url);
    push_non_empty(&mut vars, ENV_API_KEY, &settings.api_key);
    push_non_empty(&mut vars, ENV_MODEL, &settings.selected_model);
    push_non_empty(&mut vars, ENV_REASONING_EFFORT, &settings.selected_effort);
    if let Some(tokens) = settings::context_window_tokens(&settings.selected_context_window) {
        vars.push((ENV_CONTEXT_WINDOW.to_string(), tokens.to_string()));
    }
    push_non_empty(&mut vars, ENV_MAX_TOKENS, &settings.max_tokens);
    push_non_empty(&mut vars, ENV_OCR_MODE, &settings.ocr.mode);
    push_non_empty(
        &mut vars,
        ENV_OCR_CLOUD_PROVIDER,
        &settings.ocr.cloud_provider,
    );
    push_non_empty(&mut vars, ENV_OCR_MINERU_TOKEN, &settings.ocr.mineru.token);
    push_non_empty(
        &mut vars,
        ENV_OCR_PADDLEOCR_API_KEY,
        &settings.ocr.paddleocr.api_key,
    );
    push_non_empty(
        &mut vars,
        ENV_OCR_PADDLEOCR_URL,
        &settings.ocr.paddleocr.url,
    );
    push_non_empty(
        &mut vars,
        ENV_OCR_PADDLEOCR_MODEL,
        &settings.ocr.paddleocr.model,
    );
    let fallback = settings.ocr.fallback_provider.trim();
    let fallback_value = if fallback.is_empty() {
        OCR_FALLBACK_DISABLED
    } else {
        fallback
    };
    vars.push((
        ENV_OCR_FALLBACK_PROVIDER.to_string(),
        fallback_value.to_string(),
    ));
    let vision_enabled = if settings.vision_enabled {
        "true"
    } else {
        "false"
    };
    push_non_empty(&mut vars, ENV_VISION_ENABLED, vision_enabled);
    push_non_empty(&mut vars, ENV_VISION_DPI, &settings.vision_dpi.to_string());
    let forensics_enabled = if settings.forensics_enabled {
        "true"
    } else {
        "false"
    };
    push_non_empty(&mut vars, ENV_FORENSICS_ENABLED, forensics_enabled);
    push_non_empty(
        &mut vars,
        ENV_FORENSICS_VISION_BASE_URL,
        &settings.forensics_vision_base_url,
    );
    push_non_empty(
        &mut vars,
        ENV_FORENSICS_VISION_MODEL,
        &settings.forensics_vision_model,
    );
    push_non_empty(&mut vars, ENV_CACHE_DIR, &settings.cache_dir);
    vars
}

fn build_command(cli: &Path, args: &[OsString], settings: &Settings) -> Command {
    let mut command = Command::new(cli);
    command.args(args);
    for (key, value) in session_env(settings) {
        command.env(key, value);
    }
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    command
}

pub fn build_extract_command(
    cli: &Path,
    pdf: &Path,
    reports_dir: &Path,
    settings: &Settings,
) -> Command {
    build_command(cli, &extract_args(pdf, reports_dir), settings)
}

pub fn build_review_command(
    cli: &Path,
    path: &Path,
    reports_dir: &Path,
    settings: &Settings,
) -> Command {
    build_command(cli, &review_args_with_export(path, reports_dir, settings), settings)
}

pub fn parse_stdout_line(line: &str) -> Option<Value> {
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    serde_json::from_str::<Value>(trimmed).ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::sync::atomic::{AtomicU64, Ordering};

    static TEST_COUNTER: AtomicU64 = AtomicU64::new(0);

    fn temp_dir(name: &str) -> PathBuf {
        let unique = TEST_COUNTER.fetch_add(1, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "paper-review-cli-test-{name}-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn extract_args_and_output_path() {
        let pdf = PathBuf::from(r"C:\papers\my paper 中文.pdf");
        let reports = PathBuf::from(r"C:\Users\pc\AppData\Roaming\paper-ethical-reviewer\reports");
        let args = extract_args(&pdf, &reports);
        assert_eq!(args[0], OsString::from("extract"));
        assert_eq!(args[1], OsString::from(r"C:\papers\my paper 中文.pdf"));
        assert_eq!(args[2], OsString::from("--out"));
        assert_eq!(
            args[3],
            OsString::from(
                r"C:\Users\pc\AppData\Roaming\paper-ethical-reviewer\reports\extract\my paper 中文.md"
            )
        );
        assert_eq!(args.len(), 4);
    }

    #[test]
    fn review_args_match_contract() {
        let path = PathBuf::from(r"C:\papers");
        let reports = PathBuf::from(r"C:\reports");
        let args = review_args(&path, &reports);
        assert_eq!(
            args,
            vec![
                OsString::from("review"),
                OsString::from(r"C:\papers"),
                OsString::from("--out"),
                OsString::from(r"C:\reports"),
                OsString::from("--events"),
                OsString::from("-"),
            ]
        );
    }

    #[test]
    fn session_env_skips_empty_and_injects_non_empty() {
        let empty = Settings::default();
        let vars = session_env(&empty);
        let keys: Vec<&str> = vars.iter().map(|(key, _)| key.as_str()).collect();
        assert!(keys.contains(&"PYTHONUTF8"));
        assert!(keys.contains(&"PYTHONIOENCODING"));
        assert!(!keys.contains(&ENV_BASE_URL));
        assert!(!keys.contains(&ENV_API_KEY));
        assert!(!keys.contains(&ENV_REASONING_EFFORT));
        assert!(!keys.contains(&ENV_MODEL));
        assert!(!keys.contains(&ENV_CONTEXT_WINDOW));
        assert!(!keys.contains(&ENV_MAX_TOKENS));
        assert!(keys.contains(&ENV_OCR_MODE));
        assert!(keys.contains(&ENV_OCR_CLOUD_PROVIDER));
        assert!(keys.contains(&ENV_OCR_FALLBACK_PROVIDER));
        assert!(!keys.contains(&ENV_OCR_MINERU_TOKEN));
        assert!(!keys.contains(&ENV_OCR_PADDLEOCR_API_KEY));
        assert!(!keys.contains(&ENV_OCR_PADDLEOCR_URL));
        assert!(!keys.contains(&ENV_OCR_PADDLEOCR_MODEL));
        assert!(!keys.contains(&ENV_CACHE_DIR));

        let filled = Settings {
            base_url: " https://api.example.com/v1 ".to_string(),
            api_key: "sk-test-env-secret".to_string(),
            selected_model: "model-x".to_string(),
            selected_effort: "high".to_string(),
            selected_context_window: "400K".to_string(),
            ..Settings::default()
        };
        let vars = session_env(&filled);
        let get = |name: &str| {
            vars.iter()
                .find(|(key, _)| key == name)
                .map(|(_, value)| value.as_str())
        };
        assert_eq!(get(ENV_BASE_URL), Some(" https://api.example.com/v1 "));
        assert_eq!(get(ENV_API_KEY), Some("sk-test-env-secret"));
        assert_eq!(get(ENV_MODEL), Some("model-x"));
        assert_eq!(get(ENV_REASONING_EFFORT), Some("high"));
        assert_eq!(get(ENV_CONTEXT_WINDOW), Some("400000"));
        assert_eq!(get("PYTHONUTF8"), Some("1"));
        assert_eq!(get("PYTHONIOENCODING"), Some("utf-8"));
    }

    #[test]
    fn session_env_injects_cache_dir_only_when_non_empty() {
        let get = |settings: &Settings| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == ENV_CACHE_DIR)
                .map(|(_, value)| value)
        };

        assert_eq!(ENV_CACHE_DIR, "PAPER_REVIEW_CACHE");
        assert_eq!(get(&Settings::default()), None);

        let blank = Settings {
            cache_dir: "   ".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&blank), None);

        let filled = Settings {
            cache_dir: r"E:\paper-review-cache".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&filled), Some(r"E:\paper-review-cache".to_string()));
    }

    #[test]
    fn session_env_injects_max_tokens_only_when_non_empty() {
        let get = |settings: &Settings| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == ENV_MAX_TOKENS)
                .map(|(_, value)| value)
        };

        assert_eq!(ENV_MAX_TOKENS, "PAPER_REVIEW_LLM_MAX_TOKENS");
        let source = std::fs::read_to_string(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../src/paper_ethical_reviewer/env_overrides.py"),
        )
        .expect("read env_overrides.py");
        assert!(source.contains("ENV_LLM_MAX_TOKENS = \"PAPER_REVIEW_LLM_MAX_TOKENS\""));

        assert_eq!(get(&Settings::default()), None);

        let blank = Settings {
            max_tokens: "   ".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&blank), None);

        let filled = Settings {
            max_tokens: "16000".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&filled), Some("16000".to_string()));
    }

    #[test]
    fn session_env_injects_context_window_tokens() {
        let get = |settings: &Settings| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == ENV_CONTEXT_WINDOW)
                .map(|(_, value)| value)
        };

        let defaults = Settings::default();
        assert_eq!(get(&defaults), None);

        let million = Settings {
            selected_context_window: "1M".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&million), Some("1000000".to_string()));

        let two_hundred = Settings {
            selected_context_window: "200K".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&two_hundred), Some("200000".to_string()));

        let empty = Settings {
            selected_context_window: "".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&empty), None);

        let invalid = Settings {
            selected_context_window: "2M".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&invalid), None);
    }

    #[test]
    fn session_env_injects_ocr_values_and_disabled_fallback_as_none() {
        let get = |settings: &Settings, name: &str| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == name)
                .map(|(_, value)| value)
        };

        let defaults = Settings::default();
        assert_eq!(get(&defaults, ENV_OCR_MODE), Some("auto".to_string()));
        assert_eq!(
            get(&defaults, ENV_OCR_CLOUD_PROVIDER),
            Some("mineru".to_string())
        );
        assert_eq!(
            get(&defaults, ENV_OCR_FALLBACK_PROVIDER),
            Some("paddleocr".to_string())
        );
        assert_eq!(get(&defaults, ENV_OCR_MINERU_TOKEN), None);
        assert_eq!(get(&defaults, ENV_OCR_PADDLEOCR_API_KEY), None);
        assert_eq!(get(&defaults, ENV_OCR_PADDLEOCR_URL), None);
        assert_eq!(get(&defaults, ENV_OCR_PADDLEOCR_MODEL), None);

        let configured = Settings {
            ocr: settings::OcrConfig {
                mode: "local".to_string(),
                cloud_provider: "paddleocr".to_string(),
                fallback_provider: String::new(),
                mineru: settings::MineruCred {
                    token: "dummy-mineru".to_string(),
                },
                paddleocr: settings::PaddleCred {
                    api_key: "dummy-paddle".to_string(),
                    url: "https://ocr.example/v1".to_string(),
                    model: "ocr-model".to_string(),
                },
            },
            ..Settings::default()
        };
        assert_eq!(get(&configured, ENV_OCR_MODE), Some("local".to_string()));
        assert_eq!(
            get(&configured, ENV_OCR_CLOUD_PROVIDER),
            Some("paddleocr".to_string())
        );
        assert_eq!(
            get(&configured, ENV_OCR_FALLBACK_PROVIDER),
            Some("none".to_string())
        );
        assert_eq!(
            get(&configured, ENV_OCR_MINERU_TOKEN),
            Some("dummy-mineru".to_string())
        );
        assert_eq!(
            get(&configured, ENV_OCR_PADDLEOCR_API_KEY),
            Some("dummy-paddle".to_string())
        );
        assert_eq!(
            get(&configured, ENV_OCR_PADDLEOCR_URL),
            Some("https://ocr.example/v1".to_string())
        );
        assert_eq!(
            get(&configured, ENV_OCR_PADDLEOCR_MODEL),
            Some("ocr-model".to_string())
        );

        let blank = Settings {
            ocr: settings::OcrConfig {
                mode: String::new(),
                cloud_provider: String::new(),
                ..settings::OcrConfig::default()
            },
            ..Settings::default()
        };
        assert_eq!(get(&blank, ENV_OCR_MODE), None);
        assert_eq!(get(&blank, ENV_OCR_CLOUD_PROVIDER), None);
        assert_eq!(
            get(&blank, ENV_OCR_FALLBACK_PROVIDER),
            Some("paddleocr".to_string())
        );
    }

    #[test]
    fn session_env_injects_vision_keys_with_defaults_and_overrides() {
        let get = |settings: &Settings, name: &str| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == name)
                .map(|(_, value)| value)
        };

        let defaults = Settings::default();
        assert_eq!(get(&defaults, ENV_VISION_ENABLED), Some("true".to_string()));
        assert_eq!(get(&defaults, ENV_VISION_DPI), Some("150".to_string()));

        let disabled_dpi100 = Settings {
            vision_enabled: false,
            vision_dpi: 100,
            ..Settings::default()
        };
        assert_eq!(
            get(&disabled_dpi100, ENV_VISION_ENABLED),
            Some("false".to_string())
        );
        assert_eq!(
            get(&disabled_dpi100, ENV_VISION_DPI),
            Some("100".to_string())
        );

        let dpi200 = Settings {
            vision_enabled: true,
            vision_dpi: 200,
            ..Settings::default()
        };
        assert_eq!(get(&dpi200, ENV_VISION_ENABLED), Some("true".to_string()));
        assert_eq!(get(&dpi200, ENV_VISION_DPI), Some("200".to_string()));
    }

    #[test]
    fn vision_env_keys_match_python_env_overrides() {
        let source = std::fs::read_to_string(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../src/paper_ethical_reviewer/env_overrides.py"),
        )
        .expect("read env_overrides.py");
        assert!(source.contains(&format!("ENV_VISION_ENABLED = \"{ENV_VISION_ENABLED}\"")));
        assert!(source.contains(&format!("ENV_VISION_DPI = \"{ENV_VISION_DPI}\"")));
        assert!(source.contains("_VISION_DPIS = frozenset({100, 150, 200})"));
        assert_eq!(settings::VALID_VISION_DPIS, [100_u32, 150_u32, 200_u32]);
        assert_eq!(settings::DEFAULT_VISION_DPI, 150);
    }

    #[test]
    fn session_env_injects_forensics_keys_with_default_off() {
        let get = |settings: &Settings, name: &str| {
            session_env(settings)
                .into_iter()
                .find(|(key, _)| key == name)
                .map(|(_, value)| value)
        };

        let defaults = Settings::default();
        assert_eq!(
            get(&defaults, ENV_FORENSICS_ENABLED),
            Some("false".to_string())
        );
        assert_eq!(get(&defaults, ENV_FORENSICS_VISION_BASE_URL), None);
        assert_eq!(get(&defaults, ENV_FORENSICS_VISION_MODEL), None);

        let enabled = Settings {
            forensics_enabled: true,
            forensics_vision_base_url: "https://vision.example/v1".to_string(),
            forensics_vision_model: "vision-model".to_string(),
            ..Settings::default()
        };
        assert_eq!(
            get(&enabled, ENV_FORENSICS_ENABLED),
            Some("true".to_string())
        );
        assert_eq!(
            get(&enabled, ENV_FORENSICS_VISION_BASE_URL),
            Some("https://vision.example/v1".to_string())
        );
        assert_eq!(
            get(&enabled, ENV_FORENSICS_VISION_MODEL),
            Some("vision-model".to_string())
        );

        let blank = Settings {
            forensics_enabled: true,
            forensics_vision_base_url: "   ".to_string(),
            forensics_vision_model: "".to_string(),
            ..Settings::default()
        };
        assert_eq!(get(&blank, ENV_FORENSICS_ENABLED), Some("true".to_string()));
        assert_eq!(get(&blank, ENV_FORENSICS_VISION_BASE_URL), None);
        assert_eq!(get(&blank, ENV_FORENSICS_VISION_MODEL), None);
    }

    #[test]
    fn forensics_env_keys_match_python_env_overrides() {
        let source = std::fs::read_to_string(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../../src/paper_ethical_reviewer/env_overrides.py"),
        )
        .expect("read env_overrides.py");
        assert!(source.contains(&format!(
            "ENV_FORENSICS_ENABLED = \"{ENV_FORENSICS_ENABLED}\""
        )));
        assert!(source.contains(&format!(
            "ENV_FORENSICS_VISION_BASE_URL = \"{ENV_FORENSICS_VISION_BASE_URL}\""
        )));
        assert!(source.contains(&format!(
            "ENV_FORENSICS_VISION_MODEL = \"{ENV_FORENSICS_VISION_MODEL}\""
        )));
    }

    #[test]
    fn build_command_sets_args_and_explicit_env_only() {
        let cli = PathBuf::from(r"C:\cli\paper-review.exe");
        let pdf = PathBuf::from(r"C:\papers\a.pdf");
        let reports = PathBuf::from(r"C:\reports");
        let settings = Settings {
            base_url: "https://api.example.com/v1".to_string(),
            api_key: "sk-test-command-secret".to_string(),
            selected_model: "model-y".to_string(),
            selected_effort: "".to_string(),
            selected_context_window: "400K".to_string(),
            ..Settings::default()
        };
        let command = build_extract_command(&cli, &pdf, &reports, &settings);
        assert_eq!(
            command.get_program(),
            OsStr::new(r"C:\cli\paper-review.exe")
        );
        let args: Vec<&OsStr> = command.get_args().collect();
        assert_eq!(args[0], OsStr::new("extract"));
        assert_eq!(args[1], OsStr::new(r"C:\papers\a.pdf"));
        assert_eq!(args[2], OsStr::new("--out"));
        let envs: Vec<(&OsStr, Option<&OsStr>)> = command.get_envs().collect();
        let env_value = |name: &str| {
            envs.iter()
                .find(|(key, _)| *key == OsStr::new(name))
                .and_then(|(_, value)| *value)
        };
        assert_eq!(
            env_value(ENV_BASE_URL),
            Some(OsStr::new("https://api.example.com/v1"))
        );
        assert_eq!(
            env_value(ENV_API_KEY),
            Some(OsStr::new("sk-test-command-secret"))
        );
        assert_eq!(env_value(ENV_MODEL), Some(OsStr::new("model-y")));
        assert_eq!(env_value(ENV_REASONING_EFFORT), None);
        assert_eq!(env_value(ENV_CONTEXT_WINDOW), Some(OsStr::new("400000")));
        assert_eq!(env_value("PYTHONUTF8"), Some(OsStr::new("1")));
    }

    #[test]
    fn parse_stdout_line_separates_ndjson_and_plain_lines() {
        let event = parse_stdout_line(r#"{"event":"run_started","count":1}"#)
            .expect("json event must parse");
        assert_eq!(event["event"], "run_started");
        assert_eq!(event["count"], 1);
        assert!(parse_stdout_line("backend: local_pypdfium2").is_none());
        assert!(parse_stdout_line("   ").is_none());
        assert!(parse_stdout_line("").is_none());
    }

    fn minimal_pdf() -> Vec<u8> {
        let content = "BT /F1 12 Tf 72 720 Td (Hello ethical review smoke test.) Tj ET";
        let objects = [
            "<< /Type /Catalog /Pages 2 0 R >>".to_string(),
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>".to_string(),
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>".to_string(),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>".to_string(),
            format!(
                "<< /Length {} >>\nstream\n{}\nendstream",
                content.len(),
                content
            ),
        ];
        let mut buffer: Vec<u8> = b"%PDF-1.4\n".to_vec();
        let mut offsets = Vec::new();
        for (index, body) in objects.iter().enumerate() {
            offsets.push(buffer.len());
            buffer.extend_from_slice(format!("{} 0 obj\n{}\nendobj\n", index + 1, body).as_bytes());
        }
        let xref_offset = buffer.len();
        buffer.extend_from_slice(format!("xref\n0 {}\n", objects.len() + 1).as_bytes());
        buffer.extend_from_slice(b"0000000000 65535 f \n");
        for offset in &offsets {
            buffer.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
        }
        buffer.extend_from_slice(
            format!(
                "trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n",
                objects.len() + 1,
                xref_offset
            )
            .as_bytes(),
        );
        buffer
    }

    #[test]
    fn extract_smoke_with_local_cli() {
        let Ok(cli_path) = find_cli() else {
            eprintln!("skip extract smoke: local CLI not found");
            return;
        };
        let dir = temp_dir("extract-smoke");
        let pdf_path = dir.join("smoke.pdf");
        std::fs::write(&pdf_path, minimal_pdf()).expect("write smoke pdf");
        let reports = dir.join("reports");
        let mut command =
            build_extract_command(&cli_path, &pdf_path, &reports, &Settings::default());
        command.arg("--ocr").arg("local");
        let output = command.output().expect("run local extract");
        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            panic!("extract failed with status {:?}: {stderr}", output.status);
        }
        let out_path = extract_output_path(&reports, &pdf_path);
        let markdown = std::fs::read_to_string(&out_path).expect("read extracted markdown");
        assert!(markdown.contains("Hello ethical review smoke test."));
        let mut file = std::fs::File::create(dir.join("status.txt")).expect("create status file");
        writeln!(file, "{:?}", output.status.code()).expect("write status file");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn export_args_cover_disabled_file_dir_and_empty_dir() {
        let disabled = Settings {
            export_dir: r"E:\exports".to_string(),
            ..Settings::default()
        };
        assert!(export_args(InputKind::File, &disabled).is_empty());
        assert!(export_args(InputKind::Dir, &disabled).is_empty());

        let enabled = Settings {
            export_enabled: true,
            export_dir: r"  E:\exports  ".to_string(),
            ..Settings::default()
        };
        assert_eq!(
            export_args(InputKind::File, &enabled),
            vec![OsString::from("--export-dir"), OsString::from(r"E:\exports")]
        );
        assert_eq!(
            export_args(InputKind::Dir, &enabled),
            vec![OsString::from("--export-in-place")]
        );

        let empty_dir = Settings {
            export_enabled: true,
            export_dir: "   ".to_string(),
            ..Settings::default()
        };
        assert!(export_args(InputKind::File, &empty_dir).is_empty());
        assert_eq!(
            export_args(InputKind::Dir, &empty_dir),
            vec![OsString::from("--export-in-place")]
        );
    }

    #[test]
    fn review_args_with_export_detects_input_kind() {
        let dir = temp_dir("export-kind");
        let file = dir.join("paper.pdf");
        std::fs::write(&file, b"%PDF-1.4").expect("write pdf");
        let reports = dir.join("reports");
        let settings = Settings {
            export_enabled: true,
            export_dir: r"E:\exports".to_string(),
            ..Settings::default()
        };

        let file_args = review_args_with_export(&file, &reports, &settings);
        assert_eq!(file_args.len(), 8);
        assert_eq!(file_args[6], OsString::from("--export-dir"));
        assert_eq!(file_args[7], OsString::from(r"E:\exports"));

        let dir_args = review_args_with_export(&dir, &reports, &settings);
        assert_eq!(dir_args.len(), 7);
        assert_eq!(dir_args[6], OsString::from("--export-in-place"));

        let missing_args = review_args_with_export(&dir.join("missing"), &reports, &settings);
        assert_eq!(missing_args.len(), 8);
        assert_eq!(missing_args[7], OsString::from(r"E:\exports"));

        let disabled = Settings::default();
        assert_eq!(review_args_with_export(&file, &reports, &disabled).len(), 6);

        assert_eq!(path_kind_str(&file), "file");
        assert_eq!(path_kind_str(&dir), "dir");
        assert_eq!(path_kind_str(&dir.join("missing")), "missing");
        let _ = std::fs::remove_dir_all(&dir);
    }
}
