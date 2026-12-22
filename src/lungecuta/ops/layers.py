"""Operations on layers as wholes: copying one, moving it in the stack, and setting a part
of it apart (06-editing.md, Edit operations)."""
from __future__ import annotations

from typing import Any

from ..literals import Field, parse_literal, resolve_position
from ..media import Project
from ..ticks import first_frame_at_or_after
from .edit import Edit, _resolves
from .timing import copy_of, split_layer


def _put_above(edit: Edit, layer: dict[str, Any], other: dict[str, Any], places: int) -> None:
    """Move `layer` in the stack to `places` above `other` (1), or to just below it (0)."""
    layers = edit.data["layers"]
    layers.remove(layer)
    layers.insert(layers.index(other) + places, layer)


def duplicate(project: Project, name: str, layer_id: str, above: str | None = None, sound: bool = False,
              expect: str | None = None) -> dict[str, Any]:
    """Copy a layer, with its times, source, look and movement and its fades from and to black,
    right above it or above layer `above`. A footage layer's own sound stays with the original
    alone, unless `sound` copies it too, with its gain, pan and fades, and so does a dissolve or
    a dip, which joins two layers."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    made = copy_of(edit, layer)
    if not sound:
        made.pop("sound", None)
    transitions = edit.data.get("transitions", [])
    transitions += [t | {"layers": [made["id"]]} for t in transitions if t["layers"] == [layer_id]]
    if above is not None:
        _put_above(edit, made, edit.layer(above), 1)
    edit.changes.append(f"{layer_id} copied as {made['id']}, above {above or layer_id}")
    _resolves(project, edit)
    return edit.save()


def stack(project: Project, name: str, layer_id: str, above: str | None = None, below: str | None = None,
          expect: str | None = None) -> dict[str, Any]:
    """Move a layer in the stack, right above or right below another."""
    assert (above is None) != (below is None), "a layer goes above another or below it: give one of the two"
    edit = Edit.open(project, name, expect)
    layer, other = edit.layer(layer_id), edit.layer(above or below)
    assert layer is not other, f"{layer_id} cannot be {'above' if above else 'below'} itself"
    _put_above(edit, layer, other, 1 if above else 0)
    edit.changes.append(f"{layer_id} moved in the stack to right {'above' if above else 'below'} {above or below}")
    _resolves(project, edit)
    return edit.save()


def delete(project: Project, name: str, layer_id: str, expect: str | None = None) -> dict[str, Any]:
    """Take a layer out of a comp and leave its place empty; the transitions it was in go
    with it. A layer the beat grid comes from stays (`ripple_delete` closes the gap)."""
    edit = Edit.open(project, name, expect)
    _remove(edit, edit.layer(layer_id))
    _resolves(project, edit)
    return edit.save()


def _remove(edit: Edit, layer: dict[str, Any]) -> None:
    edit.data["layers"].remove(layer)
    transitions = edit.data.get("transitions", [])
    kept = [t for t in transitions if layer["id"] not in t["layers"]]
    if kept:
        edit.data["transitions"] = kept
    else:
        edit.data.pop("transitions", None)
    gone = len(transitions) - len(kept)
    edit.changes.append(f"{layer['id']} deleted" + (f", and {gone} transition{'s' if gone > 1 else ''} of it" if gone else ""))


def isolate(project: Project, name: str, layer_id: str, start: str, end: str, alone: bool = False,
            expect: str | None = None) -> dict[str, Any]:
    """Set the part of a layer between two comp positions apart as a layer of its own: a
    split at each, unless the layer begins or ends on the frame a cut there lands on. With
    `alone`, what is left of the layer on either side goes: a copy that is only needed
    there. What it returns names the part (`layer`)."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    frame = lambda ticks: first_frame_at_or_after(ticks, edit.rate)
    at = lambda literal: frame(resolve_position(parse_literal(literal, Field.POSITION), rate=edit.rate, grid=edit.grid))
    first, last = (frame(edit.start(layer) + edit.span(layer, side)) for side in ("in", "out"))
    assert at(start) < at(end), f"{start} to {end} is no part of a layer"
    assert first <= at(start) and at(end) <= last, (
        f"{start} to {end} is comp frames {at(start)} to {at(end) - 1}, and {layer_id} is on screen from {first} to {last - 1}")
    part = layer if at(start) == first else split_layer(edit, layer, start)
    rest = [split_layer(edit, part, end)] if at(end) < last else []
    for other in rest + ([layer] if part is not layer else []) if alone else []:
        _remove(edit, other)
    if not edit.changes:
        edit.changes.append(f"{layer_id} is the whole part from {start} to {end} already")
    _resolves(project, edit)
    return edit.save() | {"layer": part["id"]}
