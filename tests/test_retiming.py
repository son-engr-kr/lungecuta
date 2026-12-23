"""How a comp frame picks its source (06-editing.md, Frames between frames): held steps, the footage's
own blur over the shutter, and frames made between two by flow."""
import itertools
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest
from click.testing import CliRunner

from clips import comp_json, put_comp
from lungecuta import color, compose as composing, flow, ops
from lungecuta.apple import pixels
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.compose import blended, captured, compose, frame_at, layer_frame, overlay_pages, raw_layers
from lungecuta.media import Project
from lungecuta.project import DEFAULT_COLOR as COLOR
from lungecuta.render import READ_AHEAD_BYTES, read_ahead

FOLD = flow.Fold(color.cpu_processor(COLOR.config, COLOR.working, COLOR.linear),
                 color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working))


def cut_with(project_dir, **layer):
    """One shot alone from frame 0, the clip's 70 frames at the comp's rate."""
    shot = {"id": "shot", "type": "footage", "media": "C0001", "start": "f:0", "out": "f:16", "source_start": "f:0"}
    comp = comp_json(end="f:16", markers=[], layers=[comp_json()["layers"][0] | {"out": "0.5s"}, shot | layer])
    del comp["beats"]  # half a second holds one beat, and a grid needs two
    if comp["layers"][1]["source_start"] is None:  # a remapped layer has none
        del comp["layers"][1]["source_start"]
    put_comp(project_dir, comp)
    project = Project.load(project_dir)
    resolved = resolve(project, load_comp(project, "main"))
    return project, resolved, resolved.cuts[0]


def shares(cut, frame):
    return {index: pytest.approx(weight) for index, weight in cut.samples(frame)}


def test_a_step_holds_each_picture_counted_from_the_layers_start(cut_project):
    _, _, cut = cut_with(cut_project, step=3, start="f:1", out="f:15")
    assert [cut.source_frame(f) for f in range(1, 11)] == [0, 0, 0, 3, 3, 3, 6, 6, 6, 9]
    # an in point later than the start: the layer comes on partway through a held picture
    _, _, trimmed = cut_with(cut_project, step=3, **{"in": "f:2"})
    assert [trimmed.source_frame(f) for f in range(2, 9)] == [0, 3, 3, 3, 6, 6, 6]


@pytest.mark.parametrize("step", [2, 3, 4])
@pytest.mark.parametrize("at", ["b:1", "b:2", "f:30"])
def test_a_split_leaves_held_pictures_as_they_were(cut_project, step, at):
    comp = comp_json()
    comp["layers"][1]["step"] = step
    put_comp(cut_project, comp)
    project = Project.load(cut_project)
    shows = lambda: {frame: cut.source_frame(frame) for cut in resolve(project, load_comp(project, "main")).cuts
                     for frame in range(cut.first, cut.end)}
    before = shows()
    ops.split(project, "main", "shot1", at)
    assert shows() == before


def test_a_step_does_not_reach_before_the_layer_under_a_dissolve(cut_project):
    _, _, cut = cut_with(cut_project, step=4, start="f:3", out="f:13")
    into_a_dissolve = replace(cut, first=1, cut_at=3)  # its handle begins two frames before its start
    assert [into_a_dissolve.held(f) for f in range(1, 8)] == [1, 1, 3, 3, 3, 3, 7]


def test_the_layers_own_movement_goes_on_through_a_step(cut_project):
    slide = {"position": {"keys": [{"t": "f:0", "v": [0.5, 0.5]}, {"t": "f:10", "v": [1.5, 0.5]}]}}
    project, resolved, cut = cut_with(cut_project, step=5, transform=slide)
    assert cut.source_frame(4) == 0
    assert cut.placement.at(4 * 23543520)[0][0] == pytest.approx(0.9)
    assert not np.array_equal(frame_at(project, resolved, 0), frame_at(project, resolved, 4))


