"""Operations on when layers play: move, trim, slip, roll, slide, ripple delete, split,
snap to beats, and placing media (06-editing.md#edit-operations)."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..literals import (TICKS_PER_SECONDS_STEP, Field, Frames, Seconds, format_literal, parse_literal,
                        resolve_position, resolve_source, resolve_span, source_literal, span_literal)
from ..geometry import shown_size
from ..media import Project, load_record
from ..schema.comp import CompFile
from ..ticks import TICKS_PER_SECOND, first_frame_at_or_after, parse_rate, round_half_up, ticks_per_frame
from .edit import Edit, _delta, _resolves, span_text


def move(project: Project, name: str, layer_id: str, by: str, expect: str | None = None) -> dict[str, Any]:
    """Move a layer in the comp: its start changes, and everything in layer time (keys,
    in and out points, markers) comes along."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    start = edit.start(layer)
    edit.set_start(layer, start + _delta(edit, by, start), given=by)
    return edit.save()


def trim(project: Project, name: str, layer_id: str, side: str, by: str, expect: str | None = None) -> dict[str, Any]:
    """Move a layer's in or out point by `by`; the start, the keys and the source stay. An in point that
    goes before the start takes the start with it (`Edit.begin_at`), and nothing else moves then either:
    more of the beginning is seen, as far as the source has it."""
    assert side in ("in", "out"), f"a trim moves the in or the out point, not {side!r}"
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    point = edit.start(layer) + edit.span(layer, side)
    moved = point + _delta(edit, by, point)
    if side == "in":
        _in_point(edit, layer, moved, by)
    else:
        edit.set_span(layer, side, moved - edit.start(layer), given=by)
    assert edit.span(layer, "in") <= edit.span(layer, "out"), f"{layer_id}: the trim puts in after out"
    return edit.save()


def _in_point(edit: Edit, layer: dict[str, Any], position: int, by: str) -> None:
    """Put a layer's in point at a comp position, its start with it when that is before the start."""
    if position < edit.start(layer):
        edit.begin_at(layer, position, by)
        _resolves(edit.project, edit)  # its source has what comes before
    else:
        edit.set_span(layer, "in", position - edit.start(layer), given=by)


