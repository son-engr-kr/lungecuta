"""How long `retime` flow takes (src/lungecuta/flow.py), at one size:

- `start`: a session's start, in ms, with none of its size open and with one, the best of 4;
- `call`: macOS's own part of making 1, 2, 4 and 8 moments of one pair, in ms, the best of 5;
- `a second`: comp frames of one moment and of 8 (a ramp whose footage blur averages 8), made for one
  caller, as the editor and a still are, and for many, as a render's workers are. `lungecuta's` is
  `flow.between`; `one session kept` is how it was first done: one session for every frame, each moment
  made by a call of its own, once.

Other work on the machine changes these numbers by a factor of ten: run it when there is none.

Usage: uv run python bench/flow_speed.py [WIDTH HEIGHT] [SECONDS A FIGURE]
"""
import json
import platform
import resource
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.ndimage import gaussian_filter

from lungecuta import color, flow
from lungecuta.apple import pixel_buffer, pixels
from lungecuta.project import DEFAULT_COLOR as COLOR

SIZE = tuple(int(value) for value in sys.argv[1:3]) if len(sys.argv) > 2 else (1920, 1080)
SECONDS = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
MANY = 15 if SIZE[0] * SIZE[1] < 4e6 else 8

fold = flow.Fold(color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear),
                 color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working))
width, height = SIZE
soft = gaussian_filter(np.random.default_rng(3).random((height // 2, width // 2 + 4, 3)), (5, 5, 0))
soft = ((soft - soft.min()) / np.ptp(soft)).astype(np.float32).repeat(2, 0).repeat(2, 1)
PAIR = tuple(np.ascontiguousarray(soft[:, at:at + width]) for at in (0, 8))
phases = lambda count: [(k + 0.5) / count for k in range(count)]


def timed(what) -> float:
    began = time.perf_counter()
    what()
    return (time.perf_counter() - began) * 1000


def start() -> float:
    began = time.perf_counter()
    with flow.Session(SIZE):
        return (time.perf_counter() - began) * 1000


def given(session: flow.Session) -> list:
    buffers = [pixel_buffer(SIZE, session.half) for _ in PAIR]
    for buffer, frame in zip(buffers, PAIR):
        with pixels(buffer, np.float16, 4, write=True) as rows:
            rows[..., :3] = frame
            rows[..., 3] = 1
    return buffers


def a_second(make, callers: int) -> float:
    make()
    done, until = [], time.monotonic() + SECONDS

    def call(_: int) -> None:
        while time.monotonic() < until:
            make()
            done.append(1)

    began = time.monotonic()
    with ThreadPoolExecutor(callers) as pool:
        list(pool.map(call, range(callers)))
    return round(len(done) / (time.monotonic() - began), 1)


found = {"size": list(SIZE), "macos": platform.mac_ver()[0], "start": {"none open": round(min(start() for _ in range(4)))}}
kept, lock = flow.Session(SIZE), threading.Lock()
found["start"]["one open"] = round(min(start() for _ in range(4)))
buffers, made = given(kept), [pixel_buffer(SIZE, kept.half) for _ in range(8)]
found["call"] = {count: round(min(timed(lambda: kept.make(buffers, made[:count], phases(count))) for _ in range(5))) for count in (1, 2, 4, 8)}


def once(count: int) -> None:
    for phase in phases(count):
        with lock:
            kept.make(given(kept), made[:1], [phase])
            with pixels(made[0], np.float16, 4) as rows:
                rows[..., :3].astype(np.float32)


def ours(count: int) -> None:
    for _ in flow.between(*PAIR, phases(count), fold):
        pass


found["a second"] = [{"moments": count, "callers": callers, "one session kept": a_second(lambda: once(count), callers),
                      "lungecuta's": a_second(lambda: ours(count), callers)} for count in (1, 8) for callers in (1, MANY)]
found["peak_mb"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2 ** 20
print(json.dumps(found, indent=1))
