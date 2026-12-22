"""Comps, `comps/ID.json` (docs/design/03-project-format.md#compositions-and-layers).

Phase 0 reads the part of the comp format that a cut for Resolve needs: footage and
audio layers with After Effects timing (D11), constant speed, a beat grid from music
layers, and comp and layer markers. Every other field of the format is an error here
rather than something silently ignored; M0 extends these models."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .media import MediaKey, Rate

LayerId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
CompId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]


def _time(kind: str, description: str):
    """A time literal field, declared as the kind of time it is (03-project-format.md)."""
    return Field(description=description, json_schema_extra={"x-time": kind})


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Marker(_Part):
    """A note at a time: in comp time on a comp, in layer time on a layer (06-editing.md#markers)."""

    t: str = _time("position or layer", "a comp position on a comp, a span from the layer's start on a layer")
    name: str
    note: str | None = None


class Speed(_Part):
    """Constant speed from `source_start`, shorthand for a straight remap line."""

    speed: float = Field(gt=0, description="source seconds per layer second; 1 plays at 100 %")


class Key(_Part):
    """A keyframe: at layer time `t`, value `v`; `ease` shapes the segment arriving at it
    (`in`, `out`, `in_out`, `hold`; none is linear), src/lungecuta/keyframes.py."""

    t: str = _time("layer", "a span from the layer's start")
    v: float | tuple[float, float]
    ease: Literal["in", "out", "in_out", "hold"] | None = None


class Keys(_Part):
    keys: list[Key] = Field(min_length=1)


class Mask(_Part):
    """A shape that cuts the layer, in its own frame as shown (fractions of its width and
    height), as After Effects' masks are in layer space."""

    shape: Literal["rectangle", "ellipse"]
    centre: tuple[float, float] = (0.5, 0.5)
    size: tuple[float, float] = Field(description="width and height, fractions of the layer's")
    feather: float = Field(default=0.0, ge=0, description="the edge's ramp, a fraction of the layer's height")
    invert: bool = False
    mode: Literal["add", "subtract", "intersect"] = "add"

    @model_validator(mode="after")
    def _size(self) -> Mask:
        assert self.size[0] > 0 and self.size[1] > 0, f"a mask of size {self.size}"
        return self


class Matte(_Part):
    """A mask found in the picture itself, on every frame (06-editing.md, Subject mattes):
    `person`, the people in it, or `subject`, whatever stands out from its background, by
    macOS's Vision framework on the layer's frame as shown, before its grade."""

    shape: Literal["person", "subject"]
    grow: float = Field(default=0.0, ge=-0.5, le=0.5, description="the matte's edge moved out by this fraction of the "
                        "layer's height (in, when negative)")
    feather: float = Field(default=0.0, ge=0, description="the matte blurred by a Gaussian of this sigma, a fraction "
                           "of the layer's height")
    invert: bool = False
    mode: Literal["add", "subtract", "intersect"] = "add"


AnyMask = Annotated[Mask | Matte, Field(discriminator="shape")]


class Transform(_Part):
    """Where a layer's frame lands in the comp (*proposed* units): `position` of the layer's
    `anchor` as fractions of the comp's width and height, `anchor` as fractions of the
    layer's frame as shown, `scale` relative to the layer's own pixels (one number, or x
    and y), `opacity` from 0 to 1. A missing transform puts the layer at its own size in the
    middle of the comp, as After Effects does."""

    position: tuple[float, float] | Keys = (0.5, 0.5)
    anchor: tuple[float, float] = (0.5, 0.5)
    scale: float | tuple[float, float] | Keys = 1.0
    opacity: float | Keys = 1.0
    rotation: float | Keys = Field(default=0.0, description="degrees, clockwise on screen about the anchor, "
                                   "as in After Effects")
    edges: Literal["mirror"] | None = Field(default=None, description="what lies beyond the layer's frame: nothing when "
                                            "absent, or its reflection, so a whip, a shake or a turn shows no black "
                                            "(footage and precomps)")


class MotionBlur(_Part):
    """The layer's motion blur (06-editing.md, Motion blur): its own movement over an
    output shutter, `shutter_deg` of a frame from the frame's time (keyable in layer
    time, so a style or a key can open it only during a whip)."""

    shutter_deg: float | Keys = Field(description="degrees of a frame, 0 to 720 as After Effects allows")

    @model_validator(mode="after")
    def _range(self) -> MotionBlur:
        values = [self.shutter_deg] if isinstance(self.shutter_deg, (int, float)) else [k.v for k in self.shutter_deg.keys]
        for value in values:
            assert isinstance(value, (int, float)) and 0 <= value <= 720, f"a shutter of {value} degrees"
        return self


class FootageMotionBlur(MotionBlur):
    """A footage layer's motion blur: its own movement over the shutter, and with
    `footage` the movement in the footage too (06-editing.md, Motion blur)."""

    footage: bool = Field(default=False, description="average the source over the shutter as well, so footage played "
                          "fast blurs as a camera's would (with `step`, over the whole held picture's shutter)")
    samples: int | None = Field(default=None, ge=2, le=64, description="with `footage`: the moments over the shutter "
                                "that are averaged; every source frame the shutter is open over when absent, which "
                                "footage played many times faster makes slow")

    @model_validator(mode="after")
    def _samples(self) -> FootageMotionBlur:
        assert self.samples is None or self.footage, "samples are the footage's own blur: set footage"
        return self


class PageMotionBlur(MotionBlur):
    """A graphics layer's motion blur: the page captured at several times over the shutter
    and averaged, each capture placed by the layer's transform at its time. lungecuta sees
    the transform's movement, not what the page draws moving, so `samples` sets how many
    captures there are at least."""

    samples: int | None = Field(default=None, ge=1, le=256, description="captures over the shutter, at least; "
                                "absent, as many as the transform's movement needs (one if it has none)")


class StyleTime(_Part):
    """A style instance (03-project-format.md#styles): the style's tracks placed at `at`
    in layer time. As a footage layer's `time` it may change the speed, 1 from
    `source_start` outside its speed track; in a layer's `styles` it may not, and any
    number act together, on top of the layer's transform."""

    style: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
    at: str = _time("layer", "a span from the layer's start: where the style's anchor lands")
    overrides: dict[Literal["intensity"], float] = Field(default_factory=dict)


class RemapKey(_Part):
    """A time-remap key: at layer time `t`, source time `v` (seconds or f: at the media's
    rate); between keys the source time follows the keys' easing, as any property does."""

    t: str = _time("layer", "a span from the layer's start")
    v: str = _time("source", "the source time shown at t")
    ease: Literal["in", "out", "in_out", "hold"] | None = None


class Remap(_Part):
    """Source time against layer time, After Effects' time remap (03-project-format.md#time-remap)."""

    remap: list[RemapKey] = Field(min_length=2)


RGB = tuple[float, float, float]


class Primary(_Part):
    """OCIO's GradingPrimaryTransform in its LOG style, on the working space's code values
    (04-color.md, Operations come from OpenColorIO)."""

    op: Literal["primary"]
    offset: float | RGB = Field(default=0.0, description="added to the working-space code values (OCIO's LOG "
                                "brightness, of which one unit adds 6.25/1023)")
    contrast: float | RGB = Field(default=1.0, description="a multiplier on the distance from the pivot")
    pivot: float | None = Field(default=None, description="the working-space code value contrast turns around; "
                                "absent, the working space's 18 % grey (0.336043 in DaVinci Intermediate)")
    gamma: float | RGB = Field(default=1.0, description="OCIO's LOG gamma: code values from 0 to 1 raised to "
                               "1/gamma, so above 1 lifts the middle")
    saturation: float = Field(default=1.0, ge=0, description="OCIO's, around a luma with Rec.709 weights")
    clamp: tuple[float, float] | None = Field(default=None, description="black and white clip, in code values")


class Cdl(_Part):
    """An ASC CDL by OCIO's CDLTransform, on the working space's code values."""

    op: Literal["cdl"]
    slope: RGB = (1.0, 1.0, 1.0)
    offset: RGB = (0.0, 0.0, 0.0)
    power: RGB = (1.0, 1.0, 1.0)
    saturation: float = Field(default=1.0, ge=0, description="the CDL's, with Rec.709 weights by its definition")
    clamp: bool = Field(default=True, description="ASC v1.2 clamps to 0 to 1; false is OCIO's no-clamp style")


class Lut(_Part):
    """A LUT file under `luts/`, with the spaces it expects and produces declared, since a
    `.cube` declares neither."""

    op: Literal["lut"]
    path: Annotated[str, StringConstraints(pattern=r"^luts/[A-Za-z0-9._-]+\.(cube|3dl|csp|spi1d|spi3d|clf|ctf)$")]
    space: str = Field(description="the OCIO colour space the LUT's input is in")
    out: str = Field(description="the OCIO colour space of what it returns")


GradeOp = Annotated[Primary | Cdl | Lut, Field(discriminator="op")]


class HueRange(_Part):
    centre: float = Field(ge=0, lt=1, description="OCIO's hue: magenta 0, red 1/6, green 1/2, blue 5/6")
    width: float = Field(gt=0, le=1, description="the whole range, in hue")
    soft: float = Field(default=0.0, ge=0, description="beyond each edge, the key falls to 0 over this much")


class LevelRange(_Part):
    low: float
    high: float
    soft: float = Field(default=0.0, ge=0, description="beyond each edge, the key falls to 0 over this much")

    @model_validator(mode="after")
    def _order(self) -> LevelRange:
        assert self.low <= self.high, f"a range from {self.low} to {self.high}"
        return self


class Qualifier(_Part):
    """An HSL key on a node's input, in OCIO's LOG-style HSY (the hue, saturation and luma
    `GradingHueCurveTransform` uses, so a curve and a key agree on what a colour is)."""

    hue: HueRange | None = None
    sat: LevelRange | None = Field(default=None, description="OCIO's LOG saturation: 4 times the sum of each "
                                   "channel's distance from luma; a pure red in DI codes reads about 4.85")
    luma: LevelRange | None = Field(default=None, description="Rec.709-weighted luma of the working-space codes")
    invert: bool = False

    @model_validator(mode="after")
    def _some(self) -> Qualifier:
        assert self.hue or self.sat or self.luma, "a qualifier keys on hue, saturation or luma"
        return self


class Node(_Part):
    """A node of a clip's grade (04-color.md, Node graph): its operations in order, or a
    look (a style holding a grade, linked: editing the style changes every clip that uses
    it), an optional window that keys them (shapes as a mask's, in the clip's frame as
    shown), and how much of the result is mixed over the node's input."""

    ops: list[GradeOp] = Field(default_factory=list)
    look: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")] | None = Field(
        default=None, description="a style in styles/ whose grade this node applies, instead of ops")
    window: list[AnyMask] = Field(default_factory=list, description="where the node applies; none is everywhere")
    key: Qualifier | None = Field(default=None, description="which colours the node applies to, with the window")
    mix: float = Field(default=1.0, ge=0, le=1)

    @model_validator(mode="after")
    def _ops_or_look(self) -> Node:
        assert bool(self.ops) != (self.look is not None), "a node has operations or a look, not both and not neither"
        return self


