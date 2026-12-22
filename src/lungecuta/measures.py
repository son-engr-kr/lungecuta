"""An edit as numbers (docs/design/11-craft.md, Measures): how long its shots last and how
that changes, how its cuts sit on the music, its light, colour and movement, and how it
opens and ends. `lungecuta study` takes them of a finished video and `lungecuta review` of a
comp, the same way, so that one can be laid beside the other.

They describe and do not judge. Lengths are in seconds, light is L* (0 black, 100 white),
colour is a* and b* (green to red, blue to yellow), `moves` is how much L* changes from one
frame to the next beside the movement of the whole picture, `camera` that movement in frame
widths a second, levels are RMS in dBFS.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .audio import loudness
from .seeing import Numbers

# seconds: a cut this near a beat is on it, the window beat trackers are scored with (mir_eval's beat F-measure)
ON_BEAT = 0.07
# All *proposed*:
SAME = 0.05  # seconds, and
SAME_SHARE = 0.03  # this share of the length: two shots nearer than that are equally long
PART = 6.0  # seconds: about how long a part of the piece is, for its shape
PARTS = (3, 12)  # the fewest and the most
ENOUGH_PARTS = 6  # for `together`: in fewer, any two things rise and fall together now and then
SPREAD = 3.0  # dB between the loudest and the quietest part: nearer than that, the sound does not rise and fall
QUICKER = 1.25  # how many times quicker the quickest part has to be cut than the slowest, for the cutting to
LAST = 0.1  # seconds: what is heard at the very end, which says whether the sound ended or was cut off
NEEDED = 8  # beats a tracker must find before cuts are held against them


@dataclass(frozen=True)
class Edit:
    """What is measured: an edit's shots, its frames, its beats and its sound."""

    seconds: float
    starts: list[float]  # each shot's start, the first 0
    frames: Numbers
    beats: list[float]  # none when there is no music, or no beat in it
    downbeats: list[float]
    signal: np.ndarray | None  # samples x channels
    rate: int = 48000
    pictures_end: float | None = None  # where the last shot ends, when nothing is on screen after it

    @property
    def ends(self) -> list[float]:
        """Each shot's end."""
        return [*self.starts[1:], self.seconds if self.pictures_end is None else self.pictures_end]

    @property
    def lengths(self) -> np.ndarray:
        return np.array(self.ends) - np.array(self.starts)

    def within(self, first: float, end: float) -> np.ndarray:
        """Which frames lie from `first` to before `end`: at least the nearest one."""
        inside = (self.frames.at >= first - 1e-9) & (self.frames.at < end - 1e-9)
        if not inside.any():
            inside[int(np.abs(self.frames.at - first).argmin())] = True
        return inside

    @property
    def running(self) -> np.ndarray:
        """Which frames follow another of their own shot: what changed at the others is the cut."""
        shot = np.searchsorted(np.array(self.starts), self.frames.at + 1e-6, side="right")
        return np.diff(shot, prepend=-1) == 0

    def speed(self) -> np.ndarray:
        """How fast the whole picture moves at each frame, in frame widths a second."""
        apart = np.diff(self.frames.at, prepend=self.frames.at[0] - 1)
        return np.hypot(self.frames.right, self.frames.down) / np.maximum(apart, 1e-6)

    def level(self, first: float, end: float) -> float | None:
        """The sound's RMS over a stretch in dBFS; None without sound, or in silence."""
        if self.signal is None:
            return None
        piece = self.signal[max(0, round(first * self.rate)):round(end * self.rate)].astype(np.float64)
        power = float((piece ** 2).mean()) if piece.size else 0.0
        return 10 * float(np.log10(power)) if power > 1e-12 else None


def _round(value: float | None, places: int) -> float | None:
    return None if value is None else round(float(value), places)


def equal_run(lengths: np.ndarray) -> tuple[int, int]:
    """The longest run of shots as long as the run's first, as (first shot, how many)."""
    best = (0, min(1, len(lengths)))
    for k in range(len(lengths)):
        near = np.abs(lengths[k:] - lengths[k]) <= SAME + SAME_SHARE * lengths[k]
        count = len(near) if near.all() else int(near.argmin())
        if count > best[1]:
            best = (k, count)
    return best


