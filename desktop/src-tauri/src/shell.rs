//! Talking to the back end: every 1.5 seconds the app asks it for work (requests the page passed on,
//! notifications to show, the line for the tray menu), and tells it about changes on this side (start at
//! login, updates, a chosen folder). Both use the secret the back end was started with. See
//! backend/services/desktop.py for the other side.

use std::collections::VecDeque;
use std::sync::{LazyLock, Mutex};
use std::time::{Duration, Instant};

use tokio::sync::Notify;

use serde::Deserialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Manager};
use tauri_plugin_autostart::ManagerExt as _;
use tauri_plugin_dialog::DialogExt;

use crate::log;

const EVERY: Duration = Duration::from_millis(1500);
const FIRST_UPDATE_CHECK: Duration = Duration::from_secs(20);

#[derive(Default)]
pub struct Shell {
    update: Option<Value>,
    autostart: Option<bool>,
    focused: Option<bool>,
    picks: VecDeque<Value>,
    dirty: bool,
    /// Counts changes, and how many of them the back end has confirmed receiving (for `flush`).
    changes: u64,
    delivered: u64,
}

pub struct ShellState(pub Mutex<Shell>);

#[derive(Deserialize)]
struct Poll {
    #[serde(default)]
    commands: Vec<Value>,
    #[serde(default)]
    notifications: Vec<Note>,
    tray: Option<Tray>,
}

#[derive(Deserialize)]
struct Note {
    title: String,
    #[serde(default)]
    body: String,
    #[serde(default)]
    link: String,
}

#[derive(Deserialize)]
struct Tray {
    status: String,
}

/// Wakes the loop below, so that a change on this side (an update's progress, a chosen folder ...) reaches the
/// back end at once rather than at the next tick.
static WAKE: LazyLock<Notify> = LazyLock::new(Notify::new);

fn with<R>(app: &AppHandle, f: impl FnOnce(&mut Shell) -> R) -> R {
    let state = app.state::<ShellState>();
    let mut s = state.0.lock().unwrap();
    f(&mut s)
}

fn changed(app: &AppHandle, f: impl FnOnce(&mut Shell)) {
    with(app, |s| {
        f(s);
        s.dirty = true;
        s.changes += 1;
    });
    WAKE.notify_one();
}

pub fn report_update(app: &AppHandle, value: Value) {
    changed(app, |s| s.update = Some(value));
}

/// Waits (up to two seconds) until the back end has confirmed receiving everything reported so far: before it's
/// stopped to install an update, for instance.
/// Wait (up to two seconds) until the back end has every report made so far. True if it has.
pub async fn flush(app: &AppHandle) -> bool {
    let target = with(app, |s| s.changes);
    for _ in 0..40 {
        if with(app, |s| s.delivered >= target) {
            return true;
        }
        tokio::time::sleep(Duration::from_millis(50)).await;
    }
    false
}

pub fn set_focused(app: &AppHandle, focused: bool) {
    if with(app, |s| s.focused != Some(focused)) {
        changed(app, |s| s.focused = Some(focused));
    }
}

fn refresh_autostart(app: &AppHandle) {
    let enabled = app.autolaunch().is_enabled().ok();
    changed(app, |s| s.autostart = enabled);
}

pub fn start(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let client = reqwest::Client::builder()
            .no_proxy() // it's this computer: never through a proxy
            .timeout(Duration::from_secs(10))
            .build()
            .expect("http client");
        let mut last_url: Option<String> = None;
        let mut next_check: Option<Instant> = None;
        loop {
            let _ = tokio::time::timeout(EVERY, WAKE.notified()).await;
            let Some((url, token)) = crate::backend::url_and_token(&app) else {
                last_url = None;
                continue;
            };
            if last_url.as_deref() != Some(&url) {
                // A new back end (first start, a restart or a move): tell it everything again.
                last_url = Some(url.clone());
                refresh_autostart(&app);
                with(&app, |s| s.dirty = true);
                if next_check.is_none() {
                    next_check = Some(Instant::now() + FIRST_UPDATE_CHECK);
                }
            }
            if next_check.is_some_and(|t| Instant::now() >= t) {
                next_check = Some(Instant::now() + crate::updates::DAILY);
                crate::updates::check(&app);
            }
            send_report(&app, &client, &url, &token).await;
            match client
                .get(format!("{}/api/desktop/shell/poll", url.trim_end_matches('/')))
                .header("X-ClipMaker-Shell", &token)
                .send()
                .await
            {
                Ok(resp) if resp.status().is_success() => match resp.json::<Poll>().await {
                    Ok(poll) => handle(&app, poll),
                    Err(e) => log!("the back end's answer didn't make sense: {e}"),
                },
                Ok(resp) => log!("the back end refused the desktop app ({})", resp.status()),
                Err(_) => {} // it's restarting or stopping; the back end watcher deals with that
            }
        }
    });
}

