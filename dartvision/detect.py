"""Throw detection: notice a dart landing, find its tip in each camera,
map the tips onto the board and combine them into one position.

v0.1 is deliberately "classic" computer vision (frame differencing + line
fitting). It is simple to understand and tune; a trained tip detector can
replace `find_dart_tip` later without touching anything else.
"""
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import board

SMALL_W = 320  # motion is checked on a downscaled copy for speed
# the cameras are worked on side by side (OpenCV and numpy let go of Python's lock while they work)
_POOL = ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1)), thread_name_prefix="detect")


def prep(frame):
    """Lightly blurred colour frame (colour helps: a silver barrel on a cream
    segment is nearly invisible in grey but not in colour)."""
    return cv2.GaussianBlur(frame, (5, 5), 0)


def small(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    h, w = g.shape[:2]
    return cv2.resize(g, (SMALL_W, int(h * SMALL_W / w)), interpolation=cv2.INTER_AREA)


def small_raw(frame):
    """The motion check's picture, straight from a camera frame: shrink first, then blur.
    Much cheaper than blurring the full frame (which the motion check doesn't need), so a
    Raspberry Pi keeps up with every frame from every camera."""
    return cv2.GaussianBlur(small(frame), (3, 3), 0)


def colour_diff(a, b):
    d = cv2.absdiff(a, b)
    if d.ndim != 3:
        return d
    # per-pixel max over the colour channels (cv2 is many times faster than numpy's max(axis=2))
    c = cv2.split(d)
    return cv2.max(cv2.max(c[0], c[1]), c[2])


def change_fraction(a, b, thr):
    return float((cv2.absdiff(a, b) > thr).mean())


def change_mask(before, after, thr, roi=None):
    d = colour_diff(before, after)
    _, m = cv2.threshold(d, thr, 255, cv2.THRESH_BINARY)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    if roi is not None:
        m = cv2.bitwise_and(m, roi)
    return m


def _fit_axis(pts, up):
    if len(pts) > 2500:                  # a robust fit is slow on many points; an even sample is as good
        pts = pts[::int(math.ceil(len(pts) / 2500))]
    vx, vy, x0, y0 = cv2.fitLine(pts, cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    d = np.array([vx, vy], np.float64)
    if np.dot(d, np.array(up)) > 0:      # make d point towards the board surface
        d = -d
    return d, np.array([x0, y0], np.float64)


def _sightline(tip, H_inv, step=30.0):
    """The camera's line of sight through the tip, drawn on the board plane.

    The cameras look across the board at a very low angle, so a tip's height in the
    picture says little about how far away it is (1 px can be 10+ mm), but its left-right
    position is very precise. The image column below the tip is the board surface between
    the tip and the camera, so mapping it gives the line the dart must lie on. Lines from
    two or more cameras cross at the dart."""
    a = board.image_to_board([tip, (tip[0], tip[1] + step)], H_inv)
    u = a[1] - a[0]
    nu = float(np.linalg.norm(u))
    if not np.all(np.isfinite(a)) or nu < 1e-6:
        return None
    return a[0].tolist(), (u / nu).tolist()


def _on_number_ring(pts, H_inv):
    """True if everything that changed lies flat outside the double, where the wire number ring is.
    A dart that hits it can shift the numbers. A dart stands up from the board, so in the picture
    it reaches well past that strip."""
    h = np.asarray(H_inv, np.float64)
    w = h[2, 0] * pts[:, 0] + h[2, 1] * pts[:, 1] + h[2, 2]
    x = h[0, 0] * pts[:, 0] + h[0, 1] * pts[:, 1] + h[0, 2]
    y = h[1, 0] * pts[:, 0] + h[1, 1] * pts[:, 1] + h[1, 2]
    r = np.hypot(x, y) / np.maximum(np.abs(w), 1e-12)
    return float(((r > board.R_DOUBLE_OUT) & (r < board.R_BOARD + 15)).mean()) > 0.95


def find_dart_tip(before, after, H_inv, board_roi, det, up=(0.0, -1.0), on_board=None):
    # numpy on macOS (Accelerate) prints harmless "invalid value in matmul" warnings here
    with np.errstate(all="ignore"):
        r = _find_dart_tip(before, after, H_inv, board_roi, det, up, on_board)
    if r.get("ok") and not np.all(np.isfinite(r["tip_mm"])):
        return {"ok": False, "reason": "bad fit"}
    if r.get("line_mm") and not np.all(np.isfinite(r["line_mm"])):
        r.pop("line_mm")
    return r


def tip_zone(shape, H):
    """Where a dart's tip may be in the picture: on the board, plus a few px above its far edge."""
    m = board.board_mask(shape, H, board.R_DOUBLE_OUT + 25)
    return cv2.dilate(m, np.ones((31, 3), np.uint8))


def _find_dart_tip(before, after, H_inv, board_roi, det, up=(0.0, -1.0), on_board=None):
    """Find a newly arrived dart in one camera.

    Returns the tip (image + board mm) and the camera's sight line through it on the
    board plane (see _sightline). before/after: prep()'d frames. H_inv: image->board
    homography. up: image direction pointing away from the board (towards the flights).
    Something long that isn't clearly a dart on the board comes back as not ok but with its
    line_mm: enough for fuse_misses() when other cameras point to the same place.
    """
    thr = det["diff_threshold"]
    m = change_mask(before, after, thr, board_roi)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    if n <= 1:
        return {"ok": False, "reason": "no change"}
    idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))     # biggest blob = (part of) the dart
    area = int(stats[idx, cv2.CC_STAT_AREA])
    if area < det["min_dart_px"]:
        return {"ok": False, "reason": f"blob too small ({area}px)", "area": area}
    if area > det["max_dart_px"]:
        return {"ok": False, "reason": f"blob too big ({area}px)", "area": area}
    ys, xs = np.nonzero(labels == idx)
    pts = np.stack([xs, ys], 1).astype(np.float32)
    d, c = _fit_axis(pts, up)
    # a dart often shows as several pieces (dark flight, bright barrel, a gap where the
    # barrel matches the board behind it): add the pieces that line up with it, refit, repeat
    keep = {idx}
    for _ in range(3):
        nrm = np.array([-d[1], d[0]])
        for j in range(1, n):
            if j in keep or stats[j, cv2.CC_STAT_AREA] < 15:
                continue
            yj, xj = np.nonzero(labels == j)
            pj = np.stack([xj, yj], 1).astype(np.float32)
            if np.median(np.abs((pj - c) @ nrm)) < 12:
                keep.add(j)
        ys, xs = np.nonzero(np.isin(labels, list(keep)))
        pts = np.stack([xs, ys], 1).astype(np.float32)
        d, c = _fit_axis(pts, up)
    area = len(pts)
    if _on_number_ring(pts, H_inv):
        return {"ok": False, "reason": "the number ring moved", "area": area}
    nrm = np.array([-d[1], d[0]])
    proj = (pts - c) @ d
    lower = pts[proj > np.percentile(proj, 40)]               # barrel half: flights are wide
    if len(lower) > 30:
        d, c = _fit_axis(lower, up)
        nrm = np.array([-d[1], d[0]])
    proj = (pts - c) @ d
    perp = np.abs((pts - c) @ nrm)
    near = perp < max(2.5, np.percentile(perp, 50))
    end_pt = c + d * proj[near].max()
    # walk on along the axis with a lower threshold: the last few mm near the
    # board are often low-contrast (silver barrel on a cream segment)
    diff = colour_diff(before, after).astype(np.float32)
    h, w = diff.shape
    low, gap, tip = thr * 0.45, 0, end_pt
    for s in range(1, 120):
        q = end_pt + d * s
        vals = [diff[int(round(y)), int(round(x))] for x, y in (q + nrm * o for o in (-2, -1, 0, 1, 2))
                if 0 <= int(round(x)) < w and 0 <= int(round(y)) < h]
        if vals and max(vals) > low:
            tip, gap = q, 0
        else:
            gap += 1
            if gap > 10:                   # bridge short low-contrast stretches (barrel on cream)
                break
    length = float(proj.max() - proj.min())
    elong = length / max(1.0, math.sqrt(area))
    # a dart is long and thin and its tip is on the board, not up in the room behind it
    if on_board is None or on_board.shape[:2] != diff.shape[:2]:
        on_board = tip_zone(diff.shape[:2], np.linalg.inv(H_inv))
    ti = (int(round(tip[1])), int(round(tip[0])))
    unsure = {"ok": False, "tip_px": tip.tolist(), "area": area}
    if length >= 40 and elong >= 1.5 and -60 <= tip[0] < w + 60:
        unsure["line_mm"] = _sightline(tip, H_inv)
    if not (0 <= ti[0] < h and 0 <= ti[1] < w) or not on_board[ti]:
        return {**unsure, "reason": "tip not on the board"}
    if length < 40 or elong < 2.0:
        return {**unsure, "reason": f"not dart-shaped (len {length:.0f}px)"}
    tip_mm = board.image_to_board([tip], H_inv)[0]
    return {"ok": True, "tip_px": tip.tolist(), "tip_mm": tip_mm.tolist(), "line_mm": _sightline(tip, H_inv),
            "area": area, "elongation": elong, "axis": d.tolist()}


