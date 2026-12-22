"""What an agent decides by (docs/design/11-craft.md, Craft and taste): `lungecuta craft`, notes
on editing that lungecuta ships and a person or a project can add to or replace, and
`lungecuta taste`, what this person likes, in their words.

A note is a Markdown file, `craft/TOPIC.md`, on the shelves of `library.py`: its first line
is its title and its next paragraph what it says in short. Taste is one file a shelf,
`taste.md`, the project's and the person's: free text that the person or the agent writes,
where a line under a heading named as a topic is shown with that topic's note. The notes are
general and the taste is this person's, so where they disagree the taste holds.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from .files import content_hash, replace_if_unchanged, write_new
from .library import files, personal

TASTE = "taste.md"
# lungecuta's topics in the order an edit meets them; a project's or a person's own come after
ORDER = ("start", "story", "pace", "cuts", "music", "motion", "frame", "type", "colour", "sound", "social", "moods", "mistakes")
WINS = "what the person wants wins over the note; where two of their lines disagree, the later one holds"
_NEW = "# Taste\n\nWhat this person likes and does not, in their words. `lungecuta taste --add` adds a line.\n"


def notes(project: Path | None) -> dict[str, tuple[str, Path]]:
    """Every craft note by its topic, with the shelf it is from, in reading order."""
    found = files("craft", "*.md", project)
    return {topic: found[topic] for topic in sorted(found, key=lambda t: (ORDER.index(t) if t in ORDER else len(ORDER), t))}


def said_in_short(text: str) -> tuple[str, str]:
    """A note's title and what it says in short: its first line and its next paragraph."""
    title, _, rest = text.partition("\n")
    assert title.startswith("# "), f"a craft note starts with its title, `# Pace`, not {title!r}"
    return title[2:].strip(), " ".join(rest.strip().split("\n\n", 1)[0].split())


def _tastes(project: Path | None) -> dict[str, Path]:
    """The taste files there are, the project's first."""
    places = ({} if project is None else {"project": project / TASTE}) | {"library": personal() / TASTE}
    return {shelf: path for shelf, path in places.items() if path.is_file()}


def _under(text: str, topic: str) -> str:
    """What a taste file says under the heading of `topic`, whatever the heading's level, the
    headings below it included: up to the next one that is as high or higher."""
    out, level = [], 0
    for line in text.splitlines():
        heading = re.match(r"(#+)\s+(.*)", line)
        if heading and heading[2].strip().lower() == topic:
            level = len(heading[1])
        elif heading and len(heading[1]) <= level:
            level = 0
        elif level:
            out.append(line)
    return "\n".join(out).strip()


def craft(topic: str | None, project: Path | None) -> dict[str, Any]:
    """What `lungecuta craft` prints: the topics there are, or one note whole with what the
    person's taste says on it."""
    found = notes(project)
    if topic is None:
        topics = []
        for name, (shelf, path) in found.items():
            title, short = said_in_short(path.read_text())
            topics.append({"topic": name, "says": short, "from": shelf})
        return {"topics": topics, "taste": [str(path) for path in _tastes(project).values()],
                "whole": "lungecuta craft TOPIC", "wins": WINS}
    assert topic in found, f"no craft note {topic!r}; there are {', '.join(found)}"
    shelf, path = found[topic]
    taste = {kind: said for kind, place in _tastes(project).items() if (said := _under(place.read_text(), topic))}
    return {"topic": topic, "from": shelf, "file": str(path), "text": path.read_text(), "taste": taste, "wins": WINS}


def taste(project: Path | None) -> dict[str, Any]:
    """What `lungecuta taste` prints: the project's and the person's taste, whole."""
    found = _tastes(project)
    return {"taste": [{"from": shelf, "file": str(path), "text": path.read_text()} for shelf, path in found.items()],
            "wins": WINS}


def add_taste(text: str, about: str | None, everywhere: bool, project: Path | None) -> dict[str, Any]:
    """Write one line of taste, dated, under its topic's heading (made if it is not there), in
    the project's file or, for all the person's projects, in their library's."""
    line = " ".join(text.split())
    assert line, "there is nothing to add"
    assert everywhere or project is not None, "no project here: --everywhere keeps it for all of the person's projects"
    if about is not None:
        known = notes(project)
        assert about in known, f"no craft topic {about!r}; there are {', '.join(known)}"
    path = (personal() if everywhere else project) / TASTE
    entry = f"- {line} ({date.today().isoformat()})"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        write_new(path, _NEW)
    read = content_hash(path)
    lines = path.read_text().rstrip("\n").split("\n")
    heading = "general" if about is None else about
    at = next((k for k, row in enumerate(lines) if re.fullmatch(rf"#+\s+{re.escape(heading)}\s*", row, re.I)), None)
    if at is None:
        lines += ["", f"## {heading}", "", entry]
    else:
        end = next((k for k in range(at + 1, len(lines)) if re.match(r"#+\s", lines[k])), len(lines))
        while end > at + 1 and not lines[end - 1].strip():
            end -= 1
        lines[end:end] = ([""] if end == at + 1 else []) + [entry]
    replace_if_unchanged(path, read, "\n".join(lines) + "\n")
    return {"added": entry[2:], "about": heading, "from": "library" if everywhere else "project", "file": str(path)}
