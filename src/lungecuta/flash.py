"""`lungecuta flash FILE` (docs/design/09-agent-interface.md, Lint): WCAG 2.2's general flash
threshold checked on a rendered file, the frames a viewer is shown.

WCAG 2.2 (https://www.w3.org/TR/WCAG22/, "general flash and red flash thresholds", read
2026-10-13):
a general flash is "a pair of opposing changes in relative luminance of 10% or more of the
maximum relative luminance (1.0) where the relative luminance of the darker image is below
0.80", and content passes if there are "no more than three general flashes ... within any
one-second period", or if "the combined area of flashes occurring concurrently occupies no
more than ... 25% of any 10 degree visual field on the screen". A transition is the change
"between adjacent peaks and valleys in a plot of relative luminance ... against time. A
flash consists of two opposing transitions."

Read from the definition, not chosen: relative luminance is the display's own (WCAG uses
sRGB "unless it is known that another color space will be used"), here CIE Y of the
decoded R'G'B' through the display's EOTF as OCIO's config gives it, which for
`sRGB - Display` is WCAG's formula; a transition is at least 0.1, so a peak or a valley is
confirmed once the luminance has turned back by 0.1; more than three flashes is more than
six transitions.

Chosen where the definition gives no number for a video frame (*proposed*):
- the frame is the screen, filling its height, so the 10 degree field (WCAG's Note 1: a
  341 x 256 rectangle of a 1024 x 768 screen) is a rectangle of that shape a third of the
  frame's height. On a frame narrower than that it reaches past both sides, where nothing
  flashes, since the limit is an area of the field and not of the picture;
- luminance is averaged over cells a three-hundredth of the frame's height, a tenth of a
  degree of that field: WCAG excepts "a fine, balanced, pattern" whose squares are smaller
  than 0.1 degree, and averaging over cells that size is what removes one;
- flashes are concurrent when each cell's own more-than-six transitions fall in a
  one-second span that holds the frame.

Not checked: red flashes. WCAG 2.2's working definition takes "R/(R + G + B)" from
ISO 9241-391 without saying whether R, G and B are linear or encoded, or in which
primaries, and that standard is not read.
"""
from __future__ import annotations

import functools
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import PyOpenColorIO as ocio

from . import color
from .decode import frame_rgb, raw_frames
from .geometry import area_resize
from .media import Project
from .tools import run

CHANGE = 0.1  # "10% or more of the maximum relative luminance (1.0)"
DARKER_BELOW = 0.8  # "where the relative luminance of the darker image is below 0.80"
TRANSITIONS = 6  # "no more than three general flashes", two transitions each
AREA = 0.25  # "25% of any 10 degree visual field on the screen"
FIELD_ROWS = 100  # the field's height in cells: 10 degrees in cells of 0.1 degree
CELL_ROWS = 3 * FIELD_ROWS  # the field is a third of the frame's height (Note 1: 256 of 768)
FIELD_SHAPE = Fraction(341, 256)  # Note 1's rectangle, width over height
TAG_MATRIX = {"bt709": "bt709", "bt2020nc": "bt2020nc"}
TAG_RANGE = {"tv": "limited", "pc": "full"}


@functools.cache
def luminance_processor(config_name: str, display: str, view: str) -> ocio.CPUProcessor:
    """Display-encoded R'G'B' to CIE XYZ through the display's own EOTF (the inverse of the
    display colour space's transform from OCIO's display reference); Y is relative
    luminance, 1 at the display's white."""
    cfg = color.config(config_name)
    name = cfg.getDisplayViewColorSpaceName(display, view)
    name = display if name == "<USE_DISPLAY_NAME>" else name
    space = cfg.getColorSpace(name)
    assert space is not None, f"{name!r} is not a colour space of {config_name}"
    assert space.getReferenceSpaceType() == ocio.REFERENCE_SPACE_DISPLAY, f"{name!r} is not a display colour space"
    transform = space.getTransform(ocio.COLORSPACE_DIR_FROM_REFERENCE)
    assert transform is not None, f"{name!r} has no transform from the display reference"
    return cfg.getProcessor(transform, ocio.TRANSFORM_DIR_INVERSE).getDefaultCPUProcessor()


