"""How far out is each camera's calibration?

A camera's calibration says where each spot on the board should be in its picture. Here the
coloured double and treble beds are looked for in the picture itself, and mapped onto the board
with that calibration. With a perfect calibration they land exactly on the real ones, so the
gap between the two is how far out the camera is, in mm on the board.

Only the part of the board a camera sees well is measured: the cameras look across the board at
a very low angle, so on the far side one pixel covers a centimetre or more.
"""
import math

import cv2
import numpy as np

from . import board

BEDS = ((board.R_DOUBLE_IN, board.R_DOUBLE_OUT), (board.R_TRIPLE_IN, board.R_TRIPLE_OUT))
INNER = (55, 80, 125, 145)      # mm from the bull: where the wires between the plain beds are looked for
REACH = 14.0            # mm: how far from its proper place a bed is looked for
DR, DA = 0.5, 0.25      # mm / degrees between samples
MAX_MM_PER_PX = 4.0     # skip parts of the board seen more coarsely than this
MIN_CONTRAST = 4.0      # red/green difference (0-255 scale) needed to trust a measurement


def _sample(ch, H, r, a):
    """Values of a one-channel picture at board polar positions (grids of mm, degrees)."""
    t = np.radians(a)
    p = board.board_to_image(np.stack([(r * np.cos(t)).ravel(), (r * np.sin(t)).ravel()], 1), H)
    m = p.astype(np.float32).reshape(r.shape + (2,))
    return cv2.remap(ch, m[..., 0], m[..., 1], cv2.INTER_LINEAR, borderValue=float("nan"))


def _mm_per_px(H, x, y):
    """The coarsest direction at a board point: mm covered by one pixel."""
    p = board.board_to_image([(x, y), (x + 1, y), (x, y + 1)], H)
    J = np.stack([p[1] - p[0], p[2] - p[0]], 1)
    s = np.linalg.svd(J, compute_uv=False)
    return 1 / s[-1] if s[-1] > 1e-9 else float("inf")


def _bed_offset(red, green, H, sector, lo, hi):
    """How far outwards (mm) one sector's coloured bed is from where it should be, or None."""
    centre = 90 - 18 * sector
    r = np.arange(lo - REACH, hi + REACH + DR / 2, DR)
    a = np.arange(centre - 5, centre + 5.1, 1.0)
    v = _sample(red if sector % 2 == 0 else green, H, *np.meshgrid(r, a, indexing="ij"))
    seen = np.isnan(v).mean(axis=1) < 0.4        # the picture's edge can cut off the outside of the board
    prof = np.array([np.nanmedian(row) if ok else 0.0 for row, ok in zip(v, seen)])
    n = int(round((hi - lo) / DR))
    k = n // 2
    best, at = MIN_CONTRAST, None
    for i in range(k, len(r) - n):
        if not seen[i - k:i + n].all():
            continue
        out = slice(i + n, i + n + k)
        edges = [prof[i - k:i].mean()] + ([prof[out].mean()] if seen[out].all() and i + n + k <= len(r) else [])
        s = prof[i:i + n].mean() - max(edges)    # coloured in a bed-wide window, plain either side of it
        if s > best:
            best, at = s, i
    if at is None or at == k:
        return None
    return float(r[at] - lo)


def _wire_offset(ch, H, wire, radius, contrast=2 * MIN_CONTRAST):
    """How far round (mm, anticlockwise +) the change from one bed to the next at a sector wire is,
    or None. ch is higher on sectors 20, 18, 13 ... than on the ones between.
    wire i is the clockwise edge of sector i."""
    at = 90 - 18 * wire - 9
    side = 3.0                                   # degrees of bed compared on each side of the wire
    span = min(5.0, math.degrees(REACH / radius))
    a = np.arange(at - span - side, at + span + side + DA / 2, DA)
    r = np.arange(radius - 2, radius + 2.1, 1.0)
    v = _sample(ch, H, *np.meshgrid(r, a, indexing="ij"))
    if np.isnan(v).mean() > 0.05:
        return None
    prof = np.nanmedian(v, axis=0) if not np.isnan(v).all(axis=0).any() else np.nan_to_num(np.median(v, axis=0))
    if wire % 2:
        prof = -prof                             # so red (+) is always on the anticlockwise side
    n = int(round(side / DA))
    step = np.array([prof[i + 1:i + n + 1].mean() - prof[i - n:i].mean() for i in range(n, len(a) - n)])
    k = int(np.argmax(step))
    if step[k] < contrast or k in (0, len(step) - 1):
        return None
    top = step > 0.9 * step[k]                   # the middle of the peak: finer than one sample
    x = float((step[top] * a[n:len(a) - n][top]).sum() / step[top].sum())
    return math.radians(x - at) * radius


