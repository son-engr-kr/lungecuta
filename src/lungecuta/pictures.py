"""What a viewer sees of a comp's layers (docs/design/11-craft.md, Reviewing an edit): which of
them makes the picture on a frame, and so where one shot ends and the next begins.

A layer is not a shot. An edit holds copies that only sound (a j-cut's), cut-outs and echoes
over their own shot, insets, and shots split in two that go on as one. `lungecuta review`,
`audio-check`, `op sfx --on cuts`, `lint` and the techniques that go on a cut all ask here, so
that a cut is the same thing to each of them."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .comp import Cut, Nest, Resolved
from .compose import transform_at
from .geometry import shown_size
from .ticks import ticks_per_frame

COVERS = 0.9  # a layer over this share of the frame makes the picture by itself
OPAQUE = 0.999  # the opacity from which nothing under a layer is seen
SAME_PLACE, SAME_SIZE, SAME_TURN = 0.01, 0.02, 1.0  # a layer that goes on after a split is framed as before it


@dataclass
class Shot:
    """A stretch [first, end) of comp frames in which one layer, or one set of them, makes
    the picture, and how it begins. One that goes on under another layer's name, as a shot
    split in two does, is one shot: it begins as `layers` and ends as `last`."""

    first: int
    end: int
    layers: tuple[str, ...]
    last: tuple[str, ...]
    join: str = "cut"  # cut, dissolve, dip, or what is put on the cut


def unseen(part: Cut | Nest) -> bool:
    """Whether a layer is never seen: its opacity is 0 all through, as that of the copies a
    j-cut and an l-cut sound with."""
    return part.placement is not None and all(value == (0,) for value in part.placement.opacity.values)


def spans(resolved: Resolved) -> dict[str, tuple[int, int]]:
    """When each footage and precomp layer has the picture: a dissolve's two change places in
    its middle, where the cut is."""
    out = {cut.layer.id: (cut.cut_frame, cut.end) for cut in resolved.cuts}
    out |= {nest.layer.id: (nest.first, nest.end) for nest in resolved.nests}
    for transition in resolved.comp.transitions:
        if transition.type == "dissolve":
            before, after = transition.layers
            out[before] = (out[before][0], out[after][0])
    return out


def fills(resolved: Resolved, part: Cut | Nest, index: int) -> bool:
    """Whether a layer alone is the picture on a frame: over nearly all of it, half opaque or
    more, whole, and not added to what is under it. Transitions do not count against it."""
    if part.layer.blend is not None or part.layer.masks:
        return False
    position, scale, opacity, anchor, rotation = transform_at(part.placement, resolved.rate, index)
    if opacity < 0.5:
        return False
    if part.placement is not None and part.placement.mirror:
        return True
    width, height = resolved.comp.size
    if isinstance(part, Cut):
        own = shown_size(part.record.probe.video.size, part.record.probe.video.rotation)
    else:
        own = part.resolved.comp.size
    if part.placement is None and tuple(own) == (width, height):
        return True
    x, y = np.meshgrid((np.arange(9) + 0.5) / 9 * width, (np.arange(9) + 0.5) / 9 * height)
    dx, dy, turn = x - position[0] * width, y - position[1] * height, math.radians(rotation)
    across, down = np.cos(turn) * dx + np.sin(turn) * dy, -np.sin(turn) * dx + np.cos(turn) * dy
    inside = (np.abs(across / (scale[0] * own[0]) + anchor[0] - 0.5) <= 0.5) \
        & (np.abs(down / (scale[1] * own[1]) + anchor[1] - 0.5) <= 0.5)
    return bool(inside.mean() >= COVERS)


def seen(resolved: Resolved, index: int) -> list[Cut | Nest]:
    """The footage and precomp layers seen on a frame, the lowest first: none under one that
    covers the whole frame and lets nothing through."""
    order = {layer.id: k for k, layer in enumerate(resolved.comp.layers)}
    on = sorted((part for part in (*resolved.cuts, *resolved.nests) if part.first <= index < part.end and not unseen(part)),
                key=lambda part: order[part.layer.id])
    for k in range(len(on) - 1, -1, -1):
        if fills(resolved, on[k], index) and transform_at(on[k].placement, resolved.rate, index)[2] >= OPAQUE:
            return on[k:]
    return on


def shown_by(part: Cut | Nest) -> tuple[str, str]:
    """What a layer shows: its clip, or its precomp."""
    return ("comp", part.layer.comp) if isinstance(part, Nest) else ("clip", part.record.key)


def copies(resolved: Resolved, name: str, index: int) -> list[str]:
    """The other layers seen on a frame that show what layer `name` shows: a cut-out, an echo,
    a clone, all one picture with it."""
    on = {part.layer.id: shown_by(part) for part in seen(resolved, index)}
    return [other for other, what in on.items() if other != name and what == on.get(name)]


def picture(resolved: Resolved, index: int, when: dict[str, tuple[int, int]] | None = None) -> tuple[str, ...]:
    """What makes the picture on a frame: the topmost layer that does so alone, else every
    layer seen there; a precomp's own picture inside it, as `precomp/layer`; with no footage and
    no precomp, the graphics. `when` is `spans(resolved)`, for one who asks for many frames."""
    when = when or spans(resolved)
    parts = {part.layer.id: part for part in (*resolved.cuts, *resolved.nests)}
    showing: list[str] = []
    for layer in reversed(resolved.comp.layers):
        if layer.id not in parts or not when[layer.id][0] <= index < when[layer.id][1] or unseen(parts[layer.id]):
            continue
        part, names = parts[layer.id], [layer.id]
        if isinstance(part, Nest):
            names = [f"{layer.id}/{name}" for name in picture(part.resolved, part.frame(index))] or names
        if fills(resolved, part, index):
            return tuple(names)
        showing += names
    return tuple(showing) or tuple(o.layer.id for o in resolved.overlays if o.first <= index < o.end)


def one_clip(resolved: Resolved, before: tuple[str, ...], after: tuple[str, ...]) -> tuple[Cut, Cut] | None:
    """The two layers either side of a cut, when each alone is the picture and both show one clip."""
    cuts = {cut.layer.id: cut for cut in resolved.cuts}
    if len(before) != 1 or len(after) != 1 or before[0] not in cuts or after[0] not in cuts:
        return None
    a, b = cuts[before[0]], cuts[after[0]]
    return (a, b) if a.record.key == b.record.key else None


def runs_on(resolved: Resolved, a: Cut, b: Cut, index: int) -> bool:
    """Whether the clip goes on at `index`, where `b` begins, from where `a` left it."""
    tick = ticks_per_frame(resolved.rate)
    now = b.source_at(index * tick)
    usual = max(abs(a.source_at(index * tick) - a.source_at((index - 1) * tick)),
                abs(b.source_at((index + 1) * tick) - now), ticks_per_frame(b.media_rate))
    return abs(now - a.source_at((index - 1) * tick)) <= 2 * usual


def closer(resolved: Resolved, a: Cut, b: Cut, index: int) -> float:
    """How much larger `b` shows the clip on frame `index` than `a` on the one before."""
    return transform_at(b.placement, resolved.rate, index)[1][0] / transform_at(a.placement, resolved.rate, index - 1)[1][0]


def _goes_on(resolved: Resolved, before: tuple[str, ...], after: tuple[str, ...], index: int) -> bool:
    """Whether the picture at `index` is the one before it going on under another layer's
    name: the same take from where it was, framed as it was."""
    pair = one_clip(resolved, before, after)
    if pair is None or not runs_on(resolved, *pair, index):
        return False
    (p, _, _, _, r), (q, _, _, _, u) = (transform_at(cut.placement, resolved.rate, frame)
                                        for cut, frame in zip(pair, (index - 1, index)))
    return max(abs(p[0] - q[0]), abs(p[1] - q[1])) < SAME_PLACE and abs(r - u) < SAME_TURN \
        and abs(math.log(closer(resolved, *pair, index))) < SAME_SIZE


def shots(resolved: Resolved) -> list[Shot]:
    """The comp's shots in order, from its first frame to its last; one with nothing on screen
    has no layers."""
    when, out = spans(resolved), []
    for index in range(resolved.end):
        made = picture(resolved, index, when)
        if out and (out[-1].last == made or _goes_on(resolved, out[-1].last, made, index)):
            out[-1].end, out[-1].last = index + 1, made
        else:
            out.append(Shot(index, index + 1, made, made))
    return out


def cuts(resolved: Resolved) -> list[Shot]:
    """The cuts a viewer sees, each as the shot it goes to: every shot after the comp's first
    frame that footage or a precomp makes. A page over nothing is no cut here."""
    pages = {overlay.layer.id for overlay in resolved.overlays}
    return [shot for shot in shots(resolved) if shot.first > 0 and shot.layers and not pages & set(shot.layers)]
