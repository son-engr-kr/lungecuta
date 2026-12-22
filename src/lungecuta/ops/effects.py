"""Operations on a comp's picture effects (05-motion-graphics.md, Picture effects)."""
from __future__ import annotations

from typing import Any

from ..media import Project
from .edit import Edit, _resolves


def _place_of(effect: dict[str, Any]) -> tuple:
    """What makes an effect the same one again: its type, and its span or its cuts."""
    return effect.get("type"), effect.get("from"), effect.get("to"), tuple(effect.get("at") or ())


def _named(effect: dict[str, Any]) -> str:
    spans = [f"{word} {effect[word]}" for word in ("from", "to") if word in effect]
    return " ".join([effect["type"], *(["at", ", ".join(effect["at"])] if "at" in effect else []), *spans])


def effect(project: Project, name: str, effect: dict[str, Any], expect: str | None = None) -> dict[str, Any]:
    """Put a picture effect on the finished frame of a comp, after the others (a datamosh,
    which moves the composited frames, before those that are not); one of the same type
    over the same span, or at the same cuts, is replaced in its place. One that no frame can
    be made with (a datamosh on the first frame, a span that covers none) is refused."""
    assert isinstance(effect, dict) and "type" in effect, "an effect is an object with its type (grain, vignette, ...)"
    edit = Edit.open(project, name, expect)
    effects = edit.data.setdefault("effects", [])
    same = [k for k, other in enumerate(effects) if _place_of(other) == _place_of(effect)]
    if same:
        effects[same[0]] = effect
    else:
        moshes = sum(other["type"] == "datamosh" for other in effects)
        effects.insert(moshes if effect["type"] == "datamosh" else len(effects), effect)
    edit.changes.append(f"{_named(effect)} {'replaced' if same else 'added'}")
    _resolves(project, edit)
    return edit.save()


def uneffect(project: Project, name: str, kind: str, start: str | None = None, expect: str | None = None) -> dict[str, Any]:
    """Take a comp's picture effects of one type off: all of them, or the one that starts
    at `start` (as it is written there)."""
    edit = Edit.open(project, name, expect)
    effects = edit.data.get("effects", [])
    gone = [e for e in effects if e["type"] == kind and start in (None, e.get("from"))]
    assert gone, (f"comp {name} has no {kind}" + ("" if start is None else f" from {start}")
                  + f" (its effects: {'; '.join(map(_named, effects)) or 'none'})")
    kept = [e for e in effects if e not in gone]
    if kept:
        edit.data["effects"] = kept
    else:
        del edit.data["effects"]
    edit.changes.append(", ".join(map(_named, gone)) + " taken off")
    return edit.save()
