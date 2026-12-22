"""Techniques (docs/design/11-craft.md): editing moves kept as data, found by what the viewer
sees and put on a comp as one edit.

A card (`schema/technique.py`) says what a move looks like, when it works and when it does
not, and holds the operations that make it, with expressions (`arithmetic.py`) where a value
depends on the comp or on a parameter. `plan` works a card out for one place in one comp:
the styles and pages it writes into the project, which then owns them, and its steps as
`lungecuta op batch` takes them."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import pictures
from .arithmetic import fill, joined, rounded, summed, used
from .files import json_text, write_atomic
from .library import files, personal
from .literals import (BeatSpan, Field, Frames, Seconds, format_literal, parse_literal, position_literal, resolve_position,
                       resolve_span)
from .media import Project, load_record
from .schema.style import MadeBy, StyleFile
from .schema.technique import Technique, is_check
from .ticks import TICKS_PER_SECOND, first_frame_at_or_after, parse_rate, ticks_per_frame

FOLDER = "techniques"
LITTLE = set("a an and as at by for from in into is it its my me of on or so that the their them then this to up with".split())
PAGES = "pages"  # beside a shelf's techniques


def card(name: str, project: Path | None) -> tuple[Technique, str, Path]:
    """Technique `name`, the shelf it is from and its file."""
    found = files(FOLDER, "*.json", project)
    assert name in found, f"no technique {name!r}; lungecuta techniques lists them"
    shelf, path = found[name]
    try:
        technique = Technique.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError as error:
        raise AssertionError(f"{path} is no technique card: {error}") from error
    assert technique.id == name, f"{path} holds technique {technique.id!r}"
    return technique, shelf, path


def _words(*texts: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", " ".join(texts).lower()))


def _finds(word: str, among: set[str]) -> bool:
    """Whether a word somebody asks with is among a card's: the same, or one of the two from four
    letters on with up to three more on the other (beat, beats; black, blackout; not back and
    backwards), and in Korean from two on with any, since its words end in particles."""
    for other in among:
        short, long = sorted((word, other), key=len)
        if long.startswith(short) and (short == long or (
                len(short) >= 4 and len(long) - len(short) <= 3 if short.isascii() else len(short) >= 2)):
            return True
    return False


def listing(words: tuple[str, ...], family: str | None, project: Path | None) -> dict[str, Any]:
    """All the techniques, by family; or those that `words` find, the likeliest first. A word
    counts for more the fewer cards have it (everything is on a cut or a beat), and twice in a
    card's name or its other names; what comes to under half of the likeliest is left out.
    Words that find none say so, since the cards are in English and the person may not be."""
    asked = _words(*words) - LITTLE
    assert asked or not words, f"{' '.join(words)!r}: words to look for, such as what the viewer sees"
    cards = {name: card(name, project) for name in files(FOLDER, "*.json", project)}
    named = {name: _words(one.id, one.name, *one.words) for name, (one, _, _) in cards.items()}
    says = {name: _words(one.family, one.looks, one.use) for name, (one, _, _) in cards.items()}
    counts = {name: 0.0 for name in cards}
    for word in asked:
        having = [name for name in cards if _finds(word, named[name] | says[name])]
        for name in having:
            counts[name] += (2 if _finds(word, named[name]) else 1) / len(having)
    least = max(counts.values(), default=0) / 2
    out = [one for name, (one, _, _) in cards.items()
           if (family is None or one.family == family) and (not asked or (counts[name] > 0 and counts[name] >= least))]
    out.sort(key=lambda one: (-counts[one.id], one.family, one.id))
    found = [{"technique": one.id, "name": one.name, "family": one.family, "on": one.on, "looks": one.looks}
             | ({} if cards[one.id][1] == "lungecuta" else {"from": cards[one.id][1]}) for one in out]
    if found:
        return {"techniques": found}
    return {"techniques": [], "note": f"nothing is found by {' '.join(words)!r}: lungecuta's techniques are described in "
                                      "English, so say in English what the viewer sees, or give no words to list them all"}


def shown(name: str, project: Path | None) -> dict[str, Any]:
    """A card whole, as it is written, with where it lies."""
    technique, shelf, path = card(name, project)
    return {"technique": technique.model_dump(mode="json", exclude_unset=True), "from": shelf, "file": str(path)}


def keep(name: str, project: Path) -> dict[str, Any]:
    """Copy a project's technique into the person's library, with the pages it uses. A file of
    theirs that says something else is never written over."""
    technique, shelf, path = card(name, project)
    assert shelf == "project", f"{name} is not the project's: it is in {path}"
    kept = {personal() / FOLDER / path.name: path}
    for page in technique.pages:
        source = project / PAGES / page if (project / PAGES / page).exists() else project / "graphics" / page
        assert source.is_file(), f"{name} uses the page {page}, which is not in the project"
        kept[personal() / PAGES / page] = source
    texts = {place: source.read_text(encoding="utf-8") for place, source in kept.items()}
    others = [str(place) for place, text in texts.items() if place.exists() and place.read_text(encoding="utf-8") != text]
    assert not others, (f"the library has another {' and another '.join(others)}: give this one a name of its own, or move that "
                        "one away; nothing was written")
    for place, text in texts.items():
        write_atomic_in(place, text)
    return {"technique": name, "kept": [str(place) for place in kept]}


def write_atomic_in(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, text)


# ---- a card worked out for a place in a comp ------------------------------------------------

@dataclass
class Plan:
    """What applying a technique does: the files it writes and the steps it runs."""

    technique: Technique
    params: dict[str, Any]
    steps: list[dict[str, Any]]
    check: list[str]
    styles: dict[str, StyleFile] = field(default_factory=dict)  # those to write, by file name
    pages: dict[str, Path] = field(default_factory=dict)
    named: dict[str, str] = field(default_factory=dict)  # the card's name of a style -> the project's

    def files(self, project: Project) -> dict[Path, str]:
        """The files its steps name that the project does not have, which `run_steps` writes with them."""
        styles = {project.directory / "styles" / f"{name}.json": json_text(style.model_dump(mode="json", exclude_unset=True))
                  for name, style in self.styles.items()}
        return styles | {project.directory / "graphics" / name: path.read_text(encoding="utf-8")
                         for name, path in self.pages.items()}

    def said(self) -> dict[str, Any]:
        """What the one who asked for it needs next: what was set, and how to see it."""
        return {"technique": self.technique.id, "params": self.params, "styles": sorted(set(self.named.values())),
                "check": self.check, "fails": self.technique.fails}


def _spans(rate, grid, anchor: int, end: int) -> tuple[dict[str, Any], Any]:
    """The functions of time a card has: positions and spans as the literals they are written
    in, frames as whole numbers. And `pos` as the commands that look have it, in a comp of `end`
    frames."""
    tick = ticks_per_frame(rate)
    position = lambda text: resolve_position(parse_literal(text, Field.POSITION), rate=rate, grid=grid)
    frame = lambda text: first_frame_at_or_after(position(text), rate)
    number = lambda value: f"{value:.6f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)

    def pos(text: str, span: str) -> str:
        """The position a span after another (before it, for a negative one): frames counted
        from the frame it lands on, beats on the grid, seconds to the frame they land on."""
        literal = parse_literal(span, Field.STYLE)
        if isinstance(literal, Frames):
            return f"f:{frame(text) + literal.count}"
        ticks = position(text) + resolve_span(literal, anchor=position(text), rate=rate, grid=grid)
        if isinstance(literal, BeatSpan):
            return format_literal(position_literal(ticks, "b", rate=rate, grid=grid))
        return f"f:{first_frame_at_or_after(ticks, rate)}"

    def look(text: str, span: str) -> str:
        """`pos` for a command that only looks: what would run over an end of the comp stops there."""
        literal, at = parse_literal(span, Field.STYLE), position(text)
        if isinstance(literal, BeatSpan) and grid is not None and not grid.contains(grid.coordinate_at(at) + literal.count):
            return "f:0" if literal.count < 0 else f"f:{end}"
        there = at + resolve_span(literal, anchor=at, rate=rate, grid=grid)
        if there < 0 or first_frame_at_or_after(there, rate) > end:
            return "f:0" if there < 0 else f"f:{end}"
        return pos(text, span)

    def fits(text: str, span: str) -> bool:
        """Whether the place a span after a position is in the comp, and among its beats for one in beats."""
        literal, at = parse_literal(span, Field.STYLE), position(text)
        if isinstance(literal, BeatSpan) and not (grid is not None and grid.times[0] <= at <= grid.times[-1]
                                                  and grid.contains(grid.coordinate_at(at) + literal.count)):
            return False
        return first_frame_at_or_after(at + resolve_span(literal, anchor=at, rate=rate, grid=grid), rate) <= end

    def beats_before(text: str) -> float:
        """How many beats there are before a position."""
        assert grid is not None and grid.times[0] <= position(text) <= grid.times[-1], f"{text} is not among the comp's beats"
        return float(grid.coordinate_at(position(text)))

    def in_frames(span: str) -> float:
        """A span from the place the technique is put, in frames."""
        return float(resolve_span(parse_literal(span, Field.STYLE), anchor=anchor, rate=rate, grid=grid) / tick)

    def part(span: str, share: float) -> str:
        """A share of a span, in its unit; frames that would not be whole, in seconds."""
        literal = parse_literal(span, Field.STYLE)
        if isinstance(literal, BeatSpan):
            return f"b:{number(float(literal.count) * share)}"
        if isinstance(literal, Seconds):
            return f"{number(round(literal.ticks / TICKS_PER_SECOND * share, 5))}s"
        count = literal.count * share
        return f"f:{round(count)}" if abs(count - round(count)) < 1e-9 else f"{number(round(float(count / rate), 5))}s"

    def plus(a: str, b: str) -> str:
        """Two spans end to end, in their unit when they share one, else in seconds."""
        one, two = (parse_literal(span, Field.STYLE) for span in (a, b))
        if type(one) is type(two) and not isinstance(one, Seconds):
            return f"{'b' if isinstance(one, BeatSpan) else 'f'}:{number(float(one.count + two.count))}"
        return f"{number(round((in_frames(a) + in_frames(b)) / float(rate), 5))}s"

    return {"pos": pos, "frame": frame, "late": lambda text: float(frame(text) - Fraction(position(text), tick)),
            "beats_before": beats_before, "fits": fits, "in_frames": in_frames, "whole": lambda span: max(1, round(in_frames(span))),
            "part": part, "plus": plus, "minus": lambda span: part(span, -1.0),
            "beats": lambda n: f"b:{number(n)}", "frames": lambda n: f"f:{round(n)}",
            "seconds": lambda n: f"{number(round(float(n), 5))}s"}, look


def pieces(text: str, by: str) -> int:
    """How many pieces `pages/words.html` parts a text into: its words, letters or lines, blank
    ones not counted."""
    parts = text.split("\n") if by == "line" else list(text) if by == "letter" else text.split()
    return sum(bool(part.strip()) for part in parts)


def noise(seed: int, k: int) -> float:
    """A number from -1 to 1 for each `k`, the same every time for the same seed."""
    digest = hashlib.sha256(f"{seed}:{k}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 63 - 1


def _in_stops(project: Project, count: float) -> float:
    """What `count` stops of light are in the working space's code values, at 18 % grey: what
    a primary grade's `offset` adds for them (its curve is logarithmic there)."""
    import numpy as np

    from . import color
    from .grade import GREY

    settings = project.file.color
    pixels = np.array([[[GREY] * 3, [GREY * 2.0 ** count] * 3]], np.float32)
    color.cpu_processor(settings.config, settings.linear, settings.working).applyRGB(pixels)
    return float(pixels[0, 1, 0] - pixels[0, 0, 0])


