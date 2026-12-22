"""Preview frames for the editor (docs/design/01-architecture.md, Preview and final): the
same chain as a render, run on each clip's proxy at a preview size, sent to the browser
as sRGB-encoded 8-bit RGBA.

Proxies are read by PyAV with each container kept open, which decodes them identically
to the ffmpeg CLI and seeks in about 5 ms (`bench/pyav_check.py`). The preview size is the
comp's size divided by the smallest whole number that brings it to the project's
`proxy_height` or under, so both sides stay whole (a 1080x1920 comp previews at
270x480, a 3840x2160 one at 960x540). Graphics layers are not drawn here: the editor
draws them live over these frames while they are being edited.
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import PyOpenColorIO as ocio

from . import color, fx, grade
from .comp import Cut, Nest, Resolved, load_comp, resolve
from .decode import to_rgb
from .files import content_hash, content_hash_text
from .geometry import area_resize, shown_size
from .media import Project
from .compose import Laid, composite_alpha, page_layer, placed_layer, placed_nest, shown
from .overlays import at_divisor

VIEWER_DISPLAY = "sRGB - Display"  # what Chrome expects, encoding the same light (01-architecture.md)
CACHE_BYTES = 2 << 30  # a memory budget for rendered preview frames, not a measured figure


def preview_divisor(size: tuple[int, int], proxy_height: int) -> int:
    width, height = size
    for k in range(1, height + 1):
        if height % k == 0 and width % k == 0 and height // k <= proxy_height:
            return k
    raise AssertionError(f"no whole preview size for {width}x{height}")


class ProxyReader:
    """One proxy file kept open, read frame by frame by index (PyAV)."""

    def __init__(self, path: Path, rate: Fraction):
        assert path.is_file(), f"{path} is missing; lungecuta proxy makes it again"
        self.container = av.open(str(path))
        self.stream = self.container.streams.video[0]
        self.rate = rate
        self.first = self.stream.start_time or 0
        self.next_index: int | None = None
        self.frames = None

    def planes(self, index: int) -> np.ndarray:
        """The frame's 4:4:4 planes, the decoder's own codes, as float32 3xHxW."""
        if self.next_index != index:
            target = self.first + round(Fraction(index) / self.rate / self.stream.time_base)
            self.container.seek(target, stream=self.stream, backward=True, any_frame=False)
            self.frames = (f for f in self.container.decode(self.stream) if f.pts is not None and f.pts >= target)
        frame = next(self.frames)
        assert frame.format.name == "yuv444p10le", f"a proxy decodes as {frame.format.name}"
        out = np.empty((3, frame.height, frame.width), np.float32)
        for k, plane in enumerate(frame.planes):
            rows = np.frombuffer(plane, np.uint16).reshape(plane.height, plane.line_size // 2)
            out[k] = rows[:, :plane.width]
        self.next_index = index + 1
        return out

    def close(self) -> None:
        self.container.close()


class Preview:
    """A comp's preview frames, cached by the comp's version (its file's hash and the
    files it depends on) and the frame index."""

    def __init__(self, project: Project, name: str, cache_bytes: int = CACHE_BYTES):
        self.project, self.name = project, name
        self.lock = threading.RLock()  # PyAV's readers are not thread-safe; `frame` holds it across `display`
        self.readers: dict[str, ProxyReader] = {}
        self.cache: OrderedDict[tuple[str, int], bytes] = OrderedDict()
        self.cache_bytes, self.cached = cache_bytes, 0
        self.reload()

    def reload(self) -> None:
        """Read the comp again (after an edit); frames of other versions stay cached under
        their own hash and age out. The comp's hash and the stamps of the files it depends
        on are taken before they are read, and read again until nothing changed while they
        were read, so a write in the middle of a read is never taken for the version read:
        that once kept an old comp under a new hash, and every later edit was refused."""
        comp_path = self.project.directory / "comps" / f"{self.name}.json"
        paths = self._paths() if hasattr(self, "resolved") else set()
        while True:
            read_hash = content_hash(comp_path)
            before = self._stamps(paths)
            self.project = Project.load(self.project.directory)
            self.comp = load_comp(self.project, self.name)
            self.resolved: Resolved = resolve(self.project, self.comp)
            now = self._paths()
            if now == paths and self._stamps(now) == before and content_hash(comp_path) == read_hash:
                break
            paths = now
        self.hash, self.inputs = read_hash, before
        self.effects = fx.Plan(self.resolved)
        self.version = content_hash_text(self.hash + repr(self.inputs))
        divisor = preview_divisor(tuple(self.comp.size), self.project.file.proxy_height)
        self.divisor = divisor
        self.size = (self.comp.size[0] // divisor, self.comp.size[1] // divisor)
        settings = self.project.file.color
        cfg = color.config(settings.config)
        self.view = color.view_processor(settings.config, settings.working, settings.display, settings.view)
        self.to_viewer = cfg.getProcessor(
            ocio.ColorSpaceTransform(src=settings.display, dst=VIEWER_DISPLAY)).getDefaultCPUProcessor()

    def _paths(self) -> set[str]:
        """The files besides the comp that decide its frames: the comps it places as
        precomps, the styles its layers and theirs place (linked, so editing one changes
        every placement) and the looks and LUTs their grades read."""
        paths = {f"comps/{name}.json" for name in self.resolved.precomps()}
        paths |= {f"styles/{name}.json" for name in self.resolved.placed_styles()}
        for cut in self.resolved.every_cut():
            paths.update(f"styles/{name}.json" for name in grade.looks(self.project, cut.layer.grade))
            paths.update(op.path for op in grade.operations(self.project, cut.layer.grade) if op.op == "lut")
        return paths

    def _stamps(self, paths: set[str]) -> tuple:
        """Each file's size and modification time."""
        stats = []
        for relative in sorted(paths):
            stat = (self.project.directory / relative).stat()
            stats.append((relative, stat.st_size, stat.st_mtime_ns))
        return tuple(stats)

    def _inputs(self) -> tuple:
        return self._stamps(self._paths())

    def stale(self) -> bool:
        """Whether the comp or a file it depends on changed since it was read."""
        return content_hash(self.project.directory / "comps" / f"{self.name}.json") != self.hash \
            or self._inputs() != self.inputs

    def _reader(self, cut: Cut) -> ProxyReader:
        key = cut.record.key
        if key not in self.readers:
            assert cut.record.proxy is not None, f"{key} has no proxy; lungecuta proxy --comp {self.name} makes it"
            self.readers[key] = ProxyReader(self.project.directory / cut.record.proxy.path, cut.media_rate)
        return self.readers[key]

    def _layer(self, cut: Cut, index: int, canvas: tuple[int, int] | None = None) -> tuple[np.ndarray, np.ndarray | float]:
        """A footage layer at the preview's scale on `canvas` (the comp's preview size by
        default; a precomp's when it is inside one)."""
        canvas = canvas or self.size
        settings = self.project.file.color
        record = cut.record
        into = color.input_processor(settings, record.color.space)

        def working() -> Iterator[tuple[np.ndarray, float]]:
            for source, weight in cut.samples(index):
                planes = self._reader(cut).planes(source)
                decoded = to_rgb(*planes, bits=10, matrix=record.color.matrix, range_=record.color.range)
                color.apply(into, decoded)
                yield decoded, weight

        frame, found = shown(self.project, cut, index, working())
        # The proxy is a smaller copy of the original: its pixels stand for (original /
        # proxy) original pixels, a little more or less across than down where its width was
        # rounded, and the preview canvas is the comp divided by `divisor`.
        video = record.probe.video
        factor = tuple(full / small / self.divisor for full, small in
                       zip(shown_size(video.size, video.rotation), shown_size(record.proxy.size, video.rotation)))
        faded = cut.opacity_at(index)
        if cut.placement is None and not cut.layer.masks and frame.shape[1::-1] == canvas and factor == (1.0, 1.0):
            return (frame, 1.0) if faded == 1.0 else (frame * np.float32(faded), faded)
        # the same placement, and motion blur, as a render's, at the preview's scale
        placed, alpha = placed_layer(self.project, cut, index, frame, canvas, factor, found=found)
        return placed * np.float32(faded), alpha * np.float32(faded)

    def _layers(self, resolved: Resolved, index: int, canvas: tuple[int, int], captures: dict | None,
                prefix: str = "", top: bool = False) -> list:
        """A comp's layers at the preview's scale on `canvas`, premultiplied, with coverage,
        in stack order: its footage and precomps, and with `captures` (a draft render's,
        made at the preview's scale: `overlays.captures` with its divisor) its graphics
        under footage through the inverse view; the top run of graphics too when `top`."""
        cuts = {cut.layer.id: cut for cut in resolved.stack(index)}
        nests = {nest.layer.id: nest for nest in resolved.nests_at(index)}
        overlays = {overlay.layer.id: overlay for overlay in resolved.overlays}
        layers = []
        for layer in resolved.comp.layers:
            if layer.id in cuts:
                placed = self._layer(cuts[layer.id], index, canvas)
            elif layer.id in nests:
                placed = self._nest(nests[layer.id], index, canvas, captures, f"{prefix}{layer.id}/")
            elif captures is not None and prefix + layer.id in captures and (top or not overlays[layer.id].top):
                overlay = at_divisor(overlays[layer.id], tuple(resolved.comp.size), self.divisor)
                placed = page_layer(self.project, overlay, captures[prefix + layer.id], canvas, None, inline=True)
            else:
                continue
            layers.append(Laid(*placed, layer.blend))
        return layers

    def _working(self, resolved: Resolved, index: int, canvas: tuple[int, int], captures: dict | None = None,
                 prefix: str = "") -> tuple[np.ndarray, np.ndarray]:
        """A comp's frame at the preview's scale on `canvas`, premultiplied, with coverage:
        its footage and precomps in stack order, and its graphics when `captures` are given
        (inside a precomp they are never the top of the final stack, D15)."""
        return composite_alpha(self._layers(resolved, index, canvas, captures, prefix, top=bool(prefix)), canvas,
                               self.project)

    def _nest(self, nest: Nest, index: int, canvas: tuple[int, int], captures: dict | None = None,
              prefix: str = "") -> tuple[np.ndarray, np.ndarray]:
        """A precomp layer at the preview's scale: the precomp drawn on a canvas its size
        over the preview's divisor, placed as the render places it."""
        assert not nest.resolved.comp.effects, (
            f"precomp {nest.layer.comp} has picture effects, which are applied to a comp's own render only so far")
        width, height = nest.resolved.comp.size
        inner = (max(1, round(width / self.divisor)), max(1, round(height / self.divisor)))
        premultiplied, cover = self._working(nest.resolved, nest.frame(index), inner, captures, prefix)
        # the inner canvas's pixels stand for (precomp / inner) precomp pixels, `divisor` of which make a preview pixel
        factor = (width / inner[0] / self.divisor, height / inner[1] / self.divisor)
        return placed_nest(self.project, nest, index, premultiplied, cover, canvas, factor)

    def display(self, index: int) -> np.ndarray:
        """Comp frame `index` at the preview size in the project's display encoding, what
        a render's footage would hold there (graphics are drawn by the editor live), with
        the comp's picture effects but a datamosh (05-motion-graphics.md, Picture effects)."""
        assert 0 <= index < self.resolved.end, f"frame {index} is outside the comp (0 to {self.resolved.end - 1})"
        with self.lock:
            frame = self._working(self.resolved, index, self.size)[0]
            color.apply(self.view, frame)
            return self.effects.apply_local(index, frame)

    def draft(self, index: int, captures: dict) -> np.ndarray:
        """Comp frame `index` at the preview size with its graphics, display-encoded, as
        `compose.finish` makes it at the comp's size: a draft render's frame (08-deliver.md,
        Drafts). `captures` are the frame's, made at the preview's scale."""
        assert 0 <= index < self.resolved.end, f"frame {index} is outside the comp (0 to {self.resolved.end - 1})"
        with self.lock:
            frame = composite_alpha(self._layers(self.resolved, index, self.size, captures), self.size, self.project)[0]
        color.apply(self.view, frame)
        for overlay in self.resolved.overlays:
            if overlay.top and overlay.layer.id in captures:
                page, page_alpha = page_layer(self.project, at_divisor(overlay, tuple(self.comp.size), self.divisor),
                                              captures[overlay.layer.id], self.size, None, inline=False)
                frame = np.ascontiguousarray(page + frame * (1 - page_alpha), dtype=np.float32)
        return frame

    def veiled(self, layer_id: str, index: int, shots: list[tuple[int, bytes]]) -> tuple[np.ndarray, np.ndarray]:
        """A graphics layer's coverage of each preview pixel on comp frame `index`, by its captures
        there, and how much of each pixel the footage and precomps above it cover: what is written
        behind somebody, and what hides it."""
        names = [layer.id for layer in self.resolved.comp.layers]
        above = {layer.id for layer in self.resolved.comp.layers[names.index(layer_id) + 1:]
                 if layer.type in ("footage", "comp") and layer.blend is None}
        overlay = next(one for one in self.resolved.overlays if one.layer.id == layer_id)
        clear = np.ones((self.size[1], self.size[0], 1), np.float32)
        with self.lock:
            for cut in self.resolved.stack(index):
                if cut.layer.id in above:
                    clear *= 1 - self._layer(cut, index)[1]
            for nest in self.resolved.nests_at(index):
                if nest.layer.id in above:
                    clear *= 1 - self._nest(nest, index, self.size)[1]
        ink = page_layer(self.project, at_divisor(overlay, tuple(self.comp.size), self.divisor), shots, self.size, None, inline=False)[1]
        return ink, 1 - clear

    def thumbnail(self, layer_id: str, height: int) -> np.ndarray:
        """A footage layer's first frame alone, placed as the comp places it, on black,
        `height` lines tall (area-averaged from the preview size), sRGB-encoded uint8 for
        the timeline."""
        cut = next(c for c in self.resolved.cuts if c.layer.id == layer_id)
        with self.lock:
            frame = np.ascontiguousarray(composite_alpha([self._layer(cut, cut.first)], self.size)[0])
            color.apply(self.view, frame)
            color.apply(self.to_viewer, frame)
        width = max(1, round(self.size[0] * height / self.size[1]))
        small = area_resize(np.clip(frame, 0, 1), (width, height)) if height < self.size[1] else frame
        return np.floor(np.clip(small, 0, 1) * np.float32(255) + np.float32(0.5)).astype(np.uint8)

    def frame(self, index: int) -> bytes:
        """Comp frame `index` as RGBA bytes at the preview size, sRGB-encoded for the viewer."""
        assert 0 <= index < self.resolved.end, f"frame {index} is outside the comp (0 to {self.resolved.end - 1})"
        with self.lock:
            key = (self.version, index)
            if key in self.cache:
                self.cache.move_to_end(key)
                return self.cache[key]
            frame = self.display(index)
            color.apply(self.to_viewer, frame)
            rgba = np.empty(frame.shape[:2] + (4,), np.uint8)
            rgba[..., :3] = np.floor(np.clip(frame, 0, 1) * np.float32(255) + np.float32(0.5))
            rgba[..., 3] = 255
            data = rgba.tobytes()
            self.cache[key] = data
            self.cached += len(data)
            while self.cached > self.cache_bytes:
                _, old = self.cache.popitem(last=False)
                self.cached -= len(old)
            return data

    def close(self) -> None:
        for reader in self.readers.values():
            reader.close()
