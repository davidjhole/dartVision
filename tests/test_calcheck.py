"""Compare cameras: how far out each calibration is.  python -m pytest tests/test_calcheck.py"""
import json
import os
import sys
import urllib.error
import urllib.request

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from dartvision import board, calcheck, web  # noqa: E402
from dartvision.calibrate import WebCalibrator  # noqa: E402
from dartvision.config import load_calibration, save_calibration  # noqa: E402
from dartvision.recorder import Recorder, accuracy, set_label, wires  # noqa: E402
import synth  # noqa: E402


def _moved(H, dx, dy):
    """The calibration you'd have if the board were really (dx, dy) mm from where it says."""
    return H @ np.array([[1, 0, -dx], [0, 1, -dy], [0, 0, 1.0]])


def test_a_good_calibration_measures_as_good():
    for angle in (-122, -32, 58, 148):
        img, H = synth.render_view(angle)
        m = calcheck.measure(img, H)
        assert len(m["points"]) >= 8 and m["typical"] < 0.7, (angle, m["typical"])


def test_a_shifted_calibration_is_measured_in_mm():
    img, H = synth.render_view(-90)              # camera below the 3, so x is sideways for it
    m = calcheck.measure(img, _moved(H, 5, 0))
    assert abs(np.median([p["dx"] for p in m["points"] if p["bed"] != "wire"]) - 5) < 1.0
    assert 2.5 < m["typical"] < 6


def test_nothing_to_measure():
    _, H = synth.render_view(-90)
    m = calcheck.measure(np.full((720, 1280, 3), 90, np.uint8), H)
    assert m["points"] == [] and m["typical"] is None and m["worst"] is None


def test_from_above_puts_the_board_back():
    views = [synth.render_view(a, noise=0) for a in (-122, -32, 58, 148)]
    top = calcheck.from_above(views, size=430)
    s = 430 / (2 * calcheck.TOP_R)
    for i in range(20):                          # the double beds: red on 20, 18 ... green between
        a = np.radians(90 - 18 * i)
        b, g, r = top[int(215 - 166 * np.sin(a) * s), int(215 + 166 * np.cos(a) * s)].astype(int)
        assert (r > g) == (i % 2 == 0), i


class Cam:
    size = (1280, 720)

    def __init__(self, name, img):
        self.name, self.img = name, img

    def read(self):
        return None if self.img is None else self.img.copy()


def test_web_routes(tmp_path):
    calib = str(tmp_path / "calib")
    a, H = synth.render_view(-90)
    pts = board.board_to_image([p for _, p in board.CALIB_POINTS], H)
    for n in ("cam1", "cam3"):
        save_calibration(n, pts, [p for _, p in board.CALIB_POINTS], H, (1280, 720), calib)
    web.set_calibrator(WebCalibrator([Cam("cam1", a), Cam("cam2", a), Cam("cam3", None)], folder=calib))
    assert web.start(port=0, host="127.0.0.1")
    base = f"http://127.0.0.1:{web.server.server_address[1]}"

    def status(path):
        try:
            with urllib.request.urlopen(base + path, timeout=20) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""
    try:
        assert status("/calib/above")[0] == 404          # nothing taken yet
        c1, c2, c3 = json.loads(status("/calib/check")[1])["cameras"]
        assert c1["typical"] < 0.7 and c1["points"]
        assert not c2["calibrated"] and c2["typical"] is None
        assert c3["calibrated"] and not c3["picture"]
        for path, size in (("/calib/above", 860), ("/calib/above?cam=cam1", 1290)):
            code, jpg = status(path)
            assert code == 200 and cv2.imdecode(np.frombuffer(jpg, np.uint8), 1).shape == (size, size, 3)
        assert status("/calib/above?cam=cam2")[0] == 404
    finally:
        web.stop()
        web.set_calibrator(None)


