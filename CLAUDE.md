# ClipMaker: notes for working on this project

ClipMaker is a local app: paste a video link or drop a file, it finds the best moments, cuts them into
short vertical clips with word-by-word captions, and lets the user edit and download them. It runs on
the user's own computer (Mac, Windows, Linux) and opens in their browser.

## Run and test

```bash
./start.sh                      # what users run (start.command on Mac, start.bat on Windows)
uv run python -m backend.main   # same, without the uv check; CLIPMAKER_NO_BROWSER=1 to skip opening a tab
uv run pytest                   # fast tests (default skips network and model tests)
uv run pytest -m slow           # full pipeline on generated test videos (needs ffmpeg)
uv run pytest -m "network or model"   # real downloads / real speech model; needs internet
cd frontend && npm run test:e2e # browser tests (Playwright) on the real app in a fresh data folder;
                                # includes accessibility checks (axe) in light and dark, and phone sizes
cd frontend && npm run build    # rebuild the interface; frontend/dist is committed so users never need Node
cd frontend && npm run dev      # live-reload UI on :5173 (start the backend with CLIPMAKER_DEV=1)
uv run python scripts/gen_openapi.py && (cd frontend && npm run types)   # after changing backend/models.py
```

Environment variables: `CLIPMAKER_DATA` (data folder, default `./data`), `CLIPMAKER_PORT`,
`CLIPMAKER_NO_BROWSER=1`, `CLIPMAKER_NO_KEYRING=1` (key goes in `data/.api_key`), `CLIPMAKER_FFMPEG` /
`CLIPMAKER_FFPROBE` (use these binaries), `CLIPMAKER_FORCE_STATIC_FFMPEG=1`, `CLIPMAKER_DEV=1`,
`CLIPMAKER_TEST_LOCAL_LINKS=1` (browser tests only: allows links to 127.0.0.1 so tests can serve videos).

## Key decisions

- **Two processes.** `backend.main` serves the API and the built interface on 127.0.0.1 only and
  starts `backend.worker` as a child. The worker runs jobs from the `jobs` table in two lanes
  (processing, rendering). It exits when the server's pipe closes, killing its own child programs.
- **Each pipeline stage is a plain typed function** in `backend/pipeline/` that writes its result to
  the project folder (`info.json`, `media.json`, `transcript.json`, `signals.json`, clips). On restart
  `runner.process_project` skips stages whose files exist, so work resumes after a crash.
- **Data model:** SQLite at `data/clipmaker.db`, migrations in `backend/db.py` (`PRAGMA user_version`).
  Pydantic models in `backend/models.py` are the source of truth; the frontend types are generated.
- **Friendly errors:** every failure the user can see is a code in `backend/errors.py` (title, what
  happened, one action). Raise `ClipMakerError(code, details)`. Details go behind "Show details".
- **Tools:** ffmpeg from the system if it has the filters we need (`ass`, `loudnorm`, `crop`,
  `sendcmd`, `gblur`), otherwise the `static-ffmpeg` package. yt-dlp runs as `python -m yt_dlp` with
  Deno for YouTube; "Update downloader" installs a newer yt-dlp into `data/tools/yt-dlp` (never touches
  the locked environment). Speech: faster-whisper, models in `data/models`. Faces: OpenCV YuNet.
- **AI mode** (optional): Anthropic SDK, model ids and prices only in `backend/config.py`. The model gets
  numbered sentences and answers with sentence numbers; it never sees or returns timestamps. Any AI
  failure falls back to free mode with a notice.
- **Captions** are laid out once in Python (`pipeline/captions.py`); the editor preview asks the API for
  the same layout and draws it with the same font files, so preview and render match.
- **Clip boundaries** always start and end on sentence edges. Never join separate parts of a video into
  one clip and never reorder speech: a clip is one continuous stretch, so nobody appears to say
  something they didn't.

## Rules (from the brief, section 16)

- Working software over impressive code. No placeholders, fake data, TODO stubs or buttons that do
  nothing. Never claim something works without running it.
- Fix causes, not symptoms. Pin dependencies (uv.lock, package-lock.json) and keep them few.
- Ask the user before anything that costs money, deletes files outside the project, or installs
  system-wide software. Don't change what they asked for without telling them.
- Security: listen on 127.0.0.1 only; check Host and Origin; run programs with argument lists, never
  a shell string; treat links, titles, file names and transcripts as untrusted data; never serve files
  outside the data folder; the API key lives in the keychain (or a 0600 file), is never logged and never
  sent back to the browser.
- Privacy: no analytics. Outside traffic is only the video download, first-run model/tool downloads,
  updates the user asks for, and in AI mode the transcript text sent to Anthropic.
- The app is for videos the user owns or may use: no ways around DRM, paywalls, logins or private videos.
- Plain words in the interface: "shape" not "aspect ratio", "listening" not "transcription".
- Every program we start gets `stdin=subprocess.DEVNULL` (and the worker keeps its pipe from the app to
  itself): on Windows a child that shares the worker's stdin hangs while the parent-watch thread reads it.
- Write text files with `newline="\n"` so they are the same on every system.
- CI (`.github/workflows/check.yml`, started by hand) runs the tests on Windows, Mac and Linux, starts the
  app with each start file, and runs the browser tests; the Mac job can wait long for a free machine.