def test_footage_blur_averages_the_frames_the_shutter_is_open_over(cut_project):
    fast = {"time": {"speed": 4}}
    _, _, cut = cut_with(cut_project, motion_blur={"shutter_deg": 180, "footage": True}, **fast)
    assert cut.samples(2) == [(8, 0.5), (9, 0.5)]  # half of the 4 source frames each comp frame spans
    _, _, cut = cut_with(cut_project, motion_blur={"shutter_deg": 270, "footage": True}, **fast)
    assert shares(cut, 1) == {4: 1 / 3, 5: 1 / 3, 6: 1 / 3}
    _, _, cut = cut_with(cut_project, motion_blur={"shutter_deg": 90, "footage": True}, time={"speed": 2})
    assert cut.samples(3) == [(6, 1.0)]  # open for half a source frame
    _, _, cut = cut_with(cut_project, motion_blur={"shutter_deg": 180}, **fast)
    assert cut.samples(2) == [(8, 1.0)]  # without `footage`, only the layer's own movement blurs


def test_footage_blur_follows_the_layers_retime(cut_project):
    blur = {"shutter_deg": 180, "footage": True}
    _, _, cut = cut_with(cut_project, motion_blur=blur, time={"speed": 4}, retime="nearest")
    assert shares(cut, 2) == {8: 0.25, 9: 0.5, 10: 0.25}  # a nearest frame is shown from half before it to half after
    _, _, cut = cut_with(cut_project, motion_blur=blur, time={"speed": 4}, retime="blend")
    # linear interpolation from 8 to 10: the hat of 8 and of 10 half covered, that of 9 whole
    assert shares(cut, 2) == {8: 0.25, 9: 0.5, 10: 0.25}
    _, _, cut = cut_with(cut_project, motion_blur=blur, time={"speed": 3}, retime="blend")
    assert sum(weight for _, weight in cut.samples(1)) == pytest.approx(1)
    assert shares(cut, 1) == {3: (1 / 2) / 1.5, 4: (1 - 1 / 8) / 1.5, 5: (1 / 8) / 1.5}


def test_footage_blur_over_a_step_opens_over_the_whole_held_picture(cut_project):
    """Step printing: a camera that exposes for longer and shows fewer pictures."""
    _, _, cut = cut_with(cut_project, step=4, motion_blur={"shutter_deg": 360, "footage": True})
    assert shares(cut, 6) == {4: 0.25, 5: 0.25, 6: 0.25, 7: 0.25}
    assert cut.samples(7) == cut.samples(4)


def test_samples_cap_the_frames_a_shutter_averages(cut_project):
    blur = {"shutter_deg": 360, "footage": True}
    _, _, cut = cut_with(cut_project, motion_blur=blur | {"samples": 2}, time={"speed": 4})
    assert cut.samples(1) == [(5, 0.5), (7, 0.5)]  # the middles of the shutter's two halves
    with pytest.raises(ValueError, match="samples are the footage's own blur"):
        cut_with(cut_project, motion_blur={"shutter_deg": 360, "samples": 2})
    with pytest.raises(ValueError, match="needs `samples` with retime flow"):
        cut_with(cut_project, motion_blur=blur, retime="flow")


def test_a_shutter_open_past_the_clips_end_is_refused(cut_project):
    with pytest.raises(AssertionError, match="needs source frame 70 of C0001, which has 70 frames"):
        cut_with(cut_project, source_start="f:7", time={"speed": 4}, motion_blur={"shutter_deg": 360, "footage": True})


def test_the_frames_averaged_are_averaged_in_linear_light(cut_project):
    project, resolved, cut = cut_with(cut_project, time={"speed": 4}, motion_blur={"shutter_deg": 360, "footage": True})
    _, sharp, _ = cut_with(cut_project)
    frames = [layer_frame(project, sharp.cuts[0], k).frame for k in (4, 5, 6, 7)]
    by_hand = blended(project, [(frame, 0.25) for frame in frames])
    np.testing.assert_allclose(layer_frame(project, cut, 1).frame, by_hand, atol=1e-6)


def test_a_ramps_moments_are_each_made_between_their_own_two_frames(cut_project):
    project, _, cut = cut_with(cut_project, time={"speed": 0.9}, retime="flow",
                               motion_blur={"shutter_deg": 360, "footage": True, "samples": 4})
    _, sharp, _ = cut_with(cut_project)
    source = lambda k: layer_frame(project, sharp.cuts[0], k).frame
    for index in (3, 5):
        assert len({below for below, _, _ in cut.tweens(index)}) == 2  # the shutter is open over a source frame
        one_by_one = [(next(flow.between(source(below), source(below + 1), [phase], FOLD)), weight)
                      for below, phase, weight in cut.tweens(index)]
        np.testing.assert_allclose(layer_frame(project, cut, index).frame, blended(project, one_by_one), atol=1 / 1023)


