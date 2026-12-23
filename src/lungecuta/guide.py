"""The guide a coding agent reads in a project (docs/design/09-agent-interface.md, Working
in a project): `AGENTS.md`, which Codex reads, and `CLAUDE.md`, which Claude Code reads and
which imports `AGENTS.md`; and `.mcp.json` and `.codex/config.toml`, which start `lungecuta mcp`
for Claude Code and for Codex (Codex reads a project's own config once the project is
trusted). `lungecuta init` writes them; `lungecuta guide --write` brings the guide up to this version of
lungecuta. The guide sits between two markers in `AGENTS.md`, so whatever the person
writes outside them is kept, and both configs keep the other servers they list."""
from __future__ import annotations

import json
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import Any

from .files import json_text, write_atomic
from .library import BUILT_IN

START = "<!-- lungecuta:guide start: written by lungecuta guide --write; edit outside these markers -->"
END = "<!-- lungecuta:guide end -->"
IMPORT = "@AGENTS.md"
SERVER = {"command": "lungecuta", "args": ["mcp"]}  # lungecuta on the PATH; it finds the project from where it starts
# How the repository puts lungecuta on the PATH, with the versions uv.lock pins (README.md says it too)
# and the Python .python-version names, which uv tool install does not read on its own
INSTALL = "uv tool install --editable . --python 3.12 --constraints <(uv export --frozen --no-dev --no-emit-project --no-hashes)"
# What puts it there, for a command that is missing or that a shell does not find
PUT_ON_PATH = f"`{INSTALL}` in the lungecuta repository; if it is installed already, `uv tool update-shell` and a new terminal"

