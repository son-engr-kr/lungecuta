"""What `retime` flow makes of bright saturated lights, and why it is given frames whose dark side is
folded (`flow.Fold`): on a made picture, not footage, since its real frame in between is known.

A soft dark ground moves 4 pixels between two frames, and five lights, each of one S-Gamut3.Cine
primary with the other two at black, move 12. In S-Log3 codes the lights are at 0.60, 0.75 and 0.94,
where 1.0 is the most the curve holds. The frames go through the input transform into the working
space, as a clip's do; `codes` are the least and the most there.

`nearness` is the PSNR in dB against the real frame half way, on the display's codes, near the lights
(the sixth of the picture to every side of each), and `torn` the pixels there off by more than a tenth
of the display's range. `as they are` gives macOS the working space's codes, `folded` is how lungecuta
gives them, and `blend` mixes the two frames in linear light.

Usage: uv run python bench/flow_lights.py [WIDTH HEIGHT]
"""
import json
import platform
import sys

import numpy as np
from scipy.ndimage import gaussian_filter

from lungecuta import color, flow
from lungecuta.project import DEFAULT_COLOR as COLOR

SIZE = tuple(int(value) for value in sys.argv[1:3]) if len(sys.argv) > 2 else (1920, 1080)
LEVELS, BLACK = (0.60, 0.75, 0.94), 95 / 1023  # S-Log3 puts black at code 95 of 1023 (Sony's technical summary)
LIGHTS = ((0.20, 0.25, 2), (0.70, 0.20, 0), (0.45, 0.50, 2), (0.25, 0.75, 1), (0.75, 0.72, 0))  # x, y, primary

into = color.input_processor(COLOR, "S-Log3 S-Gamut3.Cine")
view = color.view_processor(COLOR.config, COLOR.working, COLOR.display, COLOR.view)
light = color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear)
back = color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working)


class AsTheyAre:
    """In the place of `flow.Fold`: nothing folded."""

    def __call__(self, codes: np.ndarray) -> np.ndarray:
        return codes

    undo = __call__


def through(processor, frame: np.ndarray) -> np.ndarray:
    frame = np.ascontiguousarray(frame, np.float32).copy()
    color.apply(processor, frame)
    return frame


def picture(level: float, moved: float) -> np.ndarray:
    """The picture `moved` of the way from the first frame to the second, in the working space."""
    width, height = SIZE
    grain = np.random.default_rng(3)
    soft = np.stack([gaussian_filter(grain.random((height, width + 5)), 5) for _ in range(3)], -1)
    soft = (soft - soft.min()) / np.ptp(soft)
    at = round(4 * moved)
    codes = soft[:, at:at + width] * 0.15 + 0.15
    y, x = np.mgrid[0:height, 0:width]
    for across, down, primary in LIGHTS:
        away = np.hypot((x - across * width - 12 * moved) / (0.05 * width), (y - down * height) / (0.02 * height))
        lit = np.clip(1.5 - away, 0, 1)[..., None]
        colour = np.full(3, BLACK)
        colour[primary] = level
        codes = codes * (1 - lit) + colour * lit
    return through(into, codes)


width, height = SIZE
y, x = np.mgrid[0:height, 0:width]
around = np.any([(np.abs(x - across * width) < width / 6) & (np.abs(y - down * height) < height / 6)
                 for across, down, _ in LIGHTS], axis=0)
results = []
for level in LEVELS:
    before, real, after = (picture(level, moved) for moved in (0, 0.5, 1))
    made = {"as they are": next(flow.between(before, after, [0.5], AsTheyAre())),
            "folded": next(flow.between(before, after, [0.5], flow.Fold(light, back))),
            "blend": through(back, (through(light, before) + through(light, after)) / 2)}
    shown = np.clip(through(view, real), 0, 1)
    off = {way: (np.clip(through(view, frame), 0, 1) - shown)[around] for way, frame in made.items()}
    results.append({"lights at": level, "codes": [round(float(before.min()), 2), round(float(before.max()), 2)],
                    "nearness": {way: round(float(-10 * np.log10(np.mean(one ** 2))), 2) for way, one in off.items()},
                    "torn": {way: int((np.abs(one).max(-1) > 0.1).sum()) for way, one in off.items()}})
print(json.dumps({"size": list(SIZE), "macos": platform.mac_ver()[0], "lights": results}, indent=1))
