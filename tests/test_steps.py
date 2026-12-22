"""Operations as an agent uses them: several styles on a layer, a moment put on a beat,
picture effects, and many operations as one edit (06-editing.md, Edit operations)."""
import json

import pytest
from click.testing import CliRunner

from clips import TITLE, comp_json, put_comp
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.media import Project
from lungecuta.ticks import ticks_per_frame

PUSH = {"id": "push", "name": "Push", "anchor": "cut", "tracks": {"scale": [
    {"at": "f:0", "v": 1.2}, {"at": "f:8", "v": 1.0, "ease": "out"}]}}
DIP = {"id": "dip", "name": "a dip", "tracks": {"speed": [
    {"at": "b:-1", "v": 1.0}, {"at": "b:0", "v": 0.5}, {"at": "b:1", "v": 1.0}]}}


def run(project, *args, fails=False):
    result = CliRunner().invoke(main, [*args, "--project", str(project)])
    assert (result.exit_code != 0) == fails, result.output
    return str(result.exception) if fails else json.loads(result.output)


def layer(project, layer_id):
    comp = json.loads((project / "comps" / "main.json").read_text())
    return next(one for one in comp["layers"] if one["id"] == layer_id)


def resolved(project):
    opened = Project.load(project)
    return resolve(opened, load_comp(opened, "main"))


@pytest.fixture
def styled(cut_project):
    for style in (PUSH, DIP):
        (cut_project / "styles" / f"{style['id']}.json").write_text(json.dumps(style))
    return cut_project


# ---- styles on a layer ---------------------------------------------------------------------

def test_styles_add_up_and_come_off_one_by_one(styled):
    run(styled, "op", "style", "main", "shot1", "dip", "--at", "b:2")
    run(styled, "op", "style", "main", "shot1", "push", "--at", "b:0")
    run(styled, "op", "style", "main", "shot1", "push", "--at", "b:2")
    assert layer(styled, "shot1")["time"] == {"style": "dip", "at": "b:2"}
    assert layer(styled, "shot1")["styles"] == [{"style": "push", "at": "b:0"}, {"style": "push", "at": "b:2"}]
    again = run(styled, "op", "style", "main", "shot1", "push", "--at", "b:2")
    assert "replaced" in again["changes"][0] and len(layer(styled, "shot1")["styles"]) == 2
    run(styled, "op", "unstyle", "main", "shot1", "push", "--at", "b:2")
    assert layer(styled, "shot1")["styles"] == [{"style": "push", "at": "b:0"}] and "time" in layer(styled, "shot1")
    assert "has no such style (its styles, from its start: dip at b:2, push at b:0)" in run(
        styled, "op", "unstyle", "main", "shot1", "push", "--at", "b:3", fails=True)
    run(styled, "op", "unstyle", "main", "shot1")
    assert not {"time", "styles"} & set(layer(styled, "shot1"))


@pytest.mark.parametrize("again", ["b:1", "f:23"])
def test_a_style_for_a_cut_is_the_same_place_by_its_frame(styled, again):
    # b:1 is 0.75 s, which a cut lands on frame 23 with: two ways to write one place
    run(styled, "op", "style", "main", "shot1", "push", "--at", "b:1")
    assert "replaced" in run(styled, "op", "style", "main", "shot1", "push", "--at", again)["changes"][0]
    assert len(layer(styled, "shot1")["styles"]) == 1
    run(styled, "op", "unstyle", "main", "shot1", "push", "--at", "f:23" if again == "b:1" else "b:1")
    assert "styles" not in layer(styled, "shot1")


def test_a_style_in_a_layers_time_that_changes_no_speed_is_replaced_there(styled):
    """Before a layer had `styles`, its one style was its `time`, whatever its tracks."""
    comp = comp_json()
    comp["layers"][1]["time"] = {"style": "push", "at": "b:2"}
    put_comp(styled, comp)
    scale = lambda: resolved(styled).cuts[0].placement.at(38 * ticks_per_frame(resolved(styled).rate))[1][0]
    assert scale() == pytest.approx(1.2)  # b:2 is 1.25 s, frame 38
    run(styled, "op", "style", "main", "shot1", "push", "--at", "b:2")
    assert scale() == pytest.approx(1.2) and "time" not in layer(styled, "shot1")
    assert layer(styled, "shot1")["styles"] == [{"style": "push", "at": "b:2"}]


