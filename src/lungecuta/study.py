"""`lungecuta study VIDEO` (docs/design/11-craft.md, Studying a reference): a finished video
taken apart, so that what somebody likes about it can be said in numbers and an edit laid
beside it: where it cuts (`shots.py`), how that sits on its music (Beat This!), its light,
colour and movement (`measures.py`), how large the faces are in its shots, and a sheet with
a frame of every shot.

The video is read where it is and nothing of it is kept but the numbers, in
`references/NAME.json` of the project or of the person's library, and the sheet, in the
cache. Only its picture's shape in time is taken, not its material: a study is for learning
from an edit, not for copying it.

The picture is read by PyAV at two sizes: 48x27 for the network, by ffmpeg's scaler as its
authors did, and 320 pixels on the long side for the measures. Those are of the video's own
codes seen on a Rec.709 display; a video in HDR is not that, so its light and colour are
left out. Frames are timed by their own timestamps, so a variable frame rate is no trouble.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import av
import numpy as np

from . import music, shots
from .files import content_hash, json_text, write_atomic
from .flash import luminance_processor
from .geometry import area_resize, fitted_size, oriented, shown_size
from .images import png8, quantize
from .library import files, personal
from .measures import Edit, measure, moves
from .media import audio_lead
from .moments import jumps
from .parallel import in_order
from .probe import ffprobe
from .project import DEFAULT_COLOR
from .schema.media import AudioProbe
from .seeing import SMALL, Numbers, apart_enough, lab, look_at, numbers, size_of
from .sheet import COLUMNS, ROWS, page_paths, pages

REFERENCES = "references"
SHEETS = Path("cache") / "lungecuta" / "study"
LOOKED_AT = 960  # the long side a shot's middle frame is looked at for faces
WORKERS = 6
NEAR = 0.25  # seconds: a sudden change this near a counted cut is that cut's own
HDR = {"smpte2084": "PQ", "arib-std-b67": "HLG"}


class Video:
    """A finished video's picture, read in order or at a time."""

    def __init__(self, path: Path):
        self.container = av.open(str(path))
        assert self.container.streams.video, f"{path.name} has no picture"
        self.stream = self.container.streams.video[0]
        self.stream.thread_type = "AUTO"
        self.first: float | None = None

    def _rgb(self, frame, size: tuple[int, int]) -> np.ndarray:
        """The frame at `size` (of its coded shape) in 8-bit RGB, by its own matrix; one that
        names none is taken as players take it, BT.709 from 720 lines up and BT.601 below."""
        named = frame.colorspace if frame.colorspace in (1, 5, 6, 9) else (1 if min(frame.width, frame.height) >= 720 else 5)
        return frame.reformat(width=size[0], height=size[1], format="rgb24", src_colorspace=5 if named == 6 else named,
                              dst_colorspace=5 if named == 6 else named, interpolation="BICUBIC").to_ndarray()

    def pictures(self) -> Iterator[tuple[float, np.ndarray, np.ndarray]]:
        """Each frame's time from the first, its picture for the network and the one measured."""

        def scaled(frame) -> tuple[float, np.ndarray, np.ndarray]:
            whole = self._rgb(frame, fitted_size((frame.width, frame.height), (SMALL, SMALL)))
            # the network was trained on pictures squeezed to its size whatever their shape
            tiny = self._rgb(frame, shots.SIZE if frame.rotation % 180 == 0 else shots.SIZE[::-1])
            return (frame.time - self.first, np.ascontiguousarray(oriented(tiny, frame.rotation)),
                    np.ascontiguousarray(oriented(whole, frame.rotation)))

        def decoded() -> Iterator[tuple]:
            for frame in self.container.decode(self.stream):
                assert frame.pts is not None, "a frame without a timestamp"
                if self.first is None:
                    self.first = frame.time
                yield (frame,)

        yield from in_order(scaled, decoded(), workers=WORKERS, ahead=4 * WORKERS)

    def at(self, seconds: float) -> np.ndarray:
        """The frame shown at a time, upright, `LOOKED_AT` pixels on its long side at most,
        in display codes."""
        wanted = self.first + seconds
        self.container.seek(int(wanted / self.stream.time_base), stream=self.stream, backward=True)
        for frame in self.container.decode(self.stream):
            if frame.time >= wanted - 1e-6:
                break
        size = fitted_size((frame.width, frame.height), (LOOKED_AT, LOOKED_AT))
        return oriented(self._rgb(frame, size), frame.rotation).astype(np.float32) / 255

    def close(self) -> None:
        self.container.close()


