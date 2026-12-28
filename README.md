# ClipMaker

Turn a long video into short clips for TikTok, YouTube Shorts and Instagram Reels, on your own computer.
ClipMaker finds the best moments, cuts them to a tall phone shape, adds word-by-word captions and evens
out the sound. You can adjust each clip, then download it.

**Use videos you own or have permission to use.** ClipMaker does not get around copy protection,
paywalls, logins or private videos.

## Start it

1. Download this folder (green **Code** button > **Download ZIP**) and unzip it.
2. Double-click the start file: `start.command` on a Mac, `start.bat` on Windows, `start.sh` on Linux.
3. The first time, it asks to install **uv**, a small free tool that sets up Python. Type `y`. ClipMaker
   then sets itself up, opens in your browser and downloads its listening model (about 490 MB) and, if
   your computer lacks them, its video tools. This takes a few minutes, once.

Keep the small black window open while you use ClipMaker. Close it to stop. Next time, double-click
the same file; it starts in seconds.

## Use it

1. Paste a video link and press **Make clips**, or drop a video file on the page (mp4, mov, mkv,
   webm). A file works just as well as a link, so use one when a link fails.
2. Turn the **Clip length** wheel beside the link box to choose how long clips are (Auto, or about
   10 seconds to 3 minutes; **Between** gives a range). Scroll on it, drag it, click a length or
   type one. The row under the link box sets the number of clips, shape and caption style. You can
   skip all of it. **Only use part of the video** picks a time range.
3. You can leave while it works and come back from the **Library**. **Cancel** stops everything;
   **Carry on** continues later.
4. Press **Download** on a clip, or **Download all** for a zip. **Find more clips** is quick: it
   doesn't listen to the video again. So is **Find clips at this length**: turn the wheel at the top
   of the clips to see how many good clips there are at another length, then make them. Clips you
   edited always stay.

