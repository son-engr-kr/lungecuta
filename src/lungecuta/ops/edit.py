"""A comp being edited, as every operation opens, changes and saves it: the hash it was
read with, its rate and grid, and the changes in editing terms."""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from ..comp import beat_grid, load_comp
from ..files import content_hash, json_text, replace_if_unchanged, write_new
from ..literals import TICKS_PER_SECONDS_STEP, Bar, BeatGrid, BeatPosition, BeatSpan, Field, Frames, Seconds, Timecode, TimeLiteral, format_literal, parse_literal, position_literal, resolve_position, resolve_span, source_literal, span_literal
from ..media import Project, load_record
from ..schema.comp import CompFile
from ..ticks import TICKS_PER_SECOND, first_frame_at_or_after, parse_rate, ticks_per_frame


def _holds(unit: str, ticks: int, anchor: int, rate: Fraction, grid: BeatGrid | None) -> bool:
    """Whether a span of `ticks` from comp position `anchor` can be written in `unit`
    exactly: frames and timecode in whole frames, seconds to their digits, beats (to the
    nearest tick) when both ends are on the grid."""
    if unit in ("f", "tc"):
        return ticks % ticks_per_frame(rate) == 0
    if unit == "s":
        return ticks % TICKS_PER_SECONDS_STEP == 0
    return grid is not None and grid.times[0] <= min(anchor, anchor + ticks) and max(anchor, anchor + ticks) <= grid.times[-1]


