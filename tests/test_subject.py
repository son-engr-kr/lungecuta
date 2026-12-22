"""`lungecuta subject` (src/lungecuta/subject.py): what is in the frames of a comp and of a
clip, with a stand-in for what macOS finds."""
import json
from pathlib import Path

import numpy as np
import pytest
from click.testing import CliRunner
from PIL import Image

from lungecuta import subject
from lungecuta.cli import main
from lungecuta.seeing import Box, Seen


@pytest.fixture
def found(monkeypatch):
    seen = []

    def look_at(codes):
        seen.append(codes)
        return Seen(faces=[Box(0.25, 0.25, 0.5, 0.75)], people=[Box(0.2, 0.2, 0.6, 1.0)], things=[], attention=None,
                    eye=(0.375, 0.5), pull=0.9)

    monkeypatch.setattr(subject, "look_at", look_at)
    return seen


def ask(project, *args):
    result = CliRunner().invoke(main, ["subject", *args, "--project", str(project)], catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return json.loads(result.output)


def test_either_side_of_a_cut_in_a_comp(cut_project, found):
    said = ask(cut_project, "main", "--at", "b:3", "--at", "b:4")
    assert [frame["layers"] for frame in said["frames"]] == [["shot1"], ["shot2"]] and said["comp"] == "main"
    first = said["frames"][0]
    assert first["main"] == {"is": "face", "at": [0.375, 0.5], "width": 0.25, "height": 0.5}
    assert first["eye"] == {"at": [0.375, 0.5], "pull": 0.9} and len(first["people"]) == 1 and first["attention"] is None
    assert [codes.shape for codes in found] == [(72, 128, 3)] * 2
    picture = np.asarray(Image.open(said["png"]))
    assert picture.shape[1] == 2 * 128 and (picture[:72] == subject.COLOURS["faces"]).all(-1).any()


def test_a_frame_of_a_clip(cut_project, found):
    said = ask(cut_project, "--media", "C0001", "--at", "f:12")
    assert said["media"] == "C0001" and said["frames"][0]["frame"] == 12 and Path(said["png"]).is_file()


def test_it_is_a_comp_or_a_clip(cut_project, found):
    for args in (["main", "--media", "C0001", "--at", "f:1"], ["--at", "f:1"]):
        assert CliRunner().invoke(main, ["subject", *args, "--project", str(cut_project)]).exit_code != 0
