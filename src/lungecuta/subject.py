"""`lungecuta subject` (docs/design/11-craft.md, Seeing): where the subject of a frame is, so
that an agent can put a match cut's two shapes in one place, a punch-in on a face, a title
beside a person, and see how far the eye has to go at a cut.

The frame is a comp's as it renders, graphics included, or a clip's as `lungecuta still`
shows it; what is in it is found by `seeing.look_at`, on its display-encoded codes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .comp import load_comp, resolve
from .compose import frames_at, overlay_pages
from .files import write_atomic
from .geometry import area_resize, fitted_size
from .images import png8, quantize
from .look import comp_frame, label as comp_label, place_of
from .media import Project, load_record
from .seeing import Box, Seen, look_at
from .sheet import label as clip_label, pages
from .still import open_clip, source_frame

SUBJECT_DIR = Path("cache") / "lungecuta" / "subject"
TILE_LONG_SIDE = 640
COLUMNS = 2
COLOURS = {"faces": (80, 220, 120), "people": (90, 160, 255), "things": (255, 160, 60), "attention": (170, 170, 170)}
EYE_COLOUR = (255, 255, 0)


def said(seen: Seen) -> dict[str, Any]:
    """What was seen, as `lungecuta subject` and `lungecuta review` print it."""
    main = seen.main()
    out: dict[str, Any] = {"main": None if main is None else {"is": main[0], **main[1].said()}}
    out["eye"] = {"at": [round(v, 4) for v in seen.eye], "pull": round(seen.pull, 3)}
    out |= {"faces": [box.said() for box in seen.faces], "people": [box.said() for box in seen.people],
            "things": [box.said() for box in seen.things]}
    out["attention"] = None if seen.attention is None else seen.attention.said()
    return out


def drawn(frame: np.ndarray, seen: Seen) -> np.ndarray:
    """The frame as an 8-bit tile, what was seen in it outlined and the eye's place crossed."""
    image = Image.fromarray(quantize(frame))
    draw = ImageDraw.Draw(image)
    width, height = image.size

    def outline(box: Box, colour) -> None:
        draw.rectangle([box.left * width, box.top * height, box.right * width - 1, box.bottom * height - 1],
                       outline=colour, width=2)

    if seen.attention is not None:
        outline(seen.attention, COLOURS["attention"])
    for kind in ("things", "people", "faces"):
        for box in getattr(seen, kind):
            outline(box, COLOURS[kind])
    x, y = seen.eye[0] * width, seen.eye[1] * height
    draw.line([(x - 9, y), (x + 9, y)], fill=EYE_COLOUR, width=2)
    draw.line([(x, y - 9), (x, y + 9)], fill=EYE_COLOUR, width=2)
    return np.asarray(image)


def subject(project: Project, at: tuple[str, ...], *, comp: str | None = None, key: str | None = None,
            threads: int | None = None, out: Path | None = None) -> dict[str, Any]:
    """What is in each of the frames `at` of a comp or of a clip."""
    assert at, "give at least one --at"
    tiles, labels, found = [], [], []

    def look(frame: np.ndarray, place: dict[str, Any], text: str) -> None:
        seen = look_at(frame)
        shown = (frame.shape[1], frame.shape[0])
        size = fitted_size(shown, (TILE_LONG_SIDE, TILE_LONG_SIDE))
        tiles.append(drawn(area_resize(frame, size) if size != shown else frame, seen))
        labels.append(text)
        found.append(place | said(seen))

    if comp is not None:
        resolved = resolve(project, load_comp(project, comp))
        indices = [comp_frame(resolved, text) for text in at]
        with overlay_pages(project, resolved, indices) as opened:
            for index, frame in zip(indices, frames_at(project, resolved, indices, opened, threads=threads)):
                place = place_of(resolved, index)
                look(frame, place, comp_label(place))
    else:
        clip = open_clip(project, load_record(project, key))
        for text in at:
            index = source_frame(text, rate=clip.rate, frames=clip.video.frames)
            look(clip.show(clip.read(index), threads=threads),
                 {"frame": index, "seconds": round(float(index / clip.rate), 6)}, clip_label(index, clip.rate))
    (sheet,) = pages(tiles, labels, columns=min(COLUMNS, len(tiles)), rows=len(tiles))
    if out is None:
        names = "-".join(str(entry["frame"]) for entry in found[:4]) + ("-more" if len(found) > 4 else "")
        out = project.directory / SUBJECT_DIR / f"{comp or key}_f{names}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, png8(sheet))
    return {"png": str(out), **({"comp": comp} if comp is not None else {"media": key}), "frames": found}
