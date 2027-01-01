//! System notifications. Clicking one opens the screen it's about (or shows a saved file in its folder).
//! They're only shown while the window isn't in front: when it is, the page itself already shows the news.

use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

use notify_rust::{Notification, NotificationResponse};
use tauri::AppHandle;
use tauri_plugin_opener::OpenerExt;

use crate::log;

/// Each notification waits for its click on a thread of its own; this caps how many wait at once.
static WAITING: AtomicUsize = AtomicUsize::new(0);
const MAX_WAITING: usize = 8;

pub fn init(app: &AppHandle) {
    #[cfg(target_os = "macos")]
    {
        // Show them as ClipMaker's (with its icon), not as another app's.
        let _ = notify_rust::set_application(&app.config().identifier);
    }
    let _ = app;
}

fn build(app: &AppHandle, title: &str, body: &str) -> Notification {
    let mut n = Notification::new();
    n.summary(title).body(body).appname("ClipMaker");
    #[cfg(all(unix, not(target_os = "macos")))]
    {
        // Lets a click on the notification itself count (GNOME, KDE and others), and names the app.
        // The menu entry is ClipMaker.desktop (named after the product); the icon is clipmaker.png.
        n.action("default", "Open").hint(notify_rust::Hint::DesktopEntry(app.package_info().name.clone()));
        n.icon("clipmaker");
    }
    #[cfg(windows)]
    {
        // The installer registers the app under its identifier; before that (in development) this falls back
        // to the system's default sender.
        if !cfg!(debug_assertions) {
            n.app_id(&app.config().identifier);
        }
    }
    let _ = app;
    n
}

fn show_then<F: FnOnce() + Send + 'static>(app: &AppHandle, title: &str, body: &str, on_click: F) {
    let n = build(app, title, body);
    let title = title.to_string();
    std::thread::spawn(move || {
        if WAITING.fetch_add(1, Ordering::SeqCst) >= MAX_WAITING {
            WAITING.fetch_sub(1, Ordering::SeqCst);
            let _ = n.show(); // shown without waiting for a click
            return;
        }
        match n.show() {
            Ok(handle) => {
                let _ = handle.wait_for_response(move |response: &NotificationResponse| {
                    if matches!(response, NotificationResponse::Default | NotificationResponse::Action(_)) {
                        on_click();
                    }
                });
            }
            Err(e) => log!("couldn't show the notification \"{title}\": {e}"),
        }
        WAITING.fetch_sub(1, Ordering::SeqCst);
    });
}

/// A notification from the back end (clips ready, an export finished, something failed ...).
pub fn show(app: &AppHandle, title: &str, body: &str, link: &str) {
    let app2 = app.clone();
    let link = link.to_string();
    show_then(app, title, body, move || crate::window::open_screen(&app2, &link));
}

pub fn show_plain(app: &AppHandle, title: &str, body: &str) {
    let app2 = app.clone();
    show_then(app, title, body, move || crate::window::show(&app2));
}

/// A download finished: clicking shows the file in its folder.
pub fn saved(app: &AppHandle, name: &str, path: PathBuf) {
    let app2 = app.clone();
    show_then(app, "Saved to your Downloads folder", name, move || {
        if let Err(e) = app2.opener().reveal_item_in_dir(&path) {
            log!("couldn't show the file: {e}");
        }
    });
}
