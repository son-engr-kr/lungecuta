"""Where things happen in a clip (src/lungecuta/moments.py): what each kind of moment is, on
made-up numbers, and `lungecuta moments` on a made clip."""
import json
from pathlib import Path

import numpy as np
import pytest
from click.testing import CliRunner

from clips import CLICK, clip_with_sound, make_clip, write_record
from lungecuta import moments, tools
from lungecuta.cli import main
from lungecuta.moments import actions, camera, jumps, runs
from lungecuta.seeing import Box, Numbers, Seen

RATE = 24.0


def frames(count, **given):
    zero = {name: np.zeros(count) for name in Numbers._fields}
    return Numbers(**zero | {"at": np.arange(count) / RATE} | given)


def test_an_action_is_a_change_that_stands_out_and_settles():
    rng = np.random.default_rng(0)
    change = 1 + 0.1 * rng.standard_normal(200)
    change[80:90] += np.concatenate([np.linspace(0, 6, 5), np.linspace(6, 0, 5)])
    (found,) = actions(change, RATE)
    assert 80 <= found["frame"] <= 90 and found["change"] > 4 and 86 <= found["settles"] <= 96


def test_the_noise_of_a_still_clip_is_no_action():
    rng = np.random.default_rng(1)
    assert actions(0.15 + 0.02 * rng.random(700), RATE) == []


def test_the_strongest_action_comes_first_and_near_peaks_are_one():
    change = np.ones(400)
    change[100:106] = 5
    change[108:112] = 4  # within half a second of the first
    change[300:306] = 9
    assert [300 <= found["frame"] <= 306 for found in actions(change, RATE)] == [True, False]


def test_a_jump_changes_all_at_once():
    change = np.full(100, 1.0)
    change[50] = 30.0
    change[70:76] = 12.0  # a movement: its neighbours change as much
    assert jumps(change) == [50]
    assert jumps(np.where(np.arange(50) == 20, 1.0, 0.1)) == []  # grain on a still clip


def test_the_camera_is_followed_by_the_way_it_moves():
    right = np.zeros(96)
    right[24:60] = 0.01  # the picture goes right, so the camera pans left
    (found,) = camera(frames(96, right=right), RATE)
    assert found["way"] == "left" and 20 <= found["from"] <= 28 and 56 <= found["to"] <= 64
    assert found["widths_a_second"] == pytest.approx(0.24, abs=0.03)
    assert camera(frames(96, right=np.full(96, 0.0005)), RATE) == []  # a camera on a stand


def test_runs_are_long_enough_to_name():
    assert runs(np.array([0, 1, 1, 1, 0, 1, 0, 1, 1]) > 0, 2) == [(1, 3), (7, 8)]


@pytest.fixture
def filmed(cut_project):
    """A clip with a click a second in, its picture still until frame 40 and moving after it."""
    clip = clip_with_sound(cut_project / "footage" / "C0005.mov", frames=70)
    held = clip.with_name("C0006.mov")
    tools.run(["ffmpeg", "-v", "error", "-i", str(clip), "-vf", "loop=loop=40:size=1:start=0,trim=end_frame=70,setpts=N*1001/30000/TB",
               "-c:v", "libx264", "-qp", "0", "-g", "1", "-pix_fmt", "yuv422p10le", "-chroma_sample_location", "left",
               "-c:a", "copy", str(held)])
    write_record(cut_project, held, proxy=True)
    return cut_project


def ask(project, *args):
    result = CliRunner().invoke(main, ["moments", *args, "--project", str(project)], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_moments_of_a_clip(filmed, monkeypatch):
    looked = []
    face = Seen(faces=[Box(0.4, 0.2, 0.5, 0.5)], people=[], things=[], attention=None, eye=(0.45, 0.35), pull=0.8)
    monkeypatch.setattr(moments, "look_at", lambda codes: looked.append(codes.shape) or face)
    found = ask(filmed, "C0006")
    assert found["frames"] == 70 and found["rate"] == "30000/1001"
    assert found["calm"][0]["from"] == "f:0" and 36 <= int(found["calm"][0]["to"][2:]) <= 42  # still until it moves
    assert found["sound"][0]["at"] == f"f:{int(CLICK * 30000 / 1001)}"
    assert found["faces"] == [{"from": "f:0", "to": "f:60", "at": [0.45, 0.35], "height": 0.3}]
    assert found["png"].endswith(".png") and Path(found["png"]).exists()
    asked = len(looked)
    assert ask(filmed, "C0006") == found and len(looked) == asked  # kept: a clip is measured once


def test_a_clip_needs_its_proxy(cut_project):
    write_record(cut_project, make_clip(cut_project / "footage" / "C0007.mov", frames=8))
    with pytest.raises(AssertionError, match="lungecuta proxy C0007 makes it"):
        ask(cut_project, "C0007")
