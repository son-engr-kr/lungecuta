"""lungecuta commands that change a comp or check what changed: the op group, diff, lint and audio-check."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from .. import ops, techniques
from ..schema.comp import (AudioLayer, Cdl, Datamosh, FootageLayer, FootageMotionBlur, Grain, GraphicsLayer, Halation, Lut,
                           Matte, PageMotionBlur, Primary, RgbSplit, Transform, Vignette)
from .common import fields_help, main, print_json, project_of, project_option
from .steps import run_steps

PUTTING_ON = "lungecuta.putting_on"  # in click's context: the techniques being put on, outermost first, and how many steps each has
MOST_STEPS = 2_000  # of the techniques one edit puts on, those inside one another together

# What a property's value means, for the operations that set one
PROPERTIES = "\n\n".join([
    fields_help("footage, graphics and precomp (transform)", Transform),
    fields_help("footage, graphics and precomp", FootageLayer, ("blend",)),
    fields_help("footage", FootageLayer, ("retime", "step")),
    fields_help("footage motion blur (shutter is its shutter_deg, footage_blur its footage: true or false)",
                FootageMotionBlur, ("shutter_deg", "footage", "samples")),
    fields_help("graphics motion blur (shutter is its shutter_deg)", PageMotionBlur, ("shutter_deg", "samples")),
    fields_help("graphics", GraphicsLayer, ("resolution",)),
    fields_help("audio", AudioLayer, ("gain", "fade_in", "fade_out"))])


@main.command("audio-check")
@click.argument("comp")
@click.option("--from", "start", help="Where the span starts, as a comp position (the comp's start when absent).")
@click.option("--to", "end", help="Where it ends (the comp's end when absent).")
@project_option
def audio_check_command(comp: str, start: str | None, end: str | None, project_dir: Path | None) -> None:
    """For every cut a viewer sees in the span, its offset in milliseconds to the nearest beat (and
    whether that beat is a downbeat) and to the nearest onset of the mix (SuperFlux;
    onsets lead hits by 5 to 10 ms); the onsets found; the mix's RMS on every half beat
    (dBFS, before the master chain) and its slope in dB per beat, which says whether a
    build climbs."""
    from ..audio_check import audio_check

    print_json(audio_check(project_of(project_dir), comp, start, end))


@main.command("lint")
@click.argument("comp")
@project_option
def lint_command(comp: str, project_dir: Path | None) -> None:
    """The past projects' review rules a machine can check, as warnings, each threshold in
    project.json's `lint`: graphics on screen long enough to read, no source frame shown by
    two layers, a licence record on every music file and sound, no sound repeated on
    consecutive sound layers, no frame with nothing on screen. The rules not checked yet
    are listed (flashes are checked on a render, by lungecuta flash)."""
    from ..lint import lint

    print_json(lint(project_of(project_dir), comp))


@main.command("diff")
@click.argument("comp")
@click.argument("before", default="HEAD")
@click.argument("after", default="working")
@project_option
def diff_command(comp: str, before: str, after: str, project_dir: Path | None) -> None:
    """What changed in COMP between two revisions, in editing terms. A revision is a git
    revision of the repository the project is in, a path to a comp file, or `working`
    (the file as it is now); by default HEAD against working."""
    from ..diff import diff

    print_json(diff(project_of(project_dir), comp, before, after))


@main.group()
def op() -> None:
    """Edit operations on a comp, the same functions the editor calls (06-editing.md).

    Amounts are signed spans: f:-3, -0.5s, b:1, b:-0.5 (a beat amount counts beats on the
    comp's grid). A changed value keeps the unit it was written in. The comp is written
    only if it is still the file that was read; the changes are printed in editing terms.
    """


@op.command("move")
@click.argument("comp")
@click.argument("layer")
@click.option("--by", required=True, help="How far: a signed span.")
@project_option
def op_move(comp: str, layer: str, by: str, project_dir: Path | None) -> None:
    """Move LAYER: its start changes, and its keys, in and out points come along."""
    print_json(ops.move(project_of(project_dir), comp, layer, by))


@op.command("trim")
@click.argument("comp")
@click.argument("layer")
@click.option("--in", "in_", help="Move the in point by this signed span.")
@click.option("--out", help="Move the out point by this signed span.")
@project_option
def op_trim(comp: str, layer: str, in_: str | None, out: str | None, project_dir: Path | None) -> None:
    """Move LAYER's in or out point; its start, keys and source stay."""
    assert (in_ is None) != (out is None), "give --in or --out"
    print_json(ops.trim(project_of(project_dir), comp, layer, "in" if in_ else "out", in_ or out))


@op.command("slip")
@click.argument("comp")
@click.argument("layer")
@click.option("--by", required=True, help="How far, in source time: f:-3 at the media's rate, or seconds.")
@project_option
def op_slip(comp: str, layer: str, by: str, project_dir: Path | None) -> None:
    """Move the content under LAYER's fixed in and out points (its source start)."""
    print_json(ops.slip(project_of(project_dir), comp, layer, by))


@op.command("slide")
@click.argument("comp")
@click.argument("layer")
@click.option("--by", required=True, help="How far: a signed span, counted from the layer's in point.")
@project_option
def op_slide(comp: str, layer: str, by: str, project_dir: Path | None) -> None:
    """Slide LAYER between its neighbours: it moves with its content, the layer before it
    ends later or earlier and the layer after it starts later or earlier with it."""
    print_json(ops.slide(project_of(project_dir), comp, layer, by))


@op.command("roll")
@click.argument("comp")
@click.argument("left")
@click.argument("right")
@click.option("--by", required=True, help="How far the cut moves: a signed span.")
@project_option
def op_roll(comp: str, left: str, right: str, by: str, project_dir: Path | None) -> None:
    """Move the cut between LEFT and RIGHT: LEFT's out and RIGHT's in move together."""
    print_json(ops.roll(project_of(project_dir), comp, left, right, by))


@op.command("ripple-delete")
@click.argument("comp")
@click.argument("layer")
@project_option
def op_ripple_delete(comp: str, layer: str, project_dir: Path | None) -> None:
    """Remove LAYER and move every later layer earlier by its length (the music the beat
    grid comes from stays)."""
    print_json(ops.ripple_delete(project_of(project_dir), comp, layer))


@op.command("split")
@click.argument("comp")
@click.argument("layer")
@click.option("--at", required=True, help="Where, as a comp position.")
@project_option
def op_split(comp: str, layer: str, at: str, project_dir: Path | None) -> None:
    """Cut LAYER in two at a comp position; the second part is LAYER.2."""
    print_json(ops.split(project_of(project_dir), comp, layer, at))


@op.command("place")
@click.argument("comp")
@click.argument("media")
@click.option("--at", required=True, help="The comp position the layer starts at.")
@click.option("--for", "length", help="How long the layer runs, a span from --at (b:4, f:48, 2s), written as "
              "given; as long as the media lasts, up to the comp's end, when neither this nor --to is given.")
@click.option("--to", help="The comp position the layer ends at, instead of --for (b:4 from --at 0s, before the "
              "first beat, is written as the frame b:4 lands on).")
@click.option("--source", help="The source in point: f:N at the media's own rate or seconds for footage, seconds "
              "for sound; its first frame or sample when absent.")
@click.option("--size", type=click.Choice(["fit", "fill", "own"]), default="fit", show_default=True,
              help="Footage of another size: scaled to fit the comp (all of it seen), to fill it (cropped), or at "
                   "its own size.")
@click.option("--anchor", type=click.Choice(["start", "peak", "rise", "speech"]),
              help="A sound: the point of it that lands on --at, its first sample when absent; speech, for a "
                   "voice-over line, is where its first word begins, the silence before it playing earlier.")
@click.option("--gain", type=float, help="A sound: its gain in dB (0, unity, when absent).")
@click.option("--fade-in", help="A sound: a span from its in point over which it rises from silence (f:3, 0.2s).")
@click.option("--fade-out", help="A sound: a span before its out point over which it falls to silence.")
@project_option
def op_place(comp: str, media: str, at: str, length: str | None, to: str | None, source: str | None, size: str,
             anchor: str | None, gain: float | None, fade_in: str | None, fade_out: str | None,
             project_dir: Path | None) -> None:
    """Put MEDIA on the comp at a position, from a source in point, for a length or as long
    as it lasts: footage under any graphics, scaled to the comp as --size says, music and
    sounds as audio layers. One place per shot builds a cut: `--at b:8 --for b:4 --source
    2.5s`. A voice-over line goes on its first word with `--anchor speech`. The result's
    `added` names the layer made."""
    print_json(ops.place(project_of(project_dir), comp, media, at, size, length, source, to, anchor=anchor,
                         gain=gain, fade_in=fade_in, fade_out=fade_out))


@op.command("graphic")
@click.argument("comp")
@click.argument("page")
@click.option("--at", required=True, help="The comp position the layer starts at.")
@click.option("--for", "length", help="How long it runs, a span from --at (b:2, 1.5s), written as given.")
@click.option("--to", help="The comp position it ends at, instead of --for.")
@click.option("--params", help="A JSON object handed to the page as its params.")
@project_option
def op_graphic(comp: str, page: str, at: str, length: str | None, to: str | None, params: str | None,
               project_dir: Path | None) -> None:
    """Put the web page PAGE (graphics/NAME.html: it sets window.ready and draws layer time
    t in window.renderAt(t)) on top of the comp at a position for a length, in display
    space over everything, with --params handed to it."""
    import json

    given = None if params is None else json.loads(params)
    assert given is None or isinstance(given, dict), f"--params is a JSON object, not {params}"
    print_json(ops.graphic(project_of(project_dir), comp, page, at, length, given, to))


@op.command("params")
@click.argument("comp")
@click.argument("layer")
@click.option("--params", required=True, help='What to change as JSON: \'{"text": "NOW", "css": null}\'; null takes a param '
              "off, and those not named stay.")
@project_option
def op_params(comp: str, layer: str, params: str, project_dir: Path | None) -> None:
    """Change what graphics LAYER's page is handed: a title's words, its size, its CSS, what a
    technique wrote for its page."""
    given = json.loads(params)
    assert isinstance(given, dict) and given, f"--params is a JSON object naming what to change, not {params}"
    print_json(ops.params(project_of(project_dir), comp, layer, given))


@op.command("captions")
@click.argument("comp")
@click.option("--lines", help='The lines as JSON, in comp positions: \'[{"at": "b:8", "to": "b:12", "text": "Here we '
                              'go"}, {"at": "12.5s", "to": "14s", "words": [{"at": "12.5s", "text": "one"}, '
                              '{"at": "13s", "text": "two"}], "class": "loud"}]\'.')
@click.option("--file", "lines_file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="The lines as a JSON file, instead of --lines.")
@click.option("--voices", help="Voice-over layers (lungecuta voice) whose words are the lines, instead of --lines: "
                               "layer ids separated by commas, each line where the comp plays it, word by word.")
@click.option("--by", type=click.Choice(["line", "sentence"]), default="line", show_default=True,
              help="With --voices: a caption line for each voice-over line, or for each sentence of it.")
@click.option("--css", help="How the captions look: the page's stylesheet, as CSS.")
@click.option("--css-file", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="The stylesheet as a file, instead of --css.")
@project_option
def op_captions(comp: str, lines: str | None, lines_file: Path | None, voices: str | None, by: str, css: str | None,
                css_file: Path | None, project_dir: Path | None) -> None:
    """Put captions on top of the comp: one layer of lungecuta's captions page
    (graphics/captions.html, the project's own copy once written), each line shown from its
    at to its to, as one div.line in #captions; a line given as words shows each word as a
    span.word that takes the class "said" at its own time. --voices makes the lines of
    what voice-over layers say, word by word where the comp plays them. How they look is the
    stylesheet, yours to write: fonts (system fonts, or files in graphics/ by @font-face),
    size, colour, position, a box behind the text. Each shown line has the CSS variables
    --in (seconds since it came), --out (seconds until it goes) and --progress (0 to 1), and
    each word its --in, to animate by with calc() (CSS transitions and animations run on the
    clock and are refused). For example:

    \b
    #captions { justify-content: flex-end; align-items: center; padding-bottom: 7vh; }
    .line { font: 600 5vh "Apple SD Gothic Neo", sans-serif; color: #fff;
            text-shadow: 0 0.2vh 0.6vh rgba(0,0,0,.6); opacity: min(1, calc(var(--in) / 0.15)); }
    """
    assert [lines, lines_file, voices].count(None) == 2, "give the lines with --lines, --file or --voices"
    assert (css is None) != (css_file is None), "give the look with --css or --css-file"
    look = css if css is not None else css_file.read_text()
    if voices is not None:
        print_json(ops.captions(project_of(project_dir), comp, None, look,
                                voices=[v.strip() for v in voices.split(",")], by=by))
        return
    given = json.loads(lines if lines is not None else lines_file.read_text())
    assert isinstance(given, list), "the lines are a JSON list"
    print_json(ops.captions(project_of(project_dir), comp, given, look))


@op.command("snap")
@click.argument("comp")
@click.argument("layer")
@project_option
def op_snap(comp: str, layer: str, project_dir: Path | None) -> None:
    """Put LAYER's in and out points on the nearest beats, written as beat spans."""
    print_json(ops.snap(project_of(project_dir), comp, layer))


@op.command("style")
@click.argument("comp")
@click.argument("layer")
@click.argument("style")
@click.option("--at", required=True, help="The comp position the style's anchor lands on: a beat (b:64, bar:16), or any "
              "position for a style whose anchor is a cut.")
@click.option("--intensity", type=float, help="0 is no effect, 1 the style as written (its own default when absent).")
@project_option
def op_style(comp: str, layer: str, style: str, at: str, intensity: float | None, project_dir: Path | None) -> None:
    """Place STYLE (styles/STYLE.json) on a footage, graphics or precomp LAYER. A layer
    takes any number of styles, which add up; one with a speed track is the footage's time,
    so it replaces an earlier one with a speed track. The instance stays linked: editing
    the style changes every placement."""
    print_json(ops.style(project_of(project_dir), comp, layer, style, at, intensity))


@op.command("unstyle")
@click.argument("comp")
@click.argument("layer")
@click.argument("style", required=False)
@click.option("--at", help="Only the one anchored at this comp position.")
@project_option
def op_unstyle(comp: str, layer: str, style: str | None, at: str | None, project_dir: Path | None) -> None:
    """Take styles off LAYER: every one, or only STYLE's, or only the one of STYLE at a position."""
    print_json(ops.unstyle(project_of(project_dir), comp, layer, style, at))


@op.command("hit")
@click.argument("comp")
@click.argument("layer")
@click.option("--moment", required=True, help="The source moment: f:N at the media's rate, or seconds (lungecuta moments finds some).")
@click.option("--at", required=True, help="The comp position that shows it (b:16).")
@project_option
def op_hit(comp: str, layer: str, moment: str, at: str, project_dir: Path | None) -> None:
    """Slip footage LAYER so that a moment in its clip (a landing, a clap, a glance) is on
    screen at a comp position, usually a beat. Its in and out points stay."""
    print_json(ops.hit(project_of(project_dir), comp, layer, moment, at))


@op.command("isolate")
@click.argument("comp")
@click.argument("layer")
@click.option("--from", "start", required=True, help="Where the part starts, a comp position.")
@click.option("--to", "end", required=True, help="Where it ends (the first frame after it).")
@click.option("--alone", is_flag=True, help="Delete the rest of the layer (a copy that is only needed there).")
@project_option
def op_isolate(comp: str, layer: str, start: str, end: str, alone: bool, project_dir: Path | None) -> None:
    """Set the part of LAYER between two positions apart as a layer of its own, to treat
    alone: split where the part begins and ends, unless the layer does there already. The
    result's `layer` names it."""
    print_json(ops.isolate(project_of(project_dir), comp, layer, start, end, alone))


@op.command("delete")
@click.argument("comp")
@click.argument("layer")
@project_option
def op_delete(comp: str, layer: str, project_dir: Path | None) -> None:
    """Take LAYER out of COMP and leave its place empty (lungecuta op ripple-delete closes
    the gap)."""
    print_json(ops.delete(project_of(project_dir), comp, layer))


@op.command("duplicate")
@click.argument("comp")
@click.argument("layer")
@click.option("--above", help="The layer to put the copy above (LAYER itself when absent).")
@click.option("--sound", is_flag=True, help="Copy a footage layer's own sound too, for a copy that is heard where LAYER is not.")
@project_option
def op_duplicate(comp: str, layer: str, above: str | None, sound: bool, project_dir: Path | None) -> None:
    """Copy LAYER, with its times, source, look and movement, right above it or above
    another layer: to cut one of the two out with a matte, or to slip it for an echo. A
    footage layer's own sound is not copied unless you ask, so it is not heard twice."""
    print_json(ops.duplicate(project_of(project_dir), comp, layer, above, sound))


@op.command("stack")
@click.argument("comp")
@click.argument("layer")
@click.option("--above", help="The layer to put it right above.")
@click.option("--below", help="The layer to put it right below.")
@project_option
def op_stack(comp: str, layer: str, above: str | None, below: str | None, project_dir: Path | None) -> None:
    """Move LAYER in the stack: a later layer is drawn over an earlier one."""
    print_json(ops.stack(project_of(project_dir), comp, layer, above, below))


@op.command("batch")
@click.argument("comp")
@click.option("--ops", "operations", help='The steps as JSON: \'[{"op": "place", "media": "C0012", "at": "b:8", "for": "b:4", '
              '"as": "jump"}, {"op": "style", "layer": "$jump", "style": "push", "at": "b:8"}]\'.')
@click.option("--file", "plan", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="A JSON file of the steps, instead of --ops.")
@project_option
def op_batch(comp: str, operations: str | None, plan: Path | None, project_dir: Path | None) -> None:
    """Run several operations on COMP as one edit: each step names its `op` and that
    command's own arguments (lungecuta commands lists them); "as" names the layer a step
    adds, for "$name" where a later step names a layer. The comp is written once, after the
    last step, with the styles and pages the steps made, and none of it if one fails."""
    assert (operations is None) != (plan is None), "give the steps with --ops or --file, not both and not neither"
    listed = json.loads(operations if plan is None else plan.read_text(encoding="utf-8"))
    print_json(run_steps(op, project_of(project_dir), comp, listed))


@op.command("technique")
@click.argument("comp")
@click.argument("name")
@click.option("--at", help="Where: the cut, or a position the shot is on screen (b:16).")
@click.option("--layer", help="The shot it goes on; for a technique on a cut, the one after the cut, or both as BEFORE,AFTER.")
@click.option("--params", help='What to set, as JSON: \'{"amount": 1.2, "length": "0.2s"}\' (lungecuta technique NAME '
              'lists the parameters, what each changes and where its default is from).')
@click.option("--show", is_flag=True, help="Print what it would write and run, and change nothing.")
@project_option
def op_technique(comp: str, name: str, at: str | None, layer: str | None, params: str | None, show: bool,
                 project_dir: Path | None) -> None:
    """Put technique NAME on COMP as one edit (lungecuta techniques finds one). It writes the
    styles and pages it uses into the project, which then owns them: change them there, and
    every place that uses them follows. The result's `check` holds the commands that show
    whether it landed, and `fails` how it goes wrong."""
    project = project_of(project_dir)
    putting_on = click.get_current_context().meta.setdefault(PUTTING_ON, {})  # a technique's steps may be techniques
    assert name not in putting_on, f"{' > '.join([*putting_on, name])}: a technique whose steps lead back to itself"
    plan = techniques.plan(project, name, comp, at, layer, json.loads(params) if params else {})
    if show:
        print_json(plan.said() | {"steps": plan.steps, "pages": sorted(plan.pages),
                                  "writes": [style.model_dump(mode="json", exclude_unset=True) for style in plan.styles.values()]})
        return
    putting_on[name] = len(plan.steps)
    assert (count := sum(putting_on.values())) <= MOST_STEPS, f"{name} comes to {count} steps, over the {MOST_STEPS} of one edit"
    made = run_steps(op, project, comp, plan.steps, plan.files(project)) | plan.said()
    putting_on.pop(name)
    print_json(made)


@op.command("effect", epilog="\n\n".join(fields_help(model.model_fields["type"].annotation.__args__[0], model)
                                          for model in (Grain, Vignette, Halation, RgbSplit, Datamosh)))
@click.argument("comp")
@click.option("--effect", required=True, help='The effect as JSON: \'{"type": "vignette", "amount": 0.3, "inner": 0.5, "power": 2}\'.')
@project_option
def op_effect(comp: str, effect: str, project_dir: Path | None) -> None:
    """Put a picture effect on COMP's finished frame (grain, vignette, halation, RGB split,
    datamosh), over the whole comp or from one position to another, pulsing on the beat if
    asked; one of the same type over the same span is replaced."""
    print_json(ops.effect(project_of(project_dir), comp, json.loads(effect)))


@op.command("uneffect")
@click.argument("comp")
@click.argument("kind", type=click.Choice(["grain", "vignette", "halation", "rgb_split", "datamosh"]))
@click.option("--from", "start", help="Only the one that starts here, as the comp writes it.")
@project_option
def op_uneffect(comp: str, kind: str, start: str | None, project_dir: Path | None) -> None:
    """Take COMP's picture effects of one kind off."""
    print_json(ops.uneffect(project_of(project_dir), comp, kind, start))


@op.command("key", epilog=PROPERTIES)
@click.argument("comp")
@click.argument("layer")
@click.argument("prop", type=click.Choice(ops.KEYED))
@click.option("--at", required=True, help="The comp position of the key (f:120, b:16, 4.2s).")
@click.option("--value", required=True,
              help="A number, a pair as 0.4,0.6 (position, scale x and y), or a source time for remap (f:80, 2.5s).")
@click.option("--ease", type=click.Choice(["in", "out", "in_out", "hold"]), help="The segment arriving at this key.")
@project_option
def op_key(comp: str, layer: str, prop: str, at: str, value: str, ease: str | None, project_dir: Path | None) -> None:
    """Set PROP's key on LAYER at a comp position, replacing one already there; the first
    key of a constant property makes it animated."""
    print_json(ops.key(project_of(project_dir), comp, layer, prop, at, value if prop == "remap" else _numbers(value), ease))


def _numbers(value: str) -> float | list[float]:
    """A number, or a pair written 0.4,0.6 or [0.4, 0.6]."""
    parts = [float(part) for part in value.strip("[]").split(",")]
    return parts if len(parts) > 1 else parts[0]


@op.command("unkey")
@click.argument("comp")
@click.argument("layer")
@click.argument("prop", type=click.Choice(ops.KEYED))
@click.option("--at", required=True, help="The comp position of the key.")
@project_option
def op_unkey(comp: str, layer: str, prop: str, at: str, project_dir: Path | None) -> None:
    """Delete PROP's key on LAYER at a comp position; the last transform key leaves its
    value as the property's constant."""
    print_json(ops.unkey(project_of(project_dir), comp, layer, prop, at))


@op.command("set", epilog=PROPERTIES)
@click.argument("comp")
@click.argument("layer")
@click.argument("prop", type=click.Choice(ops.SETTABLE))
@click.option("--value", required=True,
              help="A number, a pair as 0.4,0.6, a span for a fade (b:2, 1.5s), a word (nearest, blend, flow, add, "
                   "mirror), true or false, or none to take off what a layer need not have.")
@project_option
def op_set(comp: str, layer: str, prop: str, value: str, project_dir: Path | None) -> None:
    """Set PROP of LAYER to a constant: its transform, its mirrored edges, how it blends, its
    motion blur (the shutter in degrees, whether the footage is averaged over it, the
    samples), footage's retiming and step, a page's capture resolution, a sound's gain in
    dB or its fades. A property with keys takes a key instead (lungecuta op key)."""
    if value == "none":
        parsed: Any = None
    elif prop in ("fade_in", "fade_out", "retime", "blend", "edges"):
        parsed = value
    elif prop in ("samples", "step"):
        parsed = int(value)
    elif prop == "footage_blur":
        assert value in ("true", "false"), f"footage_blur is true or false, not {value!r}"
        parsed = True if value == "true" else None
    else:
        parsed = _numbers(value)
    print_json(ops.set_value(project_of(project_dir), comp, layer, prop, parsed))


@op.command("masks", epilog=fields_help("a matte (shape person or subject)", Matte))
@click.argument("comp")
@click.argument("layer")
@click.option("--masks", "masks", required=True,
              help='The masks as JSON, in order: \'[{"shape": "ellipse", "size": [0.6, 0.8], "feather": 0.05}]\', '
              '\'[{"shape": "person"}]\', [] for none.')
@project_option
def op_masks(comp: str, layer: str, masks: str, project_dir: Path | None) -> None:
    """Replace LAYER's masks: rectangles and ellipses in the layer's own frame (fractions
    of its width and height), and on footage and precomps the people or the subject macOS
    finds in the picture; feathered, inverted, combined by add, subtract or intersect."""
    print_json(ops.set_masks(project_of(project_dir), comp, layer, json.loads(masks)))


@op.command("transition")
@click.argument("comp")
@click.argument("kind", type=click.Choice(["dissolve", "dip", "fade_in", "fade_out"]))
@click.argument("layers", nargs=-1, required=True)
@click.option("--length", required=True, help="How long: b:1, 0.5s, f:12; a dissolve and a dip centre on the cut.")
@project_option
def op_transition(comp: str, kind: str, layers: tuple[str, ...], length: str, project_dir: Path | None) -> None:
    """Put a dissolve or dip on the cut between two footage LAYERS (outgoing, incoming), or
    a fade on one layer; it replaces one of the same kind there."""
    print_json(ops.transition(project_of(project_dir), comp, kind, list(layers), length))


@op.command("untransition")
@click.argument("comp")
@click.argument("kind", type=click.Choice(["dissolve", "dip", "fade_in", "fade_out"]))
@click.argument("layers", nargs=-1, required=True)
@project_option
def op_untransition(comp: str, kind: str, layers: tuple[str, ...], project_dir: Path | None) -> None:
    """Take a transition off."""
    print_json(ops.untransition(project_of(project_dir), comp, kind, list(layers)))


@op.command("remap")
@click.argument("comp")
@click.argument("layer")
@project_option
def op_remap(comp: str, layer: str, project_dir: Path | None) -> None:
    """Enable time remapping on LAYER: keys at its in and out points with the source times
    shown there, every frame checked to stay the same."""
    print_json(ops.remap(project_of(project_dir), comp, layer))


@op.command("cut")
@click.argument("comp")
@click.option("--shots", help='The shots as JSON, in order: \'[{"media": "C0012", "at": "b:8", "for": "b:4", '
              '"source": "2.5s"}, ...]\', each as lungecuta op place takes it (media, at, for or to, source, size; anchor, gain, fade_in, '
              'fade_out for a sound).')
@click.option("--file", "plan", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="The same list in a JSON file, instead of --shots.")
@project_option
def op_cut(comp: str, shots: str | None, plan: Path | None, project_dir: Path | None) -> None:
    """Place a list of shots in one edit, each as lungecuta op place places it, in order, so
    a later one goes on top: the comp is checked and written once, or not at all if any
    shot fails. One call for a whole first cut, instead of one place a shot."""
    assert (shots is None) != (plan is None), "give the shots with --shots or --file, one of the two"
    listed = json.loads(shots if shots is not None else plan.read_text())
    print_json(ops.cut(project_of(project_dir), comp, listed))


@op.command("duck")
@click.argument("comp")
@click.argument("layer")
@click.option("--by", type=float, required=True, help="dB, negative: how far the layer goes down (-12).")
@click.option("--ramp", required=True, help="How long it takes to go down before and to come back after (0.25s, f:6).")
@click.option("--under", multiple=True, help="A layer it goes down for: a shot with its own sound, a sound, a title. Repeat it for several.")
@click.option("--under-voices", "voices", is_flag=True, help="Go down for every voice-over line (lungecuta voice).")
@click.option("--from", "start", help="Where the span starts, a comp position; with --to instead of --under.")
@click.option("--to", "end", help="Where it ends (the first frame after it).")
@project_option
def op_duck(comp: str, layer: str, by: float, ramp: str, under: tuple[str, ...], voices: bool, start: str | None,
            end: str | None, project_dir: Path | None) -> None:
    """Lower audio LAYER (the music) by --by dB while the --under layers play (or every
    voice-over line, --under-voices), or from --from to --to: gain keys --ramp before and
    after at its level there, and lowered from each span's first frame to its end. Spans
    whose ramps meet are one span, so the music stays down between close lines. Gain keys
    already inside the duck are refused."""
    print_json(ops.duck(project_of(project_dir), comp, layer, by, ramp, under, start, end, voices))


@op.command("bed")
@click.argument("comp")
@click.argument("layer")
@click.option("--below", type=float, required=True, help="LU the layer sits under the voice (22).")
@click.option("--under", multiple=True, help="A layer that is the voice: a voice-over line, a shot with its own sound. Repeat it for several.")
@click.option("--under-voices", "voices", is_flag=True, help="The voice is every voice-over line (lungecuta voice).")
@project_option
def op_bed(comp: str, layer: str, below: float, under: tuple[str, ...], voices: bool, project_dir: Path | None) -> None:
    """Set audio LAYER (the music) --below LU under the voice: both measured by BS.1770
    integrated loudness from the voice's first sample to its last, the layer as the comp
    plays it, and the difference added to its gain (its constant, or every key, so ducks
    keep their depth). Prints both loudnesses, measured again after."""
    print_json(ops.bed(project_of(project_dir), comp, layer, below, under, voices))


@op.command("sound")
@click.argument("comp")
@click.argument("layer")
@click.option("--off", is_flag=True, help="Take the layer's own sound off.")
@click.option("--gain", type=float, help="dB.")
@click.option("--pan", type=click.FloatRange(-1, 1), help="-1 left to 1 right, constant power.")
@click.option("--fade-in", help="A span from the visible in point (b:1, 0.5s), or none.")
@click.option("--fade-out", help="A span before the visible out point, or none.")
@project_option
def op_sound(comp: str, layer: str, off: bool, gain: float | None, pan: float | None, fade_in: str | None,
             fade_out: str | None, project_dir: Path | None) -> None:
    """Play footage LAYER's own sound (the clip's audio) with its picture, or take it off
    with --off. It cuts on the layer's frames and moves, trims, slips and splits with it;
    only a layer at 100 % plays it. Options change only what they give."""
    print_json(ops.sound(project_of(project_dir), comp, layer, not off, gain, pan, fade_in, fade_out))


@op.command("speed")
@click.argument("comp")
@click.argument("layer")
@click.option("--speed", "factor", required=True, type=float,
              help="Source seconds per comp second: 0.5 plays at 50 %, 2 at 200 %, 0 holds a frame, -1 plays backwards.")
@click.option("--at", help="A comp position inside the remap segment to change (b:6, f:120).")
@click.option("--from", "start", help="Where the range starts, a comp position; with --to instead of --at.")
@click.option("--to", "end", help="Where the range ends (the first frame after it, as lungecuta sheet --to).")
@project_option
def op_speed(comp: str, layer: str, factor: float, at: str | None, start: str | None, end: str | None,
             project_dir: Path | None) -> None:
    """Play footage LAYER at one speed over a range (--from, --to) or over the remap
    segment around --at, as dragging a segment of the editor's speed graph does. Keys go
    at both ends, keys between them go, and every later key moves by the same source time,
    so the rest of the layer keeps its speeds. A layer not remapped is remapped first."""
    print_json(ops.speed(project_of(project_dir), comp, layer, factor, at, start, end))


@op.command("grade", epilog="\n\n".join([
    "Each operation's fields, with the value it takes when absent:",
    fields_help("primary", Primary), fields_help("cdl", Cdl), fields_help("lut", Lut)]))
@click.argument("comp")
@click.argument("layer")
@click.option("--ops", "operations", required=True,
              help='The grade as JSON, the operations in order: \'[{"op": "primary", "contrast": 1.1}]\', [] for none.')
@project_option
def op_grade(comp: str, layer: str, operations: str, project_dir: Path | None) -> None:
    """Replace LAYER's grade: primary, cdl and lut operations, applied in order on the
    working space's code values."""
    print_json(ops.set_grade(project_of(project_dir), comp, layer, json.loads(operations)))


@op.command("look")
@click.argument("comp")
@click.argument("layer")
@click.argument("look")
@click.option("--mix", type=click.FloatRange(0, 1), default=1.0, show_default=True,
              help="How much of the look is mixed over the layer's own grade.")
@project_option
def op_look(comp: str, layer: str, look: str, mix: float, project_dir: Path | None) -> None:
    """Grade LAYER with LOOK, a style in styles/ holding a grade, as a node after the
    layer's own; linked, so editing the style changes every layer using it. The look
    already on the layer takes the new mix instead of a second node."""
    print_json(ops.look(project_of(project_dir), comp, layer, look, mix))


@op.command("unlook")
@click.argument("comp")
@click.argument("layer")
@click.argument("look")
@project_option
def op_unlook(comp: str, layer: str, look: str, project_dir: Path | None) -> None:
    """Take LOOK off LAYER's grade."""
    print_json(ops.unlook(project_of(project_dir), comp, layer, look))


@op.command("sfx")
@click.argument("comp")
@click.argument("sounds", nargs=-1, required=True)
@click.option("--on", type=click.Choice(ops.EVENTS), required=True, help="The events to put a sound on.")
@click.option("--from", "start", help="Where the span starts (the comp's start).")
@click.option("--to", "end", help="Where it stops, before (the comp's end).")
@click.option("--anchor", type=click.Choice(["start", "peak", "rise"]), default="rise", show_default=True,
              help="The point of the sound that lands on each event.")
@click.option("--gain", type=float, default=0.0, show_default=True, help="Each layer's gain in dB.")
@click.option("--layer", help="With --on markers: only this layer's markers (a graphics layer's are its page's events); '' for the comp's own.")
@click.option("--named", help="With --on markers: only the markers of this name.")
@project_option
def op_sfx(comp: str, sounds: tuple[str, ...], on: str, start: str | None, end: str | None, anchor: str, gain: float,
           layer: str | None, named: str | None, project_dir: Path | None) -> None:
    """Put SOUNDS (imported with --sound) on every cut, beat, downbeat or marker in a span:
    a layer an event, anchored there, sound (k * 7) mod n of the n given on event k, so
    neighbours differ, the rule past edits used. A graphics layer's markers reach its page
    as its `markers` query parameter, so the page draws its events where the sounds land."""
    print_json(ops.sfx(project_of(project_dir), comp, list(sounds), on, start, end, anchor, gain, layer, named))


@op.command("move-key")
@click.argument("comp")
@click.argument("layer")
@click.argument("prop", type=click.Choice(ops.KEYED))
@click.option("--at", required=True, help="The comp position of the key now.")
@click.option("--to", "to", required=True, help="The comp position it moves to (f:130, b:17, 4.4s).")
@project_option
def op_move_key(comp: str, layer: str, prop: str, at: str, to: str, project_dir: Path | None) -> None:
    """Move PROP's key on LAYER from one comp position to another, its value and ease kept;
    a key already there is refused."""
    print_json(ops.move_key(project_of(project_dir), comp, layer, prop, at, to))