class GradeGraph(_Part):
    nodes: list[Node] = Field(min_length=1, description="serial: each node grades the one before's output")


class _MediaLayer(_Part):
    id: LayerId
    media: MediaKey
    start: str = _time("position", "the comp position of the layer's own time 0")
    in_: str = Field(
        default="0s", alias="in", description="a span from start: where the layer becomes visible",
        json_schema_extra={"x-time": "layer"},
    )
    out: str = _time("layer", "a span from start: where the layer ends")
    markers: list[Marker] = Field(default_factory=list)


class FootageSound(_Part):
    """The clip's own sound, played with its picture (07-audio.md, Location sound): it
    cuts on the layer's frames and moves, trims, slips and splits with it, as a footage
    layer's audio does in After Effects. Only a layer at 100 % plays it (*proposed*)."""

    gain: float | Keys = Field(default=0.0, description="dB, a constant or keys in layer time")
    pan: float = Field(default=0.0, ge=-1, le=1, description="-1 left to 1 right, constant power")
    fade_in: str | None = Field(default=None, description="a span from the visible in point over which the sound "
                                "rises from silence (linear in amplitude)", json_schema_extra={"x-time": "layer"})
    fade_out: str | None = Field(default=None, description="a span before the visible out point over which it "
                                 "falls to silence (linear in amplitude)", json_schema_extra={"x-time": "layer"})


