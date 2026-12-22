"""Mattes found in the picture (06-editing.md, Subject mattes): how they cut layers and
grades, with a stand-in for what macOS finds, and macOS's own on a drawn picture."""
import json

import numpy as np
import pytest
from click.testing import CliRunner

from clips import TITLE, comp_json, put_comp
from lungecuta import mattes
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.compose import frame_at
from lungecuta.geometry import mask_alpha, matte_edge
from lungecuta.media import Project
from lungecuta.preview import Preview
from lungecuta.schema.comp import Matte


def project_with(project_dir, *layers, **shot):
    comp = comp_json()
    comp["layers"][1] |= {"grade": [{"op": "primary", "offset": -0.3}]} | shot  # the pattern is near white
    put_comp(project_dir, comp | {"layers": [*comp["layers"], *layers]})
    project = Project.load(project_dir)
    return project, resolve(project, load_comp(project, "main"))


@pytest.fixture
def left_half(monkeypatch):
    """macOS finds the subject to be the left half of any frame, and says what it saw."""
    seen = []

    def find(shape, codes):
        seen.append((shape, codes))
        matte = np.zeros(codes.shape[:2], np.float32)
        matte[:, :codes.shape[1] // 2] = 1
        return matte

    monkeypatch.setattr(mattes, "find", find)
    return seen


def test_a_mattes_edge_grows_shrinks_and_softens():
    matte = np.zeros((100, 100), np.float32)
    matte[30:70, 30:70] = 1
    middle = lambda m: m[50, :]
    assert np.flatnonzero(middle(matte_edge(matte, 0.05, 0)) > 0.99).tolist() == list(range(25, 75))  # five pixels out
    assert np.flatnonzero(middle(matte_edge(matte, -0.05, 0)) > 0.99).tolist() == list(range(35, 65))  # and in
    soft = middle(matte_edge(matte, 0, 0.03))
    assert 0.1 < soft[28] < 0.5 < soft[32] < 0.9
    assert not matte_edge(np.zeros((10, 10), np.float32), 0.2, 0).any()  # nothing found grows to nothing
    assert matte_edge(np.ones((90, 160), np.float32), -0.1, 0).all()  # and what fills the frame has no edge to come in


def test_a_matte_combines_with_drawn_masks():
    from pydantic import TypeAdapter

    from lungecuta.schema.comp import AnyMask

    found = np.zeros((10, 20), np.float32)
    found[:, :10] = 1
    masks = TypeAdapter(list[AnyMask]).validate_python([
        {"shape": "person"}, {"shape": "rectangle", "centre": [0.25, 0.25], "size": [0.5, 0.5], "mode": "subtract"}])
    assert isinstance(masks[0], Matte)
    alpha = mask_alpha(masks, (20, 10), {"person": found})[..., 0]
    assert alpha[8, 4] == 1 and alpha[1, 4] == 0 and alpha[8, 15] == 0
    with pytest.raises(AssertionError, match="a person matte needs the layer's picture"):
        mask_alpha(masks, (20, 10))


def test_text_goes_behind_a_person(cut_project, left_half):
    """The clip, a title over it, and the clip again cut to its subject."""
    (cut_project / "graphics" / "title.html").write_text(TITLE)
    title = {"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display", "start": "b:0",
             "out": "b:4", "params": {"colour": "rgb(250, 10, 10)"}, "transform": {"position": [0.7, 0.5]}}
    over = comp_json()["layers"][1] | {"id": "front", "markers": [], "masks": [{"shape": "subject"}],
                                       "grade": [{"op": "primary", "offset": -0.3}]}
    project, behind = project_with(cut_project, title, over)
    frame = frame_at(project, behind, 20)
    _, plain = project_with(cut_project)
    clip = frame_at(project, plain, 20)
    _, above = project_with(cut_project, title)
    on_top = frame_at(project, above, 20)
    left = np.s_[4:24, 30:64]  # the title's opaque box runs from pixel 30 to 70, over the matte's edge at 64
    np.testing.assert_allclose(frame[left], clip[left], atol=1e-3)  # hidden by the subject
    np.testing.assert_allclose(frame[8:20, 66:68], on_top[8:20, 66:68], atol=0.02)  # and seen beside it
    assert np.abs(on_top[left] - clip[left]).mean() > 0.1


def test_a_grade_keeps_to_the_background(cut_project, left_half):
    grey = {"nodes": [{"ops": [{"op": "primary", "offset": -0.3}]},
                      {"ops": [{"op": "primary", "saturation": 0}], "window": [{"shape": "person", "invert": True}]}]}
    project, resolved = project_with(cut_project, grade=grey)
    frame = frame_at(project, resolved, 20)
    _, plain = project_with(cut_project)
    np.testing.assert_allclose(frame[:, :62], frame_at(project, plain, 20)[:, :62], atol=1e-6)
    assert np.ptp(frame[:, 66:], axis=2).max() < 0.02 < np.ptp(frame[:, :62], axis=2).max()
    assert [shape for shape, _ in left_half] == ["person"]
    # it was asked about the picture before the grade darkened it, as a person sees the clip
    assert left_half[0][1].mean() > frame.mean() + 0.1


def test_a_looks_window_asks_for_its_matte(cut_project, left_half):
    look = {"id": "hush", "name": "Hush", "grade": {"nodes": [
        {"ops": [{"op": "primary", "saturation": 0}], "window": [{"shape": "subject", "invert": True}]}]}}
    (cut_project / "styles" / "hush.json").write_text(json.dumps(look))
    project, resolved = project_with(cut_project, grade={"nodes": [{"look": "hush"}]})
    assert mattes.shapes(project, resolved.cuts[0].layer) == {"subject"}
    frame_at(project, resolved, 20)
    assert [shape for shape, _ in left_half] == ["subject"]


def test_the_preview_and_a_precomp_are_cut_by_mattes(cut_project, left_half):
    project, resolved = project_with(cut_project, masks=[{"shape": "subject"}])
    shown = Preview(project, "main").display(20)
    assert shown[:, :31].max() > 0.2 and shown[:, 33:].max() < 1e-6
    from test_precomp import with_precomp

    with_precomp(cut_project)
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    nest = next(layer for layer in comp["layers"] if layer["type"] == "comp")
    nest["masks"] = [{"shape": "person", "invert": True}]
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    resolved = resolve(project, load_comp(project, "main"))
    left_half.clear()
    frame_at(project, resolved, resolved.nests[0].first + 1)
    assert [shape for shape, _ in left_half] == ["person"]


def test_a_pages_masks_are_drawn_ones(cut_project):
    (cut_project / "graphics" / "title.html").write_text(TITLE)
    with pytest.raises(ValueError):
        project_with(cut_project, {"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display",
                                   "start": "b:0", "out": "b:4", "masks": [{"shape": "person"}]})


def drawn_apple() -> np.ndarray:
    """A shaded red ball with a stalk on a pale table, 480x360: something that stands out."""
    ys, xs = np.mgrid[0:360, 0:480].astype(np.float32)
    picture = np.stack([0.80 - ys / 1800, 0.80 - ys / 1500, 0.76 - ys / 1500], -1)
    r = np.sqrt((xs - 240) ** 2 + (ys - 200) ** 2) / 90
    light = np.clip(1.1 - 0.7 * np.sqrt((xs - 210) ** 2 + (ys - 165) ** 2) / 90, 0.12, 1)
    picture = np.where((r < 1)[..., None], light[..., None] * np.array([0.85, 0.12, 0.10]), picture)
    stalk = (np.abs(xs - 243 - (110 - ys) * 0.2) < 4) & (ys > 82) & (ys < 118)
    return np.where(stalk[..., None], np.array([0.30, 0.18, 0.08]), picture).astype(np.float32)


def test_macos_finds_a_subject_and_no_person_in_a_drawn_apple():
    codes = drawn_apple()
    matte = mattes.find("subject", codes)
    assert matte.shape == (360, 480) and matte.dtype == np.float32 and 0 <= matte.min() and matte.max() <= 1
    assert matte[150:250, 200:280].mean() > 0.95 and matte[:60].mean() < 0.05  # the ball, and not the table
    np.testing.assert_array_equal(mattes.find("subject", codes), matte)  # the same again
    people = mattes.find("person", codes)
    assert people.shape == (360, 480) and people.mean() < 0.05
    assert not mattes.find("subject", np.full((90, 160, 3), 0.5, np.float32)).any()  # nothing in a grey frame


def test_a_mask_macos_makes_is_released():
    """PyObjC calls the mask of a subject borrowed, and one of 10 MB stayed for every frame."""
    import objc

    mattes.find("subject", drawn_apple())
    (seen,) = [objc.lookUpClass("VNInstanceMaskObservation")]
    said = seen.instanceMethodForSelector_("generateScaledMaskForImageForInstances:fromRequestHandler:error:").__metadata__()
    assert said["retval"]["already_cfretained"]


def test_a_matted_comp_renders_the_frames_it_shows_alone(cut_project):
    project_with(cut_project, masks=[{"shape": "subject", "grow": 0.02, "feather": 0.01}])
    args = ["--project", str(cut_project)]
    rendered = CliRunner().invoke(main, ["render", "main", "--preset", "master-prores-hq", *args])
    assert rendered.exit_code == 0, rendered.output
    checked = CliRunner().invoke(main, ["verify", json.loads(rendered.output)["file"], "--comp", "main",
                                        "--preset", "master-prores-hq", *args])
    assert checked.exit_code == 0, checked.output
