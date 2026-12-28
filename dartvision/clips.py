"""Your own announcer sounds (Settings > Announcer sounds): WAV files named by what they say.

60.wav is a score, gameon.wav, gameshot.wav, bust.wav ... (KNOWN has them all). They're kept in the
sounds/ folder next to config.yaml, never in the repository, as ordinary 16-bit WAVs with the silence
at each end taken off, so every phone and the Pi can play them and nothing waits for a quiet tail.

Clips.pick(ev) says which clips make up one of the caller's calls (caller.TurnWatcher), or none when
one is missing: the computer voice then says the whole call.
"""
import hashlib
import json
import os
import re
import struct
import threading

import numpy as np

MAX_BYTES = 8_000_000               # one uploaded file
MAX_CLIPS = 500
QUIET = 10 ** (-50 / 20) * 32768    # below this counts as silence at the ends

# what three darts can score, and what one can
TOTALS = [n for n in range(181) if n not in (163, 166, 169, 172, 173, 175, 176, 178, 179)]
DARTS = sorted({n * m for n in range(21) for m in (1, 2, 3)} | {25, 50})
ORDINALS = {"1st": 1, "2nd": 2, "3rd": 3, **{f"{n}th": n for n in range(4, 21)}}
# file name (letters and digits only) -> the name it's kept under
KNOWN = {"gameon": "gameon", "gameshot": "gameshot", "gameshotmatch": "gameshotmatch",
         "bust": "bust", "busted": "bust", "yourequire": "yourequire", "require": "yourequire",
         "miss": "miss", "double": "double", "treble": "treble", "triple": "treble",
         "bullseye": "bullseye", "bull": "bullseye", "outerbull": "outerbull", "noscore": "0"}
CALLS = [("gameon", "Game on"), ("gameshot", "Game shot"), ("bust", "Bust"), ("yourequire", "You require..."),
         ("miss", "Miss"), ("double", "Double"), ("treble", "Treble"), ("bullseye", "Bullseye"),
         ("outerbull", "Outer bull")]             # the ones that can be recorded in Settings


def clip_name(filename):
    """The name a file is kept under: 'Game On.wav' -> 'gameon', '060.wav' -> '60'. '' if there's nothing in it."""
    stem = re.sub(r"\.[A-Za-z0-9]{1,4}$", "", os.path.basename(str(filename).replace("\\", "/")))
    s = re.sub(r"[^a-z0-9]", "", stem.lower())[:40]
    if s.isdigit():
        return str(int(s))
    return KNOWN.get(s, s)


# ------------------------------------------------------------------ reading WAV files
_ADAPT = (230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230)


