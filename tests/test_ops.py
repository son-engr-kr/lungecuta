"""Edit operations on the comp in tests/clips.py: shot1 from b:0 for 4 beats, shot2 from b:4
for 4 beats at half speed, music under them, 120 BPM with the first beat at 0.25 s."""
import json

import pytest
from click.testing import CliRunner

from lungecuta import ops
from lungecuta.cli import main
from lungecuta.media import Project

from clips import comp_json, put_comp


def layers(project):
    return {layer["id"]: layer for layer in json.loads((project / "comps" / "main.json").read_text())["layers"]}


def test_a_move_keeps_beat_literals_on_beats(cut_project):
    result = ops.move(Project.load(cut_project), "main", "shot2", "b:1")
    assert layers(cut_project)["shot2"]["start"] == "b:5"
    assert result["changes"] == ["shot2 start moved b:4 to b:5"]
    ops.move(Project.load(cut_project), "main", "shot2", "b:-0.5")
    assert layers(cut_project)["shot2"]["start"] == "b:4+0.5"


def test_a_trim_moves_one_point_and_leaves_the_start(cut_project):
    ops.trim(Project.load(cut_project), "main", "shot1", "out", "b:-0.5")
    shot1 = layers(cut_project)["shot1"]
    assert (shot1["start"], shot1["out"]) == ("b:0", "b:3.5")
    with pytest.raises(AssertionError, match="puts in after out"):
        ops.trim(Project.load(cut_project), "main", "shot1", "in", "b:4")


def shown(project):
    """What each footage layer shows on every comp frame it is on: its source frames with their
    weights, and where, how large, how clear and how turned it is placed."""
    from lungecuta.comp import load_comp, resolve
    from lungecuta.ticks import ticks_per_frame

    resolved = resolve(Project.load(project), load_comp(Project.load(project), "main"))
    tick = ticks_per_frame(resolved.rate)
    return {cut.layer.id: {k: (cut.samples(k), None if cut.placement is None else (*cut.placement.at(k * tick), cut.placement.rotation_at(k * tick)))
                           for k in range(cut.first, cut.end)} for cut in resolved.cuts}


@pytest.mark.parametrize("by", ["f:-5", "b:-0.5", "-0.2s"])
@pytest.mark.parametrize("start", ["b:4", "f:60", "bar:1"])
@pytest.mark.parametrize("how", ["plain", "slow", "keys", "techniques"])
def test_an_in_point_goes_before_the_start_and_nothing_else_moves(cut_project, by, start, how):
    """More of a shot's beginning is seen: what it showed stays on the frames it was on, with its
    keys, styles and speed where they were, and the frames before those come before them."""
    comp = comp_json()
    shot = {"id": "shot2", "type": "footage", "media": "C0001", "start": start, "out": "b:3", "source_start": "f:12",
            "markers": [{"t": "b:1", "name": "hit"}]}
    if how == "slow":
        shot |= {"time": {"speed": 0.3}, "source_start": "0.61s"}
    if how == "keys":
        shot |= {"transform": {"scale": {"keys": [{"t": "f:3", "v": 1.0}, {"t": "b:2", "v": 1.5, "ease": "out"}]}, "rotation": 4.0},
                 "motion_blur": {"shutter_deg": {"keys": [{"t": "0.25s", "v": 90}, {"t": "b:1", "v": 180}]}}}
    comp["layers"][2] = shot
    put_comp(cut_project, comp)
    if how == "techniques":
        for name, at in (("speed-ramp", "b:5"), ("zoom-punch", "b:6")):
            put = CliRunner().invoke(main, ["op", "technique", "main", name, "--at", at, "--layer", "shot2", "--project", str(cut_project)])
            assert put.exit_code == 0, put.output
    before = shown(cut_project)
    ops.trim(Project.load(cut_project), "main", "shot2", "in", by)
    after, was = shown(cut_project)["shot2"], before["shot2"]
    assert min(after) < min(was) and max(after) == max(was)
    assert {k: after[k] for k in was} == was
    first = [after[k][0][0][0] for k in range(min(after), min(was) + 1)]
    assert first == sorted(first) and first[0] < first[-1], "the source runs on into what it showed"
    layer = layers(cut_project)["shot2"]
    assert "in" not in layer  # its start is where it is seen from
    ops.trim(Project.load(cut_project), "main", "shot2", "in", by.replace("-", ""))  # and back
    assert shown(cut_project) == before


def test_an_in_point_goes_no_further_back_than_there_is_something_to_show(cut_project):
    project = lambda: Project.load(cut_project)
    with pytest.raises(AssertionError, match="before the first frame"):
        ops.trim(project(), "main", "shot1", "in", "f:-3")  # it starts on its clip's frame 2
    with pytest.raises(AssertionError, match="start 0.750 s before the comp does"):
        ops.trim(project(), "main", "shot1", "in", "-1s")
    with pytest.raises(AssertionError, match="music has 0.000 s of sound before its start"):
        comp = comp_json()
        comp["layers"][0]["start"] = "1s"
        comp["layers"][1]["start"], comp["layers"][2]["start"] = "b:0", "b:4"
        put_comp(cut_project, comp)
        ops.trim(project(), "main", "music", "in", "-0.5s")
    put_comp(cut_project, comp_json())
    (cut_project / "graphics").mkdir(exist_ok=True)
    (cut_project / "graphics" / "title.html").write_text("<script>window.ready = Promise.resolve(); window.renderAt = () => {}</script>")
    ops.graphic(project(), "main", "graphics/title.html", "b:2", "b:2")
    with pytest.raises(AssertionError, match="title has nothing before its start, where its page begins"):
        ops.trim(project(), "main", "title", "in", "f:-5")