def varied(lengths: np.ndarray, but_one: bool = False) -> float:
    """How far lengths lie from one another, in doublings: the standard deviation of their base
    2 logarithm. With `but_one` the one that lies farthest off is left out: a single long shot
    at the end gives an edit no shape."""
    logs = np.log2(lengths)
    if but_one and len(logs) > 1:
        logs = np.delete(logs, np.abs(logs - np.median(logs)).argmax())
    return float(logs.std())


def pace(edit: Edit) -> dict[str, Any]:
    """How long the shots last and how much that varies. `varied` is 0
    when all are equal and 1 when half the shots are four times as long as the others. `waves` is how alike the
    lengths of neighbours are: over 0 when long follows long and short follows short, under
    0 when they take turns (the correlation of their logarithms, from 8 shots up)."""
    lengths = edit.lengths
    usual = float(np.median(lengths))
    out: dict[str, Any] = {
        "shots": len(lengths), "usual": _round(usual, 2), "shortest": _round(lengths.min(), 2),
        "longest": _round(lengths.max(), 2), "varied": _round(varied(lengths), 2),
        "cuts_a_minute": _round((len(lengths) - 1) / edit.seconds * 60, 1)}
    logs = np.log(lengths)
    if len(lengths) >= 8 and logs[:-1].std() > 1e-6 and logs[1:].std() > 1e-6:
        out["waves"] = _round(np.corrcoef(logs[:-1], logs[1:])[0, 1], 2)
    first, count = equal_run(lengths)
    out["equal_in_a_row"] = {"shots": count, "from": _round(edit.starts[first], 2), "each": _round(lengths[first], 2)}
    return out


def on_beats(edit: Edit) -> dict[str, Any] | None:
    """How the cuts sit on the music. A cut is on a beat when it is within 70 ms of it;
    `by_chance` is the share that cuts placed anywhere would have, since a quick song
    leaves little room beside its beats. `early` is how long before the beat the ones on it
    come, usually (negative when they come after it)."""
    if len(edit.beats) < NEEDED:
        return None
    beats, first = np.array(edit.beats), np.array(edit.downbeats)
    gaps = np.diff(beats)
    cuts = np.array([s for s in edit.starts[1:] if beats[0] - ON_BEAT <= s <= beats[-1] + ON_BEAT])
    out: dict[str, Any] = {"tempo": _round(60 / float(np.median(gaps)), 1), "cuts_in_music": len(cuts)}
    if not len(cuts):
        return out
    nearest = np.abs(beats[None] - cuts[:, None]).argmin(1)
    off = cuts - beats[nearest]
    on = np.abs(off) <= ON_BEAT
    out |= {"on_beat": _round(on.mean(), 2), "by_chance": _round(np.minimum(1, 2 * ON_BEAT / gaps).mean(), 2)}
    if on.any():
        out["early_ms"] = _round(-float(np.median(off[on])) * 1000, 0)
        if len(first):
            bars = np.abs(first[None] - beats[nearest[on]][:, None]).min(1) < 1e-6
            out["on_first_of_bar"] = _round(bars.mean(), 2)
    # shot lengths in beats, to the nearest half where they are that near
    place = lambda times: np.interp(times, beats, np.arange(len(beats)))
    inside = [(a, b) for a, b, s, e in zip(place(edit.starts), place(edit.ends), edit.starts, edit.ends)
              if s >= beats[0] - ON_BEAT and e <= beats[-1] + ON_BEAT]
    if inside:
        out["usual_shot_in_beats"] = _round(np.median([b - a for a, b in inside]), 1)
        halves = [round(2 * (b - a)) / 2 for a, b in inside]
        counts = {length: halves.count(length) for length in halves if length}
        out["shots_by_beats"] = [{"beats": length, "shots": count}
                                 for length, count in sorted(counts.items(), key=lambda c: (-c[1], c[0]))[:6]]
    cut_on = set(nearest[on].tolist())
    run = best = start = 0
    for beat in range(len(beats)):
        run = run + 1 if beat in cut_on else 0
        if run > best:
            best, start = run, beat - run + 1
    out["beats_in_a_row_cut_on"] = {"beats": best, "from": _round(beats[start], 2)} if best else {"beats": 0}
    return out


