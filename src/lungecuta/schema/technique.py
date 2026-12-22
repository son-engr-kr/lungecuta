"""Techniques, `techniques/ID.json` (docs/design/11-craft.md, Techniques): an editing move as
data, with what the viewer sees, when it works and when it does not, its parameters, the
operations that make it, how to check that it landed, and where what it says comes from."""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

FAMILIES = ("cut", "time", "camera", "transition", "light", "layer", "type", "look", "sound")
KINDS = {"number": (int, float), "integer": int, "span": str, "position": str, "text": str, "choice": str,
         "flag": bool, "media": str, "layer": str, "pair": list, "list": list}
PAGE = r"^[A-Za-z0-9][A-Za-z0-9._-]*\.html$"
PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PATHS = {"file", "css_file"}  # the operations' parameters that read a file of any name
LOOKS = ("audio-check", "flash", "framing", "lint", "moments", "review", "scope", "sheet", "still", "subject")
WHOLE = re.compile(r"\{=[^{}]*\}")  # a string that is one expression
CHECK = re.compile(rf"lungecuta ({'|'.join(LOOKS)})( [^;|&<>$`\\\n]*)?")


def is_check(line: str) -> bool:
    """Whether a line is one lungecuta command that looks, and nothing a shell would run beside it."""
    return CHECK.fullmatch(line) is not None and "--out" not in line


def every_step(items: list[Any]) -> Iterator[dict[str, Any]]:
    """The steps of a card, those a repeat stands for among them."""
    for item in items:
        assert isinstance(item, dict), f"{item!r} is not a step"
        yield from every_step(item["items"]) if "repeat" in item else [item]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Parameter(_Part):
    """What the one applying a technique may set. One without a `default` has to be given,
    unless it is `optional`: then it is None in the expressions until someone gives it."""

    type: Literal["number", "integer", "span", "position", "text", "choice", "flag", "media", "layer", "pair", "list"]
    about: str = Field(min_length=1, description="what it changes on screen or in the sound")
    default: Any = None
    optional: bool = False
    choices: list[str] | None = None
    min: float | None = None
    max: float | None = None
    origin: str | None = Field(default=None, description="where the default comes from: a source's name in `sources`, "
                               "`past projects`, `the comp`, or `by eye`, a starting point that nobody measured")

    @model_validator(mode="after")
    def _said(self) -> Parameter:
        assert (self.type == "choice") == (self.choices is not None), "a choice, and only a choice, has choices"
        assert self.default is None or self.origin is not None or self.type in ("choice", "flag"), (
            "a default says where it comes from (`origin`)")
        if self.default is not None and not (isinstance(self.default, str) and WHOLE.fullmatch(self.default)):
            self.check("its default", self.default)  # one that is worked out is checked when it is
        return self

    def check(self, name: str, value: Any) -> None:
        kind = KINDS[self.type]
        assert isinstance(value, kind) and (self.type == "flag" or not isinstance(value, bool)), (
            f"{name} is a {self.type}, not {value!r}")
        assert self.type != "choice" or value in self.choices, f"{name} is one of {', '.join(self.choices)}, not {value!r}"
        assert self.type != "pair" or len(value) == 2, f"{name} is a pair, not {value!r}"
        for bound, wrong in ((self.min, lambda b: value < b), (self.max, lambda b: value > b)):
            assert bound is None or not wrong(bound), f"{name} is from {self.min} to {self.max}, not {value}"


class Must(_Part):
    """What has to hold for a card to be worked out with what it was given, and what is said
    when it does not."""

    that: str = Field(pattern=f"^{WHOLE.pattern}$", description="an expression that is true when it holds")
    says: str = Field(min_length=1, description="what is wrong and what to give instead, with expressions")


class Source(_Part):
    name: str
    url: str | None = None
    says: str = Field(min_length=1, description="what was read there, in one's own words")


class Technique(_Part):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$")]
    name: str
    family: Literal["cut", "time", "camera", "transition", "light", "layer", "type", "look", "sound"]
    on: Literal["cut", "shot", "comp", "whole"] = Field(
        description="what it is applied to: the cut where one shot ends and the next begins (`before`, `after`), one "
                    "layer (`layer`), a position in the comp, or the whole comp (from a position, if one is given)")
    takes: list[Literal["footage", "comp", "graphics", "audio"]] = Field(
        default_factory=lambda: ["footage", "comp"], description="the layer types it goes on; for one on a cut, those of "
        "the shots on both sides")
    looks: str = Field(min_length=1, description="what the viewer sees and hears")
    use: str = Field(min_length=1, description="when it works")
    avoid: str = Field(min_length=1, description="when it does not")
    needs: list[str] = Field(default_factory=list, description="what the footage or the project has to have")
    words: list[str] = Field(default_factory=list, description="other names people ask for it by")
    params: dict[str, Parameter] = Field(default_factory=dict)
    let: dict[str, str] = Field(default_factory=dict, description="names worked out from the parameters, in order, for "
                                "the expressions after them")
    must: list[Must] = Field(default_factory=list, description="what has to hold for what was given, in order, after "
                             "`let`: the technique is refused with `says` when one does not")
    styles: list[dict[str, Any]] = Field(default_factory=list, description="style files it writes, with expressions in "
                                         "place of values; a project owns what is written into it")
    pages: list[Annotated[str, StringConstraints(pattern=PAGE)]] = Field(
        default_factory=list, description="graphics pages it puts in the project's graphics/")
    steps: list[dict[str, Any]] = Field(min_length=1, description="operations as lungecuta op batch takes them, with "
                                        "expressions in place of values")
    check: list[str] = Field(min_length=1, description="lungecuta commands that show whether it landed")
    fails: list[str] = Field(min_length=1, description="how it goes wrong, and what to do then")
    sources: list[Source] = Field(default_factory=list)

    @model_validator(mode="after")
    def _named(self) -> Technique:
        named = {source.name for source in self.sources} | {"past projects", "the comp", "by eye"}
        for name, parameter in self.params.items():
            assert parameter.origin is None or parameter.origin in named, (
                f"{name}'s default is from {parameter.origin!r}, which is not among the sources")
        return self

    @model_validator(mode="after")
    def _contained(self) -> Technique:
        """A card can come from anyone, so what it names stays in the project: styles and pages
        have plain names, no step reads a file, and a check is a lungecuta command that looks."""
        for style in self.styles:
            assert PLAIN.fullmatch(str(style.get("id"))), f"a style's id is a plain name, not {style.get('id')!r}"
        for step in every_step(self.steps):
            assert step.get("op") != "batch", "a card's steps are one edit already: put a batch's among them"
            assert not PATHS & set(step), f"a card's step reads no file ({', '.join(sorted(PATHS & set(step)))}): write what is in it in the card"
        for line in self.check:  # as it is written; one that is an expression whole is looked at once it is worked out
            assert re.fullmatch(r"\{=[^{}]*\}", line) or is_check(re.sub(r"\{=[^{}]*\}", "x", line)), (
                f"{line!r} is not a check: one lungecuta command that looks ({', '.join(LOOKS)}), with no --out")
        return self