async fn send_report(app: &AppHandle, client: &reqwest::Client, url: &str, token: &str) {
    let body = with(app, |s| {
        if !s.dirty && s.picks.is_empty() {
            return None;
        }
        let mut body = json!({"shell_version": app.package_info().version.to_string()});
        if let Some(a) = s.autostart {
            body["autostart"] = json!(a);
        }
        if let Some(f) = s.focused {
            body["focused"] = json!(f);
        }
        if let Some(u) = &s.update {
            body["update"] = u.clone();
        }
        if let Some(p) = s.picks.front() {
            body["folder_pick"] = p.clone();
        }
        s.dirty = false;
        Some((body, s.changes))
    });
    let Some((body, upto)) = body else { return };
    let sent = client
        .post(format!("{}/api/desktop/shell/report", url.trim_end_matches('/')))
        .header("X-ClipMaker-Shell", token)
        .json(&body)
        .send()
        .await
        .map(|r| r.status().is_success())
        .unwrap_or(false);
    with(app, |s| {
        if sent {
            s.delivered = s.delivered.max(upto);
            if body.get("folder_pick").is_some() {
                s.picks.pop_front();
            }
        } else {
            s.dirty = true;
        }
    });
}

fn handle(app: &AppHandle, poll: Poll) {
    if let Some(tray) = poll.tray {
        crate::tray::set_status(app, &tray.status);
    }
    if !poll.notifications.is_empty() {
        if crate::window::is_focused(app) {
            // The page shows these itself while it's in front.
            crate::log!("{} notification(s) not shown: the window is in front", poll.notifications.len());
        } else {
            for n in poll.notifications {
                crate::notify::show(app, &n.title, &n.body, &n.link);
            }
        }
    }
    for command in poll.commands {
        run(app, command);
    }
}

fn run(app: &AppHandle, command: Value) {
    let kind = command.get("type").and_then(|t| t.as_str()).unwrap_or("");
    match kind {
        "set_autostart" => {
            let enable = command.get("enabled").and_then(|e| e.as_bool()).unwrap_or(false);
            let result = if enable { app.autolaunch().enable() } else { app.autolaunch().disable() };
            match result {
                Ok(()) => log!("start at login switched {}; the system now says {:?}", if enable { "on" } else { "off" },
                               app.autolaunch().is_enabled()),
                Err(e) => log!("couldn't change start at login: {e}"),
            }
            refresh_autostart(app);
        }
        "check_update" => crate::updates::check(app),
        "install_update" => crate::updates::install(app),
        "pick_folder" => {
            let Some(id) = command.get("id").and_then(|i| i.as_i64()) else { return };
            let title = command.get("title").and_then(|t| t.as_str()).unwrap_or("Choose a folder").to_string();
            crate::window::show(app);
            let app2 = app.clone();
            let mut dialog = app.dialog().file().set_title(title);
            if let Some(w) = crate::window::main_window(app) {
                dialog = dialog.set_parent(&w);
            }
            dialog.pick_folder(move |folder| {
                let path = folder.and_then(|f| f.into_path().ok()).map(|p| p.to_string_lossy().into_owned());
                changed(&app2, |s| s.picks.push_back(json!({"id": id, "path": path.unwrap_or_default()})));
            });
        }
        "restart" => {
            let app2 = app.clone();
            std::thread::spawn(move || crate::backend::restart(&app2, true));
        }
        other => log!("unknown request from the back end: {other}"),
    }
}
