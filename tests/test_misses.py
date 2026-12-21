"""Darts that land outside the double, near the number ring.  python -m pytest tests/test_misses.py"""
import math
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from dartvision import board  # noqa: E402
from dartvision.config import DEFAULT  # noqa: E402
from dartvision.detect import ThrowTracker, find_dart_tip, fuse_darts, fuse_misses, prep  # noqa: E402
from synth import render_view  # noqa: E402

DET = DEFAULT["detection"]
CAMS = {"cam1": 58, "cam2": -32, "cam3": -122, "cam4": 148}


def reading(x, y, cam, ok=True, off=0.0):
    """One camera's reading: its line of sight passes `off` mm to the side of (x, y)."""
    a = math.radians(CAMS[cam])
    u = np.array([253 * math.cos(a) - x, 253 * math.sin(a) - y])
    u /= np.linalg.norm(u)
    p = np.array([x, y]) + off * np.array([-u[1], u[0]])
    return {"ok": ok, "tip_mm": p.tolist(), "line_mm": (p.tolist(), u.tolist())}


def test_three_cameras_outvote_two():
    # the real one: cam2 saw the dart, cam1 and cam3 weren't sure, cam4 marked something else -> S5
    dart = (-83, 195)
    cams = {"cam1": reading(*dart, "cam1", ok=False), "cam2": reading(*dart, "cam2"),
            "cam3": reading(*dart, "cam3", ok=False, off=2), "cam4": reading(-96, 149, "cam4")}
    before = fuse_darts(cams.values())
    assert board.score_at(*before[:2])[0] != "MISS" and before[2] == 2
    x, y, n, names = fuse_misses(cams, before)
    assert math.hypot(x - dart[0], y - dart[1]) < 5 and n == 3 and names == ["cam1", "cam2", "cam3"]


def test_unsure_cameras_never_give_a_score():
    for dart in ((-40, 125), (0, 0), (0, 166), (0, 172)):
        cams = {n: reading(*dart, n, ok=False) for n in CAMS}
        assert fuse_misses(cams) is None


def test_two_cameras_are_not_enough_and_a_good_reading_stands():
    cams = {"cam1": reading(-83, 195, "cam1", ok=False), "cam2": reading(-83, 195, "cam2")}
    assert fuse_misses(cams) is None
    cams = {n: reading(0, 103, n) for n in CAMS}
    assert fuse_misses(cams, fuse_darts(cams.values())) is None


def _tracker(H):
    return ThrowTracker({"c": {"H": H, "H_inv": np.linalg.inv(H)}}, DET, {"c": (720, 1280, 3)})


def test_the_number_ring_moving_is_not_a_dart():
    img, H = render_view(148)
    moved = img.copy()
    for r in (173, 178, 200):                    # a long bright strip lying on the board outside the double
        t = np.radians(np.arange(130, 165))
        p = board.board_to_image(np.stack([r * np.cos(t), r * np.sin(t)], 1), H).astype(np.int32)
        cv2.polylines(moved, [p], False, (255, 255, 255), 6)
    t = _tracker(H)
    r = find_dart_tip(prep(img), prep(moved), np.linalg.inv(H), t.roi["c"], DET, on_board=t.zone["c"])
    assert not r["ok"] and r["reason"] == "the number ring moved" and "line_mm" not in r


def test_darts_in_the_double_bed_are_still_darts():
    for deg in range(0, 360, 15):
        p = (168 * math.cos(math.radians(deg)), 168 * math.sin(math.radians(deg)))
        found = 0
        for n, a in CAMS.items():
            b, H = render_view(a, seed=1)
            af, _ = render_view(a, [p], seed=2)
            t = _tracker(H)
            r = find_dart_tip(prep(b), prep(af), np.linalg.inv(H), t.roi["c"], DET, on_board=t.zone["c"])
            assert r.get("reason") != "the number ring moved", (deg, n)
            found += r["ok"]
        assert found >= 2, deg


def test_misses_all_round_the_board():
    views = {n: render_view(a, seed=1) for n, a in CAMS.items()}
    cal = {n: {"H": H, "H_inv": np.linalg.inv(H)} for n, (_, H) in views.items()}
    t = ThrowTracker(cal, DET, {n: (720, 1280, 3) for n in CAMS})
    empty = {n: v[0] for n, v in views.items()}
    for deg in range(0, 360, 30):
        p = (205 * math.cos(math.radians(deg)), 205 * math.sin(math.radians(deg)))
        t.reset(empty)
        ev = t._decide({n: prep(render_view(a, [p], seed=2)[0]) for n, a in CAMS.items()})
        assert ev["type"] != "DART" or ev["label"] == "MISS", (deg, ev.get("label"))
