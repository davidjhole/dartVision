"""Save every throw (before/after frame from each camera) so detection can be
re-run and improved later without throwing again."""
import glob
import json
import os
import queue
import re
import shutil
import threading
import time

import cv2
import numpy as np

from .board import shown
from .config import calib_path, load_calibration

PNG_FAST = [cv2.IMWRITE_PNG_COMPRESSION, 1]     # bigger files, but several times quicker to write
JPG_GOOD = [cv2.IMWRITE_JPEG_QUALITY, 95]       # ~0.25 MB a picture instead of ~1.6 MB; re-running
                                                # detection on these scores the same as on PNGs


TESTSET = "testset"      # folder in recordings/ with the darts kept for good (see Recorder.keep)
RIGHT_EACH = 3           # darts read right kept for each score (T20, S5, MISS ...), so the mix is even


class Recorder:
    """meta.json is written straight away (labels are added to it later); the pictures are
    written on a background thread. Eight full-size PNGs per dart took a couple of seconds on a
    Raspberry Pi, and the score waited for them."""

    def __init__(self, root="recordings", calib_folder="calib", background=True, fmt="jpg", max_mb=2000,
                 testset_mb=1000):
        self.root = root
        self.calib_folder = calib_folder
        self.fmt = "png" if str(fmt).lower() == "png" else "jpg"
        self.max_bytes = int(float(max_mb) * 1e6) if max_mb else 0
        self.dir = os.path.join(root, time.strftime("session_%Y%m%d_%H%M%S"))
        os.makedirs(self.dir, exist_ok=True)
        self.testset = TestSet(os.path.join(root, TESTSET), testset_mb) if testset_mb else None
        if os.path.isdir(calib_folder):
            shutil.copytree(calib_folder, os.path.join(self.dir, "calib"), dirs_exist_ok=True)
        self.n = 0
        self.q = queue.Queue()
        self.background = background
        if background:
            self.q.put(("tidy",))
            threading.Thread(target=self._writer, daemon=True).start()
        else:
            self._tidy()

    def _tidy(self):
        """At the start: put the useful darts of earlier sessions in the test set, and only then
        delete recordings over the limit."""
        try:
            if self.testset:
                for s in sorted(glob.glob(os.path.join(self.root, "session_*")), reverse=True):
                    if os.path.abspath(s) != os.path.abspath(self.dir):
                        for t in sorted(glob.glob(os.path.join(s, "throw_*"))):
                            self.testset.add(t)
        except Exception as e:  # noqa - never stop the game for this
            print("recorder: couldn't update the test set:", e)
        self.cleanup()

    def keep(self, throw_dir):
        """This throw's true score is settled (its turn is over, or it was undone): add it to the
        test set if it's useful there. Done after its pictures are written."""
        if not self.testset or not throw_dir:
            return
        if self.background:
            self.q.put(("keep", throw_dir))
        else:
            self.testset.add(throw_dir)

    def save(self, before, after, event):
        d = os.path.join(self.dir, f"throw_{self.n:04d}")
        os.makedirs(d, exist_ok=True)
        meta = {k: v for k, v in event.items() if k not in ("before_raw",)}
        meta["time"] = time.strftime("%H:%M:%S")
        meta["calib"] = self._calib(after)
        with open(os.path.join(d, "meta.json"), "w") as f:
            json.dump(meta, f, indent=1, default=float)
        job = (d, dict(before), dict(after))       # the frames are copies: the game loop doesn't reuse them
        if self.background:
            if self.q.qsize() > 20:                # disk can't keep up: drop pictures, never the game
                print("recorder: falling behind, skipped saving the pictures for", os.path.basename(d))
            else:
                self.q.put(job)
        else:
            self._write(*job)
        self.n += 1
        return d

    def _calib(self, cams):
        """The calibration in use for this throw (it can be redone in the middle of a session)."""
        out = {}
        for n in cams:
            try:
                c = load_calibration(n, self.calib_folder)
            except (OSError, ValueError, KeyError):
                c = None
            if c:
                out[n] = c["H"].tolist()
        return out

    def flush(self, timeout=10.0):
        """Wait (up to timeout s) for the pictures still being written."""
        t0 = time.time()
        while self.background and self.q.unfinished_tasks and time.time() - t0 < timeout:
            time.sleep(0.02)

    def _writer(self):
        while True:
            job = self.q.get()
            try:
                if job[0] == "tidy":
                    self._tidy()
                elif job[0] == "keep":
                    self.testset.add(job[1])
                else:
                    self._write(*job)
            except Exception as e:  # noqa - a full disk mustn't stop the game
                print("recorder: couldn't save the pictures / test set:", e)
            finally:
                self.q.task_done()

    def _write(self, d, before, after):
        ext, params = (".png", PNG_FAST) if self.fmt == "png" else (".jpg", JPG_GOOD)
        for name in after:
            if name in before and before[name] is not None:
                cv2.imwrite(os.path.join(d, f"{name}_before{ext}"), before[name], params)
            cv2.imwrite(os.path.join(d, f"{name}_after{ext}"), after[name], params)
        if self.n % 10 == 0:
            self.cleanup()

    def cleanup(self):
        """Keep the recordings under max_mb. The darts you corrected, typed in or undid are the
        useful ones (the ones it got wrong), so they're kept longest: first the other throws go,
        oldest session first, then whole sessions, oldest first. This session is only trimmed if
        it alone is too big (keeping its last 20 throws)."""
        if not self.max_bytes:
            return
        try:
            me = os.path.abspath(self.dir)
            sessions = [d for d in sorted(glob.glob(os.path.join(self.root, "session_*")))]
            sizes = {d: _size(d) for d in sessions}
            total = sum(sizes.values())
            freed = []

            def drop(path, size):
                nonlocal total
                shutil.rmtree(path, ignore_errors=True)
                total -= size
                freed.append(os.path.relpath(path, self.root))

            old = [d for d in sessions if os.path.abspath(d) != me]
            for d in old:                                    # 1. throws nobody corrected
                for t in sorted(glob.glob(os.path.join(d, "throw_*"))):
                    if total <= self.max_bytes:
                        break
                    if not _useful(t):
                        drop(t, _size(t))
            for d in old:                                    # 2. whole sessions
                if total <= self.max_bytes:
                    break
                if os.path.isdir(d):
                    drop(d, _size(d))
            if total > self.max_bytes:                       # 3. this session's oldest throws
                mine = sorted(glob.glob(os.path.join(self.dir, "throw_*")))[:-20]
                for t in [t for t in mine if not _useful(t)] + [t for t in mine if _useful(t)]:
                    if total <= self.max_bytes:
                        break
                    drop(t, _size(t))
            if freed:
                print(f"recorder: recordings over {self.max_bytes / 1e6:.0f} MB - deleted the oldest: "
                      + ", ".join(freed[:5]) + (f" and {len(freed) - 5} more" if len(freed) > 5 else ""))
        except Exception as e:  # noqa
            print("recorder: couldn't tidy up old recordings:", e)


