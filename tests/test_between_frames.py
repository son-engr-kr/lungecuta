"""Edits of a layer that starts between two frames (06-editing.md, Edit operations): on a beat,
or at a whole second in a comp at 29.97 with no beat grid. Its frames, its own time and its
source's are then three rows of moments that never meet, and an edit still shows the frame it
was put on."""
from fractions import Fraction

import pytest

from lungecuta import ops
from lungecuta.literals import Field, parse_literal, resolve_position
from lungecuta.media import Project
from lungecuta.ops.edit import Edit, source_seconds
from lungecuta.ops.properties import key_position
from lungecuta.ticks import TICKS_PER_SECOND, first_frame_at_or_after, ticks_per_frame
from stage import comp_of, layer, resolved_of, run, without_beats, write_comp

TWO = {True: 68, False: 60}  # the first frame of layer `two`, with the beat grid and without


def changed(project, name, **fields):
    comp = comp_of(project)
    next(one for one in comp["layers"] if one["id"] == name).update(fields)
    write_comp(project, comp)


def cut(project, name):
    return next(one for one in resolved_of(project).cuts if one.layer.id == name)


def sources(project, name):
    shown = cut(project, name)
    return [shown.samples(frame) for frame in range(shown.first, shown.end)]


@pytest.fixture(params=[True, False], ids=["beats", "no beats"])
def beats(request, stage):
    if not request.param:
        without_beats(stage)
    return request.param


# ---- keys and moves --------------------------------------------------------------------------------

def test_a_key_put_on_a_frame_is_found_again_on_that_frame(stage, beats):
    frame, moved = (f"f:{TWO[beats] + k}" for k in (10, 17))
    ops.key(Project.load(stage), "main", "two", "scale", frame, 1.2)
    ops.key(Project.load(stage), "main", "two", "scale", f"f:{TWO[beats] + 30}", 1.0)
    edit = Edit.open(Project.load(stage), "main")
    keyed = edit.layer("two")
    named = key_position(edit, keyed, keyed["transform"]["scale"]["keys"][0])  # as the editor names it: b:4+0.7052, 2.33566s
    there = resolve_position(parse_literal(named, Field.POSITION), rate=edit.rate, grid=edit.grid)
    assert first_frame_at_or_after(there, edit.rate) == TWO[beats] + 10
    assert cut(stage, "two").placement.scale.at((TWO[beats] + 10) * ticks_per_frame(edit.rate))[0] == pytest.approx(1.2, abs=1e-4)
    with pytest.raises(AssertionError, match="a scale key at"):  # one key a frame, however its time is written
        ops.move_key(Project.load(stage), "main", "two", "scale", f"f:{TWO[beats] + 30}", frame)
    ops.move_key(Project.load(stage), "main", "two", "scale", frame, moved)
    ops.unkey(Project.load(stage), "main", "two", "scale", moved)
    ops.move_key(Project.load(stage), "main", "two", "scale", f"f:{TWO[beats] + 30}", frame)
    ops.unkey(Project.load(stage), "main", "two", "scale", named)  # by the editor's name for it
    assert not isinstance(layer(stage, "two").get("transform", {}).get("scale"), dict)


def test_a_layer_moved_by_frames_lands_that_many_later(stage, beats):
    before = sources(stage, "two")
    run(stage, "op", "move", "main", "two", "--by", "f:7")
    moved = cut(stage, "two")
    assert moved.first == TWO[beats] + 7 and sources(stage, "two")[:20] == before[:20]
    run(stage, "op", "move", "main", "two", "--by", "f:-7")
    assert cut(stage, "two").first == TWO[beats]


# ---- the source ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate", ["30000/1001", "24000/1001", "60000/1001", "25"])
def test_a_source_time_in_seconds_is_on_its_frame(rate):
    """Five places of a second mostly miss a frame's own time, and a step before it is the frame before."""
    rate = Fraction(rate)
    frame = ticks_per_frame(rate)
    for index in range(0, 5000, 7):
        written = Fraction(source_seconds(index * frame, rate).removesuffix("s")) * TICKS_PER_SECOND
        assert written // frame == index and abs(written - index * frame) <= TICKS_PER_SECOND // 100_000


