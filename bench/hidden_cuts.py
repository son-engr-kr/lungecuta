"""Whether `lungecuta study` finds the cut under a transition, on comps whose cuts are known.

Each comp's frames come from the editor's preview (src/lungecuta/preview.py) at the two sizes
study reads a video at, and go through study's own reading (`_picture`, `maybe_cuts`); the
cuts are the comp's, as `lungecuta review` has them. For each: how it is joined, the most
TransNet V2 is sure within 4 frames of it (over 0.5, its authors' threshold, is a cut), and
what study makes of it: counted, maybe or missed. `other_maybes` are the maybe-cuts more than
4 frames from any cut.

Usage: uv run python bench/hidden_cuts.py PROJECT COMP...
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from lungecuta import review, shots, study
from lungecuta.comp import load_comp, resolve
from lungecuta.geometry import fitted_size
from lungecuta.images import quantize
from lungecuta.media import Project
from lungecuta.preview import Preview
from lungecuta.seeing import SMALL

NEAR = 4


class Previewed:
    """A comp's frames the way `study.Video.pictures` gives a video's."""

    def __init__(self, preview: Preview, frames: int, rate: float):
        self.preview, self.frames, self.rate = preview, frames, rate

    def pictures(self):
        for index in range(self.frames):
            picture = Image.fromarray(quantize(np.clip(self.preview.display(index), 0, 1)))
            yield (index / self.rate, np.asarray(picture.resize(shots.SIZE, Image.BICUBIC)),
                   np.asarray(picture.resize(fitted_size(picture.size, (SMALL, SMALL)), Image.BICUBIC)))


project = Project.load(Path(sys.argv[1]))
for name in sys.argv[2:]:
    resolved = resolve(project, load_comp(project, name))
    preview = Preview(project, name)
    times, frames, sure = study._picture(Previewed(preview, resolved.end, float(resolved.rate)))
    preview.close()
    found = shots.shots(sure)
    counted, maybe = [shot.first for shot in found[1:]], study.maybe_cuts(times, found, frames)
    near = lambda listed, at: any(abs(at - k) <= NEAR for k in listed)
    cuts = review.shots(resolved, review.techniques_on(project, resolved))[1:]
    rows = [{"cut": f"f:{cut.first}", "join": cut.join, "sure": round(float(sure[max(0, cut.first - 1 - NEAR):cut.first + NEAR].max()), 3),
             "study": "counted" if near(counted, cut.first) else "maybe" if near(maybe, cut.first) else "missed"} for cut in cuts]
    print(json.dumps({"comp": name, "cuts": rows, "other_maybes": [k for k in maybe if not near([cut.first for cut in cuts], k)],
                      "other_cuts": [k for k in counted if not near([cut.first for cut in cuts], k)]}), flush=True)
