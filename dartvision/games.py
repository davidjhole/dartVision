"""Game modes. Each turn is re-worked out from its darts every time, so any dart of the
current turn can be corrected (not just the last one).

Every mode has the same shape:
    players, cur, player, turn [(label, points)], bust, leg_winner, match_winner, legs
    add_dart(label, pts)  set_dart(i, label, pts)  undo()  next_player()  next_leg()
    card(p) -> (big text, small text)   hint() -> str   table() -> None or rows for a grid
"""
import copy

from .board import shown
from .checkout import checkout, suggest

def parse(label):
    """'T20' -> (20, 3), 'D5' -> (5, 2), 'S1' -> (1, 1), 'SB' -> (25, 1), 'DB' -> (25, 2), MISS -> (0, 0)."""
    if label == "DB":
        return 25, 2
    if label == "SB":
        return 25, 1
    if not label or label == "MISS":
        return 0, 0
    return int(label[1:]), {"S": 1, "D": 2, "T": 3}[label[0]]


class Game:
    name = "game"

    def __init__(self, players, legs_to_win=1):
        self.players = list(players)
        self.legs_to_win = legs_to_win
        self.legs = {p: 0 for p in self.players}
        self.leg_no = 0
        self.leg_starter = 0
        self.match_winner = None
        self.darts_thrown = {p: 0 for p in self.players}     # whole match, for averages
        self.leg_log = []                                    # finished legs (for the results file)
        self.saved_legs = []                                 # finished legs, dart by dart (see record)
        self._start_leg()

    # ---------------------------------------------------------------- per mode
    def initial(self, p):
        raise NotImplementedError

    def apply(self, st, label, pts, i):
        """Apply one dart to the player's state st (mutate). Return None, 'bust', 'win',
        'lose' (the other player wins) or 'over' (the turn stops here)."""
        raise NotImplementedError

    def tally(self, st):
        """The number a turn adds to in this mode (saved as the turn's "scored")."""
        raise NotImplementedError

    def options(self):
        """The mode's settings, saved with the game."""
        return {}

    def round_limit(self):
        return None

    def leg_winner_at_limit(self):
        return None

    def card(self, p):
        return "", ""

    def hint(self):
        return ""

    hint_label = "Checkout"          # the small heading over hint()
    hint_waiting = False             # show hint() in yellow instead of green

    def table(self):
        return None

    def role(self, p):
        """What the player is doing this innings ("BATTING"), or ""."""
        return ""

    def unit(self, p):
        """What card()'s big number counts, when it needs saying ("runs"), or ""."""
        return ""

    def chase(self, p):
        """The second innings line on p's card, shown large: (word, number, word), or None."""
        return None

    def turn_text(self):
        """What this turn is worth so far."""
        return str(sum(p for _, p in self.turn))

    def wickets(self):
        """Wickets down out of 10, or None in games without them."""
        return None

    @property
    def turn_over(self):
        """No more darts count this turn, even if fewer than 3 were thrown (besides a bust or a win)."""
        return False

    # ---------------------------------------------------------------- shared
    @property
    def player(self):
        return self.players[self.cur]

    def darts_this_leg(self, p):
        """Darts p has thrown in this leg, the current turn's included (misses and busts count)."""
        return self.leg_darts[p] + (len(self.turn) if p == self.player else 0)

    def _start_leg(self):
        self.state = {p: self.initial(p) for p in self.players}
        self.cur = self.leg_starter
        self.round = 1
        self.turn, self.bust, self.leg_winner = [], False, None
        self.history = []
        self.turn_log = []                  # this leg's finished turns, as saved
        self._used = 0                      # darts of this turn that count (none do after a bust / win)
        self.leg_darts = {p: 0 for p in self.players}
        self._counted = None
        self._ended_on_limit = False
        self._snap = copy.deepcopy(self.state[self.player])

    def _recompute(self):
        st = copy.deepcopy(self._snap)
        self.bust, self.leg_winner = False, None
        self._used = 0
        for i, (lab, pts) in enumerate(self.turn):
            self._used = i + 1
            r = self.apply(st, lab, pts, i)
            if r == "bust":
                st, self.bust = copy.deepcopy(self._snap), True
                break
            if r == "win":
                self.leg_winner = self.player
                break
            if r == "lose":
                self.leg_winner = next(p for p in self.players if p != self.player)
                break
            if r == "over":
                break
        self.state[self.player] = st
        self._count_leg()

    def _count_leg(self):
        """Keep the legs tally in step with leg_winner (a correction can take a win back)."""
        if self._counted == self.leg_winner:
            return
        if self._counted:
            self.legs[self._counted] -= 1
        if self.leg_winner:
            self.legs[self.leg_winner] += 1
        self._counted = self.leg_winner
        self.match_winner = next((p for p in self.players if self.legs[p] >= self.legs_to_win), None)

    def add_dart(self, label, pts):
        """Returns 'ok', 'bust', 'win' or 'turn_full'."""
        if self.leg_winner or self.bust or self.turn_over or len(self.turn) >= 3:
            return "turn_full"
        self.turn.append((label, pts))
        self._update()
        return "win" if self.leg_winner else "bust" if self.bust else "ok"

    def set_dart(self, i, label, pts):
        if self._ended_on_limit:
            return
        if 0 <= i < len(self.turn):
            self.turn[i] = (label, pts)
        elif i == len(self.turn) and i < 3:
            self.turn.append((label, pts))
        self._update()

    def correct_last(self, label, pts):
        self.set_dart(len(self.turn) - 1 if self.turn else 0, label, pts)

    def undo(self):
        if self.turn and not self._ended_on_limit:
            self.turn.pop()
            self._update()

    def _update(self):
        self._recompute()

    def next_player(self):
        """End the current turn. Returns True if the leg ended on the round limit."""
        if self.leg_winner:
            return False
        p = self.player
        self.turn_log += self._turn_rows()
        self.history.append((p, list(self.turn), self.bust))
        self.darts_thrown[p] += len(self.turn)
        self.leg_darts[p] += len(self.turn)
        self.turn, self.bust = [], False
        self.cur = (self.cur + 1) % len(self.players)
        if self.cur == self.leg_starter:
            self.round += 1
            lim = self.round_limit()
            if lim and self.round > lim:
                self.leg_winner = self.leg_winner_at_limit()
                self._ended_on_limit = True
                self._count_leg()
                self.cur = (self.cur - 1) % len(self.players)
                return True
        self._snap = copy.deepcopy(self.state[self.player])
        return False

    def next_leg(self):
        """After a leg is won: log it and set up the next one (the next player starts)."""
        w = self.leg_winner
        p = self.player
        self.saved_legs.append(self._leg_row())
        if self.turn:
            self.darts_thrown[p] += len(self.turn)
            self.leg_darts[p] += len(self.turn)
            self.history.append((p, list(self.turn), False))
            self.turn = []
        self._archive_leg()
        self.leg_log.append({"leg": len(self.leg_log) + 1, "winner": w,
                             "darts": dict(self.leg_darts), "turns": len(self.history)})
        self.leg_starter = (self.leg_starter + 1) % len(self.players)
        self._start_leg()

    def _archive_leg(self):
        pass

    # ---------------------------------------------------------------- saving every dart
    def _turn_rows(self):
        """The current turn as saved: a list of one, or empty if nothing was thrown."""
        darts = [lab or "MISS" for lab, _ in self.turn[:self._used]]
        if not darts:
            return []
        return [{"player": self.player, "darts": darts, "bust": self.bust,
                 "scored": self.tally(self.state[self.player]) - self.tally(self._snap)}]

    def _leg_row(self):
        return {"leg": len(self.saved_legs) + 1, "starter": self.players[self.leg_starter],
                "winner": self.leg_winner, "turns": self.turn_log + self._turn_rows()}

    def record(self):
        """The whole game so far, dart by dart, for gamelog.py. Worked out from the darts as they
        stand now, so corrections and undone darts are right. Each leg's turns, in order:
            {"player": "Dave", "darts": ["T20", "S5", "MISS"], "bust": False, "scored": 65}
        scored is what the turn was worth in this mode: points off in x01 (0 for a bust, and for
        darts before a double in), points in cricket and count up, numbers hit in around the clock,
        runs (batting) or wickets (bowling) in English cricket."""
        live = self._leg_row()
        return {"mode": self.name, "options": self.options(), "players": self.players,
                "legs_to_win": self.legs_to_win, "legs": self.legs, "winner": self.match_winner,
                "leg_list": self.saved_legs + ([live] if live["turns"] else [])}

    def summary(self):
        return {"mode": self.name, "players": self.players, "legs_to_win": self.legs_to_win,
                "legs": self.legs, "winner": self.match_winner, "leg_log": self.leg_log}


