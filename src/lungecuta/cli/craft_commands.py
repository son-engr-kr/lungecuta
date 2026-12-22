"""lungecuta commands that give an agent something to draw on, and eyes for a cut:
techniques, craft notes, the person's taste, what is in a frame, what happens in a clip, a
reference taken apart, and an edit gone through."""
from __future__ import annotations

from pathlib import Path

import click

from .. import techniques
from ..craft import add_taste, craft as craft_notes, taste as tastes
from ..schema.technique import FAMILIES
from .common import main, one_of, print_json, project_if_any, project_of, project_option, threads_option


@main.command("techniques")
@click.argument("words", nargs=-1)
@click.option("--family", type=click.Choice(FAMILIES), help="Only one family.")
@project_option
def techniques_command(words: tuple[str, ...], family: str | None, project_dir: Path | None) -> None:
    """The editing techniques there are, each with what the viewer sees: all of them, or
    those WORDS find, the likeliest first (whip, slow motion, "text behind me on the drop").
    `lungecuta technique NAME` gives one whole and `lungecuta op technique` puts it on a comp. The
    project's `techniques/` and the person's library add to lungecuta's own."""
    print_json(techniques.listing(words, family, project_if_any(project_dir)))


@main.command("technique")
@click.argument("name")
@click.option("--everywhere", is_flag=True, help="Copy the project's technique into the person's library, for all their projects.")
@project_option
def technique_command(name: str, everywhere: bool, project_dir: Path | None) -> None:
    """One technique whole: when it works and when it does not, what it needs, its
    parameters with where each default is from, its steps, how to check it and how it
    fails. A card in a project's `techniques/NAME.json`, written like this one, is a
    technique too (lungecuta schema)."""
    here = project_if_any(project_dir)
    if everywhere:
        assert here is not None, "a technique is copied from a project: run this in one"
        print_json(techniques.keep(name, here))
        return
    print_json(techniques.shown(name, here))


@main.command()
@click.argument("topic", required=False)
@project_option
def craft(topic: str | None, project_dir: Path | None) -> None:
    """What makes an edit good, to read before deciding something: without TOPIC the topics
    there are (start, story, pace, cuts, music, motion, frame, type, colour, sound, social,
    moods, mistakes) with what each says in short, with one its note whole and what the
    person's taste says on it. Taste wins over the note. A `craft/TOPIC.md` in the project
    or in the person's library adds a topic, or stands in for lungecuta's."""
    print_json(craft_notes(topic, project_if_any(project_dir)))


@main.command()
@click.option("--add", "text", help="A line to keep, in the person's own words where you have them.")
@click.option("--about", help="The craft topic it belongs to (lungecuta craft), so that it is shown with its note.")
@click.option("--everywhere", is_flag=True, help="Keep it for all of the person's projects, not for this one alone.")
@project_option
def taste(text: str | None, about: str | None, everywhere: bool, project_dir: Path | None) -> None:
    """What this person likes and does not: the project's `taste.md` and the one of all
    their projects, to read before an edit begins. --add keeps a line, dated: what they said
    of a draft, a rule they gave, what a word means to them. Keep what they said, not what
    you conclude from one remark."""
    here = project_if_any(project_dir)
    if text is None:
        assert about is None and not everywhere, "--about and --everywhere say where a line goes: give it with --add"
        print_json(tastes(here))
        return
    print_json(add_taste(text, about, everywhere, here))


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
    attention goes), with its middle and its size, which is what the match-cut and
    punch-in-cut techniques take. `eye` is where a viewer looks first and `pull` how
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
    person's library), so that `lungecuta review COMP --like NAME` sets an edit beside it. The
    video is read where it is and is not imported: learn why it cuts where it does, and do
    not copy its frame numbers. A minute of video takes about 10 to 15 seconds."""
    from .. import study as studying

    here = project_if_any(project_dir)
    if video is None:
        assert name is None and not everywhere, "--name and --everywhere are for a video to study: give it"
        print_json(studying.studies(here))
        return
    print_json(studying.study(video, here, name=name, everywhere=everywhere))


@main.command()
@click.argument("comp")
@click.option("--like", metavar="NAME", help="Set the edit's numbers beside those of this study (lungecuta study).")
@click.option("--out", type=click.Path(dir_okay=False, path_type=Path),
              help="Where the PNG goes; by default cache/lungecuta/review/ in the project.")
@project_option
def review(comp: str, like: str | None, out: Path | None, project_dir: Path | None) -> None:
    """Go through an edit as a viewer would, before the person sees it. `signals` are the
    places worth a look, each with what was measured, why it may be a fault and the craft
    note that says more: shots of equal length in a row, two views of one thing side by
    side, a cut the eye has to search after, a jump of light or colour, words too quick to
    read, too small, near the edge or on a face, a start where nothing moves, a sound cut
    off. They are not verdicts: decide of each whether it is meant.

    `joins` is every cut: where it is, how far the eye has to go (`eye_goes`, in frame
    widths), how much lighter it gets (`light`, L*), how far the colour moves (`colour`), how
    unlike the two pictures are (`unlike`: under 0.5 they show one thing), and which way
    each side moves (right and down, in frame widths a second). The PNG shows the frame
    before and after each, the eye crossed. `measures` are those of `lungecuta study`, and
    --like sets them beside a study's. Read from the clips' proxies."""
    from ..review import review as go_through

    print_json(go_through(project_of(project_dir), comp, like=like, out=out))
