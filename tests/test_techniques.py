"""Techniques (11-craft.md): the arithmetic in a card, a card worked out and put on a comp as
one edit, and every card lungecuta ships put on a comp, shown and checked."""
import json
import shlex
import shutil

import click
import pytest

from lungecuta.arithmetic import evaluate, fill, used
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.library import BUILT_IN
from lungecuta.media import Project
from lungecuta.ticks import TICKS_PER_SECOND
from stage import AT, AT_ITS_OWN, CARDS, SHOTS, card, comp_of, layer, put, run, without_beats


# ---- the arithmetic ------------------------------------------------------------------------

NAMES = {"k": 3, "n": 4, "at": "b:16", "size": [1920, 1080], "double": lambda x: 2 * x}


@pytest.mark.parametrize(("text", "value"), [
    ("k / n", 0.75), ("k // n + k % n", 3), ("-k ** 2", -9.0), ("(1 - k / n) ** 2 * 8", 0.5), ("double(k) + 1", 7),
    ("size[0] / size[1]", 1.777778), ("'left' if k > n else 'right'", "right"), ("k == 3 and not n == 3", True),
    ("at + '+0.5'", "b:16+0.5"), ("[k, -n]", [3, -4]), ("size[1:]", [1080]), ("k in size or k in [1, 2, 3]", True), ("None", None)])
def test_an_expression_works_out(text, value):
    assert evaluate(text, NAMES) == value


@pytest.mark.parametrize("text", [
    "__import__('os')", "size.append(1)", "double.__globals__", "(lambda: 1)()", "[x for x in size]", "open('/etc/passwd')",
    "size['a':'b':2]", "f'{k}'", "k if", "missing + 1", "double(x=1)", "at * 3", "k + at", "{1: 2}"])
def test_an_expression_can_do_no_more_than_arithmetic(text):
    with pytest.raises((AssertionError, TypeError)):
        evaluate(text, NAMES)


def test_holes_fill_strings_lists_and_objects():
    assert fill("{=k}", NAMES) == 3 and fill("f:{=k}", NAMES) == "f:3" and fill("{=1 / 3}s and {=n}", NAMES) == "0.33333s and 4"
    assert fill(".a { color: red } b { top: {=k}vh }", NAMES) == ".a { color: red } b { top: 3vh }"
    assert fill([{"if": "{=k > n}", "op": "no"}, {"if": "{=k < n}", "op": "yes"}], NAMES) == [{"op": "yes"}]
    ramp = {"repeat": "j", "times": "{=n}", "items": [{"at": "f:{=j}", "v": "{=j / n}"}, {"if": "{=j == 0}", "at": "f:0.5"}]}
    assert fill([ramp, 7], NAMES) == [{"at": "f:0", "v": 0.0}, {"at": "f:0.5"}, {"at": "f:1", "v": 0.25},
                                      {"at": "f:2", "v": 0.5}, {"at": "f:3", "v": 0.75}, 7]
    assert fill({"gone": "{=None}", "said": None, "kept": 0}, NAMES) == {"said": None, "kept": 0}
    with pytest.raises(AssertionError, match="no place inside a text"):
        fill("f:{=size}", NAMES)
    assert used({"a": ["{=k + double(n)}", "x{=at}"], "b": 3}) == {"k", "double", "n", "at"}


# ---- every card lungecuta ships --------------------------------------------------------------

@pytest.mark.parametrize("name", CARDS)
def test_a_card_is_whole(name):
    technique = card(name)
    assert technique.id == name and "\u2014" not in (BUILT_IN / "techniques" / f"{name}.json").read_text()
    said = used([technique.styles, technique.steps, technique.check, list(technique.let.values()),
                 [[rule.that, rule.says] for rule in technique.must]])
    said |= used([parameter.default for parameter in technique.params.values()])
    assert set(technique.params) | set(technique.let) <= said, f"never used: {(set(technique.params) | set(technique.let)) - said}"
    assert set(technique.pages) == {path.name for path in (BUILT_IN / "pages").glob("*.html")
                                    if f"graphics/{path.name}" in json.dumps(technique.steps)}