def test_a_sound_begins_sooner_in_its_source(cut_project):
    comp = comp_json()
    comp["layers"].append({"id": "again", "type": "audio", "media": "track", "start": "b:6", "out": "0.8s", "source_start": "3s",
                           "gain": {"keys": [{"t": "0s", "v": -6}, {"t": "0.4s", "v": 0}]}})
    put_comp(cut_project, comp)
    ops.trim(Project.load(cut_project), "main", "again", "in", "-0.25s")
    again = layers(cut_project)["again"]
    assert (again["source_start"], again["out"]) == ("2.75s", "1.05s") and "in" not in again
    assert [key["t"] for key in again["gain"]["keys"]] == ["0.25s", "0.65s"]


def test_a_layer_on_a_bar_is_moved_by_frames(cut_project):
    comp = comp_json()
    comp["layers"][2] |= {"start": "bar:1", "source_start": "f:10"}
    put_comp(cut_project, comp)
    ops.move(Project.load(cut_project), "main", "shot2", "b:4")
    assert layers(cut_project)["shot2"]["start"] == "bar:2"  # a bar while it is on one
    ops.move(Project.load(cut_project), "main", "shot2", "f:-3")
    assert layers(cut_project)["shot2"]["start"].startswith("b:7+0.")


def test_a_pages_params_are_changed_one_by_one(cut_project):
    (cut_project / "graphics").mkdir(exist_ok=True)
    (cut_project / "graphics" / "title.html").write_text("<script>window.ready = true; window.renderAt = () => {}</script>")
    project = lambda: Project.load(cut_project)
    ops.graphic(project(), "main", "graphics/title.html", "b:2", "b:2", {"text": "AGAIN", "css": "color: red", "fit": [0.9, 0.5]})
    result = ops.params(project(), "main", "title", {"text": "NOW", "css": None, "by": "word"})
    assert layers(cut_project)["title"]["params"] == {"text": "NOW", "fit": [0.9, 0.5], "by": "word"}
    assert result["changes"] == ['title param text changed from "AGAIN" to "NOW"', 'title param css taken off (it was "color: red")',
                                 'title param by set to "word"']
    with pytest.raises(AssertionError, match="title has no param 'colour' to take off; it has by, fit, text"):
        ops.params(project(), "main", "title", {"colour": None})
    with pytest.raises(AssertionError, match="shot1 is a footage layer"):
        ops.params(project(), "main", "shot1", {"text": "NOW"})
    done = CliRunner().invoke(main, ["op", "params", "main", "title", "--params", '{"text": "THEN"}', "--project", str(cut_project)])
    assert done.exit_code == 0 and layers(cut_project)["title"]["params"]["text"] == "THEN"


def test_a_comp_ends_on_a_beat_that_falls_on_a_frame(cut_project):
    """At 24 frames a second beat 8, at 4.25 s, is frame 102 exactly."""
    from lungecuta.comp import load_comp, resolve

    ops.new_comp(Project.load(cut_project), "short", size=(128, 72), rate="24", end="b:8", music="track")
    assert resolve(Project.load(cut_project), load_comp(Project.load(cut_project), "short")).end == 102


def test_a_comp_starts_at_a_bar_of_its_song(cut_project):
    """The song's beats are half a second apart from 0.25 s, four to a bar: its bar 2 is at 4.25 s."""
    from lungecuta.comp import load_comp, resolve

    project = lambda: Project.load(cut_project)
    result = ops.new_comp(project(), "late", size=(128, 72), rate="25", end="bar:2", music="track", music_from="bar:2")
    assert result["changes"][0].endswith("with track as its music from 4.25s (the comp's bar:0 is its bar:2)")
    made = json.loads((cut_project / "comps" / "late.json").read_text())
    assert made["layers"][0]["source_start"] == "4.25s"
    resolved = resolve(project(), load_comp(project(), "late"))
    assert resolved.grid.times[0] == 0 and resolved.grid.downbeats[:2] == (0, 4)
    assert resolved.end == 100, "two bars of two seconds at 25 frames a second"
    between = ops.new_comp(project(), "between", size=(128, 72), rate="25", end="b:4", music="track", music_from="1.5s")
    assert "the comp's bar:0 is its bar:1" in between["changes"][0]
    assert resolve(project(), load_comp(project(), "between")).grid.times[0] == 705600000 // 4  # its first beat, at 1.75 s
    for wrong, why in (("f:30", "a time in it, a beat or a bar"), ("bar:40", "outside|downbeat"), ("40s", "past its end")):
        with pytest.raises(AssertionError, match=why):
            ops.new_comp(project(), "wrong", size=(128, 72), rate="25", end="b:4", music="track", music_from=wrong)
    with pytest.raises(AssertionError, match="there is none"):
        ops.new_comp(project(), "wrong", size=(128, 72), rate="25", end="4s", music_from="1s")


def test_a_slip_changes_the_source_in_its_own_unit(cut_project):
    ops.slip(Project.load(cut_project), "main", "shot1", "f:3")
    assert layers(cut_project)["shot1"]["source_start"] == "f:5"
    ops.slip(Project.load(cut_project), "main", "shot1", "f:-5")
    assert layers(cut_project)["shot1"]["source_start"] == "f:0"
    with pytest.raises(AssertionError, match="before the first frame"):  # shot1 shows from its layer time 0
        ops.slip(Project.load(cut_project), "main", "shot1", "f:-1")


