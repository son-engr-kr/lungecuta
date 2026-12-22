"""Craft notes and taste (src/lungecuta/craft.py): every note lungecuta ships says only what is
there, and what a person likes is kept and shown beside it."""
import json
import re
from datetime import date

import click
import pytest
from click.testing import CliRunner

from lungecuta.cli import main
from lungecuta.craft import ORDER, notes, said_in_short
from lungecuta.library import BUILT_IN

NOTES = sorted((BUILT_IN / "craft").glob("*.md"))
CARDS = {path.stem for path in (BUILT_IN / "techniques").glob("*.json")}
PARAMETERS = {name for path in (BUILT_IN / "techniques").glob("*.json") for name in json.loads(path.read_text()).get("params", {})}


def run(*args, project=None, fails=False):
    result = CliRunner().invoke(main, [*args, *(["--project", str(project)] if project else [])])
    assert (result.exit_code != 0) == fails, result.output + repr(result.exception)
    return str(result.exception) if fails else json.loads(result.output)


def test_the_topics_come_in_the_order_an_edit_meets_them():
    assert {path.stem for path in NOTES} == set(ORDER)
    assert list(notes(None)) == list(ORDER)


@pytest.mark.parametrize("path", NOTES, ids=lambda path: path.stem)
def test_a_note_names_only_what_there_is(path):
    text = path.read_text()
    title, short = said_in_short(text)
    assert title.lower().startswith(path.stem) and 20 < len(short) < 200
    assert "\u2014" not in text  # no em dashes
    # every command in it exists, with its options, and so does every technique it names
    for said in re.findall(r"`lungecuta ([^`]*)`", text):
        words = said.split()
        command = main.commands[words[0]]
        if isinstance(command, click.Group) and len(words) > 1:
            command = command.commands[words[1]]
        options = {flag for param in command.params for flag in param.opts}
        assert {word for word in words if word.startswith("--")} <= options, said
        if words[0] == "craft" and len(words) > 1 and words[1].islower():
            assert words[1] in ORDER, said
    for name in re.findall(r"`([a-z]+(?:-[a-z]+)*)`", text):
        known = CARDS | PARAMETERS | set(ORDER) | {"add", "effects"} | FIELDS
        assert name in known, f"{path.stem} names `{name}`"
    # each number in brackets has its source, and each source is used
    body, _, sources = text.partition("## Sources")
    cited = {int(n) for several in re.findall(r"\[(\d+(?:, \d+)*)\]", body) for n in several.split(", ")}
    listed = {int(n) for n in re.findall(r"^(\d+)\. ", sources, re.M)}
    assert cited == listed, f"cites {cited}, lists {listed}"
    assert sources.count("http") >= len(listed)


# what a note may name in code that is not a technique: fields that commands print and grades take
FIELDS = {"pace", "parts", "signals", "joins", "action", "calm", "main", "eye"}


def test_a_topic_is_shown_with_what_the_person_said_of_it(tmp_path, library):
    from lungecuta.project import init_project

    project = init_project(tmp_path / "edit.lungecuta")
    run("taste", "--add", "No sentimental lines.", "--about", "type", "--everywhere", project=project)
    added = run("taste", "--add", "Hold the last shot  longer.", "--about", "pace", project=project)
    today = date.today().isoformat()
    assert added["added"] == f"Hold the last shot longer. ({today})" and added["file"] == str(project / "taste.md")
    run("taste", "--add", "Slow is fine.", "--about", "pace", project=project)
    run("taste", "--add", "I like rain.", project=project)
    pace = run("craft", "pace", project=project)
    assert pace["taste"] == {"project": f"- Hold the last shot longer. ({today})\n- Slow is fine. ({today})"}
    assert run("craft", "type", project=project)["taste"] == {"library": f"- No sentimental lines. ({today})"}
    assert run("craft", "cuts", project=project)["taste"] == {}
    whole = run("taste", project=project)["taste"]
    assert [one["from"] for one in whole] == ["project", "library"] and "## general" in whole[0]["text"]
    assert run("status", project=project)["taste"] == whole  # an agent that arrives sees it
    assert (library / "taste.md").is_file()


def test_a_topics_taste_takes_in_the_headings_below_it(tmp_path):
    from lungecuta.project import init_project

    project = init_project(tmp_path / "edit.lungecuta")
    (project / "taste.md").write_text("# Mine\n\n## Pace\n\nslow\n\n### on phones\n\nquicker\n\n## Type\n\nsmall\n")
    assert run("craft", "pace", project=project)["taste"]["project"] == "slow\n\n### on phones\n\nquicker"
    assert run("craft", "type", project=project)["taste"]["project"] == "small"
    run("taste", "--add", "never shout", "--about", "type", project=project)
    assert run("craft", "type", project=project)["taste"]["project"].splitlines()[-1].startswith("- never shout")


def test_a_project_or_a_person_can_write_a_note(tmp_path, library):
    from lungecuta.project import init_project

    project = init_project(tmp_path / "edit.lungecuta")
    for place, name, text in ((library, "dogs", "# Dogs\n\nKeep the camera low.\n"), (project, "pace", "# Pace\n\nOurs.\n")):
        (place / "craft").mkdir()
        (place / "craft" / f"{name}.md").write_text(text)
    topics = {one["topic"]: one for one in run("craft", project=project)["topics"]}
    assert topics["dogs"] == {"topic": "dogs", "says": "Keep the camera low.", "from": "library"}
    assert list(topics) == [*ORDER, "dogs"] and topics["pace"]["from"] == "project"
    assert run("craft", "pace", project=project)["text"] == "# Pace\n\nOurs.\n"
    run("taste", "--add", "Any dog at all.", "--about", "dogs", project=project)
    assert "no craft note" in run("craft", "cats", project=project, fails=True)
    assert "no craft topic" in run("taste", "--add", "x", "--about", "cats", project=project, fails=True)
    assert "give it with --add" in run("taste", "--everywhere", project=project, fails=True)


def test_craft_is_there_without_a_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert len(run("craft")["topics"]) == len(ORDER) and run("craft", "cuts")["from"] == "lungecuta"
    assert "no project here" in run("taste", "--add", "x", fails=True)
