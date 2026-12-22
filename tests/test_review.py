"""`lungecuta review` (src/lungecuta/review.py): what counts as a shot, what is measured at
each cut, and what is said of an edit, with a stand-in for what macOS sees."""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from click.testing import CliRunner
from PIL import Image

from clips import comp_json, put_comp
from lungecuta import review as reviewing
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.media import Project
from lungecuta.review import Shot, filled, shots, techniques_on
from lungecuta.seeing import Box, Seen

B4 = 68  # comp_json's comps: 29.97 fps, beat k at 0.25 + k / 2 seconds; b:0 is frame 8, b:4 frame 68, b:8 frame 128


def shot(name, start, length, source="0s", **more):
    return {"id": name, "type": "footage", "media": "C0001", "start": start, "out": length, "source_start": source} | more


def resolved_with(project_dir, *layers, **changes):
    comp = comp_json(markers=[], **changes)
    comp["layers"] = [comp["layers"][0], *layers]
    put_comp(project_dir, comp)
    project = Project.load(project_dir)
    return resolve(project, load_comp(project, "main"))


def runs(resolved):
    return [(one.first, one.end, one.layers) for one in shots(resolved)]


# ---- what is a shot ---------------------------------------------------------------------------

def test_a_shot_is_a_stretch_one_layer_has_the_picture(cut_project):
    resolved = resolved_with(cut_project, shot("a", "b:0", "b:4"), shot("b", "b:4", "b:4"))
    assert runs(resolved) == [(0, 8, ()), (8, 68, ("a",)), (68, 128, ("b",)), (128, 188, ())]
    # a viewer counts two: nothing is on screen before the first and after the second
    assert filled(shots(resolved)) == [Shot(0, 68, ("a",), ("a",)), Shot(68, 128, ("b",), ("b",))]


def test_a_split_shot_that_goes_on_is_one(cut_project):
    whole = shot("a", "b:0", "b:4")
    goes_on = shot("a.2", "b:2", "b:2", "1s")  # b:2 is a second after b:0, on another frame's middle
    skips = goes_on | {"source_start": "1.3s"}
    closer = goes_on | {"transform": {"scale": 1.3}}
    for later, count in ((goes_on, 1), (skips, 2), (closer, 2)):
        found = filled(shots(resolved_with(cut_project, whole | {"out": "b:2"}, later)))
        assert len(found) == count, later


def test_an_inset_and_an_added_layer_are_no_cut(cut_project):
    base = shot("a", "b:0", "b:8", time={"speed": 0.5})
    inset = shot("inset", "b:4", "b:2", transform={"scale": 0.3})
    ghost = shot("ghost", "b:4", "b:2", blend="add")
    cutout = shot("cutout", "b:4", "b:2", masks=[{"shape": "subject"}])
    for over in (inset, ghost, cutout):
        assert len(filled(shots(resolved_with(cut_project, base, over)))) == 1, over["id"]
    faded = shot("faded", "b:4", "b:2", transform={"opacity": 0.4})
    assert len(filled(shots(resolved_with(cut_project, base, faded)))) == 1
    over = filled(shots(resolved_with(cut_project, base, shot("over", "b:4", "b:2"))))
    assert [one.layers for one in over] == [("a",), ("over",), ("a",)]


def test_panels_beside_each_other_are_one_picture(cut_project):
    half = {"scale": 0.5}
    left = shot("left", "b:0", "b:4", transform=half | {"position": [0.25, 0.5]})
    right = shot("right", "b:2", "b:2", transform=half | {"position": [0.75, 0.5]})
    assert [one.layers for one in filled(shots(resolved_with(cut_project, left, right)))] == [("left",), ("right", "left")]


def test_a_dissolve_changes_shots_in_its_middle_and_is_judged_either_side(cut_project):
    resolved = resolved_with(cut_project, shot("a", "b:0", "b:4"), shot("b", "b:4", "b:4", "f:9", time={"speed": 0.5}),
                             transitions=[{"type": "dissolve", "layers": ["a", "b"], "length": "f:8"}])
    a, b = filled(shots(resolved))
    assert (a.end, b.first, b.join) == (B4, B4, "dissolve")
    ramp = next(cut.ramps[0] for cut in resolved.cuts if cut.layer.id == "b")
    assert reviewing._either_side(resolved, a, b) == (ramp[0] - 1, ramp[1]) and ramp[0] < B4 < ramp[1]