def test_a_roll_moves_the_cut_between_two_layers(cut_project):
    ops.roll(Project.load(cut_project), "main", "shot1", "shot2", "b:0.5")
    found = layers(cut_project)
    assert found["shot1"]["out"] == "b:4.5" and found["shot2"]["in"] == "b:0.5"
    assert found["shot2"]["start"] == "b:4", "the start, and so the keys, stay"


def test_a_cut_is_rolled_earlier_than_the_second_shot_started(cut_project):
    comp = comp_json()
    comp["layers"][2] |= {"source_start": "f:20", "out": "b:3"}
    del comp["layers"][2]["time"]
    put_comp(cut_project, comp)
    before = shown(cut_project)
    ops.roll(Project.load(cut_project), "main", "shot1", "shot2", "b:-1")
    after = shown(cut_project)
    assert max(after["shot1"]) + 1 == min(after["shot2"]) < min(before["shot2"])
    assert {k: after["shot2"][k] for k in before["shot2"]} == before["shot2"]
    found = layers(cut_project)
    assert found["shot1"]["out"] == "b:3" and found["shot2"]["start"] == "b:3"


def test_a_ripple_delete_closes_the_gap_and_leaves_the_music(cut_project):
    ops.ripple_delete(Project.load(cut_project), "main", "shot1")
    found = layers(cut_project)
    assert "shot1" not in found and found["shot2"]["start"] == "b:0" and found["music"]["start"] == "0s"


def test_a_split_makes_two_layers_with_the_same_start_and_source(cut_project):
    ops.split(Project.load(cut_project), "main", "shot1", "b:2")
    found = layers(cut_project)
    assert found["shot1"]["out"] == "b:2"
    # shot1 had no `in`, so the new one takes the unit of the place given, beats.
    assert (found["shot1.2"]["start"], found["shot1.2"]["in"], found["shot1.2"]["out"]) == ("b:0", "b:2", "b:4")
    assert found["shot1.2"]["source_start"] == found["shot1"]["source_start"]


def test_snapping_puts_the_points_on_beats(cut_project):
    comp = comp_json()
    comp["layers"][1]["out"] = "1.6s"  # 0.25 s + 1.6 s = 1.85 s, nearest beat 1.75 s (b:3)
    put_comp(cut_project, comp)
    ops.snap(Project.load(cut_project), "main", "shot1")
    shot1 = layers(cut_project)["shot1"]
    assert (shot1["in"], shot1["out"]) == ("b:0", "b:3")


def test_an_edit_does_not_overwrite_a_change_made_meanwhile(cut_project):
    edit = ops.Edit.open(Project.load(cut_project), "main")
    edit.set_start(edit.layer("shot2"), edit.start(edit.layer("shot2")))
    put_comp(cut_project, comp_json(end="b:13"))  # the person, or another agent, wrote the comp
    with pytest.raises(AssertionError, match="changed while lungecuta was working on it"):
        edit.save()


def test_op_from_the_command_line(cut_project):
    result = CliRunner().invoke(main, ["op", "move", "main", "shot2", "--by", "b:1", "--project", str(cut_project)])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["changes"] == ["shot2 start moved b:4 to b:5"]
    result = CliRunner().invoke(main, ["op", "trim", "main", "shot2", "--out", "b:-1", "--project", str(cut_project)])
    assert result.exit_code == 0, result.output
    assert layers(cut_project)["shot2"]["out"] == "b:3"


def test_placing_media_adds_a_layer_as_long_as_the_media(cut_project):
    ops.place(Project.load(cut_project), "main", "C0001", "b:1")
    found = layers(cut_project)
    assert found["C0001"] == {"id": "C0001", "type": "footage", "media": "C0001", "start": "b:1",
                              "source_start": "f:0", "out": "f:70"}
    # Near the end it stops at the comp's end: b:12 is at frame 187.31, so the comp runs to
    # frame 187; b:9 at 142.86 lands on frame 143, and 45 frames from there reach frame 187.
    ops.place(Project.load(cut_project), "main", "C0001", "b:9")
    assert layers(cut_project)["C0001.2"]["out"] == "f:45"
    from lungecuta.comp import load_comp, resolve
    project = Project.load(cut_project)
    resolve(project, load_comp(project, "main"))
    ops.place(Project.load(cut_project), "main", "track", "0s")
    assert layers(cut_project)["track"]["type"] == "audio"


def test_a_new_comp_is_written_and_listed(cut_project):
    result = CliRunner().invoke(main, ["new-comp", "promo", "--size", "1080x1920", "--rate", "30000/1001",
                                       "--end", "8s", "--music", "track", "--project", str(cut_project)])
    assert result.exit_code == 0, result.output
    settings = json.loads((cut_project / "project.json").read_text())
    assert "comps/promo.json" in settings["comps"]
    comp = json.loads((cut_project / "comps" / "promo.json").read_text())
    # 8 s is 239.76 frames: the comp runs 240 frames, and its music to the end of the last one
    assert comp["beats"] == {"from_layers": ["music"]} and comp["layers"][0]["out"] == "f:240"
    from lungecuta.comp import load_comp, resolve
    project = Project.load(cut_project)
    assert resolve(project, load_comp(project, "promo")).grid is not None
    beats = CliRunner().invoke(main, ["new-comp", "bars", "--size", "64x36", "--rate", "25", "--end", "bar:2",
                                      "--music", "track", "--project", str(cut_project)])
    assert beats.exit_code == 0, beats.output  # an end on the music's own bars and beats
    assert json.loads((cut_project / "comps" / "bars.json").read_text())["layers"][0]["out"] == "f:107"  # 4.25 s
    again = CliRunner().invoke(main, ["new-comp", "promo", "--size", "64x36", "--rate", "25", "--end", "1s",
                                      "--project", str(cut_project)])
    assert again.exit_code != 0


