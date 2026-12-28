"""What dartvision has saved and the space it takes (Settings > Storage). Only looks: nothing here
changes or deletes anything.

summary() is the whole screen except the darts inside a session, which throws() gives when one is opened.
"""
import json
import os
import re
import shutil
import sys
import time

from .board import shown

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SESSION = re.compile(r"^session_\d{8}_\d{6}$")
_STAMP = re.compile(r"(\d{8})_(\d{6})")
_program = {}                       # the program's own size: it doesn't change while running


def _files(path, skip=()):
    """Every file under path (or path itself) as os.stat results, leaving out the folders / files in skip."""
    try:
        if os.path.realpath(path) in skip:
            return
        if not os.path.isdir(path) or os.path.islink(path):
            yield os.lstat(path)
            return
        names = os.listdir(path)
    except OSError:                 # deleted while we were looking
        return
    for n in names:
        yield from _files(os.path.join(path, n), skip)


def _names(path):
    try:
        return sorted(os.listdir(path))
    except OSError:
        return []


def _json(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _when(name, path):
    """When something was saved, as text that sorts: from its name if that has it, else the file's date."""
    m = _STAMP.search(name)
    try:
        t = time.strptime("".join(m.groups()), "%Y%m%d%H%M%S") if m else time.localtime(os.path.getmtime(path))
    except (OSError, ValueError):
        return ""
    return time.strftime("%Y-%m-%dT%H:%M:%S", t)


def _dart(meta):
    """'T20', 'corrected' ... from a throw's meta.json."""
    true = meta.get("true_label")
    if true == "FALSE":
        return "not a dart (undone)"
    return shown(true or meta.get("label") or "") or "couldn't read it"


def _game(d):
    who = ", ".join(str(p) for p in d.get("players") or [])
    n = sum(len(t.get("darts") or []) for g in d.get("leg_list") or [] for t in g.get("turns") or [])
    return f"{d.get('mode', 'game')}: {who} ({n} dart{'' if n == 1 else 's'})" if d else "couldn't open it"


class _Kind:
    def __init__(self, key, name, note, limit_mb=0):
        self.row = {"key": key, "name": name, "note": note, "bytes": 0, "disk": 0,
                    "limit": int(float(limit_mb or 0) * 1e6), "items": []}

    def add(self, seen, path, title="", detail="", sessions=False, skip=()):
        """One line in the list. bytes counts every file; disk leaves out one already counted under
        another name (the test set shares its pictures with the session they came from)."""
        size = 0
        for st in _files(path, skip):
            size += st.st_size
            if (st.st_dev, st.st_ino) not in seen:
                seen.add((st.st_dev, st.st_ino))
                self.row["disk"] += st.st_size
        name = os.path.basename(path)
        self.row["bytes"] += size
        self.row["items"].append({"file": name, "title": title, "detail": detail, "bytes": size,
                                  "when": _when(name, path), "open": sessions})


def summary(rec_root="recordings", config="config.yaml", calib="calib", max_mb=0, testset_mb=0, root=ROOT,
            sounds="sounds"):
    """{"disk": {total, free}, "card": what to call the disk, "kinds": [{key, name, note, bytes, limit,
    items: [...]}]}. Sizes are in bytes; limit is 0 when there isn't one."""
    seen = set()
    pics = _Kind("pictures", "Throw pictures", "", max_mb)
    test = _Kind("testset", "Test set", "", testset_mb)
    games = _Kind("games", "Games", "")
    legs = _Kind("results", "Leg results", "Who won each leg and match. Kept for good.")
    setup = _Kind("setup", "Calibration and settings", "Kept for good.")
    voice = _Kind("sounds", "Announcer sounds", "Kept until you remove them in Settings > Announcer sounds.")
    other = _Kind("other", "Other files in recordings", "Small lists, and files dartvision doesn't use.")
    darts = 0
    for n in _names(rec_root):
        p = os.path.join(rec_root, n)
        if _SESSION.match(n):
            k = sum(t.startswith("throw_") for t in _names(p))
            darts += k
            pics.add(seen, p, detail=f"{k} dart{'' if k == 1 else 's'}", sessions=True)
        elif n == "testset":
            for t in _names(p):
                if t == "tests.json":            # Settings > Test the scoring: a small list of results
                    other.add(seen, os.path.join(p, t), title="Scoring test results")
                    continue
                test.add(seen, os.path.join(p, t), detail=_dart(_json(os.path.join(p, t, "meta.json"))))
        elif n == "games":
            for g in _names(p):
                games.add(seen, os.path.join(p, g), detail=_game(_json(os.path.join(p, g))))
        elif n == "results.jsonl":
            legs.add(seen, p, title="Every leg and match")
        else:
            other.add(seen, p, title=n)
    n = sum(x.endswith(".wav") for x in _names(sounds))
    if n:
        voice.add(seen, sounds, title=f"{n} sound{'' if n == 1 else 's'}")
    if os.path.exists(config):
        setup.add(seen, config, title="Settings")
    for n in _names(calib):
        old = n.endswith(".old")
        setup.add(seen, os.path.join(calib, n),
                  title=("Old calibration, " if old else "Calibration, ") + n.split(".")[0])

    def count(k, one):
        n = len(k.row["items"])
        return f"{n} {one}{'' if n == 1 else 's'}"
    pics.row["note"] = f"{count(pics, 'session')}, {darts} dart{'' if darts == 1 else 's'}." + (
        " Oldest deleted automatically." if max_mb else "")
    test.row["note"] = f"{count(test, 'dart')}, kept for good."
    games.row["note"] = f"{count(games, 'game')}, every dart. Kept for good."
    kinds = [k.row for k in (pics, test, games, legs, voice, setup, other)
             if k.row["items"] or k in (pics, games)]
    kinds.append(_program_kind(root, (rec_root, config, calib, sounds)))
    du = shutil.disk_usage(rec_root if os.path.isdir(rec_root) else ".")
    return {"disk": {"total": du.total, "free": du.free},
            "card": "SD card" if sys.platform.startswith("linux") else "disk", "kinds": kinds}


_PARTS = {".venv": "Python and the packages it needs", "venv": "Python and the packages it needs",
          ".git": "Update history", "dartvision": "The program itself", "hardware": "3D models and wiring",
          "tests": "Tests", "secure": "Certificate for the recording page"}


def _program_kind(root, data):
    if root not in _program:
        skip = {os.path.realpath(p) for p in data}
        k, seen = _Kind("program", "The dartvision program", "The app and what it needs to run."), set()
        for n in _names(root):
            if os.path.realpath(os.path.join(root, n)) not in skip:
                k.add(seen, os.path.join(root, n), title=_PARTS.get(n, n), skip=skip)
        _program[root] = k.row
    return _program[root]


def throws(rec_root, session):
    """The darts saved in one session, newest first, or None if there's no such session. The name is
    checked, so a request can't reach outside the recordings folder."""
    if not _SESSION.match(str(session)) or not os.path.isdir(os.path.join(rec_root, session)):
        return None
    out = []
    for n in reversed(_names(os.path.join(rec_root, session))):
        p = os.path.join(rec_root, session, n)
        size = sum(st.st_size for st in _files(p))
        if n.startswith("throw_") and n[6:].isdigit():
            m = _json(os.path.join(p, "meta.json"))
            out.append({"title": f"Dart {int(n[6:]) + 1}: {_dart(m)}", "detail": str(m.get("time", ""))[:5], "bytes": size})
        else:
            out.append({"title": "Calibration used" if n == "calib" else n, "detail": "", "bytes": size})
    return out
