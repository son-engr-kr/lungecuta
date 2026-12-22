"""`lungecuta review COMP` (docs/design/11-craft.md, Reviewing an edit): an edit taken apart
the way `lungecuta study` takes a reference, and gone through cut by cut, so that an agent
sees where a viewer would stumble before the person does.

Its shots come from the comp, not from the pictures (`pictures.py`): a shot is a stretch in which one
layer makes the picture, and a layer split in two and going on is one shot. Its frames are the
editor's preview of the proxies, without the graphics over the footage (words are read from
their pages, `wording.py`); a frame with no footage is seen with its graphics.

`signals` are places worth a look, each with what was measured and the craft note that says
when it is a fault. They are not verdicts: a jolt on the drop is a gift. Every threshold here
is *proposed*, but for those a source is named for.
"""
from __future__ import annotations

import math
import queue
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
from PIL import Image, ImageDraw

from . import fx, overlays, pictures, wording
from .comp import MIX_RATE, Resolved, load_comp, resolve
from .files import write_atomic
from .flash import Flashes, luminance_processor
from .geometry import area_resize, fitted_size
from .images import png8, quantize
from .library import files
from .literals import Field, parse_literal, resolve_span
from .look import place_of, stretch
from .measures import Edit, across, equal_run, measure, varied
from .media import Project
from .mixdown import mix
from .moments import DRIFT
from .overlays import captured
from .parallel import in_order
from .pictures import Shot
from .preview import Preview, preview_divisor
from .render import draft_step
from .schema.style import StyleFile
from .seeing import SMALL, Numbers, Seen, feature_print, lab, look_at, numbers, size_of
from .sheet import pages, page_paths
from .study import studied
from .techniques import FOLDER, card
from .ticks import TICKS_PER_SECOND, ticks_per_frame

SHEETS = Path("cache") / "lungecuta" / "review"
PREVIEWS, BLOCK = 4, 24  # how many previews read at once, and how many frames each takes at a time
TILE = 320  # the long side of a tile on the sheet
COLUMNS, ROWS = 6, 6  # three pairs a row
EYE_COLOUR = (255, 255, 0)
WORST = 6  # the most places a signal names
NOTHING = "(nothing)"

AROUND = 0.25  # seconds either side of a cut in which its movement is taken
ACCENT = 1.0  # seconds: a style on a shot's first frame that is over by then, and before the shot is, happens on the cut
STRAIGHT = ("cut", "jump", "punch-in")  # joins with nothing on them

EQUAL = 5  # shots of one length in a row
BEATS_IN_A_ROW = 8  # beats in a row with a cut on each: two bars of four
FLAT = 0.15  # `varied` below this (about 11 %), one shot apart, over at least `ENOUGH` shots
ENOUGH = 8
EYE_FAR, EYE_SHORT = 0.35, 1.0  # frame widths the eye has to go, into a shot shorter than this (seconds)
LIGHT, COLOUR = 20.0, 15.0  # a jump at a cut, in L* and in a*b*
AGAINST = 0.15  # frame widths a second: two movements at least this fast, one against the other
ALIKE = 0.5  # the distance of two feature prints under which a cut joins two views of one thing (review's bench)
MEANT = 3  # jump cuts in one edit from which they are a manner and not a slip (cuts.md)
PUNCH = 1.1  # how much closer or wider the same take goes on without reading as a slip (the punch-in-cut card)
KINDS = 3  # of transition
OFTEN = 0.5  # of the cuts, from `ENOUGH` up, have an effect on them
SMALL_TYPE = 0.025  # of the frame's height
FACE_COVERED = 0.2  # of a face, by words
VIEWS, HIDDEN = 5, 2 / 3  # frames of a text on which its letters are looked for, and how much of one is hidden on all but one
STILL_START, SLOW_START = 0.4, 3.0  # L* a frame in the first second, and seconds to the first cut
BLACK = 5.0  # L* of the first frame
CUT_OFF = -35.0  # dBFS in the last tenth of a second
OPPOSED = -0.4  # cutting and loudness against each other (`measures.together`), and
BY_CHANCE = -1.645  # less often than one time in twenty if they had nothing to do with each other (Fisher's z)
# What an app or a television covers, as shares of the frame: left, top, right, bottom. EBU R 95's
# graphics area for 16:9, and Meta's for its own vertical adverts
SAFE = {"wide": (0.05, 0.05, 0.05, 0.05), "tall": (0.06, 0.14, 0.06, 0.35)}


