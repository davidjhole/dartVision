"""Every dart saved with its game: python -m pytest tests/test_gamelog.py"""
import glob
import json
import os
import sys
import types

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision.board import parse_score  # noqa: E402
from dartvision.gamelog import GameLog  # noqa: E402
from dartvision.games import AroundTheClock, CountUp, Cricket, X01  # noqa: E402


def throw(g, *labels):
    for lab in labels:
        g.add_dart(*parse_score(lab))


def turn(g, *labels):
    throw(g, *labels)
    g.next_player()


def turns(g, leg=-1):
    return [(t["player"], " ".join(t["darts"]), t["scored"], t["bust"]) for t in g.record()["leg_list"][leg]["turns"]]


# ------------------------------------------------------------------ what's recorded
def test_every_dart_of_a_match_is_recorded():
    g = X01(["A", "B"], 301, legs_to_win=2)
    turn(g, "T20", "T20", "T20")
    turn(g, "S5", "MISS", "SB")
    throw(g, "T20", "S11", "DB")       # 121 out
    assert g.leg_winner == "A"
    g.next_leg()
    turn(g, "S1")
    r = g.record()
    assert turns(g, 0) == [("A", "T20 T20 T20", 180, False), ("B", "S5 MISS SB", 30, False),
                           ("A", "T20 S11 DB", 121, False)]
    assert [(x["leg"], x["starter"], x["winner"]) for x in r["leg_list"]] == [(1, "A", "A"), (2, "B", None)]
    assert turns(g, 1) == [("B", "S1", 1, False)]
    assert r["options"] == {"start": 301, "double_out": True, "double_in": False}
    assert r["legs"] == {"A": 1, "B": 0} and r["winner"] is None


def test_bust_scores_nothing_but_keeps_its_darts():
    g = X01(["A"], 301)
    turn(g, "T20", "T20", "T20")
    turn(g, "T20", "T20")                                   # 1 left
    assert turns(g)[1] == ("A", "T20 T20", 0, True)


def test_darts_before_a_double_in_score_nothing():
    g = X01(["A"], 301, double_in=True)
    turn(g, "T20", "D10", "S5")
    assert turns(g) == [("A", "T20 D10 S5", 25, False)]


def test_corrections_and_undo_are_in_the_record():
    g = X01(["A"], 501)
    throw(g, "T20", "S5", "S1")
    g.set_dart(1, "T5", 15)
    g.undo()
    g.next_player()
    assert turns(g) == [("A", "T20 T5", 75, False)]


def test_correcting_and_undoing_the_winning_dart():
    g = X01(["A", "B"], 301)
    turn(g, "T20", "T20", "T20")
    turn(g, "S1")
    throw(g, "T20", "T7", "D20")
    assert g.record()["winner"] == "A" and turns(g)[-1] == ("A", "T20 T7 D20", 121, False)
    g.set_dart(2, "S20", 20)
    assert g.record()["winner"] is None and turns(g)[-1] == ("A", "T20 T7 S20", 101, False)
    g.set_dart(2, "D20", 40)
    g.undo()
    r = g.record()
    assert r["winner"] is None and r["legs"] == {"A": 0, "B": 0} and turns(g)[-1] == ("A", "T20 T7", 81, False)


def test_darts_after_one_corrected_into_a_win_dont_count():
    g = X01(["A"], 301)
    turn(g, "T20", "T20", "T20")
    turn(g, "T20", "S1", "S20")                             # 40 left
    throw(g, "S20", "S5", "S5")
    g.set_dart(0, "D20", 40)
    assert turns(g)[-1] == ("A", "D20", 40, False)


def test_other_modes():
    g = Cricket(["A", "B"])
    turn(g, "T20", "S20", "S3")
    assert turns(g) == [("A", "T20 S20 S3", 20, False)]
    g = AroundTheClock(["A"])
    turn(g, "S1", "S2", "S9")
    assert turns(g) == [("A", "S1 S2 S9", 2, False)]
    g = CountUp(["A"])
    for _ in range(8):
        turn(g, "S20")
    assert len(turns(g)) == 8 and g.record()["winner"] == "A"


# ------------------------------------------------------------------ the files
def saved(folder):
    return [json.load(open(p)) for p in sorted(glob.glob(os.path.join(str(folder), "game_*.json")))]