def test_a_precomps_own_cuts_count(cut_project):
    inner = comp_json(id="inner", markers=[], end="2s")
    inner.pop("beats")
    inner["layers"] = [shot("x", "0s", "1s"), shot("y", "1s", "1s", "1s", transform={"scale": 2.0})]
    put_comp(cut_project, inner)
    resolved = resolved_with(cut_project, shot("a", "b:0", "b:4"), {"id": "card", "type": "comp", "comp": "inner", "start": "b:4", "out": "b:4"})
    assert [one.layers for one in filled(shots(resolved))] == [("a",), ("card/x",), ("card/y",)]


def test_a_title_card_with_nothing_under_it_is_a_shot(cut_project):
    page = {"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display", "start": "b:0", "out": "b:8"}
    (cut_project / "graphics" / "title.html").write_text("<script>window.renderAt = () => {}; window.ready = true</script>")
    resolved = resolved_with(cut_project, shot("a", "b:4", "b:4"), page)
    assert [one.layers for one in filled(shots(resolved))] == [("title",), ("a",)]


# ---- a comp gone through ----------------------------------------------------------------------

@pytest.fixture
def eyes(monkeypatch):
    """macOS's eye goes to the left side of every shot of `a` and to the right of the others',
    by the light in the frame's first rows."""
    def look_at(codes):
        left = codes[:, :4].mean() < 0.02  # the shots under test that leave the left edge bare
        return Seen(faces=[Box(0.1, 0.1, 0.4, 0.6)], people=[], things=[], attention=None, eye=(0.9, 0.5) if left else (0.1, 0.5), pull=1)

    monkeypatch.setattr(reviewing, "look_at", look_at)
    monkeypatch.setattr(reviewing, "feature_print", lambda codes: np.full(4, 1.0 if codes[:, :4].mean() < 0.02 else 0.0, np.float32))


def go_through(project, *args, fails=False):
    result = CliRunner().invoke(main, ["review", "main", *args, "--project", str(project)])
    assert (result.exit_code != 0) == fails, result.output + repr(result.exception)
    return str(result.exception) if fails else json.loads(result.output)


ASIDE = {"position": [0.8, 0.5]}  # the picture moved right: a third of the frame's left is bare


def signals(found):
    return {one["signal"]: one for one in found["signals"]}


def test_every_cut_and_what_is_wrong_with_it(cut_project, eyes):
    resolved_with(cut_project, shot("a", "b:0", "b:4"), shot("b", "b:4", "b:1", "f:9"), shot("c", "b:5", "b:3", "f:9", transform=ASIDE))
    found = go_through(cut_project)
    assert [(join["at"], join["beat"], join["from"], join["to"]) for join in found["joins"]] == [
        ("f:68", 4.04, "a", "b"), ("f:83", 5.04, "b", "c")]
    said = signals(found)
    assert [place["at"] for place in said["alike"]["places"]] == ["f:68"]  # a and b are one view
    assert "eye_jumps" not in said  # the eye goes far, but into a shot of 1.5 s
    assert found["joins"][1]["eye_goes"] == 0.8 and found["joins"][1]["unlike"] == 2.0
    assert said["nothing_on_screen"]["count"] == 2 and said["dark_first_frame"]["places"] == [{"at": "f:0", "light": 0.0}]
    assert all(one["read"].split()[:2] == ["lungecuta", "craft"] for one in found["signals"])
    assert found["measures"]["pace"]["shots"] == 3 and found["measures"]["faces"]["close"] == 3
    (sheet,) = found["pages"]
    assert Image.open(sheet).width == 6 * 64  # three pairs a row, at the preview's own size


def test_the_eye_jumps_into_a_short_shot(cut_project, eyes):
    resolved_with(cut_project, shot("a", "b:0", "b:4"), shot("b", "b:4", "b:1", "f:9", transform=ASIDE), shot("c", "b:5", "b:3"))
    said = signals(go_through(cut_project))
    assert [(place["at"], place["eye_goes"]) for place in said["eye_jumps"]["places"]] == [("f:68", 0.8)]