class FootageLayer(_MediaLayer):
    type: Literal["footage"]
    source_start: str | None = Field(default=None, description="the source time at layer time 0; "
                                     "none when `time` gives remap keys", json_schema_extra={"x-time": "source"})
    time: Speed | Remap | StyleTime | None = None
    retime: Literal["nearest", "blend", "flow"] | None = Field(
        default=None, description="a source time between frames: absent shows the frame that holds it, "
        "`nearest` the closest one, `blend` the two neighbours mixed in linear light, `flow` a frame made between "
        "them from their motion (macOS's frame interpolation)")
    step: int = Field(default=1, ge=1, description="comp frames each picture is held for, counted from the layer's start, as "
                      "After Effects' posterize time holds them; the layer's own movement goes on")
    transform: Transform | None = None
    styles: list[StyleTime] = Field(default_factory=list, description="styles on top of the transform, none with a "
                                    "speed track (that one is the layer's `time`)")
    blend: Literal["add"] | None = Field(default=None, description="how the layer meets what is under it: over it when "
                                         "absent, or `add`, its light added in linear light (a light leak, a double "
                                         "exposure)")
    grade: list[GradeOp] | GradeGraph = Field(default_factory=list, description="operations in order, in the "
                                              "working space, after the input transform and before the layer is "
                                              "placed; or a graph of serial nodes")
    masks: list[AnyMask] = Field(default_factory=list, description="in order; the layer is seen only where they "
                                 "leave it, none showing the whole layer")
    motion_blur: FootageMotionBlur | None = None
    sound: FootageSound | None = Field(default=None, description="the clip's own sound; absent, the layer is silent")

    @model_validator(mode="after")
    def _source(self) -> FootageLayer:
        remapped = isinstance(self.time, Remap)
        assert remapped != (self.source_start is not None), (
            f"layer {self.id}: a layer has a source_start or remap keys, one of the two"
        )
        blur = self.motion_blur
        if blur is not None and blur.footage:
            assert self.retime != "flow" or blur.samples is not None, (
                f"layer {self.id}: the footage's own blur needs `samples` with retime flow, which can make any "
                "number of moments over the shutter")
        return self