@pytest.mark.parametrize("name", CARDS)
def test_a_card_goes_on_a_comp_and_comes_out_as_pictures(stage, name, tmp_path):
    before = comp_of(stage)
    done = put(stage, name)
    assert done["changes"] and done["technique"] == name and comp_of(stage) != before
    resolved = resolve(Project.load(stage), load_comp(Project.load(stage), "main"))
    where = {"b:4": 68, "b:5": 83, "b:6": 98, "b:12": 188, None: 100}[AT_ITS_OWN.get(name, AT[card(name).on])]
    for frame in {where, min(where + 9, resolved.end - 1)}:
        still = run(stage, "still", "main", "--at", f"f:{frame}", "--out", str(tmp_path / f"{frame}.png"))
        assert still
    for command in done["check"]:
        words = shlex.split(command.split(" (")[0])[1:]
        group = main
        while isinstance(group, click.Group):
            assert words and words[0] in group.commands, f"{command}: no such command"
            group, words = group.commands[words[0]], words[1:]
        if "FILE" not in words:
            group.make_context(group.name, [*words, "--project", str(stage)])


@pytest.mark.parametrize("name", [name for name in CARDS if card(name).styles])
def test_a_technique_put_on_again_uses_the_styles_it_wrote(stage, name):
    first = put(stage, name)
    styles = sorted(path.name for path in (stage / "styles").glob("*.json"))
    assert styles == [f"{style}.json" for style in first["styles"]]
    if name in ("whip", "flash", "zoom-punch", "shake", "spin", "zoom-through"):  # those that can go on twice
        assert put(stage, name)["styles"] == first["styles"]
        assert sorted(path.name for path in (stage / "styles").glob("*.json")) == styles


# ---- the engine ----------------------------------------------------------------------------

def test_other_values_make_another_style_and_an_edited_one_is_kept(stage):
    put(stage, "flash")
    put(stage, "flash", stops=1.5)
    assert {path.stem for path in (stage / "styles").glob("*")} == {"flash", "flash.2"}
    mine = json.loads((stage / "styles" / "flash.json").read_text())
    mine["tracks"]["exposure"][0]["v"] = 0.5  # the person tunes it: the same request keeps to what they made
    (stage / "styles" / "flash.json").write_text(json.dumps(mine))
    assert put(stage, "flash")["styles"] == ["flash"]
    assert json.loads((stage / "styles" / "flash.json").read_text()) == mine


def test_only_the_styles_a_technique_uses_are_written(stage):
    assert put(stage, "silence-before-the-drop", length="b:1", black=False)["styles"] == []
    assert not list((stage / "styles").glob("*.json"))


def test_a_technique_that_fails_leaves_nothing_behind(stage):
    before = comp_of(stage)
    said = run(stage, "op", "technique", "main", "riser-into-hit", "--at", "b:5",
               "--params", '{"hit": "boom", "riser": "nothing"}', fails=True)
    assert "step 2 of" in said and "is as it was" in said
    assert comp_of(stage) == before and not list((stage / "graphics").glob("*")) and not list((stage / "styles").glob("*"))


def test_showing_a_technique_changes_nothing(stage):
    before = comp_of(stage)
    shown = run(stage, "op", "technique", "main", "whip", "--at", "b:4", "--show")
    assert [step["op"] for step in shown["steps"]] == ["style", "style", "set", "set"]
    assert [style["id"] for style in shown["writes"]] == ["whip-out", "whip-in"] and shown["params"]["length"] == "0.2s"
    assert comp_of(stage) == before and not list((stage / "styles").glob("*"))


@pytest.mark.parametrize(("args", "said"), [
    (["whip", "--at", "b:5"], "no shot ends there as another begins; the nearest cuts are f:68, f:188"),
    (["flash"], "goes on a shot: give --layer, or --at"), (["whip"], "goes on a cut: give --at"),
    (["flash", "--at", "b:5", "--params", '{"stop": 1}'], "flash has no parameter stop; it has stops, fall, times, every"),
    (["flash", "--at", "b:5", "--params", '{"stops": 80}'], "stops is from -8.0 to 8.0, not 80"),
    (["kinetic-title", "--at", "b:5"], "kinetic-title needs text"), (["nothing", "--at", "b:5"], "lungecuta techniques lists them"),
    (["flash", "--at", "b:13", "--layer", "two"], "two is on screen from 68 to 187"),
    (["speed-ramp", "--layer", "music", "--at", "b:5"], "music has no picture"), (["kinetic-title"], "goes at a position in the comp")])