# ------------------------------------------------------------------------- x01
class X01(Game):
    def __init__(self, players, start=501, double_out=True, double_in=False, legs_to_win=1):
        self.start, self.double_out, self.double_in = start, double_out, double_in
        self.scored = {p: 0 for p in players}
        super().__init__(players, legs_to_win)
        self.name = f"{start}"

    def initial(self, p):
        return {"left": self.start, "in": not self.double_in}

    def tally(self, st):
        return self.start - st["left"]

    def options(self):
        return {"start": self.start, "double_out": self.double_out, "double_in": self.double_in}

    def apply(self, st, label, pts, i):
        num, mult = parse(label)
        if not st["in"]:
            if mult == 2:
                st["in"] = True
            else:
                return None
        new = st["left"] - pts
        finishing = mult == 2 or not self.double_out
        if new == 0 and finishing:
            st["left"] = 0
            return "win"
        if new < 0 or new == 0 or (self.double_out and new == 1):
            return "bust"
        st["left"] = new
        return None

    def card(self, p):
        darts = self.darts_thrown[p] + (len(self.turn) if p == self.player else 0)
        done = sum(t for pl, ds, b in self._all_turns() if pl == p and not b for t in [sum(x for _, x in ds)])
        avg = 3 * done / darts if darts else 0.0
        return str(self.state[p]["left"]), f"avg {avg:.1f}"

    def _all_turns(self):
        cur = [(self.player, self.turn, self.bust)]
        return [t for leg in getattr(self, "_old_turns", []) for t in leg] + self.history + cur

    def _archive_leg(self):
        self._old_turns = getattr(self, "_old_turns", []) + [list(self.history)]

    def hint(self):
        if self.bust:
            return ""
        st = self.state[self.player]
        if not st["in"]:
            return ""
        return shown(suggest(st["left"], 3 - len(self.turn), self.double_out))

    @property
    def mode_title(self):
        return f"{self.start}  {'double out' if self.double_out else 'straight out'}" + \
            ("  double in" if self.double_in else "")