def slip(project: Project, name: str, layer_id: str, by: str, expect: str | None = None) -> dict[str, Any]:
    """Move the content under a layer's fixed in and out points: its source start, or with
    time remapping the source time of every key, changes by `by` of source time (f: at the
    media's rate, or seconds)."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    rate = edit.media_rate(layer)
    literal = parse_literal(by, Field.STYLE)
    assert isinstance(literal, Frames | Seconds), f"a slip is in source frames or seconds, not {by}"
    amount = literal.count * ticks_per_frame(rate) if isinstance(literal, Frames) else literal.ticks
    if "source_start" in layer:
        edit.set_source(layer, resolve_source(parse_literal(layer["source_start"], Field.SOURCE_START), media_rate=rate) + amount)
    else:
        keys = layer["time"]["remap"]
        times = [resolve_source(parse_literal(key["v"], Field.SOURCE), media_rate=rate) + amount for key in keys]
        assert min(times) >= 0, (f"{layer_id}'s remap key at {keys[times.index(min(times))]['t']} would hold a time "
                                 f"{-min(times) / TICKS_PER_SECOND:.3f} s before its clip begins")
        for key, ticks in zip(keys, times):
            key["v"] = edit.source_text(layer, key["v"], ticks)
        edit.changes.append(f"{layer_id} remap keys moved by {by} of source")
    _resolves(project, edit)  # every frame it shows is still in the clip
    return edit.save()


def hit(project: Project, name: str, layer_id: str, moment: str, at: str, expect: str | None = None) -> dict[str, Any]:
    """Slip a footage layer so that its source moment `moment` (a source frame at the media's
    rate, or seconds) is what the comp shows at `at`: a landing, a clap, a glance, put on a
    beat. The comp frame is the one a cut at `at` lands on, the first at or after it, and
    the layer's in and out points stay; the source start is written in frames where its
    unit cannot hold the new one."""
    from ..comp import resolve

    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    assert layer["type"] == "footage", f"{layer_id} is not a footage layer"
    assert "source_start" in layer, (f"{layer_id} is time remapped, so it has no source start to slip: move the key that "
                                     f"holds {moment} to {at} (lungecuta op move-key), or put one there (lungecuta op key)")
    cut = lambda: next(c for c in resolve(project, CompFile.model_validate(edit.data)).cuts if c.layer.id == layer_id)
    shows = lambda one, start: replace(one, source_start=start).source_frame(frame)  # with that source start
    rate = edit.media_rate(layer)
    tick = ticks_per_frame(rate)
    wanted = resolve_source(parse_literal(moment, Field.SOURCE), media_rate=rate) // tick
    frame = first_frame_at_or_after(
        resolve_position(parse_literal(at, Field.POSITION), rate=edit.rate, grid=edit.grid), edit.rate)
    before = cut()
    assert before.first <= frame < before.end, (
        f"{at} is comp frame {frame}, and {layer_id} is on screen from {before.first} to {before.end - 1}")
    by = wanted - before.source_frame(frame)
    if by:
        old = layer["source_start"]
        moved = resolve_source(parse_literal(old, Field.SOURCE_START), media_rate=rate) + by * tick
        if old.startswith("f:") or moved % TICKS_PER_SECONDS_STEP:
            layer["source_start"] = f"f:{wanted - shows(before, 0)}"
        else:
            layer["source_start"] = format_literal(source_literal(moved, "s", media_rate=rate, start=True))
        edit.changes.append(f"{layer_id} source start moved {old} to {layer['source_start']}")
    assert cut().source_frame(frame) == wanted, f"{layer_id} shows source frame {cut().source_frame(frame)} at {at}, not {wanted}"
    edit.changes.append(f"{layer_id} shows source frame f:{wanted} at {at}, comp frame f:{frame}")
    return edit.save()


def roll(project: Project, name: str, left_id: str, right_id: str, by: str, expect: str | None = None) -> dict[str, Any]:
    """Move the cut between two adjacent layers: the left one's out point and the right
    one's in point move together."""
    edit = Edit.open(project, name, expect)
    left, right = edit.layer(left_id), edit.layer(right_id)
    cut = edit.start(left) + edit.span(left, "out")
    assert cut == edit.start(right) + edit.span(right, "in"), f"{left_id} and {right_id} do not meet at a cut"
    moved = cut + _delta(edit, by, cut)
    edit.set_span(left, "out", moved - edit.start(left), given=by)
    _in_point(edit, right, moved, by)
    for layer in (left, right):
        assert edit.span(layer, "in") <= edit.span(layer, "out"), f"{layer['id']}: the roll puts in after out"
    return edit.save()


def slide(project: Project, name: str, layer_id: str, by: str, expect: str | None = None) -> dict[str, Any]:
    """Slide a footage layer between its neighbours: it moves as a whole (its content and
    keys come along), the layer that ends where it began has its out point moved with it,
    and the one that begins where it ended has its in point moved with it, so no gap
    opens and nothing overlaps. One amount in ticks, counted from the layer's in point,
    moves all three, so the cuts stay exactly shared."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    assert layer["type"] == "footage", f"{layer_id} is not a footage layer"
    start = edit.start(layer)
    begins, ends = start + edit.span(layer, "in"), start + edit.span(layer, "out")
    delta = _delta(edit, by, begins)
    footage = [other for other in edit.data["layers"] if other["type"] == "footage" and other is not layer]
    before = [o for o in footage if edit.start(o) + edit.span(o, "out") == begins]
    after = [o for o in footage if edit.start(o) + edit.span(o, "in") == ends]
    assert before or after, f"{layer_id} meets no other footage layer at a cut; move it instead"
    for other in before:
        edit.set_span(other, "out", begins + delta - edit.start(other), given=by)
    for other in after:
        _in_point(edit, other, ends + delta, by)
    edit.set_start(layer, start + delta, given=by)
    for other in before + after:
        assert edit.span(other, "in") <= edit.span(other, "out"), f"{other['id']}: the slide puts its in after its out"
    _resolves(project, edit)
    return edit.save()


def ripple_delete(project: Project, name: str, layer_id: str, expect: str | None = None) -> dict[str, Any]:
    """Remove a layer and close the gap: every layer that starts at or after its out point
    moves earlier by its visible length."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    visible_in = edit.start(layer) + edit.span(layer, "in")
    visible_out = edit.start(layer) + edit.span(layer, "out")
    length = visible_out - visible_in
    edit.data["layers"] = [other for other in edit.data["layers"] if other["id"] != layer_id]
    edit.changes.append(f"{layer_id} removed")
    for other in edit.data["layers"]:
        if other["type"] == "audio" and edit.comp.beats and other["id"] in edit.comp.beats.from_layers:
            continue  # the music the grid comes from stays where it is
        if edit.start(other) + edit.span(other, "in") >= visible_out:
            edit.set_start(other, edit.start(other) - length)
    return edit.save()


