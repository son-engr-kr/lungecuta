"""Styles on any visual layer, several at once (03-project-format.md, Styles): tracks of
position and exposure beside the others, a style placed off the beat, a layer's mirrored
edges, and layers added in linear light."""
import json
from fractions import Fraction

import numpy as np
import pytest
from click.testing import CliRunner

from clips import TITLE, comp_json, put_comp
from lungecuta import color
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.compose import Laid, composite_alpha, frame_at, placed_layer
from lungecuta.geometry import place, reflected
from lungecuta.media import Project
from lungecuta.render import picture, read
from lungecuta.ticks import ticks_per_frame

TICK = ticks_per_frame(Fraction(30000, 1001))
PUSH = {"id": "push", "name": "Push", "anchor": "beat", "params": {"intensity": {"default": 1.0, "min": 0, "max": 2}},
        "tracks": {"scale": [{"at": "f:0", "v": 1.0}, {"at": "f:4", "v": 2.0}]}}
SHOVE = {"id": "shove", "name": "Shove", "anchor": "beat",
         "tracks": {"position": [{"at": "f:0", "v": [0.0, 0.0]}, {"at": "f:4", "v": [0.5, -0.25]}],
                    "scale": [{"at": "f:0", "v": 1.5}, {"at": "f:4", "v": 1.5}]}}
FLASH = {"id": "flash", "name": "Flash", "anchor": "beat",
         "tracks": {"exposure": [{"at": "f:0", "v": 2.0}, {"at": "f:4", "v": 0.0}]}}


def put_style(project_dir, style):
    (project_dir / "styles" / f"{style['id']}.json").write_text(json.dumps(style))


def resolved_with(project_dir, files=(), **layer):
    """Comp `main` with `layer` on shot1, whose start (b:0) lies between frames 7 and 8."""
    for style in files:
        put_style(project_dir, style)
    comp = comp_json()
    comp["layers"][1] |= layer
    put_comp(project_dir, comp)
    project = Project.load(project_dir)
    return project, resolve(project, load_comp(project, "main"))


def cut_of(resolved, layer_id="shot1"):
    return next(cut for cut in resolved.cuts if cut.layer.id == layer_id)


def test_styles_on_one_layer_act_together(cut_project):
    # both anchored half a second in, on no beat's frame: 4 frames of each
    _, resolved = resolved_with(cut_project, [PUSH, SHOVE], transform={"scale": 0.5, "position": [0.25, 0.5]},
                                styles=[{"style": "push", "at": "0.3s"}, {"style": "shove", "at": "0.3s"}])
    placement = cut_of(resolved).placement
    anchor = round((Fraction("0.25") + Fraction("0.3")) * 705_600_000)
    halfway = anchor + 2 * TICK
    position, scale, _ = placement.at(halfway)
    assert position == pytest.approx((0.25 + 0.25, 0.5 - 0.125))  # the style's offset, halfway, added
    assert scale == pytest.approx((0.5 * 1.5 * 1.5,) * 2)  # the layer's, times each style's
    for outside in (anchor - 1, anchor + 4 * TICK + 1):  # and nothing before their first key or after their last
        assert placement.at(outside)[:2] == ((0.25, 0.5), (0.5, 0.5))


def test_the_intensity_scales_an_offset_and_an_exposure_from_nothing(cut_project):
    half = SHOVE | {"params": {"intensity": {"default": 1.0, "min": 0, "max": 1}}}
    _, resolved = resolved_with(cut_project, [half], styles=[
        {"style": "shove", "at": "f:0", "overrides": {"intensity": 0.5}}])
    position, scale, _ = cut_of(resolved).placement.at(cut_of(resolved).start + 4 * TICK)
    assert position == pytest.approx((0.5 + 0.25, 0.5 - 0.125)) and scale[0] == pytest.approx(1.25)


def test_a_style_off_the_beat_needs_no_grid_and_one_on_it_does(cut_project):
    comp = comp_json(end="f:60", markers=[], layers=[
        {"id": "shot1", "type": "footage", "media": "C0001", "start": "f:3", "out": "f:40", "source_start": "f:0",
         "styles": [{"style": "push", "at": "f:5"}]}])
    del comp["beats"]
    put_style(cut_project, PUSH | {"anchor": "cut"})
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    cut = cut_of(resolve(project, load_comp(project, "main")))
    assert cut.placement.at(10 * TICK)[1] == pytest.approx((1.5, 1.5))
    put_style(cut_project, PUSH)
    with pytest.raises(AssertionError, match="anchored on a beat, and the comp has no grid"):
        resolve(project, load_comp(project, "main"))


