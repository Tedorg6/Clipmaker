"""Test material made on the fly: a video from ffmpeg's test patterns and a hand-written transcript."""

from __future__ import annotations

import subprocess
from pathlib import Path

from backend.models import Transcript, Word
from backend.pipeline.transcribe import group_sentences
from backend.services import ffmpeg

SCRIPT = [
    "Hey guys, welcome back to the channel.",
    "In this video we talk about saving money.",
    "Why do most people never save anything?",
    "Here's the secret nobody tells you about money.",
    "You need to pay yourself first, every single month.",
    "And that means before rent, before food, before anything else.",
    "I remember when I was twenty and broke.",
    "I had nothing in the bank and no plan at all.",
    "Then one day my grandmother gave me one piece of advice.",
    "She said, put ten percent away and pretend it does not exist.",
    "That changed everything for me.",
    "Within five years I had enough to buy my first car with cash.",
    "This video is sponsored by a budgeting app, use code SAVE for ten percent off.",
    "So, back to the topic.",
    "The biggest mistake is waiting for the perfect moment.",
    "There is no perfect moment, you just have to start today.",
    "Start small, even five dollars a week is fine.",
    "What matters is the habit, not the amount.",
    "Wow, I still can't believe how simple it is!",
    "Most people overcomplicate it with spreadsheets and apps.",
    "You don't need any of that to get started.",
    "Just open a second account and automate the transfer.",
    "That's it, that's the whole trick.",
    "If this helped you, please subscribe and hit the bell.",
    "Thanks for watching, see you next time.",
]


def make_transcript(duration: float, start_at: float = 1.0, wps: float = 2.6, sentence_gap: float = 0.6,
                    language: str = "en") -> Transcript:
    """Spread SCRIPT over the video: words at a steady pace, a short pause between sentences, repeated to fill."""
    words: list[Word] = []
    t = start_at
    i = 0
    while True:
        sentence = SCRIPT[i % len(SCRIPT)]
        tokens = sentence.split()
        need = len(tokens) / wps
        if t + need > duration - 1.0:
            break
        for tok in tokens:
            length = max(0.12, (len(tok) / 6) / wps * 1.6)
            step = 1 / wps
            words.append(Word(text=tok, start=round(t, 3), end=round(t + min(length, step * 0.9), 3), prob=0.95))
            t += step
        t += sentence_gap
        i += 1
    return Transcript(language=language, duration=duration, words=words,
                      sentences=group_sentences(words, language), model="hand-written")


def make_video(path: Path, duration: float = 60, size: str = "640x360", fps: int = 30, audio: bool = True,
               loud_at: tuple[float, float] | None = None, extra: list[str] | None = None) -> Path:
    """A test-pattern video with a quiet tone (and an optional loud stretch, like applause)."""
    t = ffmpeg.tools()
    cmd = [t.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
           "-i", f"testsrc2=size={size}:rate={fps}:duration={duration}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={duration}"]
        vol = f"if(between(t,{loud_at[0]},{loud_at[1]}),1.0,0.12)" if loud_at else "0.12"
        cmd += ["-filter_complex", f"[1:a]volume='{vol}':eval=frame[a]", "-map", "0:v", "-map", "[a]", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "35", "-pix_fmt", "yuv420p", *(extra or []), str(path)]
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL)
    return path
