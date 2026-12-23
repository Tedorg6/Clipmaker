"""Make the small pictures of each caption style shown in the editor (frontend/public/caption-styles/).

They are drawn by the same caption code and subtitle renderer as real clips, so they show the real look.
Run after changing a caption style:  uv run python scripts/make_style_previews.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import config  # noqa: E402
from backend.models import CaptionStyle, Sentence, Transcript, Word  # noqa: E402
from backend.pipeline import captions  # noqa: E402
from backend.services import ffmpeg  # noqa: E402

OUT = ROOT / "frontend" / "public" / "caption-styles"
TEXT = "this is how your captions look"
W, H = 1080, 1920
BAND = 640  # height of the strip around the captions that the picture shows


def sample_transcript() -> Transcript:
    words, t = [], 0.0
    for text in TEXT.split():
        words.append(Word(text=text, start=t, end=t + 0.4))
        t += 0.45
    return Transcript(language="en", duration=t, words=words,
                      sentences=[Sentence(id=0, start=0, end=t, text=TEXT, first_word=0, last_word=len(words) - 1)])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    transcript = sample_transcript()
    for preset in captions.PRESETS:
        if preset == "none":
            continue
        style = captions.default_style(preset).model_copy(update={"position": "middle"})
        assert isinstance(style, CaptionStyle)
        lay = captions.layout(transcript, 0, transcript.duration, W, H, style, {})
        # Show the moment the third word of the first caption is spoken (or the last word, for short groups).
        first = lay.groups[0]
        at = first.word_times[min(2, len(first.word_times) - 1)][1] + 0.1
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "captions.ass"
            ass.write_text(captions.build_ass(lay, style), encoding="utf-8")
            top = (H - BAND) // 2
            ffmpeg.run_ffmpeg(
                ["-f", "lavfi", "-i", f"gradients=s={W}x{H}:c0=0x3a4a5c:c1=0x8a6f5a:x0=0:y0=0:x1={W}:y1={H}:d=10:r=10",
                 "-ss", f"{at:.2f}", "-frames:v", "1",
                 "-vf", f"subtitles=captions.ass:fontsdir={config.FONTS_DIR.as_posix()},crop={W}:{BAND}:0:{top},scale=360:-2",
                 "-q:v", "4", str(OUT / f"{preset}.jpg")],
                cwd=Path(tmp),
            )
        print("made", preset)


if __name__ == "__main__":
    main()
