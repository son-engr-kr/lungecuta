"""What is in a frame and how it looks, as numbers an agent can compare
(docs/design/11-craft.md, Seeing): where the faces, people and things are and where the eye
goes, by macOS's Vision framework; how light and how colourful the picture is, in
CIE L*a*b*; and how far it moved since the frame before.

Every function takes a frame as it is shown: display-encoded R'G'B' (HxWx3, 0 to 1). Places
are fractions of the frame, across from its left and down from its top.
"""
from __future__ import annotations

import functools
import math
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

import numpy as np

from .apple import bgra, look_up, needs, pixels
from .parallel import in_order

SMALL = 320  # the long side frames are measured at for light, colour and motion
# CIE 1976 L*a*b* (CIE 15; ISO/CIE 11664-4): the cube root's linear part below (6/29)^3
_LINEAR_BELOW = (6 / 29) ** 3
MOST_A_SECOND = 31  # frames closer together than one in this are not both measured (see `apart_enough`)
PRINT = 2  # the revision of Vision's feature print, 768 numbers of length 1 (macOS 14)
# A face this tall of the frame or more makes a close shot, and this or more a medium one: *proposed*
CLOSE, MEDIUM = 0.30, 0.12
# Under this height a phase correlation's peak does not say how the picture moved: Reddy and
# Chatterji (1996) take 0.03 as the least for one image found in another
SURE = 0.03


@dataclass(frozen=True)
class Box:
    """A part of the frame, in fractions of it: left, top, right, bottom."""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def at(self) -> tuple[float, float]:
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def area(self) -> float:
        return self.width * self.height

    def said(self) -> dict[str, Any]:
        x, y = self.at
        return {"at": [round(x, 4), round(y, 4)], "width": round(self.width, 4), "height": round(self.height, 4)}


@dataclass(frozen=True)
class Seen:
    """What Vision found in a frame, each kind largest first."""

    faces: list[Box]
    people: list[Box]
    things: list[Box]  # whatever stands out from its background, people included
    attention: Box | None  # what a viewer is likely to look at
    eye: tuple[float, float]  # the point that pulls the eye hardest
    pull: float  # how hard, 0 to 1

    def main(self) -> tuple[str, Box] | None:
        """The frame's subject: its largest face, else its largest person, else the largest
        thing that stands out, else where attention goes (*proposed*)."""
        for kind, boxes in (("face", self.faces), ("person", self.people), ("thing", self.things),
                            ("attention", [self.attention] if self.attention else [])):
            if boxes:
                return kind, boxes[0]
        return None


def _rectangle(observation) -> Box:
    """Vision counts from the bottom left; a box that runs past the frame is cut to it."""
    box = observation.boundingBox()
    x, y, w, h = box.origin.x, box.origin.y, box.size.width, box.size.height
    inside = lambda v: float(min(max(v, 0.0), 1.0))
    return Box(inside(x), inside(1 - y - h), inside(x + w), inside(1 - y))


def _largest_first(boxes: list[Box]) -> list[Box]:
    return sorted(boxes, key=lambda box: -box.area)


def _instances(observations) -> list[Box]:
    """The box of each thing in a foreground mask: a small map of labels, 0 its background."""
    if not observations:
        return []
    with pixels(observations[0].instanceMask(), np.uint8, 1) as rows:
        labels = rows[..., 0].copy()
    height, width = labels.shape
    boxes = []
    for label in range(1, int(labels.max()) + 1):
        ys, xs = np.nonzero(labels == label)
        if len(xs):
            boxes.append(Box(float(xs.min()) / width, float(ys.min()) / height,
                             float(xs.max() + 1) / width, float(ys.max() + 1) / height))
    return boxes


