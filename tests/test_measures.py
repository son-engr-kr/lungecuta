"""An edit as numbers (src/lungecuta/measures.py): its pace, its cuts against the music, its shape."""
import numpy as np
import pytest

from lungecuta.measures import Edit, across, equal_run, measure, moves, on_beats, pace, parts, together
from lungecuta.seeing import Numbers

RATE = 48000


def edit(lengths, *, rate=24, beats=(), downbeats=(), signal=None, end=None, **frames):
    """An edit of shots of `lengths` seconds, its frames' numbers given by name (0 when not)."""
    seconds = float(sum(lengths))
    whole = seconds if end is None else end
    at = np.arange(round(whole * rate)) / rate
    given = {name: np.zeros_like(at) for name in Numbers._fields} | {"at": at, "sure": np.ones_like(at)}
    given |= {name: np.broadcast_to(np.asarray(value, float), at.shape) for name, value in frames.items()}
    starts = [0.0, *np.cumsum(lengths)[:-1].tolist()]
    return Edit(whole, starts, Numbers(**given), list(beats), list(downbeats), signal, RATE, None if end is None else seconds)


def test_pace_says_how_long_and_how_varied():
    found = pace(edit([1, 1, 1, 1, 1, 3]))
    assert found["shots"] == 6 and found["usual"] == 1 and found["longest"] == 3
    assert found["varied"] == pytest.approx(np.log2([1, 1, 1, 1, 1, 3]).std(), abs=0.01)
    assert found["cuts_a_minute"] == 37.5 and found["equal_in_a_row"] == {"shots": 5, "from": 0.0, "each": 1.0}
    assert "waves" not in found  # too few to say
    assert pace(edit([2] * 8))["varied"] == 0 and pace(edit([1, 4] * 4))["varied"] == 1
    assert pace(edit([2, 2, 2, 2, 2, 1, 1, 4, 4]))["varied"] > 0.6  # most alike, and not flat


def test_waves_are_long_after_long():
    assert pace(edit([1, 1.1, 0.9, 1, 3, 3.2, 2.9, 3.1]))["waves"] > 0.4
    assert pace(edit([1, 3, 1.1, 2.9, 0.9, 3.1, 1, 3]))["waves"] < -0.8


def test_an_equal_run_allows_for_a_frame():
    frame = 1 / 24
    assert equal_run(np.array([2, 0.5, 0.5 + frame, 0.5, 0.5 - frame, 1])) == (1, 4)
    assert equal_run(np.array([1.0, 2.0, 3.0])) == (0, 1)


def test_black_after_the_last_shot_is_not_part_of_it():
    held = edit([2, 2], end=7.0)
    assert held.lengths.tolist() == [2, 2] and held.ends == [2, 4] and pace(held)["longest"] == 2


def test_cuts_are_held_against_the_beats():
    beats = [0.5 * k for k in range(20)]
    # cuts at 1, 2, 3 (on the beat), 4.04 (40 ms late: on it), 5.25 (between two)
    found = on_beats(edit([1, 1, 1, 1.04, 1.21, 1.75], beats=beats, downbeats=beats[::4]))
    assert found["tempo"] == 120 and found["cuts_in_music"] == 5 and found["on_beat"] == 0.8
    assert found["by_chance"] == pytest.approx(2 * 0.07 / 0.5, abs=0.01)
    assert found["early_ms"] == 0 and found["on_first_of_bar"] == 0.5  # 2 and 4.04 of the four
    assert found["shots_by_beats"][0] == {"beats": 2.0, "shots": 4}
    assert found["usual_shot_in_beats"] == pytest.approx(2, abs=0.1)
    late = on_beats(edit([1.02, 1, 1, 1], beats=beats, downbeats=beats[::4]))
    assert late["early_ms"] == -20


def test_a_cut_on_every_beat_is_counted():
    beats = [0.5 * k for k in range(24)]
    found = on_beats(edit([1.0] + [0.5] * 10 + [4], beats=beats, downbeats=beats[::4]))
    assert found["beats_in_a_row_cut_on"] == {"beats": 11, "from": 1.0}


