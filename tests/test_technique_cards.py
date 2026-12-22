"""What lungecuta's own cards do on a comp (11-craft.md, Techniques): the frames a time card
plays, the sound a J cut carries, the layer a technique goes on among copies and cut-outs,
and what a card says when it cannot be done."""
import json
import re
import shlex

import numpy as np
import pytest
from click.testing import CliRunner

from lungecuta.cli import main
from lungecuta.compose import frame_at
from lungecuta.literals import Field, parse_literal, resolve_position
from lungecuta.media import Project
from lungecuta.ticks import ticks_per_frame
from stage import CARDS, GIVEN, SHOTS, card, comp_of, layer, resolved_of, run, without_beats, write_comp


def on(project, name, at=None, *, over=None, fails=False, **given):
    return run(project, "op", "technique", "main", name, *([] if at is None else ["--at", at]),
               *([] if over is None else ["--layer", over]), *(["--params", json.dumps(given)] if given else []), fails=fails)


def changed(project, name, **fields):
    comp = comp_of(project)
    next(one for one in comp["layers"] if one["id"] == name).update(fields)
    write_comp(project, comp)


# ---- the frames a time card plays ----------------------------------------------------------

def shown(project, first, count):
    """The source frame on screen at each of `count` comp frames: the highest footage layer's."""
    cuts = resolved_of(project).cuts
    return [next(cut.source_frame(f) for cut in reversed(cuts) if cut.first <= f < cut.end) for f in range(first, first + count)]


@pytest.mark.parametrize("retime", [None, "nearest"])
@pytest.mark.parametrize("beats", [True, False])
@pytest.mark.parametrize(("name", "given", "plays"), [
    ("reverse", {"to": 12}, [11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]),
    ("stutter", {"grain": "f:4", "times": 3}, [0, 1, 2, 3] * 3),
    ("freeze-frame", {"length": "f:12"}, [0] * 12),
    ("boomerang", {"turn": "f:6", "times": 1, "speed": 1}, [0, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1])])
def test_a_time_card_plays_the_shots_own_frames(stage, beats, retime, name, given, plays):
    """The shot starts between two frames, on a beat or at a whole second, and the technique is
    put on another: what it plays is still the frames the shot showed there, none beside them."""
    if not beats:
        without_beats(stage)
    if retime:
        changed(stage, "two", retime=retime)
    at, first = ("b:6", 98) if beats else ("3s", 90)
    before = shown(stage, first - 2, 16)
    on(stage, name, at, **{key: f"f:{first + value}" if key == "to" else value for key, value in given.items()})
    after = shown(stage, first - 2, 14)
    assert after == before[:2] + [before[2] + step for step in plays]


def test_a_stutter_of_a_faster_clip_plays_it_at_its_own_speed(stage):
    changed(stage, "two", media="S60")
    before = shown(stage, 98, 4)
    assert before[1] - before[0] == 2  # two of the clip's frames to one of the comp's
    on(stage, "stutter", "b:6", grain="f:4", times=3)
    assert shown(stage, 98, 12) == before * 3


def test_a_comp_without_beats_takes_every_card_that_needs_none(stage):
    without_beats(stage)
    for name, said in (("velocity", "it runs on the beats, and there are none at 3s"),
                       ("rgb-pulse", "it runs on the beats, and there are none at 3s"),
                       ("accelerating-cuts", "it counts its lengths in beats, and there are none at 3s"),
                       ("silence-before-the-drop", "needs track: the music layer")):
        given = {"rgb-pulse": {"to": "4s"}, "accelerating-cuts": {"shots": SHOTS[:2]}}.get(name, {})
        assert said in on(stage, name, "3s", fails=True, **given)
    assert on(stage, "kinetic-title", "3s", text="ONE")["check"][0].endswith("--from 3s --to f:210")  # four seconds


# ---- sound -----------------------------------------------------------------------------------

@pytest.mark.parametrize(("name", "side", "faded"), [("j-cut", "two", "fade_in"), ("l-cut", "one", "fade_out")])
def test_a_split_edit_keeps_the_shots_own_level(stage, name, side, faded):
    """What is heard past the cut is the shot's own sound, as loud and as far to one side, and the
    shot no longer fades at the cut it is heard across."""
    changed(stage, side, sound={"gain": -12.0, "pan": 0.2, faded: "0.5s"})
    on(stage, name, "b:4")
    (heard,) = [one for one in comp_of(stage)["layers"] if one["id"] not in ("music", "one", "two", "three")]
    assert heard["sound"] == {"gain": -12.0, "pan": 0.2, faded: {"j-cut": "0.15s", "l-cut": "0.2s"}[name]}
    assert layer(stage, side)["sound"] == {"gain": -12.0, "pan": 0.2}
    assert heard["transform"]["opacity"] == 0