def fuse(points, tol_mm=12.0):
    """Combine per-camera board positions: largest group agreeing within tol_mm,
    median of that group. Returns (x, y, cameras_used) or None."""
    pts = [np.asarray(p, float) for p in points if p is not None]
    if not pts:
        return None
    best = []
    for p in pts:
        grp = [q for q in pts if np.linalg.norm(q - p) <= tol_mm]
        if len(grp) > len(best):
            best = grp
    c = np.median(np.array(best), axis=0)
    return float(c[0]), float(c[1]), len(best)


def _intersect(l1, l2):
    (p1, u1), (p2, u2) = l1, l2
    A = np.array([[u1[0], -u2[0]], [u1[1], -u2[1]]])
    if abs(np.linalg.det(A)) < 0.34:          # lines within ~20 deg of parallel
        return None
    t = np.linalg.solve(A, np.asarray(p2) - np.asarray(p1))
    return np.asarray(p1) + t[0] * np.asarray(u1)


def _ls_point(lines):
    """Point minimising squared distance to all lines."""
    A, b = np.zeros((2, 2)), np.zeros(2)
    for p, u in lines:
        u = np.asarray(u); n = np.array([-u[1], u[0]])
        A += np.outer(n, n); b += np.outer(n, n) @ np.asarray(p)
    if abs(np.linalg.det(A)) < 0.1:
        return None
    return np.linalg.solve(A, b)


