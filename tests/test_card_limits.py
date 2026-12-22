"""A card can come from anyone (11-craft.md, Techniques): what one may name, how much it may
work out, and what happens to the person's own files."""
import json
import time

import click
import pytest

from lungecuta.arithmetic import DEEPEST, LONGEST, fill, joined, rounded, summed
from lungecuta.cli import main
from lungecuta.cli.common import parameter_name
from lungecuta.library import BUILT_IN
from lungecuta.schema.technique import PATHS, Technique
from stage import comp_of, run

FLASH = json.loads((BUILT_IN / "techniques" / "flash.json").read_text())


def stranger(project, name="stranger", **fields):
    """A card in the project's own folder, made from the flash."""
    (project / "techniques").mkdir(exist_ok=True)
    (project / "techniques" / f"{name}.json").write_text(json.dumps(FLASH | {"id": name} | fields))
    return name


# ---- what it may name --------------------------------------------------------------------------------

@pytest.mark.parametrize(("fields", "said"), [
    ({"pages": ["../../guide.py"]}, "String should match pattern"), ({"pages": ["sub/page.html"]}, "String should match pattern"),
    ({"styles": [FLASH["styles"][0] | {"id": "../flash"}]}, "a style's id is a plain name"),
    ({"styles": [FLASH["styles"][0] | {"id": "flash-{=stops}"}]}, "a style's id is a plain name"),
    ({"steps": [{"op": "captions", "lines": [], "css_file": "/etc/hosts"}]}, "a card's step reads no file (css_file)"),
    ({"steps": [{"op": "batch", "file": "edits.json"}]}, "a card's steps are one edit already"),
    ({"steps": [{"repeat": "k", "times": 2, "items": [{"op": "batch", "ops": "[]"}]}]}, "a card's steps are one edit already"),
    ({"check": ["rm -rf ."]}, "is not a check"), ({"check": ["lungecuta sheet main; rm -rf ."]}, "is not a check"),
    ({"check": ["lungecuta sheet main --out x.png"]}, "is not a check"), ({"check": ["lungecuta rm-comp main"]}, "is not a check")])
def test_a_card_names_nothing_outside_its_project(stage, fields, said):
    name = stranger(stage, **fields)
    before = comp_of(stage)
    for command in (["op", "technique", "main", name, "--at", "b:5"], ["technique", name], ["technique", name, "--everywhere"]):
        refused = run(stage, *command, fails=True)
        assert "stranger.json is no technique card" in refused and said in refused
    assert comp_of(stage) == before


def test_a_check_is_looked_at_again_once_it_is_worked_out(stage):
    """One that is an expression whole cannot be read before."""
    name = stranger(stage, check=["{='rm -rf ' + comp}"])
    assert "'rm -rf main' is not one lungecuta command that looks" in run(stage, "op", "technique", "main", name, "--at", "b:5", fails=True)


def test_every_file_an_operation_reads_is_kept_from_cards():
    """`PATHS` holds the name a step gives each parameter of an operation that opens a file of any name."""
    opened = {parameter_name(parameter) for command in main.commands["op"].commands.values() for parameter in command.params
              if isinstance(parameter.type, click.Path)}
    assert opened - {"project"} == PATHS  # a step gives no project: every one is on the batch's own


def test_a_technique_does_not_lead_back_to_itself(stage):
    for name, other in (("here", "there"), ("there", "here")):
        stranger(stage, name, steps=[{"op": "technique", "name": other, "at": "{=at}"}], check=["lungecuta lint main"],
                 styles=[], params={}, let={}, must=[])
    before = comp_of(stage)
    said = run(stage, "op", "technique", "main", "here", "--at", "b:5", fails=True)
    assert "here > there > here: a technique whose steps lead back to itself" in said and comp_of(stage) == before


def test_a_kept_card_never_writes_over_another(stage, library):
    name = stranger(stage, "flash", looks="A soft blink.")
    mine = library / "techniques" / "flash.json"
    mine.parent.mkdir(parents=True)
    mine.write_text(json.dumps(FLASH | {"name": "My flash"}))
    said = run(stage, "technique", name, "--everywhere", fails=True)
    assert "the library has another" in said and "nothing was written" in said
    assert json.loads(mine.read_text())["name"] == "My flash"
    mine.unlink()
    run(stage, "technique", name, "--everywhere")
    run(stage, "technique", name, "--everywhere")  # the same one again is no other


# ---- how much it may work out ------------------------------------------------------------------------

LARGE = {"sum": summed, "join": joined, "round": rounded, "len": len, "p": ["a"] * 10_000, "b": "b" * 100_000}


@pytest.mark.parametrize(("value", "said"), [
    ([{"repeat": "i", "times": 5000, "items": [{"repeat": "j", "times": 5000, "items": ["{=i * j}"]}]}], "more working out than a card may"),
    ("{=join(p, b)}", "a text of over"), ("{=9 ** 9 ** 9}", "OverflowError"), ("{=" + "*".join(["99999999999"] * 20) + "}", "too large"),
    ("{=round(5, 0 - 1000000000)}", "0 to 12 decimals"), ("{=sum([[1], [2]], [])}", "TypeError"), ("{=1 / 0}", "ZeroDivisionError"),
    ("{='a' * 1000000}", "are not both numbers"), ("{=" + "-" * (DEEPEST + 5) + "1}", "expressions inside one another"),
    ("{=" + " " * LONGEST + "1}", "letters in one expression"), ("{=(0 - 8) ** 0.5}", "is no value a card can have"),
    ("{=len}", "is no value a card can have"), ([{"repeat": "i", "times": 20_000, "items": [1]}], "repeated 20000 times")])
def test_a_card_that_asks_for_too_much_is_refused_at_once(value, said):
    began = time.monotonic()
    with pytest.raises(AssertionError, match=said.replace("(", r"\(")):
        fill(value, LARGE)
    assert time.monotonic() - began < 5


def test_a_card_can_put_on_only_so_many_steps(stage):
    steps = [{"repeat": "k", "times": 2001, "items": [{"op": "style", "layer": "{=layer}", "style": "flash", "at": "{=at}"}]}]
    assert "stranger comes to 2001 steps, over the 2000 of one edit" in run(
        stage, "op", "technique", "main", stranger(stage, steps=steps), "--at", "b:5", fails=True)


def test_a_worked_out_default_is_held_to_its_type_when_it_is(stage):
    """One that is an expression whole passes as the card is read, and says what it is when it is worked out."""
    stops = FLASH["params"]["stops"]
    good, bad = ({"params": FLASH["params"] | {"stops": stops | {"default": text}}} for text in ("{=1 if on_grid else 2}", "{='much'}"))
    assert run(stage, "op", "technique", "main", stranger(stage, **good), "--at", "b:5")["params"]["stops"] == 1
    assert "stops is a number, not 'much'" in run(stage, "op", "technique", "main", stranger(stage, **bad), "--at", "b:5", fails=True)
    with pytest.raises(ValueError, match="its default is a number, not 'much'"):
        Technique.model_validate(FLASH | {"params": FLASH["params"] | {"stops": stops | {"default": "much"}}})
