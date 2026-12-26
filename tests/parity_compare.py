"""Compare preview screenshots with the same frames of a real export (for frontend/e2e/parity.spec.ts).

    uv run python -m tests.parity_compare <job.json>

The job names an exported video and a list of checks, each with a frame number, a screenshot of the editor's
preview at that frame, and the part of the picture to compare:

- "top" / "bottom": the plain band above or below a picture fitted into a solid background, where text and
  captions sit. Only the box around what is drawn there (in either picture) is compared, so the empty
  background can't hide a difference.
- "full": the whole frame.

Either way the outer edge is left out: the preview's corners are rounded and show the page behind them.

A job may give "detail": how many export pixels one pixel of the editor's preview copy covers where the picture
is blown up (registry.MAGNIFIED_COLOUR_LIMIT). Both pictures are then made that many times smaller before they
are measured, so the copy's missing detail isn't counted as a difference.

Each check gets two numbers:

- "ssim": SSIM of the brightness (luma), as SSIM is defined; 1 is identical. Not of red, green and blue one by
  one: SSIM weighs brightness as a ratio, so a channel near zero (the blue of yellow, the whole of a dark
  frame) turns a difference of a level or two, which nobody can see, into a large loss.
- "colour": how far apart the colours are, so a picture of the right brightness in the wrong colours still
  fails (registry.COLOUR_LIMIT): the difference in hue and saturation (CIELAB chroma, delta C*ab) that 99% of
  the compared area stays within, after smoothing away fine detail (4 px). Letters whose edges fall a pixel
  apart don't count; a word or a part of the picture in another colour does. Brightness is SSIM's part.

Prints {"ssim": [...], "colour": [...], "control": ..., "control_colour": ..., "control_kind": ...} as JSON, and saves each pair side
by side in `out_dir` for looking at. The control is the first check measured against a wrong picture, to show
the test can tell: text against the export moved 3 px, a whole picture against the export 3 frames later (a
transition running ahead of the preview).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

BANDS = {"top": (0.0, 0.335), "bottom": (0.665, 1.0)}
DIFF = 30  # how far from the background colour a pixel must be to count as drawn
PAD = 10  # pixels around what is drawn
# Both pictures are softened by about a pixel first: the browser and libass smooth the edges of letters a little
# differently, which full-size SSIM punishes on every edge, while text 2 px out of place still scores below
# the text threshold. Each job also measures one check against a wrong picture ("control"), so a run shows the
# test can still tell.
BLUR = 1.0
CONTROL_SHIFT = 3  # pixels, for text
# How clear the match must be (the peak of the phase correlation, about 1 for a sharp picture) before the
# export is moved to line up: a blurred or plain middle band gives a peak near 0 and a made-up shift.
ALIGN_PEAK = 0.3
CONTROL_FRAMES = 3  # frames, for whole pictures


def ssim(a: np.ndarray, b: np.ndarray) -> float:
    """Mean SSIM (11x11 Gaussian window, sigma 1.5) of the luma of two BGR pictures."""
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    x = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float64)
    y = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float64)
    blur = lambda im: cv2.GaussianBlur(im, (11, 11), 1.5)
    mx, my = blur(x), blur(y)
    sxx, syy, sxy = blur(x * x) - mx * mx, blur(y * y) - my * my, blur(x * y) - mx * my
    m = ((2 * mx * my + c1) * (2 * sxy + c2)) / ((mx * mx + my * my + c1) * (sxx + syy + c2))
    return float(m.mean())


COLOUR_BLUR = 4.0


def smaller(im: np.ndarray, factor: float) -> np.ndarray:
    """The picture `factor` times smaller (for "detail"); as it is for 1 or less."""
    if factor <= 1:
        return im
    return cv2.resize(im, (max(1, round(im.shape[1] / factor)), max(1, round(im.shape[0] / factor))), interpolation=cv2.INTER_AREA)


def colour(a: np.ndarray, b: np.ndarray) -> float:
    """The chroma difference (delta C*ab) that 99% of two BGR pictures stay within, after smoothing."""
    lab = lambda im: cv2.cvtColor(cv2.GaussianBlur(im, (0, 0), COLOUR_BLUR).astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    d = lab(a) - lab(b)
    return float(np.percentile(np.hypot(d[..., 1], d[..., 2]), 99))


def region(prev: np.ndarray, exp: np.ndarray, kind: str, bg: tuple[int, int, int]) -> tuple[int, int, int, int] | None:
    """(x0, y0, x1, y1) to compare, or None when neither picture draws anything there."""
    h, w = prev.shape[:2]
    m = round(min(w, h) * 0.04)  # the preview's rounded corners show the page behind them: leave the edges out
    if kind == "full":
        return m, m, w - m, h - m
    y0, y1 = round(BANDS[kind][0] * h), round(BANDS[kind][1] * h)
    colour = np.array(bg[::-1], dtype=np.int16)  # BGR
    drawn = np.zeros((h, w), bool)
    for im in (prev, exp):
        drawn |= np.abs(im.astype(np.int16) - colour).max(axis=2) > DIFF
    drawn[:max(y0, m)] = False
    drawn[min(y1, h - m):] = False
    drawn[:, :m] = False
    drawn[:, w - m:] = False
    ys, xs = np.nonzero(drawn)
    if not len(xs):
        return None
    return (max(0, xs.min() - PAD), max(y0, ys.min() - PAD), min(w, xs.max() + PAD + 1), min(y1, ys.max() + PAD + 1))


def align(prev: np.ndarray, exp: np.ndarray) -> np.ndarray:
    """Line the export up with the screenshot. The frame's size is rounded to whole pixels, so it isn't quite
    the canvas's shape and the two can be a fraction of a pixel apart; the video in the middle of the frame
    (the same in both) says by how much. Text and captions are not used for this, so an offset of theirs
    still counts."""
    h, w = prev.shape[:2]
    gray = lambda im: cv2.cvtColor(im[round(0.36 * h):round(0.64 * h)], cv2.COLOR_BGR2GRAY).astype(np.float32)
    (dx, dy), peak = cv2.phaseCorrelate(gray(exp), gray(prev))
    # No clear match (a blurred or plain picture), or more than a slip: compare as they are.
    if peak < ALIGN_PEAK or max(abs(dx), abs(dy)) > 3:
        return exp
    move = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(exp, move, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def frames(ffmpeg: str, video: Path, numbers: list[int], into: Path) -> dict[int, Path]:
    """Pull exact frames (by number) out of the video in one pass."""
    wanted = sorted(set(numbers))
    pick = "+".join(f"eq(n\\,{n})" for n in wanted)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(video), "-vf", f"select={pick}", "-fps_mode", "passthrough",
                    str(into / "f%04d.png")], check=True)
    got = sorted(into.glob("f*.png"))
    if len(got) != len(wanted):
        raise SystemExit(f"asked for {len(wanted)} frames, got {len(got)}")
    return dict(zip(wanted, got))


def main() -> None:
    from backend.services import ffmpeg as tools

    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    bg = tuple(int(job["bg"][i:i + 2], 16) for i in (1, 3, 5))
    full = job["checks"][0]["region"] == "full"
    # Fixtures of pieces that each show one look or effect give the next piece's frame as the wrong picture.
    offset = int(job.get("control_frames", CONTROL_FRAMES))
    detail = float(job.get("detail", 1.0))
    later = [c["frame"] + offset for c in job["checks"]] if full else []
    with tempfile.TemporaryDirectory() as tmp:
        pulled = frames(tools.tools().ffmpeg, Path(job["video"]), [c["frame"] for c in job["checks"]] + later, Path(tmp))
        results: list[float] = []
        colours: list[float] = []
        control: float | None = None
        control_colour: float | None = None

        def load(frame: int, size: tuple[int, int]) -> np.ndarray:
            im = cv2.imread(str(pulled[frame]))
            return im if im.shape[:2] == size[::-1] else cv2.resize(im, size, interpolation=cv2.INTER_AREA)

        for c in job["checks"]:
            prev = cv2.imread(c["preview"])
            exp = cv2.imread(str(pulled[c["frame"]]))
            # Compare at the smaller of the two sizes: the larger one is scaled down to it.
            if prev.shape[0] > exp.shape[0]:
                prev = cv2.resize(prev, (exp.shape[1], exp.shape[0]), interpolation=cv2.INTER_AREA)
            exp = load(c["frame"], (prev.shape[1], prev.shape[0]))
            exp = align(prev, exp)
            big = prev
            prev, exp = smaller(prev, detail), smaller(exp, detail)
            box = region(prev, exp, c["region"], bg)
            if box is None:
                results.append(1.0)  # both show nothing there
                colours.append(0.0)
                continue
            x0, y0, x1, y1 = box
            soft = lambda im: cv2.GaussianBlur(im, (0, 0), BLUR)
            a, b = soft(prev)[y0:y1, x0:x1], soft(exp)[y0:y1, x0:x1]
            if min(a.shape[:2]) < 11:
                results.append(1.0)
                colours.append(0.0)
                continue
            results.append(round(ssim(a, b), 4))
            colours.append(round(colour(prev[y0:y1, x0:x1], exp[y0:y1, x0:x1]), 2))
            if control is None:
                if full:
                    wrong = smaller(align(big, load(c["frame"] + offset, (big.shape[1], big.shape[0]))), detail)
                else:
                    wrong = cv2.warpAffine(exp, np.float32([[1, 0, 0], [0, 1, CONTROL_SHIFT]]), (exp.shape[1], exp.shape[0]),
                                           borderMode=cv2.BORDER_REPLICATE)
                control = round(ssim(a, soft(wrong)[y0:y1, x0:x1]), 4)
                control_colour = round(colour(prev[y0:y1, x0:x1], wrong[y0:y1, x0:x1]), 2)
            pair = np.hstack([prev[y0:y1, x0:x1], np.full((y1 - y0, 6, 3), 255, np.uint8), exp[y0:y1, x0:x1]])
            cv2.imwrite(str(out_dir / f"{c['name']}.png"), pair)
    kind = (f"{offset} frames" if "control_frames" not in job else "the next piece") if full else f"{CONTROL_SHIFT} px"
    print(json.dumps({"ssim": results, "colour": colours, "control": control, "control_colour": control_colour,
                      "control_kind": kind}))


if __name__ == "__main__":
    main()
