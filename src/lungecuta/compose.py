"""How a comp frame is made, for renders, checks, stills of a comp and the preview: each
footage layer's source frames decoded, brought into the working space, blended, oriented
and graded (`shown`), placed by its transform and cut by its masks (`in_comp`); precomps
made the same way and placed as footage is; graphics under footage through the inverse
output view; the stack composited in the working space, then the output view, then the
top graphics on display-encoded values (`finish`; docs/design/01-architecture.md,
03-project-format.md). Each comp frame shows the source frame whose interval holds its
source time (D12, *proposed*).
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import NamedTuple

import numpy as np

from . import color, flow, fx, grade, graphics, mattes, overlays
from .comp import Cut, Nest, Overlay, Placement, Resolved
from .decode import frame_rgb, raw_span, read_raw
from .geometry import mask_alpha, oriented, place, place_mean
from .media import Project
from .parallel import MEMORY, in_order
from .ticks import ticks_per_frame

IDENTITY = ((0.5, 0.5), (1.0, 1.0), 1.0, (0.5, 0.5), 0.0)  # position, scale, opacity, anchor, rotation


def _cut_frames(project: Project, cut: Cut) -> Iterator[list[tuple[bytes, float]]]:
    """For each comp frame of a cut, in order, the raw source frames it shows (in the
    decoder's own format) with their weights, each the frame a seek to it shows (`still`,
    `verify`). When the source never goes back, one decode from the first frame needed
    gives them (`raw_span`), keeping the frames still to be shown; a layer that plays
    backwards is read by a seek per frame."""
    from .media import original

    video = cut.record.probe.video
    path = original(project, cut.record)
    if not cut.forwards:
        for frame in range(cut.first, cut.end):
            yield [(read_raw(path, index, rate=cut.media_rate, size=video.size, pix_fmt=video.pix_fmt), weight)
                   for index, weight in cut.samples(frame)]
        return
    first, last = cut.source_frames
    with _closing(raw_span(path, first, last, rate=cut.media_rate, size=video.size, pix_fmt=video.pix_fmt)) as span:
        held: dict[int, bytes] = {}
        decoded = first - 1
        for frame in range(cut.first, cut.end):
            wanted = cut.samples(frame)
            while decoded < wanted[-1][0]:
                decoded += 1
                held[decoded] = next(span)
            yield [(held[index], weight) for index, weight in wanted]
            for index in [k for k in held if k < wanted[0][0]]:
                del held[index]
        assert next(span, None) is None, f"layer {cut.layer.id}: the decode had frames left"


def _linear(project: Project):
    """The processors from the working space to its linear light and back."""
    settings = project.file.color
    return (color.cpu_processor(settings.config, settings.working, settings.linear),
            color.cpu_processor(settings.config, settings.linear, settings.working))


def blended(project: Project, frames: Iterable[tuple[np.ndarray, float]], threads: int | None = None) -> np.ndarray:
    """Working-space frames mixed by weight in linear light, where frame interpolation
    averages (04-color.md), taken one at a time; one frame comes back as it is."""
    to_linear, back = _linear(project)
    frames = iter(frames)
    held = next(frames)
    total = None
    for following in frames:
        for frame, weight in ((held, following) if total is None else (following,)):
            linear = np.ascontiguousarray(frame)
            color.apply(to_linear, linear, threads)
            linear *= np.float32(weight)
            total = linear if total is None else np.add(total, linear, out=total)
    if total is None:
        return held[0]
    color.apply(back, total, threads)
    return total


def lit(project: Project, frame: np.ndarray, stops: float, threads: int | None = None) -> np.ndarray:
    """A working-space frame with its light raised by `stops`: a style's exposure track."""
    if stops == 0:
        return frame
    to_linear, back = _linear(project)
    linear = np.ascontiguousarray(frame.copy())
    color.apply(to_linear, linear, threads)
    linear *= np.float32(2 ** stops)
    color.apply(back, linear, threads)
    return linear