def test_a_techniques_style_with_other_values_takes_the_place_of_the_first(styled):
    run(styled, "op", "technique", "main", "flash", "--at", "b:2", "--layer", "shot1", "--params", '{"stops": 2}')
    first = layer(styled, "shot1")["styles"]
    done = run(styled, "op", "technique", "main", "flash", "--at", "b:2", "--layer", "shot1", "--params", '{"stops": 1}')
    (second,) = layer(styled, "shot1")["styles"]
    assert second["at"] == first[0]["at"] and second["style"] != first[0]["style"]
    assert f"style {second['style']} put in place of {first[0]['style']} at" in " ".join(done["changes"])
    run(styled, "op", "technique", "main", "flash", "--at", "b:3", "--layer", "shot1", "--params", '{"stops": 2}')
    assert len(layer(styled, "shot1")["styles"]) == 2  # another place is another flash


def test_a_style_for_a_cut_lands_on_the_cuts_own_frame(styled):
    """The layer starts at b:0, between frames 7 and 8: its first frame is 8, and so is the
    style's first key, however the position was given."""
    for at, written in (("b:0", "b:0"), ("bar:0", "b:0"), ("0.25s", "0s"), ("f:8", None)):
        run(styled, "op", "style", "main", "shot1", "push", "--at", at)
        (instance,) = layer(styled, "shot1")["styles"]
        assert written is None or instance["at"] == written
        cut = resolved(styled).cuts[0]
        frame = 23543520
        assert cut.first == 8
        assert cut.placement.at(8 * frame)[1] == pytest.approx((1.2, 1.2))
        assert cut.placement.at(16 * frame)[1] == pytest.approx((1.0, 1.0))
        run(styled, "op", "unstyle", "main", "shot1")


def test_a_style_goes_on_graphics_but_a_speed_does_not(styled):
    (styled / "graphics" / "title.html").write_text(TITLE)
    run(styled, "op", "graphic", "main", "graphics/title.html", "--at", "b:4", "--for", "b:4")
    run(styled, "op", "style", "main", "title", "push", "--at", "b:5")
    assert layer(styled, "title")["styles"] == [{"style": "push", "at": "b:1"}]
    assert "changes the speed, which only footage has" in run(
        styled, "op", "style", "main", "title", "dip", "--at", "b:5", fails=True)
    assert "takes no style" in run(styled, "op", "style", "main", "music", "push", "--at", "b:5", fails=True)


# ---- properties ----------------------------------------------------------------------------

def test_set_reaches_every_new_property_and_takes_it_off(styled):
    for prop, value in (("retime", "blend"), ("step", "3"), ("blend", "add"), ("edges", "mirror"), ("shutter", "180"),
                        ("footage_blur", "true"), ("samples", "4")):
        run(styled, "op", "set", "main", "shot1", prop, "--value", value)
    one = layer(styled, "shot1")
    assert (one["retime"], one["step"], one["blend"], one["transform"]) == ("blend", 3, "add", {"edges": "mirror"})
    assert one["motion_blur"] == {"shutter_deg": 180.0, "footage": True, "samples": 4}
    run(styled, "op", "set", "main", "shot1", "footage_blur", "--value", "none")
    assert layer(styled, "shot1")["motion_blur"] == {"shutter_deg": 180.0}  # its samples went with it
    for prop in ("retime", "step", "blend", "edges", "shutter"):
        run(styled, "op", "set", "main", "shot1", prop, "--value", "none")
    assert layer(styled, "shot1") == comp_json()["layers"][1]  # as it was before
    assert "has no shutter for its footage_blur" in run(
        styled, "op", "set", "main", "shot1", "footage_blur", "--value", "true", fails=True)
    assert "is a property of footage layers" in run(styled, "op", "set", "main", "music", "step", "--value", "2", fails=True)


# ---- a moment on a beat --------------------------------------------------------------------

def test_hit_puts_a_source_moment_on_a_beat(styled):
    done = run(styled, "op", "hit", "main", "shot1", "--moment", "f:20", "--at", "b:1")
    cut = resolved(styled).cuts[0]
    assert cut.source_frame(23) == 20 and "source frame f:20 at b:1, comp frame f:23" in done["changes"][-1]
    assert (cut.first, cut.end) == (8, 68)
    # a style's slow motion before the beat is counted, and seconds that hold no frame become frames
    run(styled, "op", "style", "main", "shot1", "dip", "--at", "b:1")
    comp = json.loads((styled / "comps" / "main.json").read_text())
    comp["layers"][1]["source_start"] = "0.11s"
    put_comp(styled, comp)
    run(styled, "op", "hit", "main", "shot1", "--moment", "1s", "--at", "b:1+0.5")
    cut = resolved(styled).cuts[0]
    assert cut.source_frame(30) == 29 and layer(styled, "shot1")["source_start"].startswith("f:")  # frame 29 holds 1 s