def _picture(video: Video) -> tuple[list[float], Numbers, np.ndarray]:
    """Every frame's time, the numbers of those measured, and how sure a shot ends at each."""
    light = luminance_processor(DEFAULT_COLOR.config, DEFAULT_COLOR.display, DEFAULT_COLOR.view)
    times: list[float] = []
    tiny: list[np.ndarray] = []

    def small(at: float, picture: np.ndarray) -> tuple[float, np.ndarray]:
        return at, lab(picture.astype(np.float32) / 255, light)

    def read() -> Iterator[tuple[float, np.ndarray]]:
        last = None
        for at, for_network, picture in video.pictures():
            times.append(at)
            tiny.append(for_network)
            if apart_enough(at, last):
                last = at
                yield at, picture

    frames = numbers(in_order(small, read(), workers=WORKERS, ahead=4 * WORKERS))
    return times, frames, shots.ending(np.stack(tiny))


def maybe_cuts(times: list[float], found: list[shots.Shot], frames: Numbers) -> list[int]:
    """The frames whose picture is all at once another (`moments.jumps`) where the network
    counted no cut. The cut under a whip is such a place, and so is the end of a flash
    (`bench/hidden_cuts.py`): they are named, for looking at, and not counted."""
    index = {at: k for k, at in enumerate(times)}
    counted = [times[shot.first] for shot in found[1:]]
    sudden = [float(frames.at[k]) for k in jumps(frames.change)]
    return [index[at] for at in sudden if all(abs(at - cut) > NEAR for cut in counted)]


def _sound(path: Path, streams: list[dict[str, Any]]) -> tuple[np.ndarray | None, list[float], list[float]]:
    """The video's sound at 48 kHz from its first frame on, its beats and its first beats of bars."""
    found = [stream for stream in streams if stream["codec_type"] == "audio"]
    if not found:
        return None, [], []
    stream = AudioProbe(codec=found[0]["codec_name"], channels=found[0]["channels"],
                        layout=found[0].get("channel_layout"), rate=int(found[0]["sample_rate"]))
    signal = music.to_wav_rate(music.decode_audio(path, stream), stream.rate)
    lead = round(audio_lead(path) * music.WAV_RATE)
    signal = np.concatenate([np.zeros((lead, signal.shape[1]), np.float32), signal]) if lead > 0 else signal[-lead:]
    if not np.abs(signal).max(initial=0.0) > 0:
        return signal, [], []
    beats = music.analyse(signal, music.WAV_RATE)
    return signal, beats.times, [beats.times[k] for k in beats.downbeats]


