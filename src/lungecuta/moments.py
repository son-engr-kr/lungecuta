"""`lungecuta moments KEY` (docs/design/11-craft.md, Moments): where in a clip things happen, so an
agent knows which frames to look at and which one to put on a beat.

Every frame of the clip's proxy is measured as it is shown, 320 pixels on its long side
(`seeing.py`): how the whole picture moved since the frame before, by phase correlation
(the camera, mostly), and what changed beside that (`change`, what moves in front of it,
in L*). From those:
- `action`: the frames where the most is moving, each the highest within half a second and
  standing out from what is usual for the clip, with the frame it has settled by; which of
  the two is the hit, the peak or the stop, is seen by looking;
- `calm`: the stretches where the least is moving, for a title, a hold or a breath;
- `camera`: the stretches where the camera moves, and which way;
- `jumps`: where the picture changes all at once, a cut inside the clip or a flash;
- `soft`: the stretches that lost most of the clip's fine detail, out of focus or blurred;
- `faces`: when a face is in the picture, where and how large, looked for every half second;
- `sound`: the loudest hits in the clip's own sound.

They are candidates found by measurement: which one means something is seen by looking, so
the frames named are laid out as a sheet too. What is found is kept in the cache under the
original's hash.
"""
from __future__ import annotations

import json
import os
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from . import color
from .decode import to_rgb
from .files import json_text, write_atomic
from .flash import luminance_processor
from .geometry import area_resize, fitted_size, oriented
from .images import png8, quantize
from .media import Project, footage_wav, load_record
from .music import read_wav
from .onsets import onsets
from .parallel import in_order
from .preview import ProxyReader
from .schema.media import ColorDecided
from .seeing import SMALL, Numbers, lab, look_at, numbers
from .sheet import COLUMNS, pages
from .ticks import parse_rate

CACHE = Path("cache") / "lungecuta" / "moments"
VERSION = 2  # of what is measured: what was kept under another is measured again
# All *proposed*, chosen by looking at what they found in film and camera footage:
MOST = 8  # the most of a kind that are named
APART = 0.5  # seconds: two peaks nearer than this are one moment
STANDS_OUT = 3.0  # an action's change over the clip's usual one, in median absolute deviations
SETTLED = 0.25  # of the way back down from its peak to the usual change
LEAST_OVER = 0.25  # and at least this much of L*, so that a still clip's noise is not one
QUIET = 0.35  # the share of the clip that counts as its calm part
AT_REST = 0.4  # and a change of this much of L* or less is calm anyway
DRIFT = 0.03  # frame widths a second: a camera slower than this is still
LEAST = 0.5  # seconds: a stretch shorter than this is not worth naming
SOFT = 0.35  # of the clip's median detail
FACES_EVERY = 0.5  # seconds
JUMP = 3.0  # a frame's change over its neighbours': PySceneDetect's adaptive threshold
JUMP_LEAST = 5.0  # and at least this much of L*, so that a still clip's grain is not a jump


class Pictures:
    """A clip's proxy, read in order as small pictures the way the clip is shown."""

    def __init__(self, project: Project, key: str):
        record = load_record(project, key)
        video, settings = record.probe.video, project.file.color
        assert video is not None and record.image is None, f"{key} is not footage"
        assert isinstance(record.color, ColorDecided), f"{key}: its colour space is undecided"
        assert record.proxy is not None, f"{key} has no proxy; lungecuta proxy {key} makes it"
        self.record, self.video = record, video
        self.rate = parse_rate(video.rate)
        self.reader = ProxyReader(project.directory / record.proxy.path, self.rate)
        self.into = color.input_processor(settings, record.color.space)
        self.view = color.view_processor(settings.config, settings.working, settings.display, settings.view)
        self.light = luminance_processor(settings.config, settings.display, settings.view)

    def shown(self, planes: np.ndarray, side: int | None = None) -> np.ndarray:
        """A decoded proxy frame through the clip's colour, upright, `side` pixels at most."""
        rgb = to_rgb(*planes, bits=10, matrix=self.record.color.matrix, range_=self.record.color.range)
        color.apply(self.into, rgb, 1)
        frame = oriented(rgb, self.video.rotation)
        size = (frame.shape[1], frame.shape[0])
        if side is not None and (small := fitted_size(size, (side, side))) != size:
            frame = area_resize(frame, small)
        color.apply(self.view, frame, 1)
        return frame

    def measured(self) -> Numbers:
        """Every frame's numbers."""
        workers = os.cpu_count() or 1

        def small(frame: int, planes: np.ndarray) -> tuple[float, np.ndarray]:
            return float(frame / self.rate), lab(self.shown(planes, SMALL), self.light)

        return numbers(in_order(small, ((k, self.reader.planes(k)) for k in range(self.video.frames)),
                                workers=workers, ahead=2 * workers))


