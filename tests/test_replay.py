"""The permanent test set and scoring saved darts again:  python -m pytest tests/test_replay.py"""
import json
import os
import shutil
import sys
import threading
import time
import urllib.request

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from dartvision import replay, web  # noqa: E402
from dartvision.config import DEFAULT, save_calibration  # noqa: E402
from dartvision.detect import ThrowTracker  # noqa: E402
from dartvision.recorder import RIGHT_EACH, Recorder, accept_if_unlabelled, picture, set_label  # noqa: E402
from synth import render_view  # noqa: E402

DET = DEFAULT["detection"]
CAMS = {"cam1": 58, "cam2": -32, "cam3": -122, "cam4": 148}
IMG = np.random.default_rng(0).integers(0, 255, (72, 128, 3), np.uint8)


def recorder(tmp_path, **k):
    return Recorder(str(tmp_path / "rec"), calib_folder=str(tmp_path / "calib"), background=False, **k)


def throw(rec, label, true=None, kind="DART"):
    d = rec.save({"cam1": IMG}, {"cam1": IMG}, {"type": kind, "label": label})
    if true:
        set_label(d, true, "undone" if true == "FALSE" else "corrected")
    elif label:
        accept_if_unlabelled(d)
    rec.keep(d)
    return d


def kept(tmp_path):
    root = tmp_path / "rec" / "testset"
    out = []
    for n in sorted(os.listdir(root)) if root.exists() else []:
        m = json.loads((root / n / "meta.json").read_text())
        out.append((m.get("label"), m["true_label"]))
    return out


def test_wrong_darts_and_a_few_right_ones_are_kept(tmp_path):
    rec = recorder(tmp_path)
    for _ in range(RIGHT_EACH + 2):
        throw(rec, "T20")
    for _ in range(RIGHT_EACH + 2):
        throw(rec, "S1", "S20")
    throw(rec, "D5", "FALSE")
    throw(rec, None, "S7", kind="UNKNOWN")
    throw(rec, None, kind="UNKNOWN")                 # nobody said what it was
    k = kept(tmp_path)
    assert k.count(("T20", "T20")) == RIGHT_EACH and k.count(("S1", "S20")) == RIGHT_EACH + 2
    assert ("D5", "FALSE") in k and (None, "S7") in k and len(k) == 2 * RIGHT_EACH + 4


def test_the_test_set_outlives_its_session(tmp_path):
    rec = recorder(tmp_path)
    a = throw(rec, "S1", "S20")
    old = str(tmp_path / "rec" / "session_20260101_120000")
    os.rename(rec.dir, old)                          # an earlier session, from before there was a test set
    shutil.rmtree(tmp_path / "rec" / "testset")
    recorder(tmp_path, max_mb=0.000001)              # copied first, then deleted for space
    assert not os.path.exists(os.path.join(old, os.path.basename(a)))
    d = tmp_path / "rec" / "testset" / "throw_20260101_120000_0000"
    assert sorted(os.listdir(d)) == ["cam1_after.jpg", "cam1_before.jpg", "meta.json"]
    assert (d / "cam1_after.jpg").stat().st_size > 1000
    recorder(tmp_path)                               # not added twice, still there
    assert kept(tmp_path) == [("S1", "S20")]


def test_right_darts_make_room_for_wrong_ones(tmp_path):
    one = recorder(tmp_path)
    size = sum(f.stat().st_size for f in os.scandir(throw(one, "T20")))
    shutil.rmtree(tmp_path / "rec")
    rec = recorder(tmp_path, testset_mb=3.5 * size / 1e6)
    for t in ("T20", "T20", "S5", "S6"):
        throw(rec, t)
    assert kept(tmp_path) == [("T20", "T20"), ("T20", "T20"), ("S5", "S5")]
    throw(rec, "S1", "S20")
    assert sorted(kept(tmp_path)) == [("S1", "S20"), ("S5", "S5"), ("T20", "T20")]
    for _ in range(4):
        throw(rec, "S1", "S20")
    assert kept(tmp_path) == [("S1", "S20")] * 3      # full of wrong ones: no more, none deleted


