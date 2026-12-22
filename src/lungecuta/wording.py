"""The words on a comp's graphics pages (docs/design/11-craft.md, Words): what is written,
how long it can be read, how large it is and where it stands, for `lungecuta review`.

They are read from the pages themselves, opened as a capture opens them and taken through
their time with `renderAt`, not from the layers' params, so a project's own page is read as
lungecuta's are. What counts as written is a text node that shows: not hidden, at least half
opaque with everything it is inside of, and with a size. Text a page draws on a canvas, sets
through CSS (`content`) or holds as a picture is not seen.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from . import graphics, overlays
from .comp import Resolved
from .compose import _all_overlays, photos_of
from .media import Project
from .ticks import ticks_per_frame

SAMPLES_A_SECOND = 10  # how often a page's words are read
# Characters a second a viewer is given at most. Netflix's timed text style guides: English 20 for
# adult programmes, Korean 12
READS = {"latin": 20.0, "hangul": 12.0}

_WORDS = """(letters) => {
  const known = window.__lungecuta_blocks ??= new Map();
  const found = new Map();
  const styles = new Map();
  const style = (el) => styles.get(el) ?? (styles.set(el, getComputedStyle(el)), styles.get(el));
  const seen = (el) => { let a = 1; for (let e = el; e; e = e.parentElement) a *= parseFloat(style(e).opacity); return a; };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode, el = node.parentElement;
    if (["SCRIPT", "STYLE", "TEMPLATE", "NOSCRIPT", "TITLE", "DESC"].includes(el.tagName.toUpperCase())) continue;
    let block = el;
    while (block !== document.body && style(block).display.startsWith("inline")) block = block.parentElement;
    if (!found.has(block)) found.set(block, { text: "", box: null, size: 0, letters: [] });
    const entry = found.get(block);
    if (!node.textContent.trim()) { entry.text += " "; continue; }
    if (style(el).visibility !== "visible" || seen(el) < 0.5) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    entry.text += node.textContent;
    const b = entry.box;
    entry.box = b ? [Math.min(b[0], r.left), Math.min(b[1], r.top), Math.max(b[2], r.right), Math.max(b[3], r.bottom)]
                  : [r.left, r.top, r.right, r.bottom];
    if (letters) {
      let at = 0;
      for (const c of node.textContent) {
        range.setStart(node, at);
        range.setEnd(node, at += c.length);
        const q = range.getBoundingClientRect();
        if (c.trim() && q.width && q.height)
          entry.letters.push([c, [q.left / innerWidth, q.top / innerHeight, q.right / innerWidth, q.bottom / innerHeight]]);
      }
    }
    const scale = el.offsetHeight ? el.getBoundingClientRect().height / el.offsetHeight : 1;
    entry.size = Math.max(entry.size, parseFloat(style(el).fontSize) * scale / innerHeight);
  }
  const out = [];
  for (const [block, entry] of found) {
    if (!entry.box) continue;
    if (!known.has(block)) known.set(block, known.size);
    out.push({ block: known.get(block), text: entry.text.replace(/\\s+/g, " ").trim(), size: entry.size, letters: entry.letters,
               box: [entry.box[0] / innerWidth, entry.box[1] / innerHeight, entry.box[2] / innerWidth, entry.box[3] / innerHeight] });
  }
  return out;
}"""


@dataclass
class Text:
    """A line or a block of words on screen: what it says at its fullest, over the comp
    frames [first, end), its type's size as a share of the frame's height, and at each frame
    it was read on, its box in fractions of the comp's frame (none inside a precomp), and
    under a layer the box of each letter that shows."""

    layer: str
    text: str
    first: int
    end: int
    size: float
    top: bool  # over everything, not under a layer that may hide part of it
    boxes: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)
    letters: dict[int, list[tuple[str, tuple[float, float, float, float]]]] = field(default_factory=dict)

    @property
    def middle(self) -> int | None:
        """The frame nearest its middle that it was read on."""
        half = (self.first + self.end) / 2
        return min(self.boxes, key=lambda index: abs(index - half)) if self.boxes else None


def script(text: str) -> str | None:
    """How a text is read, by which its speed is judged: `hangul` when most of its letters
    are, `latin` for alphabets, None for Chinese and Japanese, whose limits are not read."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "latin"
    if any("\u3040" <= c <= "\u30ff" or "\u3400" <= c <= "\u9fff" for c in letters):
        return None
    return "hangul" if 2 * sum("\uac00" <= c <= "\ud7a3" for c in letters) > len(letters) else "latin"


