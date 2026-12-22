"""What a comp resolves to: placements, cuts, sounds, overlays, markers, nests, and the
resolved comp that holds them (docs/design/03-project-format.md)."""
from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
from fractions import Fraction

from ..literals import (
    BeatGrid,
    Field,
    parse_literal,
    resolve_span,
)
from ..keyframes import Track
from ..schema.comp import (
    AudioLayer,
    CompFile,
    FootageLayer,
    GraphicsLayer,
    Keys,
    Marker,
    PrecompLayer,
    Speed,
    StyleTime,
    Transform,
)
from ..schema.media import MediaRecord
from ..ticks import (
    TICKS_PER_SECOND,
    first_frame_at_or_after,
    parse_rate,
    round_half_up,
    ticks_per_frame,
    ticks_per_sample,
)
from .loading import MIX_RATE


def seconds_to_ticks(seconds: float) -> int:
    """A time in float seconds (as a beat map holds them) on the nearest tick, halves up."""
    return round_half_up(Fraction(seconds) * TICKS_PER_SECOND)


def speed_of(layer: FootageLayer) -> Fraction:
    """The layer's constant speed as the decimal it is written as (2.0, 0.5, 1.25); a
    remapped layer has none (1 is its placeholder: `Cut.remap` decides)."""
    return Fraction(repr(layer.time.speed)) if isinstance(layer.time, Speed) else Fraction(1)


def _acts(track: Track, ticks: int) -> bool:
    """Whether a style's track acts at `ticks`: from its first key to its last."""
    return track.times[0] <= ticks <= track.times[-1]


# A style's tracks that act on a layer's placement, as against its speed and its shutter
PLACED_TRACKS = ("position", "scale", "rotation", "opacity", "exposure")


@dataclass(frozen=True)
class Placement:
    """A layer's transform resolved to comp time: tracks for position, scale (x and y) and
    opacity, and the anchor, which does not move; and the tracks of the styles on it, by
    name, each acting between its own first and last key, in order: a position and a
    rotation added, a scale and an opacity multiplied, stops of exposure added."""

    position: Track
    scale: Track
    opacity: Track
    anchor: tuple[float, float]
    rotation: Track | None = None  # degrees; None is 0
    styles: tuple[dict[str, Track], ...] = ()
    mirror: bool = False  # beyond the layer's frame is its reflection, not nothing

    def _acting(self, name: str, ticks: int) -> Iterator[tuple[float, ...]]:
        return (tracks[name].at(ticks) for tracks in self.styles if name in tracks and _acts(tracks[name], ticks))

    def rotation_at(self, ticks: int) -> float:
        own = 0.0 if self.rotation is None else self.rotation.at(ticks)[0]
        return own + sum(value for value, in self._acting("rotation", ticks))

    def exposure_at(self, ticks: int) -> float:
        """The stops the layer's light is raised by."""
        return sum(value for value, in self._acting("exposure", ticks))

    def at(self, ticks: int) -> tuple[tuple[float, float], tuple[float, float], float]:
        (x, y), (wide, tall), (opacity,) = self.position.at(ticks), self.scale.at(ticks), self.opacity.at(ticks)
        for dx, dy in self._acting("position", ticks):
            x, y = x + dx, y + dy
        for factor, in self._acting("scale", ticks):
            wide, tall = wide * factor, tall * factor
        for factor, in self._acting("opacity", ticks):
            opacity *= factor
        return (x, y), (wide, tall), opacity


def _track(value, start: int, rate: Fraction, grid: BeatGrid | None, size: int) -> Track:
    """A property as a track: a constant is one key at the layer's start."""
    def vector(v) -> tuple[float, ...]:
        v = (v,) * size if isinstance(v, int | float) else tuple(v)
        assert len(v) == size, f"{v} has {len(v)} values for {size}"
        return tuple(float(x) for x in v)

    if not isinstance(value, Keys):
        return Track((start,), (vector(value),), (None,))
    times = [start + resolve_span(parse_literal(key.t, Field.LAYER), anchor=start, rate=rate, grid=grid)
             for key in value.keys]
    return Track(tuple(times), tuple(vector(key.v) for key in value.keys), tuple(key.ease for key in value.keys))