def test_a_comp_is_replaced_or_removed_and_its_file_kept(cut_project):
    run = lambda *args: CliRunner().invoke(main, [*args, "--project", str(cut_project)])
    made = lambda *extra: run("new-comp", "card", "--size", "64x36", "--rate", "25", "--end", "1s", *extra)
    assert made().exit_code == 0
    first = (cut_project / "comps" / "card.json").read_text()
    replaced = made("--end", "2s", "--replace")
    assert replaced.exit_code == 0, replaced.output
    assert json.loads((cut_project / "comps" / "card.json").read_text())["end"] == "2s"
    (kept,) = (cut_project / "cache" / "lungecuta" / "removed").glob("card.*.json")
    assert kept.read_text() == first and kept.relative_to(cut_project).as_posix() in json.loads(replaced.output)["changes"][0]
    assert json.loads((cut_project / "project.json").read_text())["comps"].count("comps/card.json") == 1
    main_comp = json.loads((cut_project / "comps" / "main.json").read_text())
    main_comp["layers"].append({"id": "card", "type": "comp", "comp": "card", "start": "0s", "out": "1s"})
    (cut_project / "comps" / "main.json").write_text(json.dumps(main_comp))
    held = run("rm-comp", "card")
    assert held.exit_code != 0 and "is a precomp of main" in str(held.exception)
    main_comp["layers"].pop()
    (cut_project / "comps" / "main.json").write_text(json.dumps(main_comp))
    removed = run("rm-comp", "card")
    assert removed.exit_code == 0, removed.output
    assert not (cut_project / "comps" / "card.json").exists()
    assert "comps/card.json" not in json.loads((cut_project / "project.json").read_text())["comps"]
    assert len(list((cut_project / "cache" / "lungecuta" / "removed").glob("card.*.json"))) == 2


def test_keys_are_added_replaced_and_deleted_in_layer_time(cut_project):
    project = Project.load(cut_project)
    result = ops.key(project, "main", "shot1", "scale", "b:1", 1.2, "out")
    assert result["changes"] == ["shot1 scale key added at b:1: 1.2, ease out"]
    ops.key(Project.load(cut_project), "main", "shot1", "scale", "b:3", 1.0)
    ops.key(Project.load(cut_project), "main", "shot1", "scale", "b:1", 1.3)
    assert layers(cut_project)["shot1"]["transform"]["scale"] == {"keys": [{"t": "b:1", "v": 1.3}, {"t": "b:3", "v": 1.0}]}
    # a frame on a layer that starts on a beat (2.25 s, between frames) is written in beats
    ops.key(Project.load(cut_project), "main", "shot2", "opacity", "f:100", 0.5)
    written = layers(cut_project)["shot2"]["transform"]["opacity"]["keys"][0]["t"]
    assert written.startswith("b:")
    from lungecuta.comp import load_comp, resolve
    project = Project.load(cut_project)
    shot2 = {c.layer.id: c for c in resolve(project, load_comp(project, "main")).cuts}["shot2"]
    assert shot2.placement.opacity.times[0] == 100 * 1001 * 705600000 // 30000
    ops.unkey(Project.load(cut_project), "main", "shot1", "scale", "b:1")
    result = ops.unkey(Project.load(cut_project), "main", "shot1", "scale", "b:3")
    assert layers(cut_project)["shot1"]["transform"]["scale"] == 1.0
    assert result["changes"] == ["shot1 scale key at b:3 deleted; scale stays 1.0"]
    with pytest.raises(AssertionError, match="before shot2's start"):
        ops.key(Project.load(cut_project), "main", "shot2", "scale", "b:2", 1.1)
    with pytest.raises(AssertionError, match="no scale key"):
        ops.unkey(Project.load(cut_project), "main", "shot1", "scale", "b:2")


def test_enabling_remap_keeps_every_frame(cut_project):
    from lungecuta.comp import load_comp, resolve

    project = Project.load(cut_project)
    before = {c.layer.id: [c.samples(f) for f in range(c.first, c.end)] for c in resolve(project, load_comp(project, "main")).cuts}
    for layer in ("shot1", "shot2"):  # 100 % and half speed
        ops.remap(Project.load(cut_project), "main", layer)
    project = Project.load(cut_project)
    after = {c.layer.id: [c.samples(f) for f in range(c.first, c.end)] for c in resolve(project, load_comp(project, "main")).cuts}
    assert after == before
    shot2 = layers(cut_project)["shot2"]
    assert "source_start" not in shot2 and [k["t"] for k in shot2["time"]["remap"]] == ["0s", "b:4"]
    # now its source time has keys: a freeze from the middle on
    middle = ops.key(Project.load(cut_project), "main", "shot2", "remap", "b:6", "1s")
    assert "remap key added at b:2" in middle["changes"][0]
    ops.key(Project.load(cut_project), "main", "shot2", "remap", "b:8", "1s")
    with pytest.raises(AssertionError, match="only a layer at 100 % or a constant speed"):
        ops.remap(Project.load(cut_project), "main", "shot2")


