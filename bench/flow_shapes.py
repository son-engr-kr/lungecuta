"""What `retime` flow makes of frames of the sizes clips have: upright, odd, tiny and wide
(src/lungecuta/flow.py).

A made picture, not footage, since its real frame half way is known: fourteen soft spots on an even
ground, all going the same way, by a twenty-fifth of the frame's short side between the two frames and
4 pixels at least. `flow` and `blend`, a mix of the two in linear light, are the PSNR in dB against the
real frame, on the working space's codes.

Usage: uv run python bench/flow_shapes.py [WIDTHxHEIGHT ...]
"""
import json
import platform
import sys

import numpy as np

from lungecuta import color, flow
from lungecuta.project import DEFAULT_COLOR as COLOR

SIZES = ("1080x1920", "2160x3840", "1920x1080", "607x1080", "1081x607", "533x299", "333x1001", "256x144", "128x128", "96x54",
         "48x27", "32x32", "16x16", "4096x2160", "5312x2988")

light = color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear)
back = color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working)
fold = flow.Fold(light, back)


def picture(width: int, height: int, moved: float) -> np.ndarray:
    """The picture `moved` steps on, half of that down."""
    side = min(width, height)
    step = max(2.0, side / 50)
    chance = np.random.default_rng(3)
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    frame = np.full((height, width, 3), 0.3, np.float32)
    for _ in range(14):
        across, down, wide = chance.uniform(0, width), chance.uniform(0, height), chance.uniform(0.05, 0.16) * side
        colour = chance.uniform(-0.15, 0.35, 3).astype(np.float32)
        far = (x - across - moved * step) ** 2 + (y - down - moved * step / 2) ** 2
        frame += np.exp(-far / (2 * wide ** 2))[..., None] * colour
    return frame


def mixed(before: np.ndarray, after: np.ndarray) -> np.ndarray:
    lit = [frame.copy() for frame in (before, after)]
    for frame in lit:
        color.apply(light, frame)
    mean = (lit[0] + lit[1]) / 2
    color.apply(back, mean)
    return mean


def nearness(made: np.ndarray, real: np.ndarray) -> float:
    return round(float(-10 * np.log10(np.mean((made - real) ** 2))), 1)


found = []
for size in sys.argv[1:] or SIZES:
    width, height = map(int, size.split("x"))
    before, real, after = (picture(width, height, moved) for moved in (-1, 0, 1))
    made, = flow.between(before, after, [0.5], fold)
    assert made.shape == real.shape
    found.append({"size": size, "flow": nearness(made, real), "blend": nearness(mixed(before, after), real)})
print(json.dumps({"macos": platform.mac_ver()[0], "sizes": found}, indent=1))
