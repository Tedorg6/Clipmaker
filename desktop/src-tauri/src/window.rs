//! The one window: the local splash page while the back end starts (or can't), then the interface the back end
//! serves on http://127.0.0.1:<port>. Nothing else ever loads in it: links to other sites open in the system
//! browser, and downloads go to the Downloads folder.

use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};

use tauri::webview::{DownloadEvent, NewWindowResponse};
use tauri::{AppHandle, Manager, Url, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_opener::OpenerExt;

use crate::log;

pub const MAIN: &str = "main";
static SPLASH: OnceLock<Url> = OnceLock::new();
static DOWNLOADS: Mutex<Option<HashMap<String, PathBuf>>> = Mutex::new(None);

fn is_local(url: &Url) -> bool {
    match url.scheme() {
        "tauri" => url.host_str() == Some("localhost"),
        "http" | "https" => url.host_str() == Some("tauri.localhost"),
        _ => false,
    }
}

/// True for the interface the back end serves now (its exact address, port included).
fn is_interface(app: &AppHandle, url: &Url) -> bool {
    let Some((base, _)) = crate::backend::url_and_token(app) else { return false };
    let Ok(base) = Url::parse(&base) else { return false };
    url.scheme() == "http" && url.host_str() == Some("127.0.0.1") && url.port() == base.port()
}

fn open_outside(app: &AppHandle, url: &Url) {
    if matches!(url.scheme(), "http" | "https" | "mailto") {
        if let Err(e) = app.opener().open_url(url.as_str(), None::<&str>) {
            log!("couldn't open a link in the browser: {e}");
        }
    }
}

pub fn create(app: &AppHandle, hidden: bool) -> tauri::Result<WebviewWindow> {
    let config = app.config().app.windows.iter().find(|w| w.label == MAIN).cloned().expect("window config");
    let nav_app = app.clone();
    let new_window_app = app.clone();
    let download_app = app.clone();
    let window = WebviewWindowBuilder::from_config(app, &config)?
        .visible(false)
        .on_navigation(move |url| {
            if is_local(url) {
                if let Some(action) = url.path().strip_prefix("/do/") {
                    splash_action(&nav_app, action);
                    return false;
                }
                return true;
            }
            if is_interface(&nav_app, url) {
                return true;
            }
            open_outside(&nav_app, url);
            false
        })
        .on_new_window(move |url, _features| {
            open_outside(&new_window_app, &url);
            NewWindowResponse::Deny
        })
        .on_download(move |_webview, event| on_download(&download_app, event))
        .build()?;
    #[cfg(target_os = "linux")]
    watch_page(app, &window);
    if let Ok(url) = window.url() {
        let _ = SPLASH
            .set(Url::parse(&format!("{}://{}/", url.scheme(), url.host_str().unwrap_or("localhost"))).unwrap_or(url));
    }
    if !hidden {
        let _ = window.show();
    }
    Ok(window)
}

/// WebKit draws pages in a process of its own. If that process dies (a crash, or too little memory), the window
/// goes blank and stays blank. Load the page again; if it dies again within 30 seconds, say so instead of
/// trying forever. The back end, and the work it's doing, carries on either way.
#[cfg(target_os = "linux")]
fn watch_page(app: &AppHandle, window: &WebviewWindow) {
    use std::time::{Duration, Instant};
    use webkit2gtk::{WebProcessTerminationReason, WebViewExt};

    let app = app.clone();
    let _ = window.with_webview(move |webview| {
        let last: Mutex<Option<Instant>> = Mutex::new(None);
        webview.inner().connect_web_process_terminated(move |view, reason| {
            if matches!(reason, WebProcessTerminationReason::TerminatedByApi) {
                return;
            }
            let mut last = last.lock().unwrap();
            let again = last.is_some_and(|t| t.elapsed() < Duration::from_secs(30));
            *last = Some(Instant::now());
            if again {
                log!("the window's page stopped again ({reason:?}); showing what happened");
                show_problem(&app, "display");
            } else {
                log!("the window's page stopped ({reason:?}); loading it again");
                view.reload();
            }
        });
    });
}

fn splash_action(app: &AppHandle, action: &str) {
    match action {
        "reload" => {
            // Back to the interface, as it is now; the back end kept running.
            if let Some((base, _)) = crate::backend::url_and_token(app) {
                open_interface(app, &base);
            }
        }
        "retry" => {
            let app = app.clone();
            std::thread::spawn(move || crate::backend::restart(&app, true));
        }
        "logs" => {
            if let Some(dir) = crate::logfile::dir() {
                let _ = app.opener().open_path(dir.to_string_lossy(), None::<&str>);
            }
        }
        _ => {}
    }
}

fn on_download(app: &AppHandle, event: DownloadEvent<'_>) -> bool {
    match event {
        DownloadEvent::Requested { url, destination } => {
            if !is_interface(app, &url) {
                log!("refused a download that didn't come from ClipMaker");
                return false;
            }
            // The webview has picked a free name in the system's Downloads folder. Where the system doesn't name
            // one (Linux without XDG user folders), it picks the program's own folder, which may not be writable
            // (an AppImage's is read-only): use ~/Downloads then, as most systems call it.
            if let Some(folder) = downloads_folder(app) {
                if destination.parent() != Some(folder.as_path()) {
                    let name = destination.file_name().map(|n| n.to_owned()).unwrap_or_else(|| "download".into());
                    if let Err(e) = std::fs::create_dir_all(&folder) {
                        log!("couldn't make the Downloads folder: {e}");
                    }
                    *destination = free_name(folder.join(name));
                }
            }
            // Remembered, because on a Mac the "finished" event doesn't say where the file went.
            DOWNLOADS.lock().unwrap().get_or_insert_with(HashMap::new).insert(url.to_string(), destination.clone());
            true
        }
        DownloadEvent::Finished { url, path, success } => {
            let remembered = DOWNLOADS.lock().unwrap().as_mut().and_then(|m| m.remove(url.as_str()));
            let path = path.or(remembered);
            if success {
                if let Some(path) = path {
                    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                    crate::notify::saved(app, &name, path);
                }
            } else {
                crate::notify::show_plain(app, "The download didn't finish", "Try downloading it again.");
            }
            true
        }
        _ => true,
    }
}

fn downloads_folder(app: &AppHandle) -> Option<PathBuf> {
    app.path().download_dir().ok().or_else(|| app.path().home_dir().ok().map(|home| home.join("Downloads")))
}

/// `name.mp4`, or `name (1).mp4`, `name (2).mp4` ... if that's taken, as the webview itself does.
fn free_name(path: PathBuf) -> PathBuf {
    if !path.exists() {
        return path;
    }
    let stem = path.file_stem().map(|s| s.to_string_lossy().into_owned()).unwrap_or_default();
    let ext = path.extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default();
    (1..).map(|n| path.with_file_name(format!("{stem} ({n}){ext}"))).find(|p| !p.exists()).expect("a free name")
}

pub fn main_window(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window(MAIN)
}

/// Bring the window to the front (from the tray, a second start, a notification or the Dock).
pub fn show(app: &AppHandle) {
    if let Some(w) = main_window(app) {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

pub fn is_focused(app: &AppHandle) -> bool {
    main_window(app)
        .map(|w| {
            w.is_visible().unwrap_or(false) && !w.is_minimized().unwrap_or(false) && w.is_focused().unwrap_or(false)
        })
        .unwrap_or(false)
}

fn go(app: &AppHandle, url: Url) {
    let app2 = app.clone();
    let _ = app.run_on_main_thread(move || {
        if let Some(w) = main_window(&app2) {
            if let Err(e) = w.navigate(url) {
                log!("couldn't change the page: {e}");
            }
        }
    });
}

pub fn open_interface(app: &AppHandle, url: &str) {
    if let Ok(url) = Url::parse(url) {
        go(app, url);
    }
}

pub fn show_starting(app: &AppHandle) {
    if let Some(base) = SPLASH.get() {
        if let Ok(url) = base.join("index.html") {
            go(app, url);
        }
    }
}

/// While an update installs (the back end is stopped by then). `asks_password`: the .deb install goes through
/// pkexec or sudo, which can ask for the computer's password.
pub fn show_installing(app: &AppHandle, version: &str, asks_password: bool) {
    if let Some(base) = SPLASH.get() {
        if let Ok(mut url) = base.join("index.html") {
            let version: String = version
                .chars()
                .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '+' | '-'))
                .take(40)
                .collect();
            let password = if asks_password { "&password" } else { "" };
            url.set_fragment(Some(&format!("installing={version}{password}")));
            go(app, url);
        }
    }
}

pub fn show_problem(app: &AppHandle, code: &str) {
    if let Some(base) = SPLASH.get() {
        if let Ok(mut url) = base.join("index.html") {
            let code: String = code.chars().filter(|c| c.is_ascii_lowercase() || *c == '_').collect();
            url.set_fragment(Some(&format!("problem={code}")));
            go(app, url);
        }
    }
    show(app);
}

/// Open a screen of the interface, such as /project/3 (from a notification). The back end checks these links
/// when it makes the notification; this checks them again before they reach the page.
pub fn open_screen(app: &AppHandle, link: &str) {
    let safe = link.starts_with('/')
        && !link.starts_with("//")
        && link.len() <= 200
        && link.chars().all(|c| c.is_ascii_alphanumeric() || "/-_?=&.".contains(c));
    show(app);
    if !safe {
        return;
    }
    let Some(w) = main_window(app) else { return };
    if !w.url().map(|u| is_interface(app, &u)).unwrap_or(false) {
        return;
    }
    let literal = serde_json::to_string(link).unwrap_or_else(|_| "\"/\"".into());
    let _ = w.eval(format!("window.clipmakerOpen ? window.clipmakerOpen({literal}) : location.assign({literal})"));
}