class TestSet:
    """The darts every change to the scoring is tried on (`replay`). They're never deleted to save
    space, unlike the sessions: every dart it got wrong, and up to RIGHT_EACH read right for each
    score, so a change that breaks what worked shows up too.

    When it's full (max_mb), darts it read right make room for ones it got wrong; when only wrong
    ones are left, no more are added."""

    def __init__(self, folder, max_mb=1000):
        self.dir = folder
        self.max_bytes = int(float(max_mb) * 1e6)
        self.sizes, self.right = {}, {}          # {folder name: bytes}, {folder name: score}
        self.full = False
        for d in sorted(glob.glob(os.path.join(folder, "throw_*"))):
            try:
                self._count(os.path.basename(d), _meta(d)[1])
            except (FileNotFoundError, ValueError, KeyError):    # spoilt when the power went: do it again
                shutil.rmtree(d, ignore_errors=True)
        for d in glob.glob(os.path.join(folder, "new_*")):
            shutil.rmtree(d, ignore_errors=True)

    def _count(self, name, meta):
        self.sizes[name] = _size(os.path.join(self.dir, name))
        if meta["true_label"] == meta.get("label"):
            self.right[name] = meta["true_label"]

    def add(self, throw_dir):
        """Copy a saved throw here if it's wanted. True if it was added."""
        name = "throw_" + os.path.basename(os.path.dirname(throw_dir)).replace("session_", "") \
            + "_" + os.path.basename(throw_dir).replace("throw_", "")
        if name in self.sizes:
            return False
        try:
            meta = _meta(throw_dir)[1]
        except (OSError, ValueError):
            return False
        true = meta.get("true_label")
        pics = glob.glob(os.path.join(throw_dir, "*_after.*"))
        if true is None or not pics:
            return False                         # nobody said what it was, or no pictures
        right = true == meta.get("label")
        if right and list(self.right.values()).count(true) >= RIGHT_EACH:
            return False
        size = _size(throw_dir)
        if not self._room(size, right):
            return False
        if "calib" not in meta:                  # saved by an older version: the session's calibration
            cals = {n: load_calibration(n, os.path.join(os.path.dirname(throw_dir), "calib"))
                    for n in {os.path.basename(p).rsplit("_", 1)[0] for p in pics}}
            meta["calib"] = {n: c["H"].tolist() for n, c in cals.items() if c}
        tmp, final = os.path.join(self.dir, "new_" + name), os.path.join(self.dir, name)
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        for p in glob.glob(os.path.join(throw_dir, "*_before.*")) + pics:
            to = os.path.join(tmp, os.path.basename(p))
            try:
                os.link(p, to)                   # the same file under a second name: instant, no extra
            except OSError:                      # space, and it stays when the session is deleted
                shutil.copyfile(p, to)
        with open(os.path.join(tmp, "meta.json"), "w") as f:
            json.dump(meta, f, indent=1, default=float)
        os.rename(tmp, final)
        self._count(name, meta)
        return True

    def _room(self, size, right):
        while sum(self.sizes.values()) + size > self.max_bytes:
            if right or not self.right:
                if not right and not self.full:
                    self.full = True
                    print(f"recorder: the test set is full ({self.max_bytes / 1e6:.0f} MB of darts it got wrong) "
                          "- raise record: testset_mb: to keep more")
                return False
            # the score with the most right darts gives one up
            scores = list(self.right.values())
            name = max(self.right, key=lambda n: scores.count(self.right[n]))
            shutil.rmtree(os.path.join(self.dir, name), ignore_errors=True)
            del self.sizes[name], self.right[name]
        return True


