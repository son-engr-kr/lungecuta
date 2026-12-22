"""Operations that place styles in time and transitions on cuts
(03-project-format.md#styles, 06-editing.md#transitions)."""
from __future__ import annotations

from typing import Any

from ..literals import (TICKS_PER_SECONDS_STEP, Field, format_literal, parse_literal, resolve_position, resolve_span,
                        span_literal)
from ..media import Project
from ..ticks import first_frame_at_or_after, ticks_per_frame
from .edit import Edit, _holds, _resolves, _unit, span_text
from .properties import TRANSFORMED


def _anchor_text(edit: Edit, layer: dict, at: str, lands: str) -> str:
    """Comp position `at` as a style's anchor, a span from the layer's start, so that it
    moves with the layer: in the unit of `at` where that holds it. Where it does not, a
    beat is written in seconds to the nearest 10 us (from a layer that starts before the
    grid), and an anchor that lands as a cut does in seconds rounded down from its frame,
    which is then still the first frame at or after it."""
    literal = parse_literal(at, Field.POSITION)
    point = resolve_position(literal, rate=edit.rate, grid=edit.grid)
    start = edit.start(layer)
    assert point >= start, f"{at} is before {layer['id']}'s start"
    if lands == "beat":
        assert edit.grid is not None, f"comp {edit.name} has no beat grid"
        return span_text(None, at, point - start, start, edit.rate, edit.grid, nearest_seconds=True)
    unit = {"bar": "b", "tc": "f"}.get(_unit(literal), _unit(literal))
    ticks = point - start
    if not _holds(unit, ticks, start, edit.rate, edit.grid):
        unit = "s"
        frame = first_frame_at_or_after(point, edit.rate) * ticks_per_frame(edit.rate)
        ticks = (frame - start) // TICKS_PER_SECONDS_STEP * TICKS_PER_SECONDS_STEP
    return format_literal(span_literal(ticks, unit, anchor=start, rate=edit.rate, grid=edit.grid))


def _anchor_tick(edit: Edit, layer: dict, instance: dict) -> int:
    start = edit.start(layer)
    return start + resolve_span(parse_literal(instance["at"], Field.LAYER), anchor=start, rate=edit.rate, grid=edit.grid)


def _place(edit: Edit, layer: dict, instance: dict, lands: str) -> int:
    """Where a placed style is: its anchor's tick, or for one that lands as a cut does, its frame."""
    tick = _anchor_tick(edit, layer, instance)
    return tick if lands == "beat" else first_frame_at_or_after(tick, edit.rate)


def _same_move(project: Project, one: str, other: str) -> bool:
    """Whether two styles are one move: the same style, or what a technique made of one of its own
    with other values."""
    from ..comp import load_style

    if one == other:
        return True
    a, b = load_style(project, one).made_by, load_style(project, other).made_by
    return a is not None and b is not None and (a.technique, a.style) == (b.technique, b.style)


def style(project: Project, name: str, layer_id: str, style_id: str, at: str, intensity: float | None = None,
          expect: str | None = None) -> dict[str, Any]:
    """Place style `style_id` on a layer, its anchor at comp position `at` (on a beat, or, for
    a style anchored as a cut is, on the frame a cut there lands on), written as a span from
    the layer's start, so it moves with the layer. A style with a speed track is a footage
    layer's time, and it has one: placing another replaces it, and the layer must play from
    a source start (not remap keys or a constant speed). Every other style adds to those a
    footage, graphics or precomp layer has, except that at the same place it replaces itself,
    or what the same technique made there with other values."""
    from ..comp import load_style

    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    assert layer["type"] in TRANSFORMED, f"{layer_id} is an {layer['type']} layer, which takes no style"
    loaded = load_style(project, style_id)
    assert loaded.tracks is not None, f"style {style_id} is a look, with no tracks to place in time: lungecuta op look"
    instance: dict[str, Any] = {"style": style_id, "at": _anchor_text(edit, layer, at, loaded.anchor)}
    if intensity is not None:
        instance["overrides"] = {"intensity": intensity}
    old, placed = layer.get("time"), layer.get("styles", [])
    if loaded.tracks.speed:
        assert layer["type"] == "footage", (
            f"style {style_id} changes the speed, which only footage has, and {layer_id} is a {layer['type']} layer")
        assert old is None or "style" in old, f"{layer_id} has its own time ({old}); a style replaces only a style"
        layer["time"] = instance
        was = None if old is None else old["style"]
    else:
        here = _place(edit, layer, instance, loaded.anchor)
        again = lambda other: (_same_move(project, other["style"], style_id)
                               and _place(edit, layer, other, loaded.anchor) == here)
        if "style" in (old or {}) and again(old):  # a comp from before `styles` kept its one style here
            del layer["time"]
            placed = [old, *placed]
        first = next((k for k, other in enumerate(placed) if again(other)), None)
        was = None if first is None else placed[first]["style"]
        layer["styles"] = [instance if k == first else other for k, other in enumerate(placed)
                           if k == first or not again(other)] + ([instance] if first is None else [])
    _resolves(project, edit)  # the placement compiles: keys on the grid, values in range
    edit.changes.append(f"{layer_id}: style {style_id} "
                        f"{'placed' if was is None else 'replaced' if was == style_id else f'put in place of {was}'} at {at} "
                        f"({instance['at']} from start)" + ("" if intensity is None else f", intensity {intensity}"))
    return edit.save()


