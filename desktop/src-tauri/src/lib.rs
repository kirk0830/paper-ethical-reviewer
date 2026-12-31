pub mod certificate;
pub mod cli;
pub mod settings;

use serde_json::json;
use std::fs;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;
use tauri::{AppHandle, Emitter, State};

#[derive(Default)]
struct RunState {
    running: bool,
    cancelled: Arc<AtomicBool>,
    child_pid: Option<u32>,
}

type SharedRunState = Arc<Mutex<RunState>>;

fn lock_state(state: &SharedRunState) -> Result<std::sync::MutexGuard<'_, RunState>, String> {
    state.lock().map_err(|_| "运行状态锁异常".to_string())
}

#[tauri::command]
fn get_settings() -> settings::Settings {
    settings::default_settings_path()
        .and_then(|path| settings::load_settings_from(&path))
        .unwrap_or_default()
}

#[tauri::command]
fn save_settings(settings: settings::Settings) -> Result<(), String> {
    let path = settings::default_settings_path()?;
    settings::save_settings_to(&path, &settings).map(|_| ())
}

#[tauri::command]
fn import_certificate(path: String) -> Result<settings::Settings, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("证书文件路径不能为空".to_string());
    }
    let cert_path = PathBuf::from(trimmed);
    if !cert_path.is_file() {
        return Err(format!("证书文件不存在：{}", cert_path.display()));
    }
    let settings_path = settings::default_settings_path()?;
    settings::import_certificate_at(&settings_path, &cert_path)
}

#[tauri::command]
fn uninstall_certificate() -> Result<settings::Settings, String> {
    let settings_path = settings::default_settings_path()?;
    settings::uninstall_certificate_at(&settings_path)
}

#[tauri::command]
fn start_extract(
    path: String,
    app: AppHandle,
    state: State<'_, SharedRunState>,
) -> Result<(), String> {
    let shared = state.inner().clone();
    start_run("extract", &path, &app, &shared)
}

#[tauri::command]
fn start_review(
    path: String,
    app: AppHandle,
    state: State<'_, SharedRunState>,
) -> Result<(), String> {
    let shared = state.inner().clone();
    start_run("review", &path, &app, &shared)
}

#[tauri::command]
fn cancel_run(state: State<'_, SharedRunState>) -> Result<(), String> {
    let shared = state.inner().clone();
    let (pid, cancelled) = {
        let guard = lock_state(&shared)?;
        match (guard.running, guard.child_pid) {
            (true, Some(pid)) => (pid, guard.cancelled.clone()),
            _ => return Err("当前没有正在运行的任务".to_string()),
        }
    };
    cancelled.store(true, Ordering::SeqCst);
    let mut command = Command::new("taskkill");
    command
        .args(["/PID", &pid.to_string(), "/T", "/F"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(cli::CREATE_NO_WINDOW);
    }
    command
        .status()
        .map_err(|err| format!("调用 taskkill 失败：{err}"))?;
    Ok(())
}

#[tauri::command]
fn read_report_markdown(report_dir: String) -> Result<String, String> {
    let dir = PathBuf::from(report_dir.trim());
    if !dir.is_dir() {
        return Err("报告目录不存在".to_string());
    }
    let report_path = dir.join("report.md");
    if !report_path.is_file() {
        return Err("报告文件 report.md 不存在".to_string());
    }
    fs::read_to_string(&report_path).map_err(|err| format!("读取报告失败：{err}"))
}

#[tauri::command]
fn path_kind(path: String) -> String {
    cli::path_kind_str(&PathBuf::from(path.trim())).to_string()
}

#[tauri::command]
fn get_reports_dir() -> Result<String, String> {
    cli::reports_dir().map(|path| path.to_string_lossy().into_owned())
}

fn validate_folder_path(raw: &str) -> Result<PathBuf, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err("路径不能为空".to_string());
    }
    let target = PathBuf::from(trimmed);
    let meta = fs::metadata(&target).map_err(|_| format!("路径不存在：{}", target.display()))?;
    if !meta.is_dir() {
        return Err(format!("不是文件夹：{}", target.display()));
    }
    Ok(target)
}

#[cfg(windows)]
fn spawn_open_folder(target: &Path) -> Result<(), String> {
    let mut command = Command::new("explorer.exe");
    command
        .arg(target)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    use std::os::windows::process::CommandExt;
    command.creation_flags(cli::CREATE_NO_WINDOW);
    command
        .spawn()
        .map(|_| ())
        .map_err(|err| format!("打开文件夹失败：{err}"))
}

#[cfg(not(windows))]
fn spawn_open_folder(_target: &Path) -> Result<(), String> {
    Err("打开文件夹仅支持 Windows".to_string())
}