def _useful(throw_dir):
    """A throw it got wrong or couldn't read (you corrected, typed in or undid it)."""
    try:
        with open(os.path.join(throw_dir, "meta.json")) as f:
            m = json.load(f)
        return m.get("label_source") in ("corrected", "entered", "undone") or m.get("type") == "UNKNOWN"
    except Exception:  # noqa
        return False


def _size(path):
    t = 0
    for dp, _, files in os.walk(path):
        for f in files:
            try:
                t += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return t


def _pic(d, name):
    for ext in (".jpg", ".png"):
        p = os.path.join(d, name + ext)
        if os.path.exists(p):
            return cv2.imread(p)
    return None


def iter_throws(session):
    for d in sorted(glob.glob(os.path.join(session, "throw_*"))):
        with open(os.path.join(d, "meta.json")) as f:
            meta = json.load(f)
        cams = sorted({os.path.basename(p).rsplit("_", 1)[0] for p in glob.glob(os.path.join(d, "*_after.*"))})
        if not cams:
            continue                        # pictures not saved (recordings: unknown) or tidied away
        before = {c: _pic(d, f"{c}_before") for c in cams}
        after = {c: _pic(d, f"{c}_after") for c in cams}
        yield d, meta, before, after


def _meta(throw_dir):
    p = os.path.join(throw_dir, "meta.json")
    with open(p) as f:
        return p, json.load(f)


def _quiet_missing(fn):
    """Labelling a throw whose folder was tidied away (recording size limit) does nothing."""
    def wrap(throw_dir, *a, **k):
        try:
            return fn(throw_dir, *a, **k)
        except FileNotFoundError:
            return None
    wrap.__doc__ = fn.__doc__
    return wrap


@_quiet_missing
def set_label(throw_dir, label, source="manual"):
    """Store the true score for a throw. source: corrected / accepted / entered /
    undone (a false detection) / manual (from the label command)."""
    p, meta = _meta(throw_dir)
    meta["true_label"] = label
    meta["label_source"] = source
    with open(p, "w") as f:
        json.dump(meta, f, indent=1, default=float)


@_quiet_missing
def accept_if_unlabelled(throw_dir):
    """A dart nobody corrected before the turn ended is taken as correct."""
    p, meta = _meta(throw_dir)
    if "true_label" not in meta and meta.get("label"):
        set_label(throw_dir, meta["label"], "accepted")


# ------------------------------------------------------------------ accuracy read-out (Settings)
_SESSION = re.compile(r"^session_\d{8}_\d{6}$")
_THROW = re.compile(r"^throw_\d{4}$")
_TEST_THROW = re.compile(r"^throw_\d{8}_\d{6}_\d{4}$")
_CAM = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MISREAD = ("corrected", "entered", "undone")