def test_a_split_edit_sets_both_parts_to_the_level_asked_for(stage):
    on(stage, "l-cut", "b:4", gain=-6)
    assert [one["sound"]["gain"] for one in comp_of(stage)["layers"] if one.get("sound")] == [-6, -6]


def test_silence_goes_black_over_every_shot_until_the_drop(stage):
    """A cut half a beat before the drop on b:12: both shots are black in the silence, and the
    drop's own frame is not."""
    comp = comp_of(stage)
    two = next(one for one in comp["layers"] if one["id"] == "two")
    two["out"] = "b:7+0.5"
    comp["layers"].insert(3, two | {"id": "late", "start": "b:11+0.5", "out": "b:2", "source_start": "f:0"})
    write_comp(stage, comp)
    on(stage, "silence-before-the-drop", "b:12", black=True)
    project, resolved = Project.load(stage), resolved_of(stage)
    light = lambda frame: float(frame_at(project, resolved, frame).mean())
    dark = [light(frame) for frame in (175, 180, 187)]
    assert max(dark) < 0.02 and light(172) > 0.1 and light(188) > 0.1


# ---- the place it goes -------------------------------------------------------------------------

def test_a_technique_leaves_a_layer_that_is_only_heard_alone(stage):
    on(stage, "j-cut", "b:4")
    on(stage, "whip", "b:4")
    assert {one["id"] for one in comp_of(stage)["layers"] if one.get("styles")} == {"one", "two"}


def test_a_picture_of_several_layers_has_to_be_named(stage):
    on(stage, "clones", "b:6", moments=["2s"])
    assert "show one clip at b:8 and are one picture (a cut-out, an echo)" in on(stage, "zoom-punch", "b:8", fails=True)
    on(stage, "zoom-punch", "b:8", over="two.2")
    assert layer(stage, "two.2")["styles"][0]["style"] == "punch"


def test_a_cut_can_be_named_by_both_its_shots(stage):
    on(stage, "whip", over="one,two")
    assert [one["id"] for one in comp_of(stage)["layers"] if one.get("styles")] == ["one", "two"]
    assert "no shot ends there as another begins" in on(stage, "whip", "b:6", over="one,two", fails=True)
    assert "goes on one layer" in on(stage, "flash", "b:6", over="one,two", fails=True)


def test_a_dissolve_is_put_on_last(stage):
    run(stage, "op", "transition", "main", "dissolve", "one", "two", "--length", "0.5s")
    assert "a dissolve is on that cut already" in on(stage, "whip", "b:4", fails=True)
    assert "take the dissolve off (lungecuta op untransition), do this, and put it on again" in on(stage, "slow-motion", "b:6", fails=True)
    on(stage, "slow-push", "b:6")  # its first key is where the shot's own time begins, not where the dissolve does
    assert layer(stage, "two")["transform"]["scale"]["keys"][0]["t"] == "b:0"
    on(stage, "handheld", "b:6")
    assert layer(stage, "two")["styles"] == [{"style": "handheld", "at": "b:0"}]


def test_the_same_technique_at_another_rate_writes_styles_of_its_own(stage):
    """A flick of 0.2 s is six frames here and five in a comp at 23.976: the numbers it was given are
    the same, and the style is not."""
    first = on(stage, "whip", "b:4")["styles"]
    comp = comp_of(stage)
    write_comp(stage, comp | {"rate": "24000/1001"})
    assert on(stage, "whip", "b:4")["styles"] == [f"{name}.2" for name in first]
    write_comp(stage, comp)
    assert on(stage, "whip", "b:4")["styles"] == first


# ---- on a precomp --------------------------------------------------------------------------------