def look_at(codes: np.ndarray) -> Seen:
    """What is in a frame."""
    import objc

    needs((14, 0), "finding what is in a frame", "look at a still of it instead")
    handler_of, faces_of, people_of, things_of, attention_of = look_up(
        "Vision", "VNImageRequestHandler", "VNDetectFaceRectanglesRequest", "VNDetectHumanRectanglesRequest",
        "VNGenerateForegroundInstanceMaskRequest", "VNGenerateAttentionBasedSaliencyImageRequest")
    with objc.autorelease_pool():
        handler = handler_of.alloc().initWithCVPixelBuffer_options_(bgra(codes), {})
        faces, people, things, attention = requests = [
            kind.alloc().initWithCompletionHandler_(None) for kind in (faces_of, people_of, things_of, attention_of)]
        people.setUpperBodyOnly_(False)
        done, error = handler.performRequests_error_(requests, None)
        assert done, f"Vision could not look at the frame: {error}"
        drawn = attention.results()[0]
        with pixels(drawn.pixelBuffer(), np.float32, 1) as rows:
            heat = rows[..., 0].copy()
        looked = [_rectangle(found) for found in drawn.salientObjects() or []]
        y, x = np.unravel_index(int(heat.argmax()), heat.shape)
        return Seen(
            faces=_largest_first([_rectangle(found) for found in faces.results()]),
            people=_largest_first([_rectangle(found) for found in people.results()]),
            things=_largest_first(_instances(things.results())),
            attention=_largest_first(looked)[0] if looked else None,
            eye=((float(x) + 0.5) / heat.shape[1], (float(y) + 0.5) / heat.shape[0]),
            pull=float(heat.max()),
        )


def feature_print(codes: np.ndarray) -> np.ndarray:
    """A frame as the numbers Vision compares pictures by. The distance between two frames'
    (`np.linalg.norm` of the difference) is near 0 for one picture and grows as what they
    show and how it is framed differ."""
    import objc

    needs((14, 0), "comparing two frames", "look at stills of them instead")
    handler_of, print_of = look_up("Vision", "VNImageRequestHandler", "VNGenerateImageFeaturePrintRequest")
    with objc.autorelease_pool():
        handler = handler_of.alloc().initWithCVPixelBuffer_options_(bgra(codes), {})
        request = print_of.alloc().initWithCompletionHandler_(None)
        request.setRevision_(PRINT)
        done, error = handler.performRequests_error_([request], None)
        assert done, f"Vision could not describe the frame: {error}"
        return np.frombuffer(bytes(request.results()[0].data()), np.float32).copy()


def size_of(seen: Seen) -> str:
    """How close a shot is, by its largest face: close, medium, wide, or none without one."""
    if not seen.faces:
        return "none"
    height = seen.faces[0].height
    return "close" if height >= CLOSE else "medium" if height >= MEDIUM else "wide"


@functools.cache
def _white(processor) -> np.ndarray:
    white = np.ones((1, 1, 3), np.float32)
    processor.applyRGB(white)
    return white[0, 0]


def lab(codes: np.ndarray, processor) -> np.ndarray:
    """A frame in CIE L*a*b* against its display's own white: L* 0 to 100, a* green to red,
    b* blue to yellow. `processor` is `flash.luminance_processor`'s, display codes to XYZ."""
    xyz = np.ascontiguousarray(np.clip(codes, 0, 1), dtype=np.float32)
    processor.applyRGB(xyz)
    t = np.clip(xyz / _white(processor), 0, None)
    f = np.where(t > _LINEAR_BELOW, np.cbrt(t), t * np.float32((29 / 6) ** 2 / 3) + np.float32(4 / 29))
    x, y, z = f[..., 0], f[..., 1], f[..., 2]
    return np.stack([116 * y - 16, 500 * (x - y), 200 * (y - z)], axis=-1)


@functools.cache
def _hann(height: int, width: int) -> np.ndarray:
    return np.outer(np.hanning(height), np.hanning(width)).astype(np.float32)


def _between(centre: float, side: float) -> float:
    """Where a peak lies between two samples: Foroosh, Zerubia and Berthod (2002), the ratio
    of a phase correlation's peak and the larger of its neighbours."""
    return 0.0 if side <= 0 else side / (side + centre)


def moved(before: np.ndarray, after: np.ndarray) -> tuple[float, float, float]:
    """How the whole picture moved from one frame to the next, by phase correlation of their
    lightness under a Hann window: how far right and down, in fractions of the frame's width
    and height, and the peak's height, which is how sure that is (`SURE`). A subject that
    fills the frame can be what is followed instead of the background."""
    height, width = before.shape
    window = _hann(height, width)
    a, b = np.fft.rfft2((before - before.mean()) * window), np.fft.rfft2((after - after.mean()) * window)
    cross = b * np.conj(a)
    size = np.abs(cross)
    surface = np.fft.irfft2(cross / np.maximum(size, 1e-12), s=(height, width))
    row, column = np.unravel_index(int(surface.argmax()), surface.shape)
    peak = float(surface[row, column])
    out = []
    for place, length, along in ((column, width, lambda k: surface[row, k % width]),
                                 (row, height, lambda k: surface[k % height, column])):
        low, high = float(along(place - 1)), float(along(place + 1))
        part = _between(peak, high) if high >= low else -_between(peak, low)
        whole = int(place) - length if place > length // 2 else int(place)
        out.append((whole + part) / length)
    return out[0], out[1], peak


