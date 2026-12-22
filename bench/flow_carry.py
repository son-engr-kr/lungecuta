"""Whether a frame `retime` flow makes depends on anything but its two source frames and the moment
between them (src/lungecuta/flow.py), asked in several processes at once so that the GPU is busy.
Pictures from very dark to wider than the display, soft, noisy, flat and full of stars, are asked for
in random order, and each result is held against the first of its picture, made in a session of its own.

- `one session kept`: every pair in one session, made once: the way lungecuta first did it. `for good`
  counts, for each picture, the frames that were off and still were when made again at once (what the
  session was given before changed them) out of those asked for; `for once` the frames that were right
  the second time (macOS had taken another frame's mean), with the first few of them: how far the
  whole frame moved, and how far apart the means of the pair before and its own are.
- `lungecuta's`: `flow.between`, a session for each pair and a frame kept once it was made twice in a row
  alike. `made again` counts the pairs whose first two makings were not alike.

Off is by more than one ten-bit code of the working space, on codes as macOS gives them.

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
from lungecuta.apple import pixel_buffer, pixels

SIZE, PHASE = (256, 144), 0.4


class AsTheyAre:
    """In the place of `flow.Fold`: these pictures are codes as macOS is given them."""

    def __call__(self, codes: np.ndarray) -> np.ndarray:
        return codes

    undo = __call__


def pictures() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    width, height = SIZE
    grain = np.random.default_rng(3)
    soft = np.stack([gaussian_filter(grain.random((height, width + 60)), sigma) for sigma in (2, 4, 7)], -1)
    soft = ((soft - soft.min()) / np.ptp(soft)).astype(np.float32)
    levels = {"very dark": (0.0, 0.04), "dark": (0.05, 0.2), "middle": (0.3, 0.6), "bright": (0.5, 0.95), "wide": (-0.5, 1.1)}
    found = {name: tuple(np.ascontiguousarray(soft[:, at:at + width] * (high - low) + low) for at in (20, 24))
             for name, (low, high) in levels.items()}
    noise = grain.standard_normal((height, width, 3)).astype(np.float32)
    stars = (grain.random((height, width, 1)) < 0.003).repeat(3, 2).astype(np.float32) * 0.9
    for name, picture in {"noise": 0.5 + 0.3 * noise, "faint noise": 0.4 + 0.01 * noise, "stars": stars,
                          "flat": np.full_like(noise, 0.3), "black": np.zeros_like(noise)}.items():
        found[name] = picture, np.roll(picture, 2, 1)
    return found


def once(session: flow.Session, pair: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """The frame as the session makes it when asked once."""
    given, made = [pixel_buffer(SIZE, session.half) for _ in pair], [pixel_buffer(SIZE, session.half)]
    for buffer, frame in zip(given, pair):
        with pixels(buffer, np.float16, 4, write=True) as rows:
            rows[..., :3] = frame
            rows[..., 3] = 1
    session.make(given, made, [PHASE])
    with pixels(made[0], np.float16, 4) as rows:
        return rows[..., :3].astype(np.float32)


def soak(seed: int, seconds: float, kept: bool) -> dict:
    pairs = pictures()
    own = lambda pair: next(flow.between(*pair, [PHASE], AsTheyAre()))
    right = {name: own(pair) for name, pair in pairs.items()}
    off = lambda frame, name: not np.abs(frame - right[name]).max() * 1023 <= 1  # not a number is off too
    order, out = np.random.default_rng(seed), {"frames": 0, "off": 0}
    if kept:
        session, last = flow.Session(SIZE), None
        out |= {"for good": {name: [0, 0] for name in pairs}, "for once": []}
    else:
        unlike, was = [], flow.alike
        flow.alike = lambda one, other: was(one, other) or unlike.append(1)
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        name = list(pairs)[order.integers(len(pairs))]
        frame = once(session, pairs[name]) if kept else own(pairs[name])
        out["frames"] += 1
        if kept:
            out["for good"][name][1] += 1
        if off(frame, name):
            out["off"] += 1
            if kept and off(once(session, pairs[name]), name):
                out["for good"][name][0] += 1
            elif kept:
                moved, apart = np.median(frame - right[name]), np.mean(pairs[last]) - np.mean(pairs[name])
                out["for once"].append({"picture": name, "after": last, "moved": round(float(moved), 4), "means_apart": round(float(apart), 4)})
        last = name
    return out if kept else out | {"made again": len(unlike)}


if __name__ == "__main__":
    seconds, processes = float(sys.argv[1]) if len(sys.argv) > 1 else 20.0, int(sys.argv[2]) if len(sys.argv) > 2 else 4
    out = {}
    with ProcessPoolExecutor(processes, get_context("spawn")) as pool:
        for how, kept in (("one session kept", True), ("lungecuta's", False)):
            found = list(pool.map(soak, range(processes), [seconds] * processes, [kept] * processes))
            out[how] = {key: sum(one[key] for one in found) for key in found[0] if isinstance(found[0][key], int)}
            if kept:
                out[how]["for good"] = {name: "{} of {}".format(*(sum(one["for good"][name][k] for one in found) for k in (0, 1)))
                                        for name in pictures()}
                once_off = [one for each in found for one in each["for once"]]
                out[how] |= {"for once": len(once_off), "such as": once_off[:4]}
    print(json.dumps(out, indent=1))