def split(project: Project, name: str, layer_id: str, at: str, expect: str | None = None) -> dict[str, Any]:
    """Cut a layer in two at comp position `at`: the first part ends there and a copy
    starts there, both with the same start, source and keys, as After Effects' split does.
    The copy is named after the layer with the next free number (`shot.2`, then `shot.3`
    for the next split, never `shot.2.2`). How the layer begins stays with the first part and
    how it ends goes to the second (`_ends_go`), so a cut through a transition's own frames is
    refused. The comp shows what it did."""
    edit = Edit.open(project, name, expect)
    split_layer(edit, edit.layer(layer_id), at)
    _resolves(project, edit)
    return edit.save()


def split_layer(edit: Edit, layer: dict[str, Any], at: str) -> dict[str, Any]:
    """`split` on an open edit: the second part."""
    point = resolve_position(parse_literal(at, Field.POSITION), rate=edit.rate, grid=edit.grid)
    start = edit.start(layer)
    assert start + edit.span(layer, "in") < point < start + edit.span(layer, "out"), (
        f"{at} is not inside {layer['id']}'s visible range"
    )
    frame = first_frame_at_or_after(point, edit.rate)
    for first, end in _fading(edit, layer):
        assert not first < frame < end, (
            f"{at} is comp frame {frame}, inside a transition of {layer['id']} (frames {first} to {end - 1}), which "
            f"neither part would then have whole: cut at f:{first} or before, or at f:{end} or after")
    second = copy_of(edit, layer)
    edit.set_span(layer, "out", point - start, given=at)
    second["in"] = span_text(layer.get("in"), at, point - start, start, edit.rate, edit.grid,
                             frames_land=layer["type"] == "footage")
    _ends_go(edit, layer, second, at)
    edit.changes.append(f"{layer['id']} split at {at}: {second['id']} from {second['in']}")
    return second


def _fading(edit: Edit, layer: dict[str, Any]) -> list[tuple[int, int]]:
    """The comp frames each transition fades a layer over, the first and the one after the last."""
    from ..comp import resolve

    if not any(layer["id"] in transition["layers"] for transition in edit.data.get("transitions", [])):
        return []
    cuts = resolve(edit.project, CompFile.model_validate(edit.data)).cuts
    return [(first, end) for cut in cuts if cut.layer.id == layer["id"] for first, end, _, _ in cut.ramps]


def _ends_go(edit: Edit, layer: dict[str, Any], second: dict[str, Any], at: str) -> None:
    """At a cut through a layer nothing happens: its first part keeps the fade in of its sound and
    the transition it comes in by, its second takes the fade out and the one it leaves by."""
    for part, gone in ((layer, "fade_out"), (second, "fade_in")):
        part.pop(gone, None)  # a sound's own
        part.get("sound", {}).pop(gone, None)  # a clip's
    for transition in edit.data.get("transitions", []):
        if transition["layers"][0] == layer["id"] and transition["type"] != "fade_in":
            transition["layers"][0] = second["id"]
            edit.changes.append(f"the {transition['type'].replace('_', ' ')} of {layer['id']} is {second['id']}'s")


