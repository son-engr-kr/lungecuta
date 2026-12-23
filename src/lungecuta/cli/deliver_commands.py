"""lungecuta commands that make and check what leaves the project: render, verify, flash, fcpxml, graphic, the patch card, and the editor's server."""
from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import click

from ..encode import PRESETS
from ..fcpxml import export as export_fcpxml
from ..graphics import page_still, render as render_graphic
from ..patches import read_patches, write_card
from ..render import render as render_comp
from ..ticks import parse_rate
from ..verify import verify as verify_render
from .common import main, parse_size, print_json, project_of, project_option, rate_option, size_option, threads_option


@main.command()
@click.argument("comp")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Where the FCPXML goes; by default cache/lungecuta/fcpxml/COMP.fcpxml in the project.",
)
@project_option
def fcpxml(comp: str, out: Path | None, project_dir: Path | None) -> None:
    """FCPXML 1.10 of comp COMP (comps/COMP.json), for Resolve's File > Import > Timeline.

    Footage layers become clips on one picture track, cut on the first frame at or after
    each in and out point, constant speed as a time map; music layers become clips of the
    WAV their beats were found in, on tracks below; markers land on the first frame at or
    after their time. Source in points are written against each clip's start timecode.
    The FCPXML names media by absolute path, so it belongs to this machine.

    Printed as JSON: every cut with its comp frames, timeline timecode, source frames and
    source timecode, and the lungecuta still command that shows its first frame, to check against
    Resolve's viewer after import.
    """
    print_json(export_fcpxml(project_of(project_dir), comp, out))


@main.command()
@click.argument("page", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--size", help="WIDTHxHEIGHT in pixels, such as 1920x1080; with --over, by default the clip's.")
@click.option("--rate", help="Frame rate of the .mov as ffprobe writes it: 30000/1001, 25, 60.")
@click.option("--frames", type=click.IntRange(min=1), help="How many frames of the .mov.")
@click.option("--from", "first", type=float, default=0.0, show_default=True,
              help="The page time in seconds of the .mov's first frame.")
@click.option("--at", "at", type=float, help="One PNG of the page at this page time in seconds, instead of a .mov.")
@click.option("--over", "key", help="With --at: the page over a frame of this clip, as lungecuta still shows it.")
@click.option("--source", help="With --over: the clip's frame, as lungecuta still --media takes it (f:N or seconds).")
@click.option("--params", help="The page's params as JSON, as a comp's graphics layer gives them.")
@click.option("--markers", help="The page's markers as JSON, [{\"name\": ..., \"t\": seconds}], as a layer's markers reach it.")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path), required=True,
              help="The .mov to write, or with --at the .png.")
@project_option
def graphic(page: Path, size: str | None, rate: str | None, frames: int | None, first: float, at: float | None,
            key: str | None, source: str | None, params: str | None, markers: str | None, out: Path,
            project_dir: Path | None) -> None:
    """Render a web page to ProRes 4444 with alpha, for import into Resolve; or with --at,
    one PNG of it at that time, to look at.

    The page sets window.ready = true once loaded and draws frame t (seconds) completely
    in window.renderAt(t), the contract of the past projects' pages. Each frame is seeked
    and captured on a transparent background in the pinned Chromium; the page is served
    only its own directory and every other request is refused. Frames are 8-bit sRGB
    code values, written as BT.709 Y'CbCr in limited range, 10-bit 4:4:4 with alpha, tagged
    1-1-1, starting at page time --from.

    With --at the PNG is the capture, transparent where the page draws nothing; with
    --over KEY --source P it is the page over that frame of the clip, through the clip's
    input transform and the project's view as lungecuta still shows it, composited on
    display-encoded values as a render composites a top graphics layer.
    """
    values = None if params is None else json.loads(params)
    assert values is None or isinstance(values, dict), "--params is a JSON object"
    events = [] if markers is None else json.loads(markers)
    assert isinstance(events, list) and all(isinstance(m, dict) and set(m) == {"name", "t"} for m in events), (
        "--markers is a JSON list of {\"name\": ..., \"t\": seconds}")
    if at is None:
        assert key is None and source is None, "--over and --source go with --at"
        assert size and rate and frames, "a .mov takes --size, --rate and --frames"
        print_json(render_graphic(page, out, size=parse_size(size), rate=parse_rate(rate), frames=frames,
                                  first_time=Fraction(first).limit_denominator(1_000_000), params=values,
                                  markers=events))
        return
    assert rate is None and frames is None and first == 0.0, "--at makes one PNG: no --rate, --frames or --from"
    under = None
    if key is not None:
        assert source is not None, "--over takes --source, the clip's frame"
        from ..media import load_record
        from ..still import open_clip, source_frame

        project = project_of(project_dir)
        clip = open_clip(project, load_record(project, key))
        index = source_frame(source, rate=clip.rate, frames=clip.video.frames)
        shown = parse_size(size) if size else clip.shown
        under = clip.show(clip.read(index), shown)
    else:
        assert source is None and size, "--at takes --size, or --over KEY --source P"
        shown = parse_size(size)
    result = page_still(page, out, size=shown, t=at, params=values, under=under, markers=events)
    print_json(result | ({} if key is None else {"over": {"media": key, "frame": index}}))


