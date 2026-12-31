"""Game rules: python -m pytest tests/test_games.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision.board import shown  # noqa: E402
from dartvision.games import (MODES, AroundTheClock, CountUp, Cricket, EnglishCricket, X01,  # noqa: E402
                              checkout_hint, parse)


def throw(g, *labels):
    """Throw darts for the current player; returns the last add_dart result."""
    from dartvision.board import parse_score
    r = None
    for lab in labels:
        r = g.add_dart(*parse_score(lab))
    return r


def turn(g, *labels):
    r = throw(g, *labels)
    g.next_player()
    return r


# ------------------------------------------------------------------ helpers
@pytest.mark.parametrize("label,expected", [
    ("T20", (20, 3)), ("D5", (5, 2)), ("S1", (1, 1)), ("SB", (25, 1)), ("DB", (25, 2)),
    ("MISS", (0, 0)), ("", (0, 0))])
def test_parse(label, expected):
    assert parse(label) == expected


@pytest.mark.parametrize("left,hint", [
    (40, "D20"), (50, "S18 D16"), (170, "T20 T20 DB"), (100, "T20 D20"), (2, "D1"),
    (169, ""), (171, ""), (1, ""), (159, "")])
def test_checkout_hint(left, hint):
    assert checkout_hint(left) == hint


@pytest.mark.parametrize("left", range(2, 171))
def test_checkout_hint_adds_up_and_ends_on_a_double(left):
    h = checkout_hint(left)
    if not h:
        return
    darts = h.split()
    assert len(darts) <= 3
    assert darts[-1].startswith("D") or darts[-1] == "DB"
    assert sum(25 * parse(d)[1] if d in ("SB", "DB") else parse(d)[0] * parse(d)[1] for d in darts) == left


# ---------------------------------------------------------------------- x01
def test_x01_scores_and_alternates_players():
    g = X01(["A", "B"], 501)
    assert g.player == "A"
    turn(g, "T20", "T20", "T20")
    assert g.state["A"]["left"] == 321 and g.player == "B"
    turn(g, "S1", "S5", "MISS")
    assert g.state["B"]["left"] == 495 and g.player == "A"
    assert g.card("A") == ("321", "avg 180.0")


def test_x01_bust_resets_the_turn():
    g = X01(["A"], 301)
    g.state["A"]["left"] = 40
    g._snap = dict(g.state["A"])
    assert throw(g, "T20") == "bust"
    assert g.bust and g.state["A"]["left"] == 40
    assert throw(g, "S1") == "turn_full"        # no more darts after a bust


@pytest.mark.parametrize("left,dart", [(1, "S1"), (2, "S1"), (16, "S16"), (20, "T20")])
def test_x01_double_out_busts(left, dart):
    g = X01(["A"], 501, double_out=True)
    g.state["A"]["left"] = left
    g._snap = dict(g.state["A"])
    assert throw(g, dart) == "bust"


def test_x01_double_out_win():
    g = X01(["A", "B"], 501)
    g.state["A"]["left"] = 40
    g._snap = dict(g.state["A"])
    assert throw(g, "D20") == "win"
    assert g.leg_winner == "A" and g.match_winner == "A" and g.legs["A"] == 1
    assert throw(g, "S1") == "turn_full"


def test_x01_straight_out():
    g = X01(["A"], 301, double_out=False)
    g.state["A"]["left"] = 20
    g._snap = dict(g.state["A"])
    assert throw(g, "S20") == "win"


def test_x01_double_in():
    g = X01(["A"], 501, double_in=True)
    throw(g, "T20", "D10", "S5")
    assert g.state["A"]["left"] == 501 - 20 - 5    # T20 doesn't count until a double


def test_correcting_a_dart_takes_back_a_win():
    g = X01(["A", "B"], 501)
    g.state["A"]["left"] = 40
    g._snap = dict(g.state["A"])
    throw(g, "D20")
    assert g.legs["A"] == 1
    g.set_dart(0, "S20", 20)
    assert g.leg_winner is None and g.legs["A"] == 0 and g.match_winner is None
    assert g.state["A"]["left"] == 20


def test_correcting_any_dart_of_the_turn():
    g = X01(["A"], 501)
    throw(g, "T20", "T20", "T20")
    g.set_dart(0, "S20", 20)
    assert g.state["A"]["left"] == 501 - 140
    g.undo()
    assert g.turn == [("S20", 20), ("T20", 60)] and g.state["A"]["left"] == 501 - 80


def test_set_dart_can_fill_the_next_empty_dart():
    g = X01(["A"], 501)
    g.set_dart(0, "T20", 60)
    assert g.turn == [("T20", 60)]
    g.set_dart(5, "T20", 60)                     # out of range: ignored
    assert len(g.turn) == 1


def test_fourth_dart_is_refused():
    g = X01(["A"], 501)
    throw(g, "S1", "S1", "S1")
    assert throw(g, "S1") == "turn_full" and len(g.turn) == 3


def test_x01_hint_only_when_reachable_with_darts_left():
    g = X01(["A"], 501)
    g.state["A"]["left"] = 100
    g._snap = dict(g.state["A"])
    assert g.hint() == "T20 D20"
    throw(g, "MISS", "MISS")
    assert g.hint() == "T20 leaves 40"           # can't finish with one dart: set up a double


def test_x01_hint_follows_the_darts_thrown():
    g = X01(["A"], 501)
    g.state["A"]["left"] = 101
    g._snap = dict(g.state["A"])
    assert g.hint() == "T20 S9 D16"
    throw(g, "S1")                               # 100 left, two darts
    assert g.hint() == "T20 D20"
    throw(g, "S20")                              # 80 left, one dart: set up 40
    assert g.hint() == "T16 leaves 32"           # a miss (S16) still leaves 64, T16 D8


def test_the_bullseye_is_shown_as_bull():
    g = X01(["A"], 501)
    g.state["A"]["left"] = 170
    g._snap = dict(g.state["A"])
    assert g.hint() == "T20 T20 BULL"
    throw(g, "T20", "T20")
    assert g.hint() == "BULL"
    assert throw(g, "DB") == "win" and g.turn[-1] == ("DB", 50)    # still DB inside and in saved games
    assert shown("DB") == "BULL" and shown("SB") == "OB" and shown("D20") == "D20"


def test_the_outer_bull_is_shown_as_ob():
    g = X01(["A"], 501)
    g.state["A"]["left"] = 125
    g._snap = dict(g.state["A"])
    assert g.hint() == "OB T20 D20"
    throw(g, "SB")
    assert g.turn[-1] == ("SB", 25) and g.hint() == "T20 D20"


def test_x01_hint_straight_out_and_double_in():
    g = X01(["A"], 301, double_out=False)
    g.state["A"]["left"] = 60
    g._snap = dict(g.state["A"])
    assert g.hint() == "T20"
    g = X01(["A"], 301, double_in=True)
    g.state["A"]["left"] = 40
    assert g.hint() == ""                        # not in yet


def test_legs_and_match():
    g = X01(["A", "B"], 301, legs_to_win=2)
    g.state["A"]["left"] = 40
    g._snap = dict(g.state["A"])
    throw(g, "D20")
    assert g.leg_winner == "A" and g.match_winner is None
    g.next_leg()
    assert g.player == "B"                        # the other player starts the next leg
    assert g.state["A"]["left"] == 301 and g.leg_log[0]["winner"] == "A"
    g.state["B"]["left"] = 2
    g._snap = dict(g.state["B"])
    throw(g, "D1")
    assert g.legs == {"A": 1, "B": 1} and g.match_winner is None
    g.next_leg()
    assert g.player == "A"
    g.state["A"]["left"] = 50
    g._snap = dict(g.state["A"])
    throw(g, "DB")
    assert g.match_winner == "A"
    s = g.summary()
    assert s["winner"] == "A" and s["legs"] == {"A": 2, "B": 1} and len(s["leg_log"]) == 2


def test_x01_mode_title():
    assert X01(["A"], 501).mode_title == "501  double out"
    assert X01(["A"], 301, double_out=False, double_in=True).mode_title == "301  straight out  double in"


# ------------------------------------------------------------------- cricket
def test_cricket_marks_and_points():
    g = Cricket(["A", "B"])
    turn(g, "T20", "S20", "S19")
    assert g.state["A"]["marks"][20] == 3 and g.state["A"]["points"] == 20   # 4th mark scores
    assert g.state["A"]["marks"][19] == 1
    turn(g, "T20")                                 # B closes 20
    assert g.state["B"]["points"] == 0
    turn(g, "T20")                                 # closed for everyone: no points
    assert g.state["A"]["points"] == 20
    assert g.card("A") == ("20", "1/7 closed")


def test_cricket_ignores_numbers_outside_15_to_20_and_bull():
    g = Cricket(["A", "B"])
    turn(g, "T14", "D1", "S7")
    assert all(v == 0 for v in g.state["A"]["marks"].values())


def test_cricket_win_needs_all_closed_and_not_behind():
    g = Cricket(["A", "B"])
    for n in (20, 19, 18, 17, 16, 15):
        g.state["A"]["marks"][n] = 3
    g.state["A"]["marks"][25] = 2
    g.state["B"]["points"] = 10
    g._snap = {"marks": dict(g.state["A"]["marks"]), "points": 0}
    assert throw(g, "SB") is not None and g.leg_winner is None   # closed but behind
    g.undo()
    g.state["B"]["points"] = 0
    assert throw(g, "SB") == "win"


def test_cricket_table():
    g = Cricket(["A", "B"])
    throw(g, "T20")
    rows = g.table()
    assert rows[0] == ("20", [3, 0], False) and rows[-1][0] == "B" and len(rows) == 7


# ----------------------------------------------------------- around the clock
def test_around_the_clock():
    g = AroundTheClock(["A"])
    throw(g, "S1", "T2", "S5")
    assert g.state["A"]["next"] == 2 and g.hint() == "aim for 3"
    g.state["A"]["next"] = 20
    g._snap = dict(g.state["A"])
    g.turn = []
    assert g.hint() == "aim for Bull"
    assert throw(g, "DB") == "win"
    assert g.card("A") == ("done", "21/21 hit")


# ------------------------------------------------------------------- count up
def test_count_up_ends_after_8_rounds():
    g = CountUp(["A", "B"])
    for _ in range(7):
        assert not turn(g, "T20") == "win"
        turn(g, "S1")
    throw(g, "T20")
    assert g.next_player() is False
    throw(g, "S1")
    assert g.next_player() is True
    assert g.leg_winner == "A" and g.match_winner == "A"
    assert g.state["A"]["score"] == 480 and g.state["B"]["score"] == 8
    g.undo()                                        # finished: nothing changes any more
    assert g.state["A"]["score"] == 480


# ---------------------------------------------------------------------- modes
@pytest.mark.parametrize("name,make", MODES)
def test_every_mode_starts_and_plays_a_turn(name, make):
    g = make(["A", "B"], {"legs": 1, "double_out": True, "double_in": False})
    throw(g, "S20", "MISS", "T19")
    assert len(g.turn) == 3
    g.next_player()
    assert g.player == "B" and g.turn == []
    for p in g.players:
        big, small = g.card(p)
        assert isinstance(big, str) and isinstance(small, str)
    assert isinstance(g.hint(), str)


def test_darts_this_leg_counts_every_dart_and_restarts():
    g = X01(["A", "B"], 40, legs_to_win=2)
    assert g.darts_this_leg("A") == g.darts_this_leg("B") == 0
    throw(g, "MISS", "T20")                      # a miss, then a bust
    assert g.bust and g.darts_this_leg("A") == 2
    g.next_player()
    throw(g, "S1", "S1")
    g.undo()
    assert g.darts_this_leg("A") == 2 and g.darts_this_leg("B") == 1
    g.next_player()
    assert throw(g, "D20") == "win" and g.darts_this_leg("A") == 3    # still shown while the leg is won
    g.next_leg()
    assert g.darts_this_leg("A") == g.darts_this_leg("B") == 0


def test_darts_this_leg_when_count_up_runs_out_of_rounds():
    g = CountUp(["A", "B"])
    while not g.leg_winner:
        throw(g, "S1", "S1", "S1")
        g.next_player()
    assert g.darts_this_leg("A") == g.darts_this_leg("B") == 24


# ----------------------------------------------------------- English cricket
def bowl_out(g):
    """The bowler takes all 10 wickets while the batter misses."""
    while not g.turn_over:
        if g.player == g.batter:
            turn(g, "MISS")
        else:
            throw(g, "DB", "DB", "DB")
            if not g.turn_over:
                g.next_player()


def second_innings(*first):
    g = EnglishCricket(["A", "B"])
    turn(g, *first)
    bowl_out(g)
    g.next_player()
    return g


@pytest.mark.parametrize("darts,runs", [
    (("T20",), 40), (("S20",), 0), (("S20", "S1"), 1), (("S5", "S5", "S5"), 0), (("T20", "T20", "T20"), 160)])
def test_english_runs_are_everything_over_20(darts, runs):
    g = EnglishCricket(["A", "B"])
    throw(g, *darts)
    assert g.state["A"]["runs"] == runs


def test_english_batting_box_adds_up_the_turn():
    g = EnglishCricket(["A", "B"])
    box = lambda: (g.hint_label, g.hint(), g.hint_waiting)      # noqa: E731
    assert box() == ("Batting", "20 more, then it's runs", True)
    throw(g, "S15")
    assert box() == ("Total", "15 = 15 + 0 runs", True)
    throw(g, "S5")
    assert box() == ("Total", "20 = 20 + 0 runs", True)
    throw(g, "S1")
    assert box() == ("Total", "21 = 20 + 1 run", False)
    g.set_dart(2, "T20", 60)
    assert box() == ("Total", "80 = 20 + 60 runs", False)
    g.next_player()
    assert box() == ("Bowling", "OB = 1 wicket, BULL = 2", False)
    turn(g, "MISS")
    assert box() == ("Batting", "20 more, then it's runs", True)
    throw(g, "DB")                              # the batter's own bull scores nothing
    assert box() == ("Total", "0 = 0 + 0 runs", True)


def test_english_the_20_comes_off_every_turn():
    g = EnglishCricket(["A", "B"])
    turn(g, "T20"), turn(g, "T20"), turn(g, "T20")
    assert g.state["A"]["runs"] == 80 and g.state["B"]["runs"] == 0


def test_english_bowling():
    g = EnglishCricket(["A", "B"])
    turn(g, "MISS")
    throw(g, "SB", "DB", "T20")
    assert g.wickets() == 3 and g.card("B")[0] == "3" and g.turn_text() == "3 wickets"
    g.undo(), g.undo()
    assert g.wickets() == 1 and g.turn_text() == "1 wicket"


def test_english_batters_bull_costs_wickets_and_scores_nothing():
    g = EnglishCricket(["A", "B"])
    throw(g, "T20", "DB", "SB")
    assert g.wickets() == 3 and g.state["A"]["runs"] == 40 and g.turn_text() == "40 runs, 3 out"
    g.set_dart(1, "S5", 5)
    assert g.wickets() == 1 and g.state["A"]["runs"] == 45


def test_english_swaps_after_10_wickets_and_the_new_batter_throws_first():
    g = EnglishCricket(["A", "B"])
    turn(g, "T20")
    for _ in range(3):
        turn(g, "SB", "DB")                     # 9 down after three turns
        turn(g, "MISS")
    assert g.wickets() == 9
    assert throw(g, "DB") == "ok" and g.wickets() == 10 and g.turn_over     # the extra one is ignored
    assert g.add_dart("SB", 25) == "turn_full"
    g.set_dart(0, "S1", 1)                      # corrected: the innings carries on
    assert g.wickets() == 9 and not g.turn_over
    g.set_dart(0, "SB", 25)
    g.next_player()
    assert (g.innings, g.batter, g.player, g.wickets()) == (2, "B", "B", 0)
    assert g.card("B") == ("0", "needs 41 more to win") and g.card("A") == ("0", "made 40 runs")


def test_english_batter_can_get_themselves_all_out():
    g = EnglishCricket(["A", "B"])
    turn(g, "DB", "DB", "DB"), turn(g, "MISS"), throw(g, "DB", "DB")
    assert g.turn_over
    g.next_player()
    assert g.player == g.batter == "B"


def test_english_chase_wins_as_soon_as_it_passes():
    g = second_innings("T20")
    assert throw(g, "T20") == "ok" and g._needs() == 1
    assert throw(g, "S1") == "win" and g.match_winner == "B"
    g.set_dart(1, "MISS", 0)                    # corrected: the win is taken back
    assert not g.leg_winner and g.legs["B"] == 0


def test_english_bowler_wins_when_the_chase_is_all_out():
    g = second_innings("T20")
    bowl_out(g)
    assert g.leg_winner == "A" and g.legs == {"A": 1, "B": 0}


def test_english_batter_loses_on_their_own_last_wicket():
    g = second_innings("T20")
    turn(g, "DB", "DB", "DB"), turn(g, "DB")
    throw(g, "DB")
    assert g.leg_winner == "A" and g.player == "B"
    g.next_leg()
    assert g.legs == {"A": 1, "B": 0}


def test_english_level_scores_are_a_draw_and_another_leg_starts():
    g = second_innings("T20")
    turn(g, "T20")
    bowl_out(g)
    assert g.drawn and not g.leg_winner and "level" in g.hint()
    g.next_player()
    assert g.legs == {"A": 0, "B": 0} and g.leg_log[0]["winner"] is None
    assert (g.innings, g.player, g.batter, g.wickets()) == (1, "B", "B", 0)     # B bats first this time


def test_english_chase_line_only_in_the_second_innings():
    g = EnglishCricket(["A", "B"])
    assert g.chase("A") is None and g.chase("B") is None
    g = second_innings("T20")
    assert g.chase("A") == ("made", 40, "runs") and g.chase("B") == ("needs", 41, "more")
    throw(g, "T20")
    assert g.chase("B") == ("needs", 1, "more")
    throw(g, "S1")                              # passed it: nothing left to chase
    assert g.leg_winner == "B" and g.chase("B") is None


def test_english_saved_turns():
    g = second_innings("T20", "S5")
    rows = g.record()["leg_list"][0]["turns"]
    assert rows[0]["scored"] == 45 and sum(r["scored"] for r in rows if r["player"] == "B") == 10


@pytest.mark.parametrize("players", [["A"], ["A", "B", "C"], ["A", "A"]])
def test_english_needs_two_players(players):
    with pytest.raises(ValueError):
        EnglishCricket(players)