def copy_of(edit: Edit, layer: dict[str, Any]) -> dict[str, Any]:
    """A copy of a layer, put right above it and named after it with the next free number."""
    base = re.sub(r"\.\d+$", "", layer["id"])
    taken = {other["id"] for other in edit.data["layers"]}
    made = json.loads(json.dumps(layer)) | {
        "id": next(f"{base}.{k}" for k in range(2, 100000) if f"{base}.{k}" not in taken)}
    edit.data["layers"].insert(edit.data["layers"].index(layer) + 1, made)
    return made


def snap(project: Project, name: str, layer_id: str, expect: str | None = None) -> dict[str, Any]:
    """Put a layer's visible in and out points on the nearest beats of the grid, written as
    beat spans; the start stays."""
    edit = Edit.open(project, name, expect)
    assert edit.grid is not None, f"comp {name} has no beat grid"
    layer = edit.layer(layer_id)
    start = edit.start(layer)
    for side in ("in", "out"):
        point = start + edit.span(layer, side)
        nearest = min(edit.grid.times, key=lambda beat: abs(beat - point))
        assert nearest >= start, f"{layer_id}: the nearest beat to its {side} point is before its start"
        old = layer.get(side, "0s")
        layer[side] = format_literal(span_literal(nearest - start, "b", anchor=start, rate=edit.rate, grid=edit.grid))
        edit.changes.append(f"{layer_id} {side} point snapped {old} to {layer[side]} (from start)")
    assert edit.span(layer, "in") <= edit.span(layer, "out"), f"{layer_id}: snapping puts in after out"
    return edit.save()


SIZES = ("fit", "fill", "own")


def place(project: Project, name: str, media: str, at: str, size: str = "fit", length: str | None = None,
          source: str | None = None, to: str | None = None, expect: str | None = None,
          anchor: str | None = None, gain: float | None = None, fade_in: str | None = None,
          fade_out: str | None = None) -> dict[str, Any]:
    """Put media on the comp at position `at`, on top of the stack: from `source` (a source
    time: `f:` at the media's rate or seconds for footage, seconds for sound; its first
    frame or sample when absent), for `length` (a span from `at`, written as given), or up
    to the comp position `to` (written by `span_text`'s rule, as a split writes its cut),
    or as long as it lasts, cut off at the comp's end. The layer is named after the media (with
    `.2`, `.3` for more). Sound goes in as an audio layer at unity gain. Footage of another
    size is scaled to `fit` the comp (all of it seen, as Resolve's default for a mismatched
    resolution is), to `fill` it (no edge showing, cropped), or left at its `own` size; the
    scale is written out, never implied. Every frame the layer shows must be in the media.
    A photo goes in as a graphics layer of lungecuta's photo page (`_photo`). A sound's
    `anchor` is the point of it that lands on `at` (07-audio.md, SFX placement and
    Voice-over), and its `gain` (dB), `fade_in` and `fade_out` (spans) are the audio
    layer's own fields, so a sound is placed as it plays in one edit."""
    edit = Edit.open(project, name, expect)
    with edit.whole():
        _place(project, edit, media, at, size, length, source, to, anchor, gain, fade_in, fade_out)
        _resolves(project, edit)  # every frame it shows is in the media
        return edit.save()


# What `cut` takes for each shot, by the names `lungecuta op place` gives its options
SHOT_FIELDS = {"media", "at", "for", "to", "source", "size", "anchor", "gain", "fade_in", "fade_out"}