def filled(cut_into: list[Shot]) -> list[Shot]:
    """The shots a viewer counts: without the stretches at either end that have nothing on
    screen, the first beginning with the comp. Black in the middle is one, as a chapter's end is."""
    kept = list(cut_into)
    while len(kept) > 1 and not kept[-1].layers:
        kept.pop()
    if len(kept) > 1 and not kept[0].layers:
        kept = [Shot(0, kept[1].end, kept[1].layers, kept[1].last), *kept[2:]]
    return kept


class Look(NamedTuple):
    seen: Seen
    like: np.ndarray  # its feature print
    tile: np.ndarray


# ---- the comp's shots ---------------------------------------------------------------------------

class Put(NamedTuple):
    """A technique where it lands on a layer, by a style it wrote."""

    technique: str
    ticks: int
    event: bool  # it happens there, and does not go on through the shot (a flash, not a handheld camera)


def techniques_on(project: Project, resolved: Resolved) -> list[Put]:
    """The techniques put on the comp's layers and where each lands, from the styles they
    wrote, one entry a place."""
    made: dict[str, StyleFile] = {}
    placed: dict[tuple[str, int], bool] = {}
    cards = files(FOLDER, "*.json", project.directory)
    for part in [*resolved.cuts, *resolved.nests, *resolved.overlays]:
        instances = list(getattr(part.layer, "styles", []) or [])
        if hasattr(getattr(part.layer, "time", None), "style"):
            instances.append(part.layer.time)
        for instance in instances:
            if instance.style not in made:
                path = project.directory / "styles" / f"{instance.style}.json"
                made[instance.style] = StyleFile.model_validate_json(path.read_text(encoding="utf-8"))
            style = made[instance.style]
            if style.made_by is None:
                continue
            name = style.made_by.technique
            span = lambda text, field, start: resolve_span(parse_literal(text, field), anchor=start, rate=resolved.rate, grid=resolved.grid)
            at = part.start + span(instance.at, Field.LAYER, part.start)
            keys = [key for track in type(style.tracks).model_fields for key in getattr(style.tracks, track) or []]
            last = max(span(key.at, Field.STYLE, at) for key in keys)
            on_cut = name in cards and card(name, project.directory)[0].on == "cut"
            short = last <= ACCENT * TICKS_PER_SECOND and at + last < part.end * ticks_per_frame(resolved.rate)
            placed[name, at] = placed.get((name, at), False) or on_cut or short
    out: list[Put] = []
    for (name, ticks), event in sorted(placed.items()):  # a transition's two halves land on one cut, a rounding apart
        if not out or out[-1].technique != name or ticks - out[-1].ticks > 2 * ticks_per_frame(resolved.rate):
            out.append(Put(name, ticks, event))
    return out


def _laid_over(resolved: Resolved) -> list[tuple[str, int, int]]:
    """What can make a cut an event besides a style, with the frames it is on: colours pulled
    apart, a datamosh, and light added over the footage."""
    plan = fx.Plan(resolved)
    return [*((effect.type, first, end) for effect, first, end in plan.local if effect.type == "rgb_split"),
            *(("datamosh", cut.first, cut.first + cut.frames) for cut in plan.cuts),
            *((Path(o.layer.page).stem, o.first + 1, o.end) for o in resolved.overlays if o.layer.blend == "add"),
            *((cut.record.key, cut.first + 1, cut.end) for cut in resolved.cuts if cut.layer.blend == "add")]


def shots(resolved: Resolved, techniques: list[Put] = ()) -> list[Shot]:
    """The comp's shots in order, each with how it begins: a `cut`, or what is on that cut (a
    transition, a technique that happens there, or an effect or a light over it and no other cut)."""
    out, tick = pictures.shots(resolved), ticks_per_frame(resolved.rate)
    begins = {transition.layers[1]: transition.type for transition in resolved.comp.transitions
              if transition.type in ("dissolve", "dip")}
    frames = [shot.first for before, shot in zip(out, out[1:]) if before.layers]
    over = [(name, first, end) for name, first, end in _laid_over(resolved) if sum(first <= f < end for f in frames) == 1]
    for shot in out[1:]:
        if shot.first in frames:
            names = [*(begins[name] for name in shot.layers if name in begins),
                     *(put.technique for put in techniques if put.event and abs(put.ticks - shot.first * tick) <= 1.5 * tick),
                     *(name for name, first, end in over if first <= shot.first < end)]
            shot.join = names[0] if names else "cut"
    return out