def fuse_darts(results, tol_mm=12.0, line_tol_mm=6.0):
    """Combine per-camera results by crossing their sight lines.

    Every pair of cameras whose lines cross at a decent angle gives a candidate; the one
    that the most cameras agree with (within line_tol_mm) wins and is refined with all of
    them. With only one usable camera the tip position is used (much less accurate).
    Returns (x, y, cameras_used, method) or None."""
    good = [r for r in results if r.get("ok")]
    lines = [tuple(map(np.asarray, r["line_mm"])) for r in good if r.get("line_mm")]
    best = None
    for i in range(len(lines)):
        for j in range(i + 1, len(lines)):
            x = _intersect(lines[i], lines[j])
            if x is None or np.hypot(*x) > board.R_BOARD + 40:
                continue
            inl = [l for l in lines if abs(np.dot(x - l[0], [-l[1][1], l[1][0]])) < line_tol_mm]
            score = (len(inl), -sum(abs(np.dot(x - l[0], [-l[1][1], l[1][0]])) for l in inl))
            if best is None or score > best[0]:
                best = (score, x, inl)
    if best is not None:
        _, x, inl = best
        c = _ls_point(inl) if len(inl) >= 2 else None
        if c is None:
            c = x
        return float(c[0]), float(c[1]), len(inl), "lines"
    tips = [r["tip_mm"] for r in good]
    t = fuse(tips, tol_mm * 3)
    if t:
        return t[0], t[1], t[2], "tips"
    return None


