"""lungecuta commands that give an agent eyes for a cut: what is in a frame, what happens in a
clip, and a reference taken apart."""
from __future__ import annotations

from pathlib import Path

import click

from .common import main, one_of, print_json, project_if_any, project_of, project_option, threads_option


@main.command()
@click.argument("comp", required=False)
@click.option("--media", "key", help="The media key of an imported clip, instead of a comp.")
@click.option("--at", multiple=True, required=True,
              help="A comp position, or with --media a source time (f:120, 4.5s); give it more than once to compare "
              "frames, such as the last before a cut and the first after it.")
@threads_option
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path),
              help="Where the PNG goes; by default cache/lungecuta/subject/ in the project.")
@project_option
def subject(comp: str | None, key: str | None, at: tuple[str, ...], threads: int | None, out: Path | None,
            project_dir: Path | None) -> None:
    """What is in a frame of COMP or of a clip, and where: its faces, its people, the things
    that stand out from the background, and the point that pulls the eye. Places are
    fractions of the frame, across from its left and down from its top.

    `main` is the frame's subject (its largest face, else person, else thing, else where
    attention goes), with its middle and its size. `eye` is where a viewer looks first and `pull` how
    strongly (0 to 1): two frames across a cut whose eyes are far apart make the viewer
    search. Found by macOS's Vision framework, which can be wrong; the PNG shows what it
    found (faces green, people blue, things orange, attention grey, the eye a yellow cross)."""
    from ..subject import subject as find_subject

    one_of(comp, key)
    print_json(find_subject(project_of(project_dir), at, comp=comp, key=key, threads=threads, out=out))


@main.command()
@click.argument("key")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path),
              help="Where the PNG goes; by default cache/lungecuta/moments/ in the project.")
@project_option
def moments(key: str, out: Path | None, project_dir: Path | None) -> None:
    """Where in clip KEY things happen, as frames to look at and to put on beats: the peaks
    of movement and where each settles (`action`), the calm stretches, where the camera
    moves and which way, where the picture changes all at once (`jumps`), the soft
    stretches, when a face is there, and the loudest hits of the clip's own sound.

    Places are source frames as an edit takes them (f:N), the strongest action and sound
    first. They are measured on every frame of the clip's proxy (about five seconds for ten
    of the clip, once); what one means is seen by looking, and the PNG lays the named frames
    out."""
    from ..moments import moments as find_moments

    print_json(find_moments(project_of(project_dir), key, out=out))


@main.command()
@click.argument("video", required=False, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--name", help="What the study is called; by default the file's name.")
@click.option("--everywhere", is_flag=True, help="Keep it for all of the person's projects, not for this one alone.")
@project_option
def study(video: Path | None, name: str | None, everywhere: bool, project_dir: Path | None) -> None:
    """Take a finished VIDEO apart, one the person likes or one of their own: its shots (found
    by TransNet V2), how long they last and how that changes, how its cuts sit on its music,
    its light, colour and movement, how close its faces are, how it opens and ends, and the
    same over its parts. The PNG shows a frame of every shot. Without VIDEO, the studies kept.

    A cut can hide: `maybe_cuts` are the times the picture is all at once another where no
    cut was counted, as under a whip's smear (or at the end of a flash), and the PNG has a frame
    from either side of each. A jump inside one set-up may not be found at all, so a talking
    head that jumps a lot is quicker than its numbers say.

    What is found is kept as `references/NAME.json` in the project (--everywhere: in the
    person's library). The video is read where it is and is not imported: learn why it cuts where it does, and do
    not copy its frame numbers. A minute of video takes about 10 to 15 seconds."""
    from .. import study as studying

    here = project_if_any(project_dir)
    if video is None:
        assert name is None and not everywhere, "--name and --everywhere are for a video to study: give it"
        print_json(studying.studies(here))
        return
    print_json(studying.study(video, here, name=name, everywhere=everywhere))