def every_frame(project, resolved):
    with overlay_pages(project, resolved, range(resolved.end)) as pages:
        return [compose(project, resolved, k, raws, captured(resolved, k, pages))
                for k, raws in enumerate(raw_layers(project, resolved))]


@pytest.mark.parametrize("layer", [
    {"time": {"speed": 0.4}, "retime": "blend"},
    {"time": {"speed": 3}, "motion_blur": {"shutter_deg": 300, "footage": True}},
    {"step": 3, "motion_blur": {"shutter_deg": 200, "footage": True}},
    {"time": {"speed": 0.4}, "retime": "flow"},
    {"time": {"speed": 1.6}, "retime": "flow", "motion_blur": {"shutter_deg": 180, "footage": True, "samples": 3}},
])
def test_one_pass_through_the_clip_gives_the_frames_seeks_give(cut_project, layer):
    """A render reads each clip once; stills and checks seek. Slow motion mixing two frames
    used to fall to a seek for every frame, since the later of the two comes back."""
    project, resolved, cut = cut_with(cut_project, **layer)
    assert cut.forwards
    # macOS now and then rounds a sample of a frame it makes to the next half float (bench/flow_check.py)
    apart = 1 / 1023 if layer.get("retime") == "flow" else 0
    for k, frame in enumerate(every_frame(project, resolved)):
        np.testing.assert_allclose(frame, frame_at(project, resolved, k), rtol=0, atol=apart)


def test_a_layer_played_backwards_is_not_read_in_one_pass(cut_project):
    _, _, cut = cut_with(cut_project, source_start=None, time={"remap": [{"t": "f:0", "v": "f:40"}, {"t": "f:16", "v": "f:8"}]},
                         motion_blur={"shutter_deg": 180, "footage": True})
    assert not cut.forwards
    assert cut.exposed(2) == (Fraction(35), Fraction(36))  # from frame 36 back to where the shutter closes
    assert cut.samples(2) == [(35, 1.0)]


def test_flow_makes_the_frame_between_two(cut_project):
    """A soft bump moving 8 pixels between two frames: halfway, it has moved 4."""
    xs = np.arange(256, dtype=np.float32)
    ys = np.arange(144, dtype=np.float32)[:, None]
    bump = lambda x: np.repeat((0.2 + 0.5 * np.exp(-((xs - x) ** 2 + (ys - 72) ** 2) / 200))[..., None], 3, 2)
    middle, = flow.between(bump(100), bump(108), [0.5], FOLD)
    mixed = (bump(100) + bump(108)) / 2
    error = lambda frame: float(np.abs(frame - bump(104)).max())
    assert error(middle) < error(mixed) / 3
    row = middle[72, :, 0] - 0.2
    assert float((row * xs).sum() / row.sum()) == pytest.approx(104, abs=0.5)
    again = list(flow.between(bump(100), bump(108), [0.25, 0.5, 0.75], FOLD))  # and among others, the same
    np.testing.assert_allclose(again[1], middle, rtol=0, atol=2 ** -11)
    assert [round(float(((frame[72, :, 0] - 0.2) * xs).sum() / (frame[72, :, 0] - 0.2).sum())) for frame in again] == [102, 104, 106]


class AsTheyAre:
    """Frames given to macOS without folding their dark side."""

    def __call__(self, frame):
        return frame

    undo = __call__


@pytest.mark.parametrize("sources", [(8, 9), (8, 8)])
def test_flow_makes_the_same_frame_whatever_it_made_before(cut_project, sources):
    """A session of macOS's keeps something of the first pictures it was given: after a flat one, these
    pairs came out hundreds of ten-bit codes from the frames it makes of them alone."""
    project, resolved, _ = cut_with(cut_project)
    pair = [layer_frame(project, resolved.cuts[0], k).frame for k in sources]
    assert pair[0].min() < -10  # the clip's saturated colours lie far outside the working space
    alone, = flow.between(*pair, [0.9067], FOLD)
    flat = np.full_like(alone, 0.3)
    list(flow.between(flat, flat, [0.5], FOLD))
    after, = flow.between(*pair, [0.9067], FOLD)
    assert np.abs(FOLD(after) - FOLD(alone)).max() * 1023 < 0.5  # as they came from macOS, in half floats


