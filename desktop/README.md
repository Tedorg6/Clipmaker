# The desktop app

A small native shell (Rust, [Tauri 2](https://tauri.app)) around the same back end and interface as the browser
version. The shell owns the window, the tray icon, start at login, notifications and updates; everything else is
the back end (Python, packed by PyInstaller) serving the interface on `127.0.0.1`, exactly as in the browser.

```
desktop/
  src-tauri/          the shell: tauri.conf.json, Cargo.toml, src/*.rs, icons/
  splash/             the page shown while the back end starts, or when it couldn't
  backend.spec        PyInstaller recipe for the back end
  scripts/            build_backend.py, smoke_backend.py, smoke_app.py, test_shell.py, test_update.py,
                      make_sample_project.py, make_latest_json.py
  icon/               the icon's source (SVG) and how it's drawn
```

Screenshots of the app's own screens (the window, Settings > Desktop app in each update state, moving the data,
the first-run offer, installing an update, the problem page) are in `docs/screenshots/desktop/`.

## How the two halves talk

- The shell starts `backend/clipmaker-backend` (from the app's resources) with `CLIPMAKER_DESKTOP=1` and a
  random 64-character secret in `CLIPMAKER_SHELL_TOKEN`, and its standard input as a pipe. The back end picks a
  free port and prints `CLIPMAKER-READY {"port", "url", "version"}`, or `CLIPMAKER-ERROR {"code"}` (for instance
  when another ClipMaker already uses the data folder). It stops when its standard input closes, so it never
  outlives the shell, even if the shell is killed.
- Every 1.5 seconds (and at once when something changes on its side) the shell calls
  `GET /api/desktop/shell/poll` with the secret in `X-ClipMaker-Shell`: requests the page passed on (switch start
  at login, check for or install an update, pick a folder, restart), notifications to show, and the tray's status
  line. It reports back with `POST /api/desktop/shell/report` (its version, start at login, update state and
  progress, a chosen folder, whether the window is in front). See `backend/services/desktop.py` and
  `backend/api/desktop.py`.
- The page never talks to the shell directly: it has no Tauri API at all (`withGlobalTauri` is off, no commands,
  no capabilities). It asks the back end, which queues the request for the shell. So the page has exactly the
  rights it has in a browser.
- The window only ever shows the splash page or the back end's own address; links elsewhere open in the normal
  browser, and downloads are only accepted from the back end. They go to the system's Downloads folder, or
  `~/Downloads` on a Linux system that doesn't name one.
- On Linux the window is WebKitGTK, which plays video through GStreamer: the AppImage carries GStreamer and its
  plug-ins (`bundleMediaFramework`), and the .deb depends on `gstreamer1.0-plugins-base`, `-good` and `-libav`
  (H.264 and AAC). Without them the part of the window that draws pages stopped on the first screen with a clip.
  If it ever stops, the shell loads the page again, and a second time within 30 seconds shows a page saying so.
- While an update installs, the window shows "Installing ClipMaker x.y.z" (and, for the .deb, that the computer
  may ask for a password) until the new version starts.
- If the back end stops unexpectedly, the shell starts it again once; a second time in 10 minutes, the window
  explains it and offers Try again and the logs folder.
- Logs: the shell writes `desktop.log` and the back end's error output `backend-output.log` to the app's log
  folder (Linux `~/.local/share/io.github.tedorg6.clipmaker/logs`, macOS `~/Library/Logs/io.github.tedorg6.clipmaker`,
  Windows `%LOCALAPPDATA%\io.github.tedorg6.clipmaker\logs`); the back end's own logs are in the data folder.

## Building it

You need Rust, Node 22, uv, and on Linux `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev
libxdo-dev patchelf gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-libav` (the AppImage takes
copies of the GStreamer plug-ins installed where it's built).

```sh
uv sync --group desktop
(cd frontend && npm ci && npm run build)
uv run --group desktop python desktop/scripts/build_backend.py     # about 900 MB, in desktop/build/dist
uv run --group desktop python desktop/scripts/smoke_backend.py
cd desktop && npm ci
npx tauri build --config src-tauri/tauri.release.conf.json --bundles deb,appimage   # or nsis, or app,dmg
```

`tauri.release.conf.json` adds the packed back end to the app; without it (`npx tauri dev`, or `cargo run` in
`src-tauri`), the shell runs the back end from this checkout's `.venv` instead, which is quicker for working on
the shell.

The back end is a PyInstaller folder rather than a single file: a single file would unpack several hundred MB to
a temporary folder every time ClipMaker starts.

The installers are built for every system by `.github/workflows/desktop.yml` (Actions > Desktop app > Run
workflow), which also tests each one, and publishes a release when asked.

## Tests

- `smoke_backend.py`: the packed back end starts, answers and stops.
- `smoke_app.py INSTALLER`: installs the app from its installer, opens it, checks it connects, switches start at
  login on and off, quits it with `--quit` and checks nothing is left running (Windows, macOS, Linux).
- `test_shell.py APP`: on Linux, with a virtual screen: the window, start at login, a second start, the folder
  picker, a notification whose click opens a project with clips (video on screen), Download all saving to
  `~/Downloads`, crash recovery and the problem page, quitting. The project comes from `make_sample_project.py`,
  which runs the real pipeline on a generated video with a hand-written transcript, so nothing is downloaded.
- `test_update.py OLD NEW`: on Linux, a signed update end to end, with a local server standing in for GitHub:
  none newer, a tampered update refused, the genuine one downloaded, installed and restarted into. Both builds
  must be made with a throwaway key and `{"plugins": {"updater": {"endpoints": ["http://127.0.0.1:8799/latest.json"],
  "dangerousInsecureTransportProtocol": true}}}` added with `--config`.

## The updater key

Updates are signed with a private key that only you have; each installed app carries the matching public key and
refuses any update not signed with it. Until the key is set up, installers are built without automatic updates.

1. On your own computer, in this folder: `npx tauri signer generate -w ~/clipmaker-updater.key`. Give it a
   password when it asks. It writes the private key to that file and the public key next to it (`.pub`).
2. Keep the private key and its password in your password manager (as a secure note with the file attached).
   If you lose it, installed apps can't be updated any more (people would have to download the app again); if
   someone else gets it, they could make updates your users' apps would accept.
3. In the repository on GitHub: **Settings > Secrets and variables > Actions**:
   - **Secrets**: `TAURI_SIGNING_PRIVATE_KEY` = the contents of the private key file, and
     `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` = its password.
   - **Variables**: `TAURI_UPDATER_PUBKEY` = the contents of the `.pub` file.
4. Delete the key file from your computer once it's safely stored. Never commit it.

Then run the workflow with "Publish a release" ticked. The release includes `latest.json`, which every installed
app reads from `https://github.com/Tedorg6/clipmaker/releases/latest/download/latest.json` when it starts and
once a day. Before publishing a new version, raise the version in `backend/config.py`, `pyproject.toml`,
`desktop/package.json`, `desktop/src-tauri/tauri.conf.json` and `Cargo.toml` (a test checks they match), and add
its notes to `CHANGELOG.md`: they show in the app when it offers the update.

## Signing the apps themselves

The installers aren't code-signed, so Windows SmartScreen and macOS Gatekeeper warn the first time (the main
README says how to open them anyway). Signing needs a paid certificate: an Apple Developer account for
notarization, and a code-signing certificate for Windows. Both can be added to the workflow later without
changing the app.