def _either_side(resolved: Resolved, before: Shot, after: Shot) -> tuple[int, int]:
    """The frames a cut is judged by: the last before it and the first after it, or, where a
    transition mixes the two, the ones either side of that."""
    a, b = after.first - 1, after.first
    for cut in resolved.cuts:
        if cut.layer.id in before.last + after.layers:
            for first, end, _, _ in cut.ramps:
                if first <= after.first <= end:
                    a, b = min(a, first - 1), max(b, end)
    return max(before.first, a), min(after.end - 1, b)


# ---- its frames ---------------------------------------------------------------------------------

def _footage_on(resolved: Resolved, index: int) -> bool:
    return bool(resolved.stack(index)) or any(_footage_on(nest.resolved, nest.frame(index)) for nest in resolved.nests_at(index))


def _frames(project: Project, name: str, resolved: Resolved, wanted: list[int], looked: set[int],
            watch: Flashes) -> Iterator[tuple[int, np.ndarray, np.ndarray, Look | None]]:
    """The comp's frames `wanted`, in order: each small and in L*a*b*, its luminance in the flash
    rule's cells (`watch`), and what is in it for those `looked` at. Several previews read at
    once, each a run of frames, so that no proxy is sought more than once a run."""
    settings = project.file.color
    light = luminance_processor(settings.config, settings.display, settings.view)
    divisor = preview_divisor(tuple(resolved.comp.size), project.file.proxy_height)
    bare = [index for index in wanted if not _footage_on(resolved, index)]
    entries = overlays.captures(project, resolved, bare, divisor=divisor)
    alone = set(bare)
    blocks = [wanted[k:k + BLOCK] for k in range(0, len(wanted), BLOCK)]
    free: queue.Queue = queue.Queue()
    for _ in range(min(PREVIEWS, len(blocks))):
        free.put(Preview(project, name))

    def one(preview: Preview, index: int) -> tuple[int, np.ndarray, np.ndarray, Look | None]:
        frame = preview.draft(index, captured(resolved, index, entries)) if index in alone else preview.display(index)
        frame = np.clip(frame, 0, 1)
        shown = (frame.shape[1], frame.shape[0])
        small = lab(area_resize(frame, fitted_size(shown, (SMALL, SMALL))), light)
        cells = watch.cells(frame.copy(), 1)
        if index not in looked:
            return index, small, cells, None
        return index, small, cells, Look(look_at(frame), feature_print(frame), quantize(area_resize(frame, fitted_size(shown, (TILE, TILE)))))

    def block(indices: list[int]) -> list[tuple[int, np.ndarray, np.ndarray, Look | None]]:
        preview = free.get()
        try:
            return [one(preview, index) for index in indices]
        finally:
            free.put(preview)

    try:
        for made in in_order(block, ((indices,) for indices in blocks), workers=PREVIEWS, ahead=PREVIEWS):
            yield from made
    finally:
        while not free.empty():
            free.get().close()


# ---- what is found ------------------------------------------------------------------------------

class Reviewed(NamedTuple):
    """Everything measured, for the signals."""

    resolved: Resolved
    shots: list[Shot]  # those that are counted (`filled`)
    empty: list[Shot]  # the stretches with nothing on screen
    joins: list[dict[str, Any]]
    edit: Edit
    measured: dict[str, Any]
    texts: list[wording.Text]
    covered: list[tuple[wording.Text, list[tuple[str, float]]]]  # those under a layer, each letter's share hidden
    flashes: list[dict[str, Any]]  # comp frames `first` to `last`, and the share of the field that flashes
    looks: dict[int, Look]
    techniques: list[Put]