def test_the_camera_moves_a_precomp_as_it_moves_its_clip(stage):
    """A whip over a cut between two precomps is the whip over the cut between the clips they
    hold, its smear and its mirrored edges too."""
    plain = comp_of(stage)
    on(stage, "whip", "b:4", shutter=360)
    project = Project.load(stage)
    clips = [frame_at(project, resolved_of(stage), frame) for frame in (65, 70)]
    inner = {key: plain[key] for key in ("size", "rate")} | {"end": "f:300"}
    for name, source in (("one", "f:30"), ("two", "f:90")):
        (stage / "comps" / f"in-{name}.json").write_text(json.dumps(inner | {"id": f"in-{name}", "layers": [
            {"id": "clip", "type": "footage", "media": "C0002", "start": "f:0", "out": "f:290", "source_start": source}]}))
    project_file = json.loads((stage / "project.json").read_text())
    project_file["comps"] += ["comps/in-one.json", "comps/in-two.json"]
    (stage / "project.json").write_text(json.dumps(project_file))
    nested = lambda one: {"id": one["id"], "type": "comp", "comp": f"in-{one['id']}", "start": one["start"], "out": one["out"]}
    write_comp(stage, plain | {"layers": [nested(one) if one["id"] in ("one", "two") else one for one in plain["layers"]]})
    on(stage, "whip", "b:4", shutter=360)
    project, resolved = Project.load(stage), resolved_of(stage)
    assert all(nest.blurred for nest in resolved.nests)
    for frame, expected in zip((65, 70), clips):
        np.testing.assert_allclose(frame_at(project, resolved, frame), expected, atol=2e-3)


@pytest.mark.parametrize("name", ["dissolve", "dip"])
def test_a_transition_says_that_it_takes_footage(stage, name):
    comp = comp_of(stage)
    (stage / "comps" / "inner.json").write_text(json.dumps({key: comp[key] for key in ("size", "rate")} | {
        "id": "inner", "end": "f:140", "layers": [{"id": "in", "type": "footage", "media": "C0002", "start": "f:0", "out": "f:140",
                                                    "source_start": "f:0"}]}))
    project_file = json.loads((stage / "project.json").read_text())
    (stage / "project.json").write_text(json.dumps(project_file | {"comps": [*project_file["comps"], "comps/inner.json"]}))
    comp["layers"][2] = {"id": "two", "type": "comp", "comp": "inner", "start": "b:4", "out": "b:8"}
    write_comp(stage, comp)
    assert f"{name} goes on footage layers, and two is comp" in on(stage, name, "b:4", fails=True)
    assert "the own sound of two, a comp layer: only footage has one" in on(stage, "j-cut", "b:4", fails=True)
    framing = lambda name: [line for line in on(stage, "slow-push", over=name)["check"] if "framing" in line]
    assert framing("one") == ["lungecuta framing main one"] and framing("two") == []  # it measures a clip's edges
    on(stage, "colour-on-the-drop", "b:12")  # the clip before it is greyed, the precomp left
    assert layer(stage, "one")["grade"] and "grade" not in layer(stage, "two")


# ---- at the ends of the comp ----------------------------------------------------------------------

@pytest.mark.parametrize("name", [name for name in CARDS if card(name).on == "shot" and "after" not in card(name).needs])
def test_a_card_on_the_comps_first_frame_looks_inside_the_comp(stage, name):
    """Its checks name places before and after its own, and there is nothing before the first frame."""
    comp = comp_of(stage)
    first = next(one for one in comp["layers"] if one["id"] == "one")
    first |= {"start": "f:0", "out": "f:68", "source_start": "f:100"}
    write_comp(stage, comp)
    given = {"to": "b:3"} if "to" in card(name).params else {}
    given |= {"moment": "f:110"} if "moment" in card(name).params else {}
    given |= {key: GIVEN[name][key] for key in GIVEN.get(name, {}) if key not in ("to", "moment", "times", "count")}
    result = CliRunner().invoke(main, ["op", "technique", "main", name, "--at", "f:0", "--params", json.dumps(given), "--project", str(stage)])
    if result.exit_code:  # it needs beats, or a shot before this one, and says so
        assert isinstance(result.exception, AssertionError) and "f:0" in str(result.exception), result.exception
        return
    resolved = resolved_of(stage)
    end = resolved.end * ticks_per_frame(resolved.rate)
    for line in json.loads(result.output)["check"]:
        for place in re.findall(r"--(?:at|from|to) (\S+)", line):
            ticks = resolve_position(parse_literal(place, Field.POSITION), rate=resolved.rate, grid=resolved.grid)
            assert 0 <= ticks <= end, line


def test_shots_before_the_first_beat_are_looked_at_in_frames(stage):
    """`sheet --every b:1` has no beat to begin on there."""
    (line,) = [line for line in on(stage, "beat-cuts", "f:0", shots=SHOTS[:2], every="f:20")["check"] if " sheet " in line]
    assert "--every f:15 --from f:0" in line
    run(stage, *shlex.split(line)[1:])


# ---- what cannot be done -------------------------------------------------------------------------