class Pass(_Part):
    """A Butterworth filter, run forwards as a console's is (07-audio.md, Effects)."""

    type: Literal["highpass", "lowpass"]
    hz: float = Field(gt=0, description="the cutoff, where the response is 3 dB down")
    order: int = Field(default=2, ge=1, le=8)


class Band(_Part):
    """A high-pass and a low-pass together, the band-limit of a voice-over."""

    type: Literal["band"]
    low: float = Field(gt=0)
    high: float = Field(gt=0)
    order: int = Field(default=2, ge=1, le=8)

    @model_validator(mode="after")
    def _order(self) -> Band:
        assert self.low < self.high, f"a band from {self.low} Hz to {self.high} Hz"
        return self


class Reverse(_Part):
    """The layer's sound played backwards."""

    type: Literal["reverse"]


class Repitch(_Part):
    """The sound played faster or slower, its pitch moving with its speed as a tape's does."""

    type: Literal["repitch"]
    semitones: float | None = Field(default=None, ge=-24, le=24)
    percent: float | None = Field(default=None, gt=0, description="the speed: 103 plays 3 % faster and higher")

    @model_validator(mode="after")
    def _one(self) -> Repitch:
        assert (self.semitones is None) != (self.percent is None), "a repitch is in semitones or in percent"
        return self

    @property
    def factor(self) -> float:
        """Source samples played per output sample."""
        return 2 ** (self.semitones / 12) if self.semitones is not None else self.percent / 100


