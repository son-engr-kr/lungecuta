"""Several operations on one comp as one edit: `lungecuta op batch`, and what a technique runs.

A step is an object naming an `op` and giving its command's own arguments, by the names
`lungecuta commands` and the MCP tools give them: {"op": "style", "layer": "shot1", "style":
"push", "at": "b:8"}. `"as": "hit"` names the layer a step makes (the first it adds, or the
part `isolate` sets apart), and `"$hit"` stands for it where a step after it names a layer.
Each step runs as its command would, on the comp as the step before left it, and the comp is
checked and written once, at the end, with the pages and styles the steps wrote; one that
fails leaves the project as it was."""
from __future__ import annotations

import contextlib
import io
import json
import re
from pathlib import Path
from typing import Any

import click

from .. import ops
from ..media import Project
from ..ops.edit import _resolves
from .common import RAN_IN, argv

NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
LAYERS = {"layer", "layers", "left", "right", "above", "below", "under", "voices"}  # the parameters that name layers


def _given(key: str, value: Any, names: dict[str, str]) -> Any:
    """A step's value with the layers it names (`$hit`) in their place: where it names layers,
    and among a technique's `params`, where one can. Any other text is what it is ("$100 off")."""
    if isinstance(value, list):
        return [_given(key, item, names) for item in value]
    if key == "params" and isinstance(value, dict):
        return {name: names.get(item[1:], item) if isinstance(item, str) and item.startswith("$") else item
                for name, item in value.items()}
    if key in LAYERS and isinstance(value, str) and value.startswith("$"):
        assert value[1:] in names, f"no earlier step is named {value[1:]!r} ({', '.join(names) or 'none is named'})"
        return names[value[1:]]
    return value


def run_steps(group: click.Group, project: Project, comp: str, steps: list[dict[str, Any]],
              files: dict[Path, str] | None = None) -> dict[str, Any]:
    """Run `steps` of the op group on `comp` as one edit, with the `files` they need written first."""
    assert isinstance(steps, list) and steps, "a batch needs a list of steps"
    context = click.get_current_context()
    ran_in = context.meta.get(RAN_IN)
    edit = ops.Edit.open(project, comp)
    names: dict[str, str] = {}
    with edit.whole():
        for path, text in (files or {}).items():
            edit.beside(path, text)
        try:
            _run(group, project, comp, steps, edit, names, context)
        finally:
            if ran_in is not None:
                context.meta[RAN_IN] = ran_in  # the log names the command that ran the steps, not the last of them
        try:
            _resolves(project, edit)
        except AssertionError as error:
            raise AssertionError(f"what the steps leave cannot be shown: {error}; comp {comp} is as it was") from error
        return edit.save() | ({"names": names} if names else {})


def _run(group: click.Group, project: Project, comp: str, steps: list[dict[str, Any]], edit: ops.Edit,
         names: dict[str, str], context: click.Context) -> None:
    """Each step on the edit held open, the layers they name put in `names`."""
    with edit.held():
        for number, step in enumerate(steps, 1):
            where = f"step {number} of {len(steps)}"
            assert isinstance(step, dict) and step.get("op") in group.commands, (
                f"{where}: {json.dumps(step)[:200]}; a step names its op ({', '.join(sorted(group.commands))})")
            words, command = ["op", step["op"]], group.commands[step["op"]]
            alias = step.get("as")
            assert alias is None or (isinstance(alias, str) and NAME.fullmatch(alias) and alias not in names), (
                f"{where}: {alias!r} is not a new name for a layer")
            printed = io.StringIO()
            try:
                given = {key: _given(key, value, names) for key, value in step.items() if key not in ("op", "as")}
                assert "comp" not in given and "project" not in given, "every step is on the batch's own comp"
                args = argv(words, command, {"comp": comp, "project": str(project.directory)} | given)[len(words):]
                with contextlib.redirect_stdout(printed):
                    command.main(args=args, prog_name=" ".join(words), standalone_mode=False, parent=context)
            except Exception as error:  # reported with the step it came from, then raised
                raise AssertionError(f"{where}, {step['op']}: {getattr(error, 'message', None) or error}; "
                                     f"comp {comp} is as it was") from error
            made = json.loads(printed.getvalue())
            if alias is not None:
                assert made.get("layer") or made.get("added"), f"{where}, {step['op']}, adds no layer to name {alias!r}"
                names[alias] = made.get("layer") or made["added"][0]