def test_hit_refuses_what_the_layer_cannot_show(styled):
    assert "on screen from 8 to 67" in run(styled, "op", "hit", "main", "shot1", "--moment", "f:20", "--at", "b:9", fails=True)
    before = (styled / "comps" / "main.json").read_text()
    assert "starts before the first frame of C0001" in run(
        styled, "op", "hit", "main", "shot1", "--moment", "f:2", "--at", "b:3", fails=True)
    assert (styled / "comps" / "main.json").read_text() == before
    run(styled, "op", "remap", "main", "shot1")
    assert "time remapped" in run(styled, "op", "hit", "main", "shot1", "--moment", "f:20", "--at", "b:1", fails=True)


# ---- picture effects -----------------------------------------------------------------------

def test_effects_are_added_replaced_in_place_and_taken_off(styled):
    grain = {"type": "grain", "amount": 0.02, "size": 0.001, "edges": 0.3, "seed": 1}
    vignette = {"type": "vignette", "amount": 0.3, "inner": 0.5, "power": 2.0}
    mosh = {"type": "datamosh", "at": ["b:4"], "length": "f:4", "motion": 1.0, "block": 0.25, "search": 0.25, "ease": 1.0}
    effects = lambda: [e["type"] for e in json.loads((styled / "comps" / "main.json").read_text()).get("effects", [])]
    for effect in (grain, vignette, mosh, grain | {"from": "b:4", "to": "b:8"}):
        run(styled, "op", "effect", "main", "--effect", json.dumps(effect))
    assert effects() == ["datamosh", "grain", "vignette", "grain"]
    run(styled, "op", "effect", "main", "--effect", json.dumps(grain | {"amount": 0.05}))
    assert effects() == ["datamosh", "grain", "vignette", "grain"]
    assert json.loads((styled / "comps" / "main.json").read_text())["effects"][1]["amount"] == 0.05
    run(styled, "op", "uneffect", "main", "grain", "--from", "b:4")
    assert effects() == ["datamosh", "grain", "vignette"]
    assert "has no halation (its effects: datamosh at b:4; grain; vignette)" in run(
        styled, "op", "uneffect", "main", "halation", fails=True)
    for kind in ("datamosh", "grain", "vignette"):
        run(styled, "op", "uneffect", "main", kind)
    assert "effects" not in json.loads((styled / "comps" / "main.json").read_text())


# ---- many operations, one edit -------------------------------------------------------------

STEPS = [
    {"op": "split", "layer": "shot1", "at": "b:2", "as": "second"},
    {"op": "style", "layer": "$second", "style": "push", "at": "b:2"},
    {"op": "key", "layer": "$second", "prop": "position", "at": "b:3", "value": [0.4, 0.6], "ease": "out"},
    {"op": "set", "layer": "$second", "prop": "shutter", "value": 180},
    {"op": "set", "layer": "$second", "prop": "footage_blur", "value": True},
    {"op": "grade", "layer": "shot1", "ops": [{"op": "primary", "saturation": 0.5}]},
    {"op": "masks", "layer": "$second", "masks": [{"shape": "ellipse", "size": [0.6, 0.8]}]},
    {"op": "transition", "kind": "dip", "layers": ["shot1", "$second"], "length": "f:4"},
]


def test_a_batch_is_one_edit_of_many_operations(styled):
    done = run(styled, "op", "batch", "main", "--ops", json.dumps(STEPS))
    assert done["names"] == {"second": "shot1.2"} and done["added"] == ["shot1.2"]
    assert len(done["changes"]) >= len(STEPS)
    second = layer(styled, "shot1.2")
    assert second["styles"] == [{"style": "push", "at": "b:2"}] and second["motion_blur"]["footage"] is True
    assert second["transform"]["position"] == {"keys": [{"t": "b:3", "v": [0.4, 0.6], "ease": "out"}]}
    assert second["masks"] and "grade" in layer(styled, "shot1") and "styles" not in layer(styled, "shot1")
    assert json.loads((styled / "comps" / "main.json").read_text())["transitions"][0]["layers"] == ["shot1", "shot1.2"]


