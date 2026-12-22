"""`lungecuta study` (src/lungecuta/study.py): a made video taken apart, with stand-ins for the
shot network, the beat tracker and what macOS sees."""
import json
from pathlib import Path

import numpy as np
import pytest
from click.testing import CliRunner
from PIL import Image

from clips import beat_map
from lungecuta import study as studying
from lungecuta import tools
from lungecuta.cli import main
from lungecuta.project import init_project
from lungecuta.seeing import Box, Seen

SCENES = ("color=c=black", "testsrc2", "smptebars")  # each a second long
BEATS = [0.25 * k for k in range(12)]


def make_video(path, *, size="192x108", rate=24, extra=(), sound=True):
    """Three scenes of a second each, with a tone that is louder in every scene."""
    scenes = [f"{scene}:" if "=" in scene else f"{scene}=" for scene in SCENES]
    inputs = [arg for scene in scenes for arg in ("-f", "lavfi", "-i", f"{scene}s={size}:r={rate}:d=1")]
    heard = ["-f", "lavfi", "-i", "aevalsrc=0.1*(1+floor(t))*sin(2*PI*440*t):s=48000:d=3"] if sound else []
    tools.run(["ffmpeg", "-v", "error", *inputs, *heard, "-filter_complex",
               "[0][1][2]concat=n=3:v=1:a=0,format=yuv420p[v]", "-map", "[v]", *(["-map", "3:a"] if sound else []),
               "-c:v", "libx264", "-qp", "0", "-c:a", "aac", *extra, str(path)])
    return path


