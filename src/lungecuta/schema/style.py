"""Styles, `styles/ID.json` (docs/design/03-project-format.md#styles).

A style holds tracks of speed, position, scale, rotation, opacity, exposure and the motion
blur shutter, each in beats (or seconds or frames) relative to the anchor it is placed at,
and an `intensity` that moves every value from its neutral (1 for speed, scale and opacity,
0 for position, rotation, exposure and the shutter) towards the style's. A track for a
property the engine does not have is a validation error, not ignored.

A look is a style with a `grade` (operations, or serial nodes of them), which a clip's
grade uses as a node; it may have tracks too, and a style needs tracks or a grade."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .comp import GradeGraph, GradeOp

StyleId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class StyleKey(_Part):
    """A key at a time relative to the style's anchor (negative before it)."""

    at: str = Field(description="a span from the anchor, negative before it",
                    json_schema_extra={"x-time": "style"})
    v: float | tuple[float, float] = Field(description="the track's value; for position, x and y")
    ease: Literal["in", "out", "in_out", "hold"] | None = None


class Param(_Part):
    default: float
    min: float
    max: float

    @model_validator(mode="after")
    def _range(self) -> Param:
        assert self.min <= self.default <= self.max, f"default {self.default} is outside {self.min} to {self.max}"
        return self


class Tracks(_Part):
    speed: list[StyleKey] | None = Field(default=None, min_length=1,
                                         description="source seconds per layer second; 1 outside the track")
    position: list[StyleKey] | None = Field(default=None, min_length=1,
                                            description="x and y added to the layer's position, fractions of the comp's "
                                            "width and height; 0 outside the track")
    scale: list[StyleKey] | None = Field(default=None, min_length=1,
                                         description="a multiplier on the layer's scale; 1 outside the track")
    rotation: list[StyleKey] | None = Field(default=None, min_length=1,
                                            description="degrees added to the layer's rotation; 0 outside the track")
    opacity: list[StyleKey] | None = Field(default=None, min_length=1,
                                           description="a multiplier on the layer's opacity, 0 to 1; 1 outside the track")
    exposure: list[StyleKey] | None = Field(default=None, min_length=1,
                                            description="stops added in linear light (1 doubles the light), a flash or a "
                                            "dip; 0 outside the track; footage and precomps")
    shutter_deg: list[StyleKey] | None = Field(
        default=None, min_length=1, description="the motion blur shutter in degrees inside the track, the layer's own "
        "outside it (06-editing.md, Motion blur)")

    @model_validator(mode="after")
    def _values(self) -> Tracks:
        for name in type(self).model_fields:
            for key in getattr(self, name) or []:
                assert isinstance(key.v, tuple) == (name == "position"), (
                    f"a {name} key holds {'x and y' if name == 'position' else 'one number'}, not {key.v}")
        for key in self.speed or []:
            assert key.v >= 0, f"a speed of {key.v}: a style's speed track cannot run backwards"
        for key in self.scale or []:
            assert key.v > 0, f"a scale of {key.v}"
        for key in self.opacity or []:
            assert 0 <= key.v <= 1, f"an opacity of {key.v}"
        for key in self.shutter_deg or []:
            assert 0 <= key.v <= 720, f"a shutter of {key.v} degrees"
        assert any(getattr(self, name) for name in type(self).model_fields), "a style's tracks need a track"
        return self


class MadeBy(_Part):
    """The technique that wrote a style, what it was given, and a digest of what it came to
    (`was`). The file is the project's: an edited one is used as it is by the next placement
    that comes to the same."""

    technique: str
    style: str
    given: dict[str, Any] = Field(default_factory=dict)
    was: str | None = Field(default=None, description="a digest of the style as the technique made it: a placement that comes to "
                            "another (other values, another rate or tempo) gets a style of its own")


class StyleFile(_Part):
    id: StyleId
    name: str
    anchor: Literal["beat", "cut"] = Field(default="beat", description="where its anchor lands: on the comp's beat grid, "
                                           "exactly, or as a cut does, at any time and on the first frame at or after it, "
                                           "so a key at 0 is on the first frame of the shot that begins there")
    params: dict[Literal["intensity"], Param] = Field(default_factory=dict)
    tracks: Tracks | None = None
    grade: list[GradeOp] | GradeGraph | None = Field(
        default=None, description="a look: the grade a clip's node applies when it names this style")
    made_by: MadeBy | None = None

    @model_validator(mode="after")
    def _something(self) -> StyleFile:
        assert self.tracks is not None or self.grade, "a style needs tracks, a grade (a look), or both"
        if isinstance(self.grade, GradeGraph):
            assert all(node.look is None for node in self.grade.nodes), (
                f"look {self.id}: its nodes hold operations, not other looks"
            )
        return self