@main.command("patch-card")
@click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
@size_option
@rate_option
@click.option("--frames", type=click.IntRange(min=1), default=150, show_default=True, help="Length of the card.")
def patch_card(directory: Path, size: str, rate: str, frames: int) -> None:
    """A card of known colour patches in DIRECTORY: card.json (each patch's code and
    rectangle), card.html and card.mov (ProRes 4444 with alpha, by lungecuta graphic).

    Put card.mov over footage in a Resolve timeline at full frame, export, and read the
    export with lungecuta patches to see what Resolve did to a Rec.709 graphic. The card's own
    file is read back first and must hold every patch's code.
    """
    print_json(write_card(directory, size=parse_size(size), rate=parse_rate(rate), frames=frames))


@main.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--card", "card_file", type=click.Path(exists=True, dir_okay=False, path_type=Path), required=True,
              help="The card.json lungecuta patch-card wrote.")
@click.option("--at", "frame", type=click.IntRange(min=0), default=0, show_default=True, help="The frame index to read.")
@click.option("--matrix", type=click.Choice(["bt709"]), help="The file's Y'CbCr matrix, if it is not tagged.")
@click.option("--range", "range_", type=click.Choice(["full", "limited"]), help="The file's range, if it is not tagged.")
@click.option("--chroma-location", type=click.Choice(["left", "center", "topleft", "top", "bottomleft", "bottom"]),
              help="Where the file's chroma samples sit, if it does not say (a patch's middle is flat, so any will do).")
def patches(file: Path, card_file: Path, frame: int, matrix: str | None, range_: str | None,
            chroma_location: str | None) -> None:
    """Read FILE's frame at every patch of a card: the mean R'G'B' of each patch's middle,
    in 8-bit codes, against the code the card holds, and the largest difference.

    FILE is decoded with its tagged matrix and range (or the ones given), by ITU-T H.273.
    The card's own ProRes reads back within half a code; an export adds its codec's
    rounding, which the mean over a patch's middle mostly averages out.
    """
    spec = json.loads(card_file.read_text())
    print_json(read_patches(file, spec, index=frame, matrix=matrix, range_=range_, chroma_location=chroma_location))


@main.command("render")
@click.argument("comp")
@click.option("--preset", required=True, type=click.Choice(sorted(PRESETS)), help="The delivery preset.")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path),
              help="The file to write; by default cache/lungecuta/render/COMP.PRESET.EXT in the project.")
@threads_option
@click.option("--workers", type=click.IntRange(min=1),
              help="Frames rendered at once (OCIO single-threaded in each); by default the core count, fewer when "
                   "many large layers would take more than a quarter of the machine's memory.")
@click.option("--picture-from", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="An earlier render of this preset whose picture this one keeps, its video copied and only the "
                   "sound delivered anew; refused unless its manifest shows the same picture (the comp without its "
                   "sound, media, graphics, grade, code).")
@click.option("--again", is_flag=True, help="Render every frame even if the file at --out has this picture already.")
@click.option("--height", type=click.IntRange(min=2),
              help="Deliver the picture this many lines tall (even), the comp's shape kept, each frame "
                   "area-averaged from the comp's size.")
@click.option("--max-size", help="Keep the file under this size, such as 10MiB or 9.5MB (web-h264): the preset's "
                                 "own encode if it fits, else x264's two passes at the bitrate the budget leaves.")
@click.option("--loudness", type=float, help="Master the sound to this integrated loudness in LUFS (-16) instead of "
                                             "the preset's -14; the true-peak ceiling stays.")
