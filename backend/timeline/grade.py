"""Looks and adjustments: what each does to a picture, written once here and once in
frontend/src/studio/grade.ts. tests/test_grade.py writes cases to tests/golden/grade_cases.json and
grade.test.ts checks that the preview's copy gives the same answers.

Every look and every colour adjustment maps a colour to a colour, so the export bakes all of them into one 3D
LUT (a .cube file made at export time, at the chosen strength: no LUT files are shipped or downloaded) and the
preview builds the same table into a 3D texture. Both read it with trilinear interpolation. Sharpness, blur,
vignette and grain depend on neighbouring pixels or on where the pixel is, so they are steps of their own,
in this order after the table: sharpen, blur, vignette, grain.

Colours are 0 to 1, as the picture is shown (not linear light). Every step clamps to 0..1.
"""

from __future__ import annotations

import math

import numpy as np

LUT_SIZE = 33
LUMA = np.array([0.2126, 0.7152, 0.0722])

# Colour adjustments: key -> (label, low, high). Values are stored from -1 to 1 (0 to 1 for the last four);
# the inspector shows them as -100 to 100.
COLOUR_ADJUST = ["temperature", "tint", "brightness", "contrast", "highlights", "shadows", "saturation", "vibrance"]
DETAIL_ADJUST = ["sharpness", "blur", "vignette", "grain"]
ADJUST_LABELS = {
    "brightness": "Brightness", "contrast": "Contrast", "saturation": "Saturation", "vibrance": "Vibrance",
    "temperature": "Temperature", "tint": "Tint", "highlights": "Highlights", "shadows": "Shadows",
    "sharpness": "Sharpness", "vignette": "Vignette", "grain": "Grain", "blur": "Blur",
}


def _clamp(x: np.ndarray) -> np.ndarray:
    return np.clip(x, 0.0, 1.0)


def _luma(x: np.ndarray) -> np.ndarray:
    return (x @ LUMA)[..., None]


# --- the steps -----------------------------------------------------------------------------------------


def saturation(x: np.ndarray, k: float) -> np.ndarray:
    lum = _luma(x)
    return _clamp(lum + (x - lum) * k)


def vibrance(x: np.ndarray, v: float) -> np.ndarray:
    """More saturation where there is little, less where there is already a lot."""
    lum = _luma(x)
    sat = (x.max(axis=-1) - x.min(axis=-1))[..., None]
    return _clamp(lum + (x - lum) * (1.0 + v * (1.0 - sat)))


def contrast(x: np.ndarray, a: float) -> np.ndarray:
    """An S-curve that keeps black and white where they are: slope 1 + a/2 in the middle, a from -1 to 1."""
    return _clamp(x + a * x * (1.0 - x) * (2.0 * x - 1.0))


def brightness(x: np.ndarray, b: float) -> np.ndarray:
    """A gamma curve: the middle gets lighter or darker, black and white stay."""
    return _clamp(np.power(x, 2.0 ** (-b)))


def temperature(x: np.ndarray, t: float) -> np.ndarray:
    return _clamp(x * np.array([1.0 + 0.1 * t, 1.0, 1.0 - 0.1 * t]))


def tint(x: np.ndarray, m: float) -> np.ndarray:
    """Positive: towards magenta (less green); negative: towards green."""
    return _clamp(x * np.array([1.0, 1.0 - 0.08 * m, 1.0]))


def highlights(x: np.ndarray, h: float) -> np.ndarray:
    return _clamp(x + 0.6 * h * x * x * (1.0 - x))


def shadows(x: np.ndarray, s: float) -> np.ndarray:
    return _clamp(x + 0.6 * s * x * (1.0 - x) * (1.0 - x))


def lift(x: np.ndarray, black: float, white: float) -> np.ndarray:
    return _clamp(black + x * (white - black))


def gain(x: np.ndarray, r: float, g: float, b: float) -> np.ndarray:
    return _clamp(x * np.array([r, g, b]))


def split_tone(x: np.ndarray, dark: tuple[float, float, float], light: tuple[float, float, float]) -> np.ndarray:
    """Push the dark parts by `dark` and the light parts by `light` (each an RGB offset)."""
    lum = _luma(x)
    return _clamp(x + (1.0 - lum) ** 2 * np.array(dark) + lum ** 2 * np.array(light))


# --- looks ---------------------------------------------------------------------------------------------