# ---------------------------------------------------------------------- cricket
CRICKET = [20, 19, 18, 17, 16, 15, 25]


class Cricket(Game):
    name = "cricket"
    mode_title = "Cricket"

    def initial(self, p):
        return {"marks": {n: 0 for n in CRICKET}, "points": 0}

    def tally(self, st):
        return st["points"]

    def apply(self, st, label, pts, i):
        num, mult = parse(label)
        if num in CRICKET:
            for _ in range(mult):
                if st["marks"][num] < 3:
                    st["marks"][num] += 1
                elif any(self.state[o]["marks"][num] < 3 for o in self.players if o != self.player):
                    st["points"] += num
        others_pts = [self.state[o]["points"] for o in self.players if o != self.player]
        if all(v == 3 for v in st["marks"].values()) and all(st["points"] >= x for x in others_pts):
            return "win"
        return None

    def card(self, p):
        closed = sum(1 for v in self.state[p]["marks"].values() if v == 3)
        return str(self.state[p]["points"]), f"{closed}/7 closed"

    def table(self):
        rows = []
        for n in CRICKET:
            rows.append(("B" if n == 25 else str(n), [self.state[p]["marks"][n] for p in self.players],
                         all(self.state[p]["marks"][n] == 3 for p in self.players)))
        return rows


# --------------------------------------------------------------- English cricket
def _n(n, what):
    return f"{n} {what}" + ("" if n == 1 else "s")


