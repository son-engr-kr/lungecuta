"""What every lungecuta command shares: JSON output, finding the project, the common
options, and the `lungecuta` group itself."""
from __future__ import annotations

import inspect
import json
import sys
import time
from pathlib import Path
from typing import Any

import click
from pydantic import BaseModel
from pydantic_core import PydanticUndefined

from .. import activity
from ..media import Project
from ..project import find_project, nearest_project


def print_json(data: Any) -> None:
    """Numbers and paths go to stdout as one JSON object, so an agent can parse them."""
    click.echo(json.dumps(data, ensure_ascii=False))


RAN_IN = "lungecuta.ran_in"  # context meta: the project a command runs in, the command and its parameters


def _logged_in(directory: Path) -> None:
    """Have the command that is running logged in the project at `directory` when it ends
    (`activity.py`)."""
    context = click.get_current_context(silent=True)
    if context is not None:
        names, at = [], context
        while at.parent is not None:
            names.append(at.info_name)
            at = at.parent
        context.meta[RAN_IN] = {"directory": directory, "command": " ".join(reversed(names)), "params": context.params}


def project_of(directory: Path | None) -> Project:
    """`--project DIR`, or else the nearest project.json above the current directory. The
    command asking is logged in that project."""
    project = Project.load(find_project(directory or Path.cwd()))
    _logged_in(project.directory)
    return project


def project_if_any(directory: Path | None) -> Path | None:
    """The same for a command that answers outside a project too (what lungecuta itself and
    the person's library hold): the project's directory, or None where there is none."""
    found = nearest_project(Path.cwd()) if directory is None else find_project(directory)
    if found is not None:
        _logged_in(found)
    return found


project_option = click.option(
    "--project",
    "project_dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="The project directory; by default the nearest one holding project.json.",
)


threads_option = click.option(
    "--threads", type=click.IntRange(min=1), help="OpenColorIO threads; by default the machine's core count."
)


class Group(click.Group):
    """The `lungecuta` group: a command that fails prints its failure as its one JSON object
    (`{"ok": false, "error": {...}}`: the exception's type and its message, which carries a
    graphics page's error and console when a page failed), then fails as it would have, the
    traceback on stderr and exit status 1 (09-agent-interface.md, Output conventions).
    Click's own exits and usage errors pass as they are."""

    def invoke(self, context: click.Context) -> Any:
        try:
            return super().invoke(context)
        except (click.exceptions.Exit, click.exceptions.Abort, click.ClickException, SystemExit):
            raise
        except Exception as error:  # the boundary: reported in the JSON result, then raised again
            print_json({"ok": False, "error": {"type": type(error).__name__, "message": str(error)}})
            raise


@click.group(cls=Group)
@click.pass_context
def main(context: click.Context) -> None:
    """lungecuta: edit short, music-driven pieces shot in log, with an AI agent."""
    started = time.time()

    def log() -> None:
        ran = context.meta.get(RAN_IN)
        if ran is None:  # a command outside any project: setup, doctor, init
            return
        failure = sys.exc_info()[1]  # the command's exception, while the context closes
        ok = failure is None or (isinstance(failure, click.exceptions.Exit) and failure.exit_code == 0)
        activity.record(ran["directory"], ran["command"], ran["params"], started, ok)

    context.call_on_close(log)


def parameter_name(param: click.Parameter) -> str:
    """The name a parameter has outside the command line, in the MCP tools and a batch's
    steps: an option's long flag without its dashes (`media` for `--media`, `for` for
    `--for`), an argument's own name."""
    if isinstance(param, click.Option):
        flag = max(param.opts, key=len)
        return flag.lstrip("-").replace("-", "_")
    return param.name


def argv(words: list[str], command: click.Command, arguments: dict[str, Any]) -> list[str]:
    """The command line that `arguments`, by `parameter_name`, stand for: a list repeats a
    parameter that may be repeated, and is JSON for one that is not, as an object is."""
    known = {parameter_name(param): param for param in command.params if param.name != "help"}
    unknown = set(arguments) - set(known)
    assert not unknown, (f"{' '.join(words)} has no parameter {', '.join(sorted(unknown))} "
                         f"(it has {', '.join(name for name in known if name != 'project')})")
    text = lambda value: json.dumps(value) if isinstance(value, (dict, list, bool)) else str(value)
    out = list(words)
    for name, param in known.items():
        value = arguments.get(name)
        if value is None:
            continue
        many = param.nargs == -1 or (isinstance(param, click.Option) and param.multiple)
        values = value if many and isinstance(value, list) else [value]
        if isinstance(param, click.Argument):
            out += [text(v) for v in values]
        elif param.is_flag:
            if value:
                out.append(max(param.opts, key=len))
        else:
            for v in values:
                out += [max(param.opts, key=len), text(v)]
    return out


def one_of(comp: str | None, key: str | None) -> None:
    assert (comp is None) != (key is None), "name a comp, or a clip with --media, not both and not neither"


def parse_size(text: str) -> tuple[int, int]:
    width, _, height = text.partition("x")
    assert width.isdigit() and height.isdigit(), f"a size is WIDTHxHEIGHT, such as 1920x1080, not {text!r}"
    return int(width), int(height)


size_option = click.option("--size", required=True, help="WIDTHxHEIGHT in pixels, such as 1920x1080.")


rate_option = click.option("--rate", required=True, help="Frame rate as ffprobe writes it: 30000/1001, 25, 60.")


def fields_help(title: str, model: type[BaseModel], only: tuple[str, ...] | None = None) -> str:
    """A model's fields as a block of help text: each field's name, its default and its
    description, taken from the schema itself so that the help cannot disagree with what
    the files take. `\\b` keeps click from rewrapping the lines."""
    doc = " ".join(inspect.cleandoc(model.__doc__ or "").split())
    lines = ["\b", f"{title}: {doc}" if doc else f"{title}:"]
    for name, field in model.model_fields.items():
        if name in ("op", "type", "shape") or (only is not None and name not in only):  # what the title names
            continue
        default = "required" if field.default is PydanticUndefined else json.dumps(field.default)
        lines.append(f"  {field.alias or name} ({default})" + (f": {field.description}" if field.description else ""))
    return "\n".join(lines)