def _goes_on(before: str, after: str) -> bool:
    """Whether a block's words are the ones it had, more or fewer of them, or a number that
    ran on, rather than another text in its place."""
    a, b = (re.sub(r"\d+", "0", text) for text in (before, after))
    return a in b or b in a


def _placed(resolved: Resolved, overlay, index: int, box: list[float]) -> tuple[float, float, float, float]:
    """A box on a page, in fractions of it, where the layer's transform puts it in the comp."""
    if overlay.placement is None:
        return tuple(box)
    width, height = resolved.comp.size
    ticks = index * ticks_per_frame(resolved.rate)
    (x, y), (wide, tall), _ = overlay.placement.at(ticks)
    turn, anchor = math.radians(overlay.placement.rotation_at(ticks)), overlay.placement.anchor
    points = []
    for px, py in ((box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])):
        dx, dy = (px - anchor[0]) * width * wide, (py - anchor[1]) * height * tall
        points.append((x + (math.cos(turn) * dx - math.sin(turn) * dy) / width,
                       y + (math.sin(turn) * dx + math.cos(turn) * dy) / height))
    across, down = zip(*points)
    return min(across), min(down), max(across), max(down)


def texts(project: Project, resolved: Resolved) -> list[Text]:
    """Every text on the comp's graphics layers, precomps' included, in the order it comes."""
    pages = {path: (overlay, size) for path, overlay, size in _all_overlays(resolved)}
    if not pages:
        return []
    step = max(1, round(resolved.rate / SAMPLES_A_SECOND))
    times: dict[str, list[tuple[int, float]]] = {}
    for index in range(0, resolved.end, step):
        for path, shots in overlays.visible(resolved, index):
            times.setdefault(path, []).append((index, shots[len(shots) // 2][1]))
    found: list[Text] = []
    with graphics.chromium() as browser:
        for path, moments in times.items():
            overlay, size = pages[path]
            own = path == overlay.layer.id  # not inside a precomp
            now: dict[int, Text] = {}
            with graphics.opened(browser, project.directory / overlay.layer.page, size, overlay.layer.params,
                                 photos_of(project, overlay), markers=overlay.markers) as page:
                for index, t in moments:
                    page.evaluate("t => window.renderAt(t)", t)
                    tall = 1.0 if not own or overlay.placement is None else overlay.placement.at(index * ticks_per_frame(resolved.rate))[1][1]
                    for row in page.evaluate(_WORDS, own and not overlay.top):
                        size, text = row["size"] * tall, now.get(row["block"])
                        # another text in the same place, or the same one back after it had gone, is a new one
                        if text is None or not _goes_on(text.text, row["text"]) or index > text.end:
                            text = now[row["block"]] = Text(path, row["text"], index, index, size, own and overlay.top)
                            found.append(text)
                        text.text = max(text.text, row["text"], key=len)
                        text.size = max(text.size, size)
                        text.end = min(index + step, resolved.end, overlay.end if own else resolved.end)
                        if own:
                            text.boxes[index] = _placed(resolved, overlay, index, row["box"])
                            if row["letters"]:
                                text.letters[index] = [(letter, _placed(resolved, overlay, index, box)) for letter, box in row["letters"]]
    return sorted(found, key=lambda text: (text.first, text.layer))


def speed(text: Text, rate) -> float:
    """Characters a second, spaces and marks included, as the style guides count them."""
    return len(text.text) / float((text.end - text.first) / rate)


def summed(found: list[Text], rate) -> list[dict[str, Any]]:
    """The texts by layer: how many, the usual and the quickest reading speed, the smallest type."""
    import statistics

    rows = []
    for layer in dict.fromkeys(text.layer for text in found):
        own = [text for text in found if text.layer == layer]
        quick = max(own, key=lambda text: speed(text, rate))
        rows.append({"layer": layer, "texts": len(own),
                     "characters_a_second": round(statistics.median(speed(text, rate) for text in own), 1),
                     "quickest": {"text": quick.text[:60], "at": f"f:{quick.first}", "characters_a_second": round(speed(quick, rate), 1)},
                     "smallest_type": round(min(text.size for text in own), 4)})
    return rows