def cut(project: Project, name: str, shots: list[dict[str, Any]], expect: str | None = None) -> dict[str, Any]:
    """Place a list of shots in one edit, each as `place` places it (`media`, `at`, and
    `for` or `to`, with `source` and `size` if given), in order, so each later one goes on
    top: the comp is checked once and written once, or not at all if any shot fails."""
    assert shots, "a cut needs a shot"
    edit = Edit.open(project, name, expect)
    with edit.whole():
        for k, shot in enumerate(shots):
            assert set(shot) <= SHOT_FIELDS and {"media", "at"} <= set(shot), (
                f"shot {k}: {sorted(shot)}; a shot has media and at, and for or to, source and size ({sorted(SHOT_FIELDS)})")
            _place(project, edit, shot["media"], shot["at"], shot.get("size", "fit"), shot.get("for"), shot.get("source"),
                   shot.get("to"), shot.get("anchor"), shot.get("gain"), shot.get("fade_in"), shot.get("fade_out"))
        _resolves(project, edit)
        return edit.save()


def _place(project: Project, edit: Edit, media: str, at: str, size: str, length: str | None, source: str | None,
           to: str | None, anchor: str | None = None, gain: float | None = None, fade_in: str | None = None,
           fade_out: str | None = None) -> None:
    """`place` on an open edit."""
    assert size in SIZES, f"{size!r} is not a size ({', '.join(SIZES)})"
    record = load_record(project, media)
    assert record.excluded is None, (f"{media} is left out of the edit ({record.excluded.note}); "
                                     f"lungecuta exclude {media} --undo brings it back")
    assert anchor is None or record.wav is not None, f"{media} is not a sound: only a sound has an anchor"
    for value, option in ((gain, "a gain"), (fade_in, "a fade in"), (fade_out, "a fade out")):
        assert value is None or record.wav is not None, (
            f"{media} is not a sound: only a sound is placed with {option} (a clip's own sound: lungecuta op sound)")
    if record.image is not None:
        assert source is None, f"{media} is a photo: it has no source in point"
        return _photo(project, edit, media, at, size, length, to)
    layer_id = _free_id(edit, media)
    start = resolve_position(parse_literal(at, Field.POSITION), rate=edit.rate, grid=edit.grid)
    end = resolve_position(parse_literal(edit.data["end"], Field.POSITION), rate=edit.rate, grid=edit.grid)
    assert start < end, f"{at} is at or after the comp's end ({edit.data['end']})"
    sound = record.wav is not None
    if sound:
        seconds, media_rate = Fraction(record.wav.samples, record.wav.rate), None
    else:
        video = record.probe.video
        assert video is not None, f"{media} has neither video nor sound"
        media_rate = parse_rate(record.time.rate)
        seconds = Fraction(video.frames) / media_rate
    source = source or ("0s" if sound else "f:0")
    literal = parse_literal(source, Field.SOURCE_START)
    assert isinstance(literal, Seconds if sound else Frames | Seconds), (
        f"{media}'s source in point is a source time in {'seconds' if sound else 'frames or seconds'}, not {source}"
    )
    offset = Fraction(literal.ticks if isinstance(literal, Seconds) else literal.count * ticks_per_frame(media_rate),
                      TICKS_PER_SECOND)
    assert 0 <= offset < seconds, f"{media} has {float(seconds):.3f} s; it cannot start at {source}"
    assert length is None or to is None, "a layer runs for a length or up to a position, not both"
    if to is not None:
        out = _up_to(edit, to, start, frames_land=not sound)
    elif length is None:
        # As long as the media lasts, cut off at the comp's end: up to the comp's last frame,
        # counted as the comp counts frames, each time on the first frame at or after it.
        frames = min(int((seconds - offset) * edit.rate),
                     first_frame_at_or_after(end, edit.rate) - first_frame_at_or_after(start, edit.rate))
        out = f"f:{frames}"
    else:
        out = _length(edit, length, start)
    kind = "audio" if sound else "footage"
    layer = {"id": layer_id, "type": kind, "media": media, "start": at, "source_start": source, "out": out}
    if anchor is not None and anchor != "start":
        layer["anchor"] = anchor
    for key, value in (("gain", gain), ("fade_in", fade_in), ("fade_out", fade_out)):
        if value is not None:
            layer[key] = value
    if kind == "footage" and size != "own":
        shown = shown_size(record.probe.video.size, record.probe.video.rotation)
        comp_w, comp_h = edit.data["size"]
        ratios = (comp_w / shown[0], comp_h / shown[1])
        scale = min(ratios) if size == "fit" else max(ratios)
        if scale != 1:
            layer["transform"] = {"scale": round(scale, 6)}
    graphics = [k for k, other in enumerate(edit.data["layers"]) if other["type"] == "graphics"]
    # Footage goes under the graphics (they are top overlays); everything else on top.
    index = graphics[0] if graphics and layer["type"] == "footage" else len(edit.data["layers"])
    edit.data["layers"].insert(index, layer)
    edit.changes.append(f"{media} placed at {at} as {layer_id}, {out} long"
                        + (f", from {source}" if offset else "")
                        + (f", by its {anchor}" if "anchor" in layer else "")
                        + (f", at {gain:+g} dB" if gain is not None else "")
                        + (f", fading in over {fade_in}" if fade_in is not None else "")
                        + (f", fading out over {fade_out}" if fade_out is not None else "")
                        + (f", scaled {layer['transform']['scale']} to {size} the comp" if "transform" in layer else ""))