class EnglishCricket(Game):
    """One bats, the other bowls, a turn each; after 10 wickets they swap. Most runs wins.
    Batting: everything over FREE in a turn is runs. Bowling: outer bull 1 wicket, bullseye 2.
    A batter's own bull scores nothing and costs them those wickets. The second batter wins as soon
    as they pass the first score; level scores are a draw, and nobody gets the leg."""
    name = "english cricket"
    FREE, ALL_OUT = 20, 10
    PLAYERS = 2

    def __init__(self, players, legs_to_win=1):
        if len(set(players)) != 2 or len(players) != 2:
            raise ValueError("English cricket needs two players")
        super().__init__(players, legs_to_win)

    def options(self):
        return {"runs_over": self.FREE, "wickets": self.ALL_OUT}

    def _start_leg(self):
        self.innings = 1
        super()._start_leg()

    def initial(self, p):
        # took: wickets taken bowling. own_out: wickets lost to their own bulls while batting.
        # before / pts: runs before this turn, and points thrown in it
        return {"runs": 0, "took": 0, "own_out": 0, "before": 0, "pts": 0}

    def tally(self, st):
        return st["runs"] + st["took"]

    @property
    def batter(self):
        return self.players[(self.leg_starter + self.innings - 1) % 2]

    @property
    def bowler(self):
        return self._other(self.batter)

    def _other(self, p):
        return self.players[1 - self.players.index(p)]

    def wickets(self):
        return min(self.ALL_OUT, self.state[self.batter]["own_out"] + self.state[self.bowler]["took"])

    @property
    def turn_over(self):
        return self.wickets() >= self.ALL_OUT

    @property
    def drawn(self):
        return self.innings == 2 and self.turn_over and not self.leg_winner

    def _needs(self):
        """Runs the second batter still needs to win."""
        return self.state[self.bowler]["runs"] + 1 - self.state[self.batter]["runs"]

    def apply(self, st, label, pts, i):
        num, mult = parse(label)
        batting = self.player == self.batter
        other = self.state[self._other(self.player)]
        if i == 0:
            st["before"], st["pts"] = st["runs"], 0
        if num == 25:
            down = st["own_out"] + other["took"] if batting else st["took"] + other["own_out"]
            st["own_out" if batting else "took"] += min(mult, self.ALL_OUT - down)
            if down + mult < self.ALL_OUT:
                return None
            if self.innings == 1:
                return "over"
            bat, bowl = (st, other) if batting else (other, st)
            if bat["runs"] == bowl["runs"]:
                return "over"                   # a draw
            return "lose" if batting else "win"  # passing the score would have won it already
        if batting:
            st["pts"] += pts
            st["runs"] = st["before"] + max(0, st["pts"] - self.FREE)
            if self.innings == 2 and st["runs"] > other["runs"]:
                return "win"
        return None

    def next_player(self):
        if self.drawn:
            self.next_leg()                     # nobody gets the leg: play another
            return False
        swap = self.innings == 1 and self.turn_over
        ended = super().next_player()
        if swap:
            self.innings = 2
            self.cur = self.players.index(self.batter)      # the new batter throws first
            self._snap = copy.deepcopy(self.state[self.player])
        return ended

    @property
    def mode_title(self):
        return f"English cricket - {'1st' if self.innings == 1 else '2nd'} innings"

    def role(self, p):
        return "BATTING" if p == self.batter else "BOWLING"

    def unit(self, p):
        n = int(self.card(p)[0])
        return ("run" if p == self.batter else "wicket") + ("" if n == 1 else "s")

    def card(self, p):
        if p == self.batter:
            if self.innings == 1 or self.leg_winner or self.drawn:
                small = _n(self.wickets(), "wicket") + " lost"
            else:
                small = f"needs {self._needs()} more to win"
            return str(self.state[p]["runs"]), small
        return str(self.wickets()), "bats next" if self.innings == 1 else f"made {_n(self.state[p]['runs'], 'run')}"

    def chase(self, p):
        if self.innings == 1:
            return None
        if p == self.bowler:
            n = self.state[p]["runs"]
            return "made", n, "run" if n == 1 else "runs"
        return None if self.leg_winner or self.drawn else ("needs", self._needs(), "more")

    def turn_text(self):
        now, was = self.state[self.player], self._snap
        if self.player == self.bowler:
            return _n(now["took"] - was["took"], "wicket")
        out = now["own_out"] - was["own_out"]
        return _n(now["runs"] - was["runs"], "run") + (f", {out} out" if out else "")

    @property
    def hint_label(self):
        if self.turn_over:
            return "Draw" if self.drawn else "All out"
        if self.player == self.bowler:
            return "Bowling"
        return "Total" if self.turn else "Batting"

    @property
    def hint_waiting(self):
        """Yellow until this turn's darts are worth runs."""
        return self.player == self.batter and not self.turn_over and self._pts() <= self.FREE

    def _pts(self):
        """Points the batter has thrown this turn (their bulls score nothing)."""
        return self.state[self.player]["pts"] if self.turn else 0

    def hint(self):
        if self.leg_winner:
            return ""
        if self.drawn:
            return "level, nobody gets the leg"
        if self.turn_over:
            return f"swap over, {self.state[self.batter]['runs'] + 1} to win"
        if self.player == self.bowler:
            return "OB = 1 wicket, BULL = 2" if len(self.turn) < 3 else ""
        if not self.turn:
            return f"{self.FREE} more, then it's runs"
        free = min(self._pts(), self.FREE)
        return f"{self._pts()} = {free} + {_n(self._pts() - free, 'run')}"


