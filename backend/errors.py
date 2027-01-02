"""Every error the user can see: what happened, why, and what to do next (section 9)."""

from __future__ import annotations

from backend.models import FriendlyError

# code: (title, message, action, action label)
CATALOGUE: dict[str, tuple[str, str, str, str]] = {
    "not_a_link": (
        "That doesn't look like a video link.",
        "It should start with https://",
        "focus_input", "Fix the link",
    ),
    "unsafe_link": (
        "I can't open that address.",
        "Links to your own computer or home network aren't allowed, for safety.",
        "focus_input", "Fix the link",
    ),
    "playlist": (
        "That's a playlist, not a single video.",
        "Open the video you want and copy its own link.",
        "focus_input", "Paste another link",
    ),
    "unsupported_site": (
        "I can't find a video at that link.",
        "The site may not be supported, or the page has no video.",
        "upload", "Upload a file instead",
    ),
    "private": (
        "This video isn't public, so I can't open it.",
        "It may be private, deleted, age-restricted or for members only.",
        "upload", "Upload a file instead",
    ),
    "region_blocked": (
        "This video isn't available in your country.",
        "The owner has limited where it can be watched.",
        "upload", "Upload a file instead",
    ),
    "bot_check": (
        "The site is blocking automatic downloads right now.",
        "It wants proof that a person is watching. Waiting a while usually helps.",
        "upload", "Upload a file instead",
    ),
    "outdated_downloader": (
        "The site changed something.",
        "Updating the downloader usually fixes this.",
        "update_downloader", "Update and try again",
    ),
    "live": (
        "This is still live.",
        "Try again when it has finished.",
        "back", "Go back",
    ),
    "drm": (
        "This video is copy-protected, so it can't be used.",
        "ClipMaker only works with videos that aren't locked.",
        "back", "Go back",
    ),
    "offline": (
        "You seem to be offline.",
        "Check your internet connection and try again.",
        "retry", "Try again",
    ),
    "disk_full": (
        "There isn't enough free space.",
        "",
        "free_space", "Free up space",
    ),
    "no_audio": (
        "This video has no sound, so I picked moments by looking at the picture.",
        "",
        "none", "",
    ),
    "no_speech": (
        "I didn't hear anyone talking, so I picked moments by movement and sound, without captions.",
        "",
        "none", "",
    ),
    "bad_api_key": (
        "That key didn't work.",
        "Check that you copied the whole key, or use free mode.",
        "settings", "Open Settings",
    ),
    "nothing_found": (
        "I couldn't find strong moments.",
        "Try a longer clip length or a different part of the video.",
        "change_options", "Change options",
    ),
    "interrupted": (
        "This was interrupted.",
        "I can carry on from where it stopped.",
        "resume", "Carry on",
    ),
    "not_a_video": (
        "That file isn't a video I can read.",
        "Try an mp4, mov, mkv or webm file.",
        "upload", "Choose another file",
    ),
    "too_big": (
        "That file is too big.",
        "",
        "upload", "Choose another file",
    ),
    "bad_asset": (
        "That file can't be used.",
        "",
        "upload", "Choose another file",
    ),
    "download_failed": (
        "The video didn't download.",
        "The site stopped sending it. This is often temporary.",
        "retry", "Try again",
    ),
    "speech_model_missing": (
        "The listening model isn't downloaded yet.",
        "It's needed once, then works offline.",
        "setup", "Download it",
    ),
    "render_failed": (
        "This clip didn't finish.",
        "Something went wrong while making the video file.",
        "retry_clip", "Try again",
    ),
    "source_missing": (
        "The original video was deleted to save space.",
        "Clips you already made are still here, but this one can't be changed.",
        "back", "Go back",
    ),
    "tools_missing": (
        "A video tool is missing.",
        "Open “Check my setup” to fix it.",
        "health", "Check my setup",
    ),
    "edit_conflict": (
        "This clip changed in another window.",
        "Your latest change here wasn't saved. Reload to get the newest version, then make it again.",
        "reload", "Reload",
    ),
    "timeline_invalid": (
        "That change can't be saved.",
        "The edit isn't possible as it is.",
        "reload", "Reload",
    ),
    "too_new": (
        "This clip was edited with a newer ClipMaker.",
        "Update ClipMaker to open it. Nothing was changed.",
        "back", "Go back",
    ),
    "cant_export": (
        "This edit can't be exported yet.",
        "It uses something this version can't make into a video file.",
        "back", "Go back",
    ),
    "unexpected": (
        "Something went wrong.",
        "This shouldn't happen. The details below help find the cause.",
        "retry", "Try again",
    ),
    "phone_pair": (
        "Pair this phone first.",
        "Type the 6-digit PIN that ClipMaker shows on your computer, in Settings.",
        "none", "",
    ),
    "phone_refused": (
        "That isn't available from a phone.",
        "Use ClipMaker on your computer for it.",
        "back", "OK",
    ),
    "not_now": (
        "That can't be done right now.",
        "Something needs to change first.",
        "back", "OK",
    ),
    "platform_refused": (
        "The platform said no.",
        "Check the setup steps and try again.",
        "none", "",
    ),
    "platform_unreachable": (
        "Couldn't reach the platform.",
        "Check your internet connection and try again.",
        "retry", "Try again",
    ),
    "account_setup": (
        "A setup step is missing.",
        "Follow the steps on the card first.",
        "none", "",
    ),
    "post_blocked": (
        "Not ready to post.",
        "Some checks need attention first. They're listed in the Post panel.",
        "none", "",
    ),
    "already_posted": (
        "Already posted.",
        "This clip, or the same video, is already out there (or on its way) on this platform. ClipMaker never posts "
        "the same thing twice.",
        "none", "",
    ),
    "plan_rule": (
        "That time doesn't fit the rules.",
        "Pick another time, or change the platform's rules on the Plan page.",
        "none", "",
    ),
    "rights_needed": (
        "Say who owns this video first.",
        "ClipMaker only posts from the plan when the video is marked as yours or licensed to you, on the video's page.",
        "none", "",
    ),
    "cancelled": (
        "Stopped.",
        "You cancelled this. Everything finished so far is kept, so carrying on picks up where it stopped.",
        "resume", "Carry on",
    ),
}


def friendly(code: str, details: str = "", message: str | None = None) -> FriendlyError:
    title, default_message, action, label = CATALOGUE.get(code, CATALOGUE["unexpected"])
    return FriendlyError(
        code=code if code in CATALOGUE else "unexpected",
        title=title,
        message=message if message is not None else default_message,
        action=action,
        action_label=label,
        details=details[-4000:],
    )


def _size(n: int) -> str:
    gb = n / 1024**3
    return f"{gb:.1f} GB" if gb >= 1 else f"{max(1, round(n / 1024**2))} MB"


def disk_full(need_bytes: int, have_bytes: int) -> FriendlyError:
    return friendly("disk_full", message=f"You need about {_size(need_bytes)} free, and you have {_size(have_bytes)}.")


class ClipMakerError(Exception):
    """An error with a friendly explanation attached."""

    def __init__(self, code: str, details: str = "", message: str | None = None):
        super().__init__(f"{code}: {details}")
        self.friendly = friendly(code, details, message)
        self.code = self.friendly.code

    @classmethod
    def from_friendly(cls, err: FriendlyError) -> "ClipMakerError":
        inst = cls(err.code, err.details)
        inst.friendly = err
        inst.code = err.code
        return inst


class Cancelled(Exception):
    """Raised inside the pipeline when the user presses Cancel."""