def test_saves_when_a_turn_ends_and_one_file_per_game(tmp_path):
    log = GameLog(str(tmp_path / "games"))
    for _ in range(2):                                       # both in the same second
        g = X01(["A"], 501)
        log.start(g)
        log.save()
        throw(g, "T20")
        log.update()
        log.flush()
        n = len(saved(tmp_path / "games"))
        g.next_player()
        log.update()
        log.flush()
        assert len(saved(tmp_path / "games")) == n + 1
    assert not glob.glob(str(tmp_path / "games" / "*.tmp"))


def test_not_being_able_to_save_doesnt_stop_the_game(tmp_path, capsys):
    (tmp_path / "games").write_text("a file, not a folder")
    log = GameLog(str(tmp_path / "games"))
    g = X01(["A"], 501)
    log.start(g)
    turn(g, "T20")
    log.update()
    log.flush()
    assert "couldn't save" in capsys.readouterr().out


# ------------------------------------------------------------------ the real play loop
class FakeCam:
    name, stalled, reconnects, count, size, index, decode_every = "cam1", False, 0, 0, (64, 48), 0, 1

    def read(self):
        return np.zeros((48, 64, 3), np.uint8)

    def close(self):
        pass


def play(tmp_path, monkeypatch, actions):
    """Run `play` with no screen, feeding it what the phone page would send."""
    pytest.importorskip("cv2")
    from dartvision import __main__ as m, cameras, web
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(m, "_no_screen", lambda: True)
    monkeypatch.setattr(m, "load_calibration", lambda *a: {"H": np.eye(3), "H_inv": np.eye(3)})
    monkeypatch.setattr(cameras, "open_cameras", lambda *a, **k: [FakeCam()])
    monkeypatch.setattr("dartvision.detect.ThrowTracker", lambda *a, **k: types.SimpleNamespace(
        reset=lambda f: None, update=lambda f: None, state="IDLE", moved_at=None))
    monkeypatch.setattr("dartvision.health.Monitor", lambda **k: types.SimpleNamespace(
        start=lambda: None))
    monkeypatch.setattr(web, "start", lambda port: "http://test")
    monkeypatch.setattr(web, "publish", lambda s: None)
    monkeypatch.setattr(web, "voice_listening", lambda: False)
    logs = []
    monkeypatch.setattr("dartvision.gamelog.GameLog", lambda folder: logs.append(GameLog(folder)) or logs[0])
    todo = iter(actions)

    def take():
        a = next(todo, None)
        if a is None:
            raise KeyboardInterrupt
        return [a]
    monkeypatch.setattr(web, "take_actions", take)
    (tmp_path / "config.yaml").write_text("voice: {enabled: false}\n")
    try:
        m.main(["--config", "config.yaml", "play", "A", "B", "--start", "301", "--headless", "--no-record"])
    except KeyboardInterrupt:
        pass
    finally:
        web.set_calibrator(None)
        web.set_camsetup(None)
    logs[0].flush()


def dart(i, label):
    return {"type": "set_dart", "i": i, "label": label}


UPTO_WIN = [{"type": "start"}, dart(0, "T20"), dart(1, "T20"), dart(2, "T20"), {"type": "darts_out"},
            dart(0, "S1"), {"type": "darts_out"}, dart(0, "T20"), dart(1, "T7"), dart(2, "D20")]


@pytest.mark.parametrize("after,winner,last", [
    ([], "A", ["T20", "T7", "D20"]),                                       # switched off on the win screen
    ([dart(1, "S7"), {"type": "menu"}], None, ["T20", "S7", "D20"]),       # win corrected away
    ([{"type": "undo"}, {"type": "menu"}], None, ["T20", "T7"]),           # win undone
    ([{"type": "undo"}, dart(2, "D20"), {"type": "next_leg"}], "A", ["T20", "T7", "D20"]),
])
def test_playing_saves_the_game(tmp_path, monkeypatch, after, winner, last):
    play(tmp_path, monkeypatch, UPTO_WIN + after + [{"type": "none"}])
    games = saved(tmp_path / "recordings" / "games")
    assert len(games) == 1 and games[0]["winner"] == winner
    assert [t["darts"] for t in games[0]["leg_list"][0]["turns"]] == [["T20"] * 3, ["S1"], last]
