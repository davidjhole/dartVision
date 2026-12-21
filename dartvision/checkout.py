"""Checkout suggestions for x01: the route to finish, or the best set-up shot when you can't.

checkout(left, darts=3, double_out=True)  -> ["T20", "T20", "DB"] or [] when it can't be done
setup(left, darts=3, double_out=True)     -> (["S17"], 40): the darts to throw and what they leave
suggest(left, darts=3, double_out=True)   -> the line shown on screen, e.g. "T20 S9 D16",
                                             "S17 leaves 40", or "" for no suggestion

Double out uses the standard routes that players learn (the common printed chart), picked so that:
  - the finish is on a well-liked double (D20, D16, D18, D12, D10, D8 ...), and doubles that halve
    nicely when you hit the single (D16 -> D8 -> D4) are preferred to awkward ones;
  - the set-up darts are big trebles, and missing the treble (hitting the single) usually still
    leaves a finish;
  - it accounts for the darts left in the turn: with two darts, 110/107/104/101 go T20/T19/T18/T17
    then bull, and with one dart only a double (or the bull) is shown.
When there's no finish with the darts left (one dart on 57, or a bogey number like 169) it gives the
set-up shot that leaves the best double for next time instead (e.g. "S17 leaves 40").
"""

from functools import lru_cache

# ----------------------------------------------------------------- double out: the standard routes
# Three-dart routes, 170 down to 2 (bogey numbers 169 168 166 165 163 162 159 have none).
_THREE = {
    170: "T20 T20 DB", 167: "T20 T19 DB", 164: "T20 T18 DB", 161: "T20 T17 DB",
    160: "T20 T20 D20", 158: "T20 T20 D19", 157: "T20 T19 D20", 156: "T20 T20 D18",
    155: "T20 T19 D19", 154: "T20 T18 D20", 153: "T20 T19 D18", 152: "T20 T20 D16",
    151: "T20 T17 D20", 150: "T20 T18 D18", 149: "T20 T19 D16", 148: "T20 T16 D20",
    147: "T20 T17 D18", 146: "T20 T18 D16", 145: "T20 T15 D20", 144: "T20 T20 D12",
    143: "T20 T17 D16", 142: "T20 T14 D20", 141: "T20 T19 D12", 140: "T20 T20 D10",
    139: "T20 T13 D20", 138: "T20 T18 D12", 137: "T20 T19 D10", 136: "T20 T20 D8",
    135: "T20 T17 D12", 134: "T20 T14 D16", 133: "T20 T19 D8", 132: "T20 T16 D12",
    131: "T20 T13 D16", 130: "T20 T20 D5", 129: "T19 T16 D12", 128: "T18 T14 D16",
    127: "T20 T17 D8", 126: "T19 T19 D6", 125: "SB T20 D20", 124: "T20 T16 D8",
    123: "T19 T16 D9", 122: "T18 T20 D4", 121: "T20 T11 D14", 120: "T20 S20 D20",
    119: "T19 T12 D13", 118: "T20 S18 D20", 117: "T20 S17 D20", 116: "T20 S16 D20",
    115: "T20 S15 D20", 114: "T20 S14 D20", 113: "T20 S13 D20", 112: "T20 S12 D20",
    111: "T20 S11 D20", 110: "T20 S10 D20", 109: "T20 S9 D20", 108: "T20 S16 D16",
    107: "T19 S10 D20", 106: "T20 S6 D20", 105: "T20 S5 D20", 104: "T20 S12 D16",
    103: "T20 S3 D20", 102: "T20 S10 D16", 101: "T20 S9 D16", 100: "T20 D20",
    99: "T19 S10 D16", 98: "T20 D19", 97: "T19 D20", 96: "T20 D18",
    95: "T19 D19", 94: "T18 D20", 93: "T19 D18", 92: "T20 D16",
    91: "T17 D20", 90: "T20 D15", 89: "T19 D16", 88: "T16 D20",
    87: "T17 D18", 86: "T18 D16", 85: "T15 D20", 84: "T20 D12",
    83: "T17 D16", 82: "DB D16", 81: "T19 D12", 80: "T20 D10",
    79: "T19 D11", 78: "T18 D12", 77: "T19 D10", 76: "T20 D8",
    75: "T17 D12", 74: "T14 D16", 73: "T19 D8", 72: "T16 D12",
    71: "T13 D16", 70: "T10 D20", 69: "T19 D6", 68: "T20 D4",
    67: "T17 D8", 66: "T10 D18", 65: "SB D20", 64: "T16 D8",
    63: "T13 D12", 62: "T10 D16", 61: "SB D18", 60: "S20 D20",
    59: "S19 D20", 58: "S18 D20", 57: "S17 D20", 56: "S16 D20",
    55: "S15 D20", 54: "S14 D20", 53: "S13 D20", 52: "S20 D16",
    51: "S19 D16", 50: "S18 D16", 49: "S17 D16", 48: "S16 D16",
    47: "S15 D16", 46: "S6 D20", 45: "S13 D16", 44: "S12 D16",
    43: "S3 D20", 42: "S10 D16", 41: "S9 D16", 40: "D20",
    39: "S7 D16", 38: "D19", 37: "S5 D16", 36: "D18",
    35: "S3 D16", 34: "D17", 33: "S1 D16", 32: "D16",
    31: "S15 D8", 30: "D15", 29: "S13 D8", 28: "D14",
    27: "S11 D8", 26: "D13", 25: "S9 D8", 24: "D12",
    23: "S7 D8", 22: "D11", 21: "S5 D8", 20: "D10",
    19: "S3 D8", 18: "D9", 17: "S1 D8", 16: "D8",
    15: "S7 D4", 14: "D7", 13: "S5 D4", 12: "D6",
    11: "S3 D4", 10: "D5", 9: "S1 D4", 8: "D4",
    7: "S3 D2", 6: "D3", 5: "S1 D2", 4: "D2",
    3: "S1 D1", 2: "D1",
}
# With only two darts left, where the three-dart route above would need three.
_TWO = {110: "T20 DB", 107: "T19 DB", 104: "T18 DB", 101: "T17 DB"}
# With one dart left, 50 is the bull (the table's S18 D16 needs two).
_ONE = {50: "DB"}

