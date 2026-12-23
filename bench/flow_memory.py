"""The memory `retime` flow takes (src/lungecuta/flow.py), as macOS's own `footprint` counts a process:

- `a session`: what one more of macOS's sessions adds once it has made a frame, in MB, beside what
  `flow.takes` says, at a few sizes: the middle one of three;
- `a long run`: the footprint after every two hundred pairs of source frames, eight callers at once, since
  every pair is given a session of its own: whether a long render leaves memory behind. Read a second
  after the last pair, when the sessions that ended are gone and the one started ahead is all there is.

Usage: uv run python bench/flow_memory.py [PAIRS]
"""
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from lungecuta import color, flow
from lungecuta.apple import pixel_buffer, pixels
from lungecuta.project import DEFAULT_COLOR as COLOR

PAIRS = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
SIZES = ((960, 540), (1920, 1080), (3840, 2160), (5312, 2988))
OPEN = 3

fold = flow.Fold(color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear),
                 color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working))


def footprint() -> float:
    """This process's memory in MB."""
    said = subprocess.run(["footprint", "-p", str(os.getpid()), "-f", "bytes"], capture_output=True, text=True, check=True).stdout
    return int(re.search(r"Footprint: (\d+) B", said)[1]) / 1e6


def picture(size: tuple[int, int], moved: int) -> np.ndarray:
    width, height = size
    ramp = np.linspace(0.1, 0.6, width, dtype=np.float32)[None, :, None].repeat(height, 0).repeat(3, 2)
    return np.roll(ramp, moved, 1) + np.random.default_rng(moved).normal(0, 0.003, ramp.shape).astype(np.float32)


def sessions(size: tuple[int, int]) -> dict:
    given, made = ([pixel_buffer(size, flow.look_up("Quartz", "kCVPixelFormatType_64RGBAHalf")[0]) for _ in range(count)]
                   for count in (2, 1))
    for buffer, moved in zip(given, (0, 5)):
        with pixels(buffer, np.float16, 4, write=True) as rows:
            rows[..., :3], rows[..., 3] = picture(size, moved), 1
    with pixels(made[0], np.float16, 4, write=True) as rows:
        rows[...] = 0
    before, took, kept = footprint(), [], []
    for _ in range(OPEN):
        kept.append(flow.Session(size))
        kept[-1].make(given, made, [0.5])
        now = footprint()
        took.append(now - before)
        before = now
    for session in kept:
        session.__exit__()
    time.sleep(1)
    return {"mb": round(statistics.median(took)), "said": round(flow.takes(size) / 1e6)}


def long_run(size: tuple[int, int], callers: int = 8) -> dict:
    frames = [picture(size, 5 * k) for k in range(6)]
    found = {}

    def one(k: int) -> None:
        for frame in flow.between(frames[k % 6], frames[(k + 1) % 6], [0.5], fold):
            assert np.isfinite(frame).all()

    with ThreadPoolExecutor(callers) as pool:
        for done in range(200, PAIRS + 1, 200):
            list(pool.map(one, range(200)))
            time.sleep(1)
            found[done] = round(footprint())
    return found


print(json.dumps({"macos": platform.mac_ver()[0], "a session": {f"{w}x{h}": sessions((w, h)) for w, h in SIZES},
                  "a long run, 960x540": long_run((960, 540)) if PAIRS else None}, indent=1))