AudioEffect = Annotated[Pass | Band | Reverse | Repitch, Field(discriminator="type")]


class AudioLayer(_MediaLayer):
    type: Literal["audio"]
    source_start: str = _time("source", "the source time at layer time 0, in seconds")
    gain: float | Keys = Field(default=0.0, description="dB, a constant or keys in layer time")
    fade_in: str | None = Field(default=None, description="a span from the visible in point over which the layer "
                                "rises from silence (linear in amplitude)", json_schema_extra={"x-time": "layer"})
    fade_out: str | None = Field(default=None, description="a span before the visible out point over which it "
                                 "falls to silence (linear in amplitude)", json_schema_extra={"x-time": "layer"})
    effects: list[AudioEffect] = Field(default_factory=list, description="in order, on the layer's sound")
    pan: float = Field(default=0.0, ge=-1, le=1, description="-1 left to 1 right, constant power, 0 dB a channel "
                       "at the centre")
    anchor: Literal["start", "peak", "rise", "speech"] = Field(
        default="start", description="the point of the sound that lands on `start`: its first sample, its loudest, "
        "the steepest rise of its 2 ms envelope (07-audio.md, SFX placement), or for a voice-over line where its first "
        "word begins (07-audio.md, Voice-over); pre-roll before the comp's start is cut")

    @model_validator(mode="after")
    def _gain(self) -> AudioLayer:
        if isinstance(self.gain, Keys):
            for key in self.gain.keys:
                assert isinstance(key.v, (int, float)), f"layer {self.id}: a gain key holds one number, not {key.v}"
        return self


class GraphicsLayer(_Part):
    """A web page drawn over the comp (05-motion-graphics.md): Phase 0's contract, a page in
    `graphics/` that sets `window.ready` and draws layer time t in `window.renderAt(t)`. Its
    `params` reach the page as the JSON in its `params` query parameter. Only `display`
    space for now: its codes are the deliverable's codes, composited after the output
    view in the top run of the stack, or through the inverse view under footage
    (01-architecture.md). Placed, masked and blurred as footage is, its layer's pixels
    being the page's CSS pixels, the comp's size."""

    id: LayerId
    type: Literal["graphics"]
    page: Annotated[str, StringConstraints(pattern=r"^graphics/[A-Za-z0-9._-]+\.html$")]
    space: Literal["display"]
    start: str = _time("position", "the comp position of the layer's own time 0")
    in_: str = Field(default="0s", alias="in", description="a span from start: where the layer becomes visible",
                     json_schema_extra={"x-time": "layer"})
    out: str = _time("layer", "a span from start: where the layer ends")
    params: dict[str, Any] = Field(default_factory=dict)
    transform: Transform | None = None
    styles: list[StyleTime] = Field(default_factory=list, description="styles on top of the transform, with no speed "
                                    "or exposure track")
    blend: Literal["add"] | None = Field(default=None, description="as a footage layer's: with `add` the page's light "
                                         "(through the inverse view) is added in linear light, and the page takes its "
                                         "place in the stack as footage does")
    masks: list[Mask] = Field(default_factory=list, description="in order; the layer is seen only where they "
                              "leave it, none showing the whole layer")
    motion_blur: PageMotionBlur | None = None
    resolution: float | None = Field(default=None, ge=1, le=4, description="device pixels a CSS pixel the page is "
                                     "captured at; absent, its transform's largest scale (at least 1), so a page "
                                     "scaled up is drawn at the size it is seen")
    markers: list[Marker] = Field(default_factory=list)

    @model_validator(mode="after")
    def _edges(self) -> GraphicsLayer:
        assert self.transform is None or self.transform.edges is None, (
            f"layer {self.id}: a page has no picture beyond its frame to mirror")
        return self