def test_a_technique_in_the_wrong_place_says_what_is_right(stage, args, said):
    assert said in run(stage, "op", "technique", "main", *args, fails=True)


def test_a_comp_without_a_beat_grid_takes_techniques_in_seconds(stage):
    without_beats(stage)
    done = run(stage, "op", "technique", "main", "speed-ramp", "--at", "3s")
    assert done["params"]["run"] == "0.5s"
    run(stage, "op", "technique", "main", "whip", "--at", "2s")
    assert {"whip-out", "whip-in"} <= {one["style"] for name in ("one", "two") for one in layer(stage, name)["styles"]}


def test_a_projects_card_comes_first_and_can_be_kept_for_every_project(stage, library, tmp_path):
    mine = json.loads((BUILT_IN / "techniques" / "flash.json").read_text())
    mine["params"]["stops"]["default"] = 1.0
    mine["looks"] = "A soft blink."
    (stage / "techniques").mkdir()
    (stage / "techniques" / "flash.json").write_text(json.dumps(mine))
    assert put(stage, "flash")["params"]["stops"] == 1.0
    found = run(stage, "techniques", "blink")["techniques"]
    assert found == [{"technique": "flash", "name": "White flash", "family": "light", "on": "shot", "looks": "A soft blink.",
                      "from": "project"}]
    assert run(stage, "technique", "flash")["from"] == "project"
    run(stage, "technique", "flash", "--everywhere")
    assert json.loads((library / "techniques" / "flash.json").read_text()) == mine
    shutil.rmtree(stage / "techniques")
    assert run(stage, "technique", "flash")["from"] == "library"
    assert "is not the project's" in run(stage, "technique", "whip", "--everywhere", fails=True)


def test_techniques_are_found_by_what_people_call_them(stage):
    names = lambda *words: [one["technique"] for one in run(stage, "techniques", *words)["techniques"]]
    assert len(names()) == len(CARDS)
    assert "text-behind-person" in names("text", "behind") and "step-printing" in names("chungking") and "speed-ramp" in names("slow", "ramp")
    assert names("--family", "sound") == ["riser-into-hit", "silence-before-the-drop", "sounds-on-cuts"]


def test_words_that_find_nothing_say_to_ask_in_english_and_a_card_may_have_its_own_language(stage):
    found = run(stage, "techniques", "글자를", "사람", "뒤에")
    assert found["techniques"] == [] and "'글자를 사람 뒤에'" in found["note"] and "in English" in found["note"]
    assert "note" not in run(stage, "techniques", "behind")
    mine = json.loads((BUILT_IN / "techniques" / "text-behind-person.json").read_text())
    (stage / "techniques").mkdir()
    (stage / "techniques" / "text-behind-person.json").write_text(json.dumps(mine | {"words": ["글자", "사람 뒤"]}))
    assert [one["technique"] for one in run(stage, "techniques", "글자를", "사람", "뒤에")["techniques"]] == ["text-behind-person"]


def test_a_batch_takes_techniques_among_its_steps(stage):
    steps = [{"op": "technique", "name": "whip", "at": "b:4"}, {"op": "technique", "name": "flash", "at": "b:4"},
             {"op": "technique", "name": "slow-push", "layer": "three"}]
    before = comp_of(stage)
    run(stage, "op", "batch", "main", "--ops", json.dumps(steps))
    assert [one["style"] for one in layer(stage, "two")["styles"]] == ["whip-in", "flash"] and comp_of(stage) != before


def test_the_whip_throws_one_shot_out_and_the_next_in(stage):
    put(stage, "whip", direction="right", length="f:4", travel=1.0, snap=2.0)
    keys = lambda name: [(key["at"], key["v"]) for key in json.loads((stage / "styles" / f"{name}.json").read_text())["tracks"]["position"]]
    assert keys("whip-out") == [("f:-4", [0.0, 0.0]), ("f:-3", [0.0625, 0.0]), ("f:-2", [0.25, 0.0]), ("f:-1", [0.5625, 0.0]), ("f:0", [1.0, 0.0])]
    assert [x for _, (x, _) in keys("whip-in")] == [-1.0, -0.5625, -0.25, -0.0625, 0.0]
    assert layer(stage, "one")["transform"]["edges"] == layer(stage, "two")["transform"]["edges"] == "mirror"