def test_music_without_a_beat_is_not_measured():
    assert on_beats(edit([1, 1])) is None and on_beats(edit([1, 1], beats=[0, 0.5, 1])) is None


def loud(levels, seconds):
    """A tone in equal stretches at `levels` dBFS (RMS)."""
    each = round(seconds * RATE / len(levels))
    t = np.arange(each) / RATE
    tone = np.sqrt(2) * np.sin(2 * np.pi * 220 * t)
    return np.concatenate([tone * 10 ** (level / 20) for level in levels])[:, None].repeat(2, 1).astype(np.float32)


def test_the_parts_show_cutting_beside_loudness():
    slow_then_quick, quiet, loudly = [6, 6, 6] + [0.5] * 36, [-30] * 3, [-12] * 3
    shape = parts(edit(slow_then_quick, signal=loud(quiet + loudly, 36), light=50))
    assert len(shape) == 6 and shape[0]["cuts_a_minute"] == 10 and shape[5]["cuts_a_minute"] == 120
    assert shape[0]["level"] == pytest.approx(-30, abs=0.1) and shape[5]["level"] == pytest.approx(-12, abs=0.1)
    assert together(shape) == pytest.approx(1, abs=0.01)
    assert together(parts(edit(slow_then_quick, signal=loud(loudly + quiet, 36)))) == pytest.approx(-1, abs=0.01)


def test_the_cutting_is_held_against_the_sound_only_where_both_change():
    slow_then_quick = [6, 6, 6] + [0.5] * 36
    assert together(parts(edit([1] * 36, signal=loud([-30] * 3 + [-12] * 3, 36)))) is None  # one pace all through
    assert together(parts(edit(slow_then_quick, signal=loud([-20, -20.5, -21, -21, -20.5, -22], 36)))) is None  # one level, as heard
    assert together(parts(edit([6, 6] + [0.5] * 24, signal=loud([-30, -30, -12, -12], 24)))) is None  # four parts say nothing


def test_what_jumps_at_a_cut():
    first = np.arange(48) < 24
    found = across(edit([1, 1], light=np.where(first, 20, 60), red=np.where(first, 0, 3), yellow=np.where(first, 0, 4)))
    assert found == [{"light": 40.0, "colour": 5.0}]


def test_a_cut_is_not_movement():
    change = np.full(48, 1.0)
    change[24] = 60.0  # the cut
    cut = edit([1, 1], change=change)
    assert moves(cut, 0.95, 1.05) == 1.0 and not cut.running[0] and not cut.running[24] and cut.running.sum() == 46


def test_an_edit_is_measured_whole():
    beats = [0.5 * k for k in range(16)]
    found = measure(edit([2, 2, 1, 3], light=np.linspace(0, 100, 192), signal=loud([-20], 8), beats=beats, downbeats=beats[::4],
                         right=0.01, chroma=12, change=2))
    assert set(found) == {"seconds", "pace", "music", "light", "colour", "movement", "sound", "opening", "ending", "parts"}
    assert found["opening"] == {"first_cut": 2.0, "shots_in_3s": 2, "first_frame_light": 0.0, "moves_in_first_second": 2.0}
    assert found["ending"]["last_shot"] == 3 and found["ending"]["last_frame_light"] == 100
    assert found["ending"]["level_at_the_end"] == pytest.approx(-20, abs=0.2)
    assert found["movement"]["camera"] == pytest.approx(0.24, abs=0.001) and found["colour"]["strength"] == 12
    silent = measure(edit([2, 2]))
    assert silent["sound"] is None and silent["music"] is None and silent["ending"]["level_at_the_end"] is None
    assert measure(edit([3]))["opening"]["first_cut"] is None  # one shot, no cut


def test_silence_has_no_level():
    assert measure(edit([1, 1], signal=np.zeros((2 * RATE, 2), np.float32)))["sound"]["lufs"] is None