def test_a_grade_is_replaced_whole_and_checked(cut_project):
    result = ops.set_grade(Project.load(cut_project), "main", "shot1", [{"op": "primary", "contrast": 1.2}])
    assert result["changes"] == ["shot1 grade none to primary (contrast 1.2)"]
    assert layers(cut_project)["shot1"]["grade"] == [{"op": "primary", "contrast": 1.2}]
    with pytest.raises(AssertionError, match="luts/none.cube is missing"):
        ops.set_grade(Project.load(cut_project), "main", "shot1",
                      [{"op": "lut", "path": "luts/none.cube", "space": "ACEScct", "out": "ACEScct"}])
    ops.set_grade(Project.load(cut_project), "main", "shot1", [])
    assert "grade" not in layers(cut_project)["shot1"]


def test_op_key_parses_pairs_and_source_times(cut_project):
    args = ["--project", str(cut_project)]
    runner = CliRunner()
    assert runner.invoke(main, ["op", "key", "main", "shot1", "position", "--at", "b:1", "--value", "0.4,0.6", *args]).exit_code == 0
    assert layers(cut_project)["shot1"]["transform"]["position"] == {"keys": [{"t": "b:1", "v": [0.4, 0.6]}]}
    assert runner.invoke(main, ["op", "remap", "main", "shot1", *args]).exit_code == 0
    done = runner.invoke(main, ["op", "key", "main", "shot1", "remap", "--at", "b:2", "--value", "f:30", "--ease", "in_out", *args])
    assert done.exit_code == 0, done.output
    grade = runner.invoke(main, ["op", "grade", "main", "shot1", "--ops", '[{"op": "cdl", "slope": [1.1, 1, 1]}]', *args])
    assert grade.exit_code == 0, grade.output


def test_audio_gain_takes_keys_and_fades_take_spans(cut_project):
    args = ["--project", str(cut_project)]
    runner = CliRunner()
    assert runner.invoke(main, ["op", "set", "main", "music", "gain", "--value", "-3", *args]).exit_code == 0
    assert layers(cut_project)["music"]["gain"] == -3.0
    assert runner.invoke(main, ["op", "set", "main", "music", "fade_out", "--value", "1s", *args]).exit_code == 0
    assert layers(cut_project)["music"]["fade_out"] == "1s"
    assert runner.invoke(main, ["op", "set", "main", "music", "fade_out", "--value", "none", *args]).exit_code == 0
    assert "fade_out" not in layers(cut_project)["music"]
    keyed = runner.invoke(main, ["op", "key", "main", "music", "gain", "--at", "5s", "--value", "-12", *args])
    assert keyed.exit_code == 0, keyed.output
    assert layers(cut_project)["music"]["gain"] == {"keys": [{"t": "5s", "v": -12.0}]}
    refused = runner.invoke(main, ["op", "key", "main", "shot1", "gain", "--at", "b:1", "--value", "-3", *args])
    assert "gain is a property of audio layers" in str(refused.exception)


def test_a_rotation_key_turns_the_rendered_layer(cut_project):
    from lungecuta.comp import load_comp, resolve
    from lungecuta.compose import frame_at

    project = Project.load(cut_project)
    still = frame_at(project, resolve(project, load_comp(project, "main")), 30)
    ops.key(project, "main", "shot1", "rotation", "b:1", 90.0)
    project = Project.load(cut_project)
    turned = frame_at(project, resolve(project, load_comp(project, "main")), 30)
    assert layers(cut_project)["shot1"]["transform"]["rotation"] == {"keys": [{"t": "b:1", "v": 90.0}]}
    # a 128x72 frame turned a quarter is 72 wide: the comp's left and right edges go black
    assert turned[:, :20].max() < 1e-6 and still[:, :20].max() > 0.01


def test_a_slide_moves_the_layer_and_its_neighbours_cuts(cut_project):
    from lungecuta.comp import load_comp, resolve

    comp = comp_json()
    comp["layers"][2]["source_start"] = "f:10"  # shot2 has room to start earlier in its source
    # shot3 starts a beat before it is seen, so its in point can move earlier
    comp["layers"].append({"id": "shot3", "type": "footage", "media": "C0001", "start": "b:7", "in": "b:1",
                           "out": "b:3", "source_start": "f:0"})
    put_comp(cut_project, comp)
    result = ops.slide(Project.load(cut_project), "main", "shot2", "b:-1")
    after = layers(cut_project)
    assert after["shot2"]["start"] == "b:3"  # its content comes along
    assert after["shot1"]["out"] == "b:3"  # shot1 ends a beat earlier
    assert (after["shot3"]["start"], after["shot3"]["in"]) == ("b:7", "b:0")  # shot3 is seen a beat earlier
    project = Project.load(cut_project)
    cuts = {c.layer.id: c for c in resolve(project, load_comp(project, "main")).cuts}
    assert cuts["shot1"].end == cuts["shot2"].first and cuts["shot2"].end == cuts["shot3"].first
    assert len(result["changes"]) == 3
    with pytest.raises(AssertionError, match="before the first frame"):  # shot3 is at its clip's beginning
        ops.slide(Project.load(cut_project), "main", "shot2", "b:-1")
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"][3]["source_start"] = "f:20"
    put_comp(cut_project, comp)
    was = shown(cut_project)["shot3"]
    ops.slide(Project.load(cut_project), "main", "shot2", "b:-1")
    after = layers(cut_project)
    assert after["shot3"]["start"] == "b:6" and "in" not in after["shot3"]  # its start went with its in point
    now = shown(cut_project)["shot3"]
    assert {k: now[k] for k in was} == was and min(now) < min(was)