@pytest.mark.parametrize(("name", "at", "given", "said"), [
    ("flash", "b:9", {"times": 4}, "flash 4, one every b:1, is past the end of two (f:188)"),
    ("zoom-punch", "b:9", {"times": 4}, "is past the end of two"), ("shake", "b:9", {"times": 4}, "is past the end of two"),
    ("accelerating-cuts", "b:12", {"shots": SHOTS, "lengths": [1, 1]}, "5 shots and 2 lengths"),
    ("accelerating-cuts", "b:4", {"shots": SHOTS[:2], "lengths": [4, 4]}, "these shots take 8 beats, and 4 come before b:4"),
    ("split-screen", "b:6", {"shots": SHOTS[:3], "to": "b:7", "stagger": "b:1"}, "panel 3 would come after b:7"),
    ("kinetic-title", "b:4", {"text": "one two three", "length": "b:1"}, "take 1.35s to come in, and the title is there for 0.5005s"),
    ("kinetic-title", "b:14", {"text": "one two three four five six"}, "a longer length, a shorter every, or fewer of them"),
    ("text-behind-person", "b:5", {"text": "SEOUL", "to": "b:5+0.5"}, "the words (5 by letter, one every 0.04s) are not all in before"),
    ("freeze-frame", "b:5", {"length": "f:1"}, "f:1 is one frame"), ("reverse", "b:5", {"to": "f:84"}, "is one frame"),
    ("j-cut", "b:4", {"lead": "f:3"}, "f:3 is shorter than the sound takes to come up (0.15s)"),
    ("l-cut", "b:4", {"tail": "3s"}, "one is on screen for f:60, less than the 3s it is to be heard longer"),
    ("silence-before-the-drop", "b:12", {"length": "f:1"}, "f:1 is no longer than the music takes to come back"),
    ("colour-on-the-drop", "f:0", {}, "no shot is on screen between 0s and f:0")])
def test_a_card_says_why_it_cannot_be_done(stage, name, at, given, said):
    before = comp_of(stage)
    assert said in on(stage, name, at, fails=True, **given)
    assert comp_of(stage) == before


def test_a_title_stays_until_its_last_word_is_read(stage):
    for text, by, beats, every in (("ONE NIGHT", "word", 8, 0.5), ("one two three four five six", "word", 10, 0.5), ("MIDNIGHT", "letter", 8, 0.05)):
        write_comp(stage, before := comp_of(stage))
        added = on(stage, "kinetic-title", "b:4", text=text, by=by)["added"]
        title = layer(stage, added[0])
        assert title["out"] == f"b:{beats}" and title["params"]["times"] == [0, every]
        write_comp(stage, before)


def test_shots_may_leave_their_source_out(stage):
    shots = [{"media": "C0002"}, {"media": "C0003", "source": "1s"}]
    on(stage, "beat-cuts", "b:4", shots=shots)
    assert [one["source_start"] for one in comp_of(stage)["layers"][-2:]] == ["f:0", "1s"]


def test_captions_stand_clear_of_what_an_app_covers(stage):
    lines = [{"at": "b:4", "to": "b:6", "words": [{"at": "b:4", "text": "here"}]}]
    assert on(stage, "word-captions", lines=lines)["params"]["bottom"] == 0.22
    write_comp(stage, comp_of(stage) | {"size": [72, 128]})
    assert on(stage, "word-captions", lines=lines)["params"]["bottom"] == 0.35  # Meta's, for upright adverts


# ---- finding one ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("asked", "wanted"), [
    ("text behind me on the drop", "text-behind-person"), ("freeze the frame and cut me out", "freeze-cutout"),
    ("slow motion", "slow-motion"), ("make it look like film", "film-look"), ("vhs glitch", "glitch"),
    ("whip pan transition", "whip"), ("play it backwards", "reverse"), ("black and white until the chorus", "colour-on-the-drop"),
    ("several of me in one shot", "clones"), ("trails behind the dancer", "echo-trail"), ("captions word by word", "word-captions"),
    ("cut on the beat", "beat-cuts"), ("sound before the picture", "j-cut"), ("split the screen in three", "split-screen"),
    ("ken burns", "slow-push"), ("timelapse", "fast-forward"), ("crossfade", "dissolve"), ("fade to black", "dip"),
    ("big title", "kinetic-title"), ("make the last word hit harder", "zoom-punch"), ("wong kar wai", "step-printing"),
    ("whooshes on every cut", "sounds-on-cuts"), ("talking head jump cuts", "jump-cut")])
def test_a_technique_is_found_by_a_plain_description(stage, asked, wanted):
    found = [one["technique"] for one in run(stage, "techniques", *asked.split())["techniques"]]
    assert wanted in found[:3], found[:6]
