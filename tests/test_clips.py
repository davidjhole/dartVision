"""Your own announcer sounds: python -m pytest tests/test_clips.py"""
import json
import os
import shutil
import socket
import ssl
import struct
import sys
import threading
import types
import urllib.error
import urllib.request

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision import secure, storage, web  # noqa: E402
from dartvision.caller import Speaker, TurnWatcher  # noqa: E402
from dartvision.clips import Clips, clip_name, read_wav, tidy  # noqa: E402
from dartvision.games import X01  # noqa: E402


def wav(tone=440, secs=0.2, quiet=0.0, rate=8000, ch=1, bits=16, kind=1):
    t = np.arange(int(rate * secs)) / rate
    x = np.concatenate([np.zeros(int(rate * quiet)), 0.5 * np.sin(2 * np.pi * tone * t), np.zeros(int(rate * quiet))])
    x = np.repeat(x[:, None], ch, axis=1)
    if kind == 3:
        body = x.astype("<f4").tobytes()
    elif bits == 8:
        body = (x * 127 + 128).astype(np.uint8).tobytes()
    elif bits == 24:
        body = (x * 8388607).astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    else:
        body = (x * 32767).astype("<i2").tobytes()
    w = bits // 8 * ch
    fmt = struct.pack("<HHIIHH", kind, ch, rate, rate * w, w, bits)
    return b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt + \
        b"data" + struct.pack("<I", len(body)) + body


@pytest.fixture
def clips(tmp_path):
    c = Clips(str(tmp_path / "sounds"))
    for i, n in enumerate(["0", "20", "40", "60", "180", "gameon", "gameshot"]):
        c.add(n + ".wav", wav(300 + 50 * i))
    return c


# ---------------------------------------------------------------- names and files
@pytest.mark.parametrize("name,kept", [
    ("60.wav", "60"), ("060.WAV", "60"), ("Game On.wav", "gameon"), ("busted.wav", "bust"), ("1st.wav", "1st"),
    ("../../etc/passwd", "passwd"), ("C:\\x\\Game-Shot.wav", "gameshot"), ("No score.wav", "0"), ("...", "")])
def test_names(name, kept):
    assert clip_name(name) == kept


@pytest.mark.parametrize("kw", [{}, {"ch": 2}, {"bits": 8}, {"bits": 24}, {"bits": 32, "kind": 3}])
def test_every_ordinary_wav_becomes_16_bit(kw):
    x, rate = read_wav(tidy(wav(**kw)))
    assert rate == 8000 and x.shape[1] == kw.get("ch", 1)
    assert abs(int(np.abs(x.astype(int)).max()) - 16383) < 300


def test_ms_adpcm_is_decoded():
    # one mono block: predictor 0 (256, 0), delta 16, first samples 200 then 100; then nibbles 1, 15 (-1)
    block = struct.pack("<Bhhh", 0, 16, 200, 100) + bytes([0x1F]) + bytes(8)
    fmt = struct.pack("<HHIIHHHHH", 2, 1, 22050, 11025, len(block), 4, 8, 20, 1) + struct.pack("<hh", 256, 0)
    raw = b"RIFF" + bytes(4) + b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + \
        struct.pack("<I", len(block)) + block
    x, rate = read_wav(raw)
    assert rate == 22050 and x[:5, 0].tolist() == [100, 200, 216, 200, 200]


def test_silence_at_the_ends_goes():
    x, rate = read_wav(tidy(wav(secs=0.5, quiet=1.0)))
    assert 0.5 <= len(x) / rate <= 0.6


@pytest.mark.parametrize("raw", [b"", b"ID3 an mp3", wav()[:30], wav()[:44], wav(secs=0, quiet=1),
                                 wav().replace(struct.pack("<HH", 1, 1), struct.pack("<HH", 85, 1), 1)])
def test_files_it_cant_use_say_why(clips, raw):
    before = dict(clips.have)
    with pytest.raises(ValueError):
        clips.add("bust.wav", raw)
    assert clips.have == before and "bust.wav" not in os.listdir(clips.folder)


def test_kept_after_a_restart_and_removed(clips):
    clips.choose("each_dart", "off")
    again = Clips(clips.folder)
    assert again.have == clips.have and again.each_dart == "off"
    again.clear()
    assert not again.have and os.listdir(clips.folder) == ["choices.json"]
    assert Clips(clips.folder).have == {}


def test_choices(clips, tmp_path):
    assert clips.on and clips.each_dart == "points"           # score clips cover each dart
    clips.choose("announcer", "computer")
    assert not clips.on and clips.each_dart == "segment"
    assert clips.pick({"kind": "score", "total": 60}) == []
    for bad in (("announcer", "x"), ("each_dart", None), ("other", "mine")):
        with pytest.raises(ValueError):
            clips.choose(*bad)
    assert Clips(str(tmp_path / "none"), "off").each_dart == "off"