def test_a_key_moves_in_time_with_its_value_and_ease(cut_project):
    ops.key(Project.load(cut_project), "main", "shot1", "scale", "b:1", 1.2, "out")
    ops.key(Project.load(cut_project), "main", "shot1", "scale", "b:3", 1.0)
    result = ops.move_key(Project.load(cut_project), "main", "shot1", "scale", "b:1", "b:3+0.5")
    assert result["changes"] == ["shot1 scale key moved b:1 to b:3.5"]  # key times are spans from the start
    keys = layers(cut_project)["shot1"]["transform"]["scale"]["keys"]
    assert keys == [{"t": "b:3", "v": 1.0}, {"t": "b:3.5", "v": 1.2, "ease": "out"}]  # kept in time order
    with pytest.raises(AssertionError, match="a scale key at b:3 already"):
        ops.move_key(Project.load(cut_project), "main", "shot1", "scale", "b:3+0.5", "b:3")
    with pytest.raises(AssertionError, match="no scale key"):
        ops.move_key(Project.load(cut_project), "main", "shot1", "scale", "b:2", "b:1")


def test_a_beat_split_of_a_placed_clip_writes_beats(cut_project):
    # lungecuta op place writes a clip's length in frames; a cut on a beat cannot be a whole number of
    # frames from a beat start, so the new out and in points are written in beats instead
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"] = comp["layers"][:1]
    (cut_project / "comps" / "main.json").write_text(json.dumps(comp))
    ops.place(Project.load(cut_project), "main", "C0001", "b:0")
    assert layers(cut_project)["C0001"]["out"].startswith("f:")
    ops.split(Project.load(cut_project), "main", "C0001", "b:1")
    assert layers(cut_project)["C0001"]["out"] == "b:1" and layers(cut_project)["C0001.2"]["in"] == "b:1"
    ops.trim(Project.load(cut_project), "main", "C0001.2", "out", "b:-1")  # its out, in frames, takes a beat too
    assert layers(cut_project)["C0001.2"]["out"].startswith("b:")



def test_placed_footage_fits_or_fills_the_comp(cut_project):
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["size"] = [36, 64]  # 9:16 from 16:9 footage
    comp["layers"] = comp["layers"][:1]
    (cut_project / "comps" / "main.json").write_text(json.dumps(comp))
    result = ops.place(Project.load(cut_project), "main", "C0001", "b:0")
    assert layers(cut_project)["C0001"]["transform"] == {"scale": 0.28125}  # the 128 x 72 clip, all of it seen
    assert result["changes"][0].endswith("scaled 0.28125 to fit the comp")
    ops.place(Project.load(cut_project), "main", "C0001", "b:4", size="fill")
    assert layers(cut_project)["C0001.2"]["transform"]["scale"] == pytest.approx(64 / 72, abs=1e-6)
    ops.place(Project.load(cut_project), "main", "C0001", "b:8", size="own")
    assert "transform" not in layers(cut_project)["C0001.3"]


def test_a_beat_split_of_a_clip_from_the_comp_s_start_lands_on_its_frame(cut_project):
    # the first beat is at 0.25 s: a clip placed at 0 s (no black first frame) and split on b:4
    # has an out point no beat span from its start can hold, so it is the frame b:4 lands on
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"] = comp["layers"][:1]
    (cut_project / "comps" / "main.json").write_text(json.dumps(comp))
    ops.place(Project.load(cut_project), "main", "C0001", "0s")
    ops.split(Project.load(cut_project), "main", "C0001", "b:4")
    assert layers(cut_project)["C0001"]["out"] == "f:68"  # 2.25 s at 29.97 lands on frame 68
    assert layers(cut_project)["C0001.2"]["in"] == "f:68"


@pytest.mark.parametrize("at", ["f:9", "f:30", "f:67", "1.5s", "0.7s", "1.23457s"])
def test_a_shot_that_starts_on_a_beat_splits_on_any_frame(cut_project, at):
    # b:0 is 0.25 s, between two frames: no whole number of frames spans from it to a frame
    from lungecuta.comp import load_comp, resolve
    from lungecuta.literals import Field, parse_literal, resolve_position
    from lungecuta.ticks import first_frame_at_or_after

    project = Project.load(cut_project)
    before = {c.layer.id: c for c in resolve(project, load_comp(project, "main")).cuts}["shot1"]
    ops.split(project, "main", "shot1", at)
    resolved = resolve(project, load_comp(project, "main"))
    one, two = ({c.layer.id: c for c in resolved.cuts}[name] for name in ("shot1", "shot1.2"))
    frame = first_frame_at_or_after(resolve_position(parse_literal(at, Field.POSITION), rate=resolved.rate, grid=resolved.grid), resolved.rate)
    assert one.end == two.first == frame and (one.first, two.end) == (before.first, before.end)
    assert (one.source_frames[0], two.source_frames[1]) == before.source_frames  # the first and the last each shows
    assert two.source_frames[0] == one.source_frames[1] + 1


def test_a_shot_splits_on_any_frame_of_a_comp_without_beats(cut_project):
    # 0.35 s is between frames and there is no grid to write the cut in: seconds, a step before the frame
    from lungecuta.comp import load_comp, resolve

    comp = comp_json(markers=[])
    del comp["beats"]
    comp["layers"] = [comp["layers"][1] | {"start": "0.35s", "out": "1.5s", "markers": []}]
    put_comp(cut_project, comp | {"end": "3s"})
    project = Project.load(cut_project)
    for frame in range(12, 50):
        ops.split(project, "main", "shot1", f"f:{frame}")
        one, two = resolve(project, load_comp(project, "main")).cuts
        assert one.end == two.first == frame and layers(cut_project)["shot1.2"]["in"].endswith("s")
        put_comp(cut_project, comp | {"end": "3s"})