def _spot(H, H_inv, name, wire, radius, out, rnd):
    """One measured place: its board position, how far off it is, and the sideways part of that."""
    t = math.radians(90 - 18 * wire - 9)
    x, y = radius * math.cos(t), radius * math.sin(t)
    d = np.array([out * math.cos(t) - rnd * math.sin(t), out * math.sin(t) + rnd * math.cos(t)])
    px = board.board_to_image([(x, y)], H)[0]
    q = board.image_to_board([px, (px[0], px[1] + 5)], H_inv)
    u = (q[1] - q[0]) / np.linalg.norm(q[1] - q[0])
    return {"bed": name, "wire": wire, "at": [round(x, 1), round(y, 1)],
            "dx": round(float(d[0]), 2), "dy": round(float(d[1]), 2),
            "side": round(float(abs(d @ np.array([-u[1], u[0]]))), 2)}


def measure(img, H):
    """Compare one camera's picture (no darts in the board) with its calibration.

    Returns {"points": [{bed, wire, at, dx, dy, side}], "typical": mm, "worst": mm, "worst_at": sectors}
    bed is double or treble (where a wire crosses that bed) or wire (a wire further in: only how far
    round it is can be told). side is the sideways part of the error as that camera sees it. That's
    what moves a dart's score: each camera is only used for the direction a dart is in (see
    detect._sightline)."""
    light, a, b = (c.astype(np.float32) - 128 for c in
                   cv2.split(cv2.cvtColor(cv2.GaussianBlur(img, (3, 3), 0), cv2.COLOR_BGR2LAB)))
    red, green = a + b / 2, -a                   # bright light turns the red beds orange (more yellow in them)
    H_inv = np.linalg.inv(H)

    def clear(r, deg):
        return _mm_per_px(H, r * math.cos(math.radians(deg)), r * math.sin(math.radians(deg))) <= MAX_MM_PER_PX

    pts = []
    for name, (lo, hi) in zip(("double", "treble"), BEDS):
        mid = (lo + hi) / 2
        outs = {i: _bed_offset(red, green, H, i, lo, hi) for i in range(20) if clear(mid, 90 - 18 * i)}
        for i in range(20):                      # wire i is between sectors i and i + 1
            near = [outs[j] for j in (i, (i + 1) % 20) if outs.get(j) is not None]
            if not near or not clear(mid, 90 - 18 * i - 9):
                continue
            out = float(np.mean(near))
            rnd = _wire_offset(a, H, i, mid + out)
            if rnd is not None:
                pts.append(_spot(H, H_inv, name, i, mid, out, rnd))
    for r in INNER:                              # black / cream either side of the wires
        for i in range(20):
            if clear(r, 90 - 18 * i - 9):
                rnd = _wire_offset(-light, H, i, r, 4 * MIN_CONTRAST)
                if rnd is not None:
                    pts.append(_spot(H, H_inv, "wire", i, r, 0.0, rnd))
    if sum(p["bed"] != "wire" for p in pts) < 4:
        return {"points": pts, "typical": None, "worst": None, "worst_at": None}
    side = [p["side"] for p in pts]
    w = pts[int(np.argmax(side))]
    return {"points": pts, "typical": round(float(np.median(side)), 1), "worst": w["side"],
            "worst_at": [board.SECTORS[w["wire"]], board.SECTORS[(w["wire"] + 1) % 20]]}