class PrecompLayer(_Part):
    """Another comp placed as a layer (03-project-format.md, layer types): its layer time is
    the precomp's own time, as in After Effects; transparent where the precomp has nothing,
    placed and masked like footage."""

    id: LayerId
    type: Literal["comp"]
    comp: CompId
    start: str = _time("position", "the comp position of the layer's own time 0, the precomp's 0s")
    in_: str = Field(default="0s", alias="in", description="a span from start: where the layer becomes visible",
                     json_schema_extra={"x-time": "layer"})
    out: str = _time("layer", "a span from start: where the layer ends")
    transform: Transform | None = None
    styles: list[StyleTime] = Field(default_factory=list, description="styles on top of the transform, with no speed track")
    motion_blur: MotionBlur | None = Field(default=None, description="its own movement over the shutter, as a footage "
                                           "layer's; what moves inside the precomp has its own")
    blend: Literal["add"] | None = Field(default=None, description="as a footage layer's")
    masks: list[AnyMask] = Field(default_factory=list)
    markers: list[Marker] = Field(default_factory=list)


class BeatsFrom(_Part):
    from_layers: list[LayerId] = Field(min_length=1)


class Transition(_Part):
    """A transition on a cut point, Resolve style, expanded into opacity on its layers when
    the comp is resolved (06-editing.md#transitions): `dissolve` from the first layer to
    the second, centred on the cut between them, each extended into its handles; `dip`
    through black, the first fading out before the cut and the second in after it;
    `fade_in` and `fade_out` on one layer, from and to black."""

    type: Literal["dissolve", "dip", "fade_in", "fade_out"]
    layers: list[LayerId] = Field(min_length=1, max_length=2,
                                  description="the outgoing and incoming footage layers; one for a fade")
    length: str = _time("layer", "how long, centred on the cut for a dissolve and a dip")
    space: Literal["working"] = Field(default="working", description="where it blends: the working space "
                                      "(DaVinci Intermediate, Resolve's behaviour); `linear` is not written yet")

    @model_validator(mode="after")
    def _count(self) -> Transition:
        two = self.type in ("dissolve", "dip")
        assert len(self.layers) == (2 if two else 1), f"a {self.type} names {'two layers' if two else 'one layer'}"
        return self


class BeatEnvelope(_Part):
    """An effect's strength pulsing on the beat (05-motion-graphics.md, Picture effects): 1 on
    each beat (or downbeat), falling to `floor` with the time constant `decay`,
    floor + (1 - floor) * exp(-(t - beat) / decay); `floor` before the first."""

    on: Literal["beats", "downbeats"]
    floor: float = Field(ge=0, le=1, description="the strength between beats, a fraction of the effect's own")
    decay: str = _time("layer", "the time constant of the fall after a beat, a span from it (f:3, b:0.25)")


class _Effect(_Part):
    from_: str | None = Field(default=None, alias="from", description="where it starts, a comp position (the comp's "
                              "start)", json_schema_extra={"x-time": "position"})
    to: str | None = Field(default=None, description="where it stops, before (the comp's end)",
                           json_schema_extra={"x-time": "position"})
    beats: BeatEnvelope | None = None


class Grain(_Effect):
    """Luminance noise added to the display-encoded picture, the same on R, G and B, new
    every frame from `seed` and the frame's index."""

    type: Literal["grain"]
    amount: float = Field(gt=0, description="its standard deviation at mid grey, in display code values (0 to 1)")
    size: float = Field(ge=0, description="its blur, a Gaussian's sigma as a fraction of the comp's height (0: none)")
    edges: float = Field(ge=0, le=1, description="its strength at black and at white, a fraction of `amount`; "
                         "between them it follows 4 * l * (1 - l)")
    seed: int


class Vignette(_Effect):
    """The picture darkened towards the corners, multiplied on display-encoded values:
    1 - amount * clip((r - inner) / (1 - inner), 0, 1) ** power, r 0 at the centre and 1
    in a corner, measured in each axis's half-size."""

    type: Literal["vignette"]
    amount: float = Field(ge=0, le=1)
    inner: float = Field(ge=0, lt=1, description="where it starts, as r")
    power: float = Field(gt=0)