def test_background_and_switched_off(tmp_path):
    rec = Recorder(str(tmp_path / "rec"), calib_folder=str(tmp_path / "calib"))
    throw(rec, "S1", "S20")
    rec.flush()
    assert kept(tmp_path) == [("S1", "S20")]
    off = Recorder(str(tmp_path / "off"), calib_folder=str(tmp_path / "calib"), testset_mb=0, background=False)
    throw(off, "S1", "S20")
    assert not (tmp_path / "off" / "testset").exists()


def test_replay_scores_like_the_game(tmp_path, capsys):
    """Three darts and one well outside the double, thrown at a live tracker, then replayed."""
    calib = str(tmp_path / "calib")
    views = {n: render_view(a, seed=1) for n, a in CAMS.items()}
    cal = {}
    for n, (_, H) in views.items():
        save_calibration(n, [], [], H, (1280, 720), calib)
        cal[n] = {"H": H, "H_inv": np.linalg.inv(H)}
    rec = recorder(tmp_path, fmt="png")
    tr = ThrowTracker(cal, DET, {n: (720, 1280, 3) for n in CAMS})
    tr.reset({n: v[0] for n, v in views.items()})
    spots, live = [], []
    for p in ((0, 103), (-60, -60), (90, 20), (-83, 195)):
        spots.append(p)
        frames = {n: render_view(a, spots, seed=2)[0] for n, a in CAMS.items()}
        ev = None
        for _ in range(DET["settle_frames"] + 3):
            ev = ev or tr.update(frames)
        live.append(ev["label"] if ev["type"] == "DART" else "?" if ev["type"] == "UNKNOWN" else "nothing")
        if ev["type"] in ("DART", "UNKNOWN"):
            d = rec.save(ev["before_raw"], frames, ev)
            accept_if_unlabelled(d)
            rec.keep(d)
    assert live[0] == "T20" and "nothing" not in live
    shutil.rmtree(calib)                             # each dart brings its own calibration
    shutil.rmtree(os.path.join(rec.dir, "calib"))
    rows = replay.run([rec.dir], DET)
    assert [r["now"] for r in rows] == live
    out = str(tmp_path / "a.json")
    ts = str(tmp_path / "rec" / "testset")
    rows = replay.main([ts], DET, save=out)
    assert {r["id"] for r in rows} == set(os.listdir(ts))
    # settings that find nothing: everything that was right is now broken
    replay.main([ts], {**DET, "min_dart_px": 10 ** 7}, against=out)
    assert f"0 fixed, {len(rows)} broken" in capsys.readouterr().out


def test_what_counts_as_right():
    assert replay.is_right("nothing", "FALSE") and not replay.is_right("?", "FALSE")
    rows = [{"id": "a", "now": "T20", "true": "T20"}, {"id": "b", "now": "S1", "true": "S20"},
            {"id": "c", "now": "S1", "true": None}]
    fixed, broken = replay.compare(rows, {"a": "S1", "b": "S20", "c": "S2"})
    assert [r["id"] for r in fixed] == ["a"] and [r["id"] for r in broken] == ["b"]


# ------------------------------------------------------------ Settings > Test the scoring
def _saved(tmp_path, darts):
    """A test set without real pictures: [(id number, true, read in the game)]."""
    folder = tmp_path / "rec" / "testset"
    for i, true, then in darts:
        d = folder / f"throw_20261221_200000_{i:04d}"
        d.mkdir(parents=True)
        (d / "cam1_after.jpg").write_bytes(b"x")
        (d / "meta.json").write_text(json.dumps({"true_label": true, "label": then}))
    return str(folder)


def _finish(t):
    end = time.time() + 20
    while t.running and time.time() < end:
        time.sleep(0.01)
    assert not t.running


def _reads(monkeypatch, now, wait=None):
    """Make scoring a saved dart give now[its number]."""
    def run(sessions, det, each=None):
        rows = []
        for d in sorted(os.listdir(sessions[0])):
            if d.startswith("throw_") and int(d[-4:]) in now:
                m = json.loads(open(os.path.join(sessions[0], d, "meta.json")).read())
                rows.append({"id": d, "now": now[int(d[-4:])], "then": m["label"], "true": m["true_label"],
                             "tips": {"cam1": [1, 2]}})
                if wait:
                    wait.wait(5)
                each(rows[-1])
        return rows
    monkeypatch.setattr(replay, "run", run)


