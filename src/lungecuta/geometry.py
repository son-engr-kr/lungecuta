"""Frame geometry: the orientation a clip is shown in, and exact area downscaling."""
from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from scipy import sparse


def turns(rotation: int) -> int:
    """Quarter turns counterclockwise for a rotation tag: FFmpeg's display matrix rotates
    counterclockwise (`av_display_rotation_get`), and ffprobe prints that angle. Checked
    against ffmpeg's autorotate at 0, 90, 180 and -90 (tests/test_still.py) and on the HLG
    sample (a media test)."""
    assert rotation % 90 == 0, f"a rotation of {rotation} degrees is not a quarter turn"
    return (rotation // 90) % 4


def oriented(image: np.ndarray, rotation: int) -> np.ndarray:
    """An HxWx3 frame in the coded orientation turned the way the clip is shown."""
    k = turns(rotation)
    return np.ascontiguousarray(np.rot90(image, k)) if k else image


def shown_size(coded: tuple[int, int], rotation: int) -> tuple[int, int]:
    width, height = coded
    return (height, width) if turns(rotation) % 2 else (width, height)


def scaled_size(size: tuple[int, int], height: int) -> tuple[int, int]:
    """`size` at `height` lines, its shape kept to the nearest pixel of width."""
    width, own_height = size
    return max(1, round(Fraction(width * height, own_height))), height


def fitted_size(shown: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """The largest size of `shown`'s shape inside `box`, to the nearest pixel (a thumbnail),
    and never larger than the frame itself."""
    scale = min(1.0, box[0] / shown[0], box[1] / shown[1])
    return max(1, round(shown[0] * scale)), max(1, round(shown[1] * scale))


def area_resize(image: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    """Average every output pixel over the input area it covers (exact box filter)."""
    height, width, channels = image.shape
    out_width, out_height = size
    rows = _area_weights(height, out_height)
    columns = _area_weights(width, out_width)
    tall = (rows @ image.reshape(height, width * channels)).reshape(out_height, width, channels)
    flat = tall.transpose(0, 2, 1).reshape(out_height * channels, width) @ columns.T
    return np.ascontiguousarray(flat.reshape(out_height, channels, out_width).transpose(0, 2, 1), dtype=np.float32)


def _area_weights(size_in: int, size_out: int) -> np.ndarray:
    assert size_out <= size_in, "area_resize only shrinks"
    weights = np.zeros((size_out, size_in), np.float32)
    scale = Fraction(size_in, size_out)
    for i in range(size_out):
        start, end = i * scale, (i + 1) * scale
        for j in range(int(start), -(-end.numerator // end.denominator)):
            overlap = min(end, j + 1) - max(start, Fraction(j))
            weights[i, j] = float(overlap / scale)
    return weights


def reflected(index: np.ndarray, size: int) -> np.ndarray:
    """Pixel indices beyond a row of `size` pixels as those of its reflection, repeated
    without end (d c b a | a b c d | d c b a)."""
    within = np.mod(index, 2 * size)
    return np.where(within < size, within, 2 * size - 1 - within).astype(np.int64)


def place_weights(size_in: int, size_out: int, scale: float, offset: float,
                  mirror: bool = False) -> tuple[sparse.csr_array, np.ndarray]:
    """One axis of a layer placed in a comp: output pixel i covers [i, i + 1), which is
    source [(i - offset) / scale, (i + 1 - offset) / scale). Shrinking (scale at most 1)
    averages the source over that interval exactly; enlarging interpolates linearly at the
    pixel's centre. Returns the weights (size_out x size_in, sparse: each output pixel takes
    a few source pixels), premultiplied by the share of each output pixel the source
    covers, and that share, which becomes the layer's alpha. With `mirror` the source goes
    on beyond its edges as its reflection, so it covers every output pixel."""
    assert scale > 0, f"a scale of {scale} is not positive"
    edges = (np.arange(size_out + 1, dtype=np.float64) - offset) / scale
    low, high = edges[:-1], edges[1:]
    if scale <= 1:
        # the source cells an output pixel's interval can meet: from the one holding its
        # start, at most ceil(1 / scale) + 1 of them
        cells = np.floor(low)[:, None] + np.arange(math.ceil(1 / scale) + 2)[None, :]
        overlap = np.clip(np.minimum(high[:, None], cells + 1) - np.maximum(low[:, None], cells), 0, None)
        weights = overlap / (high - low)[:, None]
        rows = np.broadcast_to(np.arange(size_out)[:, None], cells.shape)
        keep = ((cells >= 0) & (cells < size_in) | mirror) & (overlap > 0)
        matrix = sparse.csr_array((weights[keep], (rows[keep], reflected(cells[keep], size_in))),
                                  shape=(size_out, size_in))
    else:
        centre = (low + high) / 2 - 0.5
        inside = (centre >= -0.5) & (centre <= size_in - 0.5) | mirror
        below = np.floor(centre)  # the edge pixel holds beyond the first and last centres, as its reflection does
        within = (lambda k: reflected(k, size_in)) if mirror else (lambda k: np.clip(k, 0, size_in - 1).astype(np.int64))
        left, right = within(below), within(below + 1)
        share = centre - below
        rows = np.nonzero(inside)[0]
        matrix = sparse.csr_array((np.concatenate([1 - share[rows], share[rows]]),
                                   (np.concatenate([rows, rows]), np.concatenate([left[rows], right[rows]]))),
                                  shape=(size_out, size_in))
    matrix.sum_duplicates()  # at an edge both neighbours are the edge pixel: its weights add
    if mirror:
        return matrix.astype(np.float32), np.ones(size_out, np.float32)
    covered = np.clip(np.minimum(high, size_in) - np.maximum(low, 0), 0, None) / (high - low)
    covered = np.clip(covered, 0, 1)
    if scale > 1:
        matrix.data *= np.repeat(covered, np.diff(matrix.indptr))
    return matrix.astype(np.float32), covered.astype(np.float32)


def place(frame: np.ndarray, comp: tuple[int, int], *, position: tuple[float, float], anchor: tuple[float, float],
          scale: tuple[float, float], rotation: float = 0.0, mask: np.ndarray | None = None,
          mirror: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """A layer's frame (HxWx3) placed in a comp of `comp` (width, height): returns the
    comp-sized frame, premultiplied by its alpha, and the alpha (HxWx1), 0 where the layer
    does not reach. `rotation` is in degrees, clockwise on screen about the anchor, as in
    After Effects. `mask` (HxWx1, in the layer's own pixels) is the layer's own alpha,
    resampled with its colour. With `mirror` the layer goes on beyond its frame as its
    reflection, its mask with it."""
    if mask is not None:
        frame = np.concatenate([frame * mask, mask], axis=2)
    if rotation % 360 != 0:
        out, alpha = _rotated(frame, comp, position=position, anchor=anchor, scale=scale, rotation=rotation, mirror=mirror)
    else:
        out, alpha = _straight(frame, comp, position=position, anchor=anchor, scale=scale, mirror=mirror)
    if mask is None:
        return out, alpha
    # the mask came through as a fourth channel, already scaled by the geometric coverage
    return np.ascontiguousarray(out[..., :3]), np.ascontiguousarray(out[..., 3:])


def place_mean(frame: np.ndarray, comp: tuple[int, int], samples: list[tuple], *, mask: np.ndarray | None = None,
               mirror: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """The mean of `place` over `samples`, each a (position, scale, opacity, anchor, rotation) whose
    colour and alpha its opacity weights: what motion blur averages. A placement without a turn is
    linear in each axis's weights, so samples that share one axis's, as all of them do when a layer
    goes sideways, are one placement by the sum of the other axis's."""
    if len(samples) == 1:  # a still layer, the most common of all: nothing to add up
        ((position, scale, opacity, anchor, rotation),) = samples
        placed, alpha = place(frame, comp, position=position, anchor=anchor, scale=scale, rotation=rotation, mask=mask, mirror=mirror)
        return placed * np.float32(opacity), alpha * np.float32(opacity)
    layers = frame if mask is None else np.concatenate([frame * mask, mask], axis=2)
    height, width, channels = layers.shape
    comp_w, comp_h = comp
    total, cover = np.zeros((comp_h, comp_w, channels), np.float32), np.zeros((comp_h, comp_w, 1), np.float32)
    straight = [sample for sample in samples if sample[4] % 360 == 0]
    across = [(scale[0], position[0] * comp_w - anchor[0] * width * scale[0]) for position, scale, _, anchor, _ in straight]
    down = [(scale[1], position[1] * comp_h - anchor[1] * height * scale[1]) for position, scale, _, anchor, _ in straight]
    sideways = len(set(down)) <= len(set(across))
    groups: dict[tuple, list] = {}
    for x, y, sample in zip(across, down, straight):
        shared, own = (y, x) if sideways else (x, y)
        groups.setdefault(shared, []).append((own, sample[2]))
    for shared, moving in groups.items():
        placed = {"x": moving, "y": [(shared, 1.0)]} if sideways else {"x": [(shared, 1.0)], "y": moving}
        columns, cover_x = _summed_weights(width, comp_w, placed["x"], mirror)
        rows, cover_y = _summed_weights(height, comp_h, placed["y"], mirror)
        out, alpha = _through(layers, rows, cover_y, columns, cover_x)
        total += out
        cover += alpha
    for position, scale, opacity, anchor, rotation in samples:
        if rotation % 360 != 0:
            out, alpha = _rotated(layers, comp, position=position, anchor=anchor, scale=scale, rotation=rotation, mirror=mirror)
            total += out * np.float32(opacity)
            cover += alpha * np.float32(opacity)
    total /= np.float32(len(samples))
    cover /= np.float32(len(samples))
    if mask is None:
        return total, cover
    return np.ascontiguousarray(total[..., :3]), np.ascontiguousarray(total[..., 3:])


def _summed_weights(size_in: int, size_out: int, placed: list[tuple[tuple[float, float], float]],
                    mirror: bool) -> tuple[sparse.csr_array, np.ndarray]:
    """`place_weights` summed over ((scale, offset), weight), its cover too."""
    data, rows, columns, cover = [], [], [], np.zeros(size_out, np.float32)
    for (scale, offset), weight in placed:
        matrix, covered = place_weights(size_in, size_out, scale, offset, mirror)
        data.append(matrix.data * np.float32(weight))
        rows.append(np.repeat(np.arange(size_out), np.diff(matrix.indptr)))
        columns.append(matrix.indices)
        cover += covered * np.float32(weight)
    return sparse.csr_array((np.concatenate(data), (np.concatenate(rows), np.concatenate(columns))),
                            shape=(size_out, size_in)), cover


def _straight(frame: np.ndarray, comp: tuple[int, int], *, position: tuple[float, float],
              anchor: tuple[float, float], scale: tuple[float, float],
              mirror: bool = False) -> tuple[np.ndarray, np.ndarray]:
    height, width, _ = frame.shape
    comp_w, comp_h = comp
    columns, cover_x = place_weights(width, comp_w, scale[0], position[0] * comp_w - anchor[0] * width * scale[0], mirror)
    rows, cover_y = place_weights(height, comp_h, scale[1], position[1] * comp_h - anchor[1] * height * scale[1], mirror)
    return _through(frame, rows, cover_y, columns, cover_x)


def _through(frame: np.ndarray, rows: sparse.csr_array, cover_y: np.ndarray, columns: sparse.csr_array,
             cover_x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A frame through each axis's weights, and the alpha their covers make."""
    height, width, channels = frame.shape
    comp_w, comp_h = columns.shape[0], rows.shape[0]
    tall = (rows @ frame.reshape(height, width * channels)).reshape(comp_h, width, channels)
    wide = np.ascontiguousarray(tall.transpose(1, 0, 2)).reshape(width, comp_h * channels)
    out = (columns @ wide).reshape(comp_w, comp_h, channels).transpose(1, 0, 2)
    alpha = (cover_y[:, None] * cover_x[None, :])[..., None]
    return np.ascontiguousarray(out, dtype=np.float32), alpha.astype(np.float32)


def _rotated(frame: np.ndarray, comp: tuple[int, int], *, position: tuple[float, float], anchor: tuple[float, float],
             scale: tuple[float, float], rotation: float, mirror: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """A rotated placement: the frame scaled first with `place_weights` (exact averaging
    when it shrinks), then sampled bilinearly, premultiplied colour and coverage alike, at
    each comp pixel centre mapped back through the rotation about the anchor (D15:
    bilinear, so a rotation softens by up to half a pixel). A mirrored layer is reflected
    about the scaled frame's whole pixels, so its seam may lie up to a pixel off its edge.
    The sampling is torch's, in double precision, a channel at a time: it gives what scipy's
    map_coordinates does (`tests/test_geometry.py`), about 5 times faster."""
    import torch

    height, width, channels = frame.shape
    scaled_w, scaled_h = max(1, math.ceil(width * scale[0])), max(1, math.ceil(height * scale[1]))
    scaled, cover = _straight(frame, (scaled_w, scaled_h), position=(0, 0), anchor=(0, 0), scale=scale, mirror=mirror)
    layers = np.concatenate([scaled, cover], axis=2)
    comp_w, comp_h = comp
    turn = math.radians(rotation)
    cos, sin = math.cos(turn), math.sin(turn)
    dx = np.arange(comp_w) + 0.5 - position[0] * comp_w
    dy = (np.arange(comp_h) + 0.5 - position[1] * comp_h)[:, None]
    # back through the rotation: clockwise on screen (y down) forward, so R(-turn) here
    local_x = cos * dx + sin * dy + anchor[0] * width * scale[0]
    local_y = -sin * dx + cos * dy + anchor[1] * height * scale[1]
    # from -1 at the scaled frame's first edge to 1 at its last
    places = torch.from_numpy(np.stack([local_x * (2 / scaled_w) - 1, local_y * (2 / scaled_h) - 1], axis=-1)[None])
    out = np.empty((comp_h, comp_w, channels + 1), np.float32)
    # `zeros` interpolates towards 0 beyond the last pixel centre, so the layer's edge falls on its
    # pixel boundary and a turn keeps its area of coverage
    for channel in range(channels + 1):
        plane = torch.from_numpy(layers[..., channel].astype(np.float64)[None, None])
        out[..., channel] = torch.nn.functional.grid_sample(
            plane, places, mode="bilinear", padding_mode="reflection" if mirror else "zeros", align_corners=False)[0, 0].numpy()
    return np.ascontiguousarray(out[..., :channels]), np.ascontiguousarray(out[..., channels:])


def matte_edge(matte: np.ndarray, grow: float, feather: float) -> np.ndarray:
    """A matte (HxW, 0 to 1) with its edge moved out by `grow` of its height (in, when
    negative), by distance from where it is at least a half, and blurred by a Gaussian of
    sigma `feather` of its height. The k-th pixel out from the edge covers the distances
    k - 1 to k from it, so an edge moved out by r covers r - (k - 1) of it."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter

    height = matte.shape[0]
    if grow:
        inside = matte >= 0.5
        reach = abs(grow) * height
        if grow > 0:
            grown = np.clip(reach + 1 - distance_transform_edt(~inside), 0, 1) if inside.any() else np.zeros_like(matte)
            matte = np.maximum(matte, grown)
        elif not inside.all():  # one that fills the frame has no edge to come in from
            matte = np.minimum(matte, np.clip(distance_transform_edt(inside) - reach, 0, 1))
    return gaussian_filter(matte, feather * height) if feather else matte


def mask_alpha(masks: list, size: tuple[int, int], mattes: dict[str, np.ndarray] | None = None) -> np.ndarray:
    """A layer's masks as its own alpha (HxWx1) at `size` (width, height), in order: each
    shape (`rectangle`, `ellipse`) at its centre and size in fractions of the layer's frame
    as shown, its edge ramped linearly over `feather` (a fraction of the layer's height,
    centred on the edge; at least one pixel, so an edge is never aliased), inverted if
    asked, and combined with what came before: `add` (a + b - ab), `subtract` (a (1 - b)),
    `intersect` (a b), starting from nothing (D15: the ramp's shape and the modes'
    formulas follow After Effects' names, not a measurement of it). A matte (`person`,
    `subject`) is taken from `mattes`, found in the layer's picture (`mattes.py`)."""
    width, height = size
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
    xs, ys = xs + 0.5, ys + 0.5
    total = np.zeros((height, width))
    for mask in masks:
        if mask.shape in ("person", "subject"):
            assert mattes is not None and mask.shape in mattes, f"a {mask.shape} matte needs the layer's picture"
            alpha = matte_edge(mattes[mask.shape], mask.grow, mask.feather)
            assert alpha.shape == (height, width), f"a matte of {alpha.shape} for a frame of {(height, width)}"
        else:
            cx, cy = mask.centre[0] * width, mask.centre[1] * height
            rx, ry = mask.size[0] * width / 2, mask.size[1] * height / 2
            dx, dy = xs - cx, ys - cy
            if mask.shape == "rectangle":
                qx, qy = np.abs(dx) - rx, np.abs(dy) - ry
                distance = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0)
            else:
                k = np.sqrt((dx / rx) ** 2 + (dy / ry) ** 2)
                gradient = np.sqrt((dx / rx ** 2) ** 2 + (dy / ry ** 2) ** 2)
                with np.errstate(invalid="ignore", divide="ignore"):
                    distance = np.where(k > 0, (k - 1) * k / np.maximum(gradient, 1e-12), -min(rx, ry))
            feather = max(mask.feather * height, 1.0)
            alpha = np.clip(0.5 - distance / feather, 0, 1)
        if mask.invert:
            alpha = 1 - alpha
        if mask.mode == "add":
            total = total + alpha - total * alpha
        elif mask.mode == "subtract":
            total = total * (1 - alpha)
        else:
            total = total * alpha
    return total[..., None].astype(np.float32)
