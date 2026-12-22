"""Pixel buffers shared with macOS's own frameworks (VideoToolbox in `flow.py`, Vision in
`mattes.py` and `seeing.py`), reached from Python through PyObjC (MIT)."""
from __future__ import annotations

import functools
import importlib
import importlib.util
import platform
import threading
from contextlib import contextmanager
from collections.abc import Iterator
from typing import Any

import numpy as np

FRAMEWORKS = ("CoreMedia", "Quartz", "VideoToolbox", "Vision")  # PyObjC's packages in pyproject.toml
_LOOKING = threading.Lock()


def missing() -> list[str]:
    """The frameworks PyObjC is not installed for: an editable install follows a `git pull` in its
    code, and in its packages only when the install command is run again."""
    return [name for name in FRAMEWORKS if importlib.util.find_spec(name) is None]


def look_up(framework: str, *names: str) -> list[Any]:
    """The classes, functions and constants `names` of a framework, looked up one thread at
    a time: PyObjC finds a name when it is first asked for, and two threads asking for one
    at the same moment break it (a KeyError out of `objc/_lazyimport.py`, met with a
    render's workers all starting on their first matte)."""
    with _LOOKING:
        module = importlib.import_module(framework)
        return [getattr(module, name) for name in names]


@functools.cache
def owned(class_name: str, selector: str, *, error_at: int) -> None:
    """Say that what a method returns is the caller's to release, where PyObjC's description of it
    does not: Vision's header has it as `CF_RETURNS_RETAINED`, PyObjC 13.1 calls it borrowed, and
    every full-size mask stayed in memory (10.8 MB a call at 1920x1440). `error_at` is where its
    error comes out, counted from the receiver."""
    import objc

    with _LOOKING:
        objc.registerMetaDataForSelector(class_name.encode(), selector.encode(), {
            "retval": {"already_cfretained": True}, "arguments": {error_at: {"type_modifier": b"o"}}})


def macos() -> tuple[int, ...]:
    """The machine's macOS version, (15, 4) and so on."""
    assert platform.system() == "Darwin", "this needs macOS, whose own frameworks it runs on"
    return tuple(int(part) for part in platform.mac_ver()[0].split("."))


def needs(version: tuple[int, ...], what: str, instead: str) -> None:
    """Assert the machine's macOS has what `version` brought."""
    found = macos()
    assert found >= version, (
        f"{what} needs macOS {'.'.join(map(str, version))} or later, and this is {'.'.join(map(str, found))}; {instead}")


def pixel_buffer(size: tuple[int, int], pixel_format: int):
    """An empty buffer both the CPU and the GPU reach."""
    create, shared = look_up("Quartz", "CVPixelBufferCreate", "kCVPixelBufferIOSurfacePropertiesKey")
    width, height = size
    error, buffer = create(None, width, height, pixel_format, {shared: {}}, None)
    assert error == 0 and buffer is not None, f"no {width}x{height} pixel buffer: CoreVideo error {error}"
    return buffer


@contextmanager
def pixels(buffer, dtype, channels: int, *, write: bool = False) -> Iterator[np.ndarray]:
    """A pixel buffer's rows as a height x width x channels array, open while the context is."""
    lock, unlock, width_of, height_of, stride_of, address_of, read_only = look_up(
        "Quartz", "CVPixelBufferLockBaseAddress", "CVPixelBufferUnlockBaseAddress", "CVPixelBufferGetWidth",
        "CVPixelBufferGetHeight", "CVPixelBufferGetBytesPerRow", "CVPixelBufferGetBaseAddress",
        "kCVPixelBufferLock_ReadOnly")
    flags = 0 if write else read_only
    error = lock(buffer, flags)
    assert error == 0, f"a pixel buffer did not open: CoreVideo error {error}"
    try:
        width, height, stride = width_of(buffer), height_of(buffer), stride_of(buffer)
        rows = np.frombuffer(address_of(buffer).as_buffer(stride * height), np.uint8)
        used = width * channels * np.dtype(dtype).itemsize
        yield rows.reshape(height, stride)[:, :used].view(dtype).reshape(height, width, channels)
    finally:
        unlock(buffer, flags)


def bgra(codes: np.ndarray):
    """A display-encoded frame (HxWx3, 0 to 1) as the 8-bit buffer Vision reads."""
    height, width = codes.shape[:2]
    buffer = pixel_buffer((width, height), *look_up("Quartz", "kCVPixelFormatType_32BGRA"))
    with pixels(buffer, np.uint8, 4, write=True) as rows:
        rows[..., :3] = np.clip(codes[..., ::-1] * 255 + 0.5, 0, 255).astype(np.uint8)
        rows[..., 3] = 255
    return buffer