def _free_id(edit: Edit, base: str) -> str:
    """`base`, or `base.2`, `base.3` ... where it is taken."""
    taken = {layer["id"] for layer in edit.data["layers"]}
    return base if base not in taken else next(f"{base}.{k}" for k in range(2, 1000) if f"{base}.{k}" not in taken)


def graphic(project: Project, name: str, page: str, at: str, length: str | None = None,
            params: dict[str, Any] | None = None, to: str | None = None, expect: str | None = None) -> dict[str, Any]:
    """Put the web page `page` (`graphics/NAME.html`, 05-motion-graphics.md) on top of the
    comp at position `at` for `length` (a span, written as given) or up to position `to`,
    drawn in display space over everything, with `params` handed to the page. The layer is
    named after the page (with `.2`, `.3` for more)."""
    edit = Edit.open(project, name, expect)
    _graphic(project, edit, page, at, length, params, to, page.removeprefix("graphics/").removesuffix(".html"))
    _resolves(project, edit)
    return edit.save()


def _graphic(project: Project, edit: Edit, page: str, at: str, length: str | None, params: dict[str, Any] | None,
             to: str | None, named: str) -> None:
    """`graphic` on an open edit, the layer named `named`."""
    assert (length is None) != (to is None), "a graphic runs for a length or up to a position, one of the two"
    assert (project.directory / page).is_file(), f"{page} is not in the project"
    layer_id = _free_id(edit, named)
    start = resolve_position(parse_literal(at, Field.POSITION), rate=edit.rate, grid=edit.grid)
    out = _length(edit, length, start) if to is None else _up_to(edit, to, start, frames_land=True)
    layer = {"id": layer_id, "type": "graphics", "page": page, "space": "display", "start": at, "out": out}
    if params:
        layer["params"] = params
    edit.data["layers"].append(layer)
    edit.changes.append(f"{page} placed at {at} as {layer_id}, {out} long"
                        + (f", with {', '.join(sorted(params))}" if params else ""))


PHOTO_PAGE = "graphics/photo.html"  # lungecuta's page for a photo, written into a project that places one
PHOTO_FITS = {"fit": "contain", "fill": "cover", "own": "none"}  # place's sizes as the page's CSS object-fit


