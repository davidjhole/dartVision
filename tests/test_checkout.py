"""Checkout suggestions: python -m pytest tests/test_checkout.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision.checkout import BOGEYS, checkout, points, setup, suggest  # noqa: E402


def finishes_on_a_double(route):
    return route[-1].startswith("D")


@pytest.mark.parametrize("left", range(2, 171))
def test_every_three_dart_route_adds_up_and_ends_on_a_double(left):
    r = checkout(left, 3)
    if left in BOGEYS:
        assert r == []
        return
    assert 1 <= len(r) <= 3 and sum(map(points, r)) == left and finishes_on_a_double(r)


@pytest.mark.parametrize("darts", [1, 2])
@pytest.mark.parametrize("left", range(2, 171))
def test_fewer_darts(left, darts):
    r = checkout(left, darts)
    possible = any(sum(map(points, (a, d))) == left for a in _ALL for d in _DBL) if darts == 2 \
        else left in [points(d) for d in _DBL]
    possible = possible or left in [points(d) for d in _DBL]
    assert bool(r) == possible
    if r:
        assert len(r) <= darts and sum(map(points, r)) == left and finishes_on_a_double(r)


_DBL = [f"D{n}" for n in range(1, 21)] + ["DB"]
_ALL = [f"{k}{n}" for k in "SDT" for n in range(1, 21)] + ["SB", "DB"]


@pytest.mark.parametrize("left,darts,route", [
    (170, 3, "T20 T20 DB"), (167, 3, "T20 T19 DB"), (164, 3, "T20 T18 DB"), (161, 3, "T20 T17 DB"),
    (160, 3, "T20 T20 D20"), (141, 3, "T20 T19 D12"), (121, 3, "T20 T11 D14"),
    (120, 3, "T20 S20 D20"), (101, 3, "T20 S9 D16"), (100, 3, "T20 D20"), (82, 3, "DB D16"),
    (80, 3, "T20 D10"), (70, 3, "T10 D20"), (65, 3, "SB D20"), (64, 3, "T16 D8"),
    (60, 3, "S20 D20"), (41, 3, "S9 D16"), (40, 3, "D20"), (32, 3, "D16"),
    (110, 2, "T20 DB"), (107, 2, "T19 DB"), (104, 2, "T18 DB"), (101, 2, "T17 DB"),
    (50, 1, "DB"), (50, 2, "S18 D16")])
def test_standard_routes(left, darts, route):
    assert " ".join(checkout(left, darts)) == route


@pytest.mark.parametrize("darts", [1, 2, 3])
@pytest.mark.parametrize("left", range(1, 181))
def test_straight_out(left, darts):
    r = checkout(left, darts, double_out=False)
    if r:
        assert len(r) <= darts and sum(map(points, r)) == left


def test_straight_out_prefers_the_easy_target():
    assert checkout(20, 1, False) == ["S20"]
    assert checkout(60, 1, False) == ["T20"]
    assert checkout(1, 1, False) == ["S1"]
    assert checkout(180, 3, False) == ["T20", "T20", "T20"]


@pytest.mark.parametrize("darts", [1, 2, 3])
@pytest.mark.parametrize("left", range(2, 171))
def test_setup_never_busts_and_leaves_a_finish(left, darts):
    aims, rest = setup(left, darts)
    if aims is None:
        return
    assert not checkout(left, darts)
    assert rest == left - sum(map(points, aims)) and rest >= 2 and checkout(rest, 3)


@pytest.mark.parametrize("left,darts,line", [
    (57, 1, "S17 leaves 40"), (60, 1, "S20 leaves 40"), (82, 1, "T14 leaves 40"),
    (170, 2, "T20 T20 leaves 50"), (169, 3, "T20 T20 S9 leaves 40"),
    (40, 1, "D20"), (180, 3, ""), (1, 3, "")])
def test_suggest(left, darts, line):
    assert suggest(left, darts) == line