def _ms_adpcm(data, ch, block, coefs):
    """Microsoft ADPCM (an old compressed WAV that phones and aplay often can't play) -> int16 samples."""
    out = []
    head = 7 * ch
    for at in range(0, len(data), block):
        b = data[at:at + block]
        if len(b) < head:
            break
        co = [coefs[i] for i in b[:ch]]
        delta, s1, s2 = (list(struct.unpack_from(f"<{ch}h", b, ch + 2 * ch * k)) for k in range(3))
        out += s2 + s1
        c = 0
        for byte in b[head:]:
            for nib in (byte >> 4, byte & 15):
                v = int((s1[c] * co[c][0] + s2[c] * co[c][1]) / 256) + (nib - 16 if nib > 7 else nib) * delta[c]
                v = max(-32768, min(32767, v))
                s2[c], s1[c] = s1[c], v
                delta[c] = max(16, _ADAPT[nib] * delta[c] // 256)
                out.append(v)
                c = (c + 1) % ch
    return np.array(out[:len(out) // ch * ch], dtype=np.int16)


def read_wav(raw):
    """A WAV file's bytes -> (int16 samples as frames x channels, sample rate). ValueError says what's wrong."""
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("it isn't a WAV file")
    fmt = data = None
    at = 12
    while at + 8 <= len(raw) and data is None:
        tag, size = raw[at:at + 4], struct.unpack_from("<I", raw, at + 4)[0]
        body = raw[at + 8:at + 8 + size]
        if tag == b"fmt ":
            fmt = body
        elif tag == b"data":
            data = body
        at += 8 + size + (size & 1)
    if fmt is None or len(fmt) < 16 or not data:
        raise ValueError("there's no sound in it")
    kind, ch, rate, _, block, bits = struct.unpack_from("<HHIIHH", fmt)
    if kind == 0xFFFE and len(fmt) >= 26:
        kind = struct.unpack_from("<H", fmt, 24)[0]
    if ch not in (1, 2) or not 4000 <= rate <= 192000:
        raise ValueError("it isn't a mono or stereo recording")
    if kind == 2 and bits == 4 and len(fmt) >= 22 and block > 7 * ch:
        n = struct.unpack_from("<H", fmt, 20)[0]
        coefs = [struct.unpack_from("<hh", fmt, 22 + 4 * i) for i in range(min(n, (len(fmt) - 22) // 4))]
        try:
            x = _ms_adpcm(data, ch, block, coefs)
        except (IndexError, struct.error):
            raise ValueError("the file is damaged") from None
    elif kind == 1 and bits in (8, 16, 24, 32):
        w = bits // 8
        b = np.frombuffer(data[:len(data) // (w * ch) * w * ch], dtype=np.uint8)
        if w == 1:
            x = (b.astype(np.int16) - 128) * 256
        else:                                   # the top two bytes of each sample
            x = np.ascontiguousarray(b.reshape(-1, w)[:, -2:]).view("<i2").ravel()
    elif kind == 3 and bits == 32:
        f = np.frombuffer(data[:len(data) // (4 * ch) * 4 * ch], dtype="<f4")
        x = (np.clip(np.nan_to_num(f), -1, 1) * 32767).astype(np.int16)
    else:
        raise ValueError("it's a kind of WAV dartvision can't read (save it as a normal 16-bit WAV)")
    if not len(x):
        raise ValueError("there's no sound in it")
    return x.reshape(-1, ch), rate


def tidy(raw):
    """Any WAV read_wav can read -> an ordinary 16-bit one with the silence at each end taken off."""
    x, rate = read_wav(raw)
    loud = np.flatnonzero(np.abs(x.astype(np.int32)).max(axis=1) > QUIET)
    if not len(loud):
        raise ValueError("it's silent")
    pad = int(rate * 0.03)
    x = x[max(0, loud[0] - pad):loud[-1] + pad]
    body, ch = x.astype("<i2").tobytes(), x.shape[1]
    return (b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, ch, rate, rate * ch * 2, ch * 2, 16)
            + b"data" + struct.pack("<I", len(body)) + body)


# ------------------------------------------------------------------ the sounds folder
class Clips:
    """The loaded clips, and the two Settings choices that go with them. Used by the game loop and the
    web server at once: have is replaced whole, never changed in place."""

    def __init__(self, folder="sounds", each_dart="segment"):
        self.folder = folder
        self.config_each = str(each_dart or "off").lower()
        self.lock = threading.Lock()
        self.have = self._look(folder)      # name -> short hash of the sound
        self.old = self._look(os.path.join(folder, "old"))      # what each was before its last change
        self.choice = {}
        try:
            with open(self._choices()) as f:
                d = json.load(f)
            self.choice = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            pass

    @classmethod
    def _look(cls, folder):
        out = {}
        for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if n.endswith(".wav") and clip_name(n) == n[:-4]:
                try:
                    with open(os.path.join(folder, n), "rb") as f:
                        out[n[:-4]] = cls._hash(f.read())
                except OSError:
                    pass
        return out

    @staticmethod
    def _hash(b):
        return hashlib.sha1(b).hexdigest()[:10]

    def _choices(self):
        return os.path.join(self.folder, "choices.json")

    # ---- Settings choices
    @property
    def on(self):
        """Playing your clips (once there are some), not only the computer voice."""
        return bool(self.have) and self.choice.get("announcer") != "computer"

    @property
    def each_dart(self):
        """segment ("Treble twenty") | points ("Sixty") | off. Until it's chosen in Settings: points when
        your clips are playing, because score clips cover it, else what config.yaml says."""
        return self.choice.get("each_dart") or ("points" if self.on else self.config_each)

    def choose(self, key, value):
        if value not in {"announcer": ("mine", "computer"), "each_dart": ("segment", "points", "off")}.get(key, ()):
            raise ValueError("not a choice")
        with self.lock:
            self._keep_choice(key, value)

    def _keep_choice(self, key, value):
        self.choice = {**self.choice, key: value}
        os.makedirs(self.folder, exist_ok=True)
        tmp = self._choices() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.choice, f)
        os.replace(tmp, self._choices())

    def _listed(self, key):
        r = self.choice.get(key)
        return set(r) if isinstance(r, list) else set()

    @property
    def recorded(self):
        """The clips recorded in Settings, not added as files."""
        return self._listed("recorded") & set(self.have)

    def _set_recorded(self, name, now, before):
        """Note whether a clip, and the one kept from before it, were recorded in Settings."""
        for key, yes in (("recorded", now), ("old_recorded", before)):
            was = self._listed(key)
            new = was | {name} if yes else was - {name}
            if new != was:
                self._keep_choice(key, sorted(new))

    # ---- files
    def path(self, name):
        return os.path.join(self.folder, name + ".wav")

    def _old_path(self, name):
        return os.path.join(self.folder, "old", name + ".wav")

    def _set_aside(self, name):
        """Keep the clip it has now as the old one, for undo()."""
        os.makedirs(os.path.join(self.folder, "old"), exist_ok=True)
        os.replace(self.path(name), self._old_path(name))
        self.old = {**self.old, name: self.have[name]}

    def add(self, filename, raw, recorded=False):
        """Keep one uploaded file. The clip it had with that name is set aside, for undo(). Returns its name.
        recorded: it was recorded in Settings, not added as a file."""
        name = clip_name(filename)
        if not name:
            raise ValueError("its name has no letters or numbers in it")
        wav = tidy(raw)
        with self.lock:
            had, was = name in self.have, name in self.recorded
            if not had and len(self.have) >= MAX_CLIPS:
                raise ValueError(f"there are {MAX_CLIPS} sounds already")
            new = self._hash(wav)
            if self.have.get(name) == new:
                return name                 # the same one again
            os.makedirs(self.folder, exist_ok=True)
            tmp = os.path.join(self.folder, name + ".tmp")
            with open(tmp, "wb") as f:
                f.write(wav)
            if had:
                self._set_aside(name)
            os.replace(tmp, self.path(name))
            self.have = {**self.have, name: new}
            self._set_recorded(name, recorded, was if had else name in self._listed("old_recorded"))
        return name

    def remove(self, name):
        """Take one clip out of use. It's set aside, for undo()."""
        with self.lock:
            if name not in self.have:
                raise ValueError("there's no sound to remove")
            was = name in self.recorded
            self._set_aside(name)
            self.have = {n: h for n, h in self.have.items() if n != name}
            self._set_recorded(name, False, was)

    def undo(self, name):
        """Put back the clip from before the last change. The one it replaces is set aside in its place."""
        with self.lock:
            if name not in self.old:
                raise ValueError("there's no old one to put back")
            now, before = self.have.get(name), self.old[name]
            was, will = name in self.recorded, name in self._listed("old_recorded")
            tmp = os.path.join(self.folder, name + ".tmp")
            os.replace(self._old_path(name), tmp)
            if now:
                self._set_aside(name)
            else:
                self.old = {n: h for n, h in self.old.items() if n != name}
            os.replace(tmp, self.path(name))
            self.have = {**self.have, name: before}
            self._set_recorded(name, will, was)

    def clear(self):
        """Remove every clip for good, old ones too (the Settings choices stay)."""
        with self.lock:
            gone = [self.path(n) for n in self.have] + [self._old_path(n) for n in self.old]
            self.have, self.old = {}, {}
            for p in gone:
                try:
                    os.remove(p)
                except FileNotFoundError:
                    pass
            for key in ("recorded", "old_recorded"):
                if key in self.choice:
                    self._keep_choice(key, [])

    def read(self, name):
        if name not in self.have:           # only names we listed ourselves, so no path tricks
            return None
        try:
            with open(self.path(name), "rb") as f:
                return f.read()
        except OSError:
            return None

    # ---- which clips say a call
    def leg_clip(self, leg):
        """The clip for winning leg number leg: 2nd.wav for the second, unless another leg has (or had) the
        same recording, else gameshot. People copy one "game shot and the first leg" over all three for the
        N01 program, so a shared one is only right for the first."""
        for name, n in ORDINALS.items():
            if n == leg and name in self.have:
                h = self.have[name]
                if n == 1 or not any(h in (self.have.get(o), self.old.get(o)) for o in ORDINALS if o != name):
                    return name
        return "gameshot"

    def _want(self, ev):
        k = ev["kind"]
        if k == "score":
            return [str(ev["total"])]
        if k == "dart":
            label = ev["label"] or "MISS"
            if label == "MISS" and "miss" in self.have:
                return ["miss"]
            if ev.get("style") == "points":
                from .games import parse
                num, mult = parse(label)
                return [str(num * mult)]
            if label in ("MISS", "DB", "SB"):
                return [{"MISS": "miss", "DB": "bullseye", "SB": "outerbull"}[label]]
            return {"D": ["double"], "T": ["treble"]}.get(label[0], []) + [label[1:]]
        if k == "require":
            return ["yourequire", str(ev["left"])]
        if k == "win":
            if ev["match"]:
                return ["gameshotmatch" if "gameshotmatch" in self.have else "gameshot"]
            return [self.leg_clip(ev.get("leg", 0))]
        return {"game_on": ["gameon"], "bust": ["bust"]}.get(k, [])

    def pick(self, ev):
        """The clips that say this call, in order, or [] to leave it to the computer voice."""
        want = self._want(ev) if self.on else []
        return want if all(n in self.have for n in want) else []

    # ---- the Announcer sounds screen
    @staticmethod
    def words(name):
        """What to say when recording a clip, which is also its title."""
        from .caller import number_words
        if name.isdigit():
            n = int(name)
            return "No score" if n == 0 else number_words(n).capitalize()
        if name in ORDINALS:
            return f"Game shot, and the {name} leg"
        if name == "gameshotmatch":
            return "Game shot, and the match"
        return dict(CALLS).get(name, name).replace("...", "")

    def summary(self):
        """{count, have, unused, missing: rows of {name, note, key, play: [clip, ...]}, ...}. play is what
        its Play button picks from (none when there's no sound); key is the clip a row can change, and all
        marks the row for the whole set of scores, which are in totals. versions, recorded and old say what
        there is for each clip, and words what each one says."""
        have, old, recorded = self.have, self.old, self.recorded
        rows, missing, unused = [], [], []

        def scores(title, nums, all_there, every):
            got = [str(n) for n in nums if str(n) in have]
            lost = [str(n) for n in nums if str(n) not in have]
            if not got:
                missing.append({"name": title, "note": "computer voice for now", "all": every})
                return
            few = ", ".join(lost[:6]) + (f" and {len(lost) - 6} more" if len(lost) > 6 else "")
            rows.append({"name": title, "note": f"missing {few}" if lost else all_there, "play": got, "all": every})

        def row(key, title):
            rows.append({"name": title, "note": "recorded by you" if key in recorded else f"{key}.wav",
                         "play": [key], "key": key})
        scores("Turn scores", TOTALS, "0 to 180, all there", True)
        scores("Each dart by its score", DARTS, "uses the same numbers, 0 to 60", False)
        legs = [n for n, i in ORDINALS.items() if n in have and self.leg_clip(i) == n]
        for n in legs:
            row(n, f"Winning the {n} leg")
        if "gameshotmatch" in have:
            row("gameshotmatch", "Winning the match")
        for key, title in CALLS:
            if key not in have:
                missing.append({"name": title, "note": "computer voice for now", "key": key})
                continue
            if key == "gameshot":
                title = ("Winning any other leg" if legs else "Winning a leg") + (
                    "" if "gameshotmatch" in have else ", or the match")
            row(key, title)
        used = {str(n) for n in TOTALS} | {k for k, _ in CALLS} | {"gameshotmatch", *legs}
        same = {}
        for n in have:
            if n in used:
                same.setdefault(have[n], n)
        for n in sorted((set(have) | set(old)) - used, key=lambda s: (not s.isdigit(), s.zfill(4))):
            twin = same.get(have.get(n))
            note = "removed" if n not in have else f"the same recording as {twin}" if twin else \
                "three darts can't score this" if n.isdigit() and int(n) <= 180 else \
                "a copy of another leg's sound" if n in ORDINALS else "no call uses this name"
            unused.append({"name": n, "note": note, "play": [n] if n in have else [], "key": n, "warn": bool(twin)})
        if "gameshotmatch" in old and "gameshotmatch" not in have:
            unused.append({"name": "gameshotmatch", "note": "removed", "play": [], "key": "gameshotmatch", "warn": False})
        names = used | set(have) | set(old)
        return {"count": len(have), "have": rows, "unused": unused, "missing": missing, "versions": have,
                "recorded": sorted(recorded), "old": sorted(old), "totals": TOTALS,
                "words": {n: self.words(n) for n in names}}
