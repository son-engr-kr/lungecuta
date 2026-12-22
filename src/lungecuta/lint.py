"""`lungecuta lint` (docs/design/09-agent-interface.md, Lint): the past projects' review rules that
a machine can check, as warnings, each with its threshold in `project.json`'s `lint`.

Checked so far: graphics layers on screen long enough to read; no source frame shown again by
another layer (what a viewer sees: layers of one clip on screen together are one picture, and
one that is covered or never seen shows nothing, `pictures.py`); a licence record on every music
file and sound a comp uses (but voice-over lines `lungecuta voice` made); no sound on two
consecutive sound layers ("SFX vary"); no frame with nothing on screen (a gap between cuts, or
the frame before a first cut on a beat that falls just after the comp's start); shots of a clip
that repeats its images starting on a new image (for clips `lungecuta repeats` has measured); and
shots that stay on one lens of a clip that changes lens while it records (a DJI zoom). Flashes
are checked on a render, by `lungecuta flash FILE` (`flash.py`), since any layer can make one. Not
checked yet, and listed in every report so their absence is not mistaken for a pass: the dead
gap before a hit (it needs the crescendo found), sources for on-screen numbers and font licences
(no text layers yet).
"""
from __future__ import annotations

from typing import Any

from .comp import Cut, load_comp, resolve
from .media import Project
from .pictures import seen

NOT_CHECKED = [
    "flashes are not strobing: checked on the render, by lungecuta flash FILE",
    "no dead gap before the hit: the crescendo before a hit is not found yet",
    "on-screen claims have sources, fonts are licensed: there are no text layers yet",
]


def _ranges(frames: list[int]) -> list[list[int]]:
    """Sorted frame numbers as runs [first, last]."""
    runs: list[list[int]] = []
    for frame in sorted(set(frames)):
        if runs and frame == runs[-1][1] + 1:
            runs[-1][1] = frame
        else:
            runs.append([frame, frame])
    return runs


def _shown(resolved) -> list[tuple[Cut, set[int]]]:
    """Each footage layer with the source frames it shows as a picture of its own. What it shows
    together with a layer of its clip under it is one picture with that one (a cut-out over its
    own shot, an echo, a clone) and repeats nothing; what is covered whole is not shown."""
    own: dict[str, set[int]] = {cut.layer.id: set() for cut in resolved.cuts}
    for index in range(resolved.end):
        clips = set()
        for part in seen(resolved, index):
            if isinstance(part, Cut) and part.record.key not in clips:
                clips.add(part.record.key)
                own[part.layer.id] |= {source for source, _ in part.samples(index)}
    return [(cut, own[cut.layer.id]) for cut in resolved.cuts]


def _held_over(a, b) -> set[int]:
    """The source frames on both sides of a cut between two layers that meet: one held on across
    it (a freeze, a slow shot split in two) is still the same picture."""
    if a.end != b.first:
        a, b = b, a
    if a.end != b.first:
        return set()
    return {index for index, _ in a.samples(a.end - 1)} & {index for index, _ in b.samples(b.first)}