def _covered(project: Project, name: str, resolved: Resolved, texts: list[wording.Text]) -> list[tuple[wording.Text, list[tuple[str, float]]]]:
    """The letters of every text that stands under a layer, each with how much of it is covered: its
    ink as the page draws it, against what the footage and the precomps above it cover, on up to
    VIEWS of the frames that show the most of the text. It is the second best of them that counts,
    since a letter that flies in past somebody's shoulder is seen once and not read."""
    under = {}
    for text in texts:
        if text.letters:
            most = max(len(letters) for letters in text.letters.values())
            whole = [index for index, letters in text.letters.items() if len(letters) == most]
            under[id(text)] = sorted({whole[round(k * (len(whole) - 1) / (VIEWS - 1))] for k in range(VIEWS)})
    if not under:
        return []
    out = []
    preview = Preview(project, name)
    entries = overlays.captures(project, resolved, sorted({index for frames in under.values() for index in frames}),
                                divisor=preview.divisor)
    for text in texts:
        seen: list[list[float | None]] = []
        for index in under.get(id(text), []):
            ink, over = preview.veiled(text.layer, index, captured(resolved, index, entries)[text.layer])
            seen.append([_hidden(ink, over, box) for _, box in text.letters[index]])
        if seen:
            letters = [letter for letter, _ in text.letters[under[id(text)][0]]]
            for k, letter in enumerate(letters):
                views = sorted(view[k] for view in seen if view[k] is not None)
                letters[k] = letter, views[min(1, len(views) - 1)] if views else 0.0
            out.append((text, letters))
    preview.close()
    return out


def _hidden(ink: np.ndarray, over: np.ndarray, box: tuple[float, float, float, float]) -> float | None:
    """How much of what is drawn inside `box` (fractions of the frame) is covered; None when nothing
    is drawn there, a letter that is not on the frame yet."""
    height, width = ink.shape[:2]
    across = slice(max(0, math.floor(box[0] * width)), max(0, math.ceil(box[2] * width)))
    down = slice(max(0, math.floor(box[1] * height)), max(0, math.ceil(box[3] * height)))
    drawn = ink[down, across]
    return float((drawn * over[down, across]).sum() / drawn.sum()) if drawn.sum() >= 1 else None


def _movement(edit: Edit, first: float, end: float) -> tuple[float, float]:
    """How the whole picture moves over a stretch, right and down, in frame widths a second."""
    inside = edit.running & (edit.frames.at >= first - 1e-6) & (edit.frames.at < end - 1e-6)
    if not inside.any():
        return 0.0, 0.0
    apart = np.diff(edit.frames.at, prepend=edit.frames.at[0] - 1)[inside].sum()
    return float(edit.frames.right[inside].sum() / apart), float(edit.frames.down[inside].sum() / apart)


def _joins(resolved: Resolved, cut_into: list[Shot], sides: list[tuple[int, int]], edit: Edit,
           looks: dict[int, Look]) -> list[dict[str, Any]]:
    """Every cut: where it is, what it joins, and how much changes across it. A straight cut
    inside one clip is named for what it does: `punch-in` where the take goes on at another
    size, `jump` where it skips ahead (or back) to a picture like the one before."""
    width, height = resolved.comp.size
    jumps, out = across(edit), []
    for n, (before, after) in enumerate(zip(cut_into, cut_into[1:])):
        a, b = (looks[index] for index in sides[n])
        at = float(after.first / resolved.rate)
        goes = math.hypot(b.seen.eye[0] - a.seen.eye[0], (b.seen.eye[1] - a.seen.eye[1]) * height / width)
        moves = [_movement(edit, at - AROUND, at), _movement(edit, at, at + AROUND)]
        unlike = float(np.linalg.norm(a.like - b.like))
        inside = {}
        if after.join == "cut" and (pair := pictures.one_clip(resolved, before.last, after.layers)) is not None:
            by = pictures.closer(resolved, *pair, after.first)
            if pictures.runs_on(resolved, *pair, after.first):
                if abs(math.log(by)) >= pictures.SAME_SIZE:
                    inside = {"join": "punch-in", "closer": round(by, 2)}
            elif unlike < ALIKE:
                inside = {"join": "jump"}
        out.append({**_where(resolved, after.first), "join": after.join, "from": "+".join(before.last) or NOTHING,
                    "to": "+".join(after.layers) or NOTHING, "lasts": round(float((after.end - after.first) / resolved.rate), 2),
                    "eye_goes": round(goes, 2), "light": round(jumps[n]["light"], 1), "colour": round(jumps[n]["colour"], 1),
                    "unlike": round(unlike, 2)}
                   | inside
                   | ({"moves": [[round(v, 2) for v in move] for move in moves]}
                      if max(math.hypot(*move) for move in moves) > DRIFT else {}))
    return out


