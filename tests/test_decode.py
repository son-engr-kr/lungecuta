"""Y'CbCr to R'G'B' as lungecuta does it: the decoder's own planes, chroma brought to every pixel
by linear interpolation where the stream says it sits, then ITU-T H.273 V4; and which frame a
decode from a seek gives for each frame number."""
import hashlib
import subprocess
from fractions import Fraction

import numpy as np
import pytest

from lungecuta.decode import KR_KB, Layout, frame_rgb, raw_span, read_raw, seek_seconds, seek_ticks, to_rgb, upsample
from lungecuta.tools import tool

from clips import SIZE, paced_clip


def codes(y, cb, cr):
    return (np.full((1, 1), y, np.float32), np.full((1, 1), cb, np.float32), np.full((1, 1), cr, np.float32))


def test_the_layout_comes_from_the_pixel_format():
    assert Layout.of("yuv422p10le") == Layout(10, 2, 1, False)
    assert Layout.of("yuva444p12le") == Layout(12, 1, 1, True)
    assert Layout.of("yuv420p") == Layout(8, 2, 2, False)
    assert Layout.of("yuv422p10le").frame_bytes((8, 2)) == (8 * 2 + 2 * 4 * 2) * 2
    with pytest.raises(AssertionError):
        Layout.of("nv12")


@pytest.mark.parametrize("bits", [8, 10, 12])
def test_limited_range_black_and_white_are_0_and_1(bits):
    step = 1 << (bits - 8)
    black = to_rgb(*codes(16 * step, 128 * step, 128 * step), bits=bits, matrix="bt709", range_="limited")
    white = to_rgb(*codes(235 * step, 128 * step, 128 * step), bits=bits, matrix="bt709", range_="limited")
    np.testing.assert_allclose(black.ravel(), 0, atol=1e-7)
    np.testing.assert_allclose(white.ravel(), 1, atol=1e-6)


def test_full_range_divides_by_2n_minus_1():
    np.testing.assert_allclose(to_rgb(*codes(1023, 512, 512), bits=10, matrix="bt709", range_="full").ravel(), 1, atol=1e-6)
    np.testing.assert_allclose(to_rgb(*codes(512, 512, 512), bits=10, matrix="bt709", range_="full").ravel(),
                               512 / 1023, atol=1e-6)


@pytest.mark.parametrize("matrix", ["bt709", "bt2020nc"])
def test_the_matrix_inverts_equations_45_to_47(matrix):
    kr, kb = KR_KB[matrix]
    rgb = np.array([0.8, 0.3, 0.1])
    y = kr * rgb[0] + (1 - kr - kb) * rgb[1] + kb * rgb[2]
    pb, pr = 0.5 * (rgb[2] - y) / (1 - kb), 0.5 * (rgb[0] - y) / (1 - kr)
    out = to_rgb(*codes(4 * (219 * y + 16), 4 * (224 * pb + 128), 4 * (224 * pr + 128)), bits=10, matrix=matrix,
                 range_="limited")
    np.testing.assert_allclose(out.ravel(), rgb, atol=1e-5)


def test_footroom_and_headroom_are_kept():
    assert to_rgb(*codes(4, 512, 512), bits=10, matrix="bt709", range_="limited").max() < 0
    assert to_rgb(*codes(1019, 512, 512), bits=10, matrix="bt709", range_="limited").min() > 1


def test_co_sited_4_2_2_chroma_keeps_its_samples_and_averages_between():
    chroma = np.array([[100.0, 200.0, 300.0]], np.float32)
    out = upsample(chroma, Layout.of("yuv422p10le"), "left")
    assert out.tolist() == [[100, 150, 200, 250, 300, 300]]


def test_centred_chroma_is_interpolated_at_quarter_places():
    chroma = np.array([[100.0, 200.0]], np.float32)
    out = upsample(chroma, Layout.of("yuv422p10le"), "center")
    assert out.tolist() == [[100, 125, 175, 200]]


def test_4_2_0_chroma_left_sits_between_rows():
    chroma = np.array([[0.0], [100.0]], np.float32)
    out = upsample(chroma, Layout.of("yuv420p"), "left")
    assert out[:, 0].tolist() == [0, 25, 75, 100]