def test_a_batch_gives_what_its_operations_give_one_at_a_time(styled):
    before = (styled / "comps" / "main.json").read_text()
    run(styled, "op", "batch", "main", "--ops", json.dumps(STEPS))
    together = (styled / "comps" / "main.json").read_text()
    (styled / "comps" / "main.json").write_text(before)
    run(styled, "op", "split", "main", "shot1", "--at", "b:2")
    run(styled, "op", "style", "main", "shot1.2", "push", "--at", "b:2")
    run(styled, "op", "key", "main", "shot1.2", "position", "--at", "b:3", "--value", "0.4,0.6", "--ease", "out")
    run(styled, "op", "set", "main", "shot1.2", "shutter", "--value", "180")
    run(styled, "op", "set", "main", "shot1.2", "footage_blur", "--value", "true")
    run(styled, "op", "grade", "main", "shot1", "--ops", '[{"op": "primary", "saturation": 0.5}]')
    run(styled, "op", "masks", "main", "shot1.2", "--masks", '[{"shape": "ellipse", "size": [0.6, 0.8]}]')
    run(styled, "op", "transition", "main", "dip", "shot1", "shot1.2", "--length", "f:4")
    assert (styled / "comps" / "main.json").read_text() == together


@pytest.mark.parametrize("bad, said", [
    ({"op": "style", "layer": "shot1", "style": "nothing", "at": "b:0"}, "step 2 of 2, style"),
    ({"op": "vanish"}, "a step names its op"),
    ({"op": "trim", "layer": "shot1", "outt": "f:1"}, "op trim has no parameter outt (it has comp, layer, in, out)"),
    ({"op": "set", "layer": "shot1", "prop": "colour", "value": 1}, "step 2 of 2, set"),
    ({"op": "trim", "layer": "$other", "out": "f:-1"}, "no earlier step is named 'other'"),
    ({"op": "trim", "layer": "shot1", "out": "f:-1", "as": "cut"}, "adds no layer to name 'cut'"),
    ({"op": "trim", "layer": "shot1", "out": "f:-1", "comp": "other"}, "every step is on the batch's own comp"),
])
def test_a_step_that_fails_leaves_the_comp_as_it_was(styled, bad, said):
    before = (styled / "comps" / "main.json").read_bytes()
    message = run(styled, "op", "batch", "main", "--ops", json.dumps([STEPS[0], bad]), fails=True)
    assert said in message
    assert (styled / "comps" / "main.json").read_bytes() == before


CAPTIONS = {"op": "captions", "lines": [{"at": "b:1", "to": "b:2", "text": "$5 a cup"}], "css": ".line{color:#fff}"}


@pytest.mark.parametrize("last, said", [
    ({"op": "trim", "layer": "nope", "out": "f:-1"}, "step 3 of 3, trim"),
    ({"op": "trim", "layer": "shot1", "out": "b:4"}, "what the steps leave cannot be shown: layer shot1 needs source frame"),
])
def test_a_batch_that_fails_leaves_no_file_behind(styled, last, said):
    """A step may write a page or a style; it goes with the edit it was for."""
    kept = lambda: {path: path.read_bytes() for path in styled.rglob("*") if path.is_file() and "cache" not in path.parts}
    before = kept()
    punch = {"op": "technique", "name": "zoom-punch", "layer": "shot1", "at": "b:2"}
    message = run(styled, "op", "batch", "main", "--ops", json.dumps([punch, CAPTIONS, last]), fails=True)
    assert said in message and message.endswith("comp main is as it was")
    assert kept() == before
    run(styled, "op", "batch", "main", "--ops", json.dumps([punch, CAPTIONS]))
    assert {path.relative_to(styled).as_posix() for path in kept().keys() - before.keys()} == {
        "graphics/captions.html", "styles/punch.json"}


def test_a_dollar_in_a_text_is_a_dollar(styled):
    (styled / "graphics" / "title.html").write_text(TITLE)
    title = {"op": "graphic", "page": "graphics/title.html", "at": "b:4", "for": "b:4", "params": {"colour": "red", "text": "$100 off"}}
    run(styled, "op", "batch", "main", "--ops", json.dumps([title, CAPTIONS]))
    assert layer(styled, "title")["params"]["text"] == "$100 off"
    assert layer(styled, "captions")["params"]["lines"][0]["text"] == "$5 a cup"


def test_the_log_names_a_batch_that_failed(styled):
    run(styled, "op", "batch", "main", "--ops", json.dumps([STEPS[0], {"op": "trim", "layer": "nope", "out": "f:-1"}]), fails=True)
    logged = [json.loads(line) for line in (styled / "cache" / "lungecuta" / "commands.jsonl").read_text().splitlines()]
    assert [(entry["command"], entry["ok"]) for entry in logged] == [("op batch", False)]