def unstyle(project: Project, name: str, layer_id: str, style_id: str | None = None, at: str | None = None,
            expect: str | None = None) -> dict[str, Any]:
    """Take styles off a layer: all of them, those of one style, or the one of it anchored at
    comp position `at`. A layer whose speed was a style's plays at 100 % from its source
    start again."""
    from ..comp import load_style

    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    assert at is None or style_id is not None, "--at says which of a style's places: name the style too"

    def goes(instance: dict) -> bool:
        if style_id is not None and instance["style"] != style_id:
            return False
        if at is None:
            return True
        lands = load_style(project, style_id).anchor
        return _place(edit, layer, instance, lands) == _place(edit, layer, {"at": _anchor_text(edit, layer, at, lands)}, lands)

    time = layer.get("time") or {}
    placed = layer.get("styles", [])
    gone = [i for i in ([time] if "style" in time else []) + placed if goes(i)]
    has = ", ".join(f"{i['style']} at {i['at']}" for i in ([time] if "style" in time else []) + placed) or "none"
    assert gone, f"{layer_id} has no such style (its styles, from its start: {has})"
    if time in gone:
        del layer["time"]
    kept = [i for i in placed if i not in gone]
    if kept:
        layer["styles"] = kept
    else:
        layer.pop("styles", None)
    edit.changes.append(f"{layer_id}: " + ", ".join(f"style {i['style']} at {i['at']}" for i in gone) + " taken off")
    _resolves(project, edit)
    return edit.save()


def transition(project: Project, name: str, kind: str, layer_ids: list[str], length: str,
               expect: str | None = None) -> dict[str, Any]:
    """Put a transition on a cut (a dissolve or a dip between two adjacent footage layers)
    or on one layer's in or out point (a fade); one of the same kind on the same layers is
    replaced. The comp is resolved before it is written, so a dissolve without the source
    handles it needs is refused."""
    edit = Edit.open(project, name, expect)
    for layer_id in layer_ids:
        edit.layer(layer_id)
    transitions = edit.data.setdefault("transitions", [])
    kept = [t for t in transitions if not (t["type"] == kind and t["layers"] == layer_ids)]
    verb = "replaced" if len(kept) < len(transitions) else "added"
    kept.append({"type": kind, "layers": layer_ids, "length": length})
    edit.data["transitions"] = kept
    _resolves(project, edit)
    edit.changes.append(f"{kind} of {length} {verb} on {' to '.join(layer_ids)}")
    return edit.save()


def untransition(project: Project, name: str, kind: str, layer_ids: list[str], expect: str | None = None) -> dict[str, Any]:
    """Take a transition off."""
    edit = Edit.open(project, name, expect)
    transitions = edit.data.get("transitions", [])
    kept = [t for t in transitions if not (t["type"] == kind and t["layers"] == layer_ids)]
    assert len(kept) < len(transitions), f"comp {name} has no {kind} on {' to '.join(layer_ids)}"
    if kept:
        edit.data["transitions"] = kept
    else:
        del edit.data["transitions"]
    edit.changes.append(f"{kind} on {' to '.join(layer_ids)} taken off")
    return edit.save()