def test_a_transition_is_no_accident(cut_project, eyes):
    layers = shot("a", "b:0", "b:4"), shot("b", "b:4", "b:1", "f:9", transform=ASIDE)
    resolved_with(cut_project, *layers, end="b:5")
    assert {"eye_jumps", "light_jumps"} & set(signals(go_through(cut_project)))
    run = CliRunner().invoke(main, ["op", "technique", "main", "whip", "--at", "b:4", "--project", str(cut_project)])
    assert run.exit_code == 0, run.output
    project = Project.load(cut_project)
    assert techniques_on(project, resolve(project, load_comp(project, "main")))[0][0] == "whip"
    found = go_through(cut_project)
    assert found["joins"][0]["join"] == "whip" and found["techniques"] == {"whip": 1}
    assert not {"eye_jumps", "light_jumps", "alike", "movement_against"} & set(signals(found))


def test_equal_lengths_and_a_cut_on_every_beat(cut_project, eyes):
    each = [shot(f"s{k}", f"b:{k}", "b:1", f"f:{k}", transform=ASIDE if k % 2 else {}) for k in range(12)]
    said = signals(go_through_after(cut_project, *each))
    assert said["equal_lengths"]["places"][0]["shots"] >= 10 and said["cut_on_every_beat"]["places"][0]["beats"] == 11
    assert said["flat_pace"]["places"][0]["varied"] < 0.1


@pytest.mark.parametrize(("lengths", "flat"), [
    ([1.0] * 12, True), ([1.0] * 11 + [4.0], True),  # one long shot at the end gives an edit no shape
    ([1, 1.1, 0.95, 1, 1.05, 1, 0.9, 1], True), ([2, 2, 2, 1, 1, 1, 0.5, 0.5, 0.5, 0.5], False)])
def test_an_edit_is_flat_where_all_but_one_shot_last_as_long(lengths, flat):
    lengths = np.array(lengths, float)
    r = SimpleNamespace(edit=SimpleNamespace(lengths=lengths), resolved=None, shots=None, measured={
        "pace": {"shots": len(lengths), "usual": 1.0}, "music": None, "sound": None, "parts": []})
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(reviewing, "equal_run", lambda lengths: (0, 1))
        assert [one["signal"] for one in reviewing._rhythm(r)] == (["flat_pace"] if flat else [])


@pytest.mark.parametrize(("heard", "parts", "said"), [(-0.6, 6, False), (-0.6, 12, True), (-0.9, 6, True), (-0.35, 40, False), (None, 12, False)])
def test_cutting_against_the_song_is_named_where_it_is_no_chance(heard, parts, said):
    """Six parts of two things that have nothing to do with each other often come out at -0.6; twelve seldom do."""
    r = SimpleNamespace(edit=SimpleNamespace(lengths=np.array([1.0, 2.0])), measured={
        "pace": {"shots": 2, "usual": 1.5}, "music": None, "sound": {"with_the_cutting": heard}, "parts": [{"level": -20.0}] * parts})
    assert [one["signal"] for one in reviewing._rhythm(r)] == (["against_the_song"] if said else [])


def test_a_join_names_the_layers_on_either_side_of_it(cut_project, eyes):
    """A shot split in two is one shot: it is left by its second part and entered by its first."""
    halves = lambda name, at, source: (shot(name, f"b:{at}", "b:2", source), shot(f"{name}.2", f"b:{at + 2}", "b:2", f"f:{int(source[2:]) + 30}"))
    found = go_through_after(cut_project, *halves("a", 0, "f:0"), *halves("b", 4, "f:9"))
    assert [(join["from"], join["to"]) for join in found["joins"]] == [("a.2", "b")]


def go_through_after(project, *layers, **changes):
    resolved_with(project, *layers, **changes)
    return go_through(project)


def test_words_are_held_against_what_can_be_read(cut_project, eyes):
    (cut_project / "graphics" / "words.html").write_text(
        """<style>body{margin:0;font:7px sans-serif}div{position:absolute;white-space:nowrap}</style>
        <div style="left:14px;top:8px;font-size:12px">Name</div><div style="left:30px;top:69px;font-size:1.5px">tiny words</div>
        <div id="fast" style="left:10px;top:40px">a line that is far too long to read in this time</div>
        <script>window.renderAt = (t) => { fast.style.opacity = t < 0.5 ? 1 : 0 }; window.ready = true</script>""")
    words = {"id": "words", "type": "graphics", "page": "graphics/words.html", "space": "display", "start": "b:0", "out": "b:4"}
    found = go_through_after(cut_project, shot("a", "b:0", "b:8", time={"speed": 0.5}), words)
    said = signals(found)
    (fast,) = said["read_too_fast"]["places"]
    assert fast["text"].startswith("a line that is") and fast["at_most"] == 20 and fast["characters_a_second"] > 60
    assert [place["text"] for place in said["small_type"]["places"]] == ["tiny words"]
    assert "tiny words" in {place["text"] for place in said["outside_safe_area"]["places"]}
    assert [place["text"] for place in said["words_on_a_face"]["places"]] == ["Name"]  # the stand-in's face is there
    assert found["words"][0]["texts"] == 3