class Transitions:
    """Every cell's transitions, found as its luminance runs: a peak or a valley is
    confirmed once the luminance has come back from it by `CHANGE`, so every transition
    between two confirmed extremes is at least `CHANGE`. Each is kept as the frame it ends
    on, and only when its darker end is below `DARKER_BELOW`."""

    def __init__(self, count: int) -> None:
        self.direction = np.zeros(count, np.int8)  # 0 before the first extreme, 1 rising, -1 falling
        self.last = np.zeros(count, np.float32)  # the last confirmed extreme
        self.extreme = np.zeros(count, np.float32)  # the extreme of the run in progress
        self.at = np.zeros(count, np.int64)  # the frame it was reached on
        self.low = np.zeros(count, np.float32)  # before the first extreme: the lowest and highest
        self.high = np.zeros(count, np.float32)
        self.ends: list[tuple[np.ndarray, np.ndarray]] = []  # (cells, frames)

    def push(self, frame: int, value: np.ndarray) -> None:
        if frame == 0:
            self.low[:] = self.high[:] = value
            return
        start = self.direction == 0
        np.minimum(self.low, value, out=self.low, where=start)
        np.maximum(self.high, value, out=self.high, where=start)
        rises, falls = start & (value - self.low >= CHANGE), start & (self.high - value >= CHANGE)
        for begun, direction, origin in ((rises, 1, self.low), (falls & ~rises, -1, self.high)):
            self.direction[begun], self.last[begun] = direction, origin[begun]
            self.extreme[begun], self.at[begun] = value[begun], frame

        rising, falling = self.direction == 1, self.direction == -1
        further = (rising & (value > self.extreme)) | (falling & (value < self.extreme))
        self.extreme[further], self.at[further] = value[further], frame
        turned = (rising & (self.extreme - value >= CHANGE)) | (falling & (value - self.extreme >= CHANGE))
        self._end(turned)
        self.last[turned] = self.extreme[turned]
        self.direction[turned] *= -1
        self.extreme[turned], self.at[turned] = value[turned], frame

    def _end(self, cells: np.ndarray) -> None:
        darker = np.minimum(self.last, self.extreme)
        kept = cells & (darker < DARKER_BELOW)
        if kept.any():
            self.ends.append((np.flatnonzero(kept), self.at[kept].copy()))

    def finish(self) -> tuple[np.ndarray, np.ndarray]:
        """The run in progress at the end is a transition too; then every transition kept,
        as (cells, frames) sorted by cell and frame."""
        self._end(self.direction != 0)
        if not self.ends:
            return np.zeros(0, np.int64), np.zeros(0, np.int64)
        cells = np.concatenate([c for c, _ in self.ends])
        frames = np.concatenate([f for _, f in self.ends])
        order = np.lexsort((frames, cells))
        return cells[order], frames[order]