GUIDE = """\
# Working in this lungecuta project (lungecuta {version})

This directory is a lungecuta project: a music-driven video edit kept as JSON files that
you, an agent, and a person edit together. The person watches and listens in the editor
(`lungecuta serve`; from another machine, `lungecuta serve --host 0.0.0.0` or the machine's Tailscale
address); you read and write the files and use `lungecuta` to see and check what they mean.
Every `lungecuta` command prints one JSON object (a failure too: `{{"ok": false, "error": {{...}}}}`, whose
message says what is wrong; the traceback goes to stderr); `lungecuta COMMAND --help` says exactly what it does,
`lungecuta commands` lists every command with its arguments and options as JSON, and
`lungecuta schema` prints the JSON Schema of every file. The same commands are MCP tools when
`lungecuta mcp` runs (this project's `.mcp.json` starts it for Claude Code, and its
`.codex/config.toml` for Codex once the project is trusted): `still`,
`op_move` and so on, with the pictures they write returned as images.

## Files

- `project.json`: colour settings, media roots, the comps, lint thresholds, deliverables.
- `comps/NAME.json`: a comp. Layers are listed bottom first; every time is a literal.
- `media/KEY.json`: one record per imported file, written by `lungecuta import`; not edited by hand.
- `styles/`, `grades/`, `graphics/`, `luts/`: what comps refer to by name.
- `taste.md`, `references/`, `techniques/`, `craft/`: what the person likes in their words, the
  numbers of videos they had studied, moves and notes of this project's own. They are committed
  with the rest, so before a project goes where others can read it, show the person `taste.md`
  and the names in `references/` and ask. `--everywhere` keeps a thing on this machine instead.
- `cache/` and `roots.local.json`: rebuilt or machine-specific, never committed.

## Time literals

`f:120` frames, `4.5s` seconds, `b:16+0.5` beat 16 plus half the next beat interval,
`bar:4` the fifth downbeat (`bar:0` is the first), `tc:00:00:04:15` timecode. In a comp a
position lands on the first frame at or after it. A layer's `in`, `out` and keys are
spans from its `start`: `b:4` there is four beats on.

## Arriving

`lungecuta status` lists the media (and which clips are usable), the comps with their length,
layers and markers, the editor changes you have not seen, and whether each render in the
cache still matches its comp. `lungecuta validate` checks every file. `lungecuta doctor` checks
the machine (the pinned ffmpeg, Chromium, the models) and says what to run when a part is
missing; `lungecuta setup` fetches it. Every lungecuta command you run here is logged with its
time, and `lungecuta stages --comp COMP` gives the time the edit has taken by stage
(material, cutting, grading, graphics, audio, review, rendering); give it to the person
when they ask how long the edit took.

## Taste, craft and techniques

You can run every command and still make something dull. These are for the choosing.

- **Taste.** `lungecuta taste` is what this person likes, in their words (`status` prints it
  too). It wins over everything below. When they react to a draft, keep what they said:
  `lungecuta taste --add "the slow part can be longer" --about pace`, with `--everywhere` when
  it holds for all their videos. Without any, ask what the video should feel like and what
  they never want to see.
- **Craft.** `lungecuta craft` lists short notes on editing. Read `lungecuta craft start` before
  an edit, and the note on a thing before you decide it: `pace`, `cuts`, `music`, `motion`,
  `frame`, `type`, `colour`, `sound`, `social`; `moods` turns a feeling into choices.
- **A video they like.** `lungecuta study FILE` takes it apart: how long its shots are and how
  that changes, how its cuts sit on its beats, its light, colour and movement, a sheet of
  every shot. Look at its `maybe_cuts` on the sheet: a cut under a whip is named there and
  not counted. Learn why it works; do not copy its frame numbers.
- **Moments.** `lungecuta moments KEY` gives the frames where a clip has its action, its calm,
  its camera moves and its loudest sounds, and `lungecuta subject COMP --at P --at P2` where the
  faces are and where the eye goes, on both sides of a cut. `lungecuta op hit COMP LAYER
  --moment f:140 --at b:16` puts a moment on a beat.
- **Techniques.** `lungecuta techniques` lists {techniques} editing moves by what the viewer sees, and
  finds one by the person's words, put in English (`lungecuta techniques text behind`). `lungecuta technique NAME`
  says when it works, when it does not, what it needs and how it fails. `lungecuta op technique
  COMP NAME --at P --params '{{...}}'` puts it on as one edit and prints the commands that check
  it: run them and look. One that cannot work there is refused with what to give instead.
  Where several layers are one picture (a cut-out over its shot), `--layer` says which it goes
  on, and a dissolve goes on last. What it writes (styles, pages) belongs to the project, so
  change it to suit this edit. A move of your own is a `techniques/NAME.json` written like the
  others; `--show` prints what one would do, worth reading when it came from somebody else.
  One used two or three times makes a style; ten make a demo reel.
- **Review.** Before the person sees anything, `lungecuta review COMP` (`--like NAME` beside a
  study) goes through it cut by cut and names what a viewer would stumble over. For each
  signal, fix it or be able to say why it is meant.

What none of this measures is whether it moves anyone. Show early, ask one question that
watching can answer, and believe the person over the numbers.

## Every edit

1. `lungecuta changes` before you edit: what the person did in the editor since you last asked.
   Never write over it. Its `editor` is what they have on screen: the playhead, the
   selected layer and the range they marked with I and O. That is what "here", "this
   shot" and "this part" mean; `marked` gives the range as `--from` and `--to`.
2. Prefer `lungecuta op OP COMP ...` (move, trim, slip, slide, roll, ripple-delete, split, snap,
   place, cut, hit, isolate, duplicate, stack, delete, graphic, params, captions, key, unkey, move-key, set,
   remap, speed, style, unstyle, grade, look, unlook, effect, uneffect, masks, transition,
   untransition, sfx, sound, duck, bed, technique, batch): the editor's own functions, written only if the
   file is still the one read, the change printed in editing terms, and the layers an op made
   named in its `added`. `lungecuta op batch COMP --ops '[{{"op": "split", ...}}, ...]'` runs
   several as one edit, all or nothing. Edit the JSON for anything else, then run
   `lungecuta validate`.
   `lungecuta new-comp NAME ... --replace` starts a comp again and `lungecuta rm-comp NAME`
   removes one, the old file kept in `cache/lungecuta/removed/`.
3. Look at what you changed. `lungecuta sheet COMP --every b:1 --from P --to P` over the range,
   `lungecuta still COMP --at P` on the frames that matter (cuts, hits, titles, faces),
   `lungecuta scope COMP --at P` for levels, and `lungecuta framing COMP LAYER` after a transform
   reframes footage (it lists the frames where the source's edge shows). Trust the
   printed numbers over your reading of an image.
4. Sound changed: `lungecuta audio-check COMP` (cut offsets to beats and to the mix's onsets,
   level per half beat).
5. Before showing the person: `lungecuta review COMP`, `lungecuta lint COMP`, and `lungecuta diff
   COMP` for what changed since the last commit. Fast or bright pictures can bring on a
   seizure: `review` names flashing footage and sees no words, so `lungecuta flash` the draft.
6. Delivering: `lungecuta render COMP --preset P` (`web-h264`, `web-hevc10`, `master-prores-hq`,
   `prores-4444-alpha`), then `lungecuta verify FILE --comp COMP --preset P` and `lungecuta flash FILE`.
   Both exit with status 1 when the file fails. A change to the sound alone (music, an
   effect, a gain, ducking) renders in seconds: the file's picture is kept and only the
   sound delivered again; a new version file takes `--picture-from PREVIOUS_FILE`.
   For a review copy, `--preset draft-h264` renders from the proxies at the preview size
   and at most 30 frames a second, graphics included, in a fraction of the time; a draft
   is not a delivery, so `lungecuta verify` refuses it. A file to send under an upload
   limit: `--preset web-h264 --height 720 --max-size 10MiB` (verify it with the same two).
   `--loudness -16` masters to another target than the preset's -14 LUFS (verify it with the same).
7. Commit each review round (`lungecuta init` made the project a git repository, unless it
   lay in one); never overwrite a version the person has seen.

## Building a cut

A song need not start at its beginning. `lungecuta levels SONG` measures it bar by bar, and
`lungecuta new-comp NAME ... --music SONG --music-from bar:53` starts the comp at its bar 53.
In the comp every `b:` and `bar:` counts from there: that bar is the comp's `bar:0`, not its
`bar:53`. Under a comp there is already, `lungecuta op slip COMP music --by 4s` moves the song.

A large shoot (more clips than the edit will use) imports with `--no-proxy`, which skips
each clip's proxy, the larger part of an import's time and disk; `lungecuta proxy --comp
COMP` then makes the proxies of the clips the comp shows, which the editor previews from.
A shaky clip, or one whose verticals lean in a pan (rolling shutter), is corrected from the
gyro data the camera recorded: `lungecuta stabilize KEY` (Gyroflow's stabilization) or
`lungecuta stabilize KEY --mode rolling-shutter` (the movement kept, only the skew taken
out) makes a new clip, `KEY.stab` or `KEY.rs`, placed as any clip, frame for frame the
same source times, with KEY's colour and sound. It is lossless, about 9 MB a 4K frame, so
stabilize the clips the cut uses, not the shoot; Gyroflow's settings go in `--preset`.
A clip shot with a shutter longer than a frame repeats each image for several frames:
`lungecuta repeats KEY` lists the frames where a new image begins, a shot of it starts on one,
and `lungecuta lint` then warns of one that does not.
A DJI clip can change lens while it records (the Osmo Pocket 4P zooms onto its 60 mm
camera and back): its record's `lenses` gives the frames of each lens, `lungecuta import`
says where it changes, and a shot keeps to one lens, which `lungecuta lint` checks.
Choose the clips from `lungecuta clips` (a tile a clip, its middle frame, labelled with its
length, the time it was recorded and whether it has sound), then in points from the
footage itself: `lungecuta sheet --media KEY --every f:15` labels each frame with its seconds. Then one `place` per shot, on the beat grid:
`lungecuta op place COMP KEY --at b:8 --for b:4 --source 2.5s` puts KEY from 2.5 s into it at
beat 8 for four beats; `--to b:4` ends a layer at a position instead, as the first shot
from `0s` needs (no beat span starts before the first beat). A whole first cut is one
`lungecuta op cut COMP --shots '[{{"media": KEY, "at": "b:8", "for": "b:4", "source": "2.5s"}}, ...]'`,
each shot as `place` takes it, written at once or not at all. A later layer is drawn over an
earlier one, so shots that meet at cuts need no ordering. A clip of another shape than the comp
is placed whole, with black beside it: `--size fill` (`"size": "fill"`) fills the frame and
cuts off the rest.

A cut is moved with `lungecuta op roll COMP LEFT RIGHT --by f:-5`, and `lungecuta op trim COMP
LAYER --in f:-5` shows more of a shot's beginning. `lungecuta op graphic COMP
graphics/title.html --at 0s --to b:4 --params '{{...}}'` puts a title page on top, and
`lungecuta op params COMP LAYER --params '{{"text": "NOW"}}'` changes what it was given, a
technique's words too; to look at a page alone first, `lungecuta graphic PAGE --at 1.5 --over KEY --source 2.5s --params '{{...}}' --out t.png`
draws it at that time over a clip's frame. A photo
(a developed JPEG, PNG or TIFF, imported like a clip) is placed with `op place` too,
`--for b:1`, and shows as it was developed; `lungecuta still --media PHOTO --at 0s --height 540`
shows it upright and in sRGB, as the page will.
`lungecuta audio-check COMP` then gives every cut's offset to its beat.

A speed ramp is a range at another speed: `lungecuta op speed COMP LAYER --from b:9 --to b:10
--speed 0.4` plays that beat at 40 % and moves the rest of the shot on by the source time
it took, so its other speeds stay; `--at P` changes the one remap segment around P, as
dragging it in the editor's speed graph does. When the person marks the range,
`lungecuta changes` gives it as `marked.from` and `marked.to`. A slowed part shows some
frames twice; `lungecuta op set COMP LAYER retime --value flow` makes the ones between
instead, which can tear where things cross (look at them), and `--value blend` mixes them.

A layer can be cut by what macOS finds in its picture: `lungecuta op masks COMP LAYER --masks
'[{{"shape": "person"}}]'` (or `subject`; `invert`, `grow` and `feather` as with drawn shapes) keeps
the person alone, so a title set between a shot and its cut-out copy stands behind them.
`lungecuta op set COMP LAYER blend --value add` lays a layer on as light.

A shot is silent until its own sound is on: `lungecuta op sound COMP LAYER --gain -6` plays
the clip's audio with its picture (a cheer, a line, the room), cutting on the layer's
frames and going wherever the layer goes; `--off` takes it off. Only a layer at 100 %
plays it, so split off a slowed part first. Music and effects are audio layers of their own: `lungecuta op place COMP hit --at b:8
--gain -9 --fade-out f:3` places a sound at its level with its fades in one call.
`lungecuta op duck COMP MUSIC --under LAYER --by -12 --ramp 0.25s` lowers the music while that
shot speaks, and `--from P --to P` over a run of shots; the person judges by ear how far.
`--under` repeats, and `--under-voices` ducks under every voice-over line, lines close together
as one duck. `lungecuta op bed COMP MUSIC --under-voices --below 22` measures both and sets the music
22 LU under the voice.

A voice-over is said on this machine: `lungecuta voice --voice af_heart --lines
'[{{"key": "vo01", "text": "This is [Kokoro](/kˈOkəɹO/)."}}, ...]'` makes each line a sound
whose record holds its phonemes and where each word is spoken (English voices only; the
person chooses the voice and `--speed`). A word misaki cannot read is refused: give its
pronunciation in the brackets, and a `caption` for a line whose captions should read
otherwise. `lungecuta op place COMP vo01 --at b:8 --anchor speech` puts its first word on
beat 8, the model's breath of silence before it playing earlier;
`lungecuta op captions COMP --voices vo01,vo02 --by sentence --css CSS` captions what the
layers say, word by word where the comp plays it; `lungecuta op duck` lowers the music
under them. A line's file is in the cache: `lungecuta voice --again vo01` makes a lost one
again, identical.

## Titles and graphics

A graphics layer is a web page in `graphics/` that sets `window.ready = true` once it has
loaded what it needs and draws layer time t, in seconds, completely in
`window.renderAt(t)` (it may return a promise). Every frame is drawn by seeking to its time
and capturing, so everything that moves is computed from t: no CSS animations or
transitions, no timers, `Date.now()` or unseeded randomness, and a Web Animation is paused
and its `currentTime` set from t. A capture refuses a page with an animation running on
the clock. The page is served its own directory and nothing else, with no network, so its
fonts and images go in `graphics/` (fonts installed on the Mac work as they are). Measured
in the pinned Chromium, text moved by layout, a transform or Canvas2D's `fillText` lands on
a grid of positions, so a slow drift (a quarter pixel a frame) moved from 0.03 to 0.42 px a
frame; moved by a transform on an element with `will-change: transform`, it moved 0.245 to
0.255 px every frame. Leave `will-change` off text that grows or shrinks: it is then an
enlargement of one rendering, and softer. Several pages may be on screen at once. Look at a
title with `lungecuta still COMP --at P` where it comes in, holds and goes. The editor does
not draw a page that lies under footage (a title behind a person) or is laid on as light:
show the person those in a still or a draft render, and say so. Captures are
kept in `cache/lungecuta/graphics/`, by the page, its params and every file it loaded, so a
page is captured again only when one of those changes, and a page that throws stops the
command at once with its error and its console.

A comp's `effects` (grain, vignette, halation, rgb_split, datamosh; `lungecuta op effect --help`
gives each one's parameters) run inside render and still, with `from`, `to` and a `beats`
envelope; every value is the person's look, so ask or try a few with `lungecuta still COMP
--at P` rather than settle one.

A page's events (a label coming in, a word typed) are its layer's `markers` in the comp, in
layer time: the page reads them as `JSON.parse(new URLSearchParams(location.search).get("markers") || "[]")`,
each `{{"name": ..., "t": seconds}}`, and draws each at its `t`; `lungecuta op sfx COMP SOUND --on markers
--layer TITLE` puts a sound on each, so the times are kept in one place.

Captions (subtitles, lyrics, a line someone says) are `lungecuta op captions COMP --lines
JSON --css CSS`: each line from a comp position to another, as text or word by word, on
lungecuta's captions page; their look is the stylesheet, which the person decides (ask, or
follow what they showed you), and its CSS variables `--in`, `--out` and `--progress`
animate a line from t. `--help` shows the page's structure.

A graphics layer, a photo's included, takes keys, masks and motion blur as footage does:
`lungecuta op key COMP LAYER scale --at P --value 1.08` (and `position`, `rotation`,
`opacity`), `lungecuta op masks`, `lungecuta op set COMP LAYER shutter --value 180`. Its
pixels are the page's CSS pixels, the comp's size; a page scaled up is captured at the size
it is seen, so a photo's slow push stays sharp. lungecuta sees the transform's movement but
not what the page draws moving, so for motion blur of a page's own movement set
`lungecuta op set COMP LAYER samples --value 8` (captures over the shutter, at least).

## What you cannot judge

You cannot watch playback or hear. Measure instead: `lungecuta levels SONG` gives a song's
level bar by bar with a chart (where it builds, drops and goes quiet, so where to cut it),
and `lungecuta levels CLIP --every 0.25s` a clip's own sound (where the cheer is). Report
what you measured (a cut 12 ms after the beat, a title on screen for 0.4 s, a true peak
of -1.0 dBTP) and leave whether a ramp
feels right or a drop hits hard to the person. Where a number is not measured or
published, say so instead of choosing one.

## Rules

- A clip imported as undecided in colour or time stays unusable until the person
  decides it; never guess its colour space. Ask them what the clip is, and on their word
  record it: `lungecuta decide KEY --colour SPACE --note "what they said"` (`display` for a
  screen recording, `Camera Rec.709` for a phone's standard video). Files the person has
  named the space of together (plates rendered for the deliverable) import decided:
  `lungecuta import FILES --root R --colour display --note "what they said"`. A file
  rendered again imports again with `--refresh`, which keeps the records of unchanged ones.
  A file lungecuta rendered imports decided by the manifest beside it.
- Clips the person leaves out stay imported: `lungecuta exclude KEY... --note "why"` (and
  `--undo`); placing one is refused and lint warns of a comp showing one.
- Footage and music are read where they are and never copied into the project.
- Nothing in the project runs as Python: graphics are web pages, run in a sandboxed
  browser with no network.
"""