def _off_line(x, line):
    return abs(float(np.dot(np.asarray(x) - line[0], [-line[1][1], line[1][0]])))


def fuse_misses(per_cam, found=None, line_tol_mm=6.0):
    """A dart outside the double, from every camera's line, including the ones that weren't sure
    (out there the tip can be off the edge of a picture, or only part of the dart is in view).

    Only trusted when at least 3 cameras point to the same place, that's more than agree on what
    fuse_darts() found, and it's clearly outside the double: it can only ever turn a reading into
    a miss. Returns (x, y, cameras_used, names) or None."""
    lines = {n: tuple(map(np.asarray, r["line_mm"])) for n, r in per_cam.items() if r.get("line_mm")}
    need = max(3, (found[2] if found and found[3] == "lines" else 0) + 1)
    best = None
    names = list(lines)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            x = _intersect(lines[names[i]], lines[names[j]])
            if x is None:
                continue
            agree = [n for n in names if _off_line(x, lines[n]) < line_tol_mm]
            score = (len(agree), -sum(_off_line(x, lines[n]) for n in agree))
            if len(agree) >= need and (best is None or score > best[0]):
                best = (score, agree)
    if best is None:
        return None
    c = _ls_point([lines[n] for n in best[1]])
    if c is None or not board.R_DOUBLE_OUT + 5 < np.hypot(*c) < board.R_BOARD + 40:
        return None
    return float(c[0]), float(c[1]), len(best[1]), best[1]


