//! A small log for the desktop app itself (the back end keeps its own logs in the data folder).
//! It lives in the system's usual log folder for apps, and never holds secrets.

use std::fs::OpenOptions;
use std::io::Write;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

static PATH: OnceLock<PathBuf> = OnceLock::new();
static LOCK: Mutex<()> = Mutex::new(());
const MAX_BYTES: u64 = 1_000_000;

pub fn init(dir: PathBuf) {
    let _ = std::fs::create_dir_all(&dir);
    let _ = PATH.set(dir.join("desktop.log"));
}

pub fn dir() -> Option<PathBuf> {
    PATH.get().and_then(|p| p.parent().map(|d| d.to_path_buf()))
}

pub fn write(line: &str) {
    let Some(path) = PATH.get() else { return };
    let _guard = LOCK.lock();
    if std::fs::metadata(path).map(|m| m.len() > MAX_BYTES).unwrap_or(false) {
        let _ = std::fs::rename(path, path.with_extension("log.1"));
    }
    let secs = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(path) {
        let _ = writeln!(f, "{secs} {line}");
    }
    if cfg!(debug_assertions) {
        eprintln!("[desktop] {line}");
    }
}

#[macro_export]
macro_rules! log {
    ($($arg:tt)*) => { $crate::logfile::write(&format!($($arg)*)) };
}