def test_a_batch_notices_a_file_changed_while_it_ran(styled, monkeypatch):
    from lungecuta import ops

    split = ops.split

    def meanwhile(*args, **kwargs):
        done = split(*args, **kwargs)
        path = styled / "comps" / "main.json"
        path.write_text(path.read_text() + "\n")  # the editor saved
        return done

    monkeypatch.setattr(ops, "split", meanwhile)
    assert "changed" in run(styled, "op", "batch", "main", "--ops", json.dumps(STEPS), fails=True)
    assert "shot1.2" not in (styled / "comps" / "main.json").read_text()


def test_a_batch_in_a_batch_is_still_one_edit(styled):
    inner = {"op": "batch", "ops": [{"op": "trim", "layer": "shot1", "out": "f:-1"}]}
    done = run(styled, "op", "batch", "main", "--ops", json.dumps([STEPS[0], inner]))
    assert [change.split()[0] for change in done["changes"]][-1] == "shot1" and "shot1.2" in done["added"]


def test_the_log_names_the_batch_and_not_its_last_step(styled):
    run(styled, "op", "batch", "main", "--ops", json.dumps(STEPS))
    logged = [json.loads(line) for line in (styled / "cache" / "lungecuta" / "commands.jsonl").read_text().splitlines()]
    assert [entry["command"] for entry in logged] == ["op batch"]


# ---- layers as wholes ----------------------------------------------------------------------

def order(project):
    return [one["id"] for one in json.loads((project / "comps" / "main.json").read_text())["layers"]]


def test_a_layer_is_copied_and_moved_in_the_stack(styled):
    comp = comp_json()
    comp["layers"][1] |= {"grade": [{"op": "primary", "offset": -0.3}]}
    put_comp(styled, comp)
    done = run(styled, "op", "duplicate", "main", "shot1", "--above", "shot2")
    assert done["added"] == ["shot1.2"] and order(styled) == ["music", "shot1", "shot2", "shot1.2"]
    copy, original = layer(styled, "shot1.2"), layer(styled, "shot1")
    assert copy == original | {"id": "shot1.2"}
    run(styled, "op", "stack", "main", "shot1.2", "--below", "shot1")
    assert order(styled) == ["music", "shot1.2", "shot1", "shot2"]
    assert "give one of the two" in run(styled, "op", "stack", "main", "shot1", fails=True)


def test_a_part_is_set_apart_only_where_it_has_to_be_cut(styled):
    whole = run(styled, "op", "isolate", "main", "shot1", "--from", "b:0", "--to", "b:4")
    assert whole["layer"] == "shot1" and order(styled) == ["music", "shot1", "shot2"]
    tail = run(styled, "op", "isolate", "main", "shot1", "--from", "b:3", "--to", "b:4")
    assert tail["layer"] == "shot1.2" and order(styled) == ["music", "shot1", "shot1.2", "shot2"]
    middle = run(styled, "op", "isolate", "main", "shot1", "--from", "b:1", "--to", "b:2")
    assert middle["layer"] == "shot1.3" and order(styled) == ["music", "shot1", "shot1.3", "shot1.4", "shot1.2", "shot2"]
    spans = {cut.layer.id: (cut.first, cut.end) for cut in resolved(styled).cuts}
    assert spans["shot1.3"] == (23, 38) and spans["shot1"] == (8, 23) and spans["shot1.4"] == (38, 53)
    assert "is on screen from 8 to 22" in run(styled, "op", "isolate", "main", "shot1", "--from", "b:0", "--to", "b:9", fails=True)


def test_a_part_set_apart_is_named_in_a_batch(styled):
    run(styled, "op", "batch", "main", "--ops", json.dumps([
        {"op": "isolate", "layer": "shot1", "from": "b:0", "to": "b:2", "as": "head"},
        {"op": "speed", "layer": "$head", "from": "b:1", "to": "b:2", "speed": 0}]))
    assert "remap" in layer(styled, "shot1")["time"] and "time" not in layer(styled, "shot1.2")


def test_lint_takes_a_copy_over_its_own_shot_for_one_picture(styled):
    # among shot1's own parts (shot2 shows some of its frames again, which lint says with or without them)
    repeated = lambda: [w["layers"] for w in run(styled, "lint", "main")["warnings"]
                        if w["rule"] == "repeated_source" and "shot2" not in w["layers"]]
    run(styled, "op", "isolate", "main", "shot1", "--from", "b:1", "--to", "b:2")
    run(styled, "op", "duplicate", "main", "shot1.2")
    assert repeated() == []  # the copy shows what is on screen under it
    run(styled, "op", "slip", "main", "shot1.4", "--by", "f:-3")
    assert repeated() == [["shot1", "shot1.4"]]  # an echo that begins in the shot before it
