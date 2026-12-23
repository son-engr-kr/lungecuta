"""Frames between two source frames, made from the motion between them (06-editing.md,
Frames between frames): macOS's own frame-rate conversion, VideoToolbox's VTFrameRateConversion
(macOS 15.4 and later), for a layer whose `retime` is `flow`.

It takes and gives half floats, so it runs on the working space's codes, log by default, where a
highlight does not outweigh everything else as it would in linear light. Three things make what it
gives right, and the same whatever was made before it; each was measured (`bench/RESULTS.md`,
Frames made between two):

- **The dark side is folded** (`Fold`). Under black a log curve goes on as a straight line, so a
  bright saturated light, whose colour lies outside the working space, has codes of -3 and less in
  one channel. Given those, macOS tears the picture around the light to pieces. With the curve
  mirrored about black, so that a light is as far under as it would be over, it does not.
- **Frames are made in a session of their own.** What a session was given before changes what it
  makes of some pictures, however often they are asked for again, so a render's frame was not its
  still's.
- **A frame is kept once macOS has made it twice in a row alike.** On a busy GPU it now and then
  takes one frame's mean and contrast for another's: one in some thousands came out too light or too
  dark, over the whole picture, and right when it was made again.

A session starts in 50 ms while another of its size is open and in half a second or more when none
is, so the next one is always started ahead. The moments of one comp frame between the same two
source frames are made in one call, which takes little longer than making one.

A session at 3840x2160 takes 1.3 GB, and a comp frame waiting for one holds half as much in pictures.
So few sessions work at once, fewer where a machine has little memory, and few frames are made at
once, whatever the number of threads that ask (`ABREAST`, `MAKING`, `SHARE`): the others wait before
they have read a picture. Made by 15 threads at once, a ramp at that size filled the memory of a 24 GB
Mac and took twice as long.
"""
from __future__ import annotations

import itertools
import threading
from collections.abc import Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager

import numpy as np

from . import color
from .apple import look_up, needs, pixel_buffer, pixels
from .comp import Cut
from .parallel import MEMORY

MACOS = (15, 4)  # VTFrameRateConversion.h: API_AVAILABLE(macos(15.4))
ABREAST = 3  # sessions at work at once, fewer where they would take more than `SHARE`
MAKING = ABREAST + 1  # comp frames made at once: one more than there are sessions, its pictures ready for the next
# what the sessions take of the machine's memory at most, the one started ahead among them: a budget, not a measured figure
SHARE = MEMORY // 4
TOGETHER = 8  # the most moments made in one call, fewer where their buffers take more than:
BUFFER_BYTES = 256 << 20  # a memory budget, not a measured figure: four moments at 3840x2160
TRIES = 5  # how often a frame is made again before it is given up
EVERY_ROW = 8  # rows compared: what went wrong went wrong over the whole picture


class Fold:
    """The working space's curve mirrored about black: a code under it becomes as far under as the
    same light over black is over. Made from the processors to linear light and back, on greys, so
    that a channel is folded by itself; where the working space is linear it changes nothing."""

    def __init__(self, to_linear, back, threads: int | None = None):
        self.to_linear, self.back, self.threads = to_linear, back, threads
        none = np.zeros((1, 1, 3), np.float32)
        color.apply(back, none, threads)
        self.black = none[0, 0, 0]

    def _other_side(self, codes: np.ndarray) -> np.ndarray:
        """The codes of as much light on the other side of none."""
        greys = np.repeat(codes[:, None, None], 3, 2)
        color.apply(self.to_linear, greys, self.threads)
        np.negative(greys, out=greys)
        color.apply(self.back, greys, self.threads)
        return greys[:, 0, 0]

    def __call__(self, codes: np.ndarray) -> np.ndarray:
        under = codes < self.black
        if not under.any():
            return codes
        out = codes.copy()
        out[under] = 2 * self.black - self._other_side(codes[under])
        return out

    def undo(self, codes: np.ndarray) -> np.ndarray:
        under = codes < self.black
        if under.any():
            codes[under] = self._other_side(2 * self.black - codes[under])
        return codes


