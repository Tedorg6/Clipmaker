//! Start at login, for this user only. On Windows the autostart plugin lets its library choose the key, and that
//! library writes the machine-wide Run key whenever the app runs as an administrator, which would start ClipMaker
//! for every user of the computer. The plugin has no setting for it, so on Windows we use the same library
//! directly, in per-user mode. Elsewhere the plugin already works per user (a LaunchAgent, an autostart entry).

use tauri::{AppHandle, Runtime};

#[cfg(windows)]
fn launcher<R: Runtime>(app: &AppHandle<R>) -> Result<auto_launch::AutoLaunch, String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    auto_launch::AutoLaunchBuilder::new()
        .set_app_name(&app.package_info().name)
        .set_app_path(&exe.display().to_string())
        .set_args(&[crate::AT_LOGIN])
        .set_windows_enable_mode(auto_launch::WindowsEnableMode::CurrentUser)
        .build()
        .map_err(|e| e.to_string())
}

pub fn is_enabled<R: Runtime>(app: &AppHandle<R>) -> Result<bool, String> {
    #[cfg(windows)]
    {
        launcher(app)?.is_enabled().map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    {
        use tauri_plugin_autostart::ManagerExt as _;
        app.autolaunch().is_enabled().map_err(|e| e.to_string())
    }
}

pub fn set<R: Runtime>(app: &AppHandle<R>, on: bool) -> Result<(), String> {
    #[cfg(windows)]
    {
        let l = launcher(app)?;
        if on { l.enable() } else { l.disable() }.map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    {
        use tauri_plugin_autostart::ManagerExt as _;
        let m = app.autolaunch();
        if on { m.enable() } else { m.disable() }.map_err(|e| e.to_string())
    }
}