def line_up(img, H, rounds=6):
    """Work out a better calibration from what measure() finds in the picture. Returns
    (H, measure()) or None if it can't be improved. Nothing is saved: the page shows it first.

    The change is worked out in the picture, starting from none: sliding, turning and growing (what
    a knocked camera does) are free, bending is held back unless the picture really shows it."""
    start = best = measure(img, H)
    if start["typical"] is None:
        return None
    best_H = H
    h, w = img.shape[:2]
    N = np.array([[2 / w, 0, -1], [0, 2 / w, -h / w], [0, 0, 1.0]])      # pixels -> about -1..1
    N_inv = np.linalg.inv(N)

    def score(m):
        return float(np.mean([p["side"] for p in m["points"]]))

    for _ in range(rounds):
        rows, rhs = [], []
        for p in best["points"]:
            at, d = np.array(p["at"]), np.array([p["dx"], p["dy"]])
            (x, y), (u, v), (ox, oy) = board.board_to_image([at, at + d, at * 1.02], N @ best_H)
            A = np.array([[x, y, 1, 0, 0, 0, -x * x, -x * y], [0, 0, 0, x, y, 1, -x * y, -y * y]])
            e = np.array([u - x, v - y])
            if p["bed"] == "wire":               # only the gap across the wire is known
                n = np.array([-(oy - y), ox - x]) / math.hypot(ox - x, oy - y)
                A, e = (n @ A)[None], np.array([n @ e])
            rows.append(A)
            rhs.append(e)
        hold = np.diag([.02, .02, .001, .02, .02, .001, .3, .3])
        c = np.linalg.lstsq(np.vstack(rows + [hold]), np.concatenate(rhs + [np.zeros(8)]), rcond=None)[0]
        K = np.eye(3) + np.array([[c[0], c[1], c[2]], [c[3], c[4], c[5]], [c[6], c[7], 0]])
        new = N_inv @ K @ N @ best_H
        m = measure(img, new)
        if m["typical"] is None or len(m["points"]) < 0.8 * len(best["points"]) or score(m) >= score(best):
            break
        best, best_H = m, new
    return (best_H / best_H[2, 2], best) if score(best) < 0.95 * score(start) else None


# ---------------------------------------------------------------- the board from above
TOP_R = 215.0           # mm from the bull to the edge of the from-above picture
SMEARED = 6.0           # mm per pixel: leave out what a camera sees more coarsely than this


def _coarseness(H, size, step=8):
    """mm per pixel (the coarsest direction) over the from-above picture, as a small map scaled up."""
    n = size // step
    g = (np.arange(n) + 0.5) / n * 2 * TOP_R - TOP_R
    x, y = np.meshgrid(g, -g)
    w = H[2, 0] * x + H[2, 1] * y + H[2, 2]
    u = (H[0, 0] * x + H[0, 1] * y + H[0, 2]) / w
    v = (H[1, 0] * x + H[1, 1] * y + H[1, 2]) / w
    a, b = (H[0, 0] - u * H[2, 0]) / w, (H[0, 1] - u * H[2, 1]) / w      # how the pixel moves per mm
    c, d = (H[1, 0] - v * H[2, 0]) / w, (H[1, 1] - v * H[2, 1]) / w
    q, det = a * a + b * b + c * c + d * d, np.abs(a * d - b * c)
    smallest = np.sqrt(np.maximum((q - np.sqrt(np.maximum(q * q - 4 * det * det, 0))) / 2, 1e-12))
    return cv2.resize((1 / smallest).astype(np.float32), (size, size), interpolation=cv2.INTER_LINEAR)


def from_above(views, size=860):
    """The board from above, made from camera pictures. views: [(picture, H), ...]. Each spot comes
    from the camera that sees it best, so where two cameras meet the wires only join up if both
    calibrations are right."""
    s = size / (2 * TOP_R)
    T = np.array([[s, 0, size / 2], [0, -s, size / 2], [0, 0, 1]], np.float64)
    out = np.zeros((size, size, 3), np.uint8)
    best = np.full((size, size), np.inf, np.float32)
    for img, H in views:
        M = T @ np.linalg.inv(H)
        seen = cv2.warpPerspective(np.full(img.shape[:2], 255, np.uint8), M, (size, size), flags=cv2.INTER_NEAREST)
        c = _coarseness(H, size)
        c[(seen == 0) | (c > SMEARED)] = np.inf
        use = c < best
        out[use] = cv2.warpPerspective(img, M, (size, size))[use]
        best[use] = c[use]
    round_ = np.zeros((size, size), np.uint8)
    cv2.circle(round_, (size // 2, size // 2), size // 2, 255, -1)
    out[round_ == 0] = 0
    return out