def _count(rows):
    """Totals for some throws' meta (labelled while playing; nothing is re-run)."""
    c = {"saved": len(rows), "right": 0, "corrected": 0, "entered": 0, "false": 0, "unread": 0}
    for m in rows:
        src, true = m.get("label_source"), m.get("true_label")
        if src == "undone" or true == "FALSE":
            c["false"] += 1
        elif src == "entered":
            c["entered"] += 1
        elif src == "corrected" and true != m.get("label"):
            c["corrected"] += 1
        elif true is not None and true == m.get("label"):
            c["right"] += 1
        elif m.get("type") == "UNKNOWN":
            c["unread"] += 1
    c["judged"] = c["right"] + c["corrected"] + c["entered"] + c["false"]
    c["pct"] = round(100 * c["right"] / c["judged"], 1) if c["judged"] else None
    return c


def accuracy(root, current=None, limit=40):
    """How well it has been reading darts, from the saved throws' labels: this session, all saved
    sessions, and the darts it got wrong (newest first) with which cameras have pictures."""
    sessions = sorted((d for d in glob.glob(os.path.join(root, "session_*"))
                       if _SESSION.match(os.path.basename(d))), reverse=True)
    rows, wrong = {}, []
    for s in sessions:
        name = os.path.basename(s)
        rows[name] = []
        for t in sorted(glob.glob(os.path.join(s, "throw_*")), reverse=True):
            try:
                with open(os.path.join(t, "meta.json")) as f:
                    m = json.load(f)
            except (OSError, ValueError):
                continue
            rows[name].append(m)
            src = m.get("label_source")
            misread = (src in MISREAD and not (src == "corrected" and m.get("true_label") == m.get("label"))
                       or (m.get("type") == "UNKNOWN" and "true_label" not in m))
            if len(wrong) < limit and misread:
                pics = sorted({os.path.basename(p).rsplit("_", 1)[0]
                               for p in glob.glob(os.path.join(t, "*_after.*"))})
                tips = {n: r.get("tip_px") for n, r in (m.get("cams") or {}).items()
                        if isinstance(r, dict) and r.get("ok")}
                lines = {n: r["line_mm"] for n, r in (m.get("cams") or {}).items()
                         if isinstance(r, dict) and r.get("ok") and r.get("line_mm")}
                wrong.append({"lines": lines, "pos": m.get("pos_mm"), "id": f"{name}/{os.path.basename(t)}", "session": name, "time": m.get("time", ""),
                              "read": shown(m.get("label") or "?"), "true": shown(m.get("true_label") or "") or None,
                              "source": m.get("label_source") or "unread", "cams": pics, "tips": tips})
    cur = os.path.basename(current) if current else None
    return {"session": cur, "this": _count(rows.get(cur, [])) if cur else None,
            "all": _count([m for r in rows.values() for m in r]), "sessions": len(sessions),
            "wrong": wrong}


def _throw_dir(root, throw_id, cam):
    """A saved throw's folder, or None. Names are checked, so a request can't reach outside the
    recordings folder."""
    parts = str(throw_id).split("/")
    if len(parts) != 2 or not _CAM.match(str(cam)):
        return None
    if not (_SESSION.match(parts[0]) and _THROW.match(parts[1])
            or parts[0] == TESTSET and _TEST_THROW.match(parts[1])):
        return None
    return os.path.join(root, *parts)


def wires(root, throw_id, cam):
    """Where a camera's calibration put the board's wires when this dart was thrown, as lines in
    its picture. None if that isn't known."""
    from .calibrate import wire_lines
    d = _throw_dir(root, throw_id, cam)
    if d is None:
        return None
    try:
        H = (_meta(d)[1].get("calib") or {}).get(cam)
        if H is None:                       # saved by an older version: the one the session started with
            if not os.path.exists(calib_path(cam, os.path.join(os.path.dirname(d), "calib"))):
                return None
            H = load_calibration(cam, os.path.join(os.path.dirname(d), "calib"))["H"]
        return wire_lines(np.array(H, np.float64))
    except (OSError, ValueError, KeyError):
        return None


def picture(root, throw_id, cam, which="after"):
    """(bytes, content type) of one saved picture, or None."""
    d = _throw_dir(root, throw_id, cam)
    if d is None or which not in ("before", "after"):
        return None
    for ext, ctype in ((".jpg", "image/jpeg"), (".png", "image/png")):
        p = os.path.join(d, f"{cam}_{which}{ext}")
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read(), ctype
    return None