def _layers(project: Project, edit, resolved) -> dict[str, Any]:
    """The functions of layers a card has."""
    placed = {item.layer.id: item for item in (*resolved.cuts, *resolved.nests, *resolved.overlays)}

    def item(name: str):
        assert name in placed, f"{name!r} is no layer with a picture"
        return placed[name]

    def cut(name: str):
        assert name in {c.layer.id for c in resolved.cuts}, f"{name} is not a footage layer"
        return placed[name]

    def constant(name: str, prop: str, neutral):
        value = (edit.layer(name).get("transform") or {}).get(prop, neutral)
        assert not isinstance(value, dict), f"{name}'s {prop} has keys; this needs a constant one"
        return value

    def scaled(name: str, by: float):
        value = constant(name, "scale", 1.0)
        return [part * by for part in value] if isinstance(value, list) else value * by

    def cover(media: str) -> list[float]:
        """The part of a clip's frame (or a photo's) that fills the comp when it covers it."""
        from .geometry import shown_size

        record = load_record(project, media)
        size, turned = (record.image.size, 0) if record.image is not None else (record.probe.video.size, record.probe.video.rotation)
        width, height = shown_size(size, turned)
        comp_w, comp_h = resolved.comp.size
        scale = max(comp_w / width, comp_h / height)
        return [comp_w / (width * scale), comp_h / (height * scale)]

    def shows(name: str, frame: int) -> int:
        """The source frame a footage layer shows on a comp frame."""
        one = cut(name)
        assert one.first <= frame < one.end, f"comp frame {frame} is outside {name}"
        return one.source_frame(frame)

    def middle(name: str) -> float:
        """How far into a frame of its clip a key on a layer's source time aims to show that
        frame, whatever the key's own rounding: half of it, but nothing where a time between
        two frames is their blend, one made between them, or the nearest of them."""
        return 0.5 if cut(name).retime is None else 0.0

    def in_clip(name: str, span: str) -> str:
        """A span of a layer's clip in whole frames of it, as `slip` takes one."""
        literal = parse_literal(span, Field.STYLE)
        assert isinstance(literal, Frames | Seconds), f"{span}: a span of a clip is in frames of it or seconds"
        if isinstance(literal, Frames):
            return f"f:{literal.count}"
        return f"f:{round(literal.ticks / ticks_per_frame(parse_rate(cut(name).record.time.rate)))}"

    def until(name: str) -> str:
        """Where a layer ends, as a position in the unit its times are written in."""
        layer = edit.layer(name)
        ticks = edit.start(layer) + edit.span(layer, "out")
        if ticks % ticks_per_frame(resolved.rate) and resolved.grid is not None and ticks <= resolved.grid.times[-1]:
            return format_literal(position_literal(ticks, "b", rate=resolved.rate, grid=resolved.grid))
        return f"f:{item(name).end}"

    def on_screen(first: int, end: int) -> list[str]:
        """The footage and precomp layers on screen at any of the comp frames from `first` to
        before `end`, in the order they come."""
        seen = [one for one in (*resolved.cuts, *resolved.nests) if one.first < end and one.end > first]
        return [one.layer.id for one in sorted(seen, key=lambda one: one.first)]

    def begins(name: str) -> int:
        """The comp frame a layer's own time begins on where it is seen: its first, but for one a
        dissolve brings in early, which has no time of its own before its start."""
        one = item(name)
        return max(one.first, first_frame_at_or_after(one.start, resolved.rate))

    def opens(name: str) -> str:
        """Where `begins` is as a position: the layer's start as it is written, when it starts there."""
        layer = edit.layer(name)
        return layer["start"] if not edit.span(layer, "in") else f"f:{begins(name)}"

    return {"first": lambda name: item(name).first, "end": lambda name: item(name).end, "shows": shows, "until": until,
            "middle": middle, "in_clip": in_clip, "on_screen": on_screen, "begins": begins, "opens": opens,
            "source_rate": lambda name: float(parse_rate(cut(name).record.time.rate)),
            "kind": lambda name: item(name).layer.type,
            "scaled": scaled, "placed": lambda name: constant(name, "position", [0.5, 0.5]), "cover": cover,
            "has_sound": lambda name: bool(edit.layer(name).get("sound"))}


