//! The ClipMaker desktop app: a window and a tray icon around the back end (the same program as the browser
//! version, packaged with its own Python, ffmpeg and Deno). See desktop/README.md for how it fits together.

mod backend;
mod logfile;
mod login;
mod notify;
mod shell;
mod tray;
mod updates;
mod window;

use std::sync::Mutex;

use tauri::{AppHandle, Manager, RunEvent, WindowEvent};
use tauri_plugin_autostart::MacosLauncher;

/// The argument start-at-login adds: start in the tray without opening the window.
const AT_LOGIN: &str = "--autostart";
/// `clipmaker --quit` asks a running ClipMaker to quit cleanly (and does nothing if none is running).
const QUIT: &str = "--quit";

pub fn quit(app: &AppHandle) {
    log!("quitting");
    if let Some(w) = window::main_window(app) {
        let _ = w.hide();
    }
    app.exit(0); // RunEvent::Exit below stops the back end
}

/// The first time the window is closed, say that ClipMaker is still running (once ever).
fn tip_after_first_close(app: &AppHandle) {
    let Ok(dir) = app.path().app_data_dir() else { return };
    let marker = dir.join("closed-to-tray");
    if marker.exists() {
        return;
    }
    let _ = std::fs::create_dir_all(&dir);
    let _ = std::fs::write(&marker, b"");
    let where_ = if cfg!(target_os = "macos") { "the menu bar" } else { "the tray" };
    notify::show_plain(
        app,
        "ClipMaker is still running",
        &format!("Clips and exports carry on. Open it again from its icon in {where_}, or quit from there."),
    );
}

pub fn run() {
    // The updater installs this same provider before its requests; ours (to the back end) may come first.
    #[allow(deprecated)]
    let _ = rustls::crypto::ring::default_provider().install_default();
    let at_login = std::env::args().any(|a| a == AT_LOGIN);
    let quit_only = std::env::args().any(|a| a == QUIT);
    let app = tauri::Builder::default()
        // First, so a second start only brings this one to the front.
        .plugin(tauri_plugin_single_instance::init(|app, args, _cwd| {
            if args.iter().any(|a| a == QUIT) {
                quit(app);
            } else if !args.iter().any(|a| a == AT_LOGIN) {
                window::show(app);
            }
        }))
        .plugin(tauri_plugin_autostart::init(MacosLauncher::LaunchAgent, Some(vec![AT_LOGIN])))
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .manage(backend::BackendState(Mutex::new(backend::Backend::default())))
        .manage(shell::ShellState(Mutex::new(shell::Shell::default())))
        .manage(updates::UpdatesState(Mutex::new(updates::Updates::default())))
        .setup(move |app| {
            if quit_only {
                // The single-instance plugin has already passed this on to a running ClipMaker, if there is one.
                std::process::exit(0);
            }
            let handle = app.handle().clone();
            if let Ok(dir) = handle.path().app_log_dir() {
                logfile::init(dir);
            }
            log!("ClipMaker {} starting{}", handle.package_info().version, if at_login { " at login" } else { "" });
            notify::init(&handle);
            tray::create(&handle)?;
            window::create(&handle, at_login)?;
            backend::start(&handle);
            shell::start(&handle);
            Ok(())
        })
        .on_window_event(|window, event| match event {
            WindowEvent::CloseRequested { api, .. } => {
                // Closing the window keeps ClipMaker running in the tray; Quit is in the tray menu.
                api.prevent_close();
                let _ = window.hide();
                tip_after_first_close(window.app_handle());
            }
            WindowEvent::Focused(focused) => shell::set_focused(window.app_handle(), *focused),
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("ClipMaker couldn't start its window");

    app.run(|app, event| match event {
        RunEvent::Exit => backend::stop(app),
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => window::show(app),
        _ => {}
    });
}