# ---------------------------------------------------------------- which clip for which call
def test_a_leg_called_with_clips(clips):
    clips.add("1st.wav", wav(900))
    clips.add("2nd.wav", wav(900))                            # only a copy of 1st: not the second leg
    g, w = X01(["Dave"], start=40, legs_to_win=3), TurnWatcher(clips.each_dart)

    def said():
        return [(e["kind"], clips.pick(e)) for e in w.observe(g)]
    assert said() == [("game_on", ["gameon"]), ("require", [])]       # no "you require" clip: computer voice
    g.add_dart("MISS", 0)
    assert said() == [("dart", ["0"])]
    g.add_dart("D20", 40)
    assert said() == [("win", ["1st"])]
    for leg in (["gameshot"], ["gameshot"]):                  # second leg, then the match
        g.next_leg()
        said()
        g.add_dart("D20", 40)
        assert said() == [("win", leg)]
    assert g.match_winner


def test_calls_made_of_two_clips(clips):
    t20 = {"kind": "dart", "label": "T20", "style": "segment"}
    need = {"kind": "require", "left": 40, "player": "Dave"}
    assert clips.pick(t20) == [] and clips.pick(need) == []
    clips.add("treble.wav", wav())
    clips.add("You require.wav", wav())
    assert clips.pick(t20) == ["treble", "20"] and clips.pick(need) == ["yourequire", "40"]
    assert clips.pick({"kind": "dart", "label": "DB", "style": "segment"}) == []
    assert clips.pick({"kind": "bust"}) == []


def test_a_different_2nd_clip_is_the_second_leg(clips):
    clips.add("1st.wav", wav(900))
    clips.add("2nd.wav", wav(950))
    assert clips.leg_clip(1) == "1st" and clips.leg_clip(2) == "2nd" and clips.leg_clip(3) == "gameshot"


def test_the_screen_lists_whats_there_and_missing(clips):
    clips.add("1st.wav", wav(900))
    clips.add("3rd.wav", wav(900))
    clips.add("179.wav", wav(950))
    s = clips.summary()
    assert s["count"] == 10
    assert s["have"][0]["note"].startswith("missing 1, 2, 3") and "179" not in s["have"][0]["play"]
    assert {(r["name"], r["warn"]) for r in s["unused"]} == {("179", False), ("3rd", True)}
    assert [r["name"] for r in s["missing"]] == [
        "Bust", "You require...", "Miss", "Double", "Treble", "Bullseye", "Outer bull"]
    assert Clips("nowhere").summary()["count"] == 0


# ---------------------------------------------------------------- playing on this computer
def speaker(fail=(), engine=True):
    got, done = [], threading.Event()

    def run(argv):
        got.append(argv)
        if argv == ["say", "end"]:
            done.set()
        return types.SimpleNamespace(returncode=1 if argv[-1] in fail else 0)
    sp = Speaker("off", runner=run)
    sp.cmd, sp.play = (lambda t: ["say", t]) if engine else None, lambda p: ["play", p]
    threading.Thread(target=sp._run, daemon=True).start()
    return sp, got, done


def test_clips_play_in_order_and_words_fill_in():
    sp, got, done = speaker(fail=("broken",))
    sp.say("Sixty", ["60"])
    sp.say("Treble twenty", ["treble", "20"])
    sp.say("Bust", ["broken"])
    sp.say("end")
    assert done.wait(5)
    assert got[-2:] == [["say", "Bust"], ["say", "end"]] and ["play", "broken"] in got


def test_espeak_finishes_before_a_clip():
    sp, got, _ = speaker()
    calls = []
    sp.proc = types.SimpleNamespace(stdin=types.SimpleNamespace(close=lambda: calls.append("close")),
                                    wait=lambda timeout: calls.append("wait"))
    assert sp._play_clips(["60"]) and calls == ["close", "wait"] and sp.proc is None and got == [["play", "60"]]


# ---------------------------------------------------------------- the web page's side
@pytest.fixture
def base(clips):
    web.set_clips(clips)
    assert web.start(port=0, host="127.0.0.1")
    yield f"http://127.0.0.1:{web.server.server_address[1]}"
    web.stop()
    web.set_clips(None)


