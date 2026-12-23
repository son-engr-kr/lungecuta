"""Where a finished video cuts, found in its picture: TransNet V2 (Soucek and Lokoc, 2020,
https://arxiv.org/abs/2008.04838), a small network that looks at 100 frames of 48x27 at a
time and says of each whether a shot ends there, cuts and gradual transitions alike.

The network and its weights are the authors' (https://github.com/soCzech/TransNetV2, MIT
License, below). The weights are pinned at a commit and fetched on first use, each file
checked by size and SHA-256. They are published as a TensorFlow checkpoint, which holds
numbers and no code: `_tensors` reads it as it is, and the network is written here for
PyTorch after the authors' own PyTorch version. That it gives what theirs gives is measured
(`bench/shots_check.py`, `bench/RESULTS.md`). It runs on the CPU, as the beat model does.
"""
# `Network` below follows the authors' own code, whose licence asks that it be kept with it:
#
# MIT License
#
# Copyright (c) 2020 Tomáš Souček
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
from __future__ import annotations

import functools
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .parallel import in_order
from .tools import CACHE, ModelFile, fetch_files, in_place

NAME = "TransNet V2"
COMMIT = "85cef72af9a916bdfd7cc94a670c9cdfbf12d1ed"
_PLACE = "inference/transnetv2-weights/variables"
INDEX = ModelFile("variables.index", 5526, "8b99e28b4ad11372d9a1ad9703298c2e370df14859da4245fdbe818e92dd403f",
                  f"https://github.com/soCzech/TransNetV2/raw/{COMMIT}/{_PLACE}/variables.index")
DATA = ModelFile("variables.data-00000-of-00001", 30516656,
                 "b8c9dc3eb807583e6215cabee9ca61737b3eb1bceff68418b43bf71459669367",
                 f"https://media.githubusercontent.com/media/soCzech/TransNetV2/{COMMIT}/{_PLACE}/"
                 "variables.data-00000-of-00001")  # kept by Git LFS, so served from its own host
FILES = (INDEX, DATA)

SIZE = (48, 27)  # what the network was trained on, as ffmpeg's scaler makes it
WINDOW, MARGIN = 100, 25  # frames looked at together, and at each end the ones looked at for the others' sake
THRESHOLD = 0.5  # the authors' own
_DILATIONS = (1, 2, 4, 8)
_AROUND = 101  # frames a frame is compared with
_EPSILON = 1e-3  # the batch norms'


def directory() -> Path:
    return CACHE / "transnetv2" / COMMIT[:12]


def ready() -> bool:
    return in_place(directory(), FILES)


def fetch(**kwargs) -> bool:
    """Download the files that are missing (30 MB). Returns whether it fetched anything."""
    return fetch_files(directory(), FILES, NAME, **kwargs)


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[at]
        at, value, shift = at + 1, value | (byte & 127) << shift, shift + 7
        if byte < 128:
            return value, at


def _block(data: bytes, offset: int, size: int) -> list[tuple[bytes, bytes]]:
    """The entries of a block of the index, a sorted table whose keys share their beginnings."""
    assert data[offset + size] == 0, "a compressed block, which the pinned index has none of"
    raw = data[offset:offset + size]
    end = len(raw) - 4 - 4 * struct.unpack("<I", raw[-4:])[0]
    at, key, entries = 0, b"", []
    while at < end:
        shared, at = _varint(raw, at)
        own, at = _varint(raw, at)
        length, at = _varint(raw, at)
        key = key[:shared] + raw[at:at + own]
        entries.append((key, raw[at + own:at + own + length]))
        at += own + length
    return entries


def _message(data: bytes) -> dict[int, list]:
    """A protocol buffer's fields by number."""
    at, fields = 0, {}
    while at < len(data):
        tag, at = _varint(data, at)
        if tag & 7 == 0:
            value, at = _varint(data, at)
        elif tag & 7 == 2:
            length, at = _varint(data, at)
            value, at = data[at:at + length], at + length
        else:
            assert tag & 7 == 5, f"a field of wire type {tag & 7}"
            value, at = data[at:at + 4], at + 4
        fields.setdefault(tag >> 3, []).append(value)
    return fields


def _tensors(index: bytes, data: bytes) -> dict[str, np.ndarray]:
    """The float tensors of a TensorFlow checkpoint by name (its table format is LevelDB's,
    its entries `BundleEntryProto`: 1 the type, 2 the shape, 4 the offset, 5 the size)."""
    assert struct.unpack("<Q", index[-8:])[0] == 0xDB4775248B80FB57, "not a checkpoint's index"
    footer = index[-48:]
    at = 0
    for _ in range(2):  # the metaindex's offset and size
        _, at = _varint(footer, at)
    offset, at = _varint(footer, at)
    size, _ = _varint(footer, at)
    out = {}
    for _, handle in _block(index, offset, size):
        begins, at = _varint(handle, 0)
        length, _ = _varint(handle, at)
        for key, value in _block(index, begins, length):
            entry = _message(value)
            if not key or entry.get(1) != [1]:  # the table's own header, or not a float tensor
                continue
            shape = [_message(side).get(1, [0])[0] for side in _message(entry[2][0]).get(2, [])]
            start = entry.get(4, [0])[0]
            out[key.decode().removesuffix("/.ATTRIBUTES/VARIABLE_VALUE")] = np.frombuffer(
                data[start:start + entry[5][0]], "<f4").reshape(shape)
    return out


