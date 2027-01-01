//! Starting, watching and stopping the back end (the packaged Python program in resources/backend).
//!
//! The back end gets a fresh secret in CLIPMAKER_SHELL_TOKEN and a pipe on its standard input. It prints
//! `CLIPMAKER-READY {"url": ...}` once it answers, and stops cleanly (with its worker and any ffmpeg) as soon
//! as the pipe closes: when we quit, and also if this app crashes. If it stops by itself, it's started again
//! once; if that fails too, the window shows what happened with a Try again button.

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Deserialize;
use tauri::{AppHandle, Manager};

use crate::log;

const START_TIMEOUT: Duration = Duration::from_secs(180);
const STOP_TIMEOUT: Duration = Duration::from_secs(15);

#[derive(Default)]
pub struct Backend {
    child: Option<Child>,
    stdin: Option<ChildStdin>,
    pub url: Option<String>,
    pub token: String,
    generation: u64,
    stopping: bool,
    crashes: u32,
    error: Option<String>,
}

pub struct BackendState(pub Mutex<Backend>);

#[derive(Deserialize)]
struct Ready {
    url: String,
}

#[derive(Deserialize)]
struct StartError {
    code: String,
}

fn new_token() -> String {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).expect("the system has no random numbers");
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

/// The back end program: the packaged one in the app's resources, or in development (`tauri dev`, before the
/// back end is packaged) the project's own Python.
fn command(app: &AppHandle) -> Command {
    let exe = if cfg!(windows) { "clipmaker-backend.exe" } else { "clipmaker-backend" };
    if let Ok(dir) = app.path().resource_dir() {
        let packaged = dir.join("backend").join(exe);
        if packaged.is_file() {
            return Command::new(packaged);
        }
    }
    if !cfg!(debug_assertions) {
        // An installed app always has it; if it's gone, the start fails and the window says so.
        let dir = app.path().resource_dir().unwrap_or_default();
        return Command::new(dir.join("backend").join(exe));
    }
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..");
    let python = if cfg!(windows) { root.join(".venv/Scripts/python.exe") } else { root.join(".venv/bin/python") };
    let mut cmd = Command::new(python);
    cmd.args(["-m", "backend.main"]).current_dir(root);
    cmd
}

pub fn start(app: &AppHandle) {
    let state = app.state::<BackendState>();
    let mut b = state.0.lock().unwrap();
    if b.child.is_some() {
        return;
    }
    b.generation += 1;
    b.stopping = false;
    b.url = None;
    b.error = None;
    b.token = new_token();
    let generation = b.generation;

    let mut cmd = command(app);
    cmd.env("CLIPMAKER_DESKTOP", "1")
        .env("CLIPMAKER_SHELL_TOKEN", &b.token)
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped());
    match crate::logfile::dir().and_then(|d| std::fs::File::create(d.join("backend-output.log")).ok()) {
        Some(f) => cmd.stderr(Stdio::from(f)),
        None => cmd.stderr(Stdio::null()),
    };
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: no console window, for it or its programs
    }
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => {
            log!("couldn't start the back end {:?}: {e}", cmd.get_program());
            b.error = Some("missing".into());
            drop(b);
            crate::window::show_problem(app, "missing");
            return;
        }
    };
    log!("started the back end (pid {})", child.id());
    b.stdin = child.stdin.take();
    let stdout = child.stdout.take();
    b.child = Some(child);
    drop(b);

    // Read its output: the ready line (or an error), then keep reading so it never blocks on a full pipe.
    if let Some(out) = stdout {
        let app = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(out).lines().map_while(Result::ok) {
                if let Some(json) = line.strip_prefix("CLIPMAKER-READY ") {
                    if let Ok(ready) = serde_json::from_str::<Ready>(json) {
                        on_ready(&app, generation, ready.url);
                    }
                } else if let Some(json) = line.strip_prefix("CLIPMAKER-ERROR ") {
                    if let Ok(err) = serde_json::from_str::<StartError>(json) {
                        log!("the back end refused to start: {}", err.code);
                        let state = app.state::<BackendState>();
                        state.0.lock().unwrap().error = Some(err.code);
                    }
                }
            }
        });
    }

    let app = app.clone();
    std::thread::spawn(move || watch(app, generation));
}

fn on_ready(app: &AppHandle, generation: u64, url: String) {
    let state = app.state::<BackendState>();
    let mut b = state.0.lock().unwrap();
    if b.generation != generation || !url.starts_with("http://127.0.0.1:") {
        return;
    }
    log!("the back end is ready at {url}");
    b.url = Some(url.clone());
    drop(b);
    crate::window::open_interface(app, &url);
}

/// Watch the back end until it stops; restart it once if it stopped by itself.
fn watch(app: AppHandle, generation: u64) {
    let started = Instant::now();
    loop {
        std::thread::sleep(Duration::from_millis(400));
        let state = app.state::<BackendState>();
        let mut b = state.0.lock().unwrap();
        if b.generation != generation {
            return;
        }
        if b.url.is_none() && started.elapsed() > START_TIMEOUT {
            log!("the back end didn't answer within {} s", START_TIMEOUT.as_secs());
            if let Some(mut c) = b.child.take() {
                let _ = c.kill();
                let _ = c.wait();
            }
            b.stdin = None;
            b.error = Some("timeout".into());
            drop(b);
            crate::window::show_problem(&app, "timeout");
            return;
        }
        let exited = match b.child.as_mut().map(|c| c.try_wait()) {
            Some(Ok(Some(status))) => Some(status),
            Some(Ok(None)) => None,
            Some(Err(_)) | None => return,
        };
        let Some(status) = exited else { continue };
        b.child = None;
        b.stdin = None;
        b.url = None;
        if b.stopping {
            return;
        }
        log!("the back end stopped by itself ({status})");
        if let Some(code) = b.error.clone() {
            drop(b);
            crate::window::show_problem(&app, &code);
            return;
        }
        if started.elapsed() > Duration::from_secs(600) {
            b.crashes = 0; // it ran fine for a while: this counts as a first crash again
        }
        b.crashes += 1;
        let again = b.crashes <= 1;
        drop(b);
        if again {
            crate::window::show_starting(&app);
            start(&app);
        } else {
            crate::window::show_problem(&app, "crashed");
        }
        return;
    }
}

/// Stop the back end cleanly: close its pipe and wait (at most 15 seconds), then make sure it's gone.
pub fn stop(app: &AppHandle) {
    let state = app.state::<BackendState>();
    let mut b = state.0.lock().unwrap();
    b.stopping = true;
    b.url = None;
    b.stdin = None; // closing the pipe tells it to stop
    let Some(mut child) = b.child.take() else { return };
    drop(b);
    let t = Instant::now();
    while t.elapsed() < STOP_TIMEOUT {
        if let Ok(Some(status)) = child.try_wait() {
            log!("the back end stopped ({status}) in {} ms", t.elapsed().as_millis());
            return;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    log!("the back end didn't stop in time; ending it");
    let _ = child.kill();
    let _ = child.wait();
}

/// Start again after the person clicks Try again, or after the data folder moved.
pub fn restart(app: &AppHandle, reset_crashes: bool) {
    stop(app);
    if reset_crashes {
        app.state::<BackendState>().0.lock().unwrap().crashes = 0;
    }
    crate::window::show_starting(app);
    start(app);
}

pub fn url_and_token(app: &AppHandle) -> Option<(String, String)> {
    let state = app.state::<BackendState>();
    let b = state.0.lock().unwrap();
    b.url.clone().map(|u| (u, b.token.clone()))
}
