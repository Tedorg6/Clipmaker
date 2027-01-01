//! Updates from the project's GitHub Releases, signed with the project's updater key.
//!
//! The app checks when it starts and once a day, and Settings shows what it found. Nothing is downloaded or
//! installed until the person clicks "Restart to update". Then the update downloads (Settings shows
//! progress), its signature is checked against the public key built into the app, the back end stops (so
//! none of its files are in use), the update is installed and the app starts again.
//!
//! A build without a public key (a local build) has updates off.

use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::json;
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::{Update, UpdaterExt};

use crate::log;

pub const DAILY: Duration = Duration::from_secs(24 * 60 * 60);

#[derive(Default)]
pub struct Updates {
    pending: Option<Update>,
    busy: bool,
}

pub struct UpdatesState(pub Mutex<Updates>);

pub fn configured(app: &AppHandle) -> bool {
    app.config()
        .plugins
        .0
        .get("updater")
        .and_then(|u| u.get("pubkey"))
        .and_then(|k| k.as_str())
        .map(|k| !k.trim().is_empty())
        .unwrap_or(false)
}

fn report(app: &AppHandle, value: serde_json::Value) {
    crate::shell::report_update(app, value);
}

pub fn check(app: &AppHandle) {
    if !configured(app) {
        report(app, json!({"state": "off"}));
        return;
    }
    {
        let state = app.state::<UpdatesState>();
        let mut u = state.0.lock().unwrap();
        if u.busy {
            return;
        }
        u.busy = true;
    }
    report(app, json!({"state": "checking"}));
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let result = match app.updater() {
            Ok(updater) => updater.check().await,
            Err(e) => Err(e),
        };
        let state = app.state::<UpdatesState>();
        let mut u = state.0.lock().unwrap();
        u.busy = false;
        match result {
            Ok(Some(update)) => {
                log!("version {} is available", update.version);
                let value = json!({"state": "available", "version": update.version, "notes": update.body});
                u.pending = Some(update);
                drop(u);
                report(&app, value);
            }
            Ok(None) => {
                u.pending = None;
                drop(u);
                report(&app, json!({"state": "none"}));
            }
            Err(e) => {
                log!("couldn't check for updates: {e}");
                drop(u);
                report(&app, json!({"state": "error", "error": friendly(&e.to_string())}));
            }
        }
    });
}

/// The .deb update installs with pkexec (or sudo), which can ask for a password.
fn asks_password() -> bool {
    matches!(tauri::utils::platform::bundle_type(), Some(tauri::utils::config::BundleType::Deb))
}

fn friendly(error: &str) -> String {
    let lower = error.to_lowercase();
    if lower.contains("signature") {
        "The update's signature didn't match, so it wasn't installed.".into()
    } else if lower.contains("dns")
        || lower.contains("connect")
        || lower.contains("timed out")
        || lower.contains("network")
    {
        "Couldn't reach GitHub. Check the internet connection and try again.".into()
    } else {
        "Couldn't get the update. Try again later.".into()
    }
}

/// "Restart to update": download, check, stop the back end, install, start again.
pub fn install(app: &AppHandle) {
    let update = {
        let state = app.state::<UpdatesState>();
        let mut u = state.0.lock().unwrap();
        if u.busy {
            return;
        }
        let Some(update) = u.pending.clone() else { return };
        u.busy = true;
        update
    };
    let version = update.version.clone();
    report(app, json!({"state": "downloading", "version": version, "progress": 0.0}));
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let mut got: u64 = 0;
        let mut last = Instant::now();
        let progress_app = app.clone();
        let progress_version = version.clone();
        // download() checks the signature before it returns anything.
        let bytes = update
            .download(
                move |chunk, total| {
                    got += chunk as u64;
                    if last.elapsed() > Duration::from_millis(500) {
                        last = Instant::now();
                        let fraction = total.filter(|t| *t > 0).map(|t| (got as f64 / t as f64).min(1.0));
                        report(
                            &progress_app,
                            json!({"state": "downloading", "version": progress_version, "progress": fraction}),
                        );
                    }
                },
                || {},
            )
            .await;
        let bytes = match bytes {
            Ok(b) => b,
            Err(e) => {
                log!("the update didn't download: {e}");
                app.state::<UpdatesState>().0.lock().unwrap().busy = false;
                report(&app, json!({"state": "error", "version": version, "error": friendly(&e.to_string())}));
                return;
            }
        };
        report(&app, json!({"state": "installing", "version": version}));
        // So the page shows it before the back end stops.
        let told = crate::shell::flush(&app).await;
        log!("installing version {version}{}", if told { "" } else { " (the page wasn't told in time)" });
        let app2 = app.clone();
        // Stopping the back end waits on it, so it runs on a thread of its own.
        let _ = tauri::async_runtime::spawn_blocking(move || {
            crate::window::show_installing(&app2, &version, asks_password());
            crate::backend::stop(&app2);
            match update.install(bytes) {
                // Windows never gets here: its installer takes over and starts the new version.
                Ok(()) => {
                    log!("installed version {version}; restarting");
                    app2.restart();
                }
                Err(e) => {
                    log!("the update didn't install: {e}");
                    app2.state::<UpdatesState>().0.lock().unwrap().busy = false;
                    crate::shell::report_update(
                        &app2,
                        json!({"state": "error", "version": version,
                               "error": "The update didn't install. Your current version still works; try again later."}),
                    );
                    crate::window::show_starting(&app2);
                    crate::backend::start(&app2);
                }
            }
        })
        .await;
    });
}