def test_a_style_that_changes_the_speed_is_the_layers_time(cut_project):
    ramp = {"id": "ramp", "name": "Ramp", "tracks": {"speed": [{"at": "b:0", "v": 1.0}, {"at": "b:1", "v": 0.5}]}}
    with pytest.raises(AssertionError, match="style ramp changes the speed, so it is the layer's `time`"):
        resolved_with(cut_project, [ramp], styles=[{"style": "ramp", "at": "b:1"}])


def test_a_track_of_position_holds_pairs_and_the_others_one_number():
    from lungecuta.schema.style import StyleFile

    with pytest.raises(ValueError, match="a scale key holds one number"):
        StyleFile.model_validate({"id": "x", "name": "x", "tracks": {"scale": [{"at": "f:0", "v": [1, 1]}]}})
    with pytest.raises(ValueError, match="a position key holds x and y"):
        StyleFile.model_validate({"id": "x", "name": "x", "tracks": {"position": [{"at": "f:0", "v": 1}]}})


def test_the_widest_of_the_shutters_acting_holds(cut_project):
    wide = {"id": "wide", "name": "Wide", "anchor": "beat",
            "tracks": {"shutter_deg": [{"at": "f:0", "v": 300}, {"at": "f:4", "v": 300}]}}
    narrow = {"id": "narrow", "name": "Narrow", "anchor": "beat",
              "tracks": {"shutter_deg": [{"at": "f:0", "v": 90}, {"at": "f:8", "v": 90}]}}
    _, resolved = resolved_with(cut_project, [wide, narrow], motion_blur={"shutter_deg": 180}, styles=[
        {"style": "wide", "at": "f:2"}, {"style": "narrow", "at": "f:2"}])
    cut = cut_of(resolved)
    assert [cut.shutter_deg(cut.start + k * TICK) for k in (0, 3, 8, 12)] == [180, 300, 90, 180]


def linear(project, value):
    """A working-space code's linear light."""
    settings = project.file.color
    pixel = np.full((1, 1, 3), value, np.float32)
    color.cpu_processor(settings.config, settings.working, settings.linear).applyRGB(pixel)
    return float(pixel[0, 0, 0])


def test_a_stop_of_exposure_doubles_the_light(cut_project):
    project, resolved = resolved_with(cut_project, [FLASH], styles=[{"style": "flash", "at": "f:0"}])
    cut = cut_of(resolved)
    layer = np.full((72, 128, 3), 0.4, np.float32)
    # shot1 starts at b:0, 0.25 s, between frames 7 and 8: frame 8 is 0.5085 frames into it
    into = 8 - 0.25 * 30000 / 1001
    placed, alpha = placed_layer(project, cut, 8, layer, (128, 72))
    stops = 2 * (1 - into / 4)
    assert linear(project, placed[0, 0, 0]) == pytest.approx(linear(project, 0.4) * 2 ** stops, rel=1e-4)
    assert np.all(alpha == 1)
    after, _ = placed_layer(project, cut, 13, layer, (128, 72))
    np.testing.assert_array_equal(after, layer)  # past its last key the light is the layer's own


def test_a_page_takes_styles_but_no_exposure(cut_project):
    (cut_project / "graphics" / "title.html").write_text(TITLE)
    for style in (PUSH, FLASH):
        put_style(cut_project, style)
    comp = comp_json()
    title = {"id": "title", "type": "graphics", "page": "graphics/title.html", "space": "display", "start": "b:2",
             "out": "b:2", "params": {"colour": "red"}, "styles": [{"style": "push", "at": "f:0"}]}
    put_comp(cut_project, comp | {"layers": [*comp["layers"], title]})
    project = Project.load(cut_project)
    overlay = resolve(project, load_comp(project, "main")).overlays[0]
    assert overlay.placement.at(overlay.start + 4 * TICK)[1] == (2.0, 2.0)
    assert overlay.resolution == 2  # captured at the size the style shows it at
    title["styles"] = [{"style": "flash", "at": "f:0"}]
    put_comp(cut_project, comp | {"layers": [*comp["layers"], title]})
    with pytest.raises(AssertionError, match="a page has display codes, not light"):
        resolve(project, load_comp(project, "main"))