def test_a_j_cut_is_heard_before_it_is_seen(stage):
    put(stage, "j-cut", lead="f:12", fade="f:3")
    heard = next(one for one in comp_of(stage)["layers"] if one["id"] not in ("music", "one", "two", "three"))
    project = Project.load(stage)
    resolved = resolve(project, load_comp(project, "main"))
    cut = {one.layer.id: one for one in resolved.cuts}
    early, two = cut[heard["id"]], cut["two"]
    assert (early.first, early.end) == (two.first - 12, two.first)
    assert early.source_frame(early.end - 1) + 1 == two.source_frame(two.first)  # the sound runs on through the cut
    assert heard["transform"]["opacity"] == 0 and heard["sound"]["fade_in"] == "f:3" and "sound" in layer(stage, "two")


def test_the_split_screens_panels_fill_the_frame(stage):
    put(stage, "split-screen", gap=0.0, focus=[])
    panels = [one for one in comp_of(stage)["layers"] if one.get("masks")]
    assert [round(one["transform"]["position"][0], 4) for one in panels] == [round((k + 0.5) / 3, 4) for k in range(3)]
    assert all(one["masks"][0]["size"] == [round(1 / 3, 6), 1.0] for one in panels)


def test_silence_before_the_drop_ends_on_the_drop(stage):
    put(stage, "silence-before-the-drop", length="b:1", black=False, ramp="f:1")
    resolved = resolve(Project.load(stage), load_comp(Project.load(stage), "main"))
    (gain,) = [sound.gain for sound in resolved.sounds if sound.layer.id == "music"]
    at = lambda beat: resolved.grid.times[beat]
    frame = TICKS_PER_SECOND * 1001 // 30000
    # as loud as before until the silence begins a beat before the drop on b:12, and again from the drop on
    assert [gain.at(ticks)[0] for ticks in (at(11) - 2 * frame, at(11) + 2 * frame, at(12) - 2 * frame, at(12) + frame)] == [0, -60, -60, 0]


def test_cuts_can_come_a_little_before_their_beats(stage):
    """`early` moves every cut but the last shot's end, which stays on the beat the run ends on."""
    placed = lambda: sorted((cut.first, cut.end) for cut in resolve(Project.load(stage), load_comp(Project.load(stage), "main")).cuts
                            if cut.layer.id not in ("one", "two", "three"))
    before = comp_of(stage)
    put(stage, "beat-cuts", every="b:2")
    exact = placed()
    assert [first for first, _ in exact] == [68, 98, 128] and exact[-1][1] == 158
    (stage / "comps" / "main.json").write_text(json.dumps(before))
    put(stage, "beat-cuts", every="b:2", early=2)
    assert placed() == [(66, 96), (96, 126), (126, 158)]
    (stage / "comps" / "main.json").write_text(json.dumps(before))
    put(stage, "accelerating-cuts", shots=SHOTS[:3], lengths=[2, 1, 1], early=1)
    assert placed() == [(127, 157), (157, 172), (172, 188)]  # into b:12, frame 188: the drop itself is not early


def test_a_title_can_be_shaken(stage):
    """A page has no footage beyond its edge to mirror, so the shake leaves its edges alone."""
    from clips import TITLE

    (stage / "graphics" / "title.html").write_text(TITLE)
    comp = comp_of(stage)
    comp["layers"].append({"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display", "start": "b:4",
                           "out": "b:4", "params": {"colour": "red"}})
    (stage / "comps" / "main.json").write_text(json.dumps(comp))
    run(stage, "op", "technique", "main", "shake", "--layer", "title", "--at", "b:5")
    assert "transform" not in layer(stage, "title") and layer(stage, "title")["styles"][0]["style"] == "shake"
    run(stage, "op", "technique", "main", "shake", "--layer", "two", "--at", "b:5")
    assert layer(stage, "two")["transform"]["edges"] == "mirror"