def call(url, body=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_add_list_play_remove(base, clips):
    code, b = call(base + "/sounds/add?name=Bust.wav", wav())
    assert code == 200 and json.loads(b) == {"ok": True, "name": "bust"}
    code, b = call(base + "/sounds/add?name=song.mp3", b"ID3")
    assert code == 400 and "isn't a WAV" in json.loads(b)["error"]
    assert json.loads(call(base + "/sounds/list")[1])["count"] == 8
    assert call(base + "/sounds/play/bust?v=1")[1][:4] == b"RIFF"
    for v, keep in (("1", False), (clips.have["bust"], True)):  # only the right version may be kept by the browser
        with urllib.request.urlopen(f"{base}/sounds/play/bust?v={v}", timeout=5) as r:
            assert ("immutable" in r.headers["Cache-Control"]) == keep
    for bad in ("nope", "../choices.json", "..%2Fchoices", ""):
        assert call(base + "/sounds/play/" + bad)[0] == 404
    assert call(base + "/sounds/remove?name=bust", b"")[0] == 200 and "bust" not in clips.have
    assert call(base + "/sounds/undo?name=bust", b"")[0] == 200 and "bust" in clips.have
    assert call(base + "/sounds/undo?name=..%2Fx", b"")[0] == 400
    assert call(base + "/sounds/clear", b"")[0] == 200 and not clips.have
    web.set_clips(None)
    assert call(base + "/sounds/list")[0] == 404 and call(base + "/sounds/clear", b"")[0] == 404


def test_storage_counts_them(clips, tmp_path):
    k = {x["key"]: x for x in storage.summary(str(tmp_path / "rec"), sounds=clips.folder, root=str(tmp_path))["kinds"]}
    assert k["sounds"]["items"][0]["title"] == "7 sounds" and k["sounds"]["bytes"] > 0
    assert k["program"]["bytes"] == 0


# ---------------------------------------------------------------- recording
def test_swap_record_over_remove_and_put_back(clips):
    def note(key):
        s = clips.summary()
        return next(r["note"] for r in s["have"] + s["missing"] if r.get("key") == key)
    file = clips.have["gameshot"]
    clips.add("gameshot.wav", wav(700), recorded=True)         # over a sound that was added as a file
    rec = clips.have["gameshot"]
    assert note("gameshot") == "recorded by you" and clips.old["gameshot"] == file
    clips.add("gameshot.wav", wav(700))                        # the same sound again changes nothing
    assert clips.old["gameshot"] == file
    clips.undo("gameshot")
    assert clips.have["gameshot"] == file and note("gameshot") == "gameshot.wav"
    clips.undo("gameshot")                                     # and back again
    assert clips.have["gameshot"] == rec and clips.recorded == {"gameshot"}
    clips.remove("gameshot")
    assert clips.pick({"kind": "win", "match": True}) == [] and note("gameshot") == "computer voice for now"
    again = Clips(clips.folder)                                # after a restart
    assert "gameshot" not in again.have and again.old["gameshot"] == rec
    again.undo("gameshot")
    assert again.have["gameshot"] == rec and again.recorded == {"gameshot"} and "gameshot" not in again.old
    for f in (again.undo, lambda n: again.remove("nope"), lambda n: again.remove("../x")):
        with pytest.raises(ValueError):
            f("gameshot")


def test_a_new_sound_after_removing_one_keeps_the_removed_one(clips):
    file = clips.have["60"]
    clips.remove("60")
    clips.add("60.wav", wav(720), recorded=True)
    clips.undo("60")
    assert clips.have["60"] == file and clips.recorded == set()


@pytest.mark.parametrize("change", ["remove", "record"])
def test_copies_of_the_first_leg_stay_unused_when_it_changes(clips, change):
    for n in ("1st", "2nd", "3rd"):
        clips.add(n + ".wav", wav(900))
    clips.remove("3rd")
    if change == "remove":
        clips.remove("1st")
    else:
        clips.add("1st.wav", wav(930), recorded=True)
    assert clips.leg_clip(2) == "gameshot"                     # 2nd.wav still says "the first leg"
    clips.add("2nd.wav", wav(960), recorded=True)
    assert clips.leg_clip(2) == "2nd"
    left = {r["name"]: r["note"] for r in clips.summary()["unused"]}
    assert left["3rd"] == "removed" and ("1st" in left) == (change == "remove")


def test_words_to_record():
    assert [Clips.words(n) for n in ("0", "41", "yourequire", "2nd")] == [
        "No score", "Forty one", "You require", "Game shot, and the 2nd leg"]


def test_removing_everything_forgets_recordings(clips):
    clips.add("miss.wav", wav(), recorded=True)
    clips.remove("60")
    clips.clear()
    clips.add("miss.wav", wav())
    assert clips.recorded == set() and not clips.old and not os.listdir(os.path.join(clips.folder, "old"))


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs openssl")
def test_the_secure_page(base, clips, tmp_path):
    folder = str(tmp_path / "secure")
    port = web.start_secure(folder, port=0, host="127.0.0.1")
    assert port
    first = (tmp_path / "secure" / "cert.pem").read_bytes()
    assert os.stat(tmp_path / "secure" / "key.pem").st_mode & 0o077 == 0
    stuck = socket.create_connection(("127.0.0.1", port))      # connects and says nothing: holds nobody up
    trust = ssl.create_default_context(cafile=os.path.join(folder, "cert.pem"))
    req = urllib.request.Request(f"https://localhost:{port}/sounds/add?recorded=1&name=bust.wav", data=wav())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=trust))
    with opener.open(req, timeout=5) as r:
        assert json.loads(r.read())["ok"]
    stuck.close()
    assert clips.recorded == {"bust"} and secure.context(folder)
    assert (tmp_path / "secure" / "cert.pem").read_bytes() == first       # kept: no new warning each start


def test_no_secure_page_without_openssl(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert web.start_secure(str(tmp_path / "s"), port=0) == 0