def _where(resolved: Resolved, index: int) -> dict[str, Any]:
    place = place_of(resolved, index)
    return {"at": f"f:{index}"} | ({"beat": round(place["beat"], 2)} if "beat" in place else {})


def _signal(name: str, why: str, read: str, places: list[dict[str, Any]], worst=None) -> list[dict[str, Any]]:
    """A signal with its places, the `WORST` of them by `worst` in the order they come."""
    if not places:
        return []
    kept = places if worst is None else sorted(places, key=worst, reverse=True)[:WORST]
    order = {id(place): k for k, place in enumerate(places)}
    return [{"signal": name, "why": why, "read": f"lungecuta craft {read}", "count": len(places),
             "places": sorted(kept[:WORST], key=lambda place: order[id(place)])}]


def _rhythm(r: Reviewed) -> list[dict[str, Any]]:
    pace, music, out = r.measured["pace"], r.measured["music"], []
    first, count = equal_run(r.edit.lengths)
    if count >= EQUAL:
        out += _signal("equal_lengths", f"{count} shots in a row last {r.edit.lengths[first]:.2f} s: after about four the viewer goes numb",
                       "pace", [_where(r.resolved, r.shots[first].first) | {"shots": count}])
    spread = varied(r.edit.lengths, but_one=True)
    if pace["shots"] >= ENOUGH and spread < FLAT:
        out += _signal("flat_pace", "the lengths hardly vary: no part is quicker or slower than another", "pace",
                       [{"varied": round(spread, 2), "usual": pace["usual"]}])
    if music and music.get("beats_in_a_row_cut_on", {}).get("beats", 0) >= BEATS_IN_A_ROW:
        run = music["beats_in_a_row_cut_on"]
        out += _signal("cut_on_every_beat", "the cuts can be heard coming: cut on the bar, and let things happen on the beats",
                       "music", [{"from_seconds": run["from"], "beats": run["beats"]}])
    heard = None if r.measured["sound"] is None else r.measured["sound"]["with_the_cutting"]
    heard_in = sum(part["level"] is not None for part in r.measured["parts"])
    if heard is not None and heard < OPPOSED and math.atanh(max(heard, -0.999)) * math.sqrt(heard_in - 3) < BY_CHANCE:
        out += _signal("against_the_song", "it is cut quicker where the sound is quieter: right once and on purpose, wrong by accident",
                       "music", [{"together": heard}])
    return out


def _at_cuts(r: Reviewed) -> list[dict[str, Any]]:
    """The straight cuts that jump: one a transition is on was meant to be seen, and so were
    jump cuts that come in numbers and a take that goes on at a size of its own."""
    plain = [join for join in r.joins if join["join"] in STRAIGHT]
    meant = {"jump"} if sum(join["join"] == "jump" for join in plain) >= MEANT else set()
    slips = [join for join in plain if join["unlike"] < ALIKE and join["join"] not in meant
             and not (join["join"] == "punch-in" and abs(math.log(join["closer"])) >= math.log(PUNCH))]
    place = lambda join, *names: {name: join[name] for name in ("at", "beat", "from", "to", *names) if name in join}

    def against(join: dict[str, Any]) -> bool:
        (ax, ay), (bx, by) = join.get("moves", ((0, 0), (0, 0)))
        a, b = math.hypot(ax, ay), math.hypot(bx, by)
        return min(a, b) >= AGAINST and (ax * bx + ay * by) / (a * b) < -0.5

    return [
        *_signal("alike", "two views of one thing side by side: it reads as a slip, unless it is one of several jump cuts",
                 "cuts", [place(j, "unlike") for j in slips], lambda p: -p["unlike"]),
        *_signal("eye_jumps", "the eye has to cross the frame into a shot too short to search", "cuts",
                 [place(j, "eye_goes", "lasts") for j in plain if j["eye_goes"] > EYE_FAR and j["lasts"] < EYE_SHORT],
                 lambda p: p["eye_goes"]),
        *_signal("light_jumps", "one side is much lighter: match them, or make it an event", "colour",
                 [place(j, "light") for j in plain if abs(j["light"]) > LIGHT], lambda p: abs(p["light"])),
        *_signal("colour_jumps", "the two sides lean to different colours: match them before a look goes on", "colour",
                 [place(j, "colour") for j in plain if j["colour"] > COLOUR], lambda p: p["colour"]),
        *_signal("movement_against", "one shot moves one way and the next against it: right for a fight, wrong for a walk",
                 "motion", [place(j, "moves") for j in plain if against(j)]),
    ]