class Picture(NamedTuple):
    """A footage layer's frame as shown, in the working space, and the mattes found in it
    that the layer's masks cut it by."""

    frame: np.ndarray
    mattes: dict[str, np.ndarray]


def shown(project: Project, cut: Cut, index: int, sources: Iterable[tuple[np.ndarray, float]],
          threads: int | None = None) -> Picture:
    """A layer's picture on comp frame `index`, from its source frames in the working space
    with their weights (`cut.samples`): blended, or with flow the frames made between them,
    rotated as the file says, the mattes it needs found, and through the layer's grade.
    Renders, checks and the preview all come through here."""
    with ExitStack() as stack:
        if cut.retime == "flow":  # closed whatever happens: it holds one of the few places flow has
            sources = stack.enter_context(_closing(flow.tweened(
                cut, index, (frame for frame, _ in sources), flow.Fold(*_linear(project), threads))))
        mixed = blended(project, sources, threads)
    # oriented first, so a grade's windows sit in the frame as shown (the operations are
    # per pixel and do not care)
    frame = np.ascontiguousarray(oriented(mixed, cut.record.probe.video.rotation))
    found = mattes.found(project, mattes.shapes(project, cut.layer), frame, threads)
    return Picture(grade.apply(project, cut.layer.grade, frame, threads, found), found)


def _all_overlays(resolved: Resolved, prefix: str = "") -> list[tuple[str, Overlay, tuple[int, int]]]:
    """Every graphics layer of a comp and of its precomps, by its path of layer ids from the
    comp down (`title`, `card/title`), with the size of the comp it is drawn in."""
    out = [(prefix + overlay.layer.id, overlay, tuple(resolved.comp.size)) for overlay in resolved.overlays]
    for nest in resolved.nests:
        out += _all_overlays(nest.resolved, f"{prefix}{nest.layer.id}/")
    return out


@contextmanager
def overlay_pages(project: Project, resolved: Resolved, indices: Iterable[int]) -> Iterator[dict]:
    """Every graphics layer's captures, precomps' included, by path, holding each page time
    comp frames `indices` show: kept in the cache, the missing ones captured first
    (overlays.py), and those of the frames a datamosh makes them from (`fx.Plan.needs`).
    A context manager, as the open pages it stands for were."""
    yield overlays.captures(project, resolved, fx.Plan(resolved).needs(indices))


def photo_keys(resolved: Resolved) -> set[str]:
    """The photos the comp's graphics layers show, precomps' included."""
    return {overlay.layer.params["media"] for _, overlay, _ in _all_overlays(resolved) if "media" in overlay.layer.params}


def photos_of(project: Project, overlay) -> dict[str, Path]:
    """The photo a graphics layer's page shows (its `media` parameter), checked unchanged."""
    from .media import photo_file

    key = overlay.layer.params.get("media")
    return {} if key is None else {key: photo_file(project, key)}


Shots = list[tuple[int, bytes]]  # a graphics layer's captures for one comp frame: (comp ticks, PNG)