@project_option
def render_command(comp: str, preset: str, out: Path | None, threads: int | None, workers: int | None,
                   picture_from: Path | None, again: bool, height: int | None, max_size: str | None,
                   loudness: float | None, project_dir: Path | None) -> None:
    """Render comp COMP to a delivery file, with a manifest of what decided it.

    Every frame goes through the same chain as lungecuta still at the comp's size; music layers
    are mixed at unity gain at 48 kHz. Display-encoded R'G'B' becomes BT.709 limited-range
    Y'CbCr by ITU-T H.273, chroma decimated co-sited, 8-bit output dithered, all four tags
    set on the frames. The manifest (FILE.manifest.json) records the comp's and media's
    hashes, the colour settings and the versions of everything that decided the pixels.

    When only the sound changed since the file at --out was rendered (music, effects,
    gains, ducking), its video is kept and only the sound is delivered again, in seconds;
    --picture-from does this from another file, such as the previous version.

    --height and --max-size make a smaller file to send (a chat service's upload limit):
    verify it with the same two options. --loudness masters to another target; verify it
    with the same --loudness. A file rendered at one target and asked for at another
    keeps its video and has its sound delivered again.
    """
    print_json(render_comp(project_of(project_dir), comp, preset, out, threads, workers, picture_from, again,
                           height, max_size, loudness))


@main.command("flash")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@threads_option
@project_option
def flash_command(file: Path, threads: int | None, project_dir: Path | None) -> None:
    """WCAG 2.2's general flash threshold on FILE, every frame decoded: no more than three
    flashes (pairs of opposing changes of 0.1 in relative luminance, the darker under 0.8)
    in any second over more than a quarter of any 10 degree field, the field taken as a
    third of the frame's height. Luminance is the display's: the one FILE's manifest names
    (lungecuta render's FILE.manifest.json), or the project's. A failing stretch of a render is
    named by the comp's frames, beat and layers (in_comp) while the comp is the one it was made
    from. Red flashes are not checked. Exits with status 1 when the file fails."""
    from ..flash import flash, in_the_comp
    from ..media import Project
    from ..project import nearest_project

    beside, made = file.with_name(file.name + ".manifest.json"), None
    if beside.is_file():
        made = json.loads(beside.read_text())
        config_name, display, view = (made["color"][key] for key in ("config", "display", "view"))
    else:
        settings = project_of(project_dir).file.color
        config_name, display, view = settings.config, settings.display, settings.view
    result = flash(file, config_name=config_name, display=display, view=view, threads=threads)
    if made is not None and not result["ok"] and (directory := project_dir or nearest_project(file.resolve().parent)) is not None:
        named = in_the_comp(Project.load(directory), made, result["failures"])
        result |= {"in_comp": f"{made['comp']['id']} has changed since this render, so its layers are not named"
                   } if named is None else {"failures": named}
    print_json(result)
    if not result["ok"]:
        raise SystemExit(1)


@main.command("verify")
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--comp", required=True, help="The comp FILE was rendered from.")
@click.option("--preset", required=True, type=click.Choice(sorted(PRESETS)), help="The preset it was rendered with.")
@click.option("--height", type=click.IntRange(min=2), help="The --height it was rendered with.")
@click.option("--max-size", help="The --max-size it was rendered with: the file must be at most this size.")
@click.option("--loudness", type=float, help="The --loudness it was rendered with: the target its loudness is checked against.")
@threads_option
@project_option
def verify_command(file: Path, comp: str, preset: str, height: int | None, max_size: str | None,
                   loudness: float | None, threads: int | None, project_dir: Path | None) -> None:
    """Check FILE against its comp and preset: codec, profile, pixel format, size, rate,
    frame count, the four colour tags, audio format; each cut's first and last frames,
    decoded from the file, against the engine's own reference render (bias per channel,
    PSNR, and closer to its own frame than to a neighbour's); integrated loudness within
    0.2 LU of the preset's target (or --loudness) and true peak at or under its ceiling, by ffmpeg's
    ebur128 (EBU R 128-2023). Exits with status 1 when a check fails.
    """
    result = verify_render(project_of(project_dir), comp, file, preset, threads=threads, height=height,
                           max_size=max_size, target=loudness)
    print_json(result)
    if not result["ok"]:
        raise SystemExit(1)


@main.command()
@click.option("--host", default="127.0.0.1", show_default=True, help="The address to listen on.")
@click.option("--port", default=8770, show_default=True, help="The port to listen on.")
@click.option("--open/--no-open", "open_browser", default=True, show_default=True, help="Open the editor in the browser.")
@project_option
def serve(host: str, port: int, open_browser: bool, project_dir: Path | None) -> None:
    """Open the project in the editor: a server on HOST:PORT for the browser UI, with the
    viewer, the timeline and its beat grid, playback, and edits that go through the same
    operations as lungecuta op, journalled for lungecuta changes. Files the agent edits meanwhile show up
    in the editor as they change."""
    from ..server import serve as run_server

    run_server(project_of(project_dir).directory, host, port, open_browser)