def placement(transform: Transform, start: int, rate: Fraction, grid: BeatGrid | None) -> Placement:
    return Placement(
        position=_track(transform.position, start, rate, grid, 2),
        scale=_track(transform.scale, start, rate, grid, 2),
        opacity=_track(transform.opacity, start, rate, grid, 1),
        anchor=transform.anchor,
        rotation=None if not isinstance(transform.rotation, Keys) and transform.rotation == 0
        else _track(transform.rotation, start, rate, grid, 1),
        mirror=transform.edges == "mirror",
    )


def shutter_at(own: Track | None, styles: tuple[Track, ...], ticks: int) -> float:
    """The output shutter in degrees at `ticks`: the widest of the styles acting then
    (*proposed*), or the layer's own where none does."""
    acting = [track.at(ticks)[0] for track in styles if _acts(track, ticks)]
    if acting:
        return max(acting)
    return 0.0 if own is None else own.at(ticks)[0]


def _hat(x: float) -> float:
    """The integral up to `x` of the unit hat, linear interpolation's weight for a frame."""
    x = min(1.0, max(-1.0, x))
    return (x + 1) ** 2 / 2 if x < 0 else 1 - (1 - x) ** 2 / 2


class Shuttered:
    """A layer whose movement may be blurred: its own `shutter`, in degrees against comp ticks
    (None is none), and its styles', each holding inside its keys."""

    shutter: Track | None
    style_shutters: tuple[Track, ...]

    def shutter_deg(self, ticks: int) -> float:
        return shutter_at(self.shutter, self.style_shutters, ticks)

    @property
    def blurred(self) -> bool:
        return self.shutter is not None or bool(self.style_shutters)