def page_layer(project: Project, overlay: Overlay, shots: Shots, comp: tuple[int, int], threads: int | None, *,
               inline: bool) -> tuple[np.ndarray, np.ndarray]:
    """A graphics layer on one comp frame, premultiplied, with its alpha. Each capture holds
    straight 8-bit codes; under footage (`inline`) it is brought into the working space
    through the inverse of the output view (01-architecture.md, Where display-referred
    layers enter). Each is placed by the layer's transform at its time and cut by its masks,
    as footage is, and with motion blur the captures are averaged: in linear light under
    footage, as footage's samples are, and on display-encoded values on top, where the page
    is composited (*proposed*). A plain layer is its capture as it is."""
    settings = project.file.color
    size = (int(comp[0] * overlay.resolution), int(comp[1] * overlay.resolution))
    into = color.inverse_view_processor(settings.config, settings.working, settings.display, settings.view)
    if overlay.plain:
        ((_, png),) = shots
        rgb, alpha = graphics.straight(png, size)
        if inline and alpha.any():  # a page empty on this frame needs no colour work
            color.apply(into, rgb, threads)
        return rgb * alpha, alpha
    linear = inline and len(shots) > 1
    mask = mask_alpha(overlay.layer.masks, size) if overlay.layer.masks else None
    total = cover = None
    for ticks, png in shots:
        rgb, alpha = graphics.straight(png, size)
        empty = not alpha.any()
        if inline and not empty:
            color.apply(into, rgb, threads)
        if linear and not empty:
            color.apply(color.cpu_processor(settings.config, settings.working, settings.linear), rgb, threads)
        position, scale, opacity, anchor, rotation = (IDENTITY if overlay.placement is None
                                                      else transform_ticks(overlay.placement, ticks))
        r = float(overlay.resolution)  # the capture's pixels are 1 / r of a layer pixel
        placed, shown = place(rgb, comp, position=position, anchor=anchor, scale=(scale[0] / r, scale[1] / r),
                              rotation=rotation, mask=alpha if mask is None else alpha * mask)
        placed, shown = placed * np.float32(opacity), shown * np.float32(opacity)
        total = placed if total is None else total + placed
        cover = shown if cover is None else cover + shown
    total /= np.float32(len(shots))
    cover /= np.float32(len(shots))
    if linear:
        straight = np.ascontiguousarray(np.divide(total, cover, out=np.zeros_like(total), where=cover > 0))
        color.apply(color.cpu_processor(settings.config, settings.linear, settings.working), straight, threads)
        total = straight * cover
    return np.ascontiguousarray(total, dtype=np.float32), np.ascontiguousarray(cover, dtype=np.float32)


class Laid(NamedTuple):
    """A layer placed on its comp's canvas: premultiplied in the working space, with its
    coverage, and how it meets what is under it (over it, or `add`)."""

    colour: np.ndarray
    alpha: np.ndarray | float
    blend: str | None = None


def finish(project: Project, resolved: Resolved, index: int, footage: dict[str, tuple], captures: dict[str, Shots],
           threads: int | None = None, alpha: bool = False) -> np.ndarray:
    """Comp frame `index` from its footage layers (placed, premultiplied, in the working
    space) and its graphics captures: everything below the top run of graphics composited
    in stack order in the working space, graphics under footage through the inverse view;
    then the output view; then the top graphics over it on display-encoded values."""
    settings = project.file.color
    comp = tuple(resolved.comp.size)
    overlays = {overlay.layer.id: overlay for overlay in resolved.overlays}
    nests = {nest.layer.id: nest for nest in resolved.nests_at(index)}
    layers = []
    for layer in resolved.comp.layers:
        if layer.id in footage:
            placed = footage[layer.id]
        elif layer.id in nests:
            placed = _nested(project, nests[layer.id], index, comp, captures, threads, f"{layer.id}/")
        elif layer.id in captures and not overlays[layer.id].top:
            placed = page_layer(project, overlays[layer.id], captures[layer.id], comp, threads, inline=True)
        else:
            continue
        layers.append(Laid(*placed, layer.blend))
    view = color.view_processor(settings.config, settings.working, settings.display, settings.view)
    if not alpha:
        frame = composite(layers, comp, project, threads)
        color.apply(view, frame, threads)
        for overlay in resolved.overlays:
            if overlay.top and overlay.layer.id in captures:
                # on display-encoded values, as the browser composites: a display-referred layer's codes
                # are the deliverable's (04-color.md, Graphics), within a code of the live page (Phase 1 spike)
                page, page_alpha = page_layer(project, overlay, captures[overlay.layer.id], comp, threads, inline=False)
                frame = np.ascontiguousarray(page + frame * (1 - page_alpha), dtype=np.float32)
        return frame
    # With alpha: the output view on straight colour (a colour transform of premultiplied
    # values is wrong wherever the coverage is partial), and the top graphics composited
    # over it straight, as image tools composite two straight layers.
    premultiplied, cover = composite_alpha(layers, comp, project, threads)
    frame = np.ascontiguousarray(np.divide(premultiplied, cover, out=np.zeros_like(premultiplied), where=cover > 0))
    color.apply(view, frame, threads)
    for overlay in resolved.overlays:
        if overlay.top and overlay.layer.id in captures:
            page, page_alpha = page_layer(project, overlay, captures[overlay.layer.id], comp, threads, inline=False)
            total = page_alpha + cover * (1 - page_alpha)
            mixed = page + frame * cover * (1 - page_alpha)
            frame = np.divide(mixed, total, out=np.zeros_like(mixed), where=total > 0)
            cover = total
    return np.ascontiguousarray(np.concatenate([frame, cover], axis=2), dtype=np.float32)


