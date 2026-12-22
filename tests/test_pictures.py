"""What a viewer sees of a comp's layers (src/lungecuta/pictures.py): one rule for where a shot
ends and the next begins, asked by audio-check, sounds on cuts, lint and review alike."""
import json

import pytest

from lungecuta.pictures import copies, cuts, picture, shots, unseen
from stage import comp_of, resolved_of, run, write_comp


def laid(project, *layers, **changes):
    """The stage's comp with `changes` to its layer `two` and `layers` over all of them."""
    comp = comp_of(project)
    next(one for one in comp["layers"] if one["id"] == "two").update(changes)
    comp["layers"] += layers
    write_comp(project, comp)
    return resolved_of(project)


def clip(name, start, length, source, media="C0002", **more):
    return {"id": name, "type": "footage", "media": media, "start": start, "out": length, "source_start": source} | more


def seen(project):
    """Where each of the three says a viewer sees a cut: the module, audio-check, and sounds on cuts."""
    here = [shot.first for shot in cuts(resolved_of(project))]
    assert [row["frame"] for row in run(project, "audio-check", "main")["cuts"]] == here
    before = comp_of(project)
    placed = {one["id"] for one in before["layers"]}
    run(project, "op", "sfx", "main", "boom", "tick", "--on", "cuts")
    assert [one["start"] for one in comp_of(project)["layers"] if one["id"] not in placed] == [f"f:{first}" for first in here]
    write_comp(project, before)
    return here


def test_a_shot_split_in_two_is_one_and_keeps_its_first_name(stage):
    """`two` goes on from the frame `one` leaves: nobody sees a cut there."""
    resolved = resolved_of(stage)
    assert [(shot.first, shot.layers, shot.last) for shot in shots(resolved) if shot.layers] == [
        (8, ("one",), ("two",)), (188, ("three",), ("three",))]
    assert seen(stage) == [8, 188]
    assert [row["layer"] for row in run(stage, "audio-check", "main")["cuts"]] == ["one", "three"]


def test_a_cutaway_is_two_cuts(stage):
    laid(stage, clip("away", "b:7", "b:2", "f:20", "C0003"), source_start="f:200")
    assert seen(stage) == [8, 68, 113, 143, 188]  # to it, and back to the shot under it


@pytest.mark.parametrize("over", [
    {"transform": {"opacity": 0.0}, "sound": {}}, {"transform": {"opacity": 0.4}}, {"transform": {"scale": 0.3}},
    {"masks": [{"shape": "subject"}]}, {"blend": "add"}], ids=["only heard", "an echo", "an inset", "a cut-out", "light"])
def test_a_layer_that_is_no_picture_of_its_own_makes_no_cut(stage, over):
    laid(stage, clip("over", "b:6", "b:3", "f:150", **over), source_start="f:200")
    assert seen(stage) == [8, 68, 188]


def test_a_cut_in_a_dissolve_is_in_its_middle(stage):
    laid(stage, source_start="f:200")
    run(stage, "op", "transition", "main", "dissolve", "one", "two", "--length", "0.5s")
    assert seen(stage) == [8, 68, 188]


def test_a_shot_inside_a_precomp_is_named_by_both(stage):
    comp = comp_of(stage)
    (stage / "comps" / "inner.json").write_text(json.dumps({"size": comp["size"], "rate": comp["rate"], "id": "inner", "end": "f:120", "layers": [
        clip("a", "f:0", "f:50", "f:0"), clip("b", "f:50", "f:70", "f:20", "C0003")]}))
    listed = json.loads((stage / "project.json").read_text())
    (stage / "project.json").write_text(json.dumps(listed | {"comps": [*listed["comps"], "comps/inner.json"]}))
    comp["layers"][2] = {"id": "two", "type": "comp", "comp": "inner", "start": "f:68", "out": "f:120"}
    write_comp(stage, comp)
    assert [shot.layers for shot in shots(resolved_of(stage)) if shot.layers] == [("one",), ("two/a",), ("two/b",), ("three",)]
    assert seen(stage) == [8, 68, 118, 188]


def test_the_layers_of_one_picture_are_told_from_the_rest(stage):
    resolved = laid(stage, clip("echo", "b:6", "b:3", "f:117", transform={"opacity": 0.4}),
                    clip("heard", "b:6", "b:3", "f:117", transform={"opacity": 0.0}), clip("other", "b:6", "b:3", "f:0", "C0003", transform={"scale": 0.3}))
    parts = {cut.layer.id: cut for cut in resolved.cuts}
    assert [name for name, part in parts.items() if unseen(part)] == ["heard"]
    assert copies(resolved, "two", 110) == ["echo"] and copies(resolved, "other", 110) == []
    assert picture(resolved, 110) == ("two",)


# ---- lint, the same source shown twice ------------------------------------------------------------------

def repeats(project):
    return [one["layers"] for one in run(project, "lint", "main")["warnings"] if one["rule"] == "repeated_source"]


def test_one_picture_of_several_layers_repeats_nothing(stage):
    laid(stage, clip("echo", "b:6", "b:3", "f:110", transform={"opacity": 0.4}), clip("heard", "b:2", "b:3", "f:90", transform={"opacity": 0.0}),
         clip("cut-out", "b:4", "b:3", "f:90", masks=[{"shape": "subject"}]))
    assert repeats(stage) == []


def test_a_cut_in_over_its_own_clip_repeats_what_is_shown_again(stage):
    laid(stage, clip("again", "b:14", "b:2", "f:100"))  # over the last shot, seconds after `two` showed it
    assert repeats(stage) == [["two", "again"]]


def test_a_slow_shot_split_in_two_repeats_nothing(stage):
    """A frame a slow shot holds over the split is on both sides of it, and is still one picture."""
    laid(stage, time={"speed": 0.3}, source_start="f:200")
    run(stage, "op", "split", "main", "two", "--at", "f:117")
    assert len({one["id"] for one in comp_of(stage)["layers"]}) == 5 and repeats(stage) == []