def _effects(r: Reviewed) -> list[dict[str, Any]]:
    out = []
    kinds = [join["join"] for join in r.joins if join["join"] not in STRAIGHT]
    if len(set(kinds)) > KINDS:
        out += _signal("many_transitions", f"{len(set(kinds))} kinds of transition: one, used two or three times, makes a style", "cuts",
                       [{"join": kind, "times": kinds.count(kind)} for kind in dict.fromkeys(kinds)])
    out += _signal("flashes", "more than three flashes in a second over a quarter of what the eye takes in, which can bring on a "
                   "seizure: fewer, darker or smaller. Words are not in these pictures: lungecuta flash checks a render", "motion",
                   [stretch(r.resolved, one["first"], one["last"]) | {"share": one["share"]} for one in r.flashes],
                   lambda p: p["share"])
    if len(r.joins) >= ENOUGH and len(kinds) / len(r.joins) > OFTEN:
        out += _signal("effects_on_most_cuts", f"{len(kinds)} of {len(r.joins)} cuts have one: nothing stands out where everything does",
                       "cuts", [{"join": kind, "times": kinds.count(kind)} for kind in dict.fromkeys(kinds)])
    return out


def _words(r: Reviewed) -> list[dict[str, Any]]:
    rate, (width, height) = r.resolved.rate, r.resolved.comp.size
    tall = height > width
    left, top, right, bottom = SAFE["tall" if tall else "wide"]
    quick, small, outside, on_face = [], [], [], []
    for text in r.texts:
        row = _where(r.resolved, text.first) | {"layer": text.layer, "text": text.text[:60]}
        limit, speed = wording.READS.get(wording.script(text.text)), wording.speed(text, rate)
        if limit is not None and speed > limit:
            quick.append(row | {"characters_a_second": round(speed, 1), "at_most": limit,
                                "seconds": round(float((text.end - text.first) / rate), 2)})
        if text.size < SMALL_TYPE:
            small.append(row | {"height": round(text.size, 4)})
        if text.middle is None:
            continue
        box = text.boxes[text.middle]
        over = {"left": left - box[0], "top": top - box[1], "right": box[2] - (1 - right), "bottom": box[3] - (1 - bottom)}
        over = {side: round(by, 3) for side, by in over.items() if by > 0.001}
        if over:
            outside.append(row | {"over": over})
        look = r.looks.get(text.middle)
        for face in look.seen.faces if text.top and look else []:
            shared = max(0.0, min(box[2], face.right) - max(box[0], face.left)) * max(0.0, min(box[3], face.bottom) - max(box[1], face.top))
            if shared > FACE_COVERED * face.area:
                on_face.append(row | {"covers": round(shared / face.area, 2)})
                break
    lost = []
    for text, letters in r.covered:
        if hidden := sum(share > HIDDEN for _, share in letters):
            marks = iter("_" if share > HIDDEN else letter for letter, share in letters)
            whole = len(letters) == sum(not c.isspace() for c in text.text)
            lost.append(_where(r.resolved, text.first) | {
                "layer": text.layer, "text": text.text[:60], "hidden": hidden, "of": len(letters),
                "reads": "".join(c if c.isspace() else next(marks) for c in text.text)[:60] if whole else "".join(marks)[:60]})
    where = "what an app lays over a vertical video covers it" if tall else "nearer the edge than television allows graphics"
    return [
        *_signal("read_too_fast", "more characters a second than subtitles are given: fewer words, or longer", "type", quick,
                 lambda p: p["characters_a_second"] / p["at_most"]),
        *_signal("small_type", "too small to read on a phone", "type", small, lambda p: -p["height"]),
        *_signal("outside_safe_area", where, "type", outside, lambda p: max(p["over"].values())),
        *_signal("words_on_a_face", "words lie over somebody's face", "type", on_face, lambda p: p["covers"]),
        *_signal("hidden_letters", "what stands in front hides two thirds of a letter or more nearly all the while (`reads` has _ "
                 "for it): move the word, make it larger, or take one that reads without them", "type", lost,
                 lambda p: p["hidden"] / p["of"]),
    ]


