"""lungecuta commands that set up and describe a project: init, guide, status, import and the media around it, beats, licence, validate, schema, changes, stages, new-comp, rm-comp."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import click

from .. import journal, ops
from ..beats import reanalyse
from ..detect import detect as detect_clip
from ..files import json_text, write_atomic
from ..media import decide as decide_colour, exclude as exclude_media, import_files, refresh as refresh_media, relink as relink_root, set_root, summary
from ..probe import probe
from ..guide import PUT_ON_PATH, SERVER
from ..project import find_project, init_project
from ..runtime import on_path
from ..schema import SCHEMAS, schema_text
from ..validate import validate as validate_project
from .common import main, parse_size, print_json, project_of, project_option


def git_repository(directory: Path) -> str:
    """The repository a new project's versions are committed to: the one it lies in, or a
    new one in the project."""
    import subprocess

    from ..tools import run, tool

    inside = subprocess.run([tool("git"), "-C", str(directory), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if inside.returncode == 0:
        return f"in the repository at {inside.stdout.strip()}"
    run(["git", "init", "-q", str(directory)])
    return "a new repository"


@main.command()
@click.argument("directory", type=click.Path(file_okay=False, path_type=Path))
def init(directory: Path) -> None:
    """Create a new project in DIRECTORY, which must be empty or not exist yet.

    Writes project.json with the colour defaults, roots.local.json (empty) and a
    .gitignore for it and cache/, the empty media/, comps/, grades/, styles/,
    graphics/, luts/ and cache/ directories, and the guide a coding agent reads
    (AGENTS.md for Codex, CLAUDE.md importing it for Claude Code; see lungecuta guide) with
    the .mcp.json and .codex/config.toml that start lungecuta mcp; and makes it a git
    repository, for the review rounds the guide commits, unless it lies in one already. The
    .lungecuta suffix is a convention only. When `lungecuta` is not on the PATH, which both
    need, the output says so and how to put it there.
    """
    project = init_project(directory)
    printed = {"project": str(project), "git": git_repository(project)}
    if not on_path(SERVER["command"]):
        printed["mcp"] = (f"{SERVER['command']} is not on the PATH outside this virtual environment, so an agent "
                          f"started elsewhere cannot start the project's MCP server: {PUT_ON_PATH}")
    print_json(printed)


@main.command()
@click.option("--write", is_flag=True, help="Write the guide into the project instead of printing it.")
@project_option
def guide(write: bool, project_dir: Path | None) -> None:
    """The guide a coding agent reads in a project: its files, time literals, the steps of
    every edit and the commands that check them. --write puts it into the project's
    AGENTS.md (read by Codex) between its markers, keeping the rest of the file, and makes
    CLAUDE.md import AGENTS.md (read by Claude Code); lungecuta init already does this."""
    from ..guide import guide_text, write_guide

    if write:
        print_json(write_guide(find_project(project_dir or Path.cwd())))
    else:
        print_json({"guide": guide_text()})


@main.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.pass_context
def detect(context: click.Context, file: Path) -> None:
    """The colour space and time of FILE, with every piece of evidence, without importing.

    Exits with status 1 when either is undecided.
    """
    detection = detect_clip(file, probe(file))
    print_json({
        "file": file.name,
        "time": detection.time.model_dump(mode="json"),
        "color": detection.color.model_dump(mode="json"),
        **({"lenses": [run.model_dump(mode="json") for run in detection.lenses]} if detection.lenses else {}),
    })
    if not detection.decided:
        context.exit(1)


@main.command()
@click.argument("name")
@click.argument("place", type=click.Path(exists=True, file_okay=False, path_type=Path))
@project_option
def root(name: str, place: Path, project_dir: Path | None) -> None:
    """List media root NAME in project.json and place it at PLACE on this machine
    (roots.local.json, never committed)."""
    project = project_of(project_dir)
    set_root(project.directory, name, place)
    print_json({"root": name, "place": str(place.resolve())})


@main.command()
@click.option("--root", "name", required=True, help="The media root whose files have moved.")
@click.argument("place", type=click.Path(exists=True, file_okay=False, path_type=Path))
@project_option
def relink(name: str, place: Path, project_dir: Path | None) -> None:
    """Point media root NAME at PLACE, where its files are now.

    Each record's file is found under PLACE by its size and then its hash, never by name
    alone. Every file of the root must be found, once each; a record whose file now sits
    at another path under PLACE gets that path. Nothing is written otherwise.
    """
    print_json(relink_root(project_of(project_dir), name, place))


@main.command("import")
@click.argument("files", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--root", "root_name", required=True, help="The media root the files lie under.")
@click.option("--key", help="The media key, for a single file whose stem is taken already.")
@click.option("--sound", is_flag=True, help="Files of sound alone are sounds (effects, voices): their WAV, no beat map.")
@click.option("--no-proxy", "no_proxy", is_flag=True,
              help="Footage without its proxy, for a large shoot: lungecuta proxy makes it for the clips used.")
@click.option("--colour", "space",
              help="The person's colour space for every clip that imports undecided, as lungecuta decide takes it "
                   "(`display` for plates rendered for the deliverable); clips decided from their own evidence keep "
                   "it. Needs --note.")
@click.option("--note", help="With --colour: what the person decided it from, kept in each record.")
@click.option("--matrix", type=click.Choice(["bt709"]),
              help="With --colour: the YCbCr matrix, for streams that do not state it.")
@click.option("--range", "range_", type=click.Choice(["full", "limited"]),
              help="With --colour: the range, for streams that do not state it.")
@click.option("--refresh", is_flag=True,
              help="Footage and photos imported already: one whose contents changed (a plate rendered again) is "
                   "imported again, its old record and proxy removed; one unchanged keeps its record.")
@project_option
def import_(files: tuple[Path, ...], root_name: str, key: str | None, sound: bool, no_proxy: bool,
            space: str | None, note: str | None, matrix: str | None, range_: str | None, refresh: bool,
            project_dir: Path | None) -> None:
    """Import FILES as media records under media/: probe, rates and timecode, colour
    decision with evidence, decoder check, proxy with its parity test; music decoded to
    a 48 kHz WAV with its beat map, or with --sound without one. With --colour and
    --note, each clip that imports undecided is then decided as lungecuta decide decides it,
    one command for a folder of plates the person has said the space of."""
    from ..schema.media import ColorUndecided

    assert key is None or len(files) == 1, "--key names one file"
    assert (space is None) == (note is None), "--colour and --note go together: the space and what it was decided from"
    assert space is not None or (matrix is None and range_ is None), "--matrix and --range go with --colour"
    project = project_of(project_dir)
    states = refresh_media(project, list(files), root=root_name, key=key) if refresh else {}
    kept = {name for name, state in states.items() if state == "unchanged"}
    again = [file for file in files if (key or file.stem) not in kept]
    records = import_files(project, again, root=root_name, key=key, sound=sound, proxy=not no_proxy) if again else []
    if space is not None:
        records = [decide_colour(project, record.key, space, note=note, matrix=matrix, range_=range_)
                   if record.image is None and isinstance(record.color, ColorUndecided) else record
                   for record in records]
    printed = {"imported": [summary(record) | ({"refreshed": True} if states.get(record.key) == "changed" else {})
                            for record in records]}
    print_json(printed | ({"unchanged": sorted(kept)} if refresh else {}))


@main.command("decide")
@click.argument("key")
@click.option("--colour", "space", required=True,
              help="The colour space the person says the clip is in: an OpenColorIO colour space of the project's "
                   "config (`Camera Rec.709` for a phone's or a camera's SDR video, a log space by its name), or "
                   "`display` for display-referred video such as a screen recording, whose codes are the "
                   "deliverable's.")
@click.option("--note", required=True, help="What the person decided it from, kept in the record (\"a screen "
              "recording of the app\", \"the phone's standard video\").")
@click.option("--matrix", type=click.Choice(["bt709"]), help="The YCbCr matrix, when the stream does not state it.")
@click.option("--range", "range_", type=click.Choice(["full", "limited"]),
              help="The range, when the stream does not state it or states it wrongly.")
@project_option
def decide_command(key: str, space: str, note: str, matrix: str | None, range_: str | None,
                   project_dir: Path | None) -> None:
    """Decide the colour space of clip KEY, imported as undecided, on the person's word.

    Run it only with the space the person gives: a clip whose evidence named no colour
    space is never given one by guess. The record keeps the note, the date and the
    evidence it was undecided with, and the proxy's parity test runs with the decision.
    A clip decided from its own evidence (a camera's sidecar or tags) is not decided
    again. A clip also undecided in time stays unusable until that is decided.
    """
    record = decide_colour(project_of(project_dir), key, space, note=note, matrix=matrix, range_=range_)
    print_json({**summary(record), "evidence": record.color.evidence})


@main.command("exclude")
@click.argument("keys", nargs=-1, required=True)
@click.option("--note", help="Why the person leaves them out (\"out of focus\", \"the other take is better\").")
@click.option("--undo", is_flag=True, help="Bring them back into the edit.")
@project_option
def exclude_command(keys: tuple[str, ...], note: str | None, undo: bool, project_dir: Path | None) -> None:
    """Leave clips KEYS out of the edit, kept imported so they can come back: placing one
    is refused, lungecuta status lists them apart, and lint warns of a comp that shows one.
    --undo brings them back."""
    print_json({"excluded" if not undo else "included": exclude_media(project_of(project_dir), list(keys),
                                                                        note=note, undo=undo)})


@main.command()
@click.argument("keys", nargs=-1)
@click.option("--comp", help="Every clip this comp shows, its precomps' included.")
@project_option
def proxy(keys: tuple[str, ...], comp: str | None, project_dir: Path | None) -> None:
    """Make the proxy, with its parity test, of each clip named (KEYS, or every clip --comp
    shows) that has none: imported with --no-proxy, or its file lost with the cache. The
    editor previews from proxies; renders and stills read the originals."""
    from ..comp import load_comp, resolve
    from ..media import build_proxies

    project = project_of(project_dir)
    assert keys or comp, "name the clips, or a comp with --comp"
    named = list(keys)
    if comp is not None:
        named += sorted({cut.record.key for cut in resolve(project, load_comp(project, comp)).every_cut()} - set(named))
    print_json({"proxies": build_proxies(project, named)})


@main.command("stabilize")
@click.argument("key")
@click.option("--mode", type=click.Choice(["stabilize", "rolling-shutter"]), default="stabilize", show_default=True,
              help="stabilize: Gyroflow's stabilization; rolling-shutter: only the sensor readout's skew and "
                   "wobble corrected, the camera's movement kept.")
@click.option("--preset", help="Gyroflow preset settings as JSON, laid over the mode's, as Gyroflow's own "
                               "project files hold them: '{\"stabilization\": {\"method\": \"Fixed camera\"}}'.")
@click.option("--output", help="Gyroflow output parameters as JSON, laid over lossless H.264: "
                               "'{\"codec\": \"H.265/HEVC\", \"use_gpu\": true, \"bitrate\": 200}'.")
@click.option("--key", "into", help="The derived clip's media key (KEY.stab or KEY.rs by default).")
@click.option("--no-proxy", "no_proxy", is_flag=True, help="Without its proxy (lungecuta proxy makes it later).")
@project_option
def stabilize_command(key: str, mode: str, preset: str | None, output: str | None, into: str | None,
                      no_proxy: bool, project_dir: Path | None) -> None:
    """Stabilize clip KEY, or correct only its rolling shutter, from the gyro, IBIS and lens
    data the camera recorded (Sony and other cameras Gyroflow reads), with the pinned
    Gyroflow; the result is a new clip in the project's cache, imported as derived media of
    KEY: every frame of it, frame for frame, with KEY's colour and time decisions. Place it
    as any clip. Lossless by default (about 9 MB a 4K frame); --output takes Gyroflow's
    codecs. A clip Gyroflow cannot read fails with Gyroflow's log."""
    from ..media import summary
    from ..stabilize import stabilize

    record = stabilize(project_of(project_dir), key, mode=mode, preset=json.loads(preset) if preset else None,
                       output=json.loads(output) if output else None, into=into, proxy=not no_proxy)
    print_json({"derived": summary(record) | {"from": key, "file": record.path.rel, "bytes": record.stat.size}})


@main.command("voice")
@click.option("--lines", help='The lines as JSON: \'[{"key": "vo01", "text": "This is [Kokoro](/kˈOkəɹO/)."}, '
                              '{"key": "vo02", "text": "It costs $5.", "voice": "bf_emma", "speed": 0.9, '
                              '"caption": "It costs five dollars."}]\'.')
@click.option("--file", "lines_file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="The lines as a JSON file, instead of --lines.")
@click.option("--voice", help="The voice of every line that names none: one of the model's English voices "
                              "(af_heart, am_michael, bf_emma, bm_george ...; a* American, b* British).")
@click.option("--speed", type=float, default=1.0, show_default=True,
              help="The model's speed for every line that gives none: its durations divided by it.")
@click.option("--seed", type=int, default=0, show_default=True,
              help="onnxruntime's seed: another gives another take with the same timing.")
@click.option("--threads", type=int, help="onnxruntime's threads; by default the core count. Recorded, since one or "
                                          "two threads give other samples than four or more.")
@click.option("--again", "again_keys", help="Instead of lines: make the files of these voice-over lines again "
                                            "(keys separated by commas) where the cache lost them, from their records.")
@project_option
def voice_command(lines: str | None, lines_file: Path | None, voice: str | None, speed: float, seed: int,
                  threads: int | None, again_keys: str | None, project_dir: Path | None) -> None:
    """Say voice-over lines with Kokoro-82M v1.0 (Apache-2.0) on this machine, each imported
    as a sound (KEY) whose record holds its words and where each is spoken. Text is read by
    misaki without a fallback: a word it cannot read is refused, and the line gives its
    pronunciation as [word](/phonemes/), captions showing the word. English voices only (the
    model has no Korean). A line is at most 510 phonemes. The file keeps the model's
    silence before and after the words; place a line on its first word with
    `lungecuta op place COMP KEY --at P --anchor speech`, and caption it with
    `lungecuta op captions COMP --voices LAYER,...`. The model (354 MB) is fetched on first use."""
    from ..voice import Line, again, speak, summary

    project = project_of(project_dir)
    if again_keys is not None:
        assert lines is None and lines_file is None, "--again makes recorded lines again; give no new lines with it"
        print_json({"made": again(project, [k.strip() for k in again_keys.split(",")])})
        return
    assert (lines is None) != (lines_file is None), "give the lines with --lines or --file"
    given = json.loads(lines if lines is not None else lines_file.read_text())
    assert isinstance(given, list), "the lines are a JSON list"
    records = speak(project, [Line.model_validate(line) for line in given], voice=voice, speed=speed, seed=seed,
                    threads=threads)
    print_json({"said": [summary(record) for record in records]})


@main.command()
@click.argument("key")
@click.option(
    "--replace",
    is_flag=True,
    help="Apply the new map even though beat or bar indices shift: the person's decision, after reading "
    "what a run without it lists.",
)
@project_option
@click.pass_context
def beats(context: click.Context, key: str, replace: bool, project_dir: Path | None) -> None:
    """Run the beat analysis of music KEY again on its WAV.

    Each new beat is matched to the nearest current one within half the median beat
    interval. The new times are written only if every current beat has exactly one
    match and the downbeats stay on the same indices, so every beat and bar literal keeps
    its musical beat; manual beats keep their times. Otherwise nothing is written, the
    inserted and removed beats are listed, and the command exits with status 1.
    """
    result = reanalyse(project_of(project_dir), key, replace=replace)
    print_json(result)
    if not result["applied"]:
        context.exit(1)


@main.command()
@project_option
def validate(project_dir: Path | None) -> None:
    """Check the project: project.json, roots.local.json and every media record against
    their schemas, every original found and unchanged since import (and every music WAV),
    and every comp resolved to frames. The first problem stops it with its message.

    Printed as JSON: the media count, the keys still undecided in colour or time (which no
    comp can place), and each comp's frames, cuts, sounds and beats.
    """
    print_json(validate_project(project_of(project_dir)))


@main.command("licence")
@click.argument("key")
@click.option("--name", required=True, help="The licence as its source states it (CC0, a stock licence and its number).")
@click.option("--source", required=True, help="The page where it was checked.")
@click.option("--checked", required=True, help="The date it was checked, YYYY-MM-DD.")
@click.option("--note", help="Anything else the next person should know.")
@project_option
def licence_command(key: str, name: str, source: str, checked: str, note: str | None, project_dir: Path | None) -> None:
    """Record under what terms media KEY may be used, as a person checked it on its source."""
    from ..media import load_record
    from ..schema.media import Licence

    project = project_of(project_dir)
    record = load_record(project, key)
    record.licence = Licence(name=name, source=source, checked=checked, note=note)
    path = project.directory / "media" / f"{key}.json"
    write_atomic(path, json_text(record.model_dump(mode="json")))
    print_json({"media": key, "licence": record.licence.model_dump()})


@main.command("new-comp")
@click.argument("name")
@click.option("--size", required=True, help="WIDTHxHEIGHT, such as 3840x2160 or 1080x1920.")
@click.option("--rate", required=True, help="Frame rate as ffprobe writes it: 30000/1001, 25, 60.")
@click.option("--end", required=True, help="Where the comp ends, a position: 30s, f:900, or with music b:64.")
@click.option("--music", help="A music record to put at 0s and take the beat grid from.")
@click.option("--music-from", help="Where in the music the comp starts: 102.28s, or one of its own beats or bars "
              "(bar:53, as lungecuta levels numbers them), which is then the comp's b:0 or bar:0.")
@click.option("--replace", is_flag=True, help="Replace comp NAME if it exists; its file is kept in "
              "cache/lungecuta/removed/.")
@project_option
def new_comp(name: str, size: str, rate: str, end: str, music: str | None, music_from: str | None, replace: bool,
             project_dir: Path | None) -> None:
    """Create comp NAME (comps/NAME.json) and list it in project.json."""
    print_json(ops.new_comp(project_of(project_dir), name, size=parse_size(size), rate=rate, end=end, music=music,
                            music_from=music_from, replace=replace))


@main.command("rm-comp")
@click.argument("name")
@project_option
def rm_comp(name: str, project_dir: Path | None) -> None:
    """Remove comp NAME: out of project.json, its file kept in cache/lungecuta/removed/.
    Refused while another comp holds it as a precomp."""
    print_json(ops.remove_comp(project_of(project_dir), name))


@main.command()
@project_option
def status(project_dir: Path | None) -> None:
    """What is in the project, for an agent arriving: media (footage with its colour space
    and whether it is usable, music with its tempo and whether its licence is recorded),
    comps (size, rate, length, layers by type, markers, transitions), how many editor
    changes lungecuta changes has not shown yet, and each render in cache/lungecuta/render/ with whether
    its comp and media are still the ones it was made from. Changes nothing."""
    from ..status import status as project_status

    print_json(project_status(project_of(project_dir)))


@main.command()
@click.option("--peek", is_flag=True, help="Show the changes without moving the agent's place on.")
@project_option
def changes(peek: bool, project_dir: Path | None) -> None:
    """What the editor wrote since the agent last asked, from the journal of UI writes:
    each entry's file, kind (edit, undo, redo) and changes in editing terms. Run it before
    editing a file by hand, so as not to overwrite what the person just did. `editor` is
    what the person has on screen in the open editor (null when none is open): the comp,
    the playhead, the selected layer and the range marked with I and O, each frame with its
    seconds, beat and layers on screen; it is what "here" and "this shot" mean."""
    from ..view import read_view

    project = project_of(project_dir)
    print_json(journal.changes(project.directory, peek=peek) | {"editor": read_view(project)})


@main.command()
@click.option("--since", help="Count from this local time (2026-10-14T09:00); by default from the first logged.")
@click.option("--until", help="Count up to this local time; by default to the last logged.")
@click.option("--idle", "idle_minutes", type=click.FloatRange(min=0, min_open=True), default=10.0, show_default=True,
              help="Minutes after which a gap is a break, not work (proposed).")
@click.option("--comp", help="Describe the material of this comp: its length, shots, graphics and sounds.")
@project_option
def stages(since: str | None, until: str | None, idle_minutes: float, comp: str | None,
           project_dir: Path | None) -> None:
    """The time the edit took, by stage (material, cutting, grading, graphics, audio,
    review, rendering), from every lungecuta command run in the project (logged in
    cache/lungecuta/commands.jsonl) and the editor's journal: the time before each thing
    done counts to its stage, and a gap over --idle is a break. Also the sessions the work
    fell into and each render. Changes nothing."""
    from ..stages import stages as report

    print_json(report(project_of(project_dir), since=since, until=until, idle_minutes=idle_minutes, comp=comp))


@main.command()
@click.option("--write", is_flag=True, help="Regenerate the schema files instead of printing them.")
@click.option(
    "--dir",
    "directory",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("schema"),
    show_default=True,
    help="Where the schema files are written.",
)
def schema(write: bool, directory: Path) -> None:
    """The JSON Schema of every project file, generated from the engine's models."""
    if not write:
        print_json({name: json.loads(schema_text(model)) for name, model in SCHEMAS.items()})
        return
    directory.mkdir(exist_ok=True)
    written = []
    for name, model in SCHEMAS.items():
        write_atomic(directory / name, schema_text(model))
        written.append(str(directory / name))
    print_json({"written": written})


def _described(command: click.Command, path: str) -> dict[str, Any]:
    """A command as data: its usage, the first paragraph of its help, its arguments and
    options with their types, defaults and whether they are required."""
    first = inspect.cleandoc(command.help or "").split("\n\n")[0]
    out: dict[str, Any] = {"command": path, "summary": " ".join(first.split())}
    arguments, options = [], []
    for param in command.params:
        entry = {"name": param.name, "type": param.type.name, "required": param.required}
        if isinstance(param, click.Option):
            if param.name == "help":
                continue
            entry |= {"flags": list(param.opts), "flag": param.is_flag, "multiple": param.multiple,
                      "help": param.help or ""}
            if isinstance(param.default, (str, int, float)) and not param.is_flag:  # click marks no default otherwise
                entry["default"] = param.default
            if isinstance(param.type, click.Choice):
                entry["choices"] = list(param.type.choices)
            options.append(entry)
        else:
            arguments.append(entry | {"many": param.nargs == -1})
    out |= {"arguments": arguments, "options": options}
    if isinstance(command, click.Group):
        out["commands"] = [_described(sub, f"{path} {name}") for name, sub in sorted(command.commands.items())]
    return out


@main.command()
def commands() -> None:
    """Every lungecuta command as data, for an agent to read instead of the help text: each with
    its summary, its arguments and its options (flags, types, defaults, choices, whether
    required), the op group's operations among them."""
    print_json({"commands": [_described(command, f"lungecuta {name}")
                             for name, command in sorted(main.commands.items())]})


@main.command()
@project_option
def mcp(project_dir: Path | None) -> None:
    """Serve every lungecuta command as a tool over the Model Context Protocol on stdio, for Claude
    Code, Codex or any MCP client: each tool's input schema is its command's arguments and
    options, a call returns what the command prints, and the pictures it writes come back
    as images. Tools default to this project (--project, or the nearest project.json above
    the current directory, if there is one); the project guide is the server's
    instructions. A project's .mcp.json and .codex/config.toml (lungecuta init writes them)
    start it for Claude Code and Codex."""
    from ..mcp_server import run
    from ..project import nearest_project

    run(main, project_dir.resolve() if project_dir else nearest_project(Path.cwd()))
