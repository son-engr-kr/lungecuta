"""What motion blur of a layer's own movement costs (src/lungecuta/geometry.py, `place_mean`):
the mean of a layer placed at every pixel of its way, against placing it at each and adding.

For a layer of the comp's size going sideways, growing and turning by 400 pixels at its corners
over one shutter, at 960x540 and 1920x1080: the milliseconds of both on one frame, the best of two
runs, and the largest difference of the two in linear light. Only the sideways mean is made of all
400 placements; the rest are timed on 20 and counted up, their cost being the same for each. And
one turned placement against scipy's sampler, which it replaced.

Usage: uv run python bench/blur_cost.py
"""
import json
import math
import time

import numpy as np
from scipy.ndimage import map_coordinates

from lungecuta.geometry import _straight, place, place_mean

COUNT, SOME = 400, 20
rng = np.random.default_rng(0)


def best(run, times):
    took = []
    for _ in range(times):
        began = time.perf_counter()
        made = run()
        took.append(time.perf_counter() - began)
    return made, 1000 * min(took)


def one_by_one(frame, comp, samples):
    total = cover = 0
    for position, scale, opacity, anchor, rotation in samples:
        placed, alpha = place(frame, comp, position=position, anchor=anchor, scale=scale, rotation=rotation, mirror=True)
        total, cover = total + placed * np.float32(opacity), cover + alpha * np.float32(opacity)
    return total / np.float32(len(samples)), cover / np.float32(len(samples))


def by_scipy(frame, comp, turn):
    """One turned placement as it was made: the frame at its size, sampled by map_coordinates."""
    width, height = comp
    layers = np.concatenate(_straight(frame, comp, position=(0, 0), anchor=(0, 0), scale=(1, 1)), axis=2)
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
    dx, dy, angle = xs + 0.5 - width / 2, ys + 0.5 - height / 2, math.radians(turn)
    places = [-math.sin(angle) * dx + math.cos(angle) * dy + height / 2 - 0.5,
              math.cos(angle) * dx + math.sin(angle) * dy + width / 2 - 0.5]
    return np.stack([map_coordinates(layers[..., k], places, order=1, mode="grid-constant") for k in range(4)], axis=2)


out = {}
for comp in ((960, 540), (1920, 1080)):
    width, height = comp
    frame, half = rng.random((height, width, 3), np.float32), math.hypot(width, height) / 2
    moves = {"sideways": lambda u: ((0.5 + u * COUNT / width, 0.5), (1.0, 1.0), 1.0, (0.5, 0.5), 0.0),
             "growing": lambda u: ((0.5, 0.5), (1 + u * COUNT / half,) * 2, 1.0, (0.5, 0.5), 0.0),
             "turning": lambda u: ((0.5, 0.5), (1.0, 1.0), 1.0, (0.5, 0.5), 1 + math.degrees(u * COUNT / half))}
    rows = {}
    for name, move in moves.items():
        samples = [move((k + 0.5) / COUNT) for k in range(COUNT)]
        some = samples[::COUNT // SOME]
        (each, _), took = best(lambda: one_by_one(frame, comp, some), 2)
        (mean, _), whole = best(lambda: place_mean(frame, comp, some, mirror=True), 2)
        whole *= COUNT / SOME
        if name == "sideways":
            _, whole = best(lambda: place_mean(frame, comp, samples, mirror=True), 2)
        rows[name] = {"one_by_one_ms": round(took * COUNT / SOME), "place_mean_ms": round(whole),
                      "largest_difference": float(np.abs(each - mean).max())}
    turned, now = best(lambda: np.concatenate(place(frame, comp, position=(0.5, 0.5), anchor=(0.5, 0.5), scale=(1, 1),
                                                    rotation=8), axis=2), 5)
    before, was = best(lambda: by_scipy(frame, comp, 8), 5)
    rows["one_turn"] = {"scipy_ms": round(was), "torch_ms": round(now), "largest_difference": float(np.abs(turned - before).max())}
    out[f"{width}x{height}"] = rows
print(json.dumps({"placements": COUNT, **out}, indent=1))