def _ends(r: Reviewed) -> list[dict[str, Any]]:
    opening, ending = r.measured["opening"], r.measured["ending"]
    out = _signal("nothing_on_screen", "black: an accident, unless a chapter ends there", "mistakes",
                  [_where(r.resolved, shot.first) | {"lasts": round(float((shot.end - shot.first) / r.resolved.rate), 2)}
                   for shot in r.empty])
    if opening["first_frame_light"] < BLACK:
        out += _signal("dark_first_frame", "it begins on black: on a phone that is what is seen before it plays", "social",
                       [{"at": "f:0", "light": opening["first_frame_light"]}])
    if opening["moves_in_first_second"] < STILL_START and (opening["first_cut"] or r.edit.seconds) > SLOW_START:
        out += _signal("slow_start", "nothing moves in the first second and no cut comes for three", "story",
                       [{"at": "f:0", "moves": opening["moves_in_first_second"], "first_cut": opening["first_cut"]}])
    level = ending["level_at_the_end"]
    if level is not None and level > CUT_OFF:
        out += _signal("sound_cut_off", "the sound is still loud on the last frame: end on a hit and let it ring, or "
                       "where the song does; a fade takes a bar (lungecuta op set COMP LAYER fade_out --value b:4)", "music",
                       [{"level": level}])
    if len(r.shots) >= ENOUGH and ending["last_shot"] < r.measured["pace"]["usual"]:
        out += _signal("short_last_shot", "the last shot is shorter than the usual one: it stops, and does not end", "story",
                       [_where(r.resolved, r.shots[-1].first) | {"lasts": ending["last_shot"], "usual": r.measured["pace"]["usual"]}])
    return out


# ---- beside a reference -------------------------------------------------------------------------

# what is compared with a study: the name it is given, and where it is in both
COMPARED = {
    "usual shot, s": ("pace", "usual"), "shortest shot, s": ("pace", "shortest"), "longest shot, s": ("pace", "longest"),
    "how much lengths vary": ("pace", "varied"), "cuts a minute": ("pace", "cuts_a_minute"),
    "equal shots in a row": ("pace", "equal_in_a_row", "shots"), "long and short in waves": ("pace", "waves"),
    "tempo": ("music", "tempo"), "cuts on a beat": ("music", "on_beat"), "of those on the first of a bar": ("music", "on_first_of_bar"),
    "usual shot, beats": ("music", "usual_shot_in_beats"),
    "light": ("light", "usual"), "contrast": ("light", "contrast"), "light jump at cuts": ("light", "jump_at_cuts"),
    "colour strength": ("colour", "strength"), "leans to red": ("colour", "red"), "leans to yellow": ("colour", "yellow"),
    "movement in the picture": ("movement", "usual"), "movement of the camera": ("movement", "camera"),
    "cutting follows the sound": ("sound", "with_the_cutting"),
    "first cut, s": ("opening", "first_cut"), "last shot, s": ("ending", "last_shot"),
}


def beside(measured: dict[str, Any], other: dict[str, Any]) -> list[dict[str, Any]]:
    """The same numbers of this edit and of a reference, a row each, and the closeness of
    their shots as shares."""
    def at(tree: Any, path: tuple[str, ...]) -> Any:
        for name in path:
            tree = tree.get(name) if isinstance(tree, dict) else None
        return tree

    rows = [{"what": what, "here": at(measured, path), "there": at(other, path)} for what, path in COMPARED.items()]
    for kind in ("close", "medium", "wide", "none"):
        share = lambda faces: round(faces[kind] / max(1, sum(faces.values())), 2)
        what = f"{kind} shots of faces, share" if kind != "none" else "shots without a face, share"
        rows.append({"what": what, "here": share(measured["faces"]), "there": share(other["faces"])})
    return [row for row in rows if row["here"] is not None or row["there"] is not None]


# ---- the command --------------------------------------------------------------------------------

def _marked(look: Look) -> np.ndarray:
    """A tile with the place that pulls the eye crossed."""
    image = Image.fromarray(look.tile)
    x, y = look.seen.eye[0] * image.width, look.seen.eye[1] * image.height
    draw = ImageDraw.Draw(image)
    draw.line([(x - 8, y), (x + 8, y)], fill=EYE_COLOUR, width=2)
    draw.line([(x, y - 8), (x, y + 8)], fill=EYE_COLOUR, width=2)
    return np.asarray(image)


