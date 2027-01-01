//! The tray icon (the menu bar on a Mac): open the window, see what's running, quit.
//! Pausing, resuming and the next scheduled post join this menu with Autopilot and the posting plan.

use std::sync::Mutex;

use tauri::image::Image;
use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, Wry};

pub struct TrayState {
    status: MenuItem<Wry>,
    last: Mutex<String>,
}

pub fn create(app: &AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "open", "Open ClipMaker", true, None::<&str>)?;
    let status = MenuItem::with_id(app, "status", "Starting…", false, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Quit ClipMaker", true, None::<&str>)?;
    let menu = Menu::with_items(
        app,
        &[&open, &PredefinedMenuItem::separator(app)?, &status, &PredefinedMenuItem::separator(app)?, &quit],
    )?;

    // A black outline on a Mac (it adapts to light and dark menu bars); the coloured icon elsewhere.
    let builder = TrayIconBuilder::with_id("main");
    let builder = if cfg!(target_os = "macos") {
        builder.icon_templated(Image::from_bytes(include_bytes!("../icons/tray-template.png"))?)
    } else {
        builder.icon(Image::from_bytes(include_bytes!("../icons/tray.png"))?)
    };

    builder
        .tooltip("ClipMaker")
        .menu(&menu)
        .show_menu_on_left_click(cfg!(target_os = "macos"))
        .on_menu_event(|app, event| match event.id().as_ref() {
            "open" => crate::window::show(app),
            "quit" => crate::quit(app),
            _ => {}
        })
        .on_tray_icon_event(|tray, event| {
            // Windows and most Linux desktops: a click on the icon opens the window; the menu is on the right button.
            if cfg!(target_os = "macos") {
                return;
            }
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = event {
                crate::window::show(tray.app_handle());
            }
        })
        .build(app)?;

    app.manage(TrayState { status, last: Mutex::new(String::new()) });
    Ok(())
}

pub fn set_status(app: &AppHandle, text: &str) {
    let Some(state) = app.try_state::<TrayState>() else { return };
    let text: String = text.chars().take(80).collect();
    let mut last = state.last.lock().unwrap();
    if *last == text {
        return;
    }
    *last = text.clone();
    let _ = state.status.set_text(&text);
    if let Some(tray) = app.tray_by_id("main") {
        let _ = tray.set_tooltip(Some(format!("ClipMaker: {text}")));
    }
}