BOGEYS = (169, 168, 166, 165, 163, 162, 159)

# How much players like to be left on each double for their next visit: 40 and 32 most (32 halves
# all the way down: D16, D8, D4, D2, D1), then the other popular doubles, then any even number.
_GOOD_LEAVE = [40, 32, 36, 24, 16, 20, 8, 12, 28, 10, 30, 4, 18, 26, 22, 34, 38, 14, 6, 2, 50]


def points(label):
    if label == "DB":
        return 50
    if label == "SB":
        return 25
    if not label or label == "MISS":
        return 0
    return int(label[1:]) * {"S": 1, "D": 2, "T": 3}[label[0]]


def _double_out(left, darts):
    if darts == 1 and left in _ONE:
        return _ONE[left].split()
    if darts == 2 and left in _TWO:
        return _TWO[left].split()
    route = _THREE.get(left, "").split()
    return route if route and len(route) <= darts else []


# ----------------------------------------------------------------- straight out (any dart finishes)
_SINGLES = [f"S{n}" for n in range(20, 0, -1)] + ["SB"]
_TREBLES = [f"T{n}" for n in range(20, 0, -1)]
_DOUBLES = [f"D{n}" for n in range(20, 0, -1)] + ["DB"]
# The one-dart finish to go for on each score: a single if it is one (biggest target), then a
# treble, then a double, then the bull.
_ONE_STRAIGHT = {}
for _lab in _DOUBLES + _TREBLES + _SINGLES:       # later wins, so singles beat trebles beat doubles
    _ONE_STRAIGHT[points(_lab)] = _lab