Press **Edit** on a clip to open the editor. The preview shows the clip the way it will export.
**Timeline:** the clip is made of pieces of the video. Drag a piece's edge to trim it, drag the piece to
move it, press **S** to split at the playhead, **Delete** to remove a piece. The round button between
two pieces adds a crossfade or another transition. Click the captions lane for caption settings.
**Settings on the right:** with nothing selected, the clip's title, shape and background; with a piece
selected, its framing, timing, speed and sound; with captions selected, the style, place, size, colors
and spelling of each word. Drag the picture to place it yourself.
**Text** adds a title, subtitle, label, callout, lower third, hook or quote at the playhead (or press
**T**); drag it on the preview, turn and resize it by its handles, double-click to type, and choose its
font, colours and how it comes in and goes out. **Stickers** has 500 emoji, shapes, a progress bar and
your own pictures. **Captions** sets the style (karaoke, typewriter and more), font, colours and place,
suggests emoji for you to keep or drop, and saves a look to use again. **Words** shows what was said:
select words and press **Delete** to cut them from the video (Delete again brings them back).
**Look** has ten color looks with a strength slider, plus brightness, contrast, color, sharpness, blur,
vignette and grain; hold **Hold to see the original** to compare. **Effects** adds shake, zoom pulse,
slow zoom, blur in or out, RGB split, flash, black-and-white pop, mirror or vignette pulse at the
playhead. Both work on the selected pieces (or the one under the playhead), and hovering over a look,
effect or transition shows it on the preview before you choose. **Apply to all cuts** puts the same
transition between every piece.
**Audio** adds your own music (MP3, WAV, M4A or AAC; you need the rights to it) and sound effects: eight
made by ClipMaker itself (pop, whoosh, click, ding, riser, thud, swoosh, tick) or your own. They go in
at the playhead, or drag one onto the timeline. Music gets quieter when people talk (following the
transcript, so the preview and the export agree), can loop to fit, and shows its beats as small ticks
that cuts and edges snap to. Drag the round knob in a top corner of any sound to fade it in or out.
With a piece selected, **Detach audio** puts its sound on its own track, and **Clean up voice** takes
away rumble and steady background noise and evens out the volume (**Hear a sample** plays a few
seconds before and after). A meter beside the play button shows how loud the preview is.
With a piece selected, **Speed** plays it from 0.5× to 2× (any speed from 0.25× to 4× in Advanced) with
voices kept at their natural pitch, **Play backwards** reverses a piece up to 30 seconds long, and **Hold
the frame at the playhead** adds a still of that moment (up to 30 seconds). **Punch in at the
playhead** zooms in for a moment; **Punch-ins on key words** (with nothing selected) finds the loudest
words, or lets the AI choose them when you have a key saved, and lists them for you to tick first.
**Layout** has **Facecam + gameplay** and **Side by side**: drag the two boxes over the parts of the video
you want. **Whole picture** can sit over blurred video, a colour, a gradient or a picture of your own.
**Add picture in picture** puts a small box of the video on top, on the **Insets** lane; drag it on the
preview. Every piece, inset and layer has a **Position** section (place, size, turn, opacity, mirror); in
**Advanced** mode the diamond beside each row sets a key at the playhead, so it moves between keys, with
an easing from one key to the next. **Media** imports your own videos and pictures (they stay in the
project's folder; use ones you own or may use) as pieces or on top, and adds another moment of the same
video, or one from another clip, so a clip can go past where it was first cut.
**Smart** has tools that tidy a talking clip, and each one shows what it found before anything changes.
**Find filler words** lists every "um", "uh", "er", "ah" or "hmm" and any word said twice by mistake, each
with the words around it and a button to hear it; untick any to keep, then **Remove** (it never takes out
"like" or "so" for you). **Find pauses** lists the silences longer than the length you choose (0.3 to 2
seconds, measured on the sound) and shortens each to a natural gap. **Fit to length**: turn the wheel to a
length and press **Suggest what to drop**; the sentences come back with the ones to drop struck through,
the opening and the ending always kept, and you can click any to keep or drop it before **Drop**. **Zoom
in at every other cut** makes pieces 2, 4, 6… 8% closer, so jump cuts feel deliberate. With an Anthropic
key saved and AI picking on, **Ask the AI** chooses the sentences instead, **Suggest 3 titles** gives hook
titles (name the clip with one, or put it on the video), and each shows what it costs first. Every cut
gets a short crossfade, so no cut clicks. **Key words** (in **Captions**) shows chosen words in a second
colour: **Pick key words** suggests numbers, names and nouns that stand out (or the AI picks them, with an
emoji or two), and in **Words** you select any word and press **Key word**.
**Templates** saves the clip's style (caption style, text styles, look, layout and shape, logo, music
volume, and an intro or outro card if you want one) to use on any clip of any video. **Apply to all
clips** copies captions, look, layout, the logo or a template to every clip of the video, and shows three
of them with the change first. The **Brand kit** in **Settings** holds your colors, fonts and logo: they
come first in every color and font list, cards and cover titles use them, and Apply to all can use them.
Every change is saved a moment later, and **Undo** goes back step by step (**History** lists them and
keeps restore points). **Export clip** (Ctrl+E) opens a small panel: the size (TikTok, Reels and
Shorts 1080 × 1920, Square, Portrait or Landscape), the frame rate (the video's own up to 60, 30 or 60)
and the quality (**Draft** is 720p and fast, to check an edit; **Standard**; **High**), with how long it
will take and how big the file will be, from exports timed on your computer. Exports run in the
background, one after another, with progress in the top bar, so you can keep editing; each one is kept
as a version you can download later. The panel also makes a **Cover picture** (any frame, with a title
in your brand font if you like), gives the captions as an **.srt** file, and exports every clip of the
video at once (**Export all** on the clips page does the same). **Quick preview** (the film button under
the preview) makes the next five seconds from the playhead, small, through the real export, so you see
exactly what the export will look like.
Keys: Space plays, ← → step a frame (Shift: a second), ↑ ↓ jump between cuts, S splits, Delete removes,
Ctrl+D duplicates, Ctrl+Z undoes and Ctrl+Shift+Z redoes, Ctrl+E exports (Cmd on a Mac), + and − zoom the
timeline.
With a piece focused (Tab), the arrows move it and Alt+arrows trim its end (Alt+Shift: its start).
On a phone the tools are in a row under the timeline.

## How long it takes

On a 4-core Intel Xeon (2.3 GHz) Linux computer with 16 GB of memory and no graphics card, a 2-minute
talking video went from **Make clips** to finished clips in about 42 seconds with **Fast** speech
quality. Listening alone took 8 seconds on **Fast** and 20 on **Balanced**, the default. Longer
videos take longer; ClipMaker estimates the time from your computer's own speed.

The editor, measured on the same computer in Chromium with no graphics card (drawing in software, so a
normal computer is faster):

| | Opens | Answers a split (median, worst) | Timeline frames while scrolling and zooming (median, slowest 5%) |
|---|---|---|---|
| A clip of one piece | 0.34 s | 26 ms, 29 ms | 17 ms, 17 ms (60 per second) |
| A clip of 300 pieces | 0.49 s | 88 ms, 183 ms | 17 ms, 33 ms |

The goals were opening in under 2 seconds, answering in under 100 ms, and staying smooth with 300 pieces.
The one miss is the slowest split with 300 pieces; most of that time is the software drawing.

Exports, on the same computer: a **Draft** export of a 25.5-second clip with a lot of edits (a gradient
title, emoji, an arrow, a progress bar, a picture, a look, a zoom effect, music and captions) took 61
seconds, 2.4 times the clip's length (the goal was under 3 times). A **Quick preview** of five seconds of
that clip takes about 15 seconds; most of it is the gradient title, which is slow to draw. A clip
without a gradient title exports much faster. The export panel's estimate learns your computer's speed
from each export.

## If something goes wrong

ClipMaker explains each problem it knows about, with a button for what to do next.
**Settings > Check my setup** tests everything it needs and offers a fix where it can.

| Problem | What to do |
|---|---|
| Mac won't open `start.command` | **System Settings > Privacy & Security**, click **Open Anyway**, then double-click again. Older Macs: right-click the file, **Open**. |
| Windows "protected your PC" | Click **More info**, then **Run anyway**. |
| uv didn't install | Check your internet and run the start file again, or install uv from docs.astral.sh/uv. |
| A link doesn't work | If you're allowed to, get the video file another way and drop it in. |
| It's slow | **Settings**: speech quality **Fast**. Or use **Only use part of the video**. |
| Not enough space | **Library > Free up space**, or delete videos you're done with. |
| Anything else | **Settings > Open logs folder** has the details (never your API key). |

To update, download the new version and move the `data` folder from the old one into it. To remove
ClipMaker, delete this folder; your projects are in its `data` folder.

## Thanks

The video fonts are Anton, Archivo Black, Bricolage Grotesque, DM Serif Display, Inter, Montserrat and
Noto Sans (SIL Open Font License) and Permanent Marker (Apache 2.0). The stickers are Noto Emoji
(Apache 2.0). Icons are Lucide (ISC); the face finder is OpenCV's YuNet. The built-in sound effects are
made by ClipMaker's own code the first time it runs; no music or sounds are downloaded. The full licenses are in
**Settings > About** and in `backend/assets/licenses`.