def params(project: Project, name: str, layer_id: str, given: dict[str, Any], expect: str | None = None) -> dict[str, Any]:
    """Change what a graphics layer's page is handed (a title's words, its size, its CSS): each of
    `given` replaces the param of its name, None takes it off, and the others stay."""
    edit = Edit.open(project, name, expect)
    layer = edit.layer(layer_id)
    assert layer["type"] == "graphics", f"{layer_id} is a {layer['type']} layer, and only a page has params"
    held = dict(layer.get("params", {}))
    said = lambda value: text if len(text := json.dumps(value, ensure_ascii=False)) <= 60 else text[:57] + "..."
    for key, value in given.items():
        if value is None:
            assert key in held, f"{layer_id} has no param {key!r} to take off; it has {', '.join(sorted(held)) or 'none'}"
            edit.changes.append(f"{layer_id} param {key} taken off (it was {said(held.pop(key))})")
        else:
            edit.changes.append(f"{layer_id} param {key} " + (f"changed from {said(held[key])} to" if key in held else "set to") + f" {said(value)}")
            held[key] = value
    layer["params"] = held
    _resolves(project, edit)
    return edit.save()


def _photo(project: Project, edit: Edit, media: str, at: str, size: str, length: str | None, to: str | None) -> None:
    """A photo placed: a graphics layer of lungecuta's photo page showing it, read where it
    lies, all of it seen (`fit`), filling the frame (`fill`) or at its own pixels (`own`).
    A photo has no length of its own, so it needs one. The page is written into
    `graphics/` the first time; one already there is the project's and is kept."""
    assert length is not None or to is not None, f"{media} is a photo: give how long it shows (--for or --to)"
    _own_page(edit, PHOTO_PAGE)
    _graphic(project, edit, PHOTO_PAGE, at, length, {"media": media, "fit": PHOTO_FITS[size]}, to, media)


def _own_page(edit: Edit, page: str) -> None:
    """lungecuta's own page, written into a project the first time it is placed."""
    path = edit.project.directory / page
    if not path.exists():
        edit.beside(path, (Path(__file__).resolve().parents[1] / "web" / path.name).read_text(encoding="utf-8"))


CAPTIONS_PAGE = "graphics/captions.html"  # lungecuta's captions page, written into a project that places captions
LINE_FIELDS = {"at", "to", "text", "class", "words"}


def captions(project: Project, name: str, lines: list[dict[str, Any]] | None, css: str,
             expect: str | None = None, voices: list[str] | None = None, by: str = "line") -> dict[str, Any]:
    """Put captions on top of the comp: one graphics layer of lungecuta's captions page,
    from the first line's `at` to the last line's `to` (comp positions), each line shown
    from its `at` to its `to`, with `text` (or `words`, each with its own `at`, for word by
    word) and an optional `class`; how they look is `css`, the page's stylesheet, given by
    whoever places them. In place of `lines`, `voices` names voice-over layers whose words
    become the lines (`_voice_lines`), one a voice-over line or, `by` sentence, one a
    sentence. The page is written into `graphics/` the first time; one already there is
    the project's and is kept."""
    assert (lines is None) != (voices is None), "captions take lines or voice-over layers, one of the two"
    assert css.strip(), "captions need their look: give --css (the stylesheet of the captions page)"
    edit = Edit.open(project, name, expect)
    if voices is not None:
        assert by in CAPTION_UNITS, f"{by!r} is not a caption unit ({', '.join(CAPTION_UNITS)})"
        assert voices, "give the voice-over layers to caption"
        lines = _voice_lines(edit, voices, by)
    assert lines, "captions need a line"
    at = lambda text: resolve_position(parse_literal(text, Field.POSITION), rate=edit.rate, grid=edit.grid)
    for k, line in enumerate(lines):
        assert set(line) <= LINE_FIELDS and {"at", "to"} <= set(line) and ("text" in line) != ("words" in line), (
            f"line {k}: {sorted(line)}; a line has at, to, and text or words (and class)")
        assert at(line["at"]) < at(line["to"]), f"line {k} ends at or before it starts ({line['at']} to {line['to']})"
    first = min(range(len(lines)), key=lambda k: at(lines[k]["at"]))
    last = max(range(len(lines)), key=lambda k: at(lines[k]["to"]))
    start = at(lines[first]["at"])
    seconds = lambda text: float(Fraction(at(text) - start, TICKS_PER_SECOND))
    shown = []
    for line in lines:
        item = {"from": seconds(line["at"]), "to": seconds(line["to"])}
        if "words" in line:
            assert all(set(w) == {"at", "text"} for w in line["words"]), "each word has at and text"
            item["words"] = [{"at": seconds(w["at"]), "text": w["text"]} for w in line["words"]]
        else:
            item["text"] = line["text"]
        if "class" in line:
            item["class"] = line["class"]
        shown.append(item)
    with edit.whole():
        _own_page(edit, CAPTIONS_PAGE)
        _graphic(project, edit, CAPTIONS_PAGE, lines[first]["at"], None, {"lines": shown, "css": css},
                 lines[last]["to"], "captions")
        edit.changes[-1] += f", {len(lines)} line{'s' if len(lines) != 1 else ''}"
        _resolves(project, edit)
        return edit.save()