#[tauri::command]
fn open_folder(path: String) -> Result<(), String> {
    let target = validate_folder_path(&path)?;
    spawn_open_folder(&target)
}

#[tauri::command]
fn get_app_version(app: AppHandle) -> String {
    app.package_info().version.to_string()
}

const ALLOWED_URL_PREFIX: &str = "https://github.com/kirk0830/paper-ethical-reviewer/";

fn validate_open_url(raw: &str) -> Result<String, String> {
    if raw.is_empty() {
        return Err("链接不能为空".to_string());
    }
    if !raw.starts_with(ALLOWED_URL_PREFIX) {
        return Err("不允许打开该链接".to_string());
    }
    if raw.chars().any(|ch| {
        ch.is_whitespace()
            || ch.is_control()
            || matches!(
                ch,
                '"' | '\''
                    | '`'
                    | '$'
                    | ';'
                    | '&'
                    | '|'
                    | '<'
                    | '>'
                    | '('
                    | ')'
                    | '^'
                    | '%'
                    | '!'
                    | '*'
                    | '?'
                    | '{'
                    | '}'
                    | '['
                    | ']'
                    | '\\'
                    | '~'
                    | '#'
            )
    }) {
        return Err("链接包含不允许的字符".to_string());
    }
    if raw[ALLOWED_URL_PREFIX.len()..].is_empty() {
        return Err("不允许打开该链接".to_string());
    }
    Ok(raw.to_string())
}

#[cfg(windows)]
fn spawn_open_url(url: &str) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    let mut command = Command::new("explorer.exe");
    command
        .arg(url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    command.creation_flags(cli::CREATE_NO_WINDOW);
    command
        .spawn()
        .map(|_| ())
        .map_err(|err| format!("打开链接失败：{err}"))
}

#[cfg(not(windows))]
fn spawn_open_url(_url: &str) -> Result<(), String> {
    Err("打开链接仅支持 Windows".to_string())
}

#[tauri::command]
fn open_url(url: String) -> Result<(), String> {
    let safe = validate_open_url(&url)?;
    spawn_open_url(&safe)
}

fn validate_input(kind: &str, raw_path: &str) -> Result<PathBuf, String> {
    let trimmed = raw_path.trim();
    if trimmed.is_empty() {
        return Err("路径不能为空".to_string());
    }
    let input = PathBuf::from(trimmed);
    if !input.exists() {
        return Err(format!("路径不存在：{}", input.display()));
    }
    if kind == "extract" {
        if !input.is_file() {
            return Err("解析仅支持单个 PDF 文件".to_string());
        }
        let is_pdf = input
            .extension()
            .and_then(|ext| ext.to_str())
            .map(|ext| ext.eq_ignore_ascii_case("pdf"))
            .unwrap_or(false);
        if !is_pdf {
            return Err("解析仅支持 .pdf 文件".to_string());
        }
    }
    Ok(input)
}