# Each look is a list of steps: (step name, arguments). Names and the order are the same in grade.ts.
LOOKS: dict[str, tuple[str, str, list[tuple[str, tuple[float, ...]]]]] = {
    "natural": ("Natural", "A little more depth and color, nothing you'd notice.",
                [("contrast", (0.12,)), ("vibrance", (0.12,))]),
    "warm": ("Warm", "Golden, like late afternoon sun.",
             [("temperature", (0.5,)), ("split_tone", ((0.0, 0.0, -0.02), (0.03, 0.01, 0.0))), ("saturation", (1.06,))]),
    "cool": ("Cool", "Crisp and a little blue.",
             [("temperature", (-0.5,)), ("tint", (0.08,)), ("saturation", (0.95,))]),
    "vivid": ("Vivid", "Bold colors and punchy contrast.",
              [("contrast", (0.25,)), ("saturation", (1.3,)), ("vibrance", (0.2,))]),
    "matte": ("Matte", "Soft blacks, gentle contrast.",
              [("lift", (0.07, 0.94)), ("contrast", (-0.15,)), ("saturation", (0.9,))]),
    "faded": ("Faded", "Washed out, like an old print.",
              [("lift", (0.12, 0.92)), ("saturation", (0.7,)), ("temperature", (0.15,))]),
    "film": ("Film", "Rich contrast, cool shadows, warm light.",
             [("contrast", (0.35,)), ("split_tone", ((-0.02, 0.01, 0.03), (0.04, 0.015, -0.03))),
              ("saturation", (0.9,)), ("lift", (0.03, 0.98))]),
    "teal-orange": ("Teal and orange", "The blockbuster look: teal shadows, warm skin.",
                    [("split_tone", ((-0.08, 0.03, 0.07), (0.09, 0.02, -0.07))), ("contrast", (0.2,)), ("saturation", (1.1,))]),
    "mono": ("Mono", "Black and white with some bite.",
             [("saturation", (0.0,)), ("contrast", (0.25,))]),
    "night": ("Night", "Dark and blue, as if shot at night.",
              [("gain", (0.7, 0.8, 1.0)), ("brightness", (-0.35,)), ("saturation", (0.6,)), ("contrast", (0.1,))]),
}

STEPS = {
    "saturation": saturation, "vibrance": vibrance, "contrast": contrast, "brightness": brightness,
    "temperature": temperature, "tint": tint, "highlights": highlights, "shadows": shadows, "lift": lift,
    "gain": gain, "split_tone": split_tone,
}


def apply_look(x: np.ndarray, look: str, strength: float) -> np.ndarray:
    if look not in LOOKS or strength <= 0:
        return x
    y = x
    for name, args in LOOKS[look][2]:
        y = STEPS[name](y, *args)
    return _clamp(x + (y - x) * strength)


def apply_adjust(x: np.ndarray, adjust: dict[str, float]) -> np.ndarray:
    y = x
    for key in COLOUR_ADJUST:
        v = float(adjust.get(key, 0.0))
        if abs(v) < 1e-9:
            continue
        if key == "saturation":
            y = saturation(y, 1.0 + v)
        else:
            y = STEPS[key](y, v)
    return y


def colour(x: np.ndarray, look: str | None, strength: float, adjust: dict[str, float]) -> np.ndarray:
    """Adjustments first (the corrections), then the look."""
    y = apply_adjust(np.asarray(x, dtype=np.float64), adjust)
    return apply_look(y, look, strength) if look else y


def changes_colour(look: str | None, strength: float, adjust: dict[str, float]) -> bool:
    return bool(look and look in LOOKS and strength > 0) or any(abs(float(adjust.get(k, 0))) > 1e-9 for k in COLOUR_ADJUST)


def lut_grid(size: int = LUT_SIZE) -> np.ndarray:
    """Every grid colour, red changing fastest (the .cube order)."""
    v = np.linspace(0.0, 1.0, size)
    b, g, r = np.meshgrid(v, v, v, indexing="ij")
    return np.stack([r.ravel(), g.ravel(), b.ravel()], axis=-1)


def cube(look: str | None, strength: float, adjust: dict[str, float], size: int = LUT_SIZE) -> str:
    """The .cube file for lut3d."""
    out = colour(lut_grid(size), look, strength, adjust)
    lines = [f"# ClipMaker look {look or 'none'} at {strength:.2f}", f"LUT_3D_SIZE {size}"]
    lines += [f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in out]
    return "\n".join(lines) + "\n"


# --- detail steps --------------------------------------------------------------------------------------


def sharpen_weight(sharpness: float) -> int:
    """The sharpen kernel's side weight, in eighths: centre 8 + 4n, sides -n (convolution, divided by 8)."""
    return int(math.floor(max(0.0, min(1.0, sharpness)) * 8 + 0.5))


def blur_sigma(blur: float, width: int) -> float:
    """Blur in pixels of the export frame: up to 2% of its width."""
    return max(0.0, min(1.0, blur)) * 0.02 * width


