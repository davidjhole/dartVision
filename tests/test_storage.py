"""Settings > Storage: python -m pytest tests/test_storage.py"""
import json
import os
import sys
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision import storage, web  # noqa: E402

S = "session_20261221_201422"


def put(path, data=b"", size=0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data or b"x" * size)


@pytest.fixture
def pi(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(storage, "_program", {})
    rec = tmp_path / "recordings"
    for i, meta in enumerate([{"label": "T20", "time": "20:15:01"}, {"label": "S1", "true_label": "S20"},
                              {"label": "D5", "true_label": "FALSE"}]):
        put(rec / S / f"throw_{i:04d}" / "meta.json", json.dumps(meta).encode())
        put(rec / S / f"throw_{i:04d}" / "cam1_after.jpg", size=1000)
    put(rec / S / "calib" / "cam1.json", size=50)
    put(rec / "games" / "game_20261221_201500.json", json.dumps(
        {"mode": "501", "players": ["Dave", "<b>"], "leg_list": [{"turns": [{"darts": ["T20", "S5"]}]}]}).encode())
    put(rec / "results.jsonl", size=70)
    put(tmp_path / "config.yaml", size=30)
    put(tmp_path / "calib" / "cam1.json", size=40)
    put(tmp_path / "calib" / "cam2.json.old", size=40)
    put(tmp_path / ".venv" / "lib" / "big.py", size=5000)
    put(tmp_path / "dartvision" / "web.py", size=300)
    return tmp_path


def look(pi, **kw):
    r = storage.summary(root=str(pi), **kw)
    return r, {k["key"]: k for k in r["kinds"]}


def test_a_bullseye_is_listed_as_bull():
    assert storage._dart({"label": "DB"}) == "BULL" and storage._dart({"label": "S1", "true_label": "DB"}) == "BULL"


def test_every_kind_is_added_up(pi):
    r, k = look(pi, max_mb=2000)
    assert list(k) == ["pictures", "games", "results", "setup", "program"]
    p = k["pictures"]
    assert p["limit"] == 2_000_000_000 and p["note"] == "1 session, 3 darts. Oldest deleted automatically."
    assert p["bytes"] == sum(f.stat().st_size for f in (pi / "recordings" / S).rglob("*") if f.is_file())
    assert p["items"][0]["when"] == "2026-12-21T20:14:22" and p["items"][0]["detail"] == "3 darts"
    assert k["games"]["items"][0]["detail"] == "501: Dave, <b> (2 darts)"
    assert k["results"]["bytes"] == 70 and k["setup"]["bytes"] == 110
    assert k["program"]["bytes"] == 5300                    # not the recordings, settings or calibration again
    assert 0 < r["disk"]["free"] <= r["disk"]["total"]


def test_nothing_saved_yet(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(storage, "_program", {})
    _, k = look(tmp_path)
    assert k["pictures"]["bytes"] == 0 and k["pictures"]["items"] == [] and k["games"]["items"] == []


def test_test_set_pictures_shared_with_a_session_take_space_once(pi):
    src = pi / "recordings" / S / "throw_0001"
    dst = pi / "recordings" / "testset" / "throw_20261221_201422_0001"
    dst.mkdir(parents=True)
    os.link(src / "cam1_after.jpg", dst / "cam1_after.jpg")
    put(dst / "meta.json", b'{"true_label": "S20"}')
    t = look(pi, testset_mb=1000)[1]["testset"]
    assert t["bytes"] == 1021 and t["disk"] == 21 and t["items"][0]["detail"] == "S20"


def test_a_damaged_file_doesnt_stop_it(pi):
    put(pi / "recordings" / "games" / "game_20261222_100000.json", b'{"mode"')
    put(pi / "recordings" / "notes.txt", size=5)
    k = look(pi)[1]
    assert k["games"]["items"][1]["detail"] == "couldn't open it" and k["other"]["bytes"] == 5


def test_web_routes(pi):
    web.set_recordings("recordings")
    web.set_storage({"config": "config.yaml", "max_mb": 2000})
    assert web.start(port=0, host="127.0.0.1")
    base = f"http://127.0.0.1:{web.server.server_address[1]}/rec/storage"

    def get(u):
        with urllib.request.urlopen(base + u, timeout=30) as r:
            return json.loads(r.read())
    try:
        assert get("")["kinds"][0]["key"] == "pictures"
        rows = get("/session?id=" + S)["items"]
        assert [r["title"] for r in rows] == ["Dart 3: not a dart (undone)", "Dart 2: S20", "Dart 1: T20", "Calibration used"]
        assert rows[2]["detail"] == "20:15"
        for bad in ("..", "testset", S + "%2F..", "session_20200101_000000"):
            with pytest.raises(urllib.error.HTTPError) as e:
                get("/session?id=" + bad)
            assert e.value.code == 404
    finally:
        web.stop()
        web.set_recordings(None)
        web.set_storage({})
