# Update 2, step 1: where ClipMaker stands (25 December 2026)

## Tests

| Run | Result | Time |
|---|---|---|
| `uv run pytest` (all fast and slow tests) | 165 passed | 11 min 40 s |
| `uv run pytest -m "network or model"` (real speech model) | 1 passed | 52 s |
| `cd frontend && npm run test:e2e` (browser, axe, phone sizes) | 16 passed | 4 min 36 s |

Also checked by hand in the running app: zip download (3 clips and 3 .srt files), a single clip download
(H.264 1080 × 1920 at 30 fps, AAC 48 kHz), a foreign `Host` (403), a foreign `Origin` (403) and a path
that tries to leave the data folder (404).

## Screenshots

`docs/screenshots/before/`: 14 screens at 1440 × 900 and 390 × 844, light and dark (56 images). The
screens are home, home with a link error, first run, progress, results, a stopped video, editor (trim,
captions, framing), library, settings, setup check, a missing clip and a missing page.

## Inventory against the first brief

**There and working:**
- Getting a video in: paste a link (checked first) or drop a file (type and size checked). Download
  progress, cancel, and carrying on after a stop or crash.
- Listening: Fast, Balanced or Best, with language detection.
- Picking moments: free or AI, with a title, a reason and a score. Clips start and end on sentence edges.
- Shape: 9:16, 1:1, 4:5 or 16:9.
- Framing: automatic, follow the speaker, middle, whole picture with blur, two people, or my choice.
- Captions: word-highlighted, 6 styles, with fonts for Arabic, Hebrew, Devanagari, Thai and CJK.
  Loudness is normalized.
- Editor: trim by words or the timeline, caption style and word fixes, framing, undo and redo, drafts.
- Downloads: one clip, selected clips or a zip, each with an .srt file.
- Find more clips, and "Only use part of the video".
- Library: search, rename, delete, disk use.
- Settings and setup check: one-click fixes, update the downloader, keep originals.
- First-run model download.
- Friendly errors with details.
- Safety: listens on 127.0.0.1 only, checks Host and Origin, keeps the key in the keychain.
- CI on Windows, Mac and Linux.

**Missing:** nothing from the first brief.

**Broken:** nothing found (tests, screenshots and the hand checks above).

**Not verifiable from this cloud computer:**
- A real YouTube download: YouTube asks this computer's address to sign in. The app shows its friendly
  message for that.
- AI mode with a real key: tested only against a local stand-in server, through the real Anthropic SDK.
- Playback on a real iPhone or Android phone.

## Facts checked for the plan

- ffmpeg 6.1.1 here has every filter the update needs: xfade (all named transitions, including
  `coverleft` and `revealleft`), lut3d, colortemperature, vibrance, vignette, rgbashift, rotate,
  sidechaincompress, acompressor, acrossfade, afftdn, atempo and zscale.
- Bricolage Grotesque (npm `@fontsource-variable`): OFL 1.1, weight and width axes (width 75 to 100),
  tabular figures.
- Atkinson Hyperlegible Next: OFL 1.1, weight axis, tabular figures.
- Contrast of the brief's colors (WCAG):
  - Dark theme: every text and track color passes. The video track color is 4.5 : 1 on panels.
  - Light theme: five of the six track colors fail 3 : 1 on white panels (text 2.4, captions 1.5,
    stickers 2.3, audio 2.0, effects 2.3). Amber `#B86A00` is 4.1 : 1 on white, under 4.5 : 1 for
    small text. The light theme needs darker versions of these colors.