def aligned_change(before: np.ndarray, after: np.ndarray, shift: tuple[float, float]) -> float:
    """What changed in the picture beside its own movement: the mean difference of L* where
    the two overlap once `shift` (`moved`) is taken back, parts of a pixel included."""
    height, width = before.shape
    dx, dy = shift[0] * width, shift[1] * height
    if dx or dy:
        turn = np.exp(2j * np.pi * (np.fft.fftfreq(height)[:, None] * dy + np.fft.rfftfreq(width)[None] * dx))
        after = np.fft.irfft2(np.fft.rfft2(after) * turn, s=(height, width))
    left, right = (0, math.ceil(dx) + 1) if dx > 0 else (math.ceil(-dx) + 1, 0) if dx < 0 else (0, 0)
    top, bottom = (0, math.ceil(dy) + 1) if dy > 0 else (math.ceil(-dy) + 1, 0) if dy < 0 else (0, 0)
    rows, columns = slice(top, height - bottom), slice(left, width - right)
    return float(np.abs(after[rows, columns] - before[rows, columns]).mean())


def detail(lightness: np.ndarray) -> float:
    """How much fine detail a frame has, the variance of its Laplacian: comparable between
    frames of one shot, where it falls when the shot goes soft, and not between shots."""
    middle = lightness[1:-1, 1:-1]
    laplacian = (lightness[:-2, 1:-1] + lightness[2:, 1:-1] + lightness[1:-1, :-2] + lightness[1:-1, 2:] - 4 * middle)
    return float(laplacian.var())


def looks(picture: np.ndarray) -> dict[str, float]:
    """How a frame in L*a*b* looks as a whole: its mean lightness and the lightness of its
    darkest and lightest tenths, how colourful it is (mean chroma) and which way its colour
    leans (the mean a* and b*, green to red and blue to yellow)."""
    lightness = picture[..., 0]
    dark, bright = np.percentile(lightness, (10, 90))
    a, b = float(picture[..., 1].mean()), float(picture[..., 2].mean())
    return {"light": float(lightness.mean()), "dark": float(dark), "bright": float(bright),
            "chroma": float(np.hypot(picture[..., 1], picture[..., 2]).mean()), "red": a, "yellow": b}


def apart_enough(at: float, last: float | None) -> bool:
    """Whether a frame at `at` seconds is measured, `last` being the one measured before it.
    How much changes between two frames depends on how long lies between them, so a video at
    50 or 60 frames a second is measured at every second one, like one at 25 or 30."""
    return last is None or at - last >= 1 / MOST_A_SECOND


class Numbers(NamedTuple):
    """A run of frames as numbers, an entry a frame. What is about a pair of frames is the
    later one's, and the first frame's is nothing: no movement, no change."""

    at: np.ndarray  # seconds
    light: np.ndarray  # `looks`
    dark: np.ndarray
    bright: np.ndarray
    chroma: np.ndarray
    red: np.ndarray
    yellow: np.ndarray
    detail: np.ndarray
    right: np.ndarray  # how far the whole picture moved, in frame widths (0 where that is not `SURE`)
    down: np.ndarray  # in frame widths too, so that the two make one length
    sure: np.ndarray
    change: np.ndarray  # what changed beside that, in L*


def numbers(pictures: Iterable[tuple[float, np.ndarray]]) -> Numbers:
    """Measure frames, given in order as (seconds, L*a*b* picture)."""
    workers = os.cpu_count() or 1

    def one(at: float, picture: np.ndarray, before: np.ndarray | None) -> tuple[float, ...]:
        own = looks(picture)
        row = (at, own["light"], own["dark"], own["bright"], own["chroma"], own["red"], own["yellow"],
               detail(picture[..., 0]))
        if before is None:
            return (*row, 0.0, 0.0, 1.0, 0.0)
        right, down, sure = moved(before[..., 0], picture[..., 0])
        if sure < SURE:
            right = down = 0.0
        height, width = picture.shape[:2]
        return (*row, right, down * height / width, sure,
                aligned_change(before[..., 0], picture[..., 0], (right, down)))

    def pairs() -> Iterator[tuple]:
        before = None
        for at, picture in pictures:
            yield at, picture, before
            before = picture

    rows = list(in_order(one, pairs(), workers=workers, ahead=2 * workers))
    assert rows, "there is no frame to measure"
    return Numbers(*np.array(rows, np.float64).T)
