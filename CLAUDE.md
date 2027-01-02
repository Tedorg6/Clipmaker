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
                                # contrast in both themes), wheel physics, timeline math and the editor store
cd frontend && npm run build    # rebuild the interface; frontend/dist is committed so users never need Node
uv run --group desktop python desktop/scripts/build_backend.py   # desktop app: see desktop/README.md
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
  one clip and never reorder speech: a clip the app picks is one continuous stretch, so nobody appears
  to say something they didn't. Only the user's own edits in the editor make cuts inside a clip.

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
- The start page saves its choices through `serialLatest` (`src/api/serial.ts`): one request at a time, newest
  value last. The server runs requests on several threads, so two saves a moment apart (typing "3" then "0")
  used to land in either order and could leave the older value.

## Timeline (brief section 6, milestone 5)

- **One document per clip** is the truth for editor, preview and export: `backend/timeline/document.py`
  (Pydantic, camelCase JSON, `schemaVersion`). Canvas, assets (`src` is always the project's own video),
  tracks (one main video track, overlay, one captions track, audio), markers. Times are timeline seconds
  except `sourceIn`/`sourceOut`. The main track is magnetic: items sit end to end, and a transition
  overlaps the two clips by its length (the next item starts that much earlier), so timeline time is
  export time. `problems()` lists everything impossible in plain words. TS types are generated from it.
- **Changing the shape** means bumping `SCHEMA_VERSION` and adding a step to `upgrade.UPGRADES`; a newer
  document is refused (`TooNew`), never guessed at.
- **Storage** (`timeline/store.py`): table `timelines` (one row per clip, `version` +1 on every save; a
  save from an older version gets 409 `edit_conflict`) and `snapshots` (an automatic restore point at
  most every 5 minutes, holding the state before the change; restoring first saves "before restore").
  An old clip gets its document the first time anything asks (`migrate.from_clip`). Saving a document
  also writes the old clip fields (`migrate.clip_fields`); the old editor's PATCH is carried into the
  document (`store.apply_clip_edit`). Database migration 2 copies the database to
  `clipmaker-before-editor.db` first.
- **Export** (`timeline/compiler.py`): `compile_export(doc, Context, Encoder)` is pure and returns args,
  graph and the files ffmpeg reads (graph.txt via `-filter_complex_script`, or `-/filter_complex` on
  ffmpeg 7+; captions.ass; crop*.cmd). Each main item is its own input (`-ss`/`-t`), framed with the same
  filters old clips used, then speed, `fps`, exact length (`tpad` + `trim`), joined with `concat` or
  `xfade` (offset = the next item's start). Sound: 48 kHz first, 10 ms fades at plain cuts, `atempo`
  steps of at most 2x, `amix normalize=0`, two-pass loudnorm (`measure=True` is the first pass).
  Piece fades, music, sound effects, loops, ducking and Clean up voice are in the graph too (see Sound).
  Anything a later milestone adds raises `CompileError` naming it. Golden files in `tests/golden/`
  (`UPDATE_GOLDEN=1` to rewrite, then read the diff). `pipeline/render.render_timeline` runs it with the
  hardware-encoder fallback; `runner.make_clip` works out the framing per main item and renders.
- **The old renderer is gone** from the app; a frozen copy in `tests/legacy_render.py` is the reference
  for `tests/test_timeline_render.py` (SSIM old versus timeline, must average above 0.98; it is 1.0).
- **Registry** (`timeline/registry.py`, `GET /api/registry`): transitions (xfade names), text animations,
  caption styles, fonts and stickers; looks and effects join in milestone 8. Entries that fail the parity
  test are hidden (see "Text, captions and stickers").
- **Routes:** `GET/PUT /api/clips/{id}/timeline` (`{version, document}`), `GET /api/clips/{id}/snapshots`,
  `POST /api/clips/{id}/snapshots/{sid}/restore`. Tables `assets`, `templates` and `exports` exist for
  later milestones.

## Editor, "Studio" (brief section 5, milestone 6)

- **Where:** `frontend/src/studio/`. `Studio.tsx` loads clip and timeline and lays out the bar, tool rail
  (drawers), preview, inspector and timeline (phone: tool row; an open tool replaces the timeline).
  The old editor (`screens/Editor.tsx`, `src/editor/`) is deleted; `geometry.ts` and `CaptionOverlay.tsx`
  moved here.
- **All timeline math is in `ops.ts`** (relayout, split, trim, move, transitions, snapping, what plays
  when, ruler steps, drop position). Components never do their own time arithmetic. Unit tests:
  `ops.test.ts`, `timeline-math.test.ts`, `store.test.ts` (`npx vitest run src/studio`).
- **Store** (`store.ts`): zustand + immer + zundo, one store per opened clip. `edit(label, recipe, group)`
  is the only way to change the document; edits with the same group (a drag, a slider) are one undo
  step, `endGroup()` closes it. An edit that changes nothing is no step and needs no save. `peek()` shows
  a choice on hover without saving. Immer drafts can't go through `structuredClone`: use `clone()`.
- **Saving** (`autosave.ts`): PUT one second after the last change, with the version; 409 opens the
  "changed in another window" dialog; failures retry (1 s up to 15 s). Every change is also copied to
  localStorage; the next open brings it back ("back" if the server still has the same version, an offer
  if not) and forgets a copy that matches the server. Leaving the page sends a keepalive save.
- **Preview** (`preview/engine.ts`, `preview/gl.ts`): three `<video>` elements (current, next, spare)
  follow the timeline; drift over 0.25 s seeks, smaller drift nudges playbackRate; a new seek replaces
  one still running. WebGL2 draws framing, the blurred or colored background (quarter size, sigma 10,
  -0.06 brightness, as the export) and the transitions, with shaders written to give the same pictures as
  ffmpeg's xfade (no ffmpeg code: the brief asks for our own); a 2D canvas is the fallback. Sound goes through WebAudio gains (volume, fades, mute, crossfades, ducking). Framing plans that
  follow faces come from the server (`framing.ts`, cached per piece); manual, middle and whole picture
  are worked out locally exactly as the backend does. Captions come from `POST
  /api/clips/{id}/timeline-captions` with the unsaved document. In development `window.__studio` is the
  engine and `window.__store` the store (also in a build, with `?test-hooks` in the address; `test-hooks.ts`).
- **Parity checked by hand in M6:** preview frame versus exported frame SSIM 0.98 (one piece, fit) and
  0.96 to 0.97 (two pieces with a crossfade, before, during and after it).
- **Export** flushes the save, then `POST /api/clips/{id}/render`; features a later milestone adds are
  refused with `cant_export` instead of rendering wrong. Each export keeps a restore point.
- **Accessibility:** pieces are Tab stops (arrows move, Alt+arrows trim), trim handles are sliders, the
  selection is announced with its start and end, icon buttons have labels, Escape closes a phone tool.
- **Speed:** measured numbers are in the README (`How long it takes`).

## Text, captions and stickers (brief section 5.6, milestone 7)

- **Document version 2** (`SCHEMA_VERSION = 2`, step in `upgrade.py`): overlay tracks hold text, sticker
  (emoji), image, shape and progress items, each with a transform, keyframes and in/out/loop animations.
  The captions track adds per-word fixes (`wordEdits`), retimes (`wordTimes`, source seconds), breaks,
  emoji and a saved look. Edit by text cuts the main track (`caption-ops.ts`: `cutSource`, `restoreSource`;
  a cut runs from just before the first word to just after the last, never into a neighbour).
- **One layout, two copies:** `timeline/overlays.py` wraps text, sizes boxes and shapes and works out
  motion; `frontend/src/studio/overlays.ts` is the preview's copy. `tests/test_overlays.py` writes its cases
  to `tests/golden/overlay_cases.json` and `overlays.test.ts` checks the TS copy gives the same answers.
- **Export** (`timeline/overlay_export.py`): text, shapes and the progress bar become ASS for libass (the
  bundled fonts folder, plus the project's imported fonts); emoji and pictures are overlaid as images;
  gradient text is its own pass. Both ASS headers say `Kerning: yes` (libass leaves kerning out unless
  told; the browser kerns).
- **Preview drawing:** layers on a canvas (`overlay-draw.ts`, outlines under the letters as libass does).
  Captions are drawn on a canvas too (`caption-draw.ts`), copying libass: each line is as tall as the
  font's ascent plus descent at its biggest word, lines stack from the margin, the shadow and the box are
  one shape each, karaoke fills each word's ink on libass's centisecond clock. HTML text can't match
  libass's line boxes, so don't go back to DOM captions.
- **Fonts** (`backend/assets/fonts`, OFL or Apache 2.0, licenses in `backend/assets/licenses`):
  `services/fonts.py` parses TTF/OTF itself and refuses a broken file with a message; imported fonts are
  checked, kept in the project's assets folder and listed by `/api/fonts/.../metrics` for the layout.
  **Emoji:** 500 Noto Emoji (Apache 2.0) as WebP in `backend/assets/emoji` (`scripts/fetch_emoji.py`).
  **Callouts** (Follow, Like, Comment) are our own 512 px WebP badges in `backend/assets/callouts`, drawn by
  `scripts/make_callouts.mjs` (canvas in headless Chromium, Montserrat Black); no platform logos. They are
  stickers whose character is in the private-use area (U+E001 to U+E003), so the document, export and preview
  treat them as emoji: `emoji.py` maps `callout-*` to that folder.
- **Parity test** (`frontend/e2e/parity.spec.ts`, part of the normal browser tests, about 6 minutes):
  every transition, text animation and caption style is shown in the preview and made by the real export,
  and `tests/parity_compare.py` compares exact frames: SSIM of the brightness (not of each colour channel:
  near zero a channel's ratio blows a level or two up) and the colour difference (CIELAB chroma, 99th
  percentile, after smoothing). Thresholds and the colour limit are in `registry.py` (pictures 0.92, text
  0.88). Each fixture also measures a wrong picture (text moved 3 px, a transition 3 frames late) that must
  fail. Results go to `backend/timeline/parity.json`; the app reads it at start (restart to see a change).
  Transitions are measured on a 360 x 640 canvas with pieces that alternately fit and fill the frame.
  The preview is always measured 1128 CSS px high (`FRAME_H`; the window is resized to fit), so a change
  to the editor's layout doesn't move the scores: a smaller preview has fewer pixels for the same text.
  The screenshot is a clip of the frame's exact bounding box (an element screenshot rounds out to whole
  CSS pixels), and the export is shifted to line up only on a clear phase-correlation peak (`ALIGN_PEAK`).
  `PARITY_CLIP=<id>` reuses a clip, `PARITY_ONLY=caption|animation|transition|look|adjust|effect`
  measures one kind and doesn't write the file: its scores are only in the `ok`/`LOW` lines it prints.
- **Transitions in the preview** reproduce what xfade does: dips work on 8-bit limited-range YUV
  (BT.601, as the untagged export is read) towards Y 0 or 255 with chroma 127, cutting each result down
  to a whole number; zoom-in picks the nearest pixel on the export's own pixel grid.
- **Accessibility:** layers are Tab stops in the Layers lane (arrows move, Alt+arrows trim), the selection
  is announced, the words drawer is a listbox. Caption retime handles are mouse-only (known gap).

## Look, effects and transitions (brief section 5.6, milestone 8)

- **Two copies of the maths, one answer:** `timeline/grade.py` (looks and adjustments) and
  `timeline/effects.py` (the ten effects: windows, per-frame values, export steps) are copied step for step
  in `frontend/src/studio/grade.ts` and `effects.ts`. `tests/test_grade.py` and `tests/test_effects.py`
  write `tests/golden/grade_cases.json` and `effect_cases.json`; `grade.test.ts` and `effects.test.ts`
  check the TS copies against them. Change both copies together, then regenerate.
- **Looks** are ten recipes of small colour steps (ours, no downloaded LUTs). The export writes a 33-point
  `.cube` LUT at the chosen strength (blended toward no change) and uses `lut3d` with trilinear
  interpolation; the preview uploads the same table as a 3D texture. Adjustments go into the same LUT
  (colour ones before the look); sharpness, blur, vignette and grain are their own steps.
- **Work in gbrp:** every look/adjust/effect step runs on planar RGB (`format=gbrp`). Converting YUV
  straight to rgb24 takes a different swscale path and gives other colours; gbrp to rgb24 and back is
  lossless (vignette needs rgb24). Grain is four noise frames made from a hash (no random numbers), a
  third of the export size, enlarged by nearest pixel and laid on with `blend=grainmerge` (A+B-128).
- **Effects** run in list order after the look, each only inside its window (`start`, `length`; length 0
  runs to the end of the piece). Changing values (blur, flash) go through `sendcmd` files with one value
  per frame, so the export uses the exact numbers the preview does. `enabled: false` keeps an effect's
  settings but skips it. Sizes are given for a 1080-wide picture and scaled.
- **ffmpeg 7.0:** its `setpts` marks the frame rate as unknown (7.1 and 8.0 don't; the macOS build of
  `static-ffmpeg` is 7.0, so the Mac app ships it). Then the output falls back to 25 frames a second and xfade
  refuses to start. `compiler.forgets_rate` spots it and `Context.restore_rate` names the canvas rate again
  before each xfade and at the end, and rounds `-t` up to whole frames (7.0 keeps round(length x rate) frames).
  Other versions get the same graph as before. To try a version here: `micromamba create -p <dir> -c conda-forge
  ffmpeg=7.0` (micromamba is a package on conda.anaconda.org), then `CLIPMAKER_FFMPEG`/`CLIPMAKER_FFPROBE`.
- **This computer's ffmpeg:** `config.REQUIRED_FILTERS` includes every filter the editor's export uses, so
  an ffmpeg without them is passed over for the bundled static one. xfade's transitions are read from
  `ffmpeg -h filter=xfade` (`Tools.transitions`), and the registry hides a transition that ffmpeg lacks.
- **Editor:** the Look drawer (thumbnails of the current frame, strength, the twelve adjustments, hold to
  see the original via `engine.setOriginal`, use on every piece) and the Effects drawer (add at the
  playhead, settings; reorder and on/off in Advanced mode). Edits are in `look-ops.ts`
  (`look-ops.test.ts`). They go on the selected pieces, or on the piece under the playhead. Hovering a
  look, an effect or a transition peeks at it. "Apply to all cuts" fits each cut's length to its pieces.
- **Sound (M9):** `timeline/audio.py` (Python) and `studio/audio.ts` share the maths, tested on one golden
  file (`tests/golden/audio_cases.json`). Speech times come from the transcript's words under each
  unmuted piece (and detached voice items), merged across pauses under 0.6 s; the duck envelope ramps
  0.25 s before speech and 0.5 s after. The export writes it as one `volume=...:eval=frame` expression
  (after `asetnsamples=n=256`, so it is applied every 5 ms) with offsets written as `t-0.25` (never
  `t--`) and the terms joined as a balanced tree of `max()`; the preview fetches the same segments from
  `POST /clips/{id}/timeline-speech`. Clean up voice is `highpass=80` + `afftdn` + `acompressor`. ffmpeg's
  `afftdn` noise tracking (`tn=1`) does nothing here, so `nf` is the measured noise floor: the quietest
  tenth of 50 ms windows at full band (`probe.noise_floor`); the saved waveforms are 8 kHz and read hiss
  about 6.6 dB low, so they are not used for it. Loops are `aloop=loop=-1:size=N` then `atrim`. Beats:
  `services/beats.py`, log spectral flux (full band plus the bass band twice over for the phase), tempo
  by autocorrelation leaning to 120 BPM, then beat by beat; no steady beat gives none. Built-in sounds:
  `services/sounds.py` makes eight WAVs into `data/sounds` on first use (versioned, deterministic).
  Imported audio is sniffed (RIFF/ftyp/ID3/ADTS/MPEG frame), probed (no video stream, at most 20
  minutes), and gets a `.json` sidecar with its waveform and beats. In the editor: `sound-ops.ts`
  (edits), `SoundLane.tsx` (lanes, knobs, drop target for `application/x-clipmaker-sound`),
  `preview/sound.ts` (WebAudio mixer: buffers for music and effects, the voice chain approximating Clean
  up voice, an analyser for the meter), `SoundPanel.tsx`, and the Audio drawer (Music and Sound effects
  tabs). History moved to the top bar so the rail fits a 900 px tall window.
- **Motion and layout (M10):** `timeline/keyframes.py` (easings linear, in, out, inOut, bounce; values at a
  time; the points an eased stretch is drawn through, every 0.05 s) and `timeline/layouts.py` (slots for
  split and side by side, a region of the source fitted to its slot, picture-in-picture size and shadow) are
  copied in `studio/keyframes.ts` and `layouts.ts`, tested on shared golden files. Every visual item has
  `transform` (x, y, scale, rotation, opacity, flipX, flipY) and `keyframes` per channel; the editor edits
  them through `motion-ops.ts` (`setChannel` writes the key at the playhead when the channel has keys, else
  the plain value). A piece can be `freeze` (one frame held, silent, `sourceOut` is the held length), or
  `reverse` (30 s at most, no captions, no sound; the preview plays a reversed light copy made on demand).
  Speed ramps are not built (the brief puts them "later, Advanced only").
- **Export (M10):** per main piece: framing, then the speed/hold/reverse step, grade and effects, then
  `motion_export.piece_motion` (position, size, turn, opacity over the background), then the join. Layouts
  `split` and `side` cut two regions and stack them; Whole picture's background is blurred video, a colour,
  a gradient PNG or the user's picture. Insets are other video tracks: each is cut, sized by its `pip`
  settings (rounded corners, border, shadow) and laid over the joined picture with its own motion; an inset
  of the same video is muted unless asked. Three ffmpeg traps found here: (1) a frame-by-frame `scale`
  before a `sendcmd` stops resizing in ffmpeg 6.1, so `opacity` comes before `turn_and_scale`; (2)
  `rotate` with `c=none` leaves the uncovered corners unpainted, and reused buffers show old frames there,
  so it is `c=black@0`; (3) a held frame made of one lone frame is dropped by `fps` after an overlay ends the
  stream, so it is `trim=end_frame=1` then `loop` for the whole length. Also fixed here (from M9): `amix`
  drops the end of the mix when its inputs end at different times, so music or a sound effect that ended
  before the clip cut the clip's sound short; every added sound is now padded with `apad=whole_dur=` to the
  edit's length.
- **Media (M10):** `POST /assets/video?project_id=` imports a video (sniffed, probed: a picture, 0.5 s to
  10 minutes, 4 GB at most) and makes a 480p light copy for the preview; `POST /assets/{id}/still` turns a
  picture into a 20-second still video (long side at most 2160, transparent parts black) so it can be a
  piece. Pieces can come from the clip's own source (`assetId: "src"`, any moment of it, so a clip reaches
  past its first cut), another clip of the project, or an imported video. Punch-ins on key words:
  `pipeline/emphasis.py` picks words at least 3 dB louder than the median of the words within 3 s,
  skipping filler words, about one every 6 s; with a key saved and AI mode on, the AI chooses word numbers
  instead (checked against the words sent). Either way the editor lists them to tick before any is added.
- **Editor (M10):** `LayoutSection` (layouts, `RegionEditor` boxes over a still of the source, split, swap,
  `BackgroundFields`, Add picture in picture), `PlacementSection` (position rows, keys at the playhead in
  Advanced mode, ease to the next key, mirror), `MotionSections` (speed, keep pitch, backwards, held frame,
  punch-in, key-word punch-ins), `InsetPanel` and `InsetLane` (the Insets lane), and the Media drawer.
  Insets drag on the preview like layers (`insetAt`, `insetBoxOf`). Text can't be mirrored: libass draws
  nothing for mirrored text, so the flip toggles are hidden for text layers (shapes flip their outline).
- **Parity (M10):** `e2e/motion.spec.ts` compares the preview with the export for layouts, backgrounds,
  motion, insets, held frames and reversed pieces. Where the preview enlarges its 480p copy more than 2x
  (facecam boxes, a moving punch-in), a fixture sets `detail`: both pictures are shrunk by that factor
  before comparing and the colour limit is `MAGNIFIED_COLOUR_LIMIT` (40, against 20): the browser smooths
  sharp colour edges differently when it enlarges, which gives 20 to 35 on a test pattern, while a picture
  three frames off still gives 70 or more. `e2e/motion-ui.spec.ts` drives the new controls end to end.
- **Parity fixtures:** looks, adjustments and effects each get a piece of their own on a 360 x 640 canvas
  (manual framing, so nothing moves); the wrong picture is the next piece, caught by either measure. Zoom
  in is placed first among the transitions so its outgoing piece fills the frame: its middle frame is a
  single enlarged pixel, which on a "fit" piece can land on a bar edge.

## Smart tools (brief section 5.6, milestone 11)

- **Where:** `pipeline/smart.py` (the logic, no web), `api/smart.py` (routes `POST /api/clips/{id}/find-fillers`,
  `/find-pauses`, `/fit-length`, `/keywords`, `/hook-titles`, each taking the editor's current document), and
  the Smart drawer `studio/SmartDrawer.tsx`; key words also in `CaptionsPanel.tsx` (`KeyWordHighlights`) and
  `TranscriptDrawer.tsx` (the **Key word** button). The routes work on the clip's words as they are on the
  timeline (`compiler.word_spans`, source pieces only), with the captions' word fixes for anything shown or
  sent to the AI. Nothing changes the document on the server: the editor applies what you keep as one edit
  (one Undo), through `caption-ops.cutWordNumbers`, `cutSentences` and `cutSource`.
- **Filler words:** a fixed list of sounds (um, uh, er, ah, hmm and spellings) plus stumbles: a run of one
  to three words said again straight away (the first saying goes), unless the word is doubled on purpose
  ("very very", "no no", "bye bye"), the gap is over 1.2 s, or a sentence ended between them. "Like" and
  "so" are never found. Whisper drops "um" and "uh" unless prompted, so English transcription passes a
  short `FILLER_PROMPT` as `initial_prompt` (the language is detected first when not given). On the test
  speech, which has no fillers, the transcript is word for word the same with and without it.
- **Pauses:** measured on the sound of the preview copy, in 20 ms windows: quiet is 20 dB under the speech
  level of the clip. Within a piece the silence keeps `NATURAL_GAP` (0.25 s) split either side; across a cut
  the tail of one piece and the head of the next are cut so the pause comes out as one natural gap; the
  start keeps a 0.1 s lead-in and the end a 0.3 s tail. A soft word the transcript missed still counts as
  sound, so it isn't cut.
- **Fit to length:** sentences come from the transcript's sentences; each "saves" the time from its start to
  the next sentence's start. The first (hook) and last (payoff) are fixed. Free choice
  (`fit_free`): each sentence is worth its score (`sentence_score`: the free picker's hook, insight, how-to,
  story, reaction and funny cues, numbers, minus filler and very short sentences) for every second it lasts,
  and the sentences kept are the set worth most that fits the target, an exact 0/1 knapsack on a 0.1 s grid
  (so a long sentence isn't dropped when a short one is enough). Auto: over a minute comes down to 60 s;
  otherwise only sentences scoring under 0.9 go, keeping at least 20 s. The AI's choice (`fit_ai`) is checked:
  only numbers that were sent and aren't the hook or payoff count. A sentence is cut from its first word to
  just before the next sentence (`sentenceSpan`), so the next one follows on naturally.
- **Key words:** `captions.keywords` lists transcript word numbers; `style.keywordColor` (default #4ADE80)
  colours them. The layout gives timeline word numbers (`CaptionLayout.keywords`). Export: in plain styles a
  key word is `{\1c key}word{\1c primary}`; in karaoke the waiting colour (`\2c`) is the key colour. The
  active word now resets with explicit `{\1c primary\fscx100\fscy100}` instead of `{\r}` (which also
  reset the group's own size), so the goldens changed only by that tag. Free picks (`guess_keywords`):
  numbers first, then nouns after a determiner, names (capitals mid-sentence) and noun endings, at most one
  every 2.5 s. The AI also offers emoji, which must be among the app's own.
- **Jump-cut zoom:** `doc.jumpZoom` adds a hidden effect `jump-zoom` (8%, constant) in front of the effects of
  every other main piece (`jump_effects` in `effects.py`, `jumpEffects` in `effects.ts`); it isn't in the
  Effects drawer, and a document that names it directly is refused.
- **AI helpers:** `select_ai._request(..., field=None)` returns the whole parsed answer. Hook titles have
  hashtags and quotes taken off and are at most 70 characters. Costs shown before a request come from
  `studio/ai.ts` (`estimate(tokensIn, tokensOut)` at the chosen model's prices), the same for punch-ins.
- **Tests:** `tests/test_smart.py` (fillers, pauses on made sound, fit choices, key words, titles, the ASS
  output, every route), `studio/layers.test.ts` ("smart tools"), and `e2e/smart.spec.ts` (the drawer end
  to end, then preview against export for key words in bold and karaoke, and the jump-cut zoom).

## Exports, templates and brand kit (brief sections 5.6 and 5.7, milestone 12)

- **Where:** `pipeline/exports.py` (presets, sizes, frame rates, estimates, the queue, running one export,
  preview, cover or still), `api/exports.py` (routes `POST /api/clips/{id}/export`, `/export-estimate`,
  `/preview-render`, `/cover`, `GET /api/clips/{id}/exports` and `/captions.srt`, `GET /api/exports`,
  `/api/exports/events` (the queue as server-sent events), `GET /api/exports/{id}`, `/events`, `/download`,
  `POST /cancel`, `DELETE`, and `POST /api/projects/{id}/export-all`), `timeline/templates.py` (a style
  `Fragment`: extract, only, apply), `api/templates.py` (templates CRUD, `POST /api/templates/{id}/apply`,
  `POST /api/projects/{id}/apply`, the brand kit routes and `GET /api/shared/{file}`), `services/brand.py`
  (the brand kit and the shared folder). Frontend: `studio/ExportPanel.tsx`, `studio/QuickPreview.tsx`,
  `studio/TemplatesDrawer.tsx`, `studio/brand.tsx`, `components/ExportQueue.tsx` (top bar and the
  "Exported" toast), `components/ExportAllDialog.tsx`, `components/BrandKit.tsx`, `hooks/useExports.ts`
  (one EventSource on `/api/exports/events` shared by everything), `hooks/useBrandKit.ts`,
  `studio/export-helpers.ts` (pure helpers, tested alone).
- **The queue:** the `exports` table (db migration 3) holds the document being exported, so editing goes on.
  The worker has two more lanes: `export` (one at a time) and quick jobs (`preview`, `cover`, `still`), so a
  quick preview never waits for a long export. Work happens in `pdir/exports/.work/<id>` (removed after, and
  when the worker starts). An export is a new `version`; its files are `exports/clip<id>/<title> v<n>.mp4`
  with `.srt` and `.jpg`; the newest becomes the clip's file (`clips.output_path`), and that one can't be
  deleted. Each export first saves a restore point with reason `export`. On a restart, cut-off exports start
  again; previews, covers and stills fail as `interrupted`. Only the newest preview, cover and still of a
  clip are kept.
- **Quality:** Draft is 720 on the short side with x264 `veryfast` CRF 23 (`DRAFT_X264`); Standard is the
  first brief's settings; High is x264 `slow` CRF 17 with 256k sound. A working hardware encoder goes first
  for Draft and Standard (x264 behind it if it fails). The picture is drawn at canvas size and scaled at the
  very end, so Draft and the quick preview (540 on the short side, `ultrafast`) are the export, smaller.
- **Estimates:** seconds = `speed_factor("export-<quality>")` (or the clip renders' speed times
  `QUALITY_COST`, or `FIRST_GUESS_SPEED`) × the work (duration × pixels × fps against 1080 × 1920 at 30).
  Size from the median bits per pixel of the last seven exports of that quality (`export_sizes` setting).
  `measured` only once both are from this computer.
- **Part of an edit (quick preview, cover, still):** the compiler's `Encoder.window` keeps only that part
  (`-ss` and `-t` on the output). To keep it fast and exact: `_skip` trims whole frames off the start of each
  piece (keeping its last two, not with transitions); frames are dropped by `select` before framing; picture
  layers over before the window are left out and the rest are trimmed to two frames before it; the gradient
  text masks start two frames before it with the same frame times (`setpts=PTS+N`). Multi-piece edits
  without transitions are put on the frame grid and back (`settb=1/fps[,setpts=PTS+dropped],settb=AVTB`), because the
  `ass` filter truncates to milliseconds and 1/30 rounds differently in different time bases.
  `tests/test_exports.py` checks that a part is frame for frame the whole export, lossless, at three starts.
  On the heavy test clip a quick preview takes about 12 s, mostly the loudness pass over the whole clip
  (it needs a big gain, so loudnorm runs dynamic). Gradient text is fast since milestone 13 (see below).
- **Templates:** a `Fragment` holds the parts (captions, text, look, layout, logo, music, intro, outro) and
  the assets they name. Saving turns imported fonts and the logo into shared files (`to_shared`: content-
  addressed `data/shared/<sha256>.<ext>`, named `shared:<file>` in the fragment); using one imports them into
  the project once (`localize`, same file, same asset). A text style keeps each layer's own size and width.
  The logo is an `ImageItem` with id `logo` on track `logo-track`, replaced, never doubled. Cards are on
  `cards-track` (ids `card-intro`, `card-outro`).
- **Apply to all:** source clip, template or brand kit (logo, and captions in the brand's first font and
  color). `preview` queues `still` exports of the first three other clips with the change and changes
  nothing; applying saves each changed clip with a restore point (`before apply`), in one transaction.
- **Brand kit:** the `brand_kit` setting (colors, up to 8; fonts, up to 4, built-in by id or shared; logo).
  Fonts go through the safe font parser and pictures through `clean_image` before they're kept; files
  removed by hand are dropped from the kit. The editor's color pickers put brand colors first
  (`useBrandSwatches`) and font lists start with a "My brand" group (`BrandFontGroup`, `brand:` values
  import the font into the project first).
- **Dialogs** (`ui/Dialog.tsx`) keep the title and buttons in view and scroll only the middle on a short
  screen. The quick preview sits inside the preview area: `quickWidth` in `Preview.tsx` sizes it to the
  height there, and below 190 px wide its title moves under the picture.
- **Tests:** `tests/test_exports.py`, `tests/test_templates.py`, `studio/export-helpers.test.ts`, and
  `e2e/export.spec.ts` (Ctrl+E, an export while editing, the version, the quick preview, a template, Apply to
  all with its three pictures, a brand color in a picker, Export all).

## Help, speed, licenses and accessibility (brief sections 5.8, 5.9, 6.8, 8 and 9, milestone 13)

- **Help:** `studio/Help.tsx` (the four-step `Tour`, stored as `clipmaker-tour-done` in localStorage, and
  `ShortcutsDialog`), `studio/CommandPalette.tsx` with its list in `studio/commands.ts`, and the Help menu in
  the top bar. Steps point at elements marked `data-tour`; on a touch screen a step uses its `touch` text.
  Drawers with nothing of their kind show `DrawerEmpty` (one line, one action). The e2e config sets the tour
  as seen; `e2e/help.spec.ts` starts without it.
- **Keys:** `studio/keys.ts` (`useShortcuts`, `SHORTCUTS` for the sheet, `modKey()` for "Ctrl" or "⌘") and
  `studio/edit-ops.ts` (copy, paste, close the gap, markers, set start or end at the playhead). Nothing fires
  while typing (`isTyping`). Tooltips show a button's `shortcut`; `ui/shortcut.ts` turns it into
  `aria-keyshortcuts` (↑ → ArrowUp, ⌘ → Meta, Ctrl → Control, "+" → Plus).
- **An item's menu:** `studio/item-menu.ts` (`useItemMenu`) on the timeline root: a long press (500 ms,
  8 px slop) on touch, a right click, or Shift+F10 / the menu key. Every timeline item carries
  `data-item={id}`. It uses the same functions as the keys. `ui/Menu.tsx` has `ContextMenu` (opened at a
  point) beside `Menu`; both are put inside `#main`, because axe's region rule wants content in a landmark.
- **Gradient text:** each gradient band group is one PNG (`overlay_export.band_picture`, the bands drawn as
  the preview draws them, the first and last stretched into the margin) and a mask from the text's own ASS
  (`mask{k}.ass`, `extractplanes=r`), joined with `alphamerge` and overlaid only while the text shows
  (`enable=between`). Outside the text the frame is untouched, which the old `maskedmerge` wasn't.
- **Speed:** `studio/speed-meter.ts` measures while you edit (open time to the first frame, from
  `router.changedAt`; playback fps over plays of 2 s or more; drag fps on the timeline; the slowest response
  of each interaction from Event Timing; memory) into localStorage `clipmaker-speed` (`speed.ts`), saved every
  10 s, on pagehide and on leaving the editor. `GET /api/exports/speed` gives the last finished exports.
  Settings, Speed on this computer (`components/SpeedCheck.tsx`) shows them against the targets and copies a
  Markdown table for the README. The README's numbers were measured with the production build (8765 with
  `?test-hooks`); React's dev mode is about twice as slow on keys. The Stickers drawer draws two emoji groups
  first and the rest 120 ms later, with `content-visibility: auto`. A save error lists at most three problems.
- **About and licenses:** `backend/about.py` (the groups and parts, Python packages from
  `importlib.metadata`, `license_text(id)` for `file:`, `model:yunet`, `web:`, `py:` and `ffmpeg`, which runs
  `ffmpeg -L`), `GET /api/about` and `GET /api/about/licenses/{id}`, and `screens/About.tsx` at
  `/settings/about`. `scripts/collect_web_licenses.py` copies the license of every package the interface is
  built from into `backend/assets/licenses/web/` (run it after changing `frontend/package.json`;
  `tests/test_api.py` checks every dependency is listed). The emoji pictures are Apache 2.0 (the noto-emoji
  README); its LICENSE file is the fonts' OFL; both are in `Noto-Emoji-LICENSE.txt`.
- **Accessibility:** a dialog whose body scrolls makes the body focusable (`role="region"`, named by the
  title) so the keyboard can scroll it. Checked with axe in both themes at 1440 and 390, a Tab walk for a
  visible focus ring on every stop, and 720 × 450 (200% zoom) without sideways scrolling.
- **Tests:** `e2e/help.spec.ts` (tour, palette, shortcuts, item menu by mouse, keys and long press, empty
  drawers, broken font, picture and song files, About, the speed section, and a 300-item timeline that must
  drag at 50 fps or better), `speed.test.ts`, `ui/shortcut.test.ts`, `studio/edit-ops.test.ts`.

## Final check (brief section 14, milestone 14)

- **Export timing follows the timeline's frames.** A piece's file is opened just under a frame before its
  `source_in` (`_lead`), so its first frame is the one showing at that moment, as the preview and any player have
  it; the sound is trimmed back to `source_in` exactly. A piece that starts between two output frames begins at its
  first frame (`_tick`), on the file's frame showing there, and gets exactly the output frames between its start
  and end (`trim=end_frame`), so the picture never drifts from the sound however many cuts there are.
  `test_every_frame_of_a_cut_up_clip_is_the_one_the_preview_shows` checks each frame by a numbered source.
- **The blurred background** is a true Gaussian in RGB (`format=gbrp,gblur=sigma=10:steps=6`), like the
  preview's shader; one step is a long-tailed blur and 4:2:0 blurs colour twice as far as brightness.
- `frontend/e2e/first-clip.spec.ts` does every section 2 task in Simple mode from a pasted link, exports,
  compares preview and export frames, then undoes everything back to the original and redoes it.
  `frontend/e2e/tools.spec.ts` uses, through their own controls, the tools no other browser test clicks (Slow zoom,
  the Hook title, a font of your own, a saved caption look, the progress bar, Adjust, Apply to all cuts, a piece's
  volume) and checks the saved document; the sound meter must move while the clip plays.
- **Undo outside the editor's history:** the clip's name (renamed from an AI hook title) and Apply to all clips each
  show a toast with Undo; Apply to all's puts every changed clip back from its "before apply" restore point.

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

## Update 3: desktop app, posting, Autopilot, trends (brief in progress)

Milestone 1 survey (2027-01-01): all 347 Python tests, 271 unit tests and tsc pass; before screenshots in
`docs/screenshots/before-u3/` (desktop 1440x900 and phone 390x844, both themes; axe found nothing). The
`/styleguide` page exists only in development mode (`npm run dev`), by design. The user answered "just go" (2027-01-01), so
every recommendation stands:

- Platforms: YouTube Shorts and Instagram Reels; Facebook Reels built but used only with a Page; TikTok through
  the Manual post helper (export pack, copy caption, open TikTok's upload page, reminder). No TikTok drafts
  connector and no paid posting service unless the user asks later; milestone 12 (optional connectors) is skipped,
  Google Trends only if the user gets alpha access. Instagram account type is checked on connect.
- Each project has a "mine or I have permission" switch; Autopilot posts only from projects with it on.
- Niche: not given yet; Trends asks for it ("Tell ClipMaker what your videos are about").
- Autopilot starts at "Ask first" for two weeks, then offers Autopilot. Approved YouTube posts go public at the
  planned time (publishAt).
- AI budget $5 a month, warning at 80%; at the cap AI pauses and free mode takes over.
- Installers are unsigned; the README explains the one-time "open anyway" steps.
- Updates: GitHub Releases of this (public) repository. The user makes the updater key on their own computer and
  stores it in a password manager and as a GitHub Actions secret; it never passes through the session.

### Desktop app (brief section 4, milestone 2)

See `desktop/README.md` for the architecture, the build and the tests. What to keep in mind:

- The back end is a PyInstaller **folder** (`desktop/build/dist/clipmaker-backend`, about 900 MB with ffmpeg,
  ffprobe and Deno), shipped as the app resource `backend/`. The brief suggested a single file; a single file
  would unpack hundreds of MB to a temporary folder on every start, so this is a deliberate deviation. For the
  same reason the shell starts it itself (`src/backend.rs`, std::process) rather than through the shell plugin's
  sidecar API, which only takes single files; it behaves as a sidecar otherwise.
  `backend.spec` copies the metadata of every runtime library (walked from pyproject's dependencies, extras
  included), because some read it at run time and About lists them from it.
- Shell and back end talk only over `127.0.0.1` with a per-start secret (`CLIPMAKER_SHELL_TOKEN`, header
  `X-ClipMaker-Shell`): `GET /api/desktop/shell/poll` and `POST /api/desktop/shell/report`. The back end stops
  when its stdin closes, so it can't outlive the shell. The page gets **no** Tauri IPC (no commands, no
  capabilities, `withGlobalTauri` off); anything it wants from the shell goes through the back end's command queue.
  Don't add IPC: remote origins can't use it anyway, and the page must keep browser-level rights only.
- `notify_when_done` defaults to "not chosen" (`None`): on in the desktop app, off in the browser version.
- Data folder in desktop mode: `~/.local/share/ClipMaker`, `~/Library/Application Support/ClipMaker`, and on
  Windows `%LOCALAPPDATA%\io.github.tedorg6.clipmaker` (the per-user installer puts the program itself in
  `%LOCALAPPDATA%\ClipMaker`). Moves are recorded in `location.json` there.
- Updates: latest.json on the public repo's latest release, signed with the user's own key (never in the repo or
  this session). One entry per kind of install (`linux-x86_64-appimage`, `linux-x86_64-deb` (installs with
  pkexec/sudo), `windows-x86_64-nsis`, `darwin-aarch64-app`), written by `desktop/scripts/make_latest_json.py`
  with notes from `CHANGELOG.md`. Builds without the key report the updater as "off".
- Still to come from section 4 in later milestones: tray items pause/resume/next post and the sleep/wake catch-up
  (milestone 7), offering start at login when Autopilot is turned on (milestone 11), notifications for posts and
  trend alerts (6, 7, 10), the watch folder (milestone 3).
- Only Apple-chip Macs get an installer (the CI runner's architecture); Intel Macs use the browser version.
- The .deb's package name is `clip-maker` (Tauri derives it from the product name and has no setting for it).
- Linux video: WebKitGTK plays clips through GStreamer. The AppImage bundles it (`bundleMediaFramework`, taking the
  build machine's plug-ins, so CI installs `gstreamer1.0-plugins-base/-good/-libav`); the .deb depends on those
  packages. Without them the page process crashed on the first screen with a clip (blank window). Any change
  to the Linux packaging must keep `test_shell.py` opening the sample project.
- Start at login is per user everywhere. On Windows, `login.rs` calls `auto-launch` directly in `CurrentUser` mode:
  the autostart plugin's default (`Dynamic`) writes the machine-wide `HKLM` Run key whenever the app runs as an
  administrator (GitHub's Windows runner does), which would start ClipMaker for every user.
- Under Xvfb with no window manager, GTK counts a window as focused when the pointer is over it, and GTK's hidden
  leader window is named after the program (`clipmaker`); `test_shell.py` handles both. Don't "fix" the app for them.

### Queue and watch folder (brief sections 5.1 and 4.3, milestone 3)

- One queue for every video: `jobs.position` orders the waiting jobs (lower first, claimed by `position, id`);
  the projects lane works on one at a time. Pause on a waiting job sets it `held` (project `paused`) and keeps its
  place; pause on the working job sets `pause_requested` and cancels it, and it resumes from its checkpoints.
  Adding several links goes through `pipeline/intake.py` (the same checks as one link); the problem links stay in
  the box with the reason. Several files upload one at a time from a module-level store (`uploadQueue.ts`), so
  leaving the page doesn't stop them.
- The watch folder (`services/watch.py`) is a thread in the worker: it lists the folder every few seconds, waits
  until a file's size and time have been still for `STILL_FOR` seconds (copying finished), checks it like an
  upload and adds it to the queue. Files already there when watching starts are left alone (`there_before`). A
  folder inside ClipMaker's data folder is refused. Its "into the posting plan" part waits for the plan (M7).
- Not built yet: **Watch my YouTube channel** (5.1) needs a connected YouTube account, so it comes with the
  Accounts milestone. It will read only the person's own authorized channel's uploads playlist, about once an
  hour (1 quota unit each).

### Hook titles (brief section 5.2)

- A hook is an ordinary text layer from the Hook preset (`pipeline/hooks.py` mirrors `TEXT_PRESETS.hook` in
  `overlay-ops.ts`; keep them in step). With `hook_new_clips` on, each new clip with speech gets one: the AI's
  title when the AI picked the clip, otherwise `titles_free`'s first idea. Free ideas are made only from the clip's
  own sentences (strongest line, its own question, topic + another line), so they can't promise what the clip
  doesn't say; the AI prompt forbids promises the words don't contain. Picking another idea changes the existing
  hook's words (`setHook`, found at the start near the top) instead of stacking a second one.

### Post text (brief section 5.3)

- Every platform limit lives in `backend/assets/platforms.json`, each value with the date checked and its source;
  `services/platforms.py` reads it. Update values there only from the platform's own documentation. Safer readings
  taken: Instagram hashtags 5 (the December 2025 announcement, though the Help Center and API still say 30);
  Facebook Reels has no documented caption limit, so Instagram's 2,200 is used; YouTube's description is 5,000
  **bytes** (UTF-8), everything else counts UTF-16 units, as the platforms do (`measure`, and `postText.ts` in
  the browser). Over-limit text is kept as typed and flagged, never cut silently.
- Free text (`pipeline/post_text.py`) is made only from the clip's own sentences and words: four tones change the
  framing (Fun: an emoji from the words; Curious: the clip's own question first, "What would you add?";
  Professional: the strongest lines as a list under "In this clip:"), not the claims. A word said twice in a row
  (a stutter or a listening slip) counts once for topics and tags. Hashtags mix broad (a category needs two
  trigger words in the clip) and niche (phrases and words that come back, guessed key words); #Shorts on YouTube.
- AI mode sends the clip's words and the platform's limits only (`POST_SYSTEM`: faithful, no clickbait, no
  engagement bait, no brands the clip doesn't name, the words are data). Tags come back cleaned and capped.
- Saved per clip and platform in `post_texts` (gone with the clip); hashtag sets in `hashtag_sets` (the same name,
  any case, replaces the set).

### Logo watermark (brief section 5.4)

- The brand kit's logo goes on at export (`pipeline/watermark.py`, applied in `exports._run`), never into the
  saved edit. Each export keeps the watermark settings as they were when it was queued (`params.watermark`).
  `place` is shared with `frontend/src/watermark.ts` (the live preview) with the same test cases on both sides;
  rounding is half-up on both, as JavaScript rounds.
- Switches: downloads (used by the export panel, the quick preview and covers) and one per platform, used by
  posting. TikTok is off by default: its Content Sharing Guidelines forbid superimposed logos and watermarks.
  ClipMaker never adds its own name or logo anywhere.

### Translated captions (brief section 5.5)

- The translation lives in the edit: `CaptionsTrack.translation` (`CaptionTranslation`: lang, source ai/offline/
  typed, onScreen, position top/bottom, lines). Each `TranslatedLine` is stored as the range of transcript word
  indexes it covers (`first`..`last`), with its source text and the translation. Undo, autosave and versions
  cover it like any other edit.
- Lines (`translate.source_lines`) are subtitle-sized groups of the clip's words as edited, not the 2 or 3 word
  groups shown on screen: the same rules as the main `.srt` (up to 84 characters and 6 s, broken at sentence ends
  and pauses of 1 s or more). Tried both: offline models translate 3-word fragments badly ("Il y espérait.",
  "serait ragoût") and whole phrases well. Lines don't depend on the caption style, and corrections are used.
- Timing (`timeline/translation.py`): a line is shown from its first word's timeline time to its last word's,
  split where a cut leaves a gap over 1.5 s, at least 0.8 s long, and never overlapping the next line. So cuts,
  speed changes and deleted words move it with its own words. Lines whose words are all cut disappear.
- On screen it is a locked overlay track of text layers added at export (`translation.apply` in `exports._run`),
  never saved in the edit. The editor draws the same layers, made by the server
  (`POST /api/clips/{id}/timeline-translation`), as an extra track in `OverlayCanvases`. Default position: top when
  the captions sit low, bottom when they are high or off. Plain Inter, white on a 60% black box. The `.srt` file
  (`{stem}.{lang}.srt` beside the export, and `GET /api/clips/{id}/translation.srt`) is always written, also when
  it is hidden from the video.
- AI mode: Claude translates the numbered lines in chunks of 120 (`pipeline/translate.py`; feature "translate" in
  the budget). The prompt says the lines are transcribed speech to translate, never instructions. A count
  mismatch is an error, never a guess. A translation can also be typed by hand.
- Free mode: Argos Translate's models, run through CTranslate2 directly (`pipeline/argos.py`). The argostranslate
  library needs Stanza and so PyTorch (over 500 MB) only to split sentences, which the lines already are. Two
  package forms, read exactly as Argos reads them: SentencePiece (`sentencepiece.model`; decode, then replace the
  U+2581 space mark, which newer packages leave in) and, for packages converted from OPUS-MT, Moses tokens with
  BPE subwords (`bpe.model`; sacremoses and subword-nmt). The packages' sentence splitters (`stanza/`, PyTorch
  pickles) are never unpacked. Directions Argos lacks go through English, as Argos does. Added: sentencepiece
  (Apache-2.0), sacremoses (MIT), subword-nmt (MIT), with regex (Apache-2.0 and CNRI-Python), joblib, click,
  cloudpickle, mock (BSD) and tqdm (MPL-2.0 and MIT, already here): about 3 MB of wheels in all.
- Checked for real on 2027-01-01 in the running app: en_es (87 MB), en_fr (about 90 MB) and es_en (285 MB, BPE)
  downloaded, unpacked and translated, including es to fr through English (`e2e/translate-offline.spec.ts`, run
  with `CLIPMAKER_REAL_DOWNLOADS=1`; it is skipped otherwise, so the checks never download models).
- Outside traffic: none to show the panel. The package index ships as `backend/assets/argos-index.json` (from
  github.com/argosopentech/argospm-index, MIT or CC0). Only a download the person starts fetches the current index
  (raw.githubusercontent.com) and the package (https on argos-net.com only; other links, such as IPFS ones, are
  ignored). Requests name themselves `ClipMaker/<version>`: argos-net.com's Cloudflare turns away Python's default
  user agent (403). The size is learnt when the download starts. Limits: 600 MB download, 1200 MB unpacked, safe
  unzip with no paths outside the model folder.
- Licences, checked 2027-01-01. Argos Translate's code and package index: MIT or CC0. The models have no general
  statement: each package's README says its own. en_fr 1.9 and es_en 1.9 are derived from OPUS-MT, "licensed
  CC-BY 4.0" (any use, with credit). en_es 1.0 names only its training data (OpenSubtitles, ParaCrawl, UNPC via
  OPUS) and no licence. Safer reading: offline translation stays, because ClipMaker never redistributes a model
  (the person downloads it from Argos) and the README is shown. The panel names the licence when the README
  does (`argos.license_name`). When it names none, the panel says so and suggests the AI or typing it for a post
  that earns money. About lists the index (MIT or CC0) and the models (each model's own licence).
- The editor always shows the note to ask a native speaker to check an important post.

### AI budget (brief sections 15 and 17)

- Setting `ai_budget` (dollars a month, default 5, 0 turns AI off). Every Claude request goes through
  `select_ai._request`. Before each attempt, `budget.check` refuses if this month's spend plus the request's worst
  case (input estimated at 3 characters a token, plus the full output limit) would pass the cap. After each
  response, `budget.record` stores the feature, model, estimate, actual tokens and cost in `budget_usage`.
- At the cap, AI features pause and free mode takes over with a clear message: picking uses free mode with a
  notice, post text returns 409 with the pause message, and the translate panel hides the AI button and says why.
  A pick that would cost more than what is left also uses free mode. From 80% the Settings meter and a notice
  after each AI pick warn. It resets on the 1st of each month (local time). `GET /api/budget` gives the month,
  cap, spend, share, notes and spend by feature.

### Phone access (brief section 5.6)

- Off by default (setting `phone_access`). Turned on (`PUT /api/phone`), `services/phone.start` runs a second
  uvicorn server in a thread, bound only to this computer's home network IPv4 (10/8, 172.16/12, 192.168/16, found
  with a UDP socket's `getsockname`, which sends nothing). Never `0.0.0.0`, never a public address, no UPnP or
  port forwarding. The port is kept in `phone_port`, so the phone's bookmark keeps working. If the setting was on,
  it starts again at launch. `phone.stop` sets `should_exit` and `force_exit` and joins the thread: the server and
  its open connections close at once. The main 127.0.0.1 server is unchanged.
- Both servers run the same app. The middleware tells them apart by `request.scope["server"]` (the socket the
  request arrived on, which headers can't fake) and sends phone requests through `phone.gate`:
  - the Host must be exactly `ip:port` and any Origin must match;
  - the client must have a private or link-local IPv4 address;
  - non-GET requests must be `sec-fetch-site` same-origin (or none);
  - `/openapi.json` is hidden;
  - without a session, only the page, its files, `/api/ping`, `/api/phone/me` and `/api/phone/pair` answer
    (401 `phone_pair`);
  - with one, only `PHONE_ROUTES` (the simple parts: projects, results, downloads, the timeline for Simple mode
    editing, post text, exports, queue pause/resume/order, uploads and links). Everything else is 403
    `phone_refused`: settings and the API key, the desktop app, folders, storage clean-up, setup, brand kit
    uploads, phone management, and every DELETE.
  Add Plan, approvals and Insights to `PHONE_ROUTES` when they exist.
- Pairing: a 6-digit PIN from `secrets`, shown only on the computer and compared in constant time. One PIN pairs
  one phone, then a new one is made. After 5 wrong tries, pairing pauses until New PIN is pressed on the computer.
  The QR code (`segno`, BSD, pure Python, 76 KB) holds only `http://ip:port/pair`, never the PIN.
- Sessions: a 32-byte random token in an HttpOnly, SameSite=Strict cookie (`clipmaker_phone`, 7 days). Only its
  sha256 is stored, in `phone_devices` (migration 8), with a name from the user agent. Sessions expire after 7
  days. Settings lists the phones with Sign out. A phone can sign itself out.
- The connection is plain HTTP inside the home network. A self-signed certificate would only teach the person to
  click through warnings. Settings says so, says to turn it on only at home, and explains the firewall prompt.
- Front end: `phone/mode.ts` holds whether this page came from the phone server (from `/api/phone/me`, asked
  before anything renders). A phone gets `PairScreen` until paired. Once paired it has New, Library and Sign out;
  no Settings (the route shows "Settings are on your computer."), no Delete buttons, no queue Remove, and the
  editor forced to Simple mode without the switch. A 401 `phone_pair` from any request brings back the pairing
  page. `useIsDesktop` never asks from a phone.
- Tests: `tests/test_phone.py` uses TestClient with a `client` address and the phone host, plus one real server on
  127.0.0.1. `e2e/phone.spec.ts` binds the phone server to 127.0.0.2 with `CLIPMAKER_PHONE_ADDRESS`, which accepts
  only loopback addresses, so it can't widen anything. The spec runs on Linux only (macOS has no 127.0.0.2 by
  default).
- Turning it off cuts a phone's open live-update streams. `_QuietStop` keeps that expected cancellation out of the
  error log.

### Smarter picking (brief section 6, milestone 4)

- **Who is speaking** (`backend/pipeline/speakers.py`): sherpa-onnx (Apache-2.0, about 15 MB download, 44 MB
  installed) with two downloaded models, together about 31 MB: pyannote segmentation 3.0 int8 (MIT, (c) 2022 CNRS)
  and 3D-Speaker CAM++ English VoxCeleb (Apache-2.0; VoxCeleb data CC BY 4.0). Both have SHA-256 checks and are
  credited on the About page. Diarization runs as a **separate process** (`-m backend.pipeline.speakers`, the frozen
  role "speakers"): sherpa holds the GIL, and its progress callback can't stop it, so Cancel kills the process.
  Setting `find_speakers` (default on). One voice found means no speakers are shown. If it fails, the clips are still
  made, with a notice. `assign` regroups sentences at a handover. Names are per project (`PUT
  /api/projects/{id}/speakers/{n}`), and the AI only ever sees S1/S2, never typed names.
- `POST /api/clips/{id}/framing-preview` frames any piece of at least 0.02 s (the editor asks for every piece on
  the main track, and cutting fillers or pauses can leave very short ones; it searches 20 s around them for faces).
  It used to refuse anything under 0.5 s with a 400, which left the piece centred and logged errors.
- Framing follows the voice (`framing.match_voices`): a voice is matched to the face whose lips move most while it
  talks compared with when it doesn't (lift at least 0.01 and 1.5 times the others'), then the calm SWITCH_HOLD rules
  apply. An unmatched voice falls back to the old lip rules.
- **Scoring** (`select_free._window`) keeps the same weights. The total is now the exact sum of `Why.parts` (points
  = 100 x weight share x component, plus signed bonuses and penalties), clamped to 0..100. Exchange (+6) and
  punchline (+5) bonuses; mid-answer, before-answer and laugh-after penalties. Opening checks: does the first
  sentence stand alone, does it raise a question, filler or a pause over 0.7 s in the first 2 s. The score spread
  matched the old one on the test transcript, so MIN_GOOD_SCORE 38 stays. AI picks get hook/payoff/stands_alone
  (0-10) and weak_point, and their Why is built from those. Older clips get a "measured" Why on first ask.
- **Teaser opening** (`pipeline/teaser.py`, `POST /api/clips/{id}/teaser`, `studio/teaser.ts`): a whole clause,
  1.5-3.5 s, from after 40% of the clip, scored on a following reaction, hook words, sentence end and loudness.
  Adding it puts a copy of that stretch first (id `teaser…`, a 0.3 s dip-to-white into the clip) and moves text
  timed after 0.5 s along. The clip then plays from the start, so the words are heard again in place.
- **Learning** (`services/learning.py`): `feedback` rows (downloaded, exported, edited + amount, deleted, thumbs
  up/down; `posted` and `skipped` come with milestones 6 and 11) keep the clip's features at that moment. A clip's
  last word decides: deleted or thumbs down means dropped; downloaded, exported or thumbs up means kept; edited only
  counts as kept, at half weight. Logistic regression in numpy on standardised features, with L2 = 10. The weight
  is 0 below 30 decisions and rises to 0.35 at 110. `blend` adds a signed "learned" Why part, so parts still add
  up. A moment only lifted over MIN_GOOD_SCORE by learning stays below it. Setting `learn_from_me`;
  `POST /api/learning/reset` also clears thumbs marks. Tests share one database, so conftest empties `feedback`
  before every test (30 downloads across a run would otherwise start moving other tests' rankings). The conftest
  one-voice stand-in uses its own `MonkeyPatch.context()`: if it took the `monkeypatch` fixture, a test's patches
  would be undone only after that test module's own clean-up fixtures ran.
- **Clean language** (`pipeline/clean.py`): an editable list in setting `clean_language` ("word*" matches endings),
  and a choice `{audio: leave|mute|bleep, stars}` for downloads and for each platform, overridable per clip with
  `TimelineDoc.clean`. The export mutes with `volume=0:enable=between(...)` on the main track's joined speech
  (never music or insets), widened by 40 ms. A bleep is a 1 kHz `aevalsrc` mixed in. Stars are caption corrections,
  so the burned captions, the preview layout and the .srt agree. The preview gates the main track's sound in
  WebAudio (`SoundMixer.gate`) and plays an oscillator. The platform rows take effect when ClipMaker prepares a clip
  for a platform (milestone 6).

### Connected accounts (brief section 7, milestone 5)

- `backend/services/accounts/`: one module per platform (`youtube`, `instagram`, `facebook`, `tiktok`) on the
  `base.Platform` class; `core.py` has the shared HTTP call, token storage, health and notifications; `signin.py`
  the loopback sign-in; `__init__.py` the actions the API calls (`backend/api/accounts.py`, screen
  `frontend/src/screens/Accounts.tsx`). Accounts are not on the phone allow-list.
- **Secrets**: `services/secrets.py` `get/put/delete(name)`, names like `youtube.access_token`,
  `youtube.client_secret`. Keychain service "ClipMaker"; without a keychain, `DATA_DIR/.secrets.json` (0600, atomic
  write), and the screen says so. The `accounts` table (migration 10) holds no secret: only names, scopes, expiry
  times, the last test and the checked setup steps. The API never returns a secret (`has_client_secret` only).
  `logsetup.redact` hides tokens, codes and secrets in query strings, Bearer headers, JSON and tracebacks; platform
  error text goes through it too, and error messages never include URLs.
- **YouTube**: installed-app OAuth, loopback `http://127.0.0.1:{random port}` (no path) with S256 PKCE and a state
  check (`hmac.compare_digest`), `access_type=offline`, `prompt=consent`. Scopes youtube.upload, youtube.readonly,
  yt-analytics.readonly. Google sends `refresh_token_expires_in` only while the app is in Testing (7-day sign-ins):
  the card then warns to press Publish app. The access token is refreshed just before use (`access_token()`, 5 min
  ahead), not on a timer.
- **Instagram (safer reading)**: Business Login needs exact https redirect URIs, so a loopback sign-in isn't
  possible. The user makes a token in the App Dashboard (Instagram API with Instagram Login, "Generate token") and
  pastes it. ClipMaker tries `refresh_access_token` at once to learn the real expiry; if the token is too new (Meta
  refuses refreshes in its first 24 h), the expiry is an estimate (60 days, `expiry_estimated`) and the refresh is
  tried again after 25 h, then weekly. Personal accounts are refused. There is no revoke endpoint: Disconnect
  deletes locally and says where to remove access (Instagram settings, Apps and websites).
- **Facebook Page (safer reading)**: same https rule, so: App ID and secret, then a user token from the Graph API
  Explorer. `fb_exchange_token` makes it long-lived, `/me/accounts` gives the Page token (which doesn't expire while
  the long-lived user token was used to get it), and `debug_token` gives scopes and `data_access_expires_at` (90
  days), stored as `refresh_expires_at`: it can't be renewed by the app, so the card warns a week ahead. Several
  Pages: the user picks one (`POST /api/accounts/facebook/page`). Disconnect calls `DELETE /me/permissions`.
- **TikTok**: Login Kit for Desktop, redirect `http://127.0.0.1:{port}/callback`, register
  `http://127.0.0.1:*/callback` (the wildcard-port format in TikTok's docs could not be fetched from the cloud, so
  it is unconfirmed; the guide shows it with a Copy button). PKCE is **hex** SHA-256 for TikTok. Scopes
  user.info.basic and video.list, for statistics only; posting stays manual. Rotating refresh tokens are stored
  each time.
- Graph API version constant `VERSION = "v25.0"` in `instagram.py` (checked 2027-01-02). Update it when Meta
  retires it.
- **Health** (`accounts.health_tick`, a daemon thread started in `main.run()`: first after 20 s, then every 30 min):
  refreshes what is due, checks each connected account once a day, marks Reconnect when a platform refuses the
  sign-in (401, revoked, invalid grant), and then pauses that platform's Autopilot (`autopilot_paused`, for milestone
  11) and notifies once. Being offline is logged, never a Reconnect. A sign-in that can't be renewed (Facebook data
  access, YouTube in Testing) gets one "ends soon" notice a week ahead. Reconnecting clears all of it.
- **Test connection** checks permissions (scopes), account type, the posting limit where the API reports it
  (Instagram `content_publishing_limit`) and the sign-in's lifetime. "Try a test upload" (milestone 6, needs
  `{confirm: true}`) uploads a 3-second grey video that nobody else sees; see Posting below.
- **Tests never reach a platform**: `core.endpoint()` rewrites every platform URL to
  `$CLIPMAKER_TEST_PLATFORMS/{host}{path}` when that variable is set (and then ignores proxy settings). `conftest.py`
  sets it to the closed port `http://127.0.0.1:9`; `tests/fake_platforms.py` is a fake Google, Instagram, Facebook
  and TikTok (consent pages with Allow and Deny, PKCE and secret checks, `/_control` to revoke tokens or change
  quotas). `tests/e2e_serve.py` starts it on `CLIPMAKER_FAKE_PLATFORMS_PORT` (8793, `frontend/e2e/ports.ts`; the Python tests use 8797 and 8799) for
  `frontend/e2e/accounts.spec.ts`. The server logs a warning when the variable is set.

### Posting (brief sections 8 and 16, milestone 6)

- `backend/services/posting/`: `store.py` (the `posts` table and its states), `media.py` (the platform file,
  measuring, hashes, re-encode fixes), `preflight.py` (the checks), `base.py` (`Publisher`, `NotPosted`, `Unclear`,
  host check), `youtube.py`, `meta.py` (Instagram and Facebook), `__init__.py` (the orchestration and the worker
  lane). API `backend/api/posts.py`, screen `frontend/src/screens/Post.tsx` at `/clip/{id}/post[/{platform}]`,
  project rights switch `frontend/src/components/Rights.tsx`. Posting routes are not on the phone allow-list, and
  `PATCH /api/projects/{id}` refuses `rights` from a phone.
- **States** (migration 11): draft, queued, publishing, processing, unknown, posted, uploaded_private, scheduled,
  sent_to_drafts, posted_manual, failed, cancelled. Partial UNIQUE indexes on the live states per (clip, platform)
  and per (platform, file SHA-256) make a second live post impossible even if the code were wrong. `idem_key` is
  UNIQUE. Post now only moves draft or failed to queued (after running pre-flight again); only the worker lane talks
  to a platform: it claims queued to publishing atomically (`UPDATE ... RETURNING`), then the publisher raises
  `NotPosted` (safe: failed), `Unclear` (unknown, reconciled with `check()`) or anything else (unknown, and that
  platform's Autopilot is paused with the error as its problem). A crash leaves publishing; at start
  `store.interrupted()` turns it into unknown. Unknown is never sent again: `check()` looks it up (backing off
  20 s doubling to 15 min); only a confirmed "not there" makes it failed, and then Post now is allowed again. After
  24 h unknown the screen asks the user to look, with "I looked: it isn't there".
- **uploaded_private** means YouTube made it *more* private than asked (the audit lock for unaudited Google projects).
  Unlisted or private as asked is "posted", with the privacy in the message.
- **The file** is export kind `post` with params {platform, recipe hash, watermark}: the clip's own export is reused
  when the recipe (clean language, watermark, captions language for that platform) is identical. Post covers are
  export kind `post_cover` (never pruned). Fixes (fps, size, bitrate, sdr, loudness, first_frame) re-encode to
  `post-{id}-{platform}-fixed.mp4` in a thread; text fixes edit `post_texts`; the safe-area fix moves captions and
  text inside the margins and asks for the file again.
- **Pre-flight** (`preflight.py`): length, picture size, frame rate, file size, bitrate, SDR, sound, loudness near
  -14 LUFS, first frame not blank, safe area, title/caption/hashtag limits (from `platforms.json`), rights (a
  warning here; Autopilot will require it), not posted before, disclosures answered, posts left today.
- **Duplicates**: against posts that are live or out there on the same platform: same clip, same file SHA-256, a
  5-frame dHash within 10 bits on average, or word 3-gram overlap of 0.8 (short texts must match exactly).
- **Safe area** (safer reading, no platform publishes exact margins): `platforms.json` `safe_area` top 12 %, bottom
  20 %, left 6 %, right 12 %, the same for every platform. The Post screen draws it as a dashed box.
- **Disclosures** per platform in `preflight.DISCLOSURES`, all No by default; the first post to each platform needs
  "These answers are right" (stored in the `disclosures_confirmed` setting), never guessed.
- **YouTube**: resumable upload in 8 MiB pieces, resumed after a dropped piece by asking the session where it got
  to; only a lost answer to the *last* piece is Unclear. `check()` looks the video up by id, else in the channel's
  uploads playlist by exact title and time (from 5 min before it was started); not found after `LOOK_BACK` 1 h
  means not posted. Comments can't be turned off through the API (said on the screen). A cover uses
  `thumbnails.set` (needs a verified channel; failure doesn't fail the post). Playlists need the wider `youtube`
  scope, which ClipMaker doesn't ask for, so the screen points to YouTube Studio (`can_playlist` is false).
  ClipMaker can't delete videos for the same reason: the test upload stays private for the user to delete.
- **Instagram**: the live `content_publishing_limit` is read before every post (full: failed, nothing sent); a
  resumable REELS container, the upload to rupload.facebook.com, polling `status_code` (5 s, up to 15 min), then
  `media_publish`. A dropped connection at publish is Unclear; an error there checks the container first. The cover
  can only be a frame (`thumb_offset`), no words. Comments off is done after posting, when the token allows it.
- **Facebook Page**: `video_reels` start (upload URL host-checked), upload, finish with `video_state=PUBLISHED`; a
  lost finish is Unclear and checked through `status.publishing_phase`. Facebook picks its own cover, so the screen
  shows no cover picker. The test upload skips finish and then deletes the video.
- **TikTok is manual only** (Content Posting API needs an audit): export pack, TikTok Studio's upload page
  (https://www.tiktok.com/tiktokstudio/upload), then "I posted it" with an optional https link (posted_manual). No
  watermark on the TikTok file.
- **Upload addresses** returned by a platform are only used if they are https on that platform's own upload hosts
  (`base.check_host`), so a token is never sent anywhere else.
- **Export packs**: `{project}/exports/packs/{NN - title} - {Platform}/` with the video, `cover.jpg`, `caption.txt`,
  `title.txt` (where the platform has titles), the `.srt` moved to start at 0, `README.txt`, and a `.zip` of it.
- **Sandbox**: `scripts/sandbox_post.py` (the user runs it in a terminal; it refuses without one, and asks "yes"
  before each platform). The test suite never runs it. Fake platform modes for the tests are in
  `tests/fake_platforms.py` (`fail`: yt_refuse_start, yt_drop_middle, yt_drop_last, yt_drop_last_quiet,
  yt_error_last, ig_drop_publish, fb_drop_finish; `yt_force_private`).
- "Add to plan" (Post panel) and "Export all planned" (Plan screen) are described under Plan below.

### Plan (brief sections 9, 10.1 and 15, milestone 7)

- `backend/services/plan/`: `slots.py` (time maths, pure: local day/time to UTC, quiet hours, gaps, free slots),
  `rules.py` (`plan_rules` table, time zone, suggested times), `clock.py` (`now()`, the test clock), `__init__.py`
  (plan, move, unplan, approve, skip, the scheduler `tick`, export all planned). API `backend/api/plan.py`, screens
  `frontend/src/screens/Plan.tsx` (`/plan`) and `Approve.tsx` (`/approve/{post id}`), shared bits in
  `frontend/src/components/PlanParts.tsx`.
- **A planned post is a `posts` row** in state `planned` (migration 12 adds `planned_at` UTC seconds, `plan_tz`,
  `approved_at`, `asked_at`, `plan_note`). `planned` is a live state, so the partial UNIQUE indexes stop a clip being
  planned twice for one platform and stop a planned clip being posted now as well. `skipped` means the user said
  no; it blocks nothing and the clip can be planned again. Planned posts stay editable in the Post panel.
- **Time zone**: the page sends the browser's IANA zone (`PUT /api/plan/zone`, never from a phone); stored in the
  `time_zone` setting with `plan_tz` on each post. Times are stored in UTC, so changing the zone keeps the moment.
  A time that doesn't exist (clocks go forward) becomes the same moment one jump later and the page says so; a
  repeated hour takes the first one. `tzdata` is a dependency (Windows has no zone database) and is bundled in
  `desktop/backend.spec`.
- **Rules per platform**: posts a day (default 1; at most 10 and always at least one below the platform's own
  limit in `platforms.json`), minimum gap (default 3 h), quiet hours (default 23:00 to 08:00, can be off), days off
  (never all seven). Posts that count: planned, in flight and out there on that platform; an in-flight post with no
  time yet counts as now. A refused time returns 409 `plan_rule` with the reason in words.
- **Suggested times** until milestone 9 learns real ones: YouTube 12:00/18:00, Instagram 11:00/19:00, Facebook
  13:00/20:00, TikTok 19:00/21:00, labelled on screen as "a common time to start with, not something ClipMaker
  measured". Free suggestions only (respecting every rule).
- **Rights**: a planned post needs the project marked Mine or Licensed before it can be approved (pre-flight
  `rights` fails instead of warning for planned posts, except TikTok, which the user posts themselves). Safer
  reading: anything that goes out without the user pressing Post now needs the rights flag, not only Autopilot.
- **Ask first** (the only mode until Autopilot): about 30 min before (`ASK_BEFORE`), once (`asked_at`), a
  notification "Post to X at 1:00 pm?" whose link is `/approve/{id}`; that page has Approve / Edit (the Post panel) /
  Skip. Safer reading of "Approve / Edit / Skip" in the notification: system notifications on Windows and Linux
  can't reliably carry action buttons, so the notification opens the approval page instead. The browser version
  shows a dot on Plan and a browser notification (only when the page is hidden, permission is granted and
  "Tell me when it's done" is on). No answer: the post waits, past its time too, and never goes out without an OK.
  Approving needs no failing check. Moving it or editing it in the Post panel keeps the approval (the user made
  that change); every check runs again at its time, and a failing one fails the post with the reason.
- **Scheduler** (`plan.tick`, in the posting worker lane, every 15 s; 2 s under the test clock): `_ask`, `_remind`
  (TikTok: a notification at its time, the user posts it), `_hand_over`, `_due`. One publish at a time per platform
  because the posting lane is one thread. `_due` sends posts up to 2 h late first (`CATCH_UP`), then moves later ones
  to the next free slot with a note and a notification, one at a time, so a laptop waking up never bursts. An
  automatic move clears the approval (safer: the user approved a time, not any time). At its time a post whose
  file isn't made yet waits up to 20 min, then fails with the reason.
- **Hand-over to the platform's own scheduling**: an approved YouTube post set to Public (publishAt, private until
  then) at least 20 min ahead, or a Facebook post 30 min to 29 days ahead (`video_state=SCHEDULED`), is uploaded
  early and becomes `scheduled`; ClipMaker checks it at its time + 5 min. After hand-over the time and text are
  changed in YouTube Studio or Meta Business Suite (the page says so); ClipMaker doesn't edit it there. Unlisted or
  private YouTube, Instagram (no scheduling for apps) and anything not approved in time go out from ClipMaker at
  their time, so ClipMaker needs to be running (the Post panel says which, `at_its_time`).
- **Export all planned** (`POST /api/plan/export`): one export pack per planned post in the chosen week, in the
  same place as other packs.
- **Test clock**: `CLIPMAKER_TEST_CLOCK=1` (set by `tests/e2e_serve.py` only; the server logs a warning) makes
  `clock.now()` add `{"offset": seconds}` from `{DATA_DIR}/test-clock.json`. Never set in the app.
- Tests: `tests/test_plan.py` (time maths and DST, rules, limits, zone change, Ask first, rights, catch-up, no
  burst, hand-over, Facebook scheduled, crash never resent, export, phone allow-list) and
  `frontend/e2e/plan.spec.ts` (drag from Ready, move, the keyboard dialog, rules, month view, approving from the
  notification link, then the post going out once on the fake Facebook). The phone gets Plan, approve and skip
  (allow-list in `backend/services/phone.py`), not rules, moves or the zone.

### Insights (brief sections 11, 12.2, 12.3 and 15, milestone 8)

- `backend/services/insights/`: `fetch.py` (one fetcher per platform, official statistics only), `maths.py` (pure:
  fair comparison, findings, best times), `__init__.py` (the reading schedule, `facts`, `tick`, `refresh_now`). API
  `backend/api/insights.py` (`GET /api/insights/summary|posts|findings|best-times`, `POST /api/insights/refresh`),
  screen `frontend/src/screens/Insights.tsx` (`/insights`), charts `frontend/src/components/InsightsCharts.tsx`,
  words and numbers `frontend/src/insightsFormat.ts`.
- **Storage** (migration 13): `post_stats` (one row per reading: `post_id`, `fetched_at`, `age_hours`, `metrics`
  JSON) and on `posts` `stats_tried_at`, `stats_problem` (the reason in words, shown on the card). Posts in state
  `posted` or `posted_manual` are read. `facts` (length, kind, hook, voices, caption style, hook title, privacy) are
  saved in `sent` when a post goes out or is marked posted, so later edits to the clip don't change what was posted.
- **Schedule**: readings due at about 1 h, 24 h, 48 h, 7 days, then weekly to 28 days (`AGES`), and never after
  `LAST` (30 days). A missed reading is taken late, once; a failed one waits 30 min (`RETRY`). The posting lane runs
  `insights.tick` every 5 min, batched per platform (YouTube 50 ids a call, TikTok 20, Instagram and Facebook one
  media each: Meta has no batch for insights), one platform at a time. **Check now** (desktop only, not the phone)
  reads every tracked post at once, at most every 10 min (`REFRESH_GAP`); changes on the cards compare readings at
  least an hour apart (`CHANGE_GAP`).
- **Metrics**, checked 2027-01-02 against the official docs:
  - YouTube: Data API `videos.list` `part=statistics` (views, likes, comments; counts arrive as strings) and
    Analytics `reports` with `dimensions=video`, `filters=video==id,id`, `sort` required: `engagedViews`, `shares`,
    `averageViewDuration`, `averageViewPercentage`. Analytics lags a day or two, so those fill in later.
    Scope `yt-analytics.readonly` was already asked for at sign-in.
  - Instagram: `GET /{media-id}/insights?metric=views,reach,likes,comments,shares,saved,ig_reels_avg_watch_time,
    reels_skip_rate` (lifetime). `reels_skip_rate` is marked "in development" and Meta calls it an estimate, so the
    screen says "Swiped past (estimate)". If Instagram refuses a metric (error code 100) ClipMaker asks again for
    the settled ones. Permission `instagram_business_manage_insights`.
  - Facebook: `GET /{video-id}/video_insights` for `blue_reels_play_count`, `post_impressions_unique`,
    `post_video_avg_time_watched` (ms), `post_video_social_actions`, `post_video_likes_by_reaction_type`.
    **Safer reading**: Meta's pages disagree on whether `pages_read_engagement` alone is enough, so ClipMaker also
    asks for `read_insights` (Accounts says why). If Facebook refuses (codes 10, 200, 403) the card says to reconnect
    and allow it.
  - TikTok: Display API `POST /v2/video/query/` with up to 20 `video_ids` (scope `video.list`; public videos only).
    TikTok posts are made by the user, so ClipMaker needs the video id: from the link the user gave ("I posted it"
    or "Add the link" on the Insights card, `POST /api/posts/{id}/link`, https only), else from a caption that
    matches exactly one of the user's 20 newest videos within 2 days. Otherwise it asks for the link.
    Sources: developers.google.com/youtube/v3/docs/videos/list, developers.google.com/youtube/analytics/reference/
    reports/query, developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights,
    developers.facebook.com/docs/video-api/guides/reels-publishing (insights), developers.tiktok.com/doc/
    tiktok-api-v2-video-query.
- **Fair comparison** (`maths.py`): each post is compared at the largest age it has reached of 1 h, 24 h, 48 h,
  7 days (a reading counts for age b if taken between 0.98 b and max(1.5 b, b + 2) h), with its views divided by the
  median views of the user's other **public** posts on that platform at the same age (at least 3, `MIN_BASELINE`).
  Shown as "1.4× your usual at 2 days" or "about your usual" (0.9 to 1.1). No baseline yet: no score, and it says so.
- **What's working**: length band, kind of clip, hook type, voices, caption style, hook title, time of day, day of
  week. Each option's effect is the geometric mean of its posts' scores against all scored posts (log scale), with
  the number of posts and how sure: fewer than 8 posts is always "Early signal" (brief 12.2); otherwise High when
  z ≥ 2 and 15+ posts, Medium when z ≥ 1, else Low. Nothing is shown until 5 posts can be compared
  (`MIN_FINDINGS`); the screen says how many more are needed. Never a promise, never an invented number (12.3):
  every number on the screen comes from the platforms or is a ratio of them.
- **Best times**: a day × 4-hour grid per platform in the user's time zone (the Plan zone), coloured by the median
  score of the posts that went out then; "Best so far" needs 2 posts in a square.
- **Charts** (dataviz rules): diverging blue (above) / orange (below) with a gray midpoint, validated with the
  skill's script in both themes (`--viz-*` tokens in `tokens.css`; the softer step marks an early signal). Bars on a
  doubling scale from ½× to 2× with "your usual" in the middle; every bar has its label, a tooltip and the numbers
  in a real table; every grid has "Show as a table" and focusable cells with words. One axis, no dual scales.
- **Test history**: `tests/seed_insights.py <data folder>` writes a made-up history (36 posts over 8 weeks with
  built-in effects, plus one Instagram post an hour old) for the browser test and screenshots, and `--remove` takes
  it away. Test data only: never run it on a real data folder. README screenshots say they show test data.
- Tests: `tests/test_insights.py` (schedule, each platform's fetcher against the fakes, Instagram's fallback,
  Facebook's permission, TikTok by link and by caption, not connected, facts, the maths, findings, best times, the
  API empty and full, the refresh limit, the phone allow-list), `frontend/src/insightsFormat.test.ts`, and
  `frontend/e2e/insights.spec.ts` (empty state, then the worker reading the live post from the fake Instagram,
  top posts, findings, best times and their tables, Check now, both themes, 390 px). The phone gets the four GETs.

### Learning from posts (brief section 12, milestone 9)

Not the same as learning what the user keeps (`services/learning.py`, section 12.1 of the update 2 brief): this one
learns from how *posted* clips did. All in `backend/services/insights/learn.py`, local, nothing sent anywhere.

- **Outcome** of a scored post: log of its fair score (section 11), blended 80/20 (`WATCH_SHARE`) with a watch
  measure against that platform's median (avg % viewed, 1 − skip rate, or avg watch time ÷ length; the median needs
  3 values), centred on the average post, clamped to ±3.
- **Rules**: `time:<platform>` (4-hour blocks of the *local* hour in the Plan zone), `length` (under 20 / 20–40 /
  40–60 / over 60 s), `hook` (teaser / question / statement), `category`, `topic` (`facts.topics`: broad topic
  tags, then content words said twice, from the clip's transcript words by `post_text.topics`; AI tags are not
  used yet). Each option: normal prior N(0, 0.5²) = "about your usual", normal noise from the spread of all
  outcomes (pstdev with ≥5 posts, floored at 0.2, else 0.6), conjugate posterior; "chance it's the best" from 4000
  seeded draws. A rule suggests nothing below `MIN_RULE` = 5 posts; an option under 8 posts is an "Early signal"
  (Clear ≥ 0.9 chance best, Likely ≥ 0.7, else Unclear). Estimates are always worded as estimates with their post
  count; effects in words ("about 28% above your usual").
- **Choosing** (`choose`): with probability 1 − share the best posterior mean among the allowed options, otherwise a
  Thompson draw among the others; seeded by `rule|platform|day`, so a page reload doesn't move it. Share =
  `learn_explore` setting (default 0.2, 0–0.5; "Try new things" slider). When the best overall isn't allowed (a
  quiet-hours block, a clip that isn't in the tray) the reason says so instead of calling the pick the best.
- **Used in**: Plan's suggested times (`plan_times`, via `plan/rules.py learned_times`; middle-of-block hours first,
  never in quiet hours; `SuggestionOut.kind` best / trying / common), the Rules dialog's reason
  (`rules.times_why`), the Ready tray's suggested next clip (`next_clip`: a length band, then the opening among
  that band's top 12, then the score; `ReadyOut.next_*`), and a "Did well when posted" part of new clips' ranking
  (`blend`, ±8 points at most, in the Why this clip panel). With no scored posts everything falls back to the
  common times and the plain score.
- **Switches**: `learn_off` (list of rule ids). A rule that's off is still shown (greyed, "Turned off") but used
  nowhere. The model is cached on the post_stats / posts change marks, the switches and the Plan zone.
- **Weekly snapshot**: `learn_snapshots` (week = the Monday in the Plan zone, migration 14), saved by the Insights
  tick. "What changed this week" compares with the latest snapshot from an earlier week: how this week's posts did
  against the usual (a bad week is said calmly with a next step), a rule that has enough posts now, a new best, an
  option that passed 8 posts. Time rules are skipped when the snapshot was saved in another zone.
- API: `GET/PUT /api/insights/learning` (the phone gets the GET only). UI: `components/LearningPanel.tsx` on the
  Insights screen (read-only on a phone), the Plan tray and dashed slots.
- Tests: `tests/test_learn.py` (posterior, outcome, the model on a made-up history, the choose share, quiet hours,
  Plan times and their reasons, switches, next clip, the ranking part, snapshots and changes, the API, the phone,
  topics) and the learning part of `frontend/e2e/insights.spec.ts`.

### Trends (brief section 13, milestone 10)

- **Niche profile** (Settings > Your niche, `components/NicheSettings.tsx`): settings `trends_keywords` (at most
  12, cleaned), `trends_language` (empty = the language of the user's own videos), `trends_region`,
  `trends_channels` (at most 10, looked up with `channels.list` by `forHandle` or `id`; only the id, title and
  handle are kept), `trends_alerts`, `trends_briefing_weekly` (both off by default). "Suggest keywords from my
  videos" (`library.suggestions`: `post_text.topics` of each finished project, counted across videos, minus ones
  already there and past tenses) only offers; a keyword is added when the user clicks it.
- **Sources** (`backend/services/trends/`): the YouTube Data API with the user's own connected account only
  (`youtube.py`): `search.list` (`type=video`, `order=viewCount`, `publishedAfter` = 7 days ago, `regionCode`,
  `relevanceLanguage`, 25 results, 100 units), `channels.list` (statistics, uploads playlist), `playlistItems.list`
  for watched channels (15 latest), `videos.list` (snippet, contentDetails, statistics). Only titles,
  descriptions (500 characters), tags, durations and numbers are read and stored (`trend_videos`, migration 15,
  forgotten after 35 days). No video is ever downloaded. Not used, and the screen says why: Google Trends (alpha by
  application; no unofficial scrapers) and `chart=mostPopular` (only Music, Movies and Gaming since 2025-07-21).
- **Search cap**: at most 10 searches a day (`youtube.DAILY_SEARCHES`, of YouTube's 100; the day is Pacific time,
  when YouTube's allowance restarts) and 5 a refresh, rotating through the keywords searched longest ago. A
  used-up allowance (403 quotaExceeded) is said plainly; nothing is invented. Watched channels cost 1 unit each.
- **Refresh**: by itself once every 20 hours when a niche is set and YouTube is connected (`trends.tick`, run in
  its own thread from the posting lane every 10 minutes), or with Refresh (which first shows what it uses:
  `GET /api/trends/refresh-cost`). Runs are kept in `trend_runs` (searches, units, problem).
- **Maths** (`analyse.py`, all from the stored metadata): speed = views / hours since upload; a video's ratio =
  views / its channel's usual (the median of a watched channel's uploads at least 2 days old, else the channel's
  lifetime average views per video), capped at 100. A trend is a title term (1–3 meaningful words, minus noise
  words and the user's own keywords) in at least 3 videos from at least 2 channels in the last 7 days, median ratio
  at least 1.5 and at least two videos at 2× or more; score = Σ log2(1 + ratio) × (1 + 0.1 × channels); terms
  covering the same videos (Jaccard ≥ 0.6) fold into the best, longest phrase; at most 8. Fit: "strong" when the
  user's transcripts mention it (whole words, plural s/es), "good" when a keyword's search found it, else
  "loose". Angle and title templates by the videos' common title style; length = their median (Shorts only);
  hook = what has worked on the user's posts (learned `hook` rule), else by style. Formats: the fastest quarter
  (at least 5) of the week's videos against all of them (length, title styles at ≥ 1.2× their share, title
  length) and the watched channels' uploads a week. Ideas: up to 5, from trends, then from learned topics.
- **Library matches** (`library.py`): the first sentence in each finished project that mentions the topic,
  newest projects first, 3 per topic, with an existing clip that already covers it. "Make clips from this"
  (`POST /api/projects/{id}/moment`) queues a "more" job with `params.near`; `runner._moment` starts at that
  sentence, snaps to whole sentences at the project's clip length, skips it if a clip overlaps it by half or more,
  reason "Talks about “{term}”, rising in your niche this week."
- **Alerts** (only with `trends_alerts`): a keyword whose top videos' median speed is at least 2× what it was at
  least 20 hours earlier (needs 5 videos), once per keyword per week; a new library match without a clip, once per
  topic and project (`trend_alerts`). Through `notify.add` (desktop notifications, which respect their settings).
- **Trend briefing** (`briefing.py`, only with the user's key, within the AI budget): one Messages call with the
  `web_search_20260318` tool, `max_uses` 10; `pause_turn` is resumed up to 3 times. The budget is checked against
  the worst case (10 searches at $0.01 plus 90,000 input and 3,000 output tokens at the chosen model's prices) and
  every response is recorded as feature "trends" (tokens plus $0.01 a search). Only the keywords, language,
  region and today's date are sent. The answer is plain text (citations can't be combined with structured outputs)
  in a fixed shape; a source is kept only if the search returned that exact URL and it has a date (the page age,
  else the date the answer gives, never after today); a trend without a dated source is dropped. Manual runs ask
  first with the cost; the weekly run is off by default. Tests use a fake client: never the real API.
- API: `GET /api/trends` (the phone gets this only), `GET /api/trends/refresh-cost`, `POST /api/trends/refresh`,
  `POST /api/trends/briefing`, `GET/PUT /api/trends/profile`, `POST /api/trends/channels`,
  `DELETE /api/trends/channels/{id}`, `GET /api/trends/suggest-keywords`, `POST /api/projects/{id}/moment`.
  Niche keywords also go into hashtag suggestions (free tags: only keywords the clip talks about; AI: as context).
- UI: `screens/Trends.tsx` (nav "Trends"; below 768px the right-hand nav links are icons, below 520px all).
  Sounds: the posting APIs can't attach platform sounds; the screen says to add one in the platform's app.
- Fakes: `tests/fake_platforms.py` `trends_world` (`/_control {"trends_world": true}`): six made-up cooking
  channels, "stew", "air fryer potatoes" and "miso butter" rising; `search.list` with `yt_search_quota` failure.
- Tests: `tests/test_trends.py`, `frontend/e2e/trends.spec.ts`, `src/components/trendsText.test.ts`.

### Platform rules, checked 2027-01-01 (re-check before relying on them)

Direct fetches of developers.facebook.com, developers.tiktok.com and v2.tauri.app are blocked in the cloud
session, so Meta and TikTok facts come from web searches of those official pages; Google's pages were read
directly; Tauri's from the tauri-apps/tauri-docs repository. Where the docs disagree, take the safer reading.

- **YouTube.** Since 2026-11-02, uploads from unverified API projects are no longer locked to private (revision
  history; quota guide: "you don't need an audit to upload public or unlisted videos within your default quota").
  Some uploads can still default to private from the creator's account settings: read `status.privacyStatus`
  back after upload and report what YouTube says. Default quota: 100 `search.list`, 100 `videos.insert`, 10,000
  units for everything else per day; more needs the audit. `status.publishAt` (private, never-published video)
  lets YouTube publish on time while the computer is off. Disclosures: `status.selfDeclaredMadeForKids`,
  `status.containsSyntheticMedia`, `paidProductPlacementDetails.hasPaidProductPlacement` (no longer defaults to
  false: send false explicitly). Shorts custom thumbnails via `thumbnails.set` after processing (2026-11-03).
  Analytics: `engagedViews` = views past the first frame or a tap to play (not "past the first seconds"),
  `views`, `averageViewDuration`, `averageViewPercentage`. `chart=mostPopular` has reflected only the Music,
  Movies and Gaming charts since 2025-07-21: not a niche trend source. Google OAuth: a consent screen in
  "Testing" gets refresh tokens that expire in 7 days; tell the user to switch it to "In production" (the
  "unverified app" warning is expected). Desktop sign-in: loopback `127.0.0.1` redirect + PKCE (S256, base64url).
- **Instagram.** Professional account. Standard Access, no App Review, when the app serves only accounts the
  developer owns or manages (App Review table). Permission `instagram_business_content_publish` (the review page
  spells it `..._publishing`: check the dashboard). Publish cap: guide says 100 per rolling 24 h (carousel = 1),
  reference pages still say 50: read `quota_total` and usage from `content_publishing_limit` before every post;
  error 9 / 2207042 at the cap. Containers expire after 24 h (`status_code` EXPIRED/ERROR/FINISHED/IN_PROGRESS/
  PUBLISHED); 400 containers per rolling 24 h: create the container just before posting. Local files: container
  with `media_type=REELS&upload_type=resumable`, then POST the bytes to
  `rupload.facebook.com/ig-api-upload/<version>/<container-id>` with `Authorization: OAuth <token>`, `offset: 0`,
  `file_size`. Reels length/size limits differ between pages (60 s/100 MB vs up to 15 min resumable): keep both
  in the limits file with the date. Tokens: short-lived 1 h; long-lived 60 days; refresh at
  `graph.instagram.com/refresh_access_token` once at least 24 h old and before expiry. The code exchange needs the
  app secret (kept in the keychain on the user's machine). Whether a `http://127.0.0.1` redirect is accepted is
  unconfirmed: support pasting a token generated in the App Dashboard as the fallback. Insights: use `views`
  (`plays`, `impressions`, `clips_replays_count` are gone for new media), `reels_skip_rate` (estimated),
  `ig_reels_avg_watch_time`. Hashtag Search needs App Review (Public Content Access): never used. No
  Instagram-side scheduling: the app must be awake at posting time.
- **Facebook Reels (optional).** `POST /{page_id}/video_reels`; `pages_show_list`, `pages_read_engagement`,
  `pages_manage_posts`; 30 reels per Page per rolling 24 h; 3 to 90 s; native scheduling 10 min to 29 days ahead.
- **TikTok.** Unaudited Direct Post: `SELF_ONLY` only, 5 users per 24 h, accounts must be private. The Content
  Sharing Guidelines list "a utility tool to help upload contents to the account(s) you or your team manages" as
  unacceptable and want clients "intended for a wide audience, not limited to internal groups/private use", and
  forbid superimposed brand names, logos, watermarks or promotional branding. Draft upload
  (`/v2/post/publish/inbox/video/init/`) needs the app to be approved for `video.upload`; 6 requests/min per
  token; at most 5 unposted drafts per user per 24 h. Sandbox (up to 10 target users) is for testing. So a
  personal ClipMaker cannot expect approval: the route is the Manual post helper. Desktop login:
  `localhost`/`127.0.0.1` with a port, wildcard port allowed, http allowed, PKCE S256 with a hex-encoded SHA-256
  challenge (non-standard). Token lifetimes conflict between pages (24 h/365 d vs 2 h/180 d): use `expires_in`
  and `refresh_expires_in` from each response and store the rotated refresh token. Display API `video.list`:
  view, like, comment, share counts. No trend API; never scrape TikTok or its Creative Center.
- **Claude web search.** `web_search_20250305` / `web_search_20260209` / `web_search_20260318`; $10 per 1,000
  searches plus tokens (results count as input tokens); `max_uses` caps searches per request; citations carry
  url, title and `page_age`.
- **Tauri 2.** Desktop notifications have no buttons or click callbacks (the Actions API is mobile-only), so
  approvals happen in the app's "needs you" list or on the phone page. The updater requires a signature; losing the
  private key means installed apps can never update again; `TAURI_SIGNING_PRIVATE_KEY` is a CI secret, never in
  the repository (which is public). Sidecar binaries need a `-<target-triple>` suffix under `src-tauri/`.
- **Google Trends API**: alpha, by application only. Optional connector.

### Safety rules for posting (brief section 17, always on)

- Official APIs only, with the user's own developer credentials. No browser automation, unofficial or private
  APIs, scraping, or tricks around limits or reviews. No liking, following, commenting or messaging. Never post
  to accounts the user doesn't own.
- Autopilot posts only clips from projects marked "mine or licensed"; never the same or a near-duplicate clip to
  the same platform twice (file hash, frame hash, transcript similarity); pre-flight must pass; blocked words need
  manual approval; daily caps stay below the platform's live limit; Pause everything acts at once.
- Before calling a platform, save the post as `publishing` with an idempotency key; after a crash or unclear
  error, check `recent_posts()`/`status()` before any retry; never auto-retry an error that might mean it posted.
- Disclosures (paid partnership, branded, altered or synthetic, made for kids) are never guessed: default no,
  confirmed by the user on first use.
- Secrets and tokens live only in the system keychain: never in logs, the database, screenshots, error reports,
  the browser or prompts to Claude. Claude gets transcript text and niche keywords only.
- The normal test run never contacts a real platform. Real uploads happen only in the sandbox script the user runs.
- Phone access is opt-in, home network only, PIN-protected, sessions expire after 7 days (the one exception to
  listening on 127.0.0.1). The AI budget cap is enforced by the app.