def layer_frame(project: Project, cut: Cut, index: int, threads: int | None = None) -> Picture:
    """A footage layer's picture as shown on comp frame `index`, in the working space, before
    it is placed: its source frames read one at a time (no streaming decode), through the
    input transform, and `shown`."""
    from .still import open_clip

    clip = open_clip(project, cut.record)

    def sources() -> Iterator[tuple[np.ndarray, float]]:
        for source, weight in cut.samples(index):
            decoded = clip.read(source)
            color.apply(clip.into, decoded, threads)
            yield decoded, weight

    return shown(project, cut, index, sources(), threads)


def footage_at(project: Project, resolved: Resolved, index: int, threads: int | None = None) -> dict[str, tuple]:
    """Comp frame `index`'s footage layers, placed: what checks, stills of a comp and
    precomps use."""
    size = tuple(resolved.comp.size)
    return {cut.layer.id: in_comp(project, cut, index, layer_frame(project, cut, index, threads), size)
            for cut in resolved.stack(index)}


def working_frame(project: Project, resolved: Resolved, index: int, captures: dict[str, Shots],
                  threads: int | None = None, prefix: str = "") -> tuple[np.ndarray, np.ndarray]:
    """A precomp's frame `index` in the working space, premultiplied, with its coverage:
    its footage, its own precomps, and its graphics, which all enter through the inverse
    view, since inside a precomp they are never the top of the final stack (D15)."""
    size = tuple(resolved.comp.size)
    footage = footage_at(project, resolved, index, threads)
    nests = {nest.layer.id: nest for nest in resolved.nests_at(index)}
    overlays = {overlay.layer.id: overlay for overlay in resolved.overlays}
    layers = []
    for layer in resolved.comp.layers:
        if layer.id in footage:
            placed = footage[layer.id]
        elif layer.id in nests:
            placed = _nested(project, nests[layer.id], index, size, captures, threads, f"{prefix}{layer.id}/")
        elif prefix + layer.id in captures:
            placed = page_layer(project, overlays[layer.id], captures[prefix + layer.id], size, threads, inline=True)
        else:
            continue
        layers.append(Laid(*placed, layer.blend))
    return composite_alpha(layers, size, project, threads)


def _nested(project: Project, nest: Nest, index: int, comp: tuple[int, int], captures: dict[str, Shots],
            threads: int | None, prefix: str) -> tuple[np.ndarray, np.ndarray]:
    """A precomp layer on comp frame `index`: the precomp's frame, transparent where it has
    nothing, placed and masked as footage is."""
    assert not nest.resolved.comp.effects, (
        f"precomp {nest.layer.comp} has picture effects, which are applied to a comp's own render only so far")
    premultiplied, cover = working_frame(project, nest.resolved, nest.frame(index), captures, threads, prefix)
    return placed_nest(project, nest, index, premultiplied, cover, comp, threads=threads)