@pytest.mark.parametrize(("source", "by", "frames"), [
    ("f:90", "f:5", 5), ("f:90", "0.5005s", 15), ("3.003s", "f:5", 5), ("3.003s", "f:-5", -5), ("3.003s", "0.5005s", 15), ("f:90", "-1.001s", -30)])
def test_a_slip_moves_every_frame_by_as_much_in_either_unit(stage, beats, source, by, frames):
    changed(stage, "two", source_start=source)
    before = [frame for ((frame, _),) in sources(stage, "two")]
    run(stage, "op", "slip", "main", "two", "--by", by)
    assert [frame for ((frame, _),) in sources(stage, "two")] == [frame + frames for frame in before]


def test_a_slip_moves_every_key_of_a_remapped_shot(stage, beats):
    run(stage, "op", "remap", "main", "two")
    ramp = f"f:{TWO[beats] + 40}"
    run(stage, "op", "key", "main", "two", "remap", "--at", ramp, "--value", "f:110")
    before = [frame for ((frame, _),) in sources(stage, "two")]
    said = run(stage, "op", "slip", "main", "two", "--by", "f:12")
    assert said["changes"] == ["two remap keys moved by f:12 of source"]
    assert [frame for ((frame, _),) in sources(stage, "two")] == [frame + 12 for frame in before]
    assert "before its clip begins" in run(stage, "op", "slip", "main", "two", "--by", "-30s", fails=True)


# ---- time ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("retime", ["nearest", "blend"])
def test_remapping_a_shot_changes_no_picture_whatever_its_retiming(stage, beats, retime):
    changed(stage, "two", retime=retime, time={"speed": 0.4})
    before = sources(stage, "two")
    run(stage, "op", "remap", "main", "two")
    for was, now in zip(before, sources(stage, "two")):
        assert {source for source, share in was if share > 0.01} <= {source for source, _ in now}
        assert all(dict(now).get(source, 0) == pytest.approx(share, abs=0.01) for source, share in was)


def test_a_hold_holds_the_frame_on_screen_where_it_begins(stage, beats):
    start, end, first = ("b:7", "b:9", 113) if beats else ("3.51s", "4.5s", 106)
    before = {frame: cut(stage, "two").source_frame(frame) for frame in range(first - 3, first + 1)}
    run(stage, "op", "speed", "main", "two", "--speed", "0", "--from", start, "--to", end)
    held = cut(stage, "two")
    assert [held.source_frame(frame) for frame in range(first - 3, first + 4)] == [
        *(before[frame] for frame in range(first - 3, first + 1)), *[before[first]] * 3]


def test_time_is_remapped_before_a_dissolve_is_put_on(stage):
    run(stage, "op", "transition", "main", "dissolve", "one", "two", "--length", "0.4s")
    before = comp_of(stage)
    for args in (["remap", "main", "two"], ["speed", "main", "two", "--speed", "0.5", "--from", "b:6", "--to", "b:8"]):
        assert "take the dissolve off (lungecuta op untransition), do this, and put it on again" in run(stage, "op", *args, fails=True)
    assert comp_of(stage) == before
    run(stage, "op", "untransition", "main", "dissolve", "one", "two")
    run(stage, "op", "speed", "main", "two", "--speed", "0.5", "--from", "b:6", "--to", "b:8")
    run(stage, "op", "transition", "main", "dissolve", "one", "two", "--length", "0.4s")


# ---- a copy ----------------------------------------------------------------------------------------------

def test_a_copy_takes_the_shots_sound_only_when_asked(stage):
    changed(stage, "two", sound={"gain": -9.0, "pan": -0.5, "fade_out": "0.3s"})
    plain = run(stage, "op", "duplicate", "main", "two")["added"][0]
    heard = run(stage, "op", "duplicate", "main", "two", "--sound")["added"][0]
    assert "sound" not in layer(stage, plain)
    assert layer(stage, heard)["sound"] == {"gain": -9.0, "pan": -0.5, "fade_out": "0.3s"}


def test_a_comp_with_no_beats_says_so_in_seconds(stage):
    without_beats(stage)
    said = run(stage, "op", "split", "main", "two", "--at", "b:3", fails=True)
    assert "tick" not in said and "beat" in said