def lights(moved):
    """Three lights of one S-Gamut3.Cine primary each, near the most S-Log3 holds, on a dark ground."""
    y, x = np.mgrid[0:270, 0:480]
    codes = np.full((270, 480, 3), 0.2, np.float32) + 0.05 * np.sin((x - 4 * moved) / 25)[..., None]
    for across, down, primary in ((100, 70, 2), (300, 135, 0), (170, 200, 1)):
        lit = np.clip(1.5 - np.hypot((x - across - 12 * moved) / 40, (y - down) / 10), 0, 1)[..., None]
        colour = np.full(3, 95 / 1023)
        colour[primary] = 0.94
        codes = codes * (1 - lit) + colour * lit
    codes = np.ascontiguousarray(codes, np.float32)
    color.apply(color.input_processor(COLOR, "S-Log3 S-Gamut3.Cine"), codes)
    return codes


def test_flow_keeps_a_bright_saturated_light_whole():
    """Its codes are far under black in the other channels, and given those macOS tears the picture around it."""
    def shown(frame):
        frame = np.ascontiguousarray(frame.copy())
        color.apply(color.view_processor(COLOR.config, COLOR.working, COLOR.display, COLOR.view), frame)
        return np.clip(frame, 0, 1)

    before, real, after = (lights(moved) for moved in (0, 0.5, 1))
    assert before.min() < -3
    torn = lambda fold: int((np.abs(shown(*flow.between(before, after, [0.5], fold)) - shown(real)).max(-1) > 0.1).sum())
    assert torn(FOLD) * 10 < torn(AsTheyAre())


def test_the_dark_side_is_folded_about_black_and_back():
    def grey(light):
        codes = np.full((1, 1, 3), light, np.float32)
        color.apply(color.cpu_processor(COLOR.config, COLOR.linear, COLOR.working), codes)
        return codes[0, 0]

    for light in (0.001, 0.05, 1.0, 5.0):
        np.testing.assert_allclose(FOLD(grey(-light)), 2 * FOLD.black - grey(light), atol=1e-6)
        np.testing.assert_array_equal(FOLD(grey(light)), grey(light))
    codes = np.linspace(-45, 1.2, 3 * 5000, dtype=np.float32).reshape(50, 100, 3)
    kept = codes.copy()
    folded = FOLD(codes)
    np.testing.assert_array_equal(codes, kept)  # the frame is somebody else's too
    assert folded.min() > -0.7 and (np.diff(folded.ravel()) > 0).all()
    np.testing.assert_allclose(FOLD.undo(folded), codes, rtol=2e-5, atol=1e-6)


def test_a_linear_working_space_is_not_folded():
    fold = flow.Fold(*[color.cpu_processor(COLOR.config, COLOR.linear, COLOR.linear)] * 2)
    codes = np.linspace(-3, 3, 300, dtype=np.float32).reshape(10, 10, 3)
    np.testing.assert_allclose(fold(codes), codes, atol=1e-7)


@pytest.mark.parametrize("speed", [1 / 6, 1 / 7, 1 / 12, 2 / 15])
def test_flow_takes_a_moment_a_hair_before_a_frame_as_that_frame(cut_project, speed):
    # six frames at a sixth of the speed end at 0.99999999999 of a frame, which is 1 as macOS holds it
    _, _, cut = cut_with(cut_project, retime="flow", time={"speed": speed})
    made = [piece for frame in range(cut.first, cut.end) for piece in cut.tweens(frame)]
    assert all(np.float32(phase) < 1 for _, phase, _ in made)
    assert sum(phase == 0 for _, phase, _ in made) >= 2  # the first, and one a whole number of frames in