def test_scoring_test_compares_versions_on_the_same_darts(tmp_path, monkeypatch):
    folder = _saved(tmp_path, [(1, "T20", "T20"), (2, "S20", "S1"), (3, "FALSE", "D5"), (4, "D16", "MISS")])
    a = replay.ScoringTest(folder, DET, "v0.1.57 (abc, 21 Dec 2026)")
    assert a.state()["result"] is None and a.state()["saved"] == 4
    _reads(monkeypatch, {1: "T20", 2: "S20", 3: "D5"})
    assert a.start()
    _finish(a)
    r = a.state()["result"]
    assert (r["right"], r["total"], r["fixed"], r["broken"], r["since"]) == (2, 3, 1, 0, "the game")
    b = replay.ScoringTest(folder, DET, "v0.1.58 (def, 22 Dec 2026)")      # a new version, and one more dart
    _reads(monkeypatch, {1: "S20", 2: "S20", 3: "nothing", 4: "MISS"})
    for _ in range(2):                           # doing it twice doesn't count as two versions
        assert b.start()
        _finish(b)
    r = b.state()["result"]
    assert (r["right"], r["total"], r["fixed"], r["broken"], r["since"]) == (2, 4, 1, 1, "v0.1.57")
    assert {d["id"][-1]: d["is"] for d in r["darts"]} == {"1": "broken", "3": "fixed", "4": "wrong"}
    assert r["same"] == 3 and [(o["name"], o["pct"]) for o in r["over"]] == \
        [("In the game", 33.3), ("v0.1.57", 66.7), ("v0.1.58", 66.7)]


def test_scoring_test_shows_the_bull_like_the_rest_of_the_page(tmp_path, monkeypatch):
    t = replay.ScoringTest(_saved(tmp_path, [(1, "DB", "SB")]), DET, "v1")
    _reads(monkeypatch, {1: "SB"})
    t.start(); _finish(t)
    (d,) = t.state()["result"]["darts"]
    assert (d["true"], d["now"], d["was"], d["then"], d["is"]) == ("BULL", "OB", "OB", "OB", "wrong")


def test_scoring_test_can_be_stopped_and_says_what_went_wrong(tmp_path, monkeypatch):
    folder = _saved(tmp_path, [(1, "T20", "T20"), (2, "S20", "S1")])
    t = replay.ScoringTest(folder, DET, "v1")
    go = threading.Event()
    _reads(monkeypatch, {1: "T20", 2: "S20"}, go)
    assert t.start() and not t.start()           # only one at a time
    assert t.state()["running"] and t.state()["total"] == 2
    t.stop(); go.set()
    _finish(t)
    assert t.state()["result"] is None and not t.state()["error"]
    monkeypatch.setattr(replay, "run", lambda *a: [])
    t.start(); _finish(t)
    assert "didn't finish" in t.state()["error"]
    assert not replay.ScoringTest(str(tmp_path / "none"), DET, "v1").start()


def test_scoring_test_over_the_web(tmp_path):
    rec = recorder(tmp_path)
    throw(rec, "S1", "S20")
    name = os.listdir(tmp_path / "rec" / "testset")[0]
    root = str(tmp_path / "rec")
    assert picture(root, f"testset/{name}", "cam1")[1] == "image/jpeg"
    for bad in (f"testset/../{name}", "testset/throw_0001", f"other/{name}"):
        assert picture(root, bad, "cam1") is None
    web.set_recordings(root)
    web.set_scoring_test(replay.ScoringTest(os.path.join(root, "testset"), DET, "v1"))
    assert web.start(port=0, host="127.0.0.1")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{web.server.server_address[1]}/rec/test", timeout=5) as r:
            assert json.loads(r.read())["saved"] == 1
    finally:
        web.stop()
        web.set_recordings(None)
        web.set_scoring_test(None)