def smoothed(values: np.ndarray, frames: int) -> np.ndarray:
    """The mean over `frames` around each value, fewer at the ends."""
    if frames <= 1 or len(values) < 2:
        return values
    kernel = np.ones(frames)
    return np.convolve(values, kernel, "same") / np.convolve(np.ones(len(values)), kernel, "same")


def runs(yes: np.ndarray, least: int) -> list[tuple[int, int]]:
    """The stretches where `yes` holds, as (first, last), of at least `least` entries."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], yes, [False]]).astype(np.int8)))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2]) if b - a >= least]


def jumps(change: np.ndarray) -> list[int]:
    """The frames whose picture is all at once another: the change into them at least `JUMP`
    times the mean of the two frames' either side, as PySceneDetect's adaptive detector has it."""
    out = []
    for k in range(1, len(change)):
        around = [change[n] for n in (k - 2, k - 1, k + 1, k + 2) if 1 <= n < len(change)]
        if around and change[k] >= JUMP_LEAST and change[k] >= JUMP * max(float(np.mean(around)), 1e-6):
            out.append(k)
    return out


def actions(change: np.ndarray, rate: float) -> list[dict[str, Any]]:
    """The frames where the most is moving, the strongest first."""
    usual = float(np.median(change[1:])) if len(change) > 1 else 0.0
    spread = float(np.median(np.abs(change[1:] - usual))) if len(change) > 1 else 0.0
    level = smoothed(change, 3)
    apart = max(1, round(APART * rate))
    found: list[dict[str, Any]] = []
    for k in np.argsort(-level, kind="stable"):
        k = int(k)
        over = (level[k] - usual) / max(spread, 1e-6)
        if over < STANDS_OUT or level[k] - usual < LEAST_OVER or len(found) == MOST:
            break
        if any(abs(k - other["frame"]) < apart for other in found):
            continue
        low = usual + SETTLED * (level[k] - usual)
        after = np.flatnonzero(level[k:] <= low)
        found.append({"frame": k, "change": float(level[k]), "over_usual": float(over),
                      "settles": k + int(after[0]) if len(after) else None})
    return found


def _way(right: float, down: float) -> str:
    """The way the camera goes when the picture goes (right, down): the other way."""
    if abs(right) >= abs(down):
        return "left" if right > 0 else "right"
    return "up" if down > 0 else "down"


def camera(frames: Numbers, rate: float) -> list[dict[str, Any]]:
    """The stretches where the picture as a whole moves one way, in order."""
    window = max(1, round(0.25 * rate))
    right, down = smoothed(frames.right, window) * rate, smoothed(frames.down, window) * rate
    speed = np.hypot(right, down)
    ways = np.array([_way(r, d) if s > DRIFT else "" for r, d, s in zip(right, down, speed)])
    out = []
    for way in ("left", "right", "up", "down"):
        for first, last in runs(ways == way, max(1, round(LEAST * rate))):
            out.append({"way": way, "from": first, "to": last,
                        "widths_a_second": float(speed[first:last + 1].mean()),
                        "fastest": first + int(speed[first:last + 1].argmax())})
    return sorted(out, key=lambda run: run["from"])


def hits(project: Project, record, rate: Fraction, frames: int) -> list[dict[str, Any]]:
    """The loudest onsets of the clip's own sound, the strongest first, on the frame each
    falls in: the level is the peak of the 50 ms after it, in dBFS."""
    if not record.probe.audio:
        return []
    signal, wav_rate = read_wav(footage_wav(project, record))
    level = np.abs(signal).max(axis=1)
    out = []
    for seconds in onsets(signal, wav_rate):
        first = round(seconds * wav_rate)
        peak = float(level[first:first + wav_rate // 20].max(initial=0.0))
        frame = int(Fraction(seconds) * rate)
        if peak > 0 and frame < frames:
            out.append({"frame": frame, "seconds": round(seconds, 3), "peak_dbfs": round(20 * float(np.log10(peak)), 1)})
    return sorted(out, key=lambda hit: -hit["peak_dbfs"])[:MOST]


def faces(pictures: Pictures) -> list[dict[str, Any]]:
    """The stretches with a face in the picture, by the largest face of a frame every half
    second: where it is and how tall, the middle one of the stretch's."""
    step = max(1, round(FACES_EVERY * float(pictures.rate)))
    seen = {}
    for frame in range(0, pictures.video.frames, step):
        found = look_at(pictures.shown(pictures.reader.planes(frame))).faces
        if found:
            seen[frame] = found[0]
    out = []
    looked = list(range(0, pictures.video.frames, step))
    for first, last in runs(np.array([frame in seen for frame in looked]), 1):
        boxes = [seen[looked[k]] for k in range(first, last + 1)]
        middle = sorted(boxes, key=lambda box: box.height)[len(boxes) // 2]
        out.append({"from": looked[first], "to": looked[last], "at": [round(v, 3) for v in middle.at],
                    "height": round(middle.height, 3)})
    return out


def _measured(project: Project, key: str) -> dict[str, Any]:
    pictures = Pictures(project, key)
    rate = float(pictures.rate)
    try:
        frames = pictures.measured()
        found_faces = faces(pictures)
    finally:
        pictures.reader.close()
    leaps = jumps(frames.change)
    change = frames.change.copy()
    change[leaps] = np.median(frames.change)  # a cut is not an action
    level = smoothed(change, max(1, round(0.25 * rate)))
    least = max(1, round(LEAST * rate))
    still = runs(level <= max(float(np.quantile(level, QUIET)), AT_REST), least)
    usual = float(np.median(frames.detail))
    round_ = lambda row, places: {k: round(v, places) if isinstance(v, float) else v for k, v in row.items()}
    return {
        "version": VERSION, "media": key, "frames": pictures.video.frames, "rate": pictures.video.rate,
        "action": [round_(row, 2) for row in actions(change, rate)],
        "calm": [{"from": a, "to": b} for a, b in sorted(still, key=lambda r: r[0] - r[1])[:MOST]],
        "camera": [round_(row, 3) for row in camera(frames, rate)],
        "jumps": leaps,
        "soft": [{"from": a, "to": b} for a, b in runs(smoothed(frames.detail, 3) < SOFT * usual, 2)],
        "faces": found_faces,
        "sound": hits(project, pictures.record, pictures.rate, pictures.video.frames),
        "light": {"usual": round(float(np.median(frames.light)), 1), "darkest": round(float(frames.light.min()), 1),
                  "lightest": round(float(frames.light.max()), 1)},
        "usual_change": round(float(np.median(change)), 2),
    }


def _named(found: dict[str, Any]) -> list[tuple[int, str]]:
    """The frames worth looking at, in order, each with what it was named for."""
    named: dict[int, list[str]] = {}
    for n, row in enumerate(found["action"], 1):
        named.setdefault(row["frame"], []).append(f"action {n}")
        if row["settles"] is not None:
            named.setdefault(row["settles"], []).append(f"action {n} settles")
    for row in found["calm"][:4]:
        named.setdefault((row["from"] + row["to"]) // 2, []).append("calm")
    for n, row in enumerate(found["sound"][:4], 1):
        named.setdefault(row["frame"], []).append(f"sound {n}")
    for frame in found["jumps"][:MOST]:
        named.setdefault(frame, []).append("jump")
    return [(frame, ", ".join(why)) for frame, why in sorted(named.items())]


def _said(found: dict[str, Any]) -> dict[str, Any]:
    """What was found with its frames written as an edit takes them, `f:N`."""
    places = {"frame", "settles", "from", "to", "fastest"}

    def write(value: Any, name: str = "") -> Any:
        if isinstance(value, dict):
            return {("at" if k == "frame" else k): write(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [write(v, "frame" if name == "jumps" else "") for v in value]
        return f"f:{value}" if name in places and value is not None else value

    kinds = ("action", "calm", "camera", "jumps", "soft", "faces", "sound")
    return {k: (write(v, k) if k in kinds else v) for k, v in found.items() if k != "version"}


def moments(project: Project, key: str, *, out: Path | None = None) -> dict[str, Any]:
    """What `lungecuta moments` prints: the moments of clip `key`, and their sheet."""
    record = load_record(project, key)
    kept = project.directory / CACHE / f"{key}.{record.hash.removeprefix('sha256:')[:16]}.json"
    found = json.loads(kept.read_text()) if kept.is_file() else None
    if found is None or found["version"] != VERSION:
        found = _measured(project, key)
        kept.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(kept, json_text(found))
    named = _named(found)
    result = _said(found) | {"seconds": round(found["frames"] / float(parse_rate(found["rate"])), 3)}
    if not named:
        return result | {"png": None}
    pictures = Pictures(project, key)
    try:
        tiles = [quantize(pictures.shown(pictures.reader.planes(frame), SMALL)) for frame, _ in named]
    finally:
        pictures.reader.close()
    labels = [f"f:{frame}  {float(frame / pictures.rate):.3f}s\n{why}" for frame, why in named]
    (sheet,) = pages(tiles, labels, columns=min(COLUMNS, len(tiles)), rows=len(tiles))
    out = out or project.directory / CACHE / f"{key}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, png8(sheet))
    return {"png": str(out)} | result