def span_text(old: str | None, given: str | None, ticks: int, anchor: int, rate: Fraction, grid: BeatGrid | None,
              *, frames_land: bool = False, nearest_seconds: bool = False) -> str:
    """A span as an edit writes it: in the unit it has (`old`), unless that cannot hold the
    new length exactly, then in the unit of the time the edit was `given` in (a cut on a
    beat of a layer whose length is in frames is written in beats; a bar counts as beats).
    With `frames_land` (a footage layer's in and out), when neither holds it, in whole
    frames to the frame the time lands on, the first at or after it, which is the frame the
    cut shows either way: a beat cut on a layer that starts at 0 s, before the first beat.
    A layer that starts between frames has no whole frames to count: a cut on a frame of a
    shot that starts on a beat is written in beats, as a key there is, and off the grid in
    the last 10 microsecond step of seconds that lands on that frame.
    With `nearest_seconds` (a style's anchor, which is a point and not a cut), in seconds to
    the nearest of their 10 microsecond steps instead."""
    units = [] if old is None else [_unit(parse_literal(old, Field.LAYER))]
    if given is not None:  # a position or an amount: only its unit matters here
        units.append(next(unit for prefix, unit in (("bar:", "b"), ("b:", "b"), ("f:", "f"), ("tc:", "tc"))
                          if given.lstrip("-").startswith(prefix)) if ":" in given else "s")
    units = ["b" if unit == "bar" else unit for unit in units]
    for unit in units:
        if _holds(unit, ticks, anchor, rate, grid):
            return format_literal(span_literal(ticks, unit, anchor=anchor, rate=rate, grid=grid))
    if nearest_seconds:
        steps = (2 * ticks + TICKS_PER_SECONDS_STEP) // (2 * TICKS_PER_SECONDS_STEP)
        return format_literal(span_literal(steps * TICKS_PER_SECONDS_STEP, "s", anchor=anchor, rate=rate, grid=grid))
    tick = ticks_per_frame(rate)
    landed = first_frame_at_or_after(anchor + ticks, rate) * tick - anchor
    if frames_land and landed % tick == 0:
        return format_literal(span_literal(landed, "f", anchor=anchor, rate=rate, grid=grid))
    if _holds("b", ticks, anchor, rate, grid):
        return format_literal(span_literal(ticks, "b", anchor=anchor, rate=rate, grid=grid))
    assert frames_land, (
        f"a span of {ticks} ticks from {anchor} cannot be written exactly in {' or '.join(units) or 'its unit'}"
    )
    return format_literal(span_literal(landed // TICKS_PER_SECONDS_STEP * TICKS_PER_SECONDS_STEP, "s", anchor=anchor, rate=rate))


def source_seconds(ticks: Fraction | float, media_rate: Fraction) -> str:
    """A source time in seconds to their five places: the nearest that shows the same frame
    of the clip, since a frame's own time mostly has no five places and a step before it is
    the frame before."""
    frame, exact = ticks_per_frame(media_rate), round(ticks)
    near = round(Fraction(exact, TICKS_PER_SECONDS_STEP)) * TICKS_PER_SECONDS_STEP
    if near // frame != exact // frame:
        near += TICKS_PER_SECONDS_STEP if near < exact else -TICKS_PER_SECONDS_STEP
    return format_literal(source_literal(near, "s", media_rate=media_rate, start=True))


def position_text(old: str, given: str | None, ticks: int, rate: Fraction, grid: BeatGrid | None) -> str:
    """A comp position as an edit writes it: in the unit it has (`old`), unless that cannot hold the new
    place (a bar moved by three frames is on no bar), then in the unit of the amount the edit was `given`
    in, then in beats, in frames or in seconds, the first that holds it exactly; and where none does (a
    layer that starts between frames, moved by frames in a comp with no grid) in the last 10 microsecond
    step of seconds before it, which is on the same frame."""
    units = [_unit(parse_literal(old, Field.POSITION)), *([] if given is None else [_unit(parse_literal(given, Field.STYLE))])]
    for unit in dict.fromkeys([*units, "b", "f", "s"]):
        if unit == "bar":
            held = grid is not None and ticks in {grid.times[index] for index in grid.downbeats}
        else:  # a point on the grid, or a whole number of frames or of the steps of seconds from the comp's start
            held = _holds(unit, 0, ticks, rate, grid) if unit == "b" else _holds(unit, ticks, 0, rate, grid)
        if held:
            return format_literal(position_literal(ticks, unit, rate=rate, grid=grid))
    return format_literal(position_literal(ticks // TICKS_PER_SECONDS_STEP * TICKS_PER_SECONDS_STEP, "s", rate=rate))


LENGTHS = ("fade_in", "fade_out")  # layer spans counted from a layer's in or out point, not from its start


def layer_times(model: BaseModel, data: dict[str, Any]) -> Iterator[tuple[dict[str, Any], str]]:
    """Every time written in a layer that counts from its start (`x-time: layer` in the schema): what
    holds it and its name there, for the in and out points, the keys, the styles and the markers."""
    for name, info in type(model).model_fields.items():
        key, value = info.alias or name, getattr(model, name)
        if key not in data or key in LENGTHS:
            continue
        if "layer" in str((info.json_schema_extra or {}).get("x-time", "")).split():
            yield data, key
        elif isinstance(value, BaseModel):
            yield from layer_times(value, data[key])
        elif isinstance(value, list):
            for one, written in zip(value, data[key], strict=True):
                if isinstance(one, BaseModel):
                    yield from layer_times(one, written)


def _unit(literal: TimeLiteral) -> str:
    match literal:
        case Frames():
            return "f"
        case Seconds():
            return "s"
        case BeatPosition() | BeatSpan():
            return "b"
        case Bar():
            return "bar"
        case Timecode():
            return "tc"
    raise AssertionError(f"no unit for {literal}")


_HELD: ContextVar[Edit | None] = ContextVar("held", default=None)  # the edit a batch holds open


@dataclass
class Edit:
    """A comp being edited: its file, the hash it was read with, its rate and grid."""

    project: Project
    name: str
    comp: CompFile
    data: dict[str, Any]
    read_hash: str
    rate: Fraction
    grid: BeatGrid | None
    changes: list[str]
    wrote: list[Path] = field(default_factory=list)  # files its steps wrote beside the comp

    @classmethod
    def open(cls, project: Project, name: str, expect: str | None = None) -> Edit:
        """The comp as it is now; with `expect`, only if its file still has that hash (the
        version the editor showed when the person made the edit)."""
        held = _HELD.get()
        if held is not None:  # inside a batch: the comp as the operations before this one left it
            assert name == held.name, f"a batch edits one comp, {held.name}, not {name}"
            return cls._of(project, name, CompFile.model_validate(held.data), held.read_hash)
        path = cls.path_of(project, name)
        read_hash = content_hash(path)
        assert expect is None or read_hash == expect, (
            f"comps/{name}.json changed since it was shown ({expect} then, {read_hash} now); nothing written"
        )
        return cls._of(project, name, load_comp(project, name), read_hash)

    @classmethod
    def _of(cls, project: Project, name: str, comp: CompFile, read_hash: str) -> Edit:
        rate = parse_rate(comp.rate)
        return cls(project, name, comp, comp.model_dump(mode="json", by_alias=True, exclude_unset=True),
                   read_hash, rate, beat_grid(project, comp, rate), [])

    @contextmanager
    def held(self) -> Iterator[None]:
        """While open, every operation on the comp works on this edit in memory instead of
        the file: each reads what the one before it left, and this edit's own `save` writes
        them all at once. One held inside another saves into it, and the outermost writes."""
        token = _HELD.set(self)
        try:
            yield
        finally:
            _HELD.reset(token)

    @contextmanager
    def whole(self) -> Iterator[None]:
        """Around an edit that writes files beside its comp, and its `save`: if any of it fails
        they are taken away again, so an edit that is refused leaves nothing behind."""
        try:
            yield
        except BaseException:
            for path in self.wrote:
                path.unlink()
            raise

    def beside(self, path: Path, text: str) -> None:
        """Write a file the edit needs in the project (a page, a style). Inside a batch it is the
        batch's once this edit is saved, and goes if a later step fails."""
        path.parent.mkdir(parents=True, exist_ok=True)
        write_new(path, text)
        self.wrote.append(path)

    @staticmethod
    def path_of(project: Project, name: str) -> Path:
        return project.directory / "comps" / f"{name}.json"

    def layer(self, layer_id: str) -> dict[str, Any]:
        found = [layer for layer in self.data["layers"] if layer["id"] == layer_id]
        assert len(found) == 1, (f"comp {self.name} has no layer {layer_id!r}; its layers are "
                                 + ", ".join(f"{layer['id']} ({layer['type']}{', ' + layer['media'] if 'media' in layer else ''})"
                                             for layer in self.data["layers"]))
        return found[0]

    # Reading a layer's times in ticks.
    def start(self, layer: dict) -> int:
        return resolve_position(parse_literal(layer["start"], Field.POSITION), rate=self.rate, grid=self.grid)

    def span(self, layer: dict, key: str) -> int:
        text = layer.get(key, "0s")
        return resolve_span(parse_literal(text, Field.LAYER), anchor=self.start(layer), rate=self.rate, grid=self.grid)

    def media_rate(self, layer: dict) -> Fraction:
        record = load_record(self.project, layer["media"])
        return parse_rate(record.time.rate) if record.time is not None else self.rate

    # Writing times back in the unit they were written in.
    def set_start(self, layer: dict, ticks: int, given: str | None = None) -> None:
        assert ticks >= 0, f"{layer['id']} would start {-ticks / TICKS_PER_SECOND:.3f} s before the comp does"
        old = layer["start"]
        new = position_text(old, given, ticks, self.rate, self.grid)
        layer["start"] = new
        self.changes.append(f"{layer['id']} start moved {old} to {new}")

    def set_span(self, layer: dict, key: str, ticks: int, given: str | None = None) -> None:
        """Write a span of the layer; a field never written takes the unit of the amount
        `given` (an absent `in` is 0 in no unit of its own)."""
        old = layer.get(key, "0s")
        anchor = self.start(layer)
        if key in layer or given is not None:
            new = span_text(layer.get(key), given, ticks, anchor, self.rate, self.grid,
                            frames_land=layer["type"] == "footage")
        else:
            new = format_literal(span_literal(ticks, _unit(parse_literal(old, Field.LAYER)), anchor=anchor,
                                              rate=self.rate, grid=self.grid))
        layer[key] = new
        self.changes.append(f"{layer['id']} {'in' if key == 'in' else 'out'} point moved {old} to {new} (from start)")

    def begin_at(self, layer: dict, position: int, given: str) -> None:
        """Have a footage or audio layer begin at `position`, which is before its start (layer time is
        never negative): the start is moved there, every other time in the layer (its out point, keys,
        styles, markers) is written from the new one, and its source start is taken back by what plays
        in between. What it showed it shows where it did, and what comes before that in its source
        comes before it."""
        from ..comp import resolve

        start, name = self.start(layer), layer["id"]
        assert layer["type"] in ("footage", "audio"), (
            f"{name} has nothing before its start, where its {'page' if layer['type'] == 'graphics' else 'comp'} begins: "
            "move it earlier (lungecuta op move) and its out point later (lungecuta op trim --out)")
        comp = CompFile.model_validate(self.data)
        (model,) = [one for one in comp.layers if one.id == name]
        kept = [(holder, key, start + resolve_span(parse_literal(holder[key], Field.LAYER), anchor=start, rate=self.rate,
                                                   grid=self.grid))
                for holder, key in layer_times(model, layer) if holder is not layer or key != "in"]
        if "source_start" in layer:
            old = layer["source_start"]
            if layer["type"] == "footage":
                (cut,) = [one for one in resolve(self.project, comp).cuts if one.layer.id == name]
                source = cut.source_at(position)
            else:
                source = parse_literal(old, Field.SOURCE).ticks - (start - position)
                assert source >= 0, (f"{name} has {parse_literal(old, Field.SOURCE).ticks / TICKS_PER_SECOND:.3f} s of sound before "
                                     f"its start, not {(start - position) / TICKS_PER_SECOND:.3f}")
            layer["source_start"] = self.source_text(layer, old, source)
            self.changes.append(f"{name} source start moved {old} to {layer['source_start']}")
        else:
            self.changes.append(f"{name} holds the frame of its first time-remap key until that key: put one at its in "
                                "point for what comes before (lungecuta op key)")
        layer.pop("in", None)
        self.set_start(layer, position, given)
        for holder, key, at in kept:
            cuts = layer["type"] == "footage" and holder is layer
            holder[key] = span_text(holder[key], given, at - position, position, self.rate, self.grid,
                                    frames_land=cuts, nearest_seconds=not cuts)

    def source_text(self, layer: dict, old: str, ticks: Fraction | int) -> str:
        """A source time in the unit it had if that holds it exactly, else in seconds
        (`source_seconds`)."""
        rate = self.media_rate(layer)
        if old.startswith("f:") and ticks % ticks_per_frame(rate) == 0:
            return format_literal(source_literal(int(ticks), "f", media_rate=rate, start=True))
        return source_seconds(ticks, rate)

    def set_source(self, layer: dict, ticks: int) -> None:
        old = layer["source_start"]
        new = self.source_text(layer, old, ticks)
        layer["source_start"] = new
        self.changes.append(f"{layer['id']} source start moved {old} to {new}")

    def save(self) -> dict[str, Any]:
        """Validate the edited comp as a whole, then write it if nobody changed it meanwhile.
        What it returns names the layers the edit added (`added`, in stack order), so the
        next edit can name them without reading the comp."""
        CompFile.model_validate(self.data)
        held = _HELD.get()
        if held is not None:
            held.data = json.loads(json.dumps(self.data))  # its own copy: a split's two layers share their parts
            held.changes += self.changes
            held.wrote += self.wrote
        else:
            replace_if_unchanged(self.path_of(self.project, self.name), self.read_hash, json_text(self.data))
        before = {layer.id for layer in self.comp.layers}
        added = [layer["id"] for layer in self.data["layers"] if layer["id"] not in before]
        return {"comp": self.name, "changes": self.changes} | ({"added": added} if added else {})


def _delta(edit: Edit, text: str, anchor: int) -> int:
    """A signed amount of comp time, written as a style span is (`f:-3`, `-0.5s`, `b:1`,
    `b:-0.5`): a beat amount counts beats on the grid from `anchor`."""
    return resolve_span(parse_literal(text, Field.STYLE), anchor=anchor, rate=edit.rate, grid=edit.grid)


def _resolves(project: Project, edit: Edit) -> None:
    """The edited comp resolves: values in range, enough source for every frame, and every
    picture effect on frames it can be made from."""
    from .. import fx
    from ..comp import resolve

    fx.Plan(resolve(project, CompFile.model_validate(edit.data)))
