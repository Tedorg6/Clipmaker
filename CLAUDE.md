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
cd frontend && npm test         # interface unit tests (vitest): design tokens (no stray hex colors,
                                # contrast in both themes), and later wheel physics and timeline math
cd frontend && npm run build    # rebuild the interface; frontend/dist is committed so users never need Node
cd frontend && npm run dev      # live-reload UI on :5173 (start the backend with CLIPMAKER_DEV=1);
                                # http://127.0.0.1:5173/styleguide shows every token and component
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

## Update 2: a fresh look, a full editor, and a length wheel

The user said "just go" to every recommended answer, so these are decided:

- **Design direction "Edit Bay"** (dark editing suite, amber as the one accent), with a light theme
  "Light table". Theme: System (default), Dark or Light, chosen in Settings, kept in the browser.
- **Tool priority:** text and titles, captions, stickers and emoji, music and sound effects, filters and
  color, effects and transitions, speed and zoom, layouts.
- **Editor:** Simple by default, Advanced behind a remembered switch; switching never changes the clip.
  Full editing on a computer, simple editing on a phone.
- **Emoji:** about 500 common Noto emoji bundled as images (Apache 2.0), not all 3,700.
- **Not used:** mediabunny (MPL, 12 MB) and libass in the browser (LGPL). Preview uses `<video>`
  elements and a WebGL2 compositor; text is laid out once in Python as captions are.
- **A "Check speed" button** in Settings measures the speed targets on the user's own computer.
- **Cutting inside speech** (edit by text, fillers, pauses, fit to length): the user's own cuts are
  allowed; automatic suggestions only drop whole sentences or the listed filler words, never reorder,
  and are always shown for review first.
- **Preview matches export by sharing inputs:** all color (looks and adjustments) is baked into one
  generated 3D LUT used by both; grain and vignette are generated images used by both; text line
  breaks are computed once. Registry entries that fail the parity test are hidden.