def test_flat_chroma_stays_flat_and_444_is_untouched():
    flat = np.full((4, 8), 321.0, np.float32)
    assert np.all(upsample(flat, Layout.of("yuv420p10le"), "topleft") == 321.0)
    full = np.arange(12, dtype=np.float32).reshape(3, 4)
    assert upsample(full, Layout.of("yuv444p10le"), "unspecified") is full


def test_a_stream_that_does_not_say_where_its_chroma_sits_is_not_guessed():
    with pytest.raises(AssertionError, match="does not say where its chroma samples sit"):
        upsample(np.zeros((2, 2), np.float32), Layout.of("yuv422p10le"), "unspecified")


def test_ffmpeg_hands_over_the_decoders_planes_unchanged(tmp_path):
    """Raw output in the stream's own pixel format is the decoded frame: its md5 is the
    framemd5 ffmpeg itself reports."""
    clip = tmp_path / "c.mp4"
    subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x36:rate=25", "-frames:v", "2",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv422p10le", str(clip)], check=True)
    framemd5 = [line.rsplit(",", 1)[-1].strip() for line in subprocess.run(
        [tool("ffmpeg"), "-v", "error", "-i", str(clip), "-f", "framemd5", "-"], capture_output=True, text=True,
        check=True).stdout.splitlines() if line and not line.startswith("#")]
    raw = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(clip), "-f", "rawvideo", "-pix_fmt", "yuv422p10le", "-"],
                         capture_output=True, check=True).stdout
    size = Layout.of("yuv422p10le").frame_bytes((64, 36))
    assert [hashlib.md5(raw[k * size:(k + 1) * size]).hexdigest() for k in range(2)] == framemd5
    frame = frame_rgb(raw[:size], (64, 36), pix_fmt="yuv422p10le", chroma_location="left", matrix="bt709",
                      range_="limited")
    assert frame.shape == (36, 64, 3) and frame.dtype == np.float32


def test_the_decoder_check_compares_videotoolbox_with_software_byte_for_byte(tmp_path):
    """What this machine's VideoToolbox does, frame for frame against software: identical on
    10-bit HEVC and on libx264's progressive 10-bit 4:2:2 (so the S-Log3 sample's failure,
    D6, is its stream's, not the format's); refused on interlaced 4:2:2; different on ProRes;
    and a format with no hardware download is not checked."""
    from lungecuta.decode import decoder_check

    def check(name, pix_fmt, *codec):
        path = tmp_path / name
        subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25", "-frames:v",
                        "12", *codec, "-pix_fmt", pix_fmt, str(path)], check=True)
        record = decoder_check(path, pix_fmt=pix_fmt, size=(320, 180), frames=12)
        return record.decoder, record.checked.result, record.checked.frames, record.checked.detail

    hevc = check("h.mp4", "yuv420p10le", "-c:v", "libx265", "-x265-params", "log-level=error")
    assert hevc == ("videotoolbox", "identical", 12, None)
    assert check("p.mp4", "yuv422p10le", "-c:v", "libx264") == ("videotoolbox", "identical", 12, None)
    interlaced = check("i.mp4", "yuv422p10le", "-c:v", "libx264", "-flags", "+ildct+ilme")
    assert interlaced[:3] == ("software", "failed", 1) and "Failed setup" in interlaced[3]
    assert check("r.mov", "yuv422p10le", "-c:v", "prores_ks") == (
        "software", "different", 1, "frame 0 differs from the software decode")
    assert check("f.mkv", "yuv444p10le", "-c:v", "ffv1")[:3] == ("software", "unchecked", 0)


