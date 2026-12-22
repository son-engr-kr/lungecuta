"""Frames between two source frames, made from the motion between them (06-editing.md,
Frames between frames): macOS's own frame-rate conversion, VideoToolbox's VTFrameRateConversion
(macOS 15.4 and later), for a layer whose `retime` is `flow`.

It takes and gives half floats of any range, so it runs on the working space's codes, log
by default, where a highlight does not outweigh everything else as it would in linear
light. A frame it makes depends on its two source frames and the moment between them only
(they are submitted as unrelated, not as a sequence), so a frame comes out alone as it does
in a render, but for a sample that macOS now and then rounds another way.

That holds because the two frames go in with their mean taken off, and it is put back after:
given frames as they are, macOS on a busy GPU now and then made one too light or too dark as a
whole, by the mean of the frames it had been given before less their own (`bench/flow_carry.py`),
which in a film is a flash of one frame. Two frames whose mean is 0 give it nothing to carry
over. How a frame repeats, and how close it comes to a real one, is measured in
`bench/flow_check.py`.
"""
from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator

import numpy as np

from .apple import look_up, needs, pixel_buffer, pixels
from .comp import Cut

MACOS = (15, 4)  # VTFrameRateConversion.h: API_AVAILABLE(macos(15.4))


class Session:
    """Frame-rate conversion at one size, one frame at a time, its buffers kept."""

    def __init__(self, size: tuple[int, int]):
        needs(MACOS, "retime flow", "retime blend mixes the two frames instead")
        config, processor, frame, best, half = look_up(
            "VideoToolbox", "VTFrameRateConversionConfiguration", "VTFrameProcessor", "VTFrameProcessorFrame",
            "VTFrameRateConversionConfigurationQualityPrioritizationQuality", "kCVPixelFormatType_64RGBAHalf")
        self.parameters, self.unrelated = look_up(
            "VideoToolbox", "VTFrameRateConversionParameters", "VTFrameRateConversionParametersSubmissionModeRandom")
        (time,) = look_up("CoreMedia", "CMTimeMake")
        assert config.isSupported(), "this machine has no frame-rate conversion; retime blend mixes the two frames instead"
        settings = config.alloc().initWithFrameWidth_frameHeight_usePrecomputedFlow_qualityPrioritization_revision_(
            *size, False, best, config.defaultRevision())
        assert settings is not None, f"macOS makes no frames between frames of {size[0]}x{size[1]}"
        self.processor = processor.alloc().init()
        started, error = self.processor.startSessionWithConfiguration_error_(settings, None)
        assert started, f"frame-rate conversion did not start: {error}"
        formats = settings.frameSupportedPixelFormats()
        assert half in formats, f"it takes no half floats, only {list(formats)}"
        self.buffers = [pixel_buffer(size, half) for _ in range(3)]
        self.frames = [frame.alloc().initWithBuffer_presentationTimeStamp_(buffer, time(at, 2))
                       for buffer, at in zip(self.buffers, (0, 2, 1))]
        self.lock = threading.Lock()

    def between(self, before: np.ndarray, after: np.ndarray, phase: float) -> np.ndarray:
        """The frame `phase` of the way from `before` to `after` (float32 HxWx3)."""
        assert 0 < phase < 1, f"a moment between two frames is between 0 and 1, not {phase}"
        mean = (before.mean((0, 1), dtype=np.float64) + after.mean((0, 1), dtype=np.float64)) / 2
        return self.made(before, after, phase, mean.astype(np.float32))

    def made(self, before: np.ndarray, after: np.ndarray, phase: float, less: np.ndarray) -> np.ndarray:
        """`between`, the two frames given to macOS with `less` (a value a channel) taken off."""
        import objc

        with self.lock, objc.autorelease_pool():
            for buffer, frame in zip(self.buffers, (before, after)):
                with pixels(buffer, np.float16, 4, write=True) as rows:
                    np.subtract(frame, less, out=rows[..., :3], casting="same_kind")
                    rows[..., 3] = 1
            parameters = self.parameters.alloc()
            parameters = parameters.initWithSourceFrame_nextFrame_opticalFlow_interpolationPhase_submissionMode_destinationFrames_(
                self.frames[0], self.frames[1], None, [phase], self.unrelated, [self.frames[2]])
            assert parameters is not None, "frame-rate conversion refused its frames"
            made, error = self.processor.processWithParameters_error_(parameters, None)
            assert made, f"frame-rate conversion failed: {error}"
            with pixels(self.buffers[2], np.float16, 4) as rows:
                return rows[..., :3].astype(np.float32) + less


_SESSIONS: dict[tuple[int, int], Session] = {}
_OPENING = threading.Lock()


def between(before: np.ndarray, after: np.ndarray, phase: float) -> np.ndarray:
    """The frame `phase` of the way from `before` to `after`, both working-space float32 HxWx3."""
    size = (before.shape[1], before.shape[0])
    with _OPENING:
        if size not in _SESSIONS:
            _SESSIONS[size] = Session(size)
    return _SESSIONS[size].between(before, after, phase)


def tweened(cut: Cut, index: int, sources: Iterable[np.ndarray]) -> Iterator[tuple[np.ndarray, float]]:
    """The pictures comp frame `index` averages with their weights, in order, from its source
    frames in the order `cut.samples` names them: a source frame where a moment lands on
    one, and one made between two elsewhere. Two source frames are held at a time."""
    named = zip((source for source, _ in cut.samples(index)), sources, strict=True)
    held: dict[int, np.ndarray] = {}
    for below, phase, weight in cut.tweens(index):
        for source in [source for source in held if source < below]:
            del held[source]
        while (below + 1 if phase else below) not in held:
            source, frame = next(named)
            if source >= below:
                held[source] = frame
        # a copy: the caller mixes in linear light in place, and this frame may be used again
        yield (between(held[below], held[below + 1], phase) if phase else held[below].copy()), weight
