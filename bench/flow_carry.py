"""Whether a frame `retime` flow makes holds anything of the frames macOS was given before it
(src/lungecuta/flow.py): four pairs of pictures, very dark to bright, asked for in random order,
each result against the first of its pair, in several processes at once so that the GPU is busy.

`as they are` gives macOS the working-space codes; `mean off` is how lungecuta gives them, with the
pair's mean taken off and put back after. For both: the calls, those off by more than half a
ten-bit code (of the working space), and for each of these how far the whole frame moved and the
mean of the pair before less its own, which is the same number when that is what was left over.

Usage: uv run python bench/flow_carry.py [SECONDS] [PROCESSES]
"""
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
from scipy.ndimage import gaussian_filter

from lungecuta import flow

SIZE, PHASE, LEVELS = (960, 540), 0.4, {"very dark": (0.0, 0.04), "dark": (0.05, 0.2), "middle": (0.3, 0.6), "bright": (0.5, 0.95)}


def soak(seed: int, seconds: float, mean_off: bool) -> tuple[int, list[dict]]:
    width, height = SIZE
    grain = np.random.default_rng(3)
    soft = np.stack([gaussian_filter(grain.random((height, width + 60)), sigma) for sigma in (2, 4, 7)], -1)
    soft = ((soft - soft.min()) / np.ptp(soft)).astype(np.float32)
    pairs = {name: tuple(np.ascontiguousarray(soft[:, at:at + width] * (high - low) + low) for at in (20, 24))
             for name, (low, high) in LEVELS.items()}
    session = flow.Session(SIZE)
    make = session.between if mean_off else lambda a, b, phase: session.made(a, b, phase, np.zeros(3, np.float32))
    right = {name: make(*pair, PHASE) for name, pair in pairs.items()}
    order, calls, wrong, last, until = np.random.default_rng(seed), 0, [], None, time.monotonic() + seconds
    while time.monotonic() < until:
        name = list(pairs)[order.integers(len(pairs))]
        off = make(*pairs[name], PHASE) - right[name]
        calls += 1
        if np.abs(off).max() * 1023 > 0.5:
            before = np.mean(pairs[last]) - np.mean(pairs[name]) if last else None
            wrong.append({"pair": name, "after": last, "moved": round(float(np.median(off)), 4), "means_apart": round(float(before), 4)})
        last = name
    return calls, wrong


if __name__ == "__main__":
    seconds, processes = float(sys.argv[1]) if len(sys.argv) > 1 else 25.0, int(sys.argv[2]) if len(sys.argv) > 2 else 5
    out = {}
    with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
        for how, mean_off in (("as they are", False), ("mean off", True)):
            found = list(pool.map(soak, range(processes), [seconds] * processes, [mean_off] * processes))
            out[how] = {"calls": sum(calls for calls, _ in found), "wrong": [one for _, wrong in found for one in wrong]}
    print(json.dumps(out, indent=1))
