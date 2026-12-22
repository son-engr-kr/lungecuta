"""Where what an agent draws on is kept (docs/design/11-craft.md): a project's own files, the
person's library on this machine, and what lungecuta ships in `data/`. A name is looked up in
that order, so a project's technique stands in for the person's of the same name, and the
person's for lungecuta's."""
from __future__ import annotations

import os
from pathlib import Path

BUILT_IN = Path(__file__).resolve().parent / "data"


def personal() -> Path:
    """The person's library: techniques and taste that every project of theirs sees. It is
    `$LUNGECUTA_LIBRARY`, or lungecuta's folder in Application Support."""
    named = os.environ.get("LUNGECUTA_LIBRARY")
    return Path(named) if named else Path.home() / "Library" / "Application Support" / "lungecuta"


def shelves(project: Path | None) -> dict[str, Path]:
    """The places a name is looked up in, in order, by what they are called to the agent."""
    return ({} if project is None else {"project": project}) | {"library": personal(), "lungecuta": BUILT_IN}


def files(folder: str, pattern: str, project: Path | None) -> dict[str, tuple[str, Path]]:
    """Every file of `folder` by its stem, with the shelf it is taken from."""
    found: dict[str, tuple[str, Path]] = {}
    for shelf, place in shelves(project).items():
        for path in sorted((place / folder).glob(pattern)):
            found.setdefault(path.stem, (shelf, path))
    return found