def placed_nest(project: Project, nest: Nest, index: int, premultiplied: np.ndarray, cover: np.ndarray,
                canvas: tuple[int, int], factor: tuple[float, float] = (1.0, 1.0),
                threads: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """A precomp's frame placed on the canvas by its layer's transform, styles, motion blur and
    masks, premultiplied, with its alpha; `factor` scales it on the canvas (the editor's preview)."""
    straight = np.ascontiguousarray(np.divide(premultiplied, cover, out=np.zeros_like(premultiplied), where=cover > 0))
    mask = cover
    if nest.layer.masks:
        found = mattes.found(project, mattes.shapes(project, nest.layer), premultiplied, threads)
        mask = cover * mask_alpha(nest.layer.masks, cover.shape[1::-1], found)
    return _over_shutter(project, nest, index, straight, mask, canvas, factor, threads)


def transform_at(placement: Placement | None, rate, index: int) -> tuple:
    """A layer's position, scale, opacity, anchor and rotation on comp frame `index`; a
    layer without a transform sits at its own size in the middle, as in After Effects."""
    if placement is None:
        return IDENTITY
    ticks = index * ticks_per_frame(rate)
    position, scale, opacity = placement.at(ticks)
    return position, scale, opacity, placement.anchor, placement.rotation_at(ticks)


def transform_ticks(placement: Placement, ticks: int) -> tuple:
    position, scale, opacity = placement.at(ticks)
    return position, scale, opacity, placement.anchor, placement.rotation_at(ticks)


def _corners(placement: Placement, ticks: int, layer: tuple[int, int], canvas: tuple[int, int],
             factor: tuple[float, float]) -> np.ndarray:
    """The layer frame's four corners on the canvas at `ticks`, in canvas pixels."""
    position, scale, _, anchor, rotation = transform_ticks(placement, ticks)
    turn = math.radians(rotation)
    cos, sin = math.cos(turn), math.sin(turn)
    out = []
    for lx, ly in ((0, 0), (layer[0], 0), (layer[0], layer[1]), (0, layer[1])):
        dx, dy = (lx - anchor[0] * layer[0]) * scale[0] * factor[0], (ly - anchor[1] * layer[1]) * scale[1] * factor[1]
        out.append((position[0] * canvas[0] + cos * dx - sin * dy, position[1] * canvas[1] + sin * dx + cos * dy))
    return np.array(out)


def shutter_times(cut: Cut | Overlay | Nest, index: int, layer: tuple[int, int], canvas: tuple[int, int],
                  factor: tuple[float, float] = (1.0, 1.0), at_least: int = 1) -> list[int]:
    """The times (ticks) a layer is placed at for comp frame `index`: its own time without
    motion blur, else spread over the shutter `[t, t + shutter]` (06-editing.md) at the
    middles of equal parts, one part for every pixel its corners travel on the canvas, so
    neighbouring samples are at most a pixel apart, and `at_least` parts. The path is
    measured on a polyline whose segments are halved until there are at least as many as
    pixels it is long."""
    tick = ticks_per_frame(cut.comp_rate)
    start = index * tick
    degrees = cut.shutter_deg(start)
    if degrees <= 0 or (cut.placement is None and at_least == 1):
        return [start]
    span = degrees / 360 * tick
    if cut.placement is None:
        return [round(start + span * (k + 0.5) / at_least) for k in range(at_least)]
    segments = 1
    while True:
        points = np.array([_corners(cut.placement, round(start + span * k / segments), layer, canvas, factor)
                           for k in range(segments + 1)])
        length = float(np.linalg.norm(np.diff(points, axis=0), axis=2).sum(axis=0).max())
        if segments >= length:
            break
        segments *= 2
    count = max(at_least, math.ceil(length))
    return [round(start + span * (k + 0.5) / count) for k in range(count)]


def placed_layer(project: Project, cut: Cut, index: int, frame: np.ndarray, canvas: tuple[int, int],
                 factor: tuple[float, float] = (1.0, 1.0), threads: int | None = None,
                 found: dict[str, np.ndarray] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """A layer's frame (working space, as shown) placed on the canvas by its transform,
    premultiplied, with its alpha (its own opacity included, a transition's not). With
    motion blur, placed at every `shutter_times` and averaged in linear light, weighted by
    coverage: the mean of the premultiplied linear samples over the mean coverage, back in
    the working space. A style's exposure is the frame's own, one value over its shutter.
    `factor` scales the layer on the canvas (the editor's preview); `found` holds the
    mattes its masks name."""
    mask = mask_alpha(cut.layer.masks, (frame.shape[1], frame.shape[0]), found) if cut.layer.masks else None
    return _over_shutter(project, cut, index, frame, mask, canvas, factor, threads)


def _over_shutter(project: Project, item: Cut | Nest, index: int, frame: np.ndarray, mask: np.ndarray | None,
                  canvas: tuple[int, int], factor: tuple[float, float], threads: int | None) -> tuple[np.ndarray, np.ndarray]:
    """A frame of a footage or a precomp layer, cut by `mask`, placed as `placed_layer` says."""
    mirror = False
    if item.placement is not None:
        mirror = item.placement.mirror
        frame = lit(project, frame, item.placement.exposure_at(index * ticks_per_frame(item.comp_rate)), threads)
    if item.placement is None:
        samples = [IDENTITY]
    else:
        samples = [transform_ticks(item.placement, ticks)
                   for ticks in shutter_times(item, index, (frame.shape[1], frame.shape[0]), canvas, factor)]
    if len(samples) == 1:
        position, scale, opacity, anchor, rotation = samples[0]
        placed, alpha = place(frame, canvas, position=position, anchor=anchor, scale=(scale[0] * factor[0], scale[1] * factor[1]),
                              rotation=rotation, mask=mask, mirror=mirror)
        return placed * np.float32(opacity), alpha * np.float32(opacity)
    settings = project.file.color
    linear = np.ascontiguousarray(frame.copy())
    color.apply(color.cpu_processor(settings.config, settings.working, settings.linear), linear, threads)
    total, cover = place_mean(linear, canvas, [(position, (scale[0] * factor[0], scale[1] * factor[1]), opacity, anchor, rotation)
                                               for position, scale, opacity, anchor, rotation in samples],
                              mask=mask, mirror=mirror)
    straight = np.ascontiguousarray(np.divide(total, cover, out=np.zeros_like(total), where=cover > 0))
    color.apply(color.cpu_processor(settings.config, settings.linear, settings.working), straight, threads)
    return np.ascontiguousarray(straight * cover, dtype=np.float32), cover


def in_comp(project: Project, cut: Cut, index: int, picture: Picture,
            comp: tuple[int, int]) -> tuple[np.ndarray, np.ndarray | float]:
    """A layer's picture (as shown, after rotation) placed in the comp: by its
    transform at comp frame `index` (over its shutter, with motion blur), or at its own size
    in the middle when it has none, cut by its masks. Returns it premultiplied by its alpha
    (opacity and transitions included) and that alpha."""
    working, found = picture
    height, width, _ = working.shape
    faded = cut.opacity_at(index)
    if cut.placement is None and (width, height) == comp and not cut.layer.masks:
        return (working, 1.0) if faded == 1.0 else (working * np.float32(faded), faded)
    placed, alpha = placed_layer(project, cut, index, working, comp, found=found)
    return placed * np.float32(faded), alpha * np.float32(faded)


def composite(layers: list[tuple], comp: tuple[int, int], project: Project | None = None,
              threads: int | None = None) -> np.ndarray:
    """Premultiplied layers (`Laid`), bottom first, each over what is below it, on black, in
    the working space (DaVinci Intermediate by default, where Resolve composites; 04-color.md)."""
    return composite_alpha(layers, comp, project, threads)[0]


def composite_alpha(layers: list[tuple], comp: tuple[int, int], project: Project | None = None,
                    threads: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """`composite`, and the coverage of the result (HxWx1): over transparent rather than
    black, which is the same colour premultiplied. An added layer needs `project`, whose
    working space it is added in the linear light of."""
    width, height = comp
    canvas = np.zeros((height, width, 3), np.float32)
    cover = np.zeros((height, width, 1), np.float32)
    for premultiplied, alpha, blend in (Laid(*layer) for layer in layers):
        if blend == "add":
            canvas, cover = _added(project, canvas, cover, premultiplied, alpha, threads)
        elif isinstance(alpha, float) and alpha == 1.0:
            canvas, cover = premultiplied.copy(), np.ones_like(cover)
        else:
            canvas = premultiplied + canvas * (1 - alpha)
            cover = alpha + cover * (1 - alpha)
    return np.ascontiguousarray(canvas, dtype=np.float32), np.ascontiguousarray(cover, dtype=np.float32)


def _added(project: Project, canvas: np.ndarray, cover: np.ndarray, colour: np.ndarray, alpha: np.ndarray | float,
           threads: int | None) -> tuple[np.ndarray, np.ndarray]:
    """A layer's light added to what is under it, as two exposures of one frame add: each
    one's linear light by its coverage, and the coverage of both, at most whole (the sum
    CSS's `plus-lighter` takes, in linear light rather than on codes)."""
    to_linear, back = _linear(project)

    def light(premultiplied: np.ndarray, by: np.ndarray) -> np.ndarray:
        straight = np.ascontiguousarray(np.divide(premultiplied, by, out=np.zeros_like(premultiplied), where=by > 0))
        color.apply(to_linear, straight, threads)
        return straight * by

    alpha = np.broadcast_to(np.float32(alpha), cover.shape)
    total = light(canvas, cover) + light(colour, alpha)
    both = np.minimum(cover + alpha, 1)
    straight = np.ascontiguousarray(np.divide(total, both, out=np.zeros_like(total), where=both > 0), dtype=np.float32)
    color.apply(back, straight, threads)
    return straight * both, both


def raw_layers(project: Project, resolved: Resolved) -> Iterator[list[tuple[Cut, list[tuple[bytes, float]]]]]:
    """For every comp frame in order, its visible footage layers (bottom first) with the
    raw frame each shows; each layer's frames come from one decoder, opened at its first."""
    decoders: dict[str, Iterator[bytes]] = {}
    with ExitStack() as stack:
        for index in range(resolved.end):
            raws = []
            for cut in resolved.stack(index):
                if cut.layer.id not in decoders:
                    decoders[cut.layer.id] = stack.enter_context(_closing(_cut_frames(project, cut)))
                raws.append((cut, next(decoders[cut.layer.id])))
            for cut in resolved.cuts:
                if cut.end == index + 1 and cut.layer.id in decoders:
                    assert next(decoders.pop(cut.layer.id), None) is None, f"layer {cut.layer.id} had frames left"
            yield raws


def compose(project: Project, resolved: Resolved, index: int, raws: list[tuple[Cut, list]],
            captures: dict[str, Shots], threads: int | None = None, alpha: bool = False) -> np.ndarray:
    """Comp frame `index` from its layers' raw frames and its graphics' captures: each
    footage frame decoded, through its input transform and its layer's grade, placed, and
    the whole stack finished as `finish` does."""
    settings = project.file.color
    comp = tuple(resolved.comp.size)
    footage = {}
    for cut, sources in raws:
        video = cut.record.probe.video
        into = color.input_processor(settings, cut.record.color.space)

        def working(cut=cut, sources=sources, video=video, into=into) -> Iterator[tuple[np.ndarray, float]]:
            for data, weight in sources:
                decoded = frame_rgb(data, video.size, pix_fmt=video.pix_fmt, chroma_location=video.chroma_location,
                                    matrix=cut.record.color.matrix, range_=cut.record.color.range)
                color.apply(into, decoded, threads)
                yield decoded, weight

        footage[cut.layer.id] = in_comp(project, cut, index, shown(project, cut, index, working(), threads), comp)
    return finish(project, resolved, index, footage, captures, threads, alpha)


captured = overlays.captured


@contextmanager
def _closing(generator: Iterator):
    try:
        yield generator
    finally:
        generator.close()


# What each layer on screen adds to a comp frame in the making, in bytes: so many for every pixel of the
# canvas it is placed on, and so many for every pixel of its own picture (bench/render_memory.py).
CANVAS_BYTES, OWN_BYTES = 14, 20
# What finding a matte takes for every pixel of the picture it is found in: once a frame, whose layers are
# made one after another.
MATTE_BYTES = 20
# What the comp frames in the making take together, at most: a memory budget, not a measured figure.
FRAMES_BYTES = MEMORY // 4


def holding(project: Project, resolved: Resolved) -> Callable[[int], int]:
    """About how many bytes a comp frame takes while it is made, by its index."""
    canvas = math.prod(resolved.comp.size)

    def takes(size: tuple[int, int], layer=None) -> tuple[int, int]:
        """What a layer adds, and what the matte found in it takes meanwhile."""
        own = math.prod(size)
        matted = layer is not None and mattes.shapes(project, layer)
        return CANVAS_BYTES * canvas + OWN_BYTES * own, MATTE_BYTES * own if matted else 0

    layers = [(cut, *takes(cut.record.probe.video.size, cut.layer)) for cut in resolved.cuts]
    layers += [(nest, *takes(nest.resolved.comp.size, nest.layer)) for nest in resolved.nests]
    layers += [(overlay, *takes(resolved.comp.size)) for overlay in resolved.overlays]
    inside = [(nest, holding(project, nest.resolved)) for nest in resolved.nests]

    def frame(index: int) -> int:
        shown = [(own, matte) for layer, own, matte in layers if layer.first <= index < layer.end]
        return (sum(own for own, _ in shown) + max((matte for _, matte in shown), default=0)
                + sum(within(nest.frame(index)) for nest, within in inside if nest.first <= index < nest.end))

    return frame


def at_once(project: Project, resolved: Resolved, indices: Iterable[int], most: int) -> int:
    """How many of comp frames `indices` are made at a time: `most`, fewer when the heaviest
    would take more than FRAMES_BYTES together, and one at least."""
    heaviest = max(map(holding(project, resolved), indices), default=0)
    return max(1, min(most, FRAMES_BYTES // max(heaviest, 1)))


# Comp frames sampled at once by `frames_at` and `lungecuta verify`: each mostly waits on ffmpeg
# seeking into the originals (bench/verify_cost.py, bench/RESULTS.md).
FRAMES_AT_ONCE = 4


def frames_at(project: Project, resolved: Resolved, indices: Iterable[int], pages: dict, *,
              threads: int | None = None, alpha: bool = False) -> Iterator[np.ndarray]:
    """Comp frames `indices`, in order, as `frame_at` makes them, FRAMES_AT_ONCE at a time or
    as many as fit (`at_once`). `pages` hold the graphics captures of every one of them (`overlay_pages`)."""
    indices = list(indices)
    workers = at_once(project, resolved, indices, FRAMES_AT_ONCE)

    def made(index: int) -> np.ndarray:
        return finished(project, resolved, index, pages, threads, alpha)

    return in_order(made, ((index,) for index in indices), workers=workers, ahead=workers)


def finished(project: Project, resolved: Resolved, index: int, pages: dict, threads: int | None = None,
             alpha: bool = False) -> np.ndarray:
    """Comp frame `index` as a render delivers it: `finish`ed, then the comp's picture
    effects (`fx.finished`), a moshed frame from the frames of its cut before it."""
    def composite_of(i: int) -> np.ndarray:
        return finish(project, resolved, i, footage_at(project, resolved, i, threads), captured(resolved, i, pages),
                      threads, alpha)

    if not resolved.comp.effects:
        return composite_of(index)
    assert not alpha, f"comp {resolved.comp.id} has picture effects, which a render with alpha does not take yet"
    return fx.finished(resolved, index, composite_of)


def frame_at(project: Project, resolved: Resolved, index: int, threads: int | None = None,
             pages: dict | None = None, alpha: bool = False) -> np.ndarray:
    """Comp frame `index` alone, as a render makes it (for checks that sample a render);
    `pages` are the overlay pages when the caller keeps them open across frames."""
    if pages is not None:
        return finished(project, resolved, index, pages, threads, alpha)
    with overlay_pages(project, resolved, [index]) as opened:
        return finished(project, resolved, index, opened, threads, alpha)
