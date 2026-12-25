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

Press **Edit** on a clip to change it. The phone preview shows changes straight away.
**Trim:** drag the handles, use −0.1 s / +0.1 s, or click a word to start or end there.
**Captions:** pick a style, move them, change size and colors, or click a word to fix its spelling.
**Framing:** pick a shape and how the picture follows people, or drag the box.
Changes are kept automatically. **Save clip** remakes only that clip. Keys: Space plays, ← → step a
frame, I and O set the start and end, Ctrl+Z (Cmd+Z on a Mac) undoes.

## AI mode (optional)

Without a key, ClipMaker picks moments itself, offline and free. With an Anthropic API key, Claude
reads the transcript and usually picks better moments and titles. Get a key in the Claude Console at
platform.claude.com (Anthropic charges a small amount per video; see their pricing page). Then open
**Settings**, choose **AI**, paste the key and press **Test key**. Only the transcript text is sent,
never the video. The key stays on this computer. If AI mode fails, ClipMaker uses free mode and says so.

## Space and privacy

The **Library** shows how much space ClipMaker uses. **Free up space** deletes the original videos of
finished projects; clips stay and still download, but can't be edited any more. **Settings** can delete
originals automatically after some days, or store new videos in another folder.

Everything stays on your computer. ClipMaker only connects to the internet to download the videos you
paste, to download its tools and listening model the first time, to update the downloader when you
ask, and, only in AI mode, to send the video's transcript text to Anthropic. There is no tracking.

## How long it takes

On a 4-core Intel Xeon (2.3 GHz) Linux computer with 16 GB of memory and no graphics card, a 2-minute
talking video went from **Make clips** to finished clips in about 42 seconds with **Fast** speech
quality. Listening alone took 8 seconds on **Fast** and 20 on **Balanced**, the default. Longer
videos take longer; ClipMaker estimates the time from your computer's own speed.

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