class Session:
    """Frame-rate conversion at one size (`with Session(size) as session`)."""

    def __init__(self, size: tuple[int, int]):
        import objc

        needs(MACOS, "retime flow", "retime blend mixes the two frames instead")
        config, processor, best, half = look_up(
            "VideoToolbox", "VTFrameRateConversionConfiguration", "VTFrameProcessor",
            "VTFrameRateConversionConfigurationQualityPrioritizationQuality", "kCVPixelFormatType_64RGBAHalf")
        assert config.isSupported(), "this machine has no frame-rate conversion; retime blend mixes the two frames instead"
        self.size, self.half = size, half
        with objc.autorelease_pool():
            settings = config.alloc().initWithFrameWidth_frameHeight_usePrecomputedFlow_qualityPrioritization_revision_(
                *size, False, best, config.defaultRevision())
            assert settings is not None, f"macOS makes no frames between frames of {size[0]}x{size[1]}"
            formats = settings.frameSupportedPixelFormats()
            assert half in formats, f"it takes no half floats, only {list(formats)}"
            self.processor = processor.alloc().init()
            started, error = self.processor.startSessionWithConfiguration_error_(settings, None)
            assert started, f"frame-rate conversion did not start: {error}"

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *_) -> None:
        self.processor.endSession()

    def between(self, before: np.ndarray, after: np.ndarray, phases: list[float]) -> Iterator[np.ndarray]:
        """The frames `phases` of the way from `before` to `after` (float32 HxWx3), one at a time."""
        import objc

        assert all(0 < phase < 1 for phase in phases), f"a moment between two frames is between 0 and 1, not {phases}"
        with objc.autorelease_pool():
            given, made = ([pixel_buffer(self.size, self.half) for _ in range(count)] for count in (2, len(phases)))
            for buffer, frame in zip(given, (before, after)):
                with pixels(buffer, np.float16, 4, write=True) as rows:
                    rows[..., :3] = frame
                    rows[..., 3] = 1
            last = self.make(given, made, phases)
            for _ in range(TRIES):
                again = self.make(given, made, phases)
                if alike(last, again):
                    break
                last = again
            else:
                raise AssertionError(f"macOS made the frames between two otherwise each of {TRIES + 1} times")
        for buffer in made:
            with pixels(buffer, np.float16, 4) as rows:
                frame = rows[..., :3].astype(np.float32)
            yield frame

    def make(self, given: list, made: list, phases: list[float]) -> np.ndarray:
        """Have macOS fill the buffers `made`, and return some rows of each."""
        parameters, frame, unrelated = look_up(
            "VideoToolbox", "VTFrameRateConversionParameters", "VTFrameProcessorFrame",
            "VTFrameRateConversionParametersSubmissionModeRandom")
        (time,) = look_up("CoreMedia", "CMTimeMake")
        first, *wanted, second = [frame.alloc().initWithBuffer_presentationTimeStamp_(buffer, time(at, 1))
                                  for at, buffer in enumerate((given[0], *made, given[1]))]
        asked = parameters.alloc().initWithSourceFrame_nextFrame_opticalFlow_interpolationPhase_submissionMode_destinationFrames_(
            first, second, None, phases, unrelated, wanted)
        assert asked is not None, "frame-rate conversion refused its frames"
        done, error = self.processor.processWithParameters_error_(asked, None)
        assert done, f"frame-rate conversion failed: {error}"
        some = []
        for buffer in made:
            with pixels(buffer, np.float16, 4) as rows:
                some.append(rows[::EVERY_ROW, :, :3].astype(np.float32))
        return np.stack(some)


def alike(one: np.ndarray, other: np.ndarray) -> bool:
    """Whether two makings of a frame are the same but for how half floats were rounded: within two steps
    of one at 1, or at the brightest where that is more. Up to one step was seen, and where macOS had
    taken another frame's mean, tens or hundreds. A frame that is not all numbers is like none."""
    if not (np.isfinite(one).all() and np.isfinite(other).all()):
        return False
    return bool(np.abs(one - other).max() <= 2 * np.spacing(np.float16(max(1, np.abs(one).max()))))


def takes(size: tuple[int, int]) -> int:
    """The bytes a session takes at one size (`bench/flow_memory.py`)."""
    return 320_000_000 + 115 * size[0] * size[1]


_FRAMES = threading.BoundedSemaphore(MAKING)
_ROOM = threading.Condition()
_AT_WORK: list[int] = []  # what each session at work takes, in bytes
_STARTING = ThreadPoolExecutor(ABREAST, thread_name_prefix="flow")
_NEXT: dict[tuple[int, int], Future[Session]] = {}  # by size, the session the next frames are made in
_TAKING = threading.Lock()


@contextmanager
def _session(size: tuple[int, int]) -> Iterator[Session]:
    """A session nothing was made in, ended after; the one for the next frames is started meanwhile.
    It waits for room: one is always let work, and more while they fit with the one started ahead."""
    own = takes(size)
    with _ROOM:
        _ROOM.wait_for(lambda: not _AT_WORK or (len(_AT_WORK) < ABREAST and sum(_AT_WORK) + 2 * own <= SHARE))
        _AT_WORK.append(own)
    try:
        with _TAKING:
            ready = _NEXT.pop(size, None) or _STARTING.submit(Session, size)
            _NEXT[size] = _STARTING.submit(Session, size)
        with ready.result() as session:
            yield session
    finally:
        with _ROOM:
            _AT_WORK.remove(own)
            _ROOM.notify_all()


def between(before: np.ndarray, after: np.ndarray, phases: list[float], fold: Fold) -> Iterator[np.ndarray]:
    """The frames `phases` of the way from `before` to `after`, both working-space float32 HxWx3,
    one at a time and in order."""
    size = (before.shape[1], before.shape[0])
    together = min(TOGETHER, max(1, BUFFER_BYTES // (size[0] * size[1] * 8)))
    before, after = fold(before), fold(after)
    with _session(size) as session:
        for some in itertools.batched(phases, together):
            for frame in session.between(before, after, list(some)):
                yield fold.undo(frame)


def tweened(cut: Cut, index: int, sources: Iterable[np.ndarray], fold: Fold) -> Iterator[tuple[np.ndarray, float]]:
    """The pictures comp frame `index` averages with their weights, in order, from its source
    frames in the order `cut.samples` names them: a source frame where a moment lands on
    one, and one made between two elsewhere. Two source frames are held at a time, and none is read
    before it is this comp frame's turn (`MAKING`)."""
    with _FRAMES:
        named = zip((source for source, _ in cut.samples(index)), sources, strict=True)
        held: dict[int, np.ndarray] = {}
        for below, moments in itertools.groupby(cut.tweens(index), key=lambda tween: tween[0]):
            moments = [(phase, weight) for _, phase, weight in moments]
            phases = [phase for phase, _ in moments if phase]
            for source in [source for source in held if source < below]:
                del held[source]
            while (below + 1 if phases else below) not in held:
                source, frame = next(named)
                if source >= below:
                    held[source] = frame
            with closing(between(held[below], held.get(below + 1), phases, fold)) as made:
                for phase, weight in moments:
                    # a copy: the caller mixes in linear light in place, and this frame may be used again
                    yield (next(made) if phase else held[below].copy()), weight
