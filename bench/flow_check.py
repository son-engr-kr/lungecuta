"""How close a frame lungecuta makes between two others comes to the real one: every other
frame of a part of a video is left out and made from its two neighbours, by `flow` (macOS's
frame-rate conversion), by `blend` (a mix in linear light) and by holding the frame before,
as the three `retime` settings do, and each is compared with the frame left out (PSNR in dB
on the display's codes).

The frames go the way a clip imported as `display` goes: through the inverse output view into
the working space, where the frame is made, and back through the view. Every frame is made
twice: `again` counts the pairs whose two results differ, with the most samples that did and
the largest difference in ten-bit codes of the display.

Usage: uv run python bench/flow_check.py VIDEO NAME@SECONDS...
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

from lungecuta import color, flow
from lungecuta.geometry import fitted_size
from lungecuta.project import DEFAULT_COLOR as COLOR
from lungecuta.study import Video

FRAMES, LONG_SIDE = 25, 960

into = color.inverse_view_processor(COLOR.config, COLOR.working, COLOR.display, COLOR.view)
out = color.view_processor(COLOR.config, COLOR.working, COLOR.display, COLOR.view)
light = color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear)
back = color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working)
fold = flow.Fold(light, back)


def through(processor, frame: np.ndarray) -> np.ndarray:
    frame = np.ascontiguousarray(frame.copy())
    color.apply(processor, frame)
    return frame


def psnr(made: np.ndarray, real: np.ndarray) -> float:
    return float(10 * np.log10(1 / np.mean((np.clip(through(out, made), 0, 1) - real) ** 2)))


def frames(path: Path, seconds: float) -> list[np.ndarray]:
    """`FRAMES` frames in a row from a time, as display codes."""
    video = Video(path)
    video.container.seek(int(seconds / video.stream.time_base), stream=video.stream, backward=True)
    found = []
    for frame in video.container.decode(video.stream):
        if frame.time >= seconds - 1e-6:
            size = fitted_size((frame.width, frame.height), (LONG_SIDE, LONG_SIDE))
            found.append(video._rgb(frame, size).astype(np.float32) / 255)
        if len(found) == FRAMES:
            break
    video.close()
    assert len(found) == FRAMES, f"{path.name} has only {len(found)} frames from {seconds} s"
    return found


results = []
for name, seconds in (place.split("@") for place in sys.argv[2:]):
    real = frames(Path(sys.argv[1]), float(seconds))
    working = [through(into, frame) for frame in real]
    list(flow.between(working[0], working[1], [0.5], fold))  # the first session takes longer to start
    took, by, again = [], {"flow": [], "blend": [], "hold": []}, {"pairs": 0, "samples": 0, "codes": 0.0}
    for k in range(1, FRAMES - 1, 2):
        began = time.perf_counter()
        made, = flow.between(working[k - 1], working[k + 1], [0.5], fold)
        took.append(time.perf_counter() - began)
        second, = flow.between(working[k - 1], working[k + 1], [0.5], fold)
        if differing := int(np.count_nonzero(made != second)):
            apart = float(np.abs(through(out, made) - through(out, second)).max()) * 1023
            again = {"pairs": again["pairs"] + 1, "samples": max(again["samples"], differing), "codes": max(again["codes"], round(apart, 2))}
        mixed = through(back, (through(light, working[k - 1]) + through(light, working[k + 1])) / 2)
        for kind, picture in (("flow", made), ("blend", mixed), ("hold", working[k - 1])):
            by[kind].append(psnr(picture, real[k]))
    results.append({"part": name, "size": list(real[0].shape[1::-1]), "frames": len(took)}
                   | {f"{kind}_db": round(float(np.mean(found)), 2) for kind, found in by.items()}
                   | {"flow_best_on": sum(f > max(b, h) for f, b, h in zip(*by.values())),
                      "ms": round(float(np.median(took)) * 1000), "again": again})
print(json.dumps(results, indent=1))
