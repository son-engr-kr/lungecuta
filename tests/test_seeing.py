"""A frame as numbers (src/lungecuta/seeing.py): its light and colour in L*a*b*, how it moved,
what is in it, and how like another it is."""
import numpy as np
import pytest

from lungecuta import seeing
from lungecuta.flash import luminance_processor
from lungecuta.geometry import area_resize
from lungecuta.project import DEFAULT_COLOR
from lungecuta.seeing import Box, Seen, aligned_change, apart_enough, detail, feature_print, lab, look_at, looks, moved, numbers, size_of
from test_mattes import drawn_apple

LIGHT = luminance_processor(DEFAULT_COLOR.config, DEFAULT_COLOR.display, DEFAULT_COLOR.view)


def flat(*rgb):
    return np.broadcast_to(np.array(rgb, np.float32), (4, 6, 3)).copy()


def field(shift=(0.0, 0.0), size=(320, 180), seed=3):
    """A cloudy picture with a photograph's spectrum (its amplitude falling with frequency),
    L* 0 to 100, its content moved right and down by `shift` pixels (quarters of one)."""
    height, width = 880, 1440
    across, down = np.fft.rfftfreq(width)[None], np.fft.fftfreq(height)[:, None]
    turns = np.exp(2j * np.pi * np.random.default_rng(seed).random((height, width // 2 + 1)))
    big = np.fft.irfft2(turns / np.maximum(np.hypot(across, down), 1 / width), s=(height, width))
    big = (100 * (big - big.min()) / np.ptp(big)).astype(np.float32)[..., None]
    x, y = 80 - round(shift[0] * 4), 80 - round(shift[1] * 4)  # there is room for 20 pixels either way
    return area_resize(np.ascontiguousarray(big[y:y + size[1] * 4, x:x + size[0] * 4]), size)[..., 0]


@pytest.mark.parametrize("rgb, expected", [
    ((1, 1, 1), (100, 0, 0)), ((0, 0, 0), (0, 0, 0)),
    ((1, 0, 0), (53.24, 80.09, 67.20)), ((0, 0, 1), (32.30, 79.19, -107.86))])  # the BT.709 primaries under D65
def test_a_colour_in_lab_is_against_the_displays_own_white(rgb, expected):
    np.testing.assert_allclose(lab(flat(*rgb), LIGHT)[0, 0], expected, atol=0.05)


def test_a_moved_picture_is_followed_to_a_part_of_a_pixel():
    before = field()
    for shift in ((6.0, 0.0), (-11.5, 3.25), (0.0, -7.75)):
        after = field(shift)
        right, down, sure = moved(before, after)
        assert right * 320 == pytest.approx(shift[0], abs=0.3) and down * 180 == pytest.approx(shift[1], abs=0.3)
        assert sure > seeing.SURE
        # what is left once the movement is taken back is a fraction of what changed on the spot
        assert aligned_change(before, after, (right, down)) < 0.35 * aligned_change(before, after, (0.0, 0.0))
    assert moved(before, field(seed=9))[2] < seeing.SURE  # another picture did not come from this one


def test_a_soft_frame_has_less_detail():
    sharp = field()
    soft = np.mean([np.roll(sharp, (y, x), (0, 1)) for x in range(-2, 3) for y in range(-2, 3)], axis=0)
    assert detail(soft) < 0.5 * detail(sharp)


def test_frames_become_numbers_in_pairs():
    grey = lambda lightness: np.stack([lightness, np.zeros_like(lightness), np.zeros_like(lightness)], -1).astype(np.float32)
    still, there, lighter = grey(field()), grey(field((8, 0))), grey(field((8, 0)) + 10)
    found = numbers([(0.0, still), (0.04, there), (0.08, lighter)])
    assert found.at.tolist() == [0.0, 0.04, 0.08]
    assert found.right[0] == found.change[0] == 0  # nothing comes before the first
    assert found.right[1] * 320 == pytest.approx(8, abs=0.3) and found.change[1] < 3
    assert found.change[2] == pytest.approx(10, abs=0.5) and found.light[2] - found.light[1] == pytest.approx(10, abs=0.1)
    down = numbers([(0.0, still), (0.04, grey(field((0, 9))))])
    assert down.down[1] * 320 == pytest.approx(9, abs=0.4)  # in frame widths, as `right` is


def test_looks_reads_dark_and_bright_ends():
    picture = np.zeros((10, 100, 3), np.float32)
    picture[..., 0] = np.arange(100)
    picture[..., 1] = 3
    picture[..., 2] = 4
    found = looks(picture)
    assert found["light"] == pytest.approx(49.5)
    assert found["dark"] == pytest.approx(9.9) and found["bright"] == pytest.approx(89.1)  # its tenth from either end
    assert found["chroma"] == pytest.approx(5) and (found["red"], found["yellow"]) == (3, 4)


@pytest.mark.parametrize("rate, measured", [(24, 24), (25, 25), (30, 30), (30000 / 1001, 30), (48, 24), (50, 25), (60, 30), (120, 30)])
def test_a_quick_video_is_measured_no_oftener_than_one_at_thirty(rate, measured):
    last, count = None, 0
    for k in range(round(rate * 10)):
        if apart_enough(k / rate, last):
            last, count = k / rate, count + 1
    assert count == pytest.approx(measured * 10, abs=1)


def test_a_shot_is_as_close_as_its_largest_face():
    seen = lambda *heights: Seen(faces=[Box(0, 0, 0.1, h) for h in heights], people=[], things=[], attention=None, eye=(0.5, 0.5), pull=0)
    assert [size_of(seen(*h)) for h in ((0.4, 0.1), (0.2,), (0.05,), ())] == ["close", "medium", "wide", "none"]


def test_the_main_subject_is_a_face_before_a_person_before_a_thing():
    face, person, thing, eyes = Box(0, 0, 0.1, 0.1), Box(0, 0, 0.3, 0.9), Box(0, 0, 0.9, 0.9), Box(0.4, 0.4, 0.6, 0.6)
    make = lambda **found: Seen(**({"faces": [], "people": [], "things": [], "attention": eyes, "eye": (0.5, 0.5), "pull": 0.5} | found))
    assert make(faces=[face], people=[person], things=[thing]).main() == ("face", face)
    assert make(people=[person], things=[thing]).main() == ("person", person)
    assert make(things=[thing]).main() == ("thing", thing) and make().main() == ("attention", eyes)
    assert make(attention=None).main() is None


def test_macos_finds_the_apple_and_where_the_eye_goes():
    seen = look_at(drawn_apple())
    assert not seen.faces and seen.things
    thing, (x, y) = seen.things[0], seen.eye
    assert thing.left < 0.5 < thing.right and 0.1 < thing.area < 0.6
    assert thing.left - 0.1 < x < thing.right + 0.1 and thing.top - 0.1 < y < thing.bottom + 0.1 and 0 < seen.pull <= 1


def test_a_feature_print_tells_one_picture_from_another():
    apple = drawn_apple()
    lines = np.where(np.mgrid[0:360, 0:480][0] // 20 % 2, 0.9, 0.1)[..., None].repeat(3, -1).astype(np.float32)
    one, nudged, other = feature_print(apple), feature_print(np.roll(apple, 12, 1)), feature_print(lines)
    apart = lambda a, b: float(np.linalg.norm(a - b))
    assert np.linalg.norm(one) == pytest.approx(1, abs=0.01) and apart(one, feature_print(apple)) == 0
    assert apart(one, nudged) < 0.5 * apart(one, other)
