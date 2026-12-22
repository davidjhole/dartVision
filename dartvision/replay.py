"""Try the scoring again on saved darts, without throwing them again:  python -m dartvision replay

Each dart goes through the same code as in a game (ThrowTracker), with the calibration that was in
use when it was thrown, and the result is compared with what it really was."""
import json
import os

import numpy as np

from .config import load_calibration
from .detect import ThrowTracker
from .recorder import iter_throws

NOTHING = "nothing"         # it wouldn't have noticed a dart
UNREAD = "?"                # it would have asked what the dart was


def _calibs(session, meta, cams):
    """The calibration each camera had for this throw."""
    out = {}
    for n in cams:
        H = (meta.get("calib") or {}).get(n)
        if H is not None:
            H = np.array(H, np.float64)
            out[n] = {"H": H, "H_inv": np.linalg.inv(H)}
        elif "calib" not in meta:                # older recordings: the one the session started with
            c = load_calibration(n, os.path.join(session, "calib"))
            if c:
                out[n] = c
    return out


def score(session, meta, before, after, det):
    """What the scoring makes of one saved throw now, e.g. "T20", UNREAD or NOTHING. None if its
    pictures or calibration are missing."""
    cams = [n for n in after if after[n] is not None and before.get(n) is not None]
    cals = _calibs(session, meta, cams)
    if not cals:
        return None
    tr = ThrowTracker(cals, det, {n: after[n].shape for n in cams})
    ev = tr.look_again({n: before[n] for n in cams}, {n: after[n] for n in cams})
    return ev["label"] if ev["type"] == "DART" else UNREAD if ev["type"] == "UNKNOWN" else NOTHING


def is_right(label, true):
    """FALSE is something that wasn't a dart: the right answer is to see nothing."""
    return label == (NOTHING if true == "FALSE" else true)


def run(sessions, det, each=None):
    """[{id, now, then, true}, ...] for every saved throw. then: what it read in the game."""
    rows = []
    for s in sessions:
        for d, meta, before, after in iter_throws(s):
            now = score(s, meta, before, after, det)
            if now is None:
                continue
            base = os.path.basename(os.path.normpath(s))
            name = os.path.basename(d)
            if base.startswith("session_"):      # the same name a dart has in the test set
                name = "throw_" + base[len("session_"):] + "_" + name[len("throw_"):]
            row = {"id": name, "now": now, "then": meta.get("label") or UNREAD, "true": meta.get("true_label")}
            rows.append(row)
            if each:
                each(row)
    return rows


def compare(rows, old):
    """(fixed, broken): the darts that are right now but weren't in old {id: label}, and the reverse."""
    both = [r for r in rows if r["true"] is not None and r["id"] in old]
    fixed = [r for r in both if is_right(r["now"], r["true"]) and not is_right(old[r["id"]], r["true"])]
    broken = [r for r in both if not is_right(r["now"], r["true"]) and is_right(old[r["id"]], r["true"])]
    return fixed, broken


def _line(r):
    what = "not a dart" if r["true"] == "FALSE" else r["true"]
    return f"{r['id']}: {r['now']:8s}" + (f" (really {what}, read {r['then']} in the game)" if what else "")


def main(sessions, det, save=None, against=None):
    old = None
    if against:
        with open(against) as f:
            old = json.load(f)["read"]

    def each(r):
        print("   " if r["true"] is None else "OK " if is_right(r["now"], r["true"]) else "XX ", _line(r), flush=True)
    rows = run(sessions, det, each)
    known = [r for r in rows if r["true"] is not None]
    if not known:
        print("No saved darts with a known score in", ", ".join(sessions))
        return rows
    n = sum(is_right(r["now"], r["true"]) for r in known)
    print(f"\nRight now: {n} of {len(known)} ({100 * n / len(known):.1f}%)")
    if any(os.path.basename(os.path.normpath(s)) == "testset" for s in sessions):
        print("(The test set has every dart it got wrong but only some it got right, so this is lower than in a game.)")
    for title, was in [("the game when they were thrown", {r["id"]: r["then"] for r in rows})] + \
            ([(against, old)] if old is not None else []):
        fixed, broken = compare(rows, was)
        print(f"Compared with {title}: {len(fixed)} fixed, {len(broken)} broken")
        for r in broken:
            print("  broken ", _line(r))
    if save:
        with open(save, "w") as f:
            json.dump({"settings": det, "read": {r["id"]: r["now"] for r in rows}}, f, indent=1)
        print("Saved to", save)
    return rows
