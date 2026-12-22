"""lungecuta's port of TransNet V2 (src/lungecuta/shots.py), and how unlike the two sides of a
cut are, which is where `lungecuta review` gets its line between two views of one thing and
two pictures (`ALIKE` in src/lungecuta/review.py).

- The shots found in part of a video, and the frames a second with 1, 2, 3 and 5 windows of the
  network run at once, on its first 1000 frames, their results compared.
- With --official, the authors' own PyTorch network (`transnetv2_pytorch.py` of their
  repository at the commit `shots.COMMIT` names; not committed here) given the same published
  weights: the largest difference of the two on noise and on the video.
- The distance between Vision's feature prints of the last frame before each cut and the first
  after it, and between the first and last frame inside each shot, in quantiles.

Usage: uv run python bench/shots_check.py VIDEO [FROM_SECONDS] [FRAMES] [--official FILE]
"""
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import torch

from lungecuta import shots
from lungecuta.seeing import feature_print
from lungecuta.study import Video

args = sys.argv[1:]
official = Path(args.pop(args.index("--official") + 1)) if "--official" in args else None
args = [arg for arg in args if arg != "--official"]
path, start, count = Path(args[0]), float(args[1]) if len(args) > 1 else 0.0, int(args[2]) if len(args) > 2 else 1500


def their_network(file: Path) -> torch.nn.Module:
    """The authors' network with the weights lungecuta reads from their TensorFlow files."""
    spec = importlib.util.spec_from_file_location("transnetv2_pytorch", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    read = shots._tensors(*((shots.directory() / model_file.name).read_bytes() for model_file in shots.FILES))
    axes = {5: (4, 3, 0, 1, 2), 2: (1, 0), 1: (0,)}  # TensorFlow keeps a convolution's channels last
    tensor = lambda name: torch.from_numpy(read[name].transpose(axes[read[name].ndim]).copy())
    state = {}
    for stack in range(3):
        for block in range(2):
            at = 20 * stack + 10 * block
            for k, dilation in enumerate((1, 2, 4, 8)):
                for layer in range(2):
                    state[f"SDDCNN.{stack}.DDCNN.{block}.Conv3D_{dilation}.layers.{layer}.weight"] = tensor(f"variables/{at + 2 * k + layer}")
            moving = 60 + 4 * stack + 2 * block
            for name, number in (("weight", at + 8), ("bias", at + 9), ("running_mean", moving), ("running_var", moving + 1)):
                state[f"SDDCNN.{stack}.DDCNN.{block}.bn.{name}"] = tensor(f"variables/{number}")
    for name, number in (("frame_sim_layer.projection.weight", 78), ("frame_sim_layer.projection.bias", 79),
                         ("frame_sim_layer.fc.weight", 80), ("frame_sim_layer.fc.bias", 81),
                         ("color_hist_layer.fc.weight", 82), ("color_hist_layer.fc.bias", 83)):
        state[name] = tensor(f"variables/{number}")
    for name in ("fc1", "cls_layer1", "cls_layer2"):
        state |= {f"{name}.weight": tensor(f"{name}/kernel"), f"{name}.bias": tensor(f"{name}/bias")}
    network = module.TransNetV2()
    missing = network.load_state_dict(state, strict=False)
    assert not missing.unexpected_keys and all("num_batches" in key for key in missing.missing_keys), missing
    return network.eval()


def theirs(network: torch.nn.Module, frames: np.ndarray) -> np.ndarray:
    """What it says of every frame, in the windows of 100 frames its authors run it in."""
    left = len(frames) % 50 or 50
    padded = np.concatenate([frames[:1]] * 25 + [frames] + [frames[-1:]] * (75 - left))
    said = []
    for at in range(0, len(padded) - 99, 50):
        with torch.no_grad():
            one, _ = network(torch.from_numpy(padded[at:at + 100][None].copy()))
        said.append(torch.sigmoid(one)[0, 25:75, 0].numpy())
    return np.concatenate(said)[:len(frames)]


video = Video(path)
times, small = [], []
if start:
    video.container.seek(int(start / video.stream.time_base), stream=video.stream, backward=True)
for at, tiny, _ in video.pictures():
    times.append(at)
    small.append(tiny)
    if len(times) == count:
        break
small = np.stack(small)
base, speed, timed = None, {}, small[:1000]
shots.ending(small[:100])  # the first opens the network
for workers in (1, 2, 3, 5):
    began = time.perf_counter()
    sure = shots.ending(timed, workers=workers)
    speed[workers] = round(len(timed) / (time.perf_counter() - began))
    assert base is None or np.array_equal(sure, base), f"{workers} windows at once give other results"
    base = sure
found = shots.shots(shots.ending(small))
out = {"frames": len(small), "shots": len(found), "starts": [round(start + times[shot.first], 2) for shot in found],
       "frames_a_second_by_windows": speed}
if official is not None:
    network, noise = their_network(official), np.random.default_rng(0).integers(0, 256, (130, *small.shape[1:]), dtype=np.uint8)
    out["largest_difference"] = {name: float(np.abs(shots.ending(frames) - theirs(network, frames)).max())
                                 for name, frames in (("noise", noise), ("video", small), ("video_7_frames", small[:7]))}
wanted = sorted({k for shot in found for k in (shot.first, shot.end - 1)})
pictures = {k: video.at(times[k]) for k in wanted}
with ThreadPoolExecutor(4) as pool:
    prints = dict(zip(wanted, pool.map(lambda k: feature_print(pictures[k]), wanted)))
apart = lambda a, b: float(np.linalg.norm(prints[a] - prints[b]))
quantiles = lambda values: {f"{q}%": round(float(np.percentile(values, q)), 3) for q in (0, 10, 25, 50, 75, 90, 100)}
cuts = [apart(a.end - 1, b.first) for a, b in zip(found, found[1:])]
inside = [apart(shot.first, shot.end - 1) for shot in found if shot.end - shot.first > 12]
print(json.dumps(out | {"across_cuts": quantiles(cuts), "inside_shots": quantiles(inside)}, indent=1))