CAPTION_UNITS = ("line", "sentence")
SENTENCE_ENDS = (".", "!", "?")  # the marks that end an English sentence


def _voice_lines(edit: Edit, layers: list[str], by: str) -> list[dict[str, Any]]:
    """Caption lines, in comp positions, of what voice-over `layers` say where the comp
    plays it (07-audio.md, Voice-over). A line runs from its first word's start to its last
    word's end. A word is the text between spaces, its marks with it, and is said where
    its first token begins. A voice-over line made with a `caption` shows that text whole,
    from its first word to its last."""
    from ..comp.resolve import spoken_tokens
    from ..schema.comp import AudioLayer

    def at(ticks: int) -> str:  # to the nearest 10 us, the finest seconds literal
        return format_literal(Seconds(round_half_up(Fraction(ticks, TICKS_PER_SECONDS_STEP)) * TICKS_PER_SECONDS_STEP))

    lines = []
    for layer_id in layers:
        layer = next((other for other in edit.comp.layers if other.id == layer_id), None)
        assert isinstance(layer, AudioLayer), f"comp {edit.name} has no audio layer {layer_id!r}"
        placed = spoken_tokens(edit.project, layer, edit.rate, edit.grid)
        said = [(start, end) for token, start, end in placed if token.word and end > start]
        assert said, f"layer {layer_id} plays none of its words"
        caption = load_record(edit.project, layer.media).speech.caption
        if caption is not None:
            lines.append({"at": at(said[0][0]), "to": at(said[-1][1]), "text": caption})
            continue
        words: list[list[tuple[Any, int, int]]] = [[]]
        for token, start, end in placed:
            words[-1].append((token, start, end))
            if token.space:
                words.append([])
        sentences: list[list[list[tuple[Any, int, int]]]] = [[]]
        for word in (w for w in words if w):
            sentences[-1].append(word)
            if by == "sentence" and "".join(token.text for token, _, _ in word).endswith(SENTENCE_ENDS):
                sentences.append([])
        for sentence in (s for s in sentences if any(t.word and e > b for w in s for t, b, e in w)):
            spoken = [(b, e) for w in sentence for t, b, e in w if t.word and e > b]
            lines.append({"at": at(spoken[0][0]), "to": at(spoken[-1][1]),
                          "words": [{"at": at(word[0][1]), "text": "".join(t.text for t, _, _ in word)}
                                    for word in sentence]})
    return lines


def _length(edit: Edit, length: str, start: int) -> str:
    """A layer's out point given as its length from `start`: written as given."""
    span = resolve_span(parse_literal(length, Field.LAYER), anchor=start, rate=edit.rate, grid=edit.grid)
    assert span > 0, f"a layer {length} long shows nothing"
    return length


def _up_to(edit: Edit, to: str, start: int, *, frames_land: bool) -> str:
    """A layer's out point given as the comp position it ends at, written as a span from
    `start` in the unit `to` was given in when that holds it, else (for a layer shown on
    frames) to the frame `to` lands on, as a split writes its cut."""
    point = resolve_position(parse_literal(to, Field.POSITION), rate=edit.rate, grid=edit.grid)
    assert point > start, f"{to} is not after the layer's start"
    return span_text(None, to, point - start, start, edit.rate, edit.grid, frames_land=frames_land)