def vignette_angle(vignette: float) -> float:
    """ffmpeg's vignette darkens by cos(angle * d)^4, d being the distance from the middle over the distance to a
    corner. Full strength leaves about a tenth of the light in the corners."""
    return max(0.0, min(1.0, vignette)) * 1.0


GRAIN_FRAMES = 4  # the grain repeats every 4 frames
GRAIN_SCALE = 3   # one grain is 3 by 3 pixels of the export


def grain_size(width: int, height: int) -> tuple[int, int]:
    return (width + GRAIN_SCALE - 1) // GRAIN_SCALE, (height + GRAIN_SCALE - 1) // GRAIN_SCALE


def _hash(x: np.ndarray) -> np.ndarray:
    """A 32-bit integer mix (xor-shift and multiply), the same in grade.ts."""
    x = x.astype(np.uint32)
    x ^= x >> np.uint32(16)
    x = x * np.uint32(0x7FEB352D)
    x ^= x >> np.uint32(15)
    x = x * np.uint32(0x846CA68B)
    x ^= x >> np.uint32(16)
    return x


def grain_noise(w: int, h: int, frame: int) -> np.ndarray:
    """Unit grain for one of the frames, -1 to 1 (two uniform numbers added: more small values than large)."""
    i = np.arange(w * h, dtype=np.uint64) + np.uint64(frame * w * h)
    a = _hash((i * np.uint64(2)) & np.uint64(0xFFFFFFFF)).astype(np.float64) / 4294967296.0
    b = _hash((i * np.uint64(2) + np.uint64(1)) & np.uint64(0xFFFFFFFF)).astype(np.float64) / 4294967296.0
    return (a + b - 1.0).reshape(h, w)


def grain_levels(noise: np.ndarray, grain: float) -> np.ndarray:
    """8-bit grain to merge (blend grainmerge: picture + level - 128): up to 32 levels either way."""
    amp = max(0.0, min(1.0, grain)) * 0.25
    return np.clip(np.floor(128.0 + amp * noise * 128.0 + 0.5), 0, 255).astype(np.uint8)


# --- export --------------------------------------------------------------------------------------------


def has_grain(adjust: dict[str, float]) -> bool:
    return float(adjust.get("grain", 0)) > 1e-9


def changes_anything(look: str | None, strength: float, adjust: dict[str, float]) -> bool:
    return changes_colour(look, strength, adjust) or any(float(adjust.get(k, 0)) > 1e-9 for k in DETAIL_ADJUST)


def grain_files(adjust: dict[str, float], width: int, height: int, tag: str, files: dict) -> str:
    """Write the grain frames (8-bit grey PNG, one grain per GRAIN_SCALE pixels); returns the image2 pattern."""
    import cv2

    gw, gh = grain_size(width, height)
    for f in range(GRAIN_FRAMES):
        ok, png = cv2.imencode(".png", grain_levels(grain_noise(gw, gh, f), float(adjust["grain"])))
        if not ok:
            raise RuntimeError("couldn't make the grain")
        files[f"grain{tag}_{f}.png"] = png.tobytes()
    return f"grain{tag}_%d.png"


def export_chain(look: str | None, strength: float, adjust: dict[str, float], width: int, height: int, tag: str,
                 inp: str, out: str, files: dict, grain_input: str | None) -> list[str]:
    """Filter chains taking `inp` (planar RGB) to `out` (planar RGB): table, sharpen, blur, vignette, grain."""
    steps: list[str] = []
    if changes_colour(look, strength, adjust):
        files[f"look{tag}.cube"] = cube(look, strength, adjust)
        steps.append(f"lut3d=file=look{tag}.cube:interp=trilinear")
    n = sharpen_weight(float(adjust.get("sharpness", 0)))
    if n:
        m = f"0 -{n} 0 -{n} {8 + 4 * n} -{n} 0 -{n} 0"
        steps.append("convolution=" + ":".join(f"{p}m='{m}':{p}rdiv=0.125" for p in range(3)))
    sigma = blur_sigma(float(adjust.get("blur", 0)), width)
    if sigma > 0:
        steps.append(f"gblur=sigma={sigma:.4g}:steps=3")
    angle = vignette_angle(float(adjust.get("vignette", 0)))
    if angle > 0:
        steps.append(f"format=rgb24,vignette=angle={angle:.6g}:dither=0,format=gbrp")
    body = ",".join(steps) or "null"
    if grain_input is None:
        return [f"{inp}{body}{out}"]
    return [f"{inp}{body}[gr{tag}]",
            f"{grain_input}format=gray,scale={width}:{height}:flags=neighbor,format=gbrp[gn{tag}]",
            f"[gr{tag}][gn{tag}]blend=all_mode=grainmerge:shortest=1{out}"]
