"""The darts caller: says the scores out loud, and flashes for a 180.

TurnWatcher looks at the game after every change, from whatever caused it (a camera, a key, the
phone), and returns what a caller would say: each dart as it lands ("Treble twenty"), each
finished turn's score ("One hundred and eighty!"), "Bust", "Game shot", and "Dave, you require
40" at the start of a turn on a finish.

Every call has a sound name as well as its words (sound_name(ev): "dart_T20", "score_140",
"bust" ...). Your own recorded announcer clips (clips.py) are played instead of the computer
voice, falling back to the words when there's no clip for a call.

Speaker says it out loud on this computer (macOS `say`, Linux / Pi `espeak-ng` or `espeak`,
Windows' built-in voice), one phrase at a time in the background. Through the Pi's HDMI the
sound comes out of the TV. The web page can also speak (phone / iPad / TV browser).
"""
import queue
import shutil
import subprocess
import sys
import threading

from .games import X01, CountUp, checkout_hint

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
         "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
         "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def number_words(n):
    """British style: 140 -> 'one hundred and forty', 26 -> 'twenty six'."""
    n = int(n)
    if n < 0:
        return "minus " + number_words(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ("" if rest == 0 else " and " + number_words(rest))
    return str(n)


def dart_words(label, style="segment"):
    """One dart: 'T20' -> 'Treble twenty' (style segment) or 'Sixty' (style points)."""
    if style == "points":
        from .games import parse
        num, mult = parse(label)
        pts = num * mult
        return "No score" if pts == 0 else number_words(pts)
    if label == "DB":
        return "Bullseye"
    if label == "SB":
        return "Outer bull"
    if not label or label == "MISS":
        return "Miss"
    n = number_words(label[1:])
    return {"T": "Treble ", "D": "Double ", "S": ""}[label[0]] + n


def _cap(w):
    return w[:1].upper() + w[1:]


def phrase(ev):
    """The words for one caller event."""
    k = ev["kind"]
    if k == "dart":
        return _cap(dart_words(ev["label"], ev.get("style", "segment")))
    if k == "game_on":
        return f"{ev['player']} to throw first. Game on!"
    if k == "score":
        t = ev["total"]
        if t == 180:
            return "One hundred and eighty!"
        if t == 0:
            return "No score"
        return _cap(number_words(t))
    if k == "bust":
        return "Bust"
    if k == "require":
        return f"{ev['player']}, you require {number_words(ev['left'])}"
    if k == "win":
        if ev.get("x01"):
            return "Game shot, and the match!" if ev["match"] else "Game shot, and the leg!"
        return f"{ev['player']} wins the match!" if ev["match"] else f"{ev['player']} wins the leg"
    return ""


def sound_name(ev):
    """A short fixed name for each call, so what was called can be told apart from its words:
    dart_T20 / dart_DB / dart_MISS (or points_60 in points style), score_140, no_score, bust,
    require_40, game_on, game_shot_leg, game_shot_match, win_leg, win_match."""
    k = ev["kind"]
    if k == "dart":
        if ev.get("style") == "points":
            from .games import parse
            num, mult = parse(ev["label"])
            return f"points_{num * mult}"
        return f"dart_{ev['label'] or 'MISS'}"
    if k == "score":
        return "no_score" if ev["total"] == 0 else f"score_{ev['total']}"
    if k == "require":
        return f"require_{ev['left']}"
    if k == "win":
        if ev.get("x01"):
            return "game_shot_match" if ev["match"] else "game_shot_leg"
        return "win_match" if ev["match"] else "win_leg"
    return k                     # game_on, bust


class TurnWatcher:
    """Turns game changes into caller events. Call observe(game) whenever something may have
    changed (cheap: once per frame is fine). Each thing is said once; a dart corrected after
    the call gets the new score called.

    each_dart: "segment" calls every dart as it lands ("Treble twenty"), "points" calls its
    score ("Sixty"), "off" only calls the turn totals. A dart that busts or wins isn't called
    on its own: "Bust" / "Game shot" covers it. Nor is the dart that ends a turn: the turn's score
    is called straight away, instead of waiting for that dart's own call to finish."""

    def __init__(self, each_dart="segment"):
        self.game = None
        self.each_dart = str(each_dart or "off").lower()

    def _reset(self, game):
        self.game = game
        self.called = {}         # turn key -> what was called for it
        self.dart_called = {}    # (turn key, dart index) -> the label called for it
        self.said = set()        # one-off keys: game on, require
        self.win_said = {}       # leg -> the winning turn's darts when "Game shot" was called
        self.seen_hist = 0
        self.leg = -1

    def _turn_event(self, game, player, darts, bust, won):
        total = sum(p for _, p in darts)
        if won:
            return None          # the win call covers it
        if bust:
            return {"kind": "bust", "player": player, "total": total}
        if isinstance(game, (X01, CountUp)):
            return {"kind": "score", "player": player, "total": total, "darts": len(darts),
                    "flash": total == 180 and len(darts) == 3}
        return None              # cricket / around the clock: no score call

    def _call(self, out, key, ev):
        sig = None if ev is None else (ev["kind"], ev.get("total"))
        if key in self.called and self.called[key] == sig:
            return
        self.called[key] = sig
        if ev is not None:
            out.append(ev)

    def observe(self, game):
        out = []
        if game is None:
            self.game = None
            return out
        if game is not self.game:
            self._reset(game)
        leg = len(game.leg_log)
        if leg != self.leg:      # a new leg: history starts again
            self.leg, self.seen_hist = leg, 0
            if not game.history and not game.turn:
                self._once(out, ("game_on", leg), {"kind": "game_on", "player": game.player})

        # turns that ended since last time (darts pulled before all three were thrown)
        while self.seen_hist < len(game.history):
            i = self.seen_hist
            p, darts, bust = game.history[i]
            key = (leg, i)
            if key not in self.called and darts:
                self._call(out, key, self._turn_event(game, p, darts, bust, False))
            self.seen_hist += 1

        key = (leg, len(game.history))
        if self.each_dart in ("segment", "points") and not getattr(game, "_ended_on_limit", False):
            self._dart_calls(out, game, key)
        done = len(game.turn) == 3 or game.bust or game.leg_winner
        if done and not getattr(game, "_ended_on_limit", False):
            self._call(out, key, self._turn_event(game, game.player, game.turn, game.bust,
                                                  bool(game.leg_winner)))
        if any(e["kind"] == "score" for e in out):
            out = [e for e in out if e["kind"] != "dart"]
        if game.leg_winner:
            if self.win_said.get(leg) != tuple(game.turn):
                # a new win, or a dart of the winning turn corrected (still a win): call it (again)
                self.win_said[leg] = tuple(game.turn)
                out.append({"kind": "win", "player": game.leg_winner, "match": bool(game.match_winner),
                            "x01": isinstance(game, X01), "leg": leg + 1})
        else:
            self.win_said.pop(leg, None)      # a correction took the win back: call it again if re-won
        if not game.leg_winner and not game.turn and isinstance(game, X01):
            st = game.state[game.player]
            if st["in"] and checkout_hint(st["left"], 3, game.double_out):
                self._once(out, ("require", key), {"kind": "require", "player": game.player,
                                                   "left": st["left"]})
        return out

    def _dart_calls(self, out, game, key):
        for i, (label, _pts) in enumerate(game.turn):
            last = i == len(game.turn) - 1
            if last and (game.bust or game.leg_winner):
                continue         # "Bust" / "Game shot" says it
            self._call_dart(out, key + (i,), {"kind": "dart", "player": game.player, "label": label,
                                              "n": i + 1, "style": self.each_dart})
        for i in range(len(game.turn), 3):        # undone darts: call them again if re-thrown
            self.dart_called.pop(key + (i,), None)

    def _call_dart(self, out, key, ev):
        if self.dart_called.get(key) == ev["label"]:
            return
        self.dart_called[key] = ev["label"]
        out.append(ev)

    def _once(self, out, key, ev):
        if key not in self.said:
            self.said.add(key)
            out.append(ev)


# ------------------------------------------------------------------ speaking on this computer
def find_engine(name="auto"):
    """The command that speaks on this computer, as a function text -> argv list, or None."""
    def say(t):
        return ["say", t]

    def espeak(binary):
        base = [binary, "-v", "en-gb", "-s", "150"]
        fn = lambda t: base + [t]      # noqa: E731
        fn.stream = base               # started once with no text, it says each line it's sent
        return fn

    def sapi(t):
        t = t.replace("'", "''")
        return ["powershell", "-NoProfile", "-Command",
                "Add-Type -AssemblyName System.Speech; "
                f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{t}')"]

    if name in ("off", "none", None, False):
        return None
    if name in ("say",) or (name == "auto" and sys.platform == "darwin" and shutil.which("say")):
        return say
    if name in ("sapi", "windows") or (name == "auto" and sys.platform.startswith("win")):
        return sapi
    if name in ("espeak", "espeak-ng", "auto"):
        for b in ("espeak-ng", "espeak"):
            if shutil.which(b):
                return espeak(b)
    return None


def find_player():
    """The command that plays a WAV file on this computer, as a function path -> argv list, or None."""
    if sys.platform.startswith("win"):
        return lambda p: ["powershell", "-NoProfile", "-Command",
                          "(New-Object Media.SoundPlayer '" + p.replace("'", "''") + "').PlaySync()"]
    for name, args in (("afplay", []), ("aplay", ["-q"]), ("pw-play", []), ("paplay", [])):
        if shutil.which(name):
            return lambda p: [name, *args, p]
    return None


def is_passing(sound):
    """True for a call that's soon out of date (one dart, "you require"): a newer call takes over from it.
    sound: its sound_name. The web page has the same rule (PASSING)."""
    return sound.startswith(("dart_", "points_", "require_"))


class Speaker:
    """Says phrases one at a time in a background thread, so the game never waits for it. A phrase
    can come with recorded clips to play instead; the words are said if they can't be played.

    espeak (Linux / Raspberry Pi) is kept running and sent each phrase as a line, so it doesn't
    have to start up (load its voice, open the sound card) for every call."""

    def __init__(self, engine="auto", runner=None, warm=True, player="auto"):
        self.cmd = find_engine(engine)
        self.play = None if engine in ("off", "none", None, False) else find_player() if player == "auto" else player
        self.runner = runner or self._run_program
        self.lock = threading.Lock()
        self.playing = None                 # the clip playing now (its process), if it's a passing call
        self.cut = False                    # it was stopped for a newer call
        self.passing = False                # the call being said now is a passing one
        self.stream = None if runner or not warm else getattr(self.cmd, "stream", None)
        self.proc = None
        self.mode = "warm" if self.stream else "start per call"
        self.clip_warned = False
        self.q = queue.Queue()
        if self.cmd or self.play:
            threading.Thread(target=self._run, daemon=True).start()

    @property
    def available(self):
        return self.cmd is not None

    def _run_program(self, argv):
        p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with self.lock:
            self.playing = p
            if self.cut:
                p.terminate()
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        finally:
            with self.lock:
                self.playing = None
        return p

    def say(self, text, clips=(), passing=False):
        """clips: WAV files that say it, played in order instead of the computer voice.
        passing: it's soon out of date (is_passing), so the next call takes over from it."""
        clips = list(clips) if self.play else []
        if not text or not (self.cmd or clips):
            return
        with self.lock:
            waiting = []
            while True:
                try:
                    waiting.append(self.q.get_nowait())
                except queue.Empty:
                    break
            for w in [w for w in waiting if not w[2]][-2:]:      # the scores still to be said
                self.q.put(w)
            self.q.put((text, clips, passing))
            if self.passing:
                self.cut = True
                if self.playing:
                    self.playing.terminate()

    def _send_warm(self, text):
        """Hand a line to the running espeak. False if it can't be (then start one per call)."""
        for _ in range(2):
            if self.proc is None or self.proc.poll() is not None:
                try:
                    self.proc = subprocess.Popen(self.stream, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                 stderr=subprocess.DEVNULL)
                except Exception:  # noqa
                    self.proc = None
                    return False
            try:
                self.proc.stdin.write((" ".join(text.split()) + "\n").encode())
                self.proc.stdin.flush()
                return True
            except Exception:  # noqa - it died (sound card gone?): start a new one once
                self.proc = None
        return False

    def _hush(self):
        """Let the running espeak finish its words and close, so a clip doesn't talk over it or find
        the sound card taken. The next spoken call starts it again."""
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.close()
            p.wait(timeout=10)
        except Exception:  # noqa
            p.kill()

    def _play_clips(self, clips):
        """True once they've been played (or some were: saying it all again would be worse)."""
        self._hush()
        for i, c in enumerate(clips):
            if self.cut:
                return True
            r = self.runner(self.play(c))
            if self.cut:
                return True
            if getattr(r, "returncode", 0):
                if not self.clip_warned:
                    print("voice: couldn't play an announcer sound on this computer - using the computer voice")
                    self.clip_warned = True
                return i > 0
        return True

    def _run(self):
        while True:
            t, clips, passing = self.q.get()
            with self.lock:                 # only a clip can be cut short
                self.passing, self.cut = passing and bool(clips), False
            try:
                if clips and self._play_clips(clips):
                    continue
            except Exception:  # noqa - say it instead
                pass
            with self.lock:
                self.passing = self.cut = False
            if not self.cmd:
                continue
            try:
                if self.stream and self._send_warm(t):
                    continue
                if self.stream:
                    self.stream, self.mode = None, "start per call"
                    print("voice: couldn't keep espeak running - starting it for each call instead")
                self.runner(self.cmd(t))
            except Exception:  # noqa - a missing or broken voice must never stop the game
                pass