def lint(project: Project, name: str) -> dict[str, Any]:
    settings = project.file.lint
    resolved = resolve(project, load_comp(project, name))
    rate = float(resolved.rate)
    warnings = []
    if settings.graphics_min_seconds is not None:
        for overlay in resolved.overlays:
            seconds = (overlay.end - overlay.first) / rate
            if seconds < settings.graphics_min_seconds:
                warnings.append({"rule": "graphics_min_seconds", "layers": [overlay.layer.id],
                                 "message": f"{overlay.layer.id} is on screen {seconds:.2f} s, under "
                                            f"{settings.graphics_min_seconds} s"})
    if settings.repeated_source:
        shown = _shown(resolved)
        for k, (a, of_a) in enumerate(shown):
            for b, of_b in shown[k + 1:]:
                if a.record.key != b.record.key:
                    continue
                shared = (of_a & of_b) - _held_over(a, b)
                if shared:
                    runs = _ranges(list(shared))
                    warnings.append({"rule": "repeated_source", "layers": [a.layer.id, b.layer.id],
                                     "message": f"{a.layer.id} and {b.layer.id} both show {a.record.key} source "
                                                f"frames {', '.join(f'{r[0]} to {r[1]}' for r in runs)}"})
    if settings.music_licence:
        # precomps' music is in the piece too; a clip's own sound is the person's recording, and a
        # voice-over line made here is the person's text in a voice whose terms its record names
        sounds = [sound for sound in resolved.every_sound() if not sound.footage and sound.record.speech is None]
        for key in sorted({sound.record.key for sound in sounds}):
            record = next(sound.record for sound in sounds if sound.record.key == key)
            if record.licence is None:
                warnings.append({"rule": "music_licence", "layers": [s.layer.id for s in sounds
                                                                     if s.record.key == key],
                                 "message": f"{key} has no licence record "
                                            f"(lungecuta licence {key} --name ... --source ...)"})
    if settings.no_black:
        empty = [index for index in range(resolved.end)
                 if not resolved.stack(index) and not resolved.nests_at(index)
                 and not any(o.first <= index < o.end for o in resolved.overlays)]
        for first, last in _ranges(empty):
            warnings.append({"rule": "no_black", "layers": [],
                             "message": f"nothing is on screen on frame{'s' if last > first else ''} {first}"
                                        + (f" to {last}" if last > first else "")})
    if settings.sfx_vary:
        effects = sorted((s for s in resolved.every_sound() if s.record.beats is None and not s.footage),
                         key=lambda s: s.first)
        for before, after in zip(effects, effects[1:]):
            if before.record.key == after.record.key:
                warnings.append({"rule": "sfx_vary", "layers": [before.layer.id, after.layer.id],
                                 "message": f"{before.layer.id} and {after.layer.id}, one after the other, are both "
                                            f"{after.record.key}"})
    if settings.new_image:
        warnings += _new_images(project, resolved)
    if settings.one_lens:
        warnings += _lens_changes(resolved)
    if settings.excluded:
        for cut in resolved.every_cut():
            if cut.record.excluded is not None:
                warnings.append({"rule": "excluded", "layers": [cut.layer.id],
                                 "message": f"{cut.layer.id} shows {cut.record.key}, left out of the edit on "
                                            f"{cut.record.excluded.since}: {cut.record.excluded.note}"})
    return {"comp": name, "warnings": warnings, "settings": settings.model_dump(), "not_checked": NOT_CHECKED}


def _lens_changes(resolved) -> list[dict[str, Any]]:
    """Shots, precomps' included, that show frames of a clip from more than one of its lens
    runs: the clip changed lens there, a jump in framing, depth of field and noise."""
    out = []
    for cut in resolved.every_cut():
        runs = cut.record.lenses
        if not runs or len(runs) == 1:
            continue
        shown = set(cut.all_samples())
        crossed = [(run, [f for f in shown if run.first <= f < run.first + run.frames]) for run in runs]
        crossed = [(run, frames) for run, frames in crossed if frames]
        if len(crossed) > 1:
            parts = ", ".join(f"{run.lens} (source f:{min(frames)} to f:{max(frames)})" for run, frames in crossed)
            out.append({"rule": "one_lens", "layers": [cut.layer.id],
                        "message": f"{cut.layer.id} shows {cut.record.key} across a change of lens: {parts}"})
    return out


def _new_images(project: Project, resolved) -> list[dict[str, Any]]:
    """Shots of clips measured to repeat their images that start partway into one. Only
    clips `lungecuta repeats` has measured are checked, so lint stays as quick as it was."""
    from .repeats import measured

    out = []
    for cut in resolved.cuts:
        found = measured(project, cut.record.key)
        if found is None or not found["repeats"] or cut.remap is not None or cut.speed_track is not None or cut.speed != 1:
            continue
        source = cut.source_frame(cut.first)
        new = found["new"]
        if source in new:
            continue
        before = max((f for f in new if f < source), default=None)
        after = min((f for f in new if f > source), default=None)
        into = "" if before is None else f", {source - before} frames into an image"
        choices = " or ".join(f"f:{f}" for f in (after, before) if f is not None)
        out.append({"rule": "new_image", "layers": [cut.layer.id],
                    "message": f"{cut.layer.id} starts on source frame {source} of {cut.record.key}{into} that lasts "
                               f"{found['every']} frames; start it on a new image: {choices}"})
    return out