def test_a_precomp_takes_styles_and_mirrored_edges(cut_project):
    from test_precomp import with_precomp

    dip = FLASH | {"id": "dip", "tracks": {"exposure": [{"at": "f:0", "v": -4.0}, {"at": "f:4", "v": -4.0}]}}
    for style in (SHOVE, dip):
        put_style(cut_project, style)
    with_precomp(cut_project)
    comp = json.loads((cut_project / "comps" / "main.json").read_text())
    nest = next(layer for layer in comp["layers"] if layer["type"] == "comp")
    project = Project.load(cut_project)
    plain = resolve(project, load_comp(project, "main"))
    index = plain.nests[0].first + 1
    before = frame_at(project, plain, index)
    nest["styles"] = [{"style": "shove", "at": "f:0"}, {"style": "dip", "at": "f:0"}]
    nest["transform"] = nest.get("transform", {}) | {"edges": "mirror"}
    put_comp(cut_project, comp)
    styled = resolve(project, load_comp(project, "main"))
    assert styled.nests[0].placement.mirror and styled.nests[0].placement.exposure_at(styled.nests[0].start) == -4.0
    after = frame_at(project, styled, index)
    assert after.mean() < before.mean() * 0.8  # darker, and moved
    from lungecuta.preview import Preview

    shown = Preview(project, "main").display(index)  # the editor shows it as the render does, smaller
    small = after.reshape(36, 2, 64, 2, 3).mean((1, 3))
    assert np.abs(shown - small).mean() < 0.03


def test_reflection_repeats_a_row_backwards_and_forwards():
    np.testing.assert_array_equal(reflected(np.arange(-5, 9), 3), [1, 2, 2, 1, 0, 0, 1, 2, 2, 1, 0, 0, 1, 2])


@pytest.mark.parametrize("scale", [1.0, 0.5, 2.0])
def test_mirrored_edges_cover_the_comp_with_the_reflection(scale):
    rng = np.random.default_rng(1)
    frame = rng.random((8, 12, 3)).astype(np.float32)
    wide = np.concatenate([frame, frame[:, ::-1]] * 2 + [frame], 1)
    tall = np.concatenate([wide, wide[::-1]] * 2 + [wide])  # the reflection drawn out by hand, two each way
    moved = dict(position=(0.8, 0.1), anchor=(0.5, 0.5), scale=(scale, scale))
    out, alpha = place(frame, (12, 8), mirror=True, **moved)
    by_hand, _ = place(tall, (12, 8), **moved)
    assert np.all(alpha == 1)
    np.testing.assert_allclose(out, by_hand, atol=1e-5)
    _, black = place(frame, (12, 8), **moved)
    assert (black.min() == 0) == (scale < 2)  # without it, nothing lies beyond the edge


def test_mirrored_edges_turn_with_the_layer():
    frame = np.linspace(0, 1, 40 * 40 * 3, dtype=np.float32).reshape(40, 40, 3)
    middle = dict(position=(0.5, 0.5), anchor=(0.5, 0.5), scale=(1.0, 1.0), rotation=45)
    turned, alpha = place(frame, (40, 40), mirror=True, **middle)
    plain, uncovered = place(frame, (40, 40), **middle)
    assert np.all(alpha > 0.999) and uncovered[0, 0, 0] == 0
    inside = uncovered[..., 0] == 1
    np.testing.assert_allclose(turned[inside], plain[inside], atol=1e-5)  # the layer itself is where it was


def test_an_added_layer_adds_its_light(cut_project):
    project = Project.load(cut_project)
    a, b = np.full((4, 6, 3), 0.3, np.float32), np.full((4, 6, 3), 0.45, np.float32)
    out, cover = composite_alpha([Laid(a, 1.0), Laid(b, 1.0, "add")], (6, 4), project)
    assert linear(project, out[0, 0, 0]) == pytest.approx(linear(project, 0.3) + linear(project, 0.45), rel=1e-4)
    assert np.all(cover == 1)
    half = np.full((4, 6, 1), 0.5, np.float32)
    out, _ = composite_alpha([Laid(a, 1.0), Laid(b * 0.5, half, "add")], (6, 4), project)
    assert linear(project, out[0, 0, 0]) == pytest.approx(linear(project, 0.3) + linear(project, 0.45) / 2, rel=1e-4)
    out, cover = composite_alpha([Laid(b * 0.5, half, "add")], (6, 4), project)  # over nothing it is the layer
    np.testing.assert_allclose(out / cover, b, atol=1e-5)
    assert np.all(cover == 0.5)