# --------------------------------------------------------------- around the clock
class AroundTheClock(Game):
    name = "around the clock"
    mode_title = "Around the clock"
    ORDER = list(range(1, 21)) + [25]

    def initial(self, p):
        return {"next": 0}

    def tally(self, st):
        return st["next"]

    def apply(self, st, label, pts, i):
        num, mult = parse(label)
        if st["next"] < len(self.ORDER) and num == self.ORDER[st["next"]]:
            st["next"] += 1
            if st["next"] == len(self.ORDER):
                return "win"
        return None

    def _target(self, p):
        n = self.state[p]["next"]
        return "done" if n >= len(self.ORDER) else ("Bull" if self.ORDER[n] == 25 else str(self.ORDER[n]))

    def card(self, p):
        return self._target(p), f"{self.state[p]['next']}/21 hit"

    def hint(self):
        return f"aim for {self._target(self.player)}"


# ------------------------------------------------------------------- count up
class CountUp(Game):
    name = "count up"
    ROUNDS = 8

    @property
    def mode_title(self):
        return f"Count up - round {min(self.round, self.ROUNDS)} of {self.ROUNDS}"

    def initial(self, p):
        return {"score": 0}

    def tally(self, st):
        return st["score"]

    def apply(self, st, label, pts, i):
        st["score"] += pts
        return None

    def round_limit(self):
        return self.ROUNDS

    def leg_winner_at_limit(self):
        return max(self.players, key=lambda p: self.state[p]["score"])

    def card(self, p):
        darts = self.darts_this_leg(p)
        avg = 3 * self.state[p]["score"] / darts if darts else 0.0
        return str(self.state[p]["score"]), f"avg {avg:.1f}"


MODES = [
    ("501", lambda pl, o: X01(pl, 501, o["double_out"], o["double_in"], o["legs"])),
    ("301", lambda pl, o: X01(pl, 301, o["double_out"], o["double_in"], o["legs"])),
    ("701", lambda pl, o: X01(pl, 701, o["double_out"], o["double_in"], o["legs"])),
    ("Cricket", lambda pl, o: Cricket(pl, o["legs"])),
    ("English cricket", lambda pl, o: EnglishCricket(pl, o["legs"])),
    ("Around the clock", lambda pl, o: AroundTheClock(pl, o["legs"])),
    ("Count up (8 rounds)", lambda pl, o: CountUp(pl, o["legs"])),
]


def checkout_hint(left, darts=3, double_out=True):
    """The checkout route for `left` as text ("T20 T20 DB"), or "" (see checkout.py)."""
    return " ".join(checkout(left, darts, double_out))