def _sheet(project: Project, name: str, joins: list[dict[str, Any]], sides: list[tuple[int, int]], looks: dict[int, Look],
           out: Path | None) -> list[str]:
    """Every cut as the frame before it and the one after it, side by side."""
    if not joins:
        return []
    tiles, labels = [], []
    for join, (a, b) in zip(joins, sides):
        beat = f"  b:{join['beat']:.2f}" if "beat" in join else ""
        tiles += [_marked(looks[a]), _marked(looks[b])]
        labels += [f"f:{a}  {join['from']}\n{join['join']}{beat}",
                   f"f:{b}  {join['to']}\neye {join['eye_goes']:.2f}  L {join['light']:+.0f}  c {join['colour']:.0f}  unlike {join['unlike']:.2f}"]
    out = out or project.directory / SHEETS / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    images = pages(tiles, labels, columns=COLUMNS, rows=ROWS)
    paths = page_paths(out, len(images))
    for path, image in zip(paths, images):
        write_atomic(path, png8(image))
    return [str(path) for path in paths]


def review(project: Project, name: str, *, like: str | None = None, out: Path | None = None) -> dict[str, Any]:
    """An edit's measures, its cuts, its words, the places worth a look, and with `like` its
    numbers beside a study's."""
    resolved = resolve(project, load_comp(project, name))
    reference = None if like is None else studied(like, project.directory)
    put = techniques_on(project, resolved)
    every = shots(resolved, put)
    cut_into = filled(every)
    texts = wording.texts(project, resolved)
    sides = [_either_side(resolved, before, after) for before, after in zip(cut_into, cut_into[1:])]
    middles = [(shot.first + shot.end - 1) // 2 for shot in cut_into]
    looked = {index for pair in sides for index in pair} | set(middles) | {t.middle for t in texts if t.top and t.middle is not None}
    step = draft_step(resolved.rate)
    counted = set(range(0, resolved.end, step))
    looks: dict[int, Look] = {}
    settings, divisor = project.file.color, preview_divisor(tuple(resolved.comp.size), project.file.proxy_height)
    watch = Flashes((resolved.comp.size[0] // divisor, resolved.comp.size[1] // divisor), resolved.rate / step,
                    luminance_processor(settings.config, settings.display, settings.view))

    def small() -> Iterator[tuple[float, np.ndarray]]:
        for index, picture, cells, look in _frames(project, name, resolved, sorted(counted | looked), looked, watch):
            if look is not None:
                looks[index] = look
            if index in counted:
                watch.push(cells)
                yield float(index / resolved.rate), picture

    frames: Numbers = numbers(small())
    heard = any(True for _ in resolved.every_sound())
    grid, second = resolved.grid, Fraction(1, TICKS_PER_SECOND)
    edit = Edit(float(resolved.end / resolved.rate), [float(shot.first / resolved.rate) for shot in cut_into], frames,
                [] if grid is None else [float(t * second) for t in grid.times],
                [] if grid is None else [float(grid.times[k] * second) for k in grid.downbeats],
                mix(project, resolved) if heard else None, MIX_RATE, float(cut_into[-1].end / resolved.rate))
    measured = measure(edit)
    faces = [size_of(looks[index].seen) for index in middles]
    measured["faces"] = {kind: faces.count(kind) for kind in ("close", "medium", "wide", "none")}
    joins = _joins(resolved, cut_into, sides, edit, looks)
    flashes = [{"first": one["from_frame"] * step, "last": one["to_frame"] * step, "share": one["share"]}
               for one in watch.found()["failures"]]
    found = Reviewed(resolved, cut_into, [shot for shot in every if not shot.layers], joins, edit, measured, texts,
                     _covered(project, name, resolved, texts), flashes, looks, put)
    signals = [*_ends(found), *_rhythm(found), *_at_cuts(found), *_words(found), *_effects(found)]
    names = [one.technique for one in put]
    counts = {one: names.count(one) for one in dict.fromkeys(names)}
    return {"comp": name, "signals": signals,
            **({} if reference is None else {"beside": {"study": like, "rows": beside(measured, reference["measures"])}}),
            "measures": measured, "joins": joins, "words": wording.summed(texts, resolved.rate), "techniques": counts,
            "pages": _sheet(project, name, joins, sides, looks, out)}