def fades(project):
    return [(t["type"], t["layers"]) for t in json.loads((project / "comps" / "main.json").read_text()).get("transitions", [])]


@pytest.mark.parametrize("kind, out", [("fade_out", ["shot1"]), ("dip", ["shot1", "shot2"]), ("dissolve", ["shot1", "shot2"])])
def test_what_a_shot_leaves_by_goes_with_the_end_of_it(cut_project, kind, out):
    comp = comp_json()
    comp["layers"][2]["source_start"] = "f:8"
    comp["transitions"] = [{"type": "fade_in", "layers": ["shot1"], "length": "f:6"}, {"type": kind, "layers": out, "length": "f:4"}]
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    was = opacities(cut_project)
    said = ops.split(project, "main", "shot1", "b:2")["changes"]
    assert fades(cut_project) == [("fade_in", ["shot1"]), (kind, ["shot1.2", *out[1:]])]
    assert f"the {kind.replace('_', ' ')} of shot1 is shot1.2's" in said
    assert opacities(cut_project) == was


def opacities(project):
    """How clear the footage is on every comp frame, topmost first."""
    from lungecuta.comp import load_comp, resolve

    cuts = resolve(Project.load(project), load_comp(Project.load(project), "main")).cuts
    return {frame: [cut.opacity_at(frame) for cut in reversed(cuts) if cut.first <= frame < cut.end]
            for frame in range(max(cut.end for cut in cuts))}


@pytest.mark.parametrize("kind, layers_of, at", [
    ("dip", ["shot1", "shot2"], "f:62"), ("fade_out", ["shot1"], "f:62"), ("fade_in", ["shot1"], "f:12")])
def test_a_cut_through_a_transition_is_refused(cut_project, kind, layers_of, at):
    put_comp(cut_project, comp_json(transitions=[{"type": kind, "layers": layers_of, "length": "f:20"}]))
    before = (cut_project / "comps" / "main.json").read_bytes()
    with pytest.raises(AssertionError, match="inside a transition of shot1 .*neither part would then have whole"):
        ops.split(Project.load(cut_project), "main", "shot1", at)
    assert (cut_project / "comps" / "main.json").read_bytes() == before


def test_a_copy_fades_as_its_layer_does(cut_project):
    put_comp(cut_project, comp_json(transitions=[
        {"type": "fade_out", "layers": ["shot1"], "length": "f:6"}, {"type": "fade_in", "layers": ["shot2"], "length": "f:6"}]))
    ops.duplicate(Project.load(cut_project), "main", "shot1")
    assert fades(cut_project) == [("fade_out", ["shot1"]), ("fade_in", ["shot2"]), ("fade_out", ["shot1.2"])]


@pytest.mark.parametrize("source", ["f:2", "0.05s", "0.06s", "0.11s"])
def test_a_moment_is_put_on_the_first_frame_of_a_shot_that_starts_between_two(cut_project, source):
    # b:0 is 0.25 s, between frames 7 and 8: the shot's first frame is 8, a little into its source
    from lungecuta.comp import load_comp, resolve

    comp = comp_json()
    comp["layers"][1]["source_start"] = source
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    ops.hit(project, "main", "shot1", "f:0", "f:8")
    assert resolve(project, load_comp(project, "main")).cuts[0].source_frame(8) == 0


MOSH = {"type": "datamosh", "at": ["b:4"], "length": "f:4", "motion": 1.0, "block": 0.25, "search": 0.25, "ease": 1.0}
GRAIN = {"type": "grain", "amount": 0.02, "size": 0.001, "edges": 0.3, "seed": 1}


@pytest.mark.parametrize("effect, message", [
    (MOSH | {"at": ["f:0"]}, "needs a frame before it"),
    (MOSH | {"at": ["b:11"], "length": "b:4"}, "inside the comp's 188 frames"),
    (MOSH | {"at": ["b:4", "f:69"]}, "two datamoshes overlap"),
    (GRAIN | {"from": "b:6", "to": "b:2"}, "covers no frame"),
])
def test_an_effect_no_frame_can_be_made_with_is_refused(cut_project, effect, message):
    with pytest.raises(AssertionError, match=message):
        ops.effect(Project.load(cut_project), "main", effect)
    assert "effects" not in json.loads((cut_project / "comps" / "main.json").read_text())
    put_comp(cut_project, comp_json(effects=[effect]))  # and one written by hand is found
    checked = CliRunner().invoke(main, ["validate", "--project", str(cut_project)])
    assert checked.exit_code != 0 and message in str(checked.exception)


def test_a_split_part_slips_back_past_its_layer_s_time_zero(cut_project):
    # shot2's second part shows source from its in point on; its source start, at layer time 0,
    # may go before the clip's first frame as long as every frame it shows exists
    ops.split(Project.load(cut_project), "main", "shot1", "b:2")
    ops.slip(Project.load(cut_project), "main", "shot1.2", "f:-20")
    assert layers(cut_project)["shot1.2"]["source_start"] == "f:-18"  # it started at f:2
    from lungecuta.comp import load_comp, resolve
    project = Project.load(cut_project)
    part = {c.layer.id: c for c in resolve(project, load_comp(project, "main")).cuts}["shot1.2"]
    assert part.source_frames[0] >= 0
    with pytest.raises(AssertionError, match="before the first frame"):
        ops.slip(Project.load(cut_project), "main", "shot1.2", "f:-40")


