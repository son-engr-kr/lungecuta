"""Finding a video's shots (src/lungecuta/shots.py): the network's windows, what its answer
means, and reading its weights; and, fetched, the network itself on a made video."""
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from lungecuta import shots
from lungecuta.shots import Shot


def test_a_run_over_the_threshold_ends_a_shot():
    sure = np.zeros(20)
    sure[4] = 0.9  # a cut: frame 4 is its shot's last
    sure[10:13] = 0.8  # a transition three frames long
    assert shots.shots(sure) == [Shot(0, 5), Shot(5, 13), Shot(13, 20, blended=3)]
    assert shots.shots(sure, threshold=0.85) == [Shot(0, 5), Shot(5, 20)]
    sure[19] = 1.0  # the video ends there anyway
    assert shots.shots(sure)[-1] == Shot(13, 20, blended=3)
    assert shots.shots(np.zeros(3)) == [Shot(0, 3)]


@pytest.mark.parametrize("count", [1, 49, 50, 51, 100, 137])
def test_every_frame_is_answered_for_in_order(monkeypatch, count):
    """A network that answers with each frame's own number: 100 frames a window, and the 25 at
    each end of one are only looked at."""
    asked = []

    def answer(windows):
        asked.append(windows.shape)
        return windows[:, :, 0, 0, 0].astype(np.float32)

    monkeypatch.setattr(shots, "network", lambda: SimpleNamespace(ending=answer))
    frames = np.zeros((count, 27, 48, 3), np.uint8)
    frames[:, 0, 0, 0] = np.arange(count)
    assert shots.ending(frames).tolist() == list(range(count))
    assert set(asked) == {(1, 100, 27, 48, 3)} and len(asked) == -(-count // 50)
    with pytest.raises(AssertionError, match="48x27"):
        shots.ending(np.zeros((count, 48, 27, 3), np.uint8))


def varint(value):
    out = b""
    while value > 127:
        out, value = out + bytes([value & 127 | 128]), value >> 7
    return out + bytes([value])


def table_block(entries):
    """A LevelDB block: each key without what it shares with the one before it."""
    out, last = b"", b""
    for key, value in entries:
        shared = next((k for k, (a, b) in enumerate(zip(key, last)) if a != b), min(len(key), len(last)))
        out += varint(shared) + varint(len(key) - shared) + varint(len(value)) + key[shared:] + value
        last = key
    return out + struct.pack("<II", 0, 1)


def test_the_weights_are_read_from_a_checkpoint():
    values = {"fc1/bias": np.arange(3, dtype="<f4"), "fc1/kernel": np.arange(6, dtype="<f4").reshape(2, 3)}
    data, entries = b"", [(b"", b"\x08\x01")]
    for name, value in values.items():
        shape = b"".join(b"\x12" + varint(len(side)) + side for side in (b"\x08" + varint(n) for n in value.shape))
        entry = b"\x08\x01" + b"\x12" + varint(len(shape)) + shape + b"\x20" + varint(len(data)) + b"\x28" + varint(value.nbytes)
        entries.append((f"{name}/.ATTRIBUTES/VARIABLE_VALUE".encode(), entry))
        data += value.tobytes()
    held = table_block(entries)
    index = table_block([(b"z", varint(0) + varint(len(held)))])
    file = held + b"\0" * 5 + index + b"\0" * 5  # each block is followed by its type and checksum
    footer = varint(0) + varint(0) + varint(len(held) + 5) + varint(len(index))
    file += footer.ljust(40, b"\0") + struct.pack("<Q", 0xDB4775248B80FB57)
    read = shots._tensors(file, data)
    assert set(read) == set(values) and all(np.array_equal(read[name], value) for name, value in values.items())
    with pytest.raises(AssertionError, match="not a checkpoint's index"):
        shots._tensors(b"\0" * 64, b"")


@pytest.mark.network
def test_the_network_finds_the_cuts_of_a_made_video():
    """Three still scenes of coloured blocks: the authors' weights, fetched once, find both cuts."""
    rng = np.random.default_rng(5)
    scenes = [np.kron(rng.integers(0, 256, (3, 4, 3), np.uint8), np.ones((9, 12, 1), np.uint8)) for _ in range(3)]
    frames = np.concatenate([np.repeat(scene[None], count, 0) for scene, count in zip(scenes, (40, 55, 35))])
    assert shots.shots(shots.ending(frames)) == [Shot(0, 40), Shot(40, 95), Shot(95, 130)]