def test_an_added_page_takes_its_place_in_the_stack(cut_project):
    """A page of light over the footage and under a title: brighter than the footage alone,
    in the working space, with the title still on top."""
    (cut_project / "graphics" / "title.html").write_text(TITLE)
    (cut_project / "graphics" / "leak.html").write_text(
        "<!doctype html><style>html,body{margin:0;background:rgb(200,90,30)}</style>"
        "<script>window.renderAt=()=>{};window.ready=true</script>")
    comp = comp_json()
    comp["layers"][1]["grade"] = [{"op": "primary", "offset": -0.3}]  # the pattern is near white, too bright to add to
    page = lambda name, **more: {"id": name, "type": "graphics", "page": f"graphics/{name}.html", "space": "display",
                                 "start": "b:0", "out": "b:4", **more}
    put_comp(cut_project, comp | {"layers": [*comp["layers"], page("leak", blend="add"),
                                             page("title", params={"colour": "rgb(10, 250, 10)"})]})
    project = Project.load(cut_project)
    resolved = resolve(project, load_comp(project, "main"))
    assert {o.layer.id: o.top for o in resolved.overlays} == {"leak": False, "title": True}
    lit = frame_at(project, resolved, 20)
    put_comp(cut_project, comp | {"layers": [*comp["layers"], page("title", params={"colour": "rgb(10, 250, 10)"})]})
    plain = frame_at(project, resolve(project, load_comp(project, "main")), 20)
    outside = np.s_[62:, :, 0]  # clear of the title's two boxes
    assert np.all(lit[outside] >= plain[outside] - 1e-3) and lit[outside].mean() > plain[outside].mean() + 0.1
    np.testing.assert_allclose(lit[6:20, 8:40], plain[6:20, 8:40], atol=1e-6)  # the title's opaque box is untouched


def test_a_render_is_made_again_when_a_placed_style_changes(cut_project):
    """A style is a file of its own, so the comp file is the same: the picture is not."""
    project, _ = resolved_with(cut_project, [PUSH], styles=[{"style": "push", "at": "f:0"}])
    args = ["render", "main", "--preset", "web-h264", "--project", str(cut_project)]
    assert CliRunner().invoke(main, args).exit_code == 0
    again = json.loads(CliRunner().invoke(main, args).output)
    assert "unchanged" in again["picture"]  # nothing changed: the picture is reused
    before = picture(project, *read(project, "main"))
    put_style(cut_project, PUSH | {"tracks": {"scale": [{"at": "f:0", "v": 3.0}, {"at": "f:4", "v": 3.0}]}})
    status = json.loads(CliRunner().invoke(main, ["status", "--project", str(cut_project)]).output)
    assert status["renders"][0]["why_not"] == ["style push changed"]
    assert picture(project, *read(project, "main")) != before
    assert "picture" not in json.loads(CliRunner().invoke(main, args).output)  # rendered again


def test_a_style_in_a_layers_time_is_part_of_the_picture_too(cut_project):
    ramp = {"id": "ramp", "name": "Ramp", "tracks": {"speed": [{"at": "b:0", "v": 1.0}, {"at": "b:1", "v": 0.5}]}}
    project, _ = resolved_with(cut_project, [ramp], time={"style": "ramp", "at": "b:1"})
    before = picture(project, *read(project, "main"))
    put_style(cut_project, ramp | {"tracks": {"speed": [{"at": "b:0", "v": 1.0}, {"at": "b:1", "v": 0.7}]}})
    assert picture(project, *read(project, "main")) != before


@pytest.mark.parametrize("layer, message", [
    ({"styles": [{"style": "push", "at": "f:0"}]}, "a transform or a style that moves it"),
    ({"step": 2}, r"holds each picture \(step\)"),
    ({"blend": "add"}, "is added to what is under it"),
])
def test_fcpxml_refuses_what_it_cannot_carry(cut_project, layer, message):
    resolved_with(cut_project, [PUSH], **layer)
    refused = CliRunner().invoke(main, ["fcpxml", "main", "--project", str(cut_project)])
    with pytest.raises(AssertionError, match=message):
        raise refused.exception
