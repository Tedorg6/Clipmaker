# ClipMaker

Turn a long video into short clips for TikTok, YouTube Shorts and Instagram Reels, on your own computer.
ClipMaker finds the best moments, cuts them to a tall phone shape, adds word-by-word captions and evens
out the sound. You can adjust each clip, then download it.

**Use videos you own or have permission to use.** ClipMaker does not get around copy protection,
paywalls, logins or private videos.

## Install the desktop app

The easiest way: an app for Windows, macOS (Apple chips) or Linux, with everything it needs inside.

1. Open the [latest release](https://github.com/Tedorg6/clipmaker/releases/latest) and download the file for
   your computer: `…_x64-setup.exe` for Windows, `….dmg` for a Mac, `….AppImage` (any Linux) or `….deb`
   (Ubuntu, Debian, Mint) for Linux. On a Mac with an Intel chip, use the browser version below.
2. Install it:
   - **Windows:** double-click the file. Windows may say it "protected your PC", because the app isn't signed
     with a paid certificate: click **More info**, then **Run anyway**. It installs for you only, without
     asking for an administrator.
   - **Mac:** open the `.dmg` and drag **ClipMaker** into **Applications**. The first time you open it, macOS
     says it can't check the app, because it isn't notarized by Apple: click **Done**, then go to **System
     Settings > Privacy & Security**, scroll down and click **Open Anyway**. (In Terminal,
     `xattr -dr com.apple.quarantine /Applications/ClipMaker.app` does the same.)
   - **Linux:** for the AppImage, make it runnable (right-click > Properties > Allow executing, or
     `chmod +x ClipMaker_*.AppImage`) and double-click it. For the `.deb`, double-click it or run
     `sudo apt install ./ClipMaker_*.deb` (which also adds the video plug-ins it plays clips with); ClipMaker is
     then in your app menu.
3. Open ClipMaker from its icon. The first time, it downloads its listening model (about 490 MB), and if you
   used the browser version, it offers to bring your projects over.

Closing the window keeps ClipMaker running in the tray (the menu bar on a Mac), so clips and exports carry on;
its tray icon opens it again or quits it. **Settings > Desktop app** has start when you log in (off unless you
switch it on), updates and where your data is kept. It looks for a new version when it starts and once a day,
and installs one only when you click **Restart to update**. On Linux, the tray icon needs a desktop that shows
tray icons: most do; on GNOME, add the "AppIndicator and KStatusNotifierItem Support" extension.

<img src="docs/screenshots/desktop/first-run-bring-over-light.webp" alt="The first start of the app: bring over your projects from the browser version, choose its folder, or start fresh" width="49%"> <img src="docs/screenshots/desktop/settings-update-ready-light.webp" alt="Settings, Desktop app: start when you log in, a new version ready with Restart to update, and where ClipMaker keeps its data" width="49%">

To remove it: on Windows, **Settings > Apps > ClipMaker > Uninstall**; on a Mac, drag it from Applications to
the Bin; on Linux, delete the AppImage or run `sudo apt remove clip-maker`. Your projects stay where they are
(shown in **Settings > Desktop app**) until you delete that folder. `clipmaker --quit` stops a running
ClipMaker from a terminal or script.

## Or start it in your browser

The browser version needs no installing and works on any computer with Python's helper, uv:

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

Press **Edit** on a clip to change anything about it. The editor is described next.

### More ways to work

- **Several videos at once.** Paste several links (one per line) or drop several files. They wait in a
  queue on the start page, one after another, and the queue survives a restart. Move, pause or remove
  them there. **Watch folder** in Settings makes clips of every video you put in a folder.
- **Hook titles.** Turn on **Start every new clip with a hook title** in Settings, or press **Suggest 3
  hook titles** in the editor's Smart tools for ideas taken from what is said in the clip (AI or free
  templates).
- **Post text.** **Post text…** in each clip's menu writes a caption, title and hashtags for YouTube Shorts,
  Instagram Reels, Facebook Reels and TikTok, within each one's limits, in the tone you pick. Save
  hashtag sets, edit everything, then **Copy**.
- **Your logo on every clip.** **Logo watermark** in Settings uses the brand kit's logo: corner, size,
  opacity, safe margin, and which platforms get it. ClipMaker never adds its own logo.
- **A second caption language.** In the editor's Captions tool, **Second language** translates the
  captions with the AI, offline with a free model you download once, or as you type it. Show it on the
  video, or download it as a second .srt.