def guide_text() -> str:
    return GUIDE.format(version=version("lungecuta"), techniques=len(list((BUILT_IN / "techniques").glob("*.json"))))


def _block() -> str:
    return f"{START}\n{guide_text()}{END}\n"


def write_guide(directory: Path) -> dict[str, Any]:
    """Write the guide into `directory`'s AGENTS.md, replacing an older one between the
    markers and keeping everything outside them, and make CLAUDE.md import AGENTS.md."""
    agents, claude = directory / "AGENTS.md", directory / "CLAUDE.md"
    written = {}
    if not agents.exists():
        write_atomic(agents, _block())
        written["AGENTS.md"] = "created"
    else:
        text = agents.read_text()
        assert text.count(START) == text.count(END) <= 1, f"{agents} holds the guide's markers more than once"
        if START in text:
            before, rest = text.split(START, 1)
            after = rest.split(END, 1)[1].removeprefix("\n")
            updated = before + _block() + after
        else:
            updated = text.rstrip("\n") + "\n\n" + _block()
        written["AGENTS.md"] = "unchanged" if updated == text else "updated"
        if updated != text:
            write_atomic(agents, updated)
    if not claude.exists():
        write_atomic(claude, IMPORT + "\n")
        written["CLAUDE.md"] = "created"
    elif IMPORT not in claude.read_text().split():
        write_atomic(claude, claude.read_text().rstrip("\n") + "\n\n" + IMPORT + "\n")
        written["CLAUDE.md"] = "updated"
    else:
        written["CLAUDE.md"] = "unchanged"
    written[".mcp.json"] = _claude_server(directory / ".mcp.json")
    written[".codex/config.toml"] = _codex_server(directory / ".codex" / "config.toml")
    return {"directory": str(directory), "files": written, "lungecuta": version("lungecuta")}


def _claude_server(config: Path) -> str:
    servers = json.loads(config.read_text()) if config.exists() else {}
    if servers.get("mcpServers", {}).get("lungecuta") is not None:
        return "unchanged"
    servers.setdefault("mcpServers", {})["lungecuta"] = SERVER
    write_atomic(config, json_text(servers))
    return "updated" if len(servers["mcpServers"]) > 1 else "created"


def _codex_server(config: Path) -> str:
    """The server as a table appended to the TOML; JSON's strings and arrays of strings
    are TOML's too. The result is read back, so a file the table cannot join fails here."""
    text = config.read_text() if config.exists() else ""
    if tomllib.loads(text).get("mcp_servers", {}).get("lungecuta") is not None:
        return "unchanged"
    table = (f"[mcp_servers.lungecuta]\ncommand = {json.dumps(SERVER['command'])}\n"
             f"args = {json.dumps(SERVER['args'])}\n")
    updated = text.rstrip("\n") + "\n\n" + table if text.strip() else table
    assert tomllib.loads(updated)["mcp_servers"]["lungecuta"] == SERVER, updated
    config.parent.mkdir(exist_ok=True)
    write_atomic(config, updated)
    return "updated" if text.strip() else "created"
