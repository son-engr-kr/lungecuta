"""How long a matte takes, whether each comes out the same twice, and how steady it is from one
frame to the next: `person` and `subject` (src/lungecuta/mattes.py) on frames in a row of a
video. `steps` is the mean change of the matte from a frame to the next over the whole frame,
the subject's own movement included. The PNG shows the first, middle and last frame with each
matte in red, to be looked at: no figure here says whether a matte is right.

Usage: uv run python bench/mattes_check.py VIDEO OUT_DIR NAME@SECONDS...
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

from lungecuta import mattes
from lungecuta.geometry import fitted_size
from lungecuta.images import png8, quantize
from lungecuta.study import Video

FRAMES, LONG_SIDE = 48, 1280

out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
results = []
for name, seconds in (place.split("@") for place in sys.argv[3:]):
    video, frames = Video(Path(sys.argv[1])), []
    video.container.seek(int(float(seconds) / video.stream.time_base), stream=video.stream, backward=True)
    for frame in video.container.decode(video.stream):
        if frame.time >= float(seconds) - 1e-6:
            size = fitted_size((frame.width, frame.height), (LONG_SIDE, LONG_SIDE))
            frames.append(np.ascontiguousarray(video._rgb(frame, size)).astype(np.float32) / 255)
        if len(frames) == FRAMES:
            break
    video.close()
    assert len(frames) == FRAMES, f"only {len(frames)} frames from {seconds} s"
    for shape in mattes.SHAPES:
        found, took, again = [], [], 0
        for frame in frames:
            began = time.perf_counter()
            found.append(mattes.find(shape, frame))
            took.append((time.perf_counter() - began) * 1000)
            again += not np.array_equal(mattes.find(shape, frame), found[-1])
        steps = [float(np.abs(a - b).mean()) for a, b in zip(found, found[1:])]
        results.append({"part": name, "matte": shape, "size": list(frames[0].shape[1::-1]), "first_ms": round(took[0]),
                        "ms": round(float(np.median(took[1:]))), "covers": [round(float(m.mean()), 3) for m in (found[0], found[-1])],
                        "steps": round(float(np.mean(steps)), 4), "largest_step": round(max(steps), 4), "differ_again": again})
        red = np.float32([0.9, 0.1, 0.1])
        looks = [frames[k] * (1 - 0.6 * found[k][..., None]) + 0.6 * found[k][..., None] * red for k in (0, FRAMES // 2, FRAMES - 1)]
        (out / f"{name}-{shape}.png").write_bytes(png8(quantize(np.concatenate(looks, axis=1))))
print(json.dumps(results, indent=1))