def parts(edit: Edit) -> list[dict[str, Any]]:
    """The piece in parts of about six seconds, for its shape: how fast it is cut there (the
    mean of one over the length of the shot on screen), how light it is, how much moves, how
    loud it is."""
    count = int(np.clip(round(edit.seconds / PART), *PARTS))
    edges = np.linspace(0, edit.seconds, count + 1)
    out = []
    for first, end in zip(edges, edges[1:]):
        shared = [(min(e, end) - max(s, first)) / (e - s) for s, e in zip(edit.starts, edit.ends) if e > first and s < end]
        inside = edit.within(first, end)
        out.append({"from": _round(first, 2), "to": _round(end, 2),
                    "cuts_a_minute": _round(sum(shared) / (end - first) * 60, 1),
                    "light": _round(np.median(edit.frames.light[inside]), 1),
                    "moves": _round(moves(edit, first, end), 2),
                    "level": _round(edit.level(first, end), 1)})
    return out


def moves(edit: Edit, first: float, end: float) -> float:
    """How much usually changes from one frame to the next over a stretch, in L*, beside the
    movement of the whole picture and the cuts."""
    inside = edit.within(first, end) & edit.running
    return float(np.median(edit.frames.change[inside])) if inside.any() else 0.0


def together(shape: list[dict[str, Any]]) -> float | None:
    """How far cutting rate and loudness rise and fall together over the parts: 1 as one, 0
    not at all, -1 against each other. None with too few parts to say, or when one of the two
    hardly changes."""
    pairs = [(part["cuts_a_minute"], part["level"]) for part in shape if part["level"] is not None]
    if len(pairs) < ENOUGH_PARTS:
        return None
    a, b = np.array(pairs).T
    return None if a.max() < QUICKER * a.min() or np.ptp(b) < SPREAD else _round(np.corrcoef(a, b)[0, 1], 2)


def across(edit: Edit) -> list[dict[str, float]]:
    """What jumps at each cut: how much lighter the picture is after it, and how far its
    mean colour moves (in a*b*)."""
    frames, out = edit.frames, []
    for start in edit.starts[1:]:
        after = int(np.searchsorted(frames.at, start - 1e-6))
        after = min(max(after, 1), len(frames.at) - 1)
        before = after - 1
        out.append({"light": float(frames.light[after] - frames.light[before]),
                    "colour": float(np.hypot(frames.red[after] - frames.red[before],
                                             frames.yellow[after] - frames.yellow[before]))})
    return out


def measure(edit: Edit) -> dict[str, Any]:
    """Every measure of an edit, as `lungecuta study` keeps it."""
    frames, jumps, shape = edit.frames, across(edit), parts(edit)
    usual = lambda values: float(np.median(values))
    shots = [usual(frames.light[edit.within(s, e)]) for s, e in zip(edit.starts, edit.ends)]
    out: dict[str, Any] = {"seconds": _round(edit.seconds, 2), "pace": pace(edit), "music": on_beats(edit)}
    out["light"] = {"usual": _round(usual(frames.light), 1), "darkest_shot": _round(min(shots), 1),
                    "lightest_shot": _round(max(shots), 1), "contrast": _round(usual(frames.bright - frames.dark), 1),
                    "jump_at_cuts": _round(usual([abs(j["light"]) for j in jumps]), 1) if jumps else None}
    out["colour"] = {"strength": _round(usual(frames.chroma), 1), "red": _round(usual(frames.red), 1),
                     "yellow": _round(usual(frames.yellow), 1),
                     "jump_at_cuts": _round(usual([j["colour"] for j in jumps]), 1) if jumps else None}
    speed = edit.speed()[edit.running] if edit.running.any() else np.zeros(1)
    out["movement"] = {"usual": _round(moves(edit, 0, edit.seconds), 2), "camera": _round(usual(speed), 3),
                       "camera_fastest": _round(np.quantile(speed, 0.99), 2)}
    if edit.signal is not None:
        lufs = loudness(edit.signal, edit.rate)
        out["sound"] = {"lufs": _round(lufs, 1) if np.isfinite(lufs) else None, "with_the_cutting": together(shape)}
    else:
        out["sound"] = None
    lengths = edit.lengths
    out["opening"] = {"first_cut": _round(edit.starts[1], 2) if len(edit.starts) > 1 else None,
                      "shots_in_3s": sum(s < 3 for s in edit.starts), "first_frame_light": _round(frames.light[0], 1),
                      "moves_in_first_second": _round(moves(edit, 0, 1), 2)}
    out["ending"] = {"last_shot": _round(lengths[-1], 2), "last_frame_light": _round(frames.light[-1], 1),
                     "level_at_the_end": _round(edit.level(edit.seconds - LAST, edit.seconds), 1)}
    out["parts"] = shape
    return out