@dataclass(frozen=True)
class Cut(Shuttered):
    """A footage layer resolved to frames. A comp frame shows the source at the layer's
    source time there: by default the frame whose interval holds it (*proposed*),
    with `retime` the nearest frame, a blend of the two either side, or one made between
    them by flow; with the footage's own motion blur, what it shows over the shutter; with
    `step`, each picture held for that many comp frames, counted from the layer's start."""

    layer: FootageLayer
    record: MediaRecord
    start: int  # ticks, the comp position of layer time 0
    first: int  # comp frame index of the first visible frame
    end: int  # comp frame index after the last visible frame
    source_start: int  # ticks, the source time at layer time 0 (unused when remapped)
    speed: Fraction
    comp_rate: Fraction
    placement: Placement | None = None
    remap: Track | None = None  # source time in ticks against comp time in ticks
    speed_track: Track | None = None  # a style's speed against comp time, 1 outside its keys
    ramps: tuple[tuple[int, int, float, float], ...] = ()  # transitions: opacity from a0 to a1 over frames [f0, f1)
    shutter: Track | None = None  # motion blur: the output shutter in degrees against comp ticks; None is none
    cut_at: int | None = None  # the frame its cut is on, when a dissolve has it begin before (else `first`)
    style_shutters: tuple[Track, ...] = ()  # its styles' shutters, each holding inside its keys

    @property
    def cut_frame(self) -> int:
        """The frame the cut to this layer is on: its first, or under a dissolve the frame
        the dissolve is centred on, where the edit is."""
        return self.first if self.cut_at is None else self.cut_at

    def opacity_at(self, frame: int) -> float:
        """The opacity transitions give comp frame `frame`, linear over each ramp's frames
        (D15), 1 outside them."""
        factor = 1.0
        for f0, f1, a0, a1 in self.ramps:
            if f0 <= frame < f1:
                factor *= a0 + (a1 - a0) * (frame - f0) / (f1 - f0)
        return factor

    @property
    def media_rate(self) -> Fraction:
        return parse_rate(self.record.time.rate)

    @property
    def retime(self) -> str | None:
        return self.layer.retime

    def source_ticks(self, frame: int) -> Fraction:
        """The exact source time at comp frame `frame` (to the tick when remapped)."""
        return self.source_at(frame * ticks_per_frame(self.comp_rate))

    def source_at(self, at: int) -> Fraction:
        """The source time at comp time `at`, in ticks."""
        if self.remap is not None:
            return Fraction(round(self.remap.at(at)[0]))
        if self.speed_track is not None:
            # a frame before the layer's start (a dissolve's handle) counts back from it
            integral = self.speed_track.integral(self.start, at, outside=1.0) if at >= self.start \
                else -self.speed_track.integral(at, self.start, outside=1.0)
            return Fraction(round(self.source_start + integral))
        return self.source_start + self.speed * (at - self.start)

    def held(self, frame: int) -> int:
        """The comp frame whose picture comp frame `frame` shows: itself, or the first of
        its `step`, counted from the layer's start whatever its in point, so that a split
        leaves every picture as it was. In a dissolve's handle before the start, where there
        may be no footage for a whole one, the first is the handle's first frame."""
        began = first_frame_at_or_after(self.start, self.comp_rate)
        held = frame - (frame - began) % self.layer.step
        return held if held >= began else max(self.first, held)

    def exposed(self, frame: int) -> tuple[Fraction, Fraction]:
        """The source positions, in source frames, comp frame `frame`'s picture runs between:
        one moment, unless the footage's own motion is blurred: then from the picture's
        moment to where its shutter closes, the shutter being degrees of the whole time the
        picture is held (`step` comp frames), the earlier position first."""
        tick, media = ticks_per_frame(self.comp_rate), ticks_per_frame(self.media_rate)
        at = self.held(frame) * tick
        opens = self.source_at(at) / media
        blur = self.layer.motion_blur
        degrees = self.shutter_deg(at) if blur is not None and blur.footage else 0.0
        if degrees <= 0:
            return opens, opens
        closes = self.source_at(at + round(degrees / 360 * tick * self.layer.step)) / media
        return min(opens, closes), max(opens, closes)

    def moments(self, frame: int) -> list[Fraction] | None:
        """The source positions comp frame `frame` averages: one, or `samples` at the middles
        of equal parts of its shutter; None when it averages every source frame its
        shutter is open over."""
        low, high = self.exposed(frame)
        if low == high:
            return [low]
        count = self.layer.motion_blur.samples
        return None if count is None else [low + (high - low) * Fraction(2 * k + 1, 2 * count) for k in range(count)]

    def tweens(self, frame: int) -> list[tuple[int, float, float]]:
        """With `retime` flow, the pictures comp frame `frame` averages, in order: each a
        source frame, how far from it to the next one (0 is the frame itself), and its weight.
        How far is a single-precision number, as macOS takes it: a moment that close to a
        frame is that frame, the one before it or the one after."""
        moments = self.moments(frame)
        near = [(math.floor(at), float(np.float32(float(at - math.floor(at))))) for at in moments]
        return [(below + 1, 0.0, 1 / len(moments)) if phase == 1 else (below, phase, 1 / len(moments)) for below, phase in near]

    def _shows(self, position: Fraction) -> list[tuple[int, float]]:
        """The source frames one moment is made from, by the layer's `retime`."""
        if self.retime == "nearest":
            return [(round_half_up(position), 1.0)]
        below = math.floor(position)
        share = float(position - below)
        if self.retime in ("blend", "flow") and share > 0:
            return [(below, 1 - share), (below + 1, share)]
        return [(below, 1.0)]

    def samples(self, frame: int) -> list[tuple[int, float]]:
        """The source frames comp frame `frame` is made from, in order, with their weights:
        one, or the two either side of a blend or a flow; over the footage's own shutter,
        each frame for the share of it the frame is shown."""
        moments = self.moments(frame)
        if moments is not None and len(moments) == 1:
            return self._shows(moments[0])
        if moments is not None:
            weights: dict[int, float] = {}
            for at in moments:
                for index, weight in self._shows(at):
                    weights[index] = weights.get(index, 0.0) + weight / len(moments)
            return sorted(weights.items())
        low, high = self.exposed(frame)
        if self.retime == "blend":
            shares = [(k, _hat(float(high - k)) - _hat(float(low - k)))
                      for k in range(math.floor(low), math.ceil(high) + 1)]
        else:
            early = Fraction(1, 2) if self.retime == "nearest" else Fraction(0)  # a nearest frame begins half before
            shares = [(k, float(min(high + early, k + 1) - max(low + early, k)))
                      for k in range(math.floor(low + early), math.ceil(high + early))]
        return [(k, share / float(high - low)) for k, share in shares if share > 0]

    def source_frame(self, frame: int) -> int:
        """The source frame comp frame `frame` shows, the first of a blend's two."""
        return self.samples(frame)[0][0]

    def all_samples(self) -> list[int]:
        return [index for frame in range(self.first, self.end) for index, _ in self.samples(frame)]

    @property
    def source_frames(self) -> tuple[int, int]:
        """The first and the last source frame shown (in source order)."""
        every = self.all_samples()
        return min(every), max(every)

    @property
    def forwards(self) -> bool:
        """Whether the earliest source frame each comp frame needs never goes back, so one
        pass decodes them all, the frames still to be shown kept as it goes."""
        earliest = [self.samples(frame)[0][0] for frame in range(self.first, self.end)]
        return all(a <= b for a, b in zip(earliest, earliest[1:]))


