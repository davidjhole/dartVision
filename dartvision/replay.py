"""Try the scoring again on saved darts, without throwing them again:  python -m dartvision replay

Each dart goes through the same code as in a game (ThrowTracker), with the calibration that was in
use when it was thrown, and the result is compared with what it really was."""
import glob
import json
import os
import threading
import time

import numpy as np

from .board import shown as as_shown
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


def look(session, meta, before, after, det):
    """What the scoring makes of one saved throw now: (label, {camera: tip in its picture}). label is
    e.g. "T20", UNREAD or NOTHING. None if its pictures or calibration are missing."""
    cams = [n for n in after if after[n] is not None and before.get(n) is not None]
    cals = _calibs(session, meta, cams)
    if not cals:
        return None
    tr = ThrowTracker(cals, det, {n: after[n].shape for n in cams})
    ev = tr.look_again({n: before[n] for n in cams}, {n: after[n] for n in cams})
    label = ev["label"] if ev["type"] == "DART" else UNREAD if ev["type"] == "UNKNOWN" else NOTHING
    return label, {n: [round(float(v), 1) for v in r["tip_px"]]
                   for n, r in (ev.get("cams") or {}).items() if r.get("ok") and r.get("tip_px")}


def is_right(label, true):
    """FALSE is something that wasn't a dart: the right answer is to see nothing."""
    return label == (NOTHING if true == "FALSE" else true)


def run(sessions, det, each=None):
    """[{id, now, then, true, tips}, ...] for every saved throw. then: what it read in the game.
    each(row) is called after every one."""
    rows = []
    for s in sessions:
        for d, meta, before, after in iter_throws(s):
            got = look(s, meta, before, after, det)
            if got is None:
                continue
            base = os.path.basename(os.path.normpath(s))
            name = os.path.basename(d)
            if base.startswith("session_"):      # the same name a dart has in the test set
                name = "throw_" + base[len("session_"):] + "_" + name[len("throw_"):]
            row = {"id": name, "now": got[0], "then": meta.get("label") or UNREAD, "true": meta.get("true_label"),
                   "tips": got[1]}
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


class _Stopped(Exception):
    pass


class ScoringTest:
    """Settings > Test the scoring: scores the test set again in the background, and remembers how
    each version did (in the test set's folder)."""
    KEEP = 12                    # tests remembered
    SHOWN = 5                    # ... and shown on the page

    def __init__(self, folder, det, version):
        self.folder, self.det, self.version = folder, dict(det), version
        self.path = os.path.join(folder, "tests.json")
        self.lock = threading.Lock()
        self.running = self._stop = False
        self.done = self.right = self.total = 0
        self.began, self.error = 0.0, ""
        self._result = None

    def start(self):
        with self.lock:
            if self.running:
                return False
            self.total = len(glob.glob(os.path.join(self.folder, "throw_*")))
            self.done = self.right = 0
            self.error, self._stop = "", False
            if not self.total:
                return False
            self.running, self.began = True, time.monotonic()
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def stop(self):
        """Give up (Stop, or a game is starting). The last finished test stays."""
        self._stop = True

    def _run(self):
        def each(row):
            self.done += 1
            self.right += is_right(row["now"], row["true"])
            if self._stop:
                raise _Stopped
        try:
            rows = run([self.folder], self.det, each)
            if not rows:
                raise ValueError("the saved darts have no pictures or calibration")
            tests = self._tests()
            # testing the same version again replaces its result
            tests = [t for t in tests if (t["version"], t["settings"]) != (self.version, self.det)]
            for t in tests:
                t.pop("tips", None)              # only the newest test's pictures are shown
            tests.append({"version": self.version, "settings": self.det, "time": time.strftime("%Y-%m-%d %H:%M"),
                          "read": {r["id"]: r["now"] for r in rows}, "tips": {r["id"]: r["tips"] for r in rows}})
            tmp = self.path + ".new"
            with open(tmp, "w") as f:
                json.dump(tests[-self.KEEP:], f)
            os.replace(tmp, self.path)
            print(f"scoring test: {self.right} of {len(rows)} saved darts right")
        except _Stopped:
            pass
        except Exception as e:  # noqa - shown on the page; mustn't stop the game
            self.error = f"The test didn't finish: {e}"
            print("scoring test:", e)
        finally:
            self._result = None
            self.running = False

    def _tests(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _darts(self):
        """{id: {true, then, cams}} of the darts in the test set now."""
        out = {}
        for d in glob.glob(os.path.join(self.folder, "throw_*")):
            try:
                with open(os.path.join(d, "meta.json")) as f:
                    m = json.load(f)
            except (OSError, ValueError):
                continue
            out[os.path.basename(d)] = {
                "true": m.get("true_label"), "then": m.get("label") or UNREAD,
                "cams": sorted(os.path.basename(p).rsplit("_", 1)[0] for p in glob.glob(os.path.join(d, "*_after.*")))}
        return out

    def result(self):
        """The newest finished test, compared with the last one of a different version (or, if there
        isn't one, with what was read in the game). None if there hasn't been a test."""
        tests, darts = self._tests(), self._darts()
        if not tests:
            return None
        new, older = tests[-1], tests[:-1]
        rows = [{"id": i, "now": now, "tips": new.get("tips", {}).get(i, {}), **darts[i]}
                for i, now in sorted(new["read"].items(), reverse=True) if i in darts]
        old = older[-1]["read"] if older else {r["id"]: r["then"] for r in rows}
        fixed, broken = ([r["id"] for r in x] for x in compare(rows, old))
        for r in rows:
            r["was"] = old.get(r["id"], r["then"])
            r["is"] = "broken" if r["id"] in broken else "fixed" if r["id"] in fixed else \
                "right" if is_right(r["now"], r["true"]) else "wrong"
        # the test set grows (mostly with darts it got wrong), so versions are only compared on
        # the darts that every test shown had
        shown = tests[-self.SHOWN:]
        same = [r for r in rows if all(r["id"] in t["read"] for t in shown)]

        def pct(read):
            return round(100 * sum(is_right(read[r["id"]], r["true"]) for r in same) / len(same), 1)
        over = [{"name": "In the game", "pct": pct({r["id"]: r["then"] for r in same})}] + \
            [{"name": t["version"].split(" ")[0], "pct": pct(t["read"])} for t in shown] if same else []
        return {"version": new["version"].split(" ")[0], "time": new["time"], "total": len(rows),
                "right": sum(is_right(r["now"], r["true"]) for r in rows),
                "fixed": len(fixed), "broken": len(broken),
                "since": older[-1]["version"].split(" ")[0] if older else "the game",
                "over": over, "same": len(same), "darts": [{**r, **{k: as_shown(r[k] or "") for k in ("true", "now", "was", "then")}}
                          for r in rows if r["is"] != "right"]}

    def state(self):
        """What the page shows."""
        out = {"running": self.running, "error": self.error, "saved": self.total}
        if self.running:
            took = time.monotonic() - self.began
            left = took / self.done * (self.total - self.done) if self.done >= 3 else None
            return {**out, "done": self.done, "right": self.right, "total": self.total,
                    "left_s": None if left is None else round(left)}
        out["saved"] = len(glob.glob(os.path.join(self.folder, "throw_*")))
        if self._result is None:
            self._result = self.result() or {}
        return {**out, "result": self._result or None}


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