def _starts(edit, item) -> str:
    """Where a layer comes on screen, as it is written when it starts there, else its frame."""
    layer = edit.layer(item.layer.id)
    return layer["start"] if not edit.span(layer, "in") else f"f:{item.first}"


def _said(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _the_shot(resolved, found: list, index: int, where: str) -> str:
    """Of the layers a technique could mean at a place, the one that is the picture there."""
    names = [part.layer.id for part in found]
    if len(names) > 1:
        makes = {name.split("/")[0] for name in pictures.picture(resolved, index)}
        names = [name for name in names if name in makes] or names
    assert len(names) == 1, f"{_said(names)} make the picture {where} together: name the one it goes on with --layer"
    others = pictures.copies(resolved, names[0], index)
    assert not others, (
        f"{_said([names[0], *others])} show one clip {where} and are one picture (a cut-out, an echo), which a move on one of them "
        "pulls apart: put the technique on before the copies are made, or name the layer it goes on with --layer")
    return names[0]


def _where(technique: Technique, edit, resolved, at: str | None, layer_id: str | None) -> dict[str, Any]:
    """The place a technique goes: the cut with its two shots, the layer, or the position. A
    layer that is never seen (a j-cut's, which only sounds) is not one of them."""
    parts = {part.layer.id: part for part in (*resolved.cuts, *resolved.nests, *resolved.overlays)}
    kinds = {layer.id: layer.type for layer in resolved.comp.layers}
    hidden = {name for name, part in parts.items() if pictures.unseen(part)}
    shots = [part for part in (*resolved.cuts, *resolved.nests) if part.layer.id not in hidden]
    frame = lambda text: first_frame_at_or_after(
        resolve_position(parse_literal(text, Field.POSITION), rate=resolved.rate, grid=resolved.grid), resolved.rate)
    asked = [] if layer_id is None else layer_id.split(",")
    for name in asked:
        edit.layer(name)  # or its message, naming the layers
        assert name in parts, f"{name} has no picture for {technique.id} to act on"
        assert name not in hidden, f"{name} is never seen: its opacity is 0 all through"
    assert len(asked) <= (2 if technique.on == "cut" else 1), (
        f"{technique.id} goes on {'a cut: --layer names the shot after it, or both as BEFORE,AFTER' if technique.on == 'cut' else 'one layer'}")
    if asked and at is None:
        at = _starts(edit, parts[asked[-1]])
    if technique.on in ("comp", "whole"):
        assert at is not None or technique.on == "whole", f"{technique.id} goes at a position in the comp: give --at"
        return {"at": at if at is not None else "f:0", "layer": layer_id}
    takes = lambda name: f"{technique.id} goes on {' and '.join(technique.takes)} layers, and {name} is {kinds[name]}"
    if technique.on == "cut":
        assert at is not None, f"{technique.id} goes on a cut: give --at, or the shot after the cut as --layer"
        here = frame(at)
        before, after = [one for one in shots if one.end == here], [one for one in shots if one.first == here]
        after = [one for one in after if not asked or one.layer.id == asked[-1]]
        before = [one for one in before if len(asked) < 2 or one.layer.id == asked[0]]
        if not before or not after:
            on_it = [one for one in resolved.comp.transitions if one.type == "dissolve" and any(
                cut.layer.id == one.layers[1] and cut.cut_frame == here for cut in resolved.cuts)]
            assert not on_it, (f"{at} is comp frame {here}, and a dissolve is on that cut already, both shots on screen: "
                               f"{technique.id} goes on a straight cut")
            meets = sorted({one.first for one in shots} & {one.end for one in shots}, key=lambda f: abs(f - here))[:4]
            raise AssertionError(f"{at} is comp frame {here}, and no shot ends there as another begins; the nearest cuts are "
                                 + (", ".join(f"f:{f}" for f in meets) or "none"))
        first = asked[0] if len(asked) == 2 else _the_shot(resolved, before, here - 1, "before the cut")
        second = asked[-1] if asked else _the_shot(resolved, after, here, "after the cut")
        for name in (first, second):
            assert kinds[name] in technique.takes, takes(name)
        return {"at": at, "layer": second, "before": first, "after": second}
    if asked:
        name = asked[0]
        assert kinds[name] in technique.takes, takes(name)
    else:
        assert at is not None, f"{technique.id} goes on a shot: give --layer, or --at a position it is on screen"
        here = frame(at)
        on = [one for one in parts.values() if one.first <= here < one.end and one.layer.id not in hidden
              and kinds[one.layer.id] in technique.takes]
        assert on, f"no {' or '.join(technique.takes)} layer is on screen at {at} (comp frame {here})"
        footage = [one for one in on if kinds[one.layer.id] != "graphics"]
        name = _the_shot(resolved, footage, here, f"at {at}") if footage else max(on, key=lambda one: list(kinds).index(one.layer.id)).layer.id
    item = parts[name]
    assert item.first <= frame(at) < item.end, (
        f"{at} is comp frame {frame(at)}, and {name} is on screen from {item.first} to {item.end - 1}")
    return {"at": at, "layer": name}


def _given(technique: Technique, given: dict[str, Any], names: dict[str, Any]) -> dict[str, Any]:
    unknown = set(given) - set(technique.params)
    assert not unknown, (f"{technique.id} has no parameter {', '.join(sorted(unknown))}; it has "
                         + (", ".join(technique.params) or "none"))
    out = {}
    for name, parameter in technique.params.items():
        value = given.get(name)
        if value is None:
            value = fill(parameter.default, names | out)  # a default may follow from the parameters before it
        if value is None:
            assert parameter.optional, f"{technique.id} needs {name}: {parameter.about}"
        else:
            parameter.check(name, value)
        out[name] = value
    return out


def plan(project: Project, name: str, comp: str, at: str | None = None, layer: str | None = None,
         given: dict[str, Any] | None = None) -> Plan:
    """Work technique `name` out for a place in a comp, as the comp is now (inside a batch,
    as the steps before it left it). Nothing is written."""
    from . import ops
    from .comp import resolve
    from .schema.comp import CompFile

    technique, _, _ = card(name, project.directory)
    edit = ops.Edit.open(project, comp)
    resolved = resolve(project, CompFile.model_validate(edit.data))
    place = _where(technique, edit, resolved, at, layer)
    rate, grid = resolved.rate, resolved.grid
    anchor = resolve_position(parse_literal(place["at"], Field.POSITION), rate=rate, grid=grid)
    width, height = resolved.comp.size
    spans, look = _spans(rate, grid, anchor, resolved.end)
    names: dict[str, Any] = {
        "abs": abs, "min": min, "max": max, "sum": summed, "len": len, "join": joined, "pieces": pieces,
        "in_stops": lambda n: _in_stops(project, n), "round": rounded, "int": int, "floor": math.floor,
        "ceil": math.ceil, "sin": math.sin, "cos": math.cos, "exp": math.exp, "pi": math.pi, "noise": noise,
        **spans, **_layers(project, edit, resolved), **place, "comp": comp,
        "rate": float(rate), "width": width, "height": height, "aspect": width / height, "comp_end": f"f:{resolved.end}",
        "on_grid": grid is not None and grid.times[0] <= anchor <= grid.times[-1],
        "music": edit.comp.beats.from_layers[0] if edit.comp.beats is not None else None}
    own = [*technique.params, *technique.let]
    assert not set(own) & set(names), f"{technique.id}: {', '.join(sorted(set(own) & set(names)))} is a name cards have already"
    names["beat"] = None
    if names["on_grid"] and anchor < grid.times[-1]:
        here = grid.coordinate_at(anchor)
        after = min(here + 1, len(grid.times) - 1)
        names["beat"] = float((grid.time_at(after) - grid.time_at(here)) / (after - here) / TICKS_PER_SECOND)
    params = _given(technique, given or {}, names)
    names |= params
    for key, expression in technique.let.items():
        names[key] = fill(expression, names)
    for rule in technique.must:
        assert fill(rule.that, names), f"{technique.id}: {fill(rule.says, names)}"
    values = {key: value for key, value in names.items() if not callable(value)}
    out = Plan(technique, params, [], [])
    steps = fill(technique.steps, names)
    named = {step[key] for step in steps for key in ("style", "look", "page") if key in step}
    for template in technique.styles:
        if template["id"] not in named:  # what was given leaves it out
            continue
        made = fill(template, names)
        by = MadeBy(technique=technique.id, style=template["id"], was=hashlib.sha256(json.dumps(made, sort_keys=True).encode()).hexdigest()[:16],
                    given={key: values[key] for key in sorted(used(template) & set(values))})
        style = StyleFile.model_validate(made | {"made_by": by})
        kept, taken = None, {**out.styles}
        for path in sorted((project.directory / "styles").glob("*.json")):
            other = StyleFile.model_validate_json(path.read_text(encoding="utf-8"))
            taken[other.id] = other
            if other.made_by is not None and other.made_by.model_copy(update={"given": by.given}) == by:
                kept = other.id
        if kept is None:
            kept = next(n for n in (template["id"], *(f"{template['id']}.{k}" for k in range(2, 10_000))) if n not in taken)
            out.styles[kept] = style.model_copy(update={"id": kept})
        out.named[template["id"]] = kept
    for page in technique.pages:
        if f"graphics/{page}" in named and not (project.directory / "graphics" / page).exists():
            found = files(PAGES, page, project.directory)
            assert found, f"{technique.id} uses the page {page}, which is on no shelf"
            out.pages[page] = next(iter(found.values()))[1]
    out.steps = [step | {key: out.named[step[key]] for key in ("style", "look") if step.get(key) in out.named}
                 for step in steps]
    out.check = [line for line in fill(technique.check, names | {"pos": look}) if line is not None]
    for line in out.check:
        assert is_check(line), f"{technique.id}: {line!r} is not one lungecuta command that looks"
    return out
