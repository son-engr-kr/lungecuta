"""Mattes found in the picture (06-editing.md, Subject mattes): the people in a frame, or
whatever stands out from its background, by macOS's Vision framework, so a layer can be cut
to them (text behind a person, a treatment of the background alone) with no hand masking.

`person` is VNGeneratePersonSegmentationRequest at its accurate level (macOS 12), and
`subject` VNGenerateForegroundInstanceMaskRequest with every instance it finds (macOS 14).
Each frame is asked about on its own, on its display-encoded codes, so a frame's matte is
the same alone and in a render; how steady they are from frame to frame, and what they get
wrong, is in `bench/RESULTS.md` (Mattes).
"""
from __future__ import annotations

import numpy as np

from . import color, grade
from .apple import bgra, look_up, needs, owned, pixels
from .geometry import place
from .schema.comp import Matte

SHAPES = {"person": (12, 0), "subject": (14, 0)}  # the macOS that brought each


def shapes(project, layer) -> set[str]:
    """The mattes a layer asks for: its masks', and its grade's windows', looks included."""
    windows = [mask for node in grade.every_node(project, getattr(layer, "grade", [])) for mask in node.window]
    return {mask.shape for mask in [*layer.masks, *windows] if isinstance(mask, Matte)}


def find(shape: str, codes: np.ndarray) -> np.ndarray:
    """The matte of `shape` in a display-encoded frame (HxWx3, 0 to 1): HxW, 0 to 1."""
    import objc

    needs(SHAPES[shape], f"a {shape} matte", "draw a rectangle or ellipse mask instead")
    (ask,) = look_up("Vision", "VNImageRequestHandler")
    format_of, one_float = look_up("Quartz", "CVPixelBufferGetPixelFormatType", "kCVPixelFormatType_OneComponent32Float")
    height, width = codes.shape[:2]
    with objc.autorelease_pool():
        handler = ask.alloc().initWithCVPixelBuffer_options_(bgra(codes), {})
        if shape == "person":
            people, accurate = look_up("Vision", "VNGeneratePersonSegmentationRequest",
                                       "VNGeneratePersonSegmentationRequestQualityLevelAccurate")
            request = people.alloc().initWithCompletionHandler_(None)
            request.setQualityLevel_(accurate)
            request.setOutputPixelFormat_(one_float)
        else:
            (subjects,) = look_up("Vision", "VNGenerateForegroundInstanceMaskRequest")
            request = subjects.alloc().initWithCompletionHandler_(None)
        done, error = handler.performRequests_error_([request], None)
        assert done, f"Vision found no {shape} matte: {error}"
        found = request.results()
        if not found:  # nothing stands out: an empty matte
            return np.zeros((height, width), np.float32)
        if shape == "person":
            buffer = found[0].pixelBuffer()
        else:
            owned("VNInstanceMaskObservation", "generateScaledMaskForImageForInstances:fromRequestHandler:error:", error_at=4)
            buffer, error = found[0].generateScaledMaskForImageForInstances_fromRequestHandler_error_(
                found[0].allInstances(), handler, None)
            assert buffer is not None, f"Vision drew no {shape} matte: {error}"
        assert format_of(buffer) == one_float, f"a {shape} matte of pixel format {format_of(buffer)}"
        with pixels(buffer, np.float32, 1) as rows:
            matte = np.ascontiguousarray(rows).copy()
    if matte.shape[:2] != (height, width):  # a person's matte has a size of its own, stretched over the frame
        scale = (width / matte.shape[1], height / matte.shape[0])
        matte = place(matte, (width, height), position=(0, 0), anchor=(0, 0), scale=scale)[0]
    return np.clip(matte[..., 0], 0, 1)


def found(project, wanted: set[str], frame: np.ndarray, threads: int | None = None) -> dict[str, np.ndarray]:
    """The mattes `wanted` in a working-space frame as shown, seen through the project's
    output view, as a person sees it."""
    if not wanted:
        return {}
    settings = project.file.color
    codes = np.ascontiguousarray(frame.copy())
    color.apply(color.view_processor(settings.config, settings.working, settings.display, settings.view), codes, threads)
    return {shape: find(shape, codes) for shape in sorted(wanted)}