class Halation(_Effect):
    """Light glowing around what is bright, screened over the display-encoded picture: the
    BT.709 luminance above `threshold` (ramping to full over `knee`), blurred, less
    `core` of itself where it is bright, tinted `colour` and scaled by `strength`."""

    type: Literal["halation"]
    threshold: float = Field(ge=0, le=1)
    knee: float = Field(gt=0)
    width: float = Field(gt=0, description="the glow's Gaussian sigma, a fraction of the comp's height")
    core: float = Field(ge=0, le=1)
    colour: tuple[float, float, float] = Field(description="display-encoded R, G, B, each 0 to 1")
    strength: float = Field(ge=0)


class Slices(_Part):
    """Horizontal bands of the split picture thrown sideways."""

    count: int = Field(ge=1, description="bands a frame at full strength (fewer as the envelope falls)")
    height: tuple[float, float] = Field(description="the shortest and tallest band, fractions of the comp's height")
    offset: float = Field(gt=0, description="the standard deviation of a band's throw, a fraction of the comp's width")


class RgbSplit(_Effect):
    """Red moved right and blue left by `shift` (a fraction of the comp's width), with
    `slices` of the picture thrown sideways if given, the bands new every frame from
    `seed` and the frame's index."""

    type: Literal["rgb_split"]
    shift: float = Field(ge=0)
    slices: Slices | None = None
    seed: int

    @model_validator(mode="after")
    def _bands(self) -> RgbSplit:
        assert self.slices is None or 0 < self.slices.height[0] <= self.slices.height[1] <= 1, (
            "slices.height is [shortest, tallest], fractions of the comp's height")
        return self


class Datamosh(_Effect):
    """At each cut in `at`, the outgoing shot's last frame pushed on by the incoming shot's
    motion for `length`, as a decoder that lost the keyframe moves an old picture by new
    motion vectors: block motion found between consecutive composited frames, scaled by
    `motion`, and the incoming picture mixed back in with weight (j / n) ** ease on the
    cut's j-th frame of n."""

    type: Literal["datamosh"]
    at: list[str] = Field(min_length=1, description="the cuts, comp positions", json_schema_extra={"x-time": "position"})
    length: str = _time("layer", "how long each lasts from its cut")
    motion: float = Field(gt=0, description="how far the vectors push, 1 as found")
    block: float = Field(gt=0, description="a motion block's side, a fraction of the comp's height")
    search: float = Field(gt=0, description="how far a block's match is searched, a fraction of the comp's height")
    ease: float = Field(gt=0)


Effect = Annotated[Grain | Vignette | Halation | RgbSplit | Datamosh, Field(discriminator="type")]


class CompFile(_Part):
    """`comps/ID.json`: a comp's size, rate, end, beat grid and layers, in stack order."""

    id: CompId
    size: tuple[int, int]
    rate: Rate
    end: str = _time("position", "where the comp ends; every comp starts at 0s")
    beats: BeatsFrom | None = None
    markers: list[Marker] = Field(default_factory=list)
    layers: list[Annotated[FootageLayer | AudioLayer | GraphicsLayer | PrecompLayer, Field(discriminator="type")]] = Field(
        description="in stack order: a later layer is drawn over an earlier one")
    transitions: list[Transition] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list, description="picture effects on the finished frame, in order "
                                  "(05-motion-graphics.md, Picture effects)")

    @model_validator(mode="after")
    def _references(self) -> CompFile:
        ids = [layer.id for layer in self.layers]
        assert len(set(ids)) == len(ids), f"comp {self.id}: layer ids are not unique"
        footage = {layer.id for layer in self.layers if layer.type == "footage"}
        for transition in self.transitions:
            for name in transition.layers:
                assert name in footage, f"comp {self.id}: a {transition.type} is on footage layers, and {name!r} is not one"
        assert all(side > 0 for side in self.size), f"comp {self.id}: size {self.size} is not positive"
        kinds = [effect.type for effect in self.effects]
        assert kinds[:kinds.count("datamosh")] == ["datamosh"] * kinds.count("datamosh"), (
            f"comp {self.id}: a datamosh moves the composited frames, so it comes before the other effects")
        if self.beats is not None:
            audio = {layer.id for layer in self.layers if layer.type == "audio"}
            for name in self.beats.from_layers:
                assert name in audio, f"comp {self.id}: beats come from audio layers, and {name!r} is not one"
        return self