fn start_run(
    kind: &str,
    raw_path: &str,
    app: &AppHandle,
    state: &SharedRunState,
) -> Result<(), String> {
    {
        let guard = lock_state(state)?;
        if guard.running {
            return Err("已有任务正在运行，请等待完成或先取消".to_string());
        }
    }

    let input = validate_input(kind, raw_path)?;
    let settings_path = settings::default_settings_path()?;
    let loaded_settings = settings::load_settings_from(&settings_path)
        .or_else(|_| settings::ensure_settings_file(&settings_path))?;
    let cli_path = cli::find_cli()?;
    let reports = cli::reports_dir()?;
    fs::create_dir_all(&reports).map_err(|err| format!("创建报告目录失败：{err}"))?;

    let mut command = if kind == "extract" {
        cli::build_extract_command(&cli_path, &input, &reports, &loaded_settings)
    } else {
        cli::build_review_command(&cli_path, &input, &reports, &loaded_settings)
    };
    let mut child = command
        .spawn()
        .map_err(|err| format!("启动 CLI 失败：{err}"))?;
    let pid = child.id();
    let cancelled = Arc::new(AtomicBool::new(false));
    {
        let mut guard = lock_state(state)?;
        if guard.running {
            let _ = child.kill();
            return Err("已有任务正在运行，请等待完成或先取消".to_string());
        }
        guard.running = true;
        guard.cancelled = cancelled.clone();
        guard.child_pid = Some(pid);
    }

    let _ = app.emit(
        "run-log",
        format!(
            "启动 CLI：类型={kind} PID={pid} 程序={}",
            cli_path.display()
        ),
    );

    let stdout_pipe = child.stdout.take();
    let stderr_pipe = child.stderr.take();

    let app_stdout = app.clone();
    let stdout_handle = thread::spawn(move || {
        if let Some(pipe) = stdout_pipe {
            for line in BufReader::new(pipe).lines() {
                let Ok(line) = line else {
                    break;
                };
                if line.trim().is_empty() {
                    continue;
                }
                match cli::parse_stdout_line(&line) {
                    Some(value) => {
                        let _ = app_stdout.emit("run-event", value);
                    }
                    None => {
                        let _ = app_stdout.emit("run-log", line);
                    }
                }
            }
        }
    });

    let app_stderr = app.clone();
    let stderr_handle = thread::spawn(move || {
        if let Some(pipe) = stderr_pipe {
            for line in BufReader::new(pipe).lines() {
                let Ok(line) = line else {
                    break;
                };
                let _ = app_stderr.emit("run-log", line);
            }
        }
    });

    let app_wait = app.clone();
    let state_wait = state.clone();
    let kind_owned = kind.to_string();
    thread::spawn(move || {
        let status = child.wait();
        let _ = stdout_handle.join();
        let _ = stderr_handle.join();
        let code = status.ok().and_then(|value| value.code()).unwrap_or(-1);
        let was_cancelled = cancelled.load(Ordering::SeqCst);
        if let Ok(mut guard) = state_wait.lock() {
            guard.running = false;
            guard.child_pid = None;
        }
        let payload = json!({
            "kind": kind_owned,
            "code": code,
            "cancelled": was_cancelled,
        });
        let _ = app_wait.emit("run-exit", payload);
    });

    Ok(())
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Arc::new(Mutex::new(RunState::default())) as SharedRunState)
        .setup(|_app| {
            match settings::default_settings_path() {
                Ok(path) => {
                    if let Err(err) = settings::ensure_settings_file(&path) {
                        eprintln!("settings init failed: {err}");
                    }
                }
                Err(err) => eprintln!("settings path unavailable: {err}"),
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_settings,
            save_settings,
            import_certificate,
            uninstall_certificate,
            start_extract,
            start_review,
            cancel_run,
            read_report_markdown,
            path_kind,
            get_reports_dir,
            open_folder,
            get_app_version,
            open_url
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp_dir(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "paper-review-lib-test-{name}-{}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn path_kind_reports_file_dir_and_missing() {
        let dir = temp_dir("path-kind");
        let file = dir.join("paper.pdf");
        fs::write(&file, b"%PDF-1.4").expect("write file");
        assert_eq!(path_kind(dir.display().to_string()), "dir");
        assert_eq!(path_kind(file.display().to_string()), "file");
        assert_eq!(path_kind(dir.join("missing").display().to_string()), "missing");
        assert_eq!(path_kind("   ".to_string()), "missing");
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn validate_folder_path_rejects_invalid_paths() {
        let dir = temp_dir("open-folder");
        let file = dir.join("paper.pdf");
        fs::write(&file, b"%PDF-1.4").expect("write file");

        assert!(validate_folder_path("   ").is_err());
        assert!(validate_folder_path(&dir.join("missing").display().to_string()).is_err());
        assert!(validate_folder_path(&file.display().to_string()).is_err());
        let valid = validate_folder_path(&format!("  {}  ", dir.display())).expect("valid dir");
        assert_eq!(valid, dir);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn get_reports_dir_points_to_appdata_reports() {
        let path = cli::reports_dir().expect("reports dir");
        assert!(path.ends_with("reports"));
    }

    #[test]
    fn validate_open_url_accepts_release_and_compare_links() {
        let release = "https://github.com/kirk0830/paper-ethical-reviewer/releases/tag/v0.1.3";
        let compare =
            "https://github.com/kirk0830/paper-ethical-reviewer/compare/v0.1.2...v0.1.3";
        assert_eq!(validate_open_url(release).expect("release"), release);
        assert_eq!(validate_open_url(compare).expect("compare"), compare);
    }

    #[test]
    fn validate_open_url_rejects_disallowed_inputs() {
        let cases = [
            "",
            "https://evil.example/releases/tag/v0.1.3",
            "http://github.com/kirk0830/paper-ethical-reviewer/releases/tag/v0.1.3",
            "javascript:alert(1)",
            "https://github.com.evil.example/kirk0830/paper-ethical-reviewer/",
            "https://github.com/kirk0830/paper-ethical-reviewer/ releases/tag/v0.1.3",
            "https://github.com/kirk0830/paper-ethical-reviewer/\"releases",
            "https://github.com/kirk0830/paper-ethical-reviewer/`releases`",
            "https://github.com/kirk0830/paper-ethical-reviewer/",
            "https://github.com/kirk0830/paper-ethical-reviewer/releases?a=1",
            "https://github.com/kirk0830/paper-ethical-reviewer/releases;calc.exe",
        ];
        for case in cases {
            assert!(validate_open_url(case).is_err(), "should reject: {case}");
        }
    }
}