@dataclass(frozen=True)
class Sound:
    """An audio layer resolved to samples at the mix rate: comp samples [first, end), and
    the source sample at `first`. Audio lands on the nearest sample (*proposed*)."""

    layer: AudioLayer
    record: MediaRecord
    first: int
    end: int
    source_first: int
    gain: Track | None = None  # dB against comp ticks; None is 0 dB
    fade_in: int = 0  # samples from `first` rising from silence
    fade_out: int = 0  # samples before `end` falling to silence
    footage: bool = False  # a footage layer's own sound (`layer` stands for it), not an audio layer

    def envelope(self) -> np.ndarray:
        """The amplitude on each of the layer's samples: its gain and its fades (linear in
        amplitude, D15)."""
        count = self.end - self.first
        out = np.ones(count, dtype=np.float64)
        if self.gain is not None:
            ticks = (self.first + np.arange(count, dtype=np.int64)) * ticks_per_sample(MIX_RATE)
            out *= 10 ** (self.gain.many(ticks) / 20)
        if self.fade_in:
            out[:self.fade_in] *= np.arange(self.fade_in) / self.fade_in
        if self.fade_out:
            out[count - self.fade_out:] *= np.arange(self.fade_out, 0, -1) / self.fade_out
        return out


@dataclass(frozen=True)
class Overlay(Shuttered):
    """A graphics layer resolved to frames: drawn on comp frames [first, end) at layer time
    `frame time - start`."""

    layer: GraphicsLayer
    start: int  # ticks
    first: int
    end: int
    top: bool = True  # in the top run of the stack, drawn after the output view; else under footage, or added
    comp_rate: Fraction = Fraction(0)
    placement: Placement | None = None
    shutter: Track | None = None  # motion blur: the output shutter in degrees against comp ticks
    style_shutters: tuple[Track, ...] = ()  # its styles' shutters, each holding inside its keys
    resolution: Fraction = Fraction(1)  # device pixels a CSS pixel, the comp's size times it whole
    markers: tuple[dict, ...] = ()  # the layer's markers as the page gets them: name and t, layer seconds

    def layer_seconds(self, frame: int, rate: Fraction) -> float:
        return float(Fraction(frame * ticks_per_frame(rate) - self.start, TICKS_PER_SECOND))

    def seconds_at(self, ticks: int) -> float:
        """Layer time, the page's t, at comp time `ticks`."""
        return float(Fraction(ticks - self.start, TICKS_PER_SECOND))

    @property
    def samples(self) -> int:
        """Captures over an open shutter, at least."""
        blur = self.layer.motion_blur
        return 1 if blur is None or blur.samples is None else blur.samples

    @property
    def plain(self) -> bool:
        """Drawn as the page is: no transform, masks, motion blur or larger capture."""
        return self.placement is None and not self.layer.masks and not self.blurred and self.resolution == 1


def capture_resolution(layer: GraphicsLayer, size: tuple[int, int],
                       styles: tuple[dict[str, Track], ...] = ()) -> Fraction:
    """The device pixels a CSS pixel a graphics layer's page is captured at: its own
    `resolution`, else its transform's largest scale times its styles' (eases do not
    overshoot their keys), at least 1; raised to a step of 1 / gcd(width, height), so the
    capture is whole pixels at exactly that many a CSS pixel."""
    wanted = layer.resolution
    if wanted is None:
        wanted = 1.0
        if layer.transform is not None:
            scale = layer.transform.scale
            values = [k.v for k in scale.keys] if isinstance(scale, Keys) else [scale]
            wanted = max([1.0] + [float(x) for v in values for x in ((v,) if isinstance(v, int | float) else v)])
        for tracks in styles:
            if "scale" in tracks:
                wanted *= max([1.0] + [value for value, in tracks["scale"].values])
    step = math.gcd(*size)
    return Fraction(max(step, math.ceil(wanted * step - 1e-9)), step)