STROBE = [shot(f"on{k}", f"f:{20 + 6 * k}", "f:3", "f:9") for k in range(12)]  # five a second, between black


def test_a_flashing_edit_is_named_and_so_are_the_shots_of_its_render(cut_project, eyes):
    (flashing,) = signals(go_through_after(cut_project, *STROBE, end="b:8"))["flashes"]["places"]
    assert 20 <= int(flashing["at"][2:]) <= 23 and 86 <= int(flashing["to"][2:]) <= 89 and flashing["share"] > 0.25
    assert flashing["layers"][:2] == ["on0", "on1"] and "beat" in flashing
    assert "flashes" not in signals(go_through_after(cut_project, *STROBE[::3], end="b:8"))

    resolved_with(cut_project, *STROBE, end="b:8")
    said = lambda *args: json.loads(CliRunner().invoke(main, [*args, "--project", str(cut_project)]).stdout)
    draft = said("render", "main", "--preset", "draft-h264")["file"]
    found = said("flash", draft)
    assert not found["ok"] and found["failures"][0]["in_comp"]["layers"][:2] == ["on0", "on1"]
    assert found["failures"][0]["in_comp"]["at"] == f"f:{found['failures'][0]['from_frame']}"
    resolved_with(cut_project, *STROBE[:-1], end="b:8")
    found = said("flash", draft)
    assert found["in_comp"].startswith("main has changed since") and "in_comp" not in found["failures"][0]


def test_letters_behind_somebody_are_named(cut_project, eyes):
    """What stands in front covers the right half of the frame: all of C and D, and nothing of A and B."""
    (cut_project / "graphics" / "words.html").write_text(
        """<style>body{margin:0}div{position:absolute;left:28px;top:24px;font:20px monospace}</style><div>AB CD</div>
        <script>window.renderAt = () => {}; window.ready = true</script>""")  # 12 pixels a letter: C begins at 64 of 128
    words = {"id": "words", "type": "graphics", "page": "graphics/words.html", "space": "display", "start": "b:0", "out": "b:4"}
    front = shot("front", "b:0", "b:4", transform={"position": [1.0, 0.5]})
    said = lambda *layers: signals(go_through_after(cut_project, shot("a", "b:0", "b:4"), *layers))
    (hidden,) = said(words, front)["hidden_letters"]["places"]
    assert hidden == {"at": "f:9", "beat": 0.1, "layer": "words", "text": "AB CD", "hidden": 2, "of": 4, "reads": "AB __"}
    assert "hidden_letters" not in said(front, words), "words over everything are hidden by nothing"
    passing = front | {"out": "b:2"}
    assert "hidden_letters" not in said(words, passing), "what is seen for a while can be read"
    assert "hidden_letters" not in said(words, front | {"blend": "add"}), "light laid over words hides nothing"


def test_an_edit_beside_a_reference(cut_project, eyes, library):
    kept = {"name": "reel", "file": "reel.mp4", "measures": {"seconds": 9, "pace": {"shots": 9, "usual": 0.5, "equal_in_a_row": {"shots": 2}},
            "music": None, "light": {"usual": 40.0}, "faces": {"close": 3, "medium": 0, "wide": 0, "none": 1}}, "shots": []}
    (library / "references").mkdir()
    (library / "references" / "reel.json").write_text(json.dumps(kept))
    resolved_with(cut_project, shot("a", "b:0", "b:4"), shot("b", "b:4", "b:4", "f:9"))
    found = go_through(cut_project, "--like", "reel")
    rows = {row["what"]: (row["here"], row["there"]) for row in found["beside"]["rows"]}
    assert found["beside"]["study"] == "reel" and rows["usual shot, s"][1] == 0.5 and rows["usual shot, s"][0] > 1.9
    assert rows["light"][1] == 40 and rows["tempo"] == (120.0, None) and rows["close shots of faces, share"] == (1.0, 0.75)
    assert "no study 'other'; there are reel" in go_through(cut_project, "--like", "other", fails=True)