def test_a_wrong_dart_keeps_the_calibration_it_was_thrown_with(tmp_path):
    calib, root = str(tmp_path / "calib"), str(tmp_path / "rec")
    img, H = synth.render_view(-90)
    mm = [p for _, p in board.CALIB_POINTS]
    save_calibration("cam1", board.board_to_image(mm, H), mm, H, (1280, 720), calib)
    rec = Recorder(root, calib_folder=calib, background=False)
    d = rec.save({"cam1": img}, {"cam1": img}, {"type": "DART", "label": "S5", "pos_mm": (1.0, 2.0),
                 "cams": {"cam1": {"ok": True, "tip_px": [1.0, 2.0], "line_mm": [[0.0, 1.0], [1.0, 0.0]]}}})
    set_label(d, "MISS", "corrected")
    save_calibration("cam1", board.board_to_image(mm, H), mm, _moved(H, 30, 0), (1280, 720), calib)    # redone later
    w = accuracy(root)["wrong"][0]
    assert w["lines"] == {"cam1": [[0.0, 1.0], [1.0, 0.0]]} and w["pos"] == [1.0, 2.0]
    bull = np.mean(wires(root, w["id"], "cam1")[0][:-1], axis=0)
    assert np.hypot(*(bull - board.board_to_image([(0, 0)], H)[0])) < 3
    # a dart saved before the calibration was kept with it: the one its session started with
    p = os.path.join(d, "meta.json")
    m = json.load(open(p)); del m["calib"]; json.dump(m, open(p, "w"))
    assert wires(root, w["id"], "cam1") is not None
    assert wires(root, w["id"], "cam9") is None and wires(root, "../x", "cam1") is None


def test_line_up_undoes_a_knock():
    for angle in (-122, 58):
        img, H = synth.render_view(angle)
        knocked = np.array([[1, 0, 24], [0, 1, 3], [0, 0, 1.0]]) @ H
        before = calcheck.measure(img, knocked)
        new, after = calcheck.line_up(img, knocked)
        assert before["typical"] > 1.5 and after["typical"] < 0.7
        for p in ((0, 0), (100, 0), (0, -100)):      # right across the board, not only where it measured
            gap = board.board_to_image([p], new)[0] - board.board_to_image([p], H)[0]
            assert np.hypot(*gap) < 4, (angle, p, gap)
    assert calcheck.line_up(np.full((720, 1280, 3), 90, np.uint8), H) is None


def test_trying_an_adjustment_saves_nothing_until_save(tmp_path):
    calib = str(tmp_path / "calib")
    img, H = synth.render_view(-90)
    mm = [p for _, p in board.CALIB_POINTS]
    knocked = np.array([[1, 0, 20], [0, 1, 0], [0, 0, 1.0]]) @ H
    save_calibration("cam1", board.board_to_image(mm, knocked), mm, knocked, (1280, 720), calib)
    c = WebCalibrator([Cam("cam1", img)], folder=calib)
    with pytest.raises(ValueError):
        c.measure("cam1", H.tolist())                # no pictures taken yet
    row = c.check()["cameras"][0]
    assert len(row["handles"]) == 4 and row["handles"][0] == 0 and set(row["handles"]) <= set(row["targets"])
    r = c.line_up("cam1", row["H"])
    assert r["found"] and r["typical"] < row["typical"]
    assert np.allclose(load_calibration("cam1", calib)["H"], knocked)
    for bad in (None, "x", [[1, 2], [3, 4]], np.zeros((3, 3)).tolist(), [[float("nan")] * 3] * 3):
        with pytest.raises(ValueError):
            c.measure("cam1", bad)
    c.save("cam1", board.board_to_image(row["mm"], np.array(r["H"])).tolist(), row["targets"])   # as the page does
    saved = load_calibration("cam1", calib)["H"]
    assert np.allclose(saved / saved[2, 2], r["H"], rtol=1e-2, atol=0.05)
    assert c.check()["cameras"][0]["typical"] < 0.7