@dataclass(frozen=True)
class MarkerAt:
    marker: Marker
    frame: int  # the comp frame it lands on: the first at or after its time
    layer: str | None


@dataclass(frozen=True)
class Nest(Shuttered):
    """A precomp layer resolved: the precomp, resolved on its own, shown on comp frames
    [first, end), comp frame f showing the precomp's frame whose interval holds layer time
    `f - start` (the rule source time follows, *proposed*)."""

    layer: PrecompLayer
    resolved: Resolved
    start: int  # ticks
    first: int
    end: int
    comp_rate: Fraction
    visible: tuple[int, int]  # ticks: its visible in and out points in the comp, where its sound plays
    placement: Placement | None = None
    shutter: Track | None = None
    style_shutters: tuple[Track, ...] = ()

    def frame(self, index: int) -> int:
        """The precomp's frame shown on comp frame `index`."""
        layer_time = index * ticks_per_frame(self.comp_rate) - self.start
        inner = math.floor(Fraction(layer_time, ticks_per_frame(self.resolved.rate)))
        assert 0 <= inner < self.resolved.end, (
            f"layer {self.layer.id} shows {self.layer.comp} frame {inner}, outside it (0 to {self.resolved.end - 1})"
        )
        return inner


@dataclass(frozen=True)
class Resolved:
    """A comp resolved to frames; `cuts` in time order (by first frame)."""

    comp: CompFile
    rate: Fraction
    end: int  # comp frames
    grid: BeatGrid | None
    cuts: list[Cut]
    sounds: list[Sound]
    overlays: list[Overlay]
    markers: list[MarkerAt]
    nests: list[Nest] = ()

    def nests_at(self, index: int) -> list[Nest]:
        return [nest for nest in self.nests if nest.first <= index < nest.end]

    def every_cut(self) -> Iterator[Cut]:
        """Its footage layers and its precomps', all the way down."""
        yield from self.cuts
        for nest in self.nests:
            yield from nest.resolved.every_cut()

    def every_nest(self) -> Iterator[Nest]:
        """Its precomp layers and theirs, all the way down."""
        for nest in self.nests:
            yield nest
            yield from nest.resolved.every_nest()

    def every_sound(self) -> Iterator[Sound]:
        """Its audio layers and its precomps', all the way down."""
        yield from self.sounds
        for nest in self.nests:
            yield from nest.resolved.every_sound()

    def precomps(self) -> set[str]:
        """The ids of every comp it places, all the way down."""
        return {nest.layer.comp for nest in self.nests} | {c for nest in self.nests for c in nest.resolved.precomps()}

    def placed_styles(self) -> set[str]:
        """The ids of every style placed on a layer, its and its precomps' (their looks,
        which grades name, are not among them)."""
        own = {instance.style for layer in self.comp.layers for instance in getattr(layer, "styles", [])}
        own |= {layer.time.style for layer in self.comp.layers
                if isinstance(layer, FootageLayer) and isinstance(layer.time, StyleTime)}
        return own | {style for nest in self.nests for style in nest.resolved.placed_styles()}

    def stack(self, index: int) -> list[Cut]:
        """The footage layers visible on comp frame `index`, bottom first."""
        order = {layer.id: k for k, layer in enumerate(self.comp.layers)}
        return sorted((cut for cut in self.cuts if cut.first <= index < cut.end), key=lambda cut: order[cut.layer.id])

    def one_track(self) -> None:
        """Footage layers one after another, none over another: what an FCPXML spine holds."""
        for before, after in zip(self.cuts, self.cuts[1:]):
            assert before.end <= after.first, (
                f"layers {before.layer.id} and {after.layer.id} overlap; the FCPXML export writes one picture track"
            )