@pytest.fixture
def standins(monkeypatch):
    """The network finds the cuts between the scenes, the tracker four beats a second, and
    macOS a face that fills half the frame in the second scene."""
    asked = []

    def ending(frames):
        asked.append(frames)
        sure = np.zeros(len(frames))
        sure[[len(frames) // 3 - 1, 2 * len(frames) // 3 - 1]] = 0.9
        return sure

    def look_at(codes):
        colourful = float(np.ptp(codes, axis=2).mean()) > 0.2 and codes[-4:].mean() > 0.2
        return Seen(faces=[Box(0.3, 0.2, 0.5, 0.7)] if colourful else [], people=[], things=[], attention=None, eye=(0.5, 0.5), pull=0)

    monkeypatch.setattr(studying.shots, "ending", ending)
    monkeypatch.setattr(studying.music, "analyse", lambda signal, rate: beat_map(BEATS, downbeats=(0, 4, 8)))
    monkeypatch.setattr(studying, "look_at", look_at)
    return asked


def run(*args, fails=False):
    result = CliRunner().invoke(main, ["study", *map(str, args)])
    assert (result.exit_code != 0) == fails, result.output + repr(result.exception)
    return str(result.exception) if fails else json.loads(result.output)


def test_a_video_taken_apart(tmp_path, standins):
    project = init_project(tmp_path / "edit.lungecuta")
    found = run(make_video(tmp_path / "Old Reel.mp4"), "--project", project)
    assert found["name"] == "old-reel" and found["kept"] == str(project / "references" / "old-reel.json")
    assert (found["size"], found["frames"], found["rate"]) == ([192, 108], 72, "24/1")
    assert [(shot["from"], shot["seconds"]) for shot in found["shots"]] == [(0.0, 1.0), (1.0, 1.0), (2.0, 1.0)]
    measures = found["measures"]
    assert measures["pace"]["usual"] == 1 and measures["music"]["on_beat"] == 1 and measures["music"]["tempo"] == 240
    assert found["shots"][0]["light"] < 2 < 40 < found["shots"][1]["light"]  # black, then the test pattern
    assert found["shots"][1]["moves"] > 0.3 > found["shots"][2]["moves"]  # it moves, and the bars do not
    assert found["maybe_cuts"] == []  # both of its cuts are counted
    levels = [part["level"] for part in measures["parts"]]
    assert levels == sorted(levels) and levels[-1] - levels[0] == pytest.approx(20 * np.log10(3), abs=0.5)
    assert sum(measures["faces"].values()) == 3
    assert standins[0].shape == (72, 27, 48, 3) and standins[0].dtype == np.uint8
    (sheet,) = found["pages"]
    assert Image.open(sheet).width >= 3 * 192
    kept = json.loads(Path(found["kept"]).read_text())
    assert kept["measures"] == measures and kept["file"] == "Old Reel.mp4" and "pages" not in kept
    assert str(tmp_path) not in Path(found["kept"]).read_text()  # what is kept names no place on this machine


def test_a_cut_the_network_misses_is_named_and_not_counted(tmp_path, standins, monkeypatch):
    def ending(frames):  # only the first of the two
        return np.where(np.arange(len(frames)) == len(frames) // 3 - 1, 0.9, 0.3)

    monkeypatch.setattr(studying.shots, "ending", ending)
    found = run(make_video(tmp_path / "whipped.mp4", sound=False), "--everywhere")
    assert [(shot["from"], shot["seconds"]) for shot in found["shots"]] == [(0.0, 1.0), (1.0, 2.0)]
    assert found["maybe_cuts"] == [2.0] and found["measures"]["pace"]["shots"] == 2
    sheet = np.asarray(Image.open(found["pages"][0]).convert("RGB"), np.float32)
    tiles = [sheet[:108, k * 192 + 8:(k + 1) * 192 - 8] for k in range(3)]  # black, and a frame from either side of it
    assert tiles[0].max() < 8 and min(np.abs(tiles[1] - tiles[2]).mean(), tiles[2].mean()) > 20


def test_studies_are_listed_and_kept_for_every_project(tmp_path, standins, library, monkeypatch):
    video = make_video(tmp_path / "a.mp4")
    project = init_project(tmp_path / "edit.lungecuta")
    run(video, "--name", "ours", "--project", project)
    found = run(video, "--name", "theirs", "--everywhere", "--project", project)
    assert found["kept"] == str(library / "references" / "theirs.json")
    rows = run("--project", project)["studies"]
    assert [(row["name"], row["from"], row["shots"], row["tempo"]) for row in rows] == [
        ("ours", "project", 3, 240.0), ("theirs", "library", 3, 240.0)]
    assert studying.studied("theirs", project)["name"] == "theirs"
    with pytest.raises(AssertionError, match="no study 'none'; there are ours, theirs"):
        studying.studied("none", project)
    monkeypatch.chdir(tmp_path)
    assert "--everywhere keeps the study" in run(video, fails=True)
    assert "give it" in run("--name", "x", fails=True)
    assert "cannot name a study" in run(video, "--name", "a/b", "--project", project, fails=True)


def test_a_silent_video_has_no_music(tmp_path, standins):
    found = run(make_video(tmp_path / "silent.mp4", sound=False), "--everywhere")
    assert found["measures"]["music"] is None and found["measures"]["sound"] is None


def test_a_turned_video_is_seen_upright(tmp_path, standins):
    flat = make_video(tmp_path / "flat.mp4", sound=False)
    turned = tmp_path / "turned.mp4"
    tools.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", str(flat), "-c", "copy", str(turned)])
    found = run(turned, "--everywhere")
    assert found["size"] == [108, 192] and standins[-1].shape == (72, 27, 48, 3)


def test_a_quick_video_gives_the_network_every_frame_and_is_measured_at_half(tmp_path, standins, monkeypatch):
    measured = []
    numbers = studying.numbers
    monkeypatch.setattr(studying, "numbers", lambda pictures: measured.append(found := numbers(pictures)) or found)
    found = run(make_video(tmp_path / "quick.mp4", rate=60, sound=False), "--everywhere")
    assert found["frames"] == 180 == len(standins[0]) and len(measured[0].at) == 90
    assert [shot["from"] for shot in found["shots"]] == [0.0, 1.0, 2.0]


def test_an_hdr_videos_light_is_left_out(tmp_path, standins):
    video = make_video(tmp_path / "hdr.mp4", sound=False,
                       extra=("-color_trc", "arib-std-b67", "-color_primaries", "bt2020", "-colorspace", "bt2020nc",
                              "-bsf:v", "h264_metadata=transfer_characteristics=18:colour_primaries=9:matrix_coefficients=9"))
    found = run(video, "--everywhere")
    assert found["hdr"].startswith("HLG") and found["measures"]["light"] is None and found["measures"]["colour"] is None
    assert found["shots"][1]["light"] is None and found["measures"]["pace"]["shots"] == 3
    assert found["measures"]["opening"]["first_frame_light"] is None and found["measures"]["ending"]["last_frame_light"] is None
    assert all(part["light"] is None for part in found["measures"]["parts"])


def test_one_picture_is_no_edit(tmp_path, standins, library):
    Image.fromarray(np.full((108, 192, 3), 90, np.uint8)).save(tmp_path / "poster.png")
    assert "poster.png is one picture, and a study is of an edit" in run(tmp_path / "poster.png", "--everywhere", fails=True)
    assert not (library / "references").exists()