@pytest.mark.parametrize("wrong, makings", [({}, 2), ({1: 0.1}, 3), ({2: 0.1}, 4), ({1: np.inf}, 3), ({1: np.inf, 2: np.inf}, 4)])
def test_a_frame_is_kept_once_it_was_made_twice_in_a_row_alike(monkeypatch, wrong, makings):
    """On a busy GPU macOS now and then makes a frame wrong as a whole, and right when asked again."""
    real, done = flow.Session.make, []

    def make(self, given, made, phases):
        rows = real(self, given, made, phases)
        done.append(phases)
        with pixels(made[0], np.float16, 4, write=True) as out:
            out[..., :3] += wrong.get(len(done), 0)
        rows[0] += wrong.get(len(done), 0)
        return rows

    ramp = np.linspace(0.1, 0.6, 256, dtype=np.float32)[None, :, None].repeat(144, 0).repeat(3, 2)
    right = list(flow.between(ramp, ramp, [0.25, 0.75], FOLD))
    monkeypatch.setattr(flow.Session, "make", make)
    for frame, expected in zip(flow.between(ramp, ramp, [0.25, 0.75], FOLD), right, strict=True):
        np.testing.assert_allclose(frame, expected, rtol=0, atol=2 ** -10)
    assert len(done) == makings


def test_a_frame_made_otherwise_every_time_is_refused(monkeypatch):
    makings = itertools.count()
    monkeypatch.setattr(flow.Session, "make", lambda self, given, made, phases: np.full((1, 2, 2, 3), next(makings) / 10))
    ramp = np.linspace(0.1, 0.6, 256, dtype=np.float32)[None, :, None].repeat(144, 0).repeat(3, 2)
    with pytest.raises(AssertionError, match="otherwise each of 6 times"):
        list(flow.between(ramp, ramp, [0.5], FOLD))


def test_few_frames_are_made_at_once_and_the_others_wait_with_nothing_read(cut_project, monkeypatch):
    """A render asks from as many threads as there are cores, and at 3840x2160 a frame that waits for a
    session with its pictures in hand holds half a gigabyte."""
    _, _, cut = cut_with(cut_project, time={"speed": 0.5}, retime="flow")
    reading, go_on = [], threading.Event()

    def between(before, after, phases, fold):
        assert go_on.wait(30)
        yield from [before] * len(phases)

    def sources(index):
        for _ in cut.samples(index):
            reading.append(index)
            yield np.zeros((2, 2, 3), np.float32)

    monkeypatch.setattr(flow, "between", between)
    odd = range(1, 16, 2)  # at half the speed every other frame is made between two
    with ThreadPoolExecutor(len(odd)) as pool:
        made = [pool.submit(lambda index: list(flow.tweened(cut, index, sources(index), FOLD)), index) for index in odd]
        until = time.monotonic() + 30
        while len(set(reading)) < flow.MAKING and time.monotonic() < until:
            time.sleep(0.01)
        time.sleep(0.2)
        waiting = len(set(reading))
        go_on.set()
        assert waiting == flow.MAKING and all(len(frames.result()) == 1 for frames in made)


@pytest.mark.parametrize("room, at_once", [(0, 1), (3, 2), (4, 3), (100, 3)])
def test_as_many_sessions_work_at_once_as_the_memory_has_room_for(monkeypatch, room, at_once):
    """`room` is how many sessions fit in the share of the memory, the one started ahead among them."""
    size, most, working, count = (640, 360), [], [], threading.Lock()

    class Made:
        def __init__(self, size):
            pass

        def __enter__(self):
            with count:
                working.append(self)
                most.append(len(working))
            return self

        def __exit__(self, *_):
            with count:
                working.remove(self)

    monkeypatch.setattr(flow, "Session", Made)
    monkeypatch.setattr(flow, "_NEXT", {})
    monkeypatch.setattr(flow, "SHARE", room * flow.takes(size))

    def use(_):
        with flow._session(size):
            time.sleep(0.02)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(use, range(24)))
    assert max(most) == at_once and not working and not flow._AT_WORK


def test_a_frame_that_fails_gives_its_place_back(cut_project, monkeypatch):
    """One that kept it would leave the others waiting for ever, and a render hanging in place of its error."""
    project, _, cut = cut_with(cut_project, time={"speed": 0.5}, retime="flow")
    whole, failed, made = composing.blended, [], []
    monkeypatch.setattr(flow, "_FRAMES", threading.BoundedSemaphore(flow.MAKING))
    monkeypatch.setattr(flow, "_AT_WORK", [])

    def broken(project, frames, threads=None):
        next(iter(frames))
        raise RuntimeError("no room for the sum")

    def one_after_another():
        monkeypatch.setattr(composing, "blended", broken)
        for _ in range(flow.MAKING + 1):
            try:
                layer_frame(project, cut, 5)
            except RuntimeError as error:
                failed.append(error)  # with everything it was holding, as a render's futures keep it
        monkeypatch.setattr(composing, "blended", whole)
        made.append(layer_frame(project, cut, 5))

    thread = threading.Thread(target=one_after_another, daemon=True)  # which may never end, and must not keep the tests
    thread.start()
    thread.join(120)
    assert len(failed) == flow.MAKING + 1 and len(made) == 1