def _straight_out(left, darts):
    if left in _ONE_STRAIGHT and darts >= 1:
        return [_ONE_STRAIGHT[left]]
    # score with big trebles, then finish on the easiest one-dart target
    for n in range(2, darts + 1):
        best = None
        for combo in _combos(n - 1):
            rest = left - sum(points(c) for c in combo)
            if rest in _ONE_STRAIGHT:
                cand = list(combo) + [_ONE_STRAIGHT[rest]]
                key = _straight_cost(cand)
                if best is None or key < best[0]:
                    best = (key, cand)
        if best:
            return best[1]
    return []


def _aim_cost(label):
    """How much a set-up dart is disliked: T20 best, then T19, T18 ... singles are easy."""
    if label == "SB":
        return 6
    if label == "DB":
        return 9
    kind, n = label[0], int(label[1:])
    if kind == "S":
        return 1
    if kind == "T":
        return {20: 0, 19: 1, 18: 2, 17: 3}.get(n, 4)
    return 8


def _straight_cost(route):
    last = route[-1]
    last_cost = {"S": 0, "T": 2, "D": 3}.get(last[0], 4) if last not in ("SB", "DB") else 5
    return (last_cost, sum(_aim_cost(d) for d in route[:-1]))


def _combos(n):
    aims = _TREBLES + _SINGLES
    if n == 1:
        for a in aims:
            yield (a,)
    elif n == 2:
        for a in _TREBLES + ["SB"]:
            for b in aims:
                yield (a, b)
    elif n == 3:
        for a in _TREBLES[:4]:
            for b in _TREBLES + ["SB"]:
                for c in aims:
                    yield (a, b, c)


# ----------------------------------------------------------------- public
@lru_cache(maxsize=4096)
def _checkout(left, darts, double_out):
    if darts <= 0 or left < (2 if double_out else 1) or left > (170 if double_out else 180):
        return ()
    return tuple(_double_out(left, darts) if double_out else _straight_out(left, darts))


def checkout(left, darts=3, double_out=True):
    """The darts to throw to finish on `left` with `darts` darts, or [] if it can't be done."""
    return list(_checkout(left, darts, double_out))


def _leave_score(rest, double_out):
    """Higher is a better score to be left on for the next visit (three darts)."""
    if double_out:
        if rest < 2:
            return -1000
        if rest in _GOOD_LEAVE:
            return 300 - _GOOD_LEAVE.index(rest)
        r = checkout(rest, 3, True)
        if r:
            return 200 - 10 * len(r) - rest / 100
        return 100 - rest / 10
    if rest < 1:
        return -1000
    r = checkout(rest, 3, False)
    return (200 - 10 * len(r) - rest / 100) if r else 100 - rest / 10


@lru_cache(maxsize=4096)
def _setup(left, darts, double_out):
    if darts <= 0 or checkout(left, darts, double_out):
        return None, None
    best = None
    for n in range(1, min(darts, 3) + 1):
        for combo in _combos(n):
            rest = left - sum(points(c) for c in combo)
            score = _leave_score(rest, double_out)
            if score < 150:          # doesn't leave a finish: not worth suggesting
                continue
            # aim at as few, and as friendly, targets as possible; a miss of a treble set-up
            # still leaving something useful matters less than where a hit leaves you
            key = (-score, n, sum(_aim_cost(c) for c in combo))
            if best is None or key < best[0]:
                best = (key, list(combo), rest)
    if best is None:
        return None, None
    return tuple(best[1]), best[2]


def setup(left, darts=3, double_out=True):
    """When `left` can't be finished with `darts` darts, the darts that leave the best score for
    next time: (darts, left after), e.g. (["S17"], 40). (None, None) if it can't leave a finish."""
    aims, rest = _setup(left, darts, double_out)
    return (list(aims), rest) if aims else (None, None)


def suggest(left, darts=3, double_out=True):
    """The line to show: a checkout route, a set-up shot ("S17 leaves 40"), or ""."""
    route = checkout(left, darts, double_out)
    if route:
        return " ".join(route)
    if left > 170:
        return ""
    aims, rest = setup(left, darts, double_out)
    return f"{' '.join(aims)} leaves {rest}" if aims else ""
