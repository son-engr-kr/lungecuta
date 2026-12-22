"""The project the technique tests share: music at 120 BPM, clips, sounds and a comp of three
shots, and how a test puts a card on it."""
import json

from click.testing import CliRunner

from clips import BEATS, clip_with_sound, comp_json, make_clip, paced_clip, put_comp, write_music, write_record
from lungecuta.cli import main
from lungecuta.comp import load_comp, resolve
from lungecuta.library import BUILT_IN
from lungecuta.media import Project
from lungecuta.schema.technique import Technique

CARDS = sorted(path.stem for path in (BUILT_IN / "techniques").glob("*.json"))
SHOTS = [{"media": "C0002", "source": f"f:{40 * k}"} for k in range(5)]
GIVEN = {
    "beat-cuts": {"shots": SHOTS[:3]}, "accelerating-cuts": {"shots": SHOTS}, "clones": {"moments": ["2s", "f:-30"]},
    "match-cut": {"was_at": [0.4, 0.5], "was_size": 0.4, "is_at": [0.55, 0.45], "is_size": 0.3},
    "action-on-the-beat": {"moment": "f:140"}, "speed-ramp": {"moment": "f:150"}, "fast-forward": {"speed": 2.5, "to": "b:9"},
    "split-screen": {"shots": SHOTS[:3], "to": "b:10", "focus": [0.1, 0.5]}, "double-exposure": {"media": "C0003"},
    "text-behind-person": {"text": "SEOUL"}, "freeze-cutout": {"text": "MINA"}, "kinetic-title": {"text": "one two\nthree"},
    "word-captions": {"lines": [{"at": "b:4", "to": "b:6", "words": [{"at": "b:4", "text": "here"}, {"at": "b:5", "text": "we"}]}]},
    "rgb-pulse": {"to": "b:8"}, "riser-into-hit": {"hit": "boom", "riser": "riser"}, "sounds-on-cuts": {"sounds": ["boom", "tick"]},
    "silence-before-the-drop": {"black": True}, "whip": {"sound": "boom"}, "zoom-punch": {"times": 3}, "flash": {"times": 2},
    "slow-push": {"drift": [0.02, 0]}, "boomerang": {"soft": True}, "handheld": {}, "echo-trail": {"count": 2}}
AT = {"cut": "b:4", "shot": "b:5", "comp": "b:12", "whole": None}
AT_ITS_OWN = {"beat-cuts": "b:4", "split-screen": "b:6", "kinetic-title": "b:4", "rgb-pulse": "b:4", "glitch": "b:4",
              "j-cut": "b:4", "slow-push": None}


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


def card(name):
    return Technique.model_validate_json((BUILT_IN / "techniques" / f"{name}.json").read_text(encoding="utf-8"))


def put(project, name, **given):
    technique = card(name)
    at = AT_ITS_OWN.get(name, AT[technique.on])
    args = ["op", "technique", "main", name, *([] if at is None else ["--at", at]),
            *(["--layer", "two"] if at is None and technique.on == "shot" else [])]
    given = GIVEN.get(name, {}) | given
    return run(project, *args, *(["--params", json.dumps(given)] if given else []))
