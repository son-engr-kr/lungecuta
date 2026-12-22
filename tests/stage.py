"""A project tests share: music at 120 BPM, clips, sounds and a comp of three shots."""
import json

from click.testing import CliRunner

from clips import BEATS, clip_with_sound, comp_json, make_clip, paced_clip, put_comp, write_music, write_record
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.media import Project


def build(folder):
    """A project with music at 120 BPM, two long clips (one with sound), one at 59.94 frames a
    second, two sounds, and comp `main` of three shots with cuts on b:4 and b:12."""
    from lungecuta.project import init_project

    directory = init_project(folder / "edit.lungecuta")
    (directory / "footage").mkdir()
    write_music(directory, "track", times=BEATS, downbeats=list(range(0, 20, 4)), seconds=10.0)
    write_record(directory, clip_with_sound(directory / "footage" / "C0002.mov", frames=400))
    write_record(directory, make_clip(directory / "footage" / "C0003.mov", frames=200))
    write_record(directory, paced_clip(directory / "footage" / "S60.mov", rate="60000/1001", frames=500))
    for key in ("boom", "riser", "tick"):
        write_music(directory, key, times=[0.1], downbeats=[], seconds=0.5)
        record = json.loads((directory / "media" / f"{key}.json").read_text())
        (directory / "media" / f"{key}.json").write_text(json.dumps(record | {"beats": None}))
    shot = lambda name, media, start, length, source: {"id": name, "type": "footage", "media": media, "start": start,
                                                      "out": length, "source_start": source}
    put_comp(directory, comp_json(end="b:16", markers=[], layers=[
        {"id": "music", "type": "audio", "media": "track", "start": "0s", "out": "10s", "source_start": "0s"},
        shot("one", "C0002", "b:0", "b:4", "f:30"), shot("two", "C0002", "b:4", "b:8", "f:90"),
        shot("three", "C0003", "b:12", "b:4", "f:40")]))
    return directory


def run(project, *args, fails=False):
    result = CliRunner().invoke(main, [*args, "--project", str(project)])
    assert (result.exit_code != 0) == fails, result.output + repr(result.exception)
    return str(result.exception) if fails else json.loads(result.output)


def comp_of(project):
    return json.loads((project / "comps" / "main.json").read_text())


def write_comp(project, comp):
    (project / "comps" / "main.json").write_text(json.dumps(comp))


def without_beats(project):
    """The same three shots at whole seconds, cuts at 2s and 6s, in a comp with no beat grid."""
    comp = comp_of(project)
    comp.pop("beats")
    comp["layers"] = [one | {"start": start, "out": length} for one, start, length in
                      zip(comp["layers"], ("0s", "0s", "2s", "6s"), ("10s", "2s", "4s", "2s"))]
    write_comp(project, comp | {"end": "8s"})


def resolved_of(project):
    loaded = Project.load(project)
    return resolve(loaded, load_comp(loaded, "main"))


def layer(project, name):
    return next(one for one in comp_of(project)["layers"] if one["id"] == name)