def test_an_edit_without_sound_or_a_beat(cut_project, eyes):
    comp = comp_json(markers=[], end="3s")
    comp.pop("beats")
    comp["layers"] = [shot("a", "0s", "1s"), shot("b", "1s", "1s", "f:9", transform=ASIDE), shot("c", "2s", "1s", "f:30")]
    put_comp(cut_project, comp)
    found = go_through(cut_project)
    assert found["measures"]["music"] is None and found["measures"]["sound"] is None
    assert [join["at"] for join in found["joins"]] == ["f:30", "f:60"] and "beat" not in found["joins"][0]


# ---- what is on a cut -------------------------------------------------------------------------

def put_on(project, name, *args):
    run = CliRunner().invoke(main, ["op", "technique", "main", name, *args, "--project", str(project)])
    assert run.exit_code == 0, f"{name}: {run.output} {run.exception!r}"


def joins(project_dir):
    project = Project.load(project_dir)
    resolved = resolve(project, load_comp(project, "main"))
    return [one.join for one in shots(resolved, techniques_on(project, resolved)) if one.layers][1:]


PAIR = shot("a", "b:0", "b:4"), shot("b", "b:4", "b:4", "f:9", transform=ASIDE | {"edges": "mirror"})


@pytest.mark.parametrize(("technique", "args", "expected"), [
    ("handheld", ["--layer", "b"], "cut"),  # it runs through the shot: nothing happens on its cut
    ("flash", ["--at", "b:4", "--layer", "b"], "flash"),
    ("zoom-punch", ["--at", "b:4", "--layer", "b"], "zoom-punch"),
    ("whip", ["--at", "b:4"], "whip"),
    ("light-leak", ["--at", "b:4"], "light-leak"),
    ("datamosh", ["--at", "b:4"], "datamosh"),
    ("glitch", ["--at", "b:4"], "rgb_split"),
    ("dip", ["--at", "b:4"], "dip"),
])
def test_a_cut_is_named_for_what_is_on_it(cut_project, technique, args, expected):
    resolved_with(cut_project, *PAIR)
    put_on(cut_project, technique, *args)
    assert joins(cut_project) == [expected]


def test_light_over_the_whole_comp_is_on_no_cut(cut_project):
    page = {"id": "dust", "type": "graphics", "page": "graphics/dust.html", "space": "display", "start": "b:0", "out": "b:8", "blend": "add"}
    (cut_project / "graphics" / "dust.html").write_text("<script>window.renderAt = () => {}; window.ready = true</script>")
    resolved_with(cut_project, *PAIR, shot("c", "b:8", "b:2"), page)
    assert joins(cut_project) == ["dust", "cut"], "over one cut it is on it"
    resolved_with(cut_project, *PAIR, shot("c", "b:8", "b:2"), page | {"out": "b:9"})
    assert joins(cut_project) == ["cut", "cut"]


def test_a_cut_inside_one_clip_is_named_for_what_it_does(cut_project, eyes):
    """The stand-in for macOS's eye sees every shot alike: one closer by a quarter is meant, one by a
    twentieth is a slip, and so is a skip of the clip, until there are three."""
    def said(*layers):
        found = go_through_after(cut_project, *layers)
        return [(j["join"], j.get("closer")) for j in found["joins"]], [p["at"] for p in signals(found).get("alike", {"places": []})["places"]]

    first, on = shot("a", "b:0", "b:2"), shot("a.2", "b:2", "b:2", "1s")
    assert said(first, on | {"transform": {"scale": 1.25}}) == ([("punch-in", 1.25)], [])
    assert said(first, on | {"transform": {"scale": 1.05}}) == ([("punch-in", 1.05)], ["f:38"])
    assert said(first, on | {"source_start": "1.3s"}) == ([("jump", None)], ["f:38"])
    row = [shot(f"s{k}", f"b:{k}", "b:1", f"f:{k * 18}") for k in range(4)]  # 15 frames each, and three skipped between
    assert said(*row) == ([("jump", None)] * 3, [])


def test_a_layer_nobody_sees_begins_no_shot(cut_project):
    silent = shot("b.2", "b:3", "b:1", "f:2", transform={"opacity": 0.0}, sound={"gain": 0.0})
    resolved = resolved_with(cut_project, *PAIR, shot("inset", "b:1", "b:3", transform={"scale": 0.3}))
    seen = runs(resolved)
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"].append(silent | {"sound": None})
    comp["layers"][-1].pop("sound")
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    assert runs(resolve(project, load_comp(project, "main"))) == seen