class ThrowTracker:
    """Multi-camera state machine.

    IDLE   -> something moves in any camera -> MOVING
    MOVING -> everything quiet for `settle_frames` -> decide:
        no lasting change            -> ignore (dart bounced out / shadow)
        image back to the empty board -> TAKEOUT (darts pulled, turn over)
        small new blob                -> DART (find tips, fuse, score)
        large change                  -> UNKNOWN (re-baseline, ask user)
    """

    def __init__(self, calibs, det, frame_shapes):
        self.det = det
        self.calibs = calibs
        self.roi = {}
        for name, cal in calibs.items():
            shape = frame_shapes[name]
            m = board.board_mask(shape, cal["H"], board.R_DOUBLE_OUT + 10)
            # extend upwards in the image: the dart body sticks out towards the camera
            # grow the region UPWARDS in the image (towards smaller y) by 150 px
            k = np.zeros((301, 1), np.uint8); k[150:] = 1
            self.roi[name] = cv2.dilate(m, k, anchor=(0, 150))
        self.zone = {n: tip_zone(frame_shapes[n][:2], cal["H"]) for n, cal in calibs.items()}
        self.box = {}                 # the part of each picture that can matter (around the board)
        for n, roi in self.roi.items():
            ys, xs = np.nonzero(roi)
            if len(ys):
                self.box[n] = (max(0, ys.min() - 8), ys.max() + 9, max(0, xs.min() - 8), xs.max() + 9)
        self.state = "IDLE"
        self.quiet = 0
        self.prev_small = {}
        self.reference = {}   # board as it was after the last settled event
        self.empty = {}       # board with no darts (start of turn)
        self.darts_on_board = 0
        self.dart_masks = []  # per dart on the board: {camera: pixel indexes where it changed the picture}
        self._de = {}
        self.moved_at = self.quiet_at = 0.0
        self.last_timing = {}

    def reset(self, frames):
        g = {n: prep(f) for n, f in frames.items()}
        self.reference = dict(g)
        self.empty = dict(g)
        self.ref_raw = {n: f.copy() for n, f in frames.items()}
        self.prev_small = {n: small_raw(f) for n, f in frames.items()}
        self.state, self.quiet, self.darts_on_board = "IDLE", 0, 0
        self.dart_masks = []

    def update(self, frames):
        """Feed one frame per camera (only new frames: a repeated frame would count as 'quiet').
        Returns an event dict or None. Each event has a "timing" dict (seconds): moving (first
        motion to the last motion), settle (the quiet wait after it), detect (finding the dart)."""
        if not self.reference:
            self.reset(frames)
            return None
        sm = {n: small_raw(f) for n, f in frames.items()}
        motion = max(change_fraction(self.prev_small[n], sm[n], self.det["diff_threshold"])
                     for n in sm if n in self.prev_small)
        self.prev_small = sm
        now = time.monotonic()
        if self.state == "IDLE":
            if motion > self.det["motion_on"]:
                self.state, self.quiet = "MOVING", 0
                self.moved_at = self.quiet_at = now
            return None
        # MOVING
        if motion < self.det["motion_off"]:
            self.quiet += 1
        else:
            self.quiet, self.quiet_at = 0, now
        if self.quiet < self.det["settle_frames"]:
            return None
        self.state = "IDLE"
        before_raw = self.ref_raw
        g = {n: prep(f) for n, f in frames.items()}    # full-size work only once it has settled
        ev = self._decide(g, frames)
        if ev["type"] != "NOTHING":
            self.ref_raw = {n: f.copy() for n, f in frames.items()}
        ev["before_raw"] = before_raw
        ev["timing"] = self.last_timing = {
            "moving": round(self.quiet_at - self.moved_at, 3), "settle": round(now - self.quiet_at, 3),
            "detect": round(time.monotonic() - now, 3), "cams": ev.pop("_cam_s", {})}
        return ev

    def _spot_empty(self, masks, g):
        """How much of one dart's spot looks like the empty board again (0..1, median over cameras)."""
        thr = self.det["diff_threshold"]
        v = []
        for n, idx in masks.items():
            if n not in g or n not in self.empty or len(idx) < 20:
                continue
            if n not in self._de:                    # worked out once per decision
                self._de[n] = colour_diff(self.empty[n], g[n]).ravel()
            v.append(float((self._de[n][idx] <= thr).mean()))
        return float(np.median(v)) if v else None

    def _darts_gone(self, g):
        """True if every dart we saw land has gone from where it was (the board looks empty
        there again). Unlike comparing the whole picture with the empty board, this still works
        when pulling the darts out nudged the board or a camera a pixel, or the light changed."""
        if not self.dart_masks:
            return False
        for masks in self.dart_masks:
            e = self._spot_empty(masks, g)
            if e is None or e < 0.7:
                return False
        return True

    def _masks(self, g):
        """Change masks for every camera, against the last settled picture and the empty board.
        Worked out once (in parallel, on the board's part of the picture only) and reused."""
        thr = self.det["diff_threshold"]

        def one(n):
            box = self.box.get(n)
            ref, emp, now, roi = self.reference[n], self.empty[n], g[n], self.roi.get(n)
            if box is None:
                return n, change_mask(ref, now, thr, roi) > 0, change_mask(emp, now, thr, roi) > 0
            y0, y1, x0, x1 = box
            full_r = np.zeros(now.shape[:2], bool)
            full_e = np.zeros(now.shape[:2], bool)
            r = roi[y0:y1, x0:x1]
            full_r[y0:y1, x0:x1] = change_mask(ref[y0:y1, x0:x1], now[y0:y1, x0:x1], thr, r) > 0
            full_e[y0:y1, x0:x1] = change_mask(emp[y0:y1, x0:x1], now[y0:y1, x0:x1], thr, r) > 0
            return n, full_r, full_e
        out = list(_POOL.map(one, list(g)))
        return {n: r for n, r, _ in out}, {n: e for n, _, e in out}

    def _locate(self, g):
        """Find the new dart in every camera and combine them.
        Returns ({camera: reading}, (x, y, cameras_used, method) or None, {camera: seconds})."""
        def find(n):
            t0 = time.monotonic()
            r = find_dart_tip(self.reference[n], g[n], self.calibs[n]["H_inv"], self.roi[n], self.det,
                              on_board=self.zone.get(n))
            return n, r, round(time.monotonic() - t0, 3)
        found = list(_POOL.map(find, [n for n in g if n in self.calibs]))   # the cameras side by side
        per_cam = {n: r for n, r, _ in found}
        cam_s = {n: s for n, _, s in found}
        f = fuse_darts([r for r in per_cam.values() if r.get("ok")], self.det["fuse_tolerance_mm"])
        miss = fuse_misses(per_cam, f)
        if miss:
            for n, r in per_cam.items():
                was, r["ok"] = r["ok"], n in miss[3]     # the cameras this reading came from
                if r["ok"]:
                    r.pop("reason", None)
                    r.setdefault("tip_mm", list(miss[:2]))
                elif was:
                    r["reason"] = "the other cameras agree on somewhere else"
            f = (*miss[:3], "lines")
        return per_cam, f, cam_s

    def look_again(self, before, after):
        """Score a saved throw exactly as a live one: the same steps, from the pictures taken just
        before and after it landed. Returns the event update() would give."""
        self.reset(before)
        return self._decide({n: prep(f) for n, f in after.items()}, after)

    def _decide(self, g, raw=None):
        self._de = {}
        m_ref, m_emp = self._masks(g)
        vs_ref = {n: int(m.sum()) for n, m in m_ref.items()}
        vs_empty = {n: int(m.sum()) for n, m in m_emp.items()}
        changed = [n for n in g if vs_ref[n] >= self.det["min_dart_px"]]
        if not changed:
            return {"type": "NOTHING"}
        if self.darts_on_board and (all(vs_empty[n] < self.det["min_dart_px"] for n in g)
                                    or self._darts_gone(g)):
            self.reference = dict(g); self.empty = dict(g); self.darts_on_board = 0
            self.dart_masks = []
            return {"type": "TAKEOUT"}
        # a dart being pulled out also leaves a dart-shaped change - but there the picture goes
        # back to how the empty board looked. A new dart differs from the empty board too.
        if self.darts_on_board:
            ratios = [(m_ref[n] & m_emp[n]).sum() / max(1, vs_ref[n]) for n in changed]
            if ratios and float(np.median(ratios)) < 0.35:
                self._forget_one_dart(g)
                self.reference = dict(g)
                self.darts_on_board = max(0, self.darts_on_board - 1)
                return {"type": "REMOVED"}
        per_cam, f, cam_s = self._locate(g)
        masks = {n: np.flatnonzero(m_ref[n]) for n in changed}    # where this dart changed the picture
        self.reference = dict(g)
        good = [r for r in per_cam.values() if r.get("ok")]
        if not good:
            big = any(r.get("reason", "").startswith("blob too big") for r in per_cam.values())
            if big and all(vs_empty[n] < 3 * self.det["min_dart_px"] for n in g):
                self.empty = dict(g); self.darts_on_board = 0
                return {"type": "TAKEOUT", "cams": per_cam}
            if big and self.darts_on_board:
                return {"type": "NOTHING", "cams": per_cam}     # a hand pulling darts out
            if not big:
                # something moved (someone walking past, a hand near the board) but nothing
                # dart-shaped arrived on the board: ignore it
                return {"type": "NOTHING", "cams": per_cam}
            return {"type": "UNKNOWN", "cams": per_cam}
        # a dart-shaped thing landed: remember where, so pulling it out is noticed
        self.darts_on_board += 1
        self.dart_masks.append(masks)
        if f is None or f[2] < 2:
            # one camera alone can't place a dart reliably (it only knows the direction)
            return {"type": "UNKNOWN", "cams": per_cam, "_cam_s": cam_s}
        label, pts = board.score_at(f[0], f[1])
        return {"type": "DART", "pos_mm": f[:2], "cams_used": f[2], "method": f[3], "label": label, "points": pts,
                "cams": per_cam, "_cam_s": cam_s}

    def _forget_one_dart(self, g):
        """One dart was pulled out: drop the one whose spot looks most like the empty board."""
        if self.dart_masks:
            self.dart_masks.pop(max(range(len(self.dart_masks)),
                                    key=lambda i: self._spot_empty(self.dart_masks[i], g) or 0.0))