def flashing_spans(cells: np.ndarray, frames: np.ndarray, rate: Fraction) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(cells, first frames, last frames) wherever a cell has more than `TRANSITIONS`
    transitions inside one second: the first and the last of them less than a second apart."""
    n = TRANSITIONS
    if len(cells) <= n:
        empty = np.zeros(0, np.int64)
        return empty, empty, empty
    same = cells[n:] == cells[:-n]
    within = (frames[n:] - frames[:-n]) * rate.denominator < rate.numerator  # under a second
    hits = np.flatnonzero(same & within)
    return cells[hits], frames[hits], frames[hits + n]


class Flashes:
    """The rule over a picture's frames, given one at a time: `cells` makes a frame's luminance,
    `push` takes them in order, and `found` says where it fails. A rendered file goes through it
    (`flash`), and so do the frames `lungecuta review` draws."""

    def __init__(self, size: tuple[int, int], rate: Fraction, processor: ocio.CPUProcessor) -> None:
        width, height = size
        # up to a tenth of a degree a cell; pixels that large already stay as they are: no finer pattern exists
        self.grid = (max(1, round(width * CELL_ROWS / height)), CELL_ROWS) if height > CELL_ROWS else size
        rows = max(1, round(self.grid[1] * FIELD_ROWS / CELL_ROWS))
        self.field = (round(rows * FIELD_SHAPE), rows)
        self.size, self.rate, self.processor, self.count = size, rate, processor, 0
        self.tracker = Transitions(self.grid[0] * self.grid[1])

    def cells(self, rgb: np.ndarray, threads: int | None = None) -> np.ndarray:
        """A display-encoded frame's relative luminance, a cell each: of what a display can show, so
        codes outside nominal black and white are clipped. `rgb` is used up."""
        np.clip(rgb, 0, 1, out=rgb)
        color.apply(self.processor, rgb, threads)
        luminance = np.ascontiguousarray(rgb[..., 1:2])
        return (area_resize(luminance, self.grid) if self.grid != self.size else luminance).reshape(-1)

    def push(self, cells: np.ndarray) -> None:
        self.tracker.push(self.count, cells)
        self.count += 1

    def found(self) -> dict[str, Any]:
        """The stretches of frames that fail, each with the largest share of a field that flashes at
        once and where that field is, and how near the rest came."""
        cells, frames = self.tracker.finish()
        span_cells, firsts, lasts = flashing_spans(cells, frames, self.rate)
        cover = np.zeros(self.count + 1, np.int64)
        np.add.at(cover, firsts, 1)
        np.add.at(cover, lasts + 1, -1)
        failures, largest = [], 0.0
        for frame in np.flatnonzero(np.cumsum(cover)[:self.count] > 0):
            flashing = np.zeros(self.grid[0] * self.grid[1], bool)
            flashing[span_cells[(firsts <= frame) & (lasts >= frame)]] = True
            share, (column, row) = _largest_share(flashing.reshape(self.grid[1], self.grid[0]), self.field)
            largest = max(largest, share)
            if share <= AREA:
                continue
            centre = _centre(column, row, self.field, self.grid)
            if failures and frame == failures[-1]["to_frame"] + 1:
                failures[-1]["to_frame"] = int(frame)
                if share > failures[-1]["share"]:
                    failures[-1] |= {"share": round(share, 3), "field_centre": centre}
            else:
                failures.append({"from_frame": int(frame), "to_frame": int(frame), "share": round(share, 3), "field_centre": centre})
        return {"failures": failures, "transitions": int(len(frames)),
                "cells_flashing_somewhere": int(len(np.unique(span_cells))), "largest_share": round(largest, 3)}


def _largest_share(flashing: np.ndarray, field: tuple[int, int]) -> tuple[float, tuple[int, int]]:
    """The largest share of any field-sized rectangle the flashing cells cover, and where
    the top-left cell of what lies on the frame of it is (column, row)."""
    columns, rows = min(field[0], flashing.shape[1]), field[1]
    summed = np.zeros((flashing.shape[0] + 1, flashing.shape[1] + 1), np.int64)
    summed[1:, 1:] = flashing.cumsum(0).cumsum(1)
    boxes = summed[rows:, columns:] - summed[:-rows, columns:] - summed[rows:, :-columns] + summed[:-rows, :-columns]
    row, column = np.unravel_index(int(boxes.argmax()), boxes.shape)
    return float(boxes[row, column]) / (field[0] * field[1]), (int(column), int(row))


def probe(file: Path) -> dict[str, Any]:
    out = run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
               "stream=width,height,pix_fmt,r_frame_rate,nb_frames,color_space,color_range,chroma_location",
               "-of", "json", str(file)]).stdout
    return json.loads(out)["streams"][0]


def flash(file: Path, *, config_name: str, display: str, view: str, threads: int | None = None) -> dict[str, Any]:
    video = probe(file)
    width, height = int(video["width"]), int(video["height"])
    assert video.get("color_space") in TAG_MATRIX, f"{file.name}: matrix tag {video.get('color_space')!r} is not one lungecuta reads"
    assert video.get("color_range") in TAG_RANGE, f"{file.name}: range tag {video.get('color_range')!r} is not one lungecuta reads"
    assert str(video.get("nb_frames", "")).isdigit(), f"{file.name}: the container gives no frame count"
    count = int(video["nb_frames"])
    num, den = (int(x) for x in video["r_frame_rate"].split("/"))
    flashes = Flashes((width, height), Fraction(num, den), luminance_processor(config_name, display, view))
    location = video.get("chroma_location", "unspecified")
    for data in raw_frames(file, pix_fmt=video["pix_fmt"], size=(width, height), count=count):
        rgb = frame_rgb(data, (width, height), pix_fmt=video["pix_fmt"], chroma_location=location,
                        matrix=TAG_MATRIX[video["color_space"]], range_=TAG_RANGE[video["color_range"]])
        flashes.push(flashes.cells(rgb, threads))
    found = flashes.found()
    return {
        "file": file.name,
        "standard": "WCAG 2.2, general flash threshold (success criterion 2.3.1)",
        "ok": not found["failures"],
        "failures": found["failures"],
        "frames": count,
        "transitions": found["transitions"],
        "cells_flashing_somewhere": found["cells_flashing_somewhere"],
        "largest_share": found["largest_share"],
        "cells": list(flashes.grid),
        "field_cells": list(flashes.field),
        "display": display,
        "not_checked": ["red flashes: WCAG 2.2's working definition comes from ISO 9241-391, not read"],
    }


def in_the_comp(project: Project, manifest: dict[str, Any], failures: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """A render's failing stretches with where each is in the comp it was made from: the comp frame
    it begins and ends on, the beat, the layers on screen meanwhile. None when the comp is not the
    one the render was made from any more."""
    from .comp import load_comp, resolve
    from .files import content_hash
    from .look import stretch

    made_from = project.directory / "comps" / f"{manifest['comp']['id']}.json"
    if not made_from.is_file() or content_hash(made_from) != manifest["comp"]["hash"]:
        return None
    resolved, step = resolve(project, load_comp(project, manifest["comp"]["id"])), manifest.get("draft", {}).get("step", 1)
    return [one | {"in_comp": stretch(resolved, one["from_frame"] * step, min(one["to_frame"] * step, resolved.end - 1))}
            for one in failures]


def _centre(column: int, row: int, field: tuple[int, int], grid: tuple[int, int]) -> list[float]:
    """The middle of what lies on the frame of a field at a top-left cell, in fractions of the frame."""
    return [round((column + min(field[0], grid[0]) / 2) / grid[0], 3), round((row + field[1] / 2) / grid[1], 3)]