- **Monthly AI budget.** Settings sets what the AI may cost each month (5 dollars to start). ClipMaker
  warns you at 80% and switches to free mode at the budget.
- **Use it from your phone.** **Use it from your phone** in Settings (off to start) shows a QR code and
  a 6-digit PIN. Your phone opens ClipMaker in its browser over your home Wi-Fi: make clips, see results
  and do simple edits. Settings and deleting stay on the computer. Each phone stays signed in for 7 days,
  and you can sign any of them out. ClipMaker is never reachable from outside your home network.

![Use it from your phone, in Settings: a QR code, the address, the PIN and the phones signed in](docs/screenshots/wish-list/phone-access-settings.webp)

### How clips are picked

- **Why this clip.** Every clip has a **Why this clip** link. It lists what the score is made of in plain words
  ("Strong opening question", "Big laugh at 0:18", "Complete story"), with points that add up to the score and its
  weak points ("Ends a little abruptly"). Press a part to see its words in the transcript.
- **Who is speaking.** ClipMaker tells the voices in a video apart, offline, after a 31 MB download the first time.
  The picture follows whoever is talking, clips keep a question together with its whole answer, and the chips
  above the clips show only the clips where one person speaks. Press the pencil to give a voice a name. **Speaker
  names** in the editor's Captions tool puts the name above each person's words. Turn it off with **Tell the
  speakers apart** in Settings.
- **Learning what you keep.** Downloads, edits, deletes and the thumbs up and down on each clip teach ClipMaker
  what you like. After about 30 choices it starts to rank new clips a little toward that, and says so: "Picked
  for you: you usually keep short funny stories." Settings shows what it learned and has **Reset what ClipMaker
  learned** and an off switch. None of it leaves your computer.
- **Teaser opening.** **Suggest a teaser** in the editor's Smart tools finds the best two or three seconds of the
  payoff. Listen to it, then **Open with this** shows it first and plays the clip from the start.
- **Clean language.** Swear words from a list you can edit can stay, be muted or be bleeped, and be starred out in
  captions ("f***"). Choose that in Settings for downloads and for each platform, or for one clip in Smart tools.
  Nothing is cut, and only the video's own sound changes, never your music.

![Why this clip: the parts of the score in plain words, adding up to it, with the words each part is about](docs/screenshots/picking/why-this-clip.webp)

![The clips with who is talking: a chip for each voice, one renamed to Alex, and thumbs on each clip](docs/screenshots/picking/results-speakers.webp)

![The editor's Smart tools: a teaser opening added before the clip, and swear words set to bleep and starred](docs/screenshots/picking/editor-teaser-added.webp)

### Connect your accounts

**Accounts** (in the top bar) connects YouTube, Instagram, a Facebook Page and TikTok. Each card says what
ClipMaker may do there, the platform's limits, and how long the sign-in lasts.

- **You use your own developer app**, made for free at each platform's developer site. **Connect** walks you
  through it step by step, with links to the official pages and a box to tick at each step.
- **YouTube and TikTok** then sign in through your browser. **Instagram and Facebook** only send sign-ins to https
  web addresses, which an app on your computer doesn't have, so you make a token in their dashboard and paste it
  once.
- **Test connection** checks the permissions, the account type and how many posts are left today where the
  platform says. **Try a test upload** (asked first) sends a 3-second grey video that nobody else sees: private on
  YouTube (delete it in YouTube Studio), never published on Instagram, never published and then deleted on
  Facebook. **Disconnect** cancels ClipMaker's access where the platform allows it and deletes the sign-in
  from your computer.
- Sign-ins renew themselves. If a platform stops accepting one, the card says **Reconnect**, a dot appears on
  Accounts, you get one notification, and Autopilot pauses for that platform. A sign-in that can't renew itself
  is flagged a week before it ends.
- Sign-ins and app secrets stay in your system's keychain (or a private file only your user can read, if there is
  no keychain). They are never logged, never shown again, and go only to the platform they belong to. ClipMaker
  never likes, follows, comments or messages, and never posts to accounts you don't own.

![Accounts: YouTube and Instagram connected with their last test, Facebook Page and TikTok still to connect](docs/screenshots/accounts/accounts-connected.webp)