def _studied(path: Path) -> tuple[dict[str, Any], list[tuple[str, np.ndarray]]]:
    """A video's measures and shots, and a labelled frame from the middle of each shot, of
    each part of it where it may hold a cut."""
    probed = ffprobe(path)
    pictures = [stream for stream in probed["streams"] if stream["codec_type"] == "video"]
    assert pictures, f"{path.name} has no picture"
    transfer = pictures[0].get("color_transfer")
    video = Video(path)
    try:
        with ThreadPoolExecutor(1) as beside:  # the beats are found while the picture is read
            heard = beside.submit(_sound, path, probed["streams"])
            times, frames, sure = _picture(video)
            signal, beats, downbeats = heard.result()
        assert len(times) > 1, f"{path.name} is one picture, and a study is of an edit"
        found = shots.shots(sure)
        maybe = maybe_cuts(times, found, frames)
        step = float(np.median(np.diff(times)))
        starts = [times[shot.first] for shot in found]
        edit = Edit(times[-1] + step, starts, frames, beats, downbeats, signal, music.WAV_RATE)
        measured = measure(edit)
        tiles, rows = [], []
        for n, (shot, first, length) in enumerate(zip(found, starts, edit.lengths), 1):
            middle = video.at(times[(shot.first + shot.end - 1) // 2])
            inside = edit.within(first, first + length)
            rows.append({"shot": n, "from": round(first, 3), "seconds": round(float(length), 3),
                         **({"blended": shot.blended} if shot.blended else {}),
                         "light": round(float(np.median(frames.light[inside])), 1),
                         "colour": round(float(np.median(frames.chroma[inside])), 1),
                         "moves": round(moves(edit, first, first + length), 2), "face": size_of(look_at(middle))})
            face = "" if rows[-1]["face"] == "none" else f"  {rows[-1]['face']}"
            parts = [shot.first, *(k for k in maybe if shot.first < k < shot.end), shot.end]
            for a, b in zip(parts, parts[1:]):
                tiles.append((f"{n}  {first:.2f}s\n{length:.2f}s{face}", middle) if len(parts) == 2 else
                             (f"{n}  {first:.2f}s\n{length:.2f}s, or" if a == shot.first else f"a cut? {times[a]:.2f}s\nin {n}",
                              video.at(times[(a + b - 1) // 2])))
    finally:
        video.close()
    if transfer in HDR:
        for kind in ("light", "colour"):
            measured[kind] = None
        measured["opening"]["first_frame_light"] = measured["ending"]["last_frame_light"] = None
        for part in measured["parts"]:
            part["light"] = None
        for row in rows:
            row["light"] = row["colour"] = None
    faces = [row["face"] for row in rows]
    measured["faces"] = {kind: faces.count(kind) for kind in ("close", "medium", "wide", "none")}
    size = shown_size((pictures[0]["width"], pictures[0]["height"]), next(
        (entry["rotation"] for entry in pictures[0].get("side_data_list", []) if "rotation" in entry), 0))
    result = {"file": path.name, "hash": content_hash(path), "size": list(size),
              "rate": pictures[0]["avg_frame_rate"], "frames": len(times),
              **({"hdr": f"{HDR[transfer]}: its light and colour are not measured"} if transfer in HDR else {}),
              "measures": measured, "shots": rows, "maybe_cuts": [round(times[k], 3) for k in maybe]}
    return result, tiles


def kept(project: Path | None) -> dict[str, tuple[str, Path]]:
    """The studies there are, by name, with the shelf each is on."""
    return files(REFERENCES, "*.json", project)


def studied(name: str, project: Path | None) -> dict[str, Any]:
    """A study by name, as it was kept."""
    found = kept(project)
    assert name in found, (f"no study {name!r}; there are {', '.join(found) or 'none'} "
                           "(lungecuta study VIDEO --name NAME makes one)")
    return json.loads(found[name][1].read_text())


def studies(project: Path | None) -> dict[str, Any]:
    """What `lungecuta study` prints without a video: the studies there are, in short."""
    rows = []
    for name, (shelf, path) in kept(project).items():
        study = json.loads(path.read_text())
        measured = study["measures"]
        rows.append({"name": name, "from": shelf, "file": study["file"], "seconds": measured["seconds"],
                     "shots": measured["pace"]["shots"], "usual_shot": measured["pace"]["usual"],
                     "tempo": measured["music"]["tempo"] if measured["music"] else None})
    return {"studies": rows, "beside": "lungecuta review COMP --like NAME"}


def study(path: Path, project: Path | None, *, name: str | None = None, everywhere: bool = False) -> dict[str, Any]:
    """Take a video apart and keep what is found under `name` (by default the file's)."""
    assert everywhere or project is not None, "no project here: --everywhere keeps the study for all of the person's projects"
    name = name or path.stem.replace(" ", "-").lower()
    assert name and "/" not in name and not name.startswith("."), f"{name!r} cannot name a study"
    place = personal() if everywhere else project
    result, shown = _studied(path)
    size = fitted_size((shown[0][1].shape[1], shown[0][1].shape[0]), (SMALL, SMALL))
    tiles = [quantize(area_resize(np.ascontiguousarray(picture), size)) for _, picture in shown]
    labels = [label for label, _ in shown]
    out = place / SHEETS / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    images = pages(tiles, labels, columns=COLUMNS, rows=ROWS)
    paths = page_paths(out, len(images))
    for page, image in zip(paths, images):
        write_atomic(page, png8(image))
    record = place / REFERENCES / f"{name}.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(record, json_text({"name": name, **result}))
    return {"name": name, "kept": str(record), "pages": [str(page) for page in paths], **result,
            "beside": f"lungecuta review COMP --like {name}"}