def test_an_older_macos_is_told_what_to_use_instead(monkeypatch):
    monkeypatch.setattr("lungecuta.apple.macos", lambda: (14, 5))
    with pytest.raises(AssertionError, match="retime flow needs macOS 15.4 or later, and this is 14.5; retime blend mixes"):
        flow.Session((256, 144))


def test_flow_keeps_codes_outside_the_display_range(cut_project):
    ramp = np.linspace(-0.2, 1.6, 256, dtype=np.float32)[None, :, None].repeat(144, 0).repeat(3, 2)
    out, = flow.between(ramp, ramp, [0.5], FOLD)
    assert out.min() < -0.15 and out.max() > 1.55


def test_flow_shows_a_source_frame_where_a_moment_lands_on_one(cut_project):
    project, resolved, cut = cut_with(cut_project, time={"speed": 0.5}, retime="flow")
    assert cut.tweens(4) == [(2, 0.0, 1.0)] and cut.tweens(5) == [(2, 0.5, 1.0)]
    assert cut.samples(5) == [(2, 0.5), (3, 0.5)]
    _, plain, _ = cut_with(cut_project)
    np.testing.assert_array_equal(frame_at(project, resolved, 4), frame_at(project, plain, 2))


def test_a_flowed_comp_renders_verifies_and_goes_to_fcpxml(cut_project):
    cut_with(cut_project, time={"speed": 0.4}, retime="flow")
    args = ["--project", str(cut_project)]
    rendered = CliRunner().invoke(main, ["render", "main", "--preset", "master-prores-hq", *args])
    assert rendered.exit_code == 0, rendered.output
    printed = json.loads(rendered.output)
    versions = json.loads(open(printed["manifest"]).read())["versions"]
    assert "macos" in versions  # what made its frames
    checked = CliRunner().invoke(main, ["verify", printed["file"], "--comp", "main", "--preset", "master-prores-hq", *args])
    assert checked.exit_code == 0, checked.output
    exported = json.loads(CliRunner().invoke(main, ["fcpxml", "main", *args]).output)
    assert 'frameSampling="optical-flow"' in open(exported["fcpxml"]).read()


def test_a_render_reads_less_ahead_when_a_frame_needs_much_footage(cut_project):
    _, plain, _ = cut_with(cut_project)
    assert read_ahead(plain, 8) == 16
    _, heavy, cut = cut_with(cut_project, time={"speed": 4}, motion_blur={"shutter_deg": 360, "footage": True})
    video = cut.record.probe.video
    large = video.model_copy(update={"size": (128 * 300, 72 * 300)})
    record = cut.record.model_copy(update={"probe": cut.record.probe.model_copy(update={"video": large})})
    huge = replace(heavy, cuts=[replace(cut, record=record)])
    raw = 4 * (128 * 300) * (72 * 300) * 2 * 2  # four frames of 10-bit 4:2:2, two bytes a sample
    assert read_ahead(huge, 8) == max(1, READ_AHEAD_BYTES // raw) == 1


def test_verify_accepts_a_cut_between_two_frames_that_are_the_same(cut_project):
    """A layer masked to nothing at its cut is black on both sides of it."""
    masks = [{"shape": "rectangle", "size": [1.0, 1.0], "invert": True}]
    cut_with(cut_project, start="f:4", out="f:12", masks=masks)
    args = ["--project", str(cut_project)]
    rendered = json.loads(CliRunner().invoke(main, ["render", "main", "--preset", "master-prores-hq", *args]).output)
    checked = CliRunner().invoke(main, ["verify", rendered["file"], "--comp", "main", "--preset", "master-prores-hq", *args])
    assert checked.exit_code == 0, checked.output