def test_a_full_range_yuvj420p_clip_is_read_at_full_range(tmp_path):
    """8-bit 4:2:0 that FFmpeg names yuvj420p (the a7C II's 23.98p clips): the same planes
    as yuv420p, read at the range its stream states, so black is code 0 and white 255."""
    from fractions import Fraction

    from lungecuta.decode import read_rgb
    from lungecuta.probe import probe

    assert Layout.of("yuvj420p") == Layout.of("yuv420p")
    assert Layout.of("yuvj422p") == Layout.of("yuv422p")
    clip = tmp_path / "j.mp4"
    subprocess.run([tool("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "color=black:size=64x32:rate=24000/1001:duration=0.0834,"
                    "drawbox=x=32:y=0:w=32:h=32:color=white:t=fill",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuvj420p", "-color_range", "pc", str(clip)], check=True)
    video = probe(clip).video
    assert video.pix_fmt == "yuvj420p" and video.tags.color_range == "pc"
    rgb = read_rgb(clip, 0, rate=Fraction(24000, 1001), size=(64, 32), pix_fmt="yuvj420p", matrix="bt709",
                   range_="full", chroma_location="left")
    assert np.allclose(rgb[:, :28], 0, atol=1e-6) and np.allclose(rgb[:, 36:], 1, atol=1e-6)


def test_a_seek_falls_where_ffmpeg_puts_it():
    """In the stream's ticks: the seek in microseconds plus the file's start time, rounded
    half away from zero."""
    rate, tick = Fraction(24000, 1001), Fraction(1, 24000)
    # frame 2's seek, 0.062562 s, is 1501.488 ticks: frame 2 (2002) sits 501 ticks after
    # it, more than half its 1001; frame 3's, 0.104271 s, is 2502.504, and frame 3 sits 500 after
    assert (seek_seconds(2, rate), seek_ticks(2, rate, tick, 0)) == ("0.062562", 1501)
    assert (seek_seconds(3, rate), seek_ticks(3, rate, tick, 0)) == ("0.104271", 2503)
    assert seek_ticks(0, Fraction(1), Fraction(1, 2), 250_000) == 1
    assert seek_ticks(0, Fraction(1), Fraction(1, 2), -250_000) == -1


def test_a_decode_from_a_seek_gives_each_frame_what_a_seek_to_it_gives(tmp_path):
    """The render's decode of a shot (`raw_span`) against a seek per frame (`read_raw`, what
    `still` and `verify` read), from each of the first twelve frames of a clip laid out as
    the cameras' are. ffmpeg's constant-rate output, which renders read before, repeated
    the first frame whenever its seek rounded early (frame 2 here, as on the a7C II's and
    the Osmo Pocket 4P's 23.98p clips), and the rest of the shot came a frame late."""
    rate, frames = Fraction(24000, 1001), 24
    clip = paced_clip(tmp_path / "c.mov", rate="24000/1001", frames=frames)
    seeks = [read_raw(clip, n, rate=rate, size=SIZE, pix_fmt="yuv420p") for n in range(frames)]
    assert len(set(seeks)) == frames
    for first in range(12):
        assert list(raw_span(clip, first, frames - 1, rate=rate, size=SIZE, pix_fmt="yuv420p")) == seeks[first:], first
    before = subprocess.run([tool("ffmpeg"), "-v", "error", "-ss", seek_seconds(2, rate), "-i", str(clip), "-map", "0:v:0",
                             "-frames:v", "3", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
                            capture_output=True, check=True).stdout
    size = len(seeks[0])
    assert [before[k * size:(k + 1) * size] for k in range(3)] == [seeks[2], seeks[2], seeks[3]]


# A phone's variable rate, in 1/600 s: seven frames at 24 fps, then 30 fps with two frames
# missing after frame 39, ten frames at 60 fps from frame 60, and 30 fps again from 70.
UNEVEN = "if(lt(N,7),N*25,if(lt(N,40),175+(N-7)*20,if(lt(N,60),875+(N-40)*20,if(lt(N,70),1275+(N-60)*10,1375+(N-70)*20))))"


def test_unevenly_spaced_frames_come_as_a_seek_shows_them(tmp_path):
    """Read at 30 fps, a seek shows the first frame at or after each frame number's time:
    one frame twice across the gap, and only every other frame of the run at 60. The
    decode from a seek gives the same, by each frame's timestamp, including where a decode
    of as many frames as numbers ends before the last; counting decoded frames would not."""
    rate, last = Fraction(30), 88  # frame 88's seek, 87.5/30 s, is the last with a frame after it
    clip = paced_clip(tmp_path / "v.mov", rate="30", frames=90, ticks=UNEVEN)
    seeks = [read_raw(clip, n, rate=rate, size=SIZE, pix_fmt="yuv420p") for n in range(last + 1)]
    every = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(clip), "-map", "0:v:0", "-fps_mode", "passthrough",
                            "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    size = len(seeks[0])
    decoded = [every[k * size:(k + 1) * size] for k in range(90)]
    assert len(set(seeks)) < len(seeks) and set(decoded) - set(seeks)  # repeated and passed over
    assert seeks != decoded[:last + 1]
    for first in (0, 5, 38, 41, 59, 63, 70):
        assert list(raw_span(clip, first, last, rate=rate, size=SIZE, pix_fmt="yuv420p")) == seeks[first:], first