![Connect YouTube: the setup steps with boxes to tick and links to Google Cloud Console, then the app's details](docs/screenshots/accounts/connect-youtube-guide.webp)

![An Instagram sign-in that stopped working: the card says Reconnect and Accounts in the top bar has a red dot](docs/screenshots/accounts/accounts-reconnect.webp)

### Post a clip

Press **Post** on the best clip (or **Post…** in a clip's **⋯** menu). There is a tab for each platform.

- **The preview is the exact file that goes out**, made for that platform (your logo and language settings for
  it; never a logo on TikTok). The dashed box shows where the platform draws its name, caption and buttons.
- Write the **title, caption and hashtags**, choose a **cover** frame (YouTube can add words to it), who can watch,
  and the platform's own options. The **disclosure** questions (paid promotion, AI-made or altered, made for kids)
  start at No; you confirm them the first time you post to each platform.
- **Before it goes out** checks the file and the text against the platform's limits: length, size, frame rate,
  bitrate, colours, sound and loudness, a blank first frame, captions in the safe area, text lengths, and whether
  it was posted before. Most problems have a **Fix** button.
- **Post now** asks once, then ClipMaker sends it and checks that it arrived. It never posts the same clip, the
  same file, or a clip that looks or sounds the same, to the same place twice. If the connection drops at the
  wrong moment, it looks on the platform before doing anything else, and tells you what it found.
- **TikTok** only lets audited apps post, so you finish that one: **Export pack**, **Open TikTok's upload page**,
  paste the caption, then **I posted it**.
- **Export pack** works for every platform: a folder (and a .zip) with the video, cover, caption, title, captions
  file and a short README, to upload yourself.
- On the video's page, **Who owns this video?** records whether it's yours, licensed to you, or not yours. Only post
  videos you own or have permission to use: posting other people's content can get your account penalized or
  removed. Autopilot will only ever post videos marked as yours or licensed.

To try a real upload once, close ClipMaker and run `uv run python scripts/sandbox_post.py` (add `--desktop` for the
desktop app's data). It asks before each platform and never makes anything public.

![The Post panel for YouTube: the file with its safe area, the post text, settings, disclosures and the checks before it goes out](docs/screenshots/posting/post-youtube-checks.webp)

![Posted to YouTube: the status with a link to the video, and a copy to keep](docs/screenshots/posting/post-youtube-posted.webp)

![TikTok: the export pack, TikTok's upload page and "I posted it"](docs/screenshots/posting/post-tiktok-helper.webp)

### Plan your posts

Open **Plan** at the top. It shows a week (or a month) in your computer's time zone, with each platform in its own
colour.

- **Drag a clip from Ready onto a day** or onto a dashed suggested time. Drag a card to another day to move it.
  Without a mouse, use a clip's **Plan…** button, or **Add to plan** in the Post panel.
- **Rules** sets, for each platform, how many posts a day (always below the platform's own limit), the shortest
  gap between posts, quiet hours and days off. A time that breaks a rule is refused with the reason.
- **Nothing goes out without your OK.** About 30 minutes before, ClipMaker asks "Post to … at 1:00 pm?"; the
  notification opens a page with **Approve**, **Edit** and **Skip**. If you don't answer, it waits. You can also
  approve early, from the card or the Post panel.
- **YouTube (public) and Facebook** posts you approve in time are handed to the platform, which publishes them at
  their time even if your computer is off. Instagram and everything else goes out from ClipMaker at its time, so
  ClipMaker needs to be running then (the desktop app can sit in the tray).
- **If the computer was asleep**, a post up to 2 hours late goes out when it wakes; a later one moves to the next
  free time and you're told, one at a time, never in a burst.
- Only videos marked **Mine** or **Licensed** can be approved for the plan. TikTok cards remind you at their time
  and you post them yourself.
- **Export all planned** makes an export pack for every planned post in a week.

![The Plan: the Ready tray above a week with planned posts and suggested times](docs/screenshots/plan/plan-week.webp)

![Approving from the notification: the exact file, the post text, and Approve, Edit or Skip](docs/screenshots/plan/approve.webp)

### See what's working

Open **Insights** once you have posted. About an hour after each post, and again after a day, two days, a week and
then weekly for a month, ClipMaker reads the post's numbers from the platform's own statistics (views, likes,
comments, shares, and watch time where the platform gives it).

- **Top posts** this week and this month, each with its numbers, what changed since the last reading, and how it
  did against **your usual**: the typical views of your other posts on that platform at the same age. That way a
  two-day-old post isn't compared with a month-old one.
- **What's working** compares clip length, kind of clip, the opening, one or two voices, caption style, hook titles,
  time of day and day of the week. Each shows how many posts it's based on and how sure it is. With fewer than
  8 posts it says **Early signal**, and with fewer than 5 posts to compare it shows nothing and says how many more
  it needs. It never promises views.
- **Best times** shows, for each platform, which days and hours have done best so far. Every chart can be shown as
  a table.
- **TikTok**: you post there yourself, so add the post's link ("I posted it", or **Add the link** on its card) and
  connect TikTok in Accounts to see its numbers. ClipMaker only reads them.
- **Check now** reads the latest numbers straight away (at most every 10 minutes). Facebook needs the "read_insights" permission: if you connected it
  before, reconnect once.

![Insights with made-up test data: top posts, what's working, best times](docs/screenshots/insights/insights-light.webp)

![What's working and best times, dark theme (test data)](docs/screenshots/insights/insights-working-dark.webp)

### ClipMaker learns from your posts

Once your posts have numbers, **Insights** shows **What ClipMaker is learning**, all on this computer:

- The best **times** on each platform, the best clip **length**, the best **opening** (a teaser, a question or a
  plain start), the best **kind of clip** and the **topics** that did well. Each says why, how many posts it's
  based on and how sure it is, and every figure is an estimate that firms up as you post more. Nothing is suggested
  until 5 posts stand behind it, and under 8 posts it says **Early signal**.
- **Plan** uses it: the dashed suggested times become your best times (with the reason), the Ready tray marks the
  **Suggested next** clip, and new clips that look like the ones that did well move up a little in the list.
- **Try new things** (20% to start): that share of suggestions tries something other than the best so far, so
  ClipMaker keeps learning. Set it to 0 to always get the best so far.
- Turn off any rule with its **Use this** switch, and it's used nowhere.
- **What changed this week** says in plain words what moved since last week. It never promises views.

![What ClipMaker is learning, with made-up test data](docs/screenshots/insights/learning-dark.webp)

![Plan with a learned best time, a "trying new" time and the suggested next clip (test data)](docs/screenshots/insights/plan-learned-dark.webp)

### See what's rising in your niche

**Trends** shows what is doing well in your niche on YouTube this week, and which of your own videos already talk
about it. Set it up in **Settings > Your niche**: a few keywords (or **Suggest keywords from my videos**, then pick
the ones that fit), your language and region, and similar YouTube channels to watch. YouTube must be connected in
Accounts: the searches use your own account.

- **This week in your niche**: topics that several channels are doing well with in the last 7 days, well above
  their usual views, with the videos as evidence (links and dates), how fresh it is, how well it fits you, and a
  suggested angle, length and opening.
- **Matches in your library**: moments in your own videos where you talk about a rising topic. **Make clips from
  this** makes a clip that starts right there.
- **Formats that are working** (length, title style, how often the channels you watch post) and **Ideas to film
  next**, which also use what has worked on your own posts.
- **Refresh** shows what it uses before it runs (a few of YouTube's free daily searches, at most 10 a day). It also
  refreshes by itself once a day. Optional **Trend alerts** tell you when a keyword suddenly speeds up.
- The weekly **Trend briefing** (optional, needs your Anthropic key): Claude searches the web and writes a short
  summary with dated sources. It shows the most it can cost before it runs (about $0.31 with the default AI model,
  from your AI budget) and sends only your keywords, language and region.
- Only public titles, descriptions, lengths and numbers are read. ClipMaker never downloads other people's videos,
  doesn't use Google Trends (its API is invitation-only) or unofficial scrapers, and can't add trending sounds:
  add those in the platform's own app.

![Trends with a made-up cooking niche (test data from the fake YouTube used by the tests)](docs/screenshots/trends/trends-dark.webp)

![Settings, Your niche (test data)](docs/screenshots/trends/settings-niche-dark.webp)

## The editor

![The editor: tools on the left, the preview in the middle, settings on the right, and the timeline below](docs/screenshots/after/editor-text-desktop-dark.webp)

*The pictures here show a test pattern, not a real video.*

**Finding your way.** The first time, a short tour points out the four parts: the preview (the clip
exactly as it will export), the timeline, the tools and **Export**. **Help** (the ? button) shows it
again, lists every keyboard shortcut, and has **Search all commands** (Ctrl+K, or Cmd+K on a Mac): type
what you want, like "add text" or "warm look", and press Enter. Every button's tooltip shows its key.
Right-click anything on the timeline (or long-press it on a phone) for its menu. **Simple** mode keeps the
timeline to a few lanes; **Advanced** adds a lane per track, track switches and keyframes.

**Cutting.** A clip is made of pieces of the video, end to end on the timeline. Drag a piece's edge to
trim it, drag the piece to move it, press **S** to split at the playhead and **Delete** to remove a piece
(**Shift+Delete** also closes the gap). **Words** shows what was said: select words and press **Delete**
to cut them out. The round button between two pieces picks a transition. **M** drops a marker.

**Settings on the right** change with what's selected: with nothing selected, the clip's title, shape and
background; with a piece, its framing, timing, speed and sound; with captions, their style, place, size,
colors and the spelling of each word. Drag the picture on the preview to place it yourself.

**Adding things.**
- **Captions**: a style (karaoke, typewriter and more), font, colors and place; key words in a second
  color, and emoji suggestions to keep or drop. Save a caption look to use again.
- **Text** (or press **T**): a title, subtitle, label, callout, lower third, hook or quote at the playhead.
  Drag it on the preview, turn and resize it by its handles, double-click to type, and choose how it comes
  in and goes out.
- **Stickers**: 500 emoji, Follow, Like and Comment callouts, shapes, a progress bar and your own pictures.
- **Media**: your own videos and pictures, or another moment of the same video.
- **Audio**: your own music (MP3, WAV, M4A or AAC; you need the rights to it) and sound effects (eight
  made by ClipMaker, or your own). Music gets quieter while people talk, can loop, and shows its beats as
  ticks that edges snap to. Drag the knob in a sound's top corner to fade it.

**Making it look and sound right.**
- **Look**: ten color looks with a strength slider, plus brightness, contrast, color, sharpness, blur,
  vignette and grain. Hold **Hold to see the original** to compare.
- **Effects**: shake, zoom pulse, slow zoom, blur in or out, RGB split, flash, black-and-white pop,
  mirror and vignette pulse. Point at a look, effect or transition to see it on the preview first.
- With a piece selected: **Speed** (voices keep their pitch), **Play backwards**, **Hold the frame**,
  **Punch in**, **Detach audio** and **Clean up voice**.
- **Layout**: **Facecam + gameplay**, **Side by side**, or the whole picture over blur, a color, a
  gradient or a picture; **Add picture in picture** puts a small box of the video on top. In Advanced
  mode the diamond beside a Position row sets a key, so things move between keys.

**Smart tools** tidy a talking clip, and each shows what it found before anything changes: **Find filler
words** ("um", "uh", a word said twice), **Find pauses**, **Fit to length** (suggests which sentences to
drop, keeping the opening and the ending), and **Zoom in at every other cut**. With an Anthropic key saved
and AI picking on, the AI can choose the sentences or suggest titles; each shows its cost first.

**Templates** save a clip's style to use on any clip. **Apply to all clips** copies captions, look,
layout, the logo or a template to every clip of the video, after showing three of them with the change.
The **Brand kit** in Settings holds your colors, fonts and logo.

**Saving and exporting.** Every change is saved a moment later. **Undo** goes back step by step;
**History** lists the steps and keeps restore points. **Export clip** (Ctrl+E) sets the size (TikTok,
Reels and Shorts, Square, Portrait or Landscape), the frame rate and the quality (**Draft** is 720p and
fast), and says how long it will take and how big the file will be. Exports run in the background, so
you can keep editing, and each is kept as a version. The panel also makes a **Cover picture** and a
captions file (**.srt**), and can export every clip of the video at once. **Quick preview** (the film
button under the preview) makes the next five seconds through the real export.

![The export panel: size, frame rate, quality, and how long it will take](docs/screenshots/after/editor-export-desktop-light.webp)

**Keys.** Space plays; J, K and L play backward, stop and play forward; ← and → step a frame (Shift: a
second); ↑ and ↓ jump between cuts; S splits; Delete removes; Ctrl+D duplicates; Ctrl+C and Ctrl+V copy
and paste; Ctrl+Z undoes and Ctrl+Shift+Z redoes; Ctrl+E exports; + and − zoom the timeline; ? lists
them all. Use Cmd instead of Ctrl on a Mac. Keys never act while you are typing in a box. With a piece
focused (Tab), the arrows move it and Alt+arrows trim it.

**On a phone** the preview is on top, the timeline in the middle and the tools in a row at the bottom;
each tool opens as a sheet. Drag to scrub, pinch to zoom the timeline, and long-press an item for its menu.

<img src="docs/screenshots/after/editor-phone-light.webp" alt="The editor on a phone: the preview, the timeline and a row of tools" width="260">

**Settings** also has **Speed on this computer** (the speed targets and what was measured here) and
**About and licenses**, which lists every font, picture, model and library ClipMaker includes or
downloads, with its license.

## How long it takes

On a 4-core Intel Xeon (2.3 GHz) Linux computer with 16 GB of memory and no graphics card, a 2-minute
talking video went from **Make clips** to finished clips in about 42 seconds with **Fast** speech
quality. Listening alone took 8 seconds on **Fast** and 20 on **Balanced**, the default. Longer
videos take longer; ClipMaker estimates the time from your computer's own speed.

### Speed targets

Measured on 28 December 2026 on that same computer, in Chromium with no graphics card (it draws in software,
so an ordinary laptop should be at least as fast). Every number is from the app's own meter, described below.

| | Target | Measured |
|---|---|---|
| Opening a 60-second clip in the editor | under 2 s | 0.07 to 0.13 s (from the click, or from loading the page) |
| Clicks and key presses showing on screen | under 100 ms | 95% within 48 to 56 ms; the slowest 128 to 144 ms |
| Dragging on the timeline with 300 items | near 60 frames a second | 60 frames a second |
| The preview playing one video, three layers and one effect | 30 frames a second or more | 60 frames a second |
| Memory of the editor's tab | under about 1.5 GB | 634 MB (the page and its video drawing together) |
| A **Draft** export of a 30-second clip (one piece and its captions) | under 3 times its length | 9.3 s, 0.3 times its length |
| A **Draft** export of a 25.5-second clip with a lot of edits | under 3 times its length | 38.5 s, 1.5 times its length |

The clip with a lot of edits has a gradient title, emoji, an arrow, a progress bar, a picture, a look, a zoom
effect, music with ducking, cleaned-up voice and captions. Gradient titles used to be the slow part (the same
export took 61 seconds before); they are now drawn once as a picture and cut to the letters' shape. A
**Quick preview** of five seconds of that clip takes about 12 seconds, most of it the sound being evened out
for the whole clip so the preview sounds like the export.

**Check it on your computer.** **Settings → Speed on this computer** shows the same targets next to what
the editor measured while you used it: how long clips took to open, how quickly clicks and keys showed,
frames a second while playing and while dragging, memory (Chrome and Edge only) and your last Draft
export. It measures while you work, keeps the numbers in this browser only and sends nothing anywhere.
**Copy as a table** gives a table like the one above, ready to paste here.

## If something goes wrong

ClipMaker explains each problem it knows about, with a button for what to do next.
**Settings > Check my setup** tests everything it needs and offers a fix where it can.

| Problem | What to do |
|---|---|
| Mac won't open ClipMaker or `start.command` | **System Settings > Privacy & Security**, click **Open Anyway**, then open it again. Older Macs: right-click it, **Open**. |
| The desktop app says it couldn't start | Click **Try again**. If that doesn't help, **Open the logs folder** on the same page shows why. |
| Windows "protected your PC" | Click **More info**, then **Run anyway**. |
| uv didn't install | Check your internet and run the start file again, or install uv from docs.astral.sh/uv. |
| A link doesn't work | If you're allowed to, get the video file another way and drop it in. |
| It's slow | **Settings**: speech quality **Fast**. Or use **Only use part of the video**. |
| Not enough space | **Library > Free up space**, or delete videos you're done with. |
| Anything else | **Settings > Open logs folder** has the details (never your API key). |

To update the browser version, download the new version and move the `data` folder from the old one into it.
To remove it, delete this folder; your projects are in its `data` folder. (The desktop app updates itself.)

## Thanks

The video fonts are Anton, Archivo Black, Bricolage Grotesque, DM Serif Display, Inter, Montserrat and
Noto Sans (SIL Open Font License) and Permanent Marker (Apache 2.0). The stickers are Noto Emoji
(Apache 2.0). The Follow, Like and Comment callouts are drawn for ClipMaker (by `scripts/make_callouts.mjs`, with
Montserrat) and copy no platform's logo. Icons are Lucide (ISC); the face finder is OpenCV's YuNet. The built-in sound effects are
made by ClipMaker's own code the first time it runs; no music or sounds are downloaded. The desktop app is built
with Tauri and carries Python (packed by PyInstaller), FFmpeg (GPL; its source is at ffmpeg.org) and Deno. The full
licenses are in **Settings > About** and in `backend/assets/licenses`.