def test_a_shot_is_placed_from_a_source_in_point_for_a_length(cut_project):
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"] = comp["layers"][:1]
    (cut_project / "comps" / "main.json").write_text(json.dumps(comp))
    result = ops.place(Project.load(cut_project), "main", "C0001", "b:0", length="b:2", source="f:10")
    shot = layers(cut_project)["C0001"]
    assert (shot["start"], shot["out"], shot["source_start"]) == ("b:0", "b:2", "f:10")
    assert result["changes"] == ["C0001 placed at b:0 as C0001, b:2 long, from f:10"]
    # without a length it runs to the media's end from the in point: 70 frames less 10
    ops.place(Project.load(cut_project), "main", "C0001", "b:2", source="1s")
    assert layers(cut_project)["C0001.2"]["out"] == f"f:{70 - 30}"
    # the track (10 s) from 2.5 s for four beats
    ops.place(Project.load(cut_project), "main", "track", "b:0", length="b:4", source="2.5s")
    assert layers(cut_project)["track"]["source_start"] == "2.5s"  # the grid layer is called music
    with pytest.raises(AssertionError, match="needs source frame"):
        ops.place(Project.load(cut_project), "main", "C0001", "b:4", length="b:4", source="f:60")
    with pytest.raises(AssertionError, match="cannot start at f:70"):
        ops.place(Project.load(cut_project), "main", "C0001", "b:4", source="f:70")
    with pytest.raises(AssertionError, match="in seconds, not f:3"):
        ops.place(Project.load(cut_project), "main", "track", "b:4", source="f:3")


def test_a_graphic_goes_on_top_for_its_length(cut_project):
    from clips import TITLE

    (cut_project / "graphics" / "title.html").write_text(TITLE)
    result = ops.graphic(Project.load(cut_project), "main", "graphics/title.html", "b:1", "b:2", {"colour": "#ff0000"})
    assert result["changes"] == ["graphics/title.html placed at b:1 as title, b:2 long, with colour"]
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    assert comp["layers"][-1] == {"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display",
                                  "start": "b:1", "out": "b:2", "params": {"colour": "#ff0000"}}
    ops.graphic(Project.load(cut_project), "main", "graphics/title.html", "b:4", "1s")
    assert layers(cut_project)["title.2"]["out"] == "1s"
    # footage placed afterwards still goes under the graphics
    ops.place(Project.load(cut_project), "main", "C0001", "b:8", length="b:1")
    order = [layer["id"] for layer in json.loads((cut_project / "comps" / "main.json").read_text())["layers"]]
    assert order[-3:] == ["C0001", "title", "title.2"]
    with pytest.raises(AssertionError, match="graphics/none.html is not in the project"):
        ops.graphic(Project.load(cut_project), "main", "graphics/none.html", "b:1", "b:1")


def test_a_layer_placed_up_to_a_beat_from_before_the_grid_ends_on_its_frame(cut_project):
    from clips import TITLE

    # the first beat is at 0.25 s: no beat span from 0 s exists, so up to b:4 is the frame it lands on
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    comp["layers"] = comp["layers"][:1]
    (cut_project / "comps" / "main.json").write_text(json.dumps(comp))
    ops.place(Project.load(cut_project), "main", "C0001", "0s", to="b:4")
    assert layers(cut_project)["C0001"]["out"] == "f:68"
    ops.place(Project.load(cut_project), "main", "C0001", "b:4", to="b:6")
    assert layers(cut_project)["C0001.2"]["out"] == "b:2"
    (cut_project / "graphics" / "title.html").write_text(TITLE)
    ops.graphic(Project.load(cut_project), "main", "graphics/title.html", "0s", to="b:2")
    assert layers(cut_project)["title"]["out"].startswith("f:")
    with pytest.raises(AssertionError, match="not both"):
        ops.place(Project.load(cut_project), "main", "C0001", "b:6", length="b:1", to="b:8")


def test_a_cut_places_its_shots_in_one_edit_or_none_of_them(cut_project):
    from lungecuta.journal import entries

    shots = [{"media": "C0001", "at": "b:8", "for": "b:1", "source": "f:10"},
             {"media": "C0001", "at": "b:9", "to": "b:11", "source": "f:20", "size": "own"}]
    result = CliRunner().invoke(main, ["op", "cut", "main", "--shots", json.dumps(shots), "--project", str(cut_project)],
                                catch_exceptions=False)
    printed = json.loads(result.output)
    assert printed["changes"] == ["C0001 placed at b:8 as C0001, b:1 long, from f:10",
                                  "C0001 placed at b:9 as C0001.2, b:2 long, from f:20"]
    placed = layers(cut_project)
    assert placed["C0001.2"]["start"] == "b:9" and "transform" not in placed["C0001.2"]
    before = (cut_project / "comps" / "main.json").read_text()
    bad = shots[:1] + [{"media": "C0001", "at": "b:9", "for": "b:1", "source": "f:900"}]  # past the clip's end
    with pytest.raises(AssertionError, match="cannot start at f:900"):
        ops.cut(Project.load(cut_project), "main", bad)
    assert (cut_project / "comps" / "main.json").read_text() == before  # the first shot was not written either
    with pytest.raises(AssertionError, match="a shot has media and at"):
        ops.cut(Project.load(cut_project), "main", [{"media": "C0001", "start": "b:1"}])