class Network:
    """The network with the authors' weights, for inference."""

    def __init__(self) -> None:
        import torch

        fetch()
        self.torch = torch
        read = _tensors(*((directory() / file.name).read_bytes() for file in FILES))

        def tensor(name: str):
            value = read[name]
            # TensorFlow keeps a kernel's channels last, a dense layer's inputs first
            order = {5: (4, 3, 0, 1, 2), 2: (1, 0), 1: (0,)}[value.ndim]
            return torch.from_numpy(value.transpose(order).copy(order="C"))

        self.blocks = []
        for stack in range(3):
            for block in range(2):
                first, norm = 20 * stack + 10 * block, 60 + 4 * stack + 2 * block
                self.blocks.append({
                    "kernels": [(tensor(f"variables/{first + 2 * k}"), tensor(f"variables/{first + 2 * k + 1}"))
                                for k in range(len(_DILATIONS))],
                    "scale": tensor(f"variables/{first + 8}"), "offset": tensor(f"variables/{first + 9}"),
                    "mean": tensor(f"variables/{norm}"), "variance": tensor(f"variables/{norm + 1}")})
        self.projection = tensor("variables/78"), tensor("variables/79")
        self.similar = tensor("variables/80"), tensor("variables/81")
        self.histogram = tensor("variables/82"), tensor("variables/83")
        self.dense = tensor("fc1/kernel"), tensor("fc1/bias")
        self.ends = tensor("cls_layer1/kernel"), tensor("cls_layer1/bias")

    def _block(self, x, block: dict):
        """Four pairs of convolutions, over the picture and then over time at four spacings."""
        F = self.torch.nn.functional
        x = self.torch.cat([
            F.conv3d(F.conv3d(x, picture, padding=(0, 1, 1)), time, padding=(every, 0, 0), dilation=(every, 1, 1))
            for (picture, time), every in zip(block["kernels"], _DILATIONS)], dim=1)
        return F.batch_norm(x, block["mean"], block["variance"], block["scale"], block["offset"], eps=_EPSILON)

    def _around(self, features, weights):
        """How like each frame is the 101 around it (the cosine of their features)."""
        torch, F = self.torch, self.torch.nn.functional
        features = F.normalize(features, dim=2)
        half = _AROUND // 2
        alike = F.pad(features @ features.transpose(1, 2), (half, half))
        count = features.shape[1]
        columns = torch.arange(count)[:, None] + torch.arange(_AROUND)[None]
        return F.relu(F.linear(alike[:, torch.arange(count)[:, None], columns], *weights))

    def ending(self, frames: np.ndarray) -> np.ndarray:
        """For windows of frames (N x 100 x 27 x 48 x 3, uint8), how sure it is that a shot
        ends at each: N x 100."""
        torch, F = self.torch, self.torch.nn.functional
        with torch.inference_mode():
            pictures = torch.from_numpy(frames)
            x = pictures.permute(0, 4, 1, 2, 3).float() / 255
            means = []
            for stack in range(3):
                first = F.relu(self._block(x, self.blocks[2 * stack]))
                x = F.avg_pool3d(F.relu(self._block(first, self.blocks[2 * stack + 1])) + first, (1, 2, 2))
                means.append(x.mean(dim=(3, 4)))
            similar = self._around(F.linear(torch.cat(means, 1).transpose(1, 2), *self.projection), self.similar)
            # each frame's histogram of 512 colours, three bits a channel
            bins = ((pictures.int() >> 5) @ torch.tensor([64, 8, 1], dtype=torch.int32)).flatten(2).long()
            counts = torch.zeros(*bins.shape[:2], 512).scatter_add_(2, bins, torch.ones(bins.shape))
            coloured = self._around(counts, self.histogram)
            flat = x.permute(0, 2, 3, 4, 1).flatten(2)
            dense = F.relu(F.linear(torch.cat([coloured, similar, flat], 2), *self.dense))
            return torch.sigmoid(F.linear(dense, *self.ends))[..., 0].numpy()


@functools.cache
def network() -> Network:
    return Network()


def ending(frames: np.ndarray, *, workers: int = 3) -> np.ndarray:
    """How sure the network is that a shot ends at each frame (count x 27 x 48 x 3, uint8),
    by the authors' windows: 100 frames, the middle 50 kept, the first and last frame
    repeated past the ends."""
    count = len(frames)
    assert count and frames.shape[1:] == (SIZE[1], SIZE[0], 3) and frames.dtype == np.uint8, (
        f"frames of {SIZE[0]}x{SIZE[1]} in 8-bit RGB, not {frames.shape} {frames.dtype}")
    kept = WINDOW - 2 * MARGIN
    after = MARGIN + kept - (count % kept or kept)
    padded = np.concatenate([np.repeat(frames[:1], MARGIN, 0), frames, np.repeat(frames[-1:], after, 0)])
    windows = ((padded[None, k:k + WINDOW].copy(),) for k in range(0, len(padded) - WINDOW + 1, kept))
    found = in_order(network().ending, windows, workers=workers, ahead=workers)
    return np.concatenate([one[0, MARGIN:MARGIN + kept] for one in found])[:count]


@dataclass(frozen=True)
class Shot:
    """One shot of a video: its first frame, the frame after its last, and how many frames a
    gradual transition into it took (0 after a cut)."""

    first: int
    end: int
    blended: int = 0


def shots(sure: np.ndarray, threshold: float = THRESHOLD) -> list[Shot]:
    """The shots of a video from `ending`: a run of frames over the threshold ends a shot,
    its last frame when the run is one frame long, and a transition when it is longer, which
    is given to neither shot's look but counted to the one before."""
    over = np.concatenate([[False], sure > threshold, [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(over))
    out, first, blended = [], 0, 0
    for begins, ends in zip(edges[::2], edges[1::2]):
        begins, ends = int(begins), int(ends)
        if ends >= len(sure):  # the video ends here anyway
            break
        out.append(Shot(first, ends, blended))
        first, blended = ends, ends - begins if ends - begins > 1 else 0
    return [*out, Shot(first, len(sure), blended)]