- 60 fps exports use H.264 level 4.2; reverse works in chunks (ffmpeg's reverse holds every frame).
- Milestones as in the brief, section 13; the effect registry and parity test start in milestone 5.

## Design system (brief section 3)

- **Tokens:** `frontend/src/styles/tokens.css` is the only place for interface colors (both themes),
  mapped into Tailwind in `src/index.css`, which also switches off Tailwind's default colors, sizes,
  radii and shadows. Colors that are part of the video (caption colors, black bars) live in
  `src/content/colors.ts`. `src/styles/tokens.test.ts` fails on any other hex color and checks
  contrast: text 4.5 : 1 and controls and track colors 3 : 1 on every surface, in both themes. The
  light theme uses darker shades of the track colors and amber for that reason.
- **Canvas drawing** reads tokens with `token("--amber")` from `src/theme.ts`.
- **Fonts:** Bricolage Grotesque (display, `font-display`) and Atkinson Hyperlegible Next (UI), both
  bundled from `@fontsource-variable` (OFL, licenses in `backend/assets/licenses/`). Timecodes use
  `tabular` (tabular figures), never monospace. Type scale 12/14/16/20/25/31/39/61 (`text-xs` ...
  `text-4xl`); body at least 14 px in panels, 16 px on pages.
- **Radii:** `rounded-sm` 4 (small, timeline items), `rounded-md` 8 (panels, inputs, buttons),
  `rounded-lg` 14 (preview, big surfaces), `rounded-full` pills. Depth comes from surface steps
  (bay, panel, raised); `shadow-float` only on floating things (menus, tooltips, dialogs, toasts).
- **Components** in `src/ui/` (import from `"../ui"`): Button (primary, secondary, quiet, danger),
  IconButton with tooltip and shortcut, Field, Input, TextArea, Select, Segmented, Slider with a typed
  value (double-click resets), Toggle, ColorPicker, Tabs, Menu, Dialog, Toast, Tooltip, ProgressBar,
  Spinner, Skeleton, EmptyState, ErrorPanel, Notice, Panel. Icons from lucide-react. Going somewhere
  is a link: `LinkButton` (pages inside the app) or `AnchorButton` (downloads, files); doing something
  is a `Button`. Menu items with `checked` make a list of choices (menuitemradio).
- **Screens:** pages sit in `max-w-6xl px-4 sm:px-6` (Settings and Progress narrower), headings left
  aligned in Bricolage. Choices for new clips are one compact row of menus that show their values
  (`components/OptionsRow.tsx`). Progress shows `components/ProgressStrip.tsx` (pictures from the
  video, lit while listening, amber brackets over found moments). Results: best clip large on top
  (`ClipCard feature`), the rest in a phone-shaped grid; one preview plays at a time. The Library
  lists videos as rows with their clip posters (`clip_posters` in the project summary). Settings
  groups explain themselves on the left. `/api/about` lists the bundled licenses for Settings.
- **States:** every control has hover, pressed, focus-visible and disabled looks. Focus ring: 2 px amber
  outline with a 2 px gap (global `:focus-visible`). Phones get 44 px targets (`pointer-coarse:`).
- **Motion:** 120 to 200 ms ease-out. Nothing plays by itself except progress, the playhead and the
  progress strip; skeletons stand still. Reduced motion: only fades of 100 ms or less, spinners stop.
- **Never:** purple or blue gradients, glowing blobs, blur everywhere; identical cards with the same
  shadow; all-caps labels or a small label above every heading; one emphasized word in a headline;
  arrows in buttons; monospace small labels; fake numbered markers (01, 02); fade-slide-up or hover
  animations everywhere; stock illustrations or emoji as decoration.
- **Words:** sentence case, plain verbs, no jargon ("Look", not "LUT"; "Make quieter when people
  talk", not "ducking"). "Export clip", then a toast "Exported".
- **Review loop after each milestone:** Playwright screenshots at 1440 x 900, 1024 x 768 and 390 x 844
  in both themes, remove one unnecessary element per screen, save to `docs/screenshots/after/`, and
  keep `docs/screenshots/index.html` (before and after side by side) up to date.

## Length wheel (brief section 4)

- **Stored choice:** `ClipOptions.clip_length` is `{mode:auto} | {mode:target,seconds} | {mode:range,min,max}`,
  seconds only from `config.WHEEL_SECONDS` (10 to 60 in fives, 75, 90, 120, 150, 180). Older projects
  only have `length` (auto/short/medium/long) and keep working. `boundaries.length_bounds(options)` is
  the one place that turns either into shortest and longest clip (a target allows 80 to 120 %); never
  read `config.LENGTHS` directly. The interface mirrors it in `src/wheel/physics.ts` (`lengthBounds`,
  `lengthSentence`) and `clipLengthOf()` in `OptionsRow.tsx` reads either form.
- **Estimate and Re-find:** `POST /api/projects/{id}/estimate-length` (free picking on the saved transcript,
  nothing sent anywhere, 6 to 250 ms) and `POST /api/projects/{id}/refind` (job kind `refind`, in
  `runner.PROJECT_JOBS`). Re-find keeps edited clips (`runner._clip_rows`: a new version, a render job,
  a draft, or rendering now) and replaces the rest only if new moments are found. In AI mode the request
  must carry `ai_cost_ok`, which the page sends after showing the cost.
- **The wheel** (`src/wheel/`): `physics.ts` is plain TS with unit tests (spring snap, fling, rubber band,
  wheel and trackpad steps, keys, typing). `LengthWheel` is one cylinder (role=slider, 44 px rows, five
  values showing, seven recycled rows, sprocket holes down both edges that
  move with it); longer values are below the band. `LengthPicker` adds a small "Set a range" link (Shortest and
  Longest wheels, the second pushed along). `RefindPanel` is the Results header version (estimate 250 ms after the wheel
  stops, only the newest answer counts). The tick sound is a localStorage switch (`wheel/tick.ts`), off
  by default, in Settings > Appearance.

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
- Ask before adding a dependency over about 5 MB or with an unusual license (update 2, section 12).
  Each milestone leaves the app usable; unfinished tools hide behind a development-only flag.
- Every program we start gets `stdin=subprocess.DEVNULL` (and the worker keeps its pipe from the app to
  itself): on Windows a child that shares the worker's stdin hangs while the parent-watch thread reads it.
- Write text files with `newline="\n"` so they are the same on every system.
- CI (`.github/workflows/check.yml`, started by hand) runs the tests on Windows, Mac and Linux, starts the
  app with each start file, and runs the browser tests; the Mac job can wait long for a free machine.
