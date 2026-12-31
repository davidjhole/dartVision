"""Caller (voice) and 180 flash: python -m pytest tests/test_caller.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dartvision.caller import TurnWatcher, Speaker, number_words, phrase, find_engine, sound_name, dart_words  # noqa: E402
from dartvision.games import X01, Cricket, CountUp  # noqa: E402
from dartvision.lights import Lights  # noqa: E402

T20, S20, D20, S1 = ("T20", 60), ("S20", 20), ("D20", 40), ("S1", 1)


def said(w, g):
    return [phrase(e) for e in w.observe(g)]


def throw(g, *darts):
    for d in darts:
        g.add_dart(*d)


def test_number_words():
    assert number_words(180) == "one hundred and eighty"
    assert number_words(100) == "one hundred"
    assert number_words(26) == "twenty six"
    assert number_words(40) == "forty"
    assert number_words(105) == "one hundred and five"
    assert number_words(13) == "thirteen"


def test_game_on_then_score_after_third_dart():
    g, w = X01(["Dave", "Sam"]), TurnWatcher("off")
    assert said(w, g) == ["Dave to throw first. Game on!"]
    throw(g, T20, T20)
    assert said(w, g) == []                        # nothing until the turn is done
    throw(g, T20)
    evs = w.observe(g)
    assert [phrase(e) for e in evs] == ["One hundred and eighty!"]
    assert evs[0]["flash"]
    assert said(w, g) == []                        # said once
    g.next_player()
    assert said(w, g) == []                        # darts pulled: already called


def test_low_scores_no_score_and_no_flash():
    g, w = X01(["Dave"]), TurnWatcher("off")
    w.observe(g)
    throw(g, ("MISS", 0), ("MISS", 0), ("MISS", 0))
    evs = w.observe(g)
    assert [phrase(e) for e in evs] == ["No score"] and not evs[0]["flash"]
    g.next_player()
    throw(g, T20, S20, ("S5", 5))
    assert said(w, g) == ["Eighty five"]


def test_darts_pulled_early_still_called():
    g, w = X01(["Dave", "Sam"]), TurnWatcher("off")
    w.observe(g)
    throw(g, T20, T20)
    g.next_player()                                # only two darts thrown
    assert said(w, g) == ["One hundred and twenty"]


def test_corrected_third_dart_is_called_again():
    g, w = X01(["Dave"]), TurnWatcher("off")
    w.observe(g)
    throw(g, T20, T20, S20)
    assert said(w, g) == ["One hundred and forty"]
    g.set_dart(2, *T20)
    evs = w.observe(g)
    assert [phrase(e) for e in evs] == ["One hundred and eighty!"] and evs[0]["flash"]


def test_require_bust_and_game_shot():
    g, w = X01(["Dave", "Sam"], start=101), TurnWatcher("off")
    w.observe(g)
    throw(g, T20, S1)                              # 40 left
    g.next_player()
    assert said(w, g) == ["Sixty one", "Sam, you require one hundred and one"]
    throw(g, T20, T20)                             # Sam busts
    assert said(w, g) == ["Bust"]
    g.next_player()
    assert said(w, g) == ["Dave, you require forty"]
    throw(g, D20)
    assert said(w, g) == ["Game shot, and the match!"]


def test_game_shot_for_the_leg_then_next_leg():
    g, w = X01(["Dave", "Sam"], start=40, legs_to_win=2), TurnWatcher("off")
    assert said(w, g) == ["Dave to throw first. Game on!", "Dave, you require forty"]
    throw(g, D20)
    assert said(w, g) == ["Game shot, and the leg!"]
    g.next_leg()
    assert said(w, g) == ["Sam to throw first. Game on!", "Sam, you require forty"]


def test_cricket_calls_only_the_win():
    g, w = Cricket(["Dave", "Sam"]), TurnWatcher("off")
    w.observe(g)
    throw(g, T20, T20, T20)
    assert said(w, g) == []


def test_count_up_last_round_called_then_winner():
    g, w = CountUp(["Dave"]), TurnWatcher("off")
    w.observe(g)
    for r in range(CountUp.ROUNDS):
        throw(g, T20, T20, T20)
        assert said(w, g) == ["One hundred and eighty!"]
        g.next_player()
    assert said(w, g) == ["Dave wins the match!"]


def test_new_game_starts_fresh():
    w = TurnWatcher("off")
    g = X01(["Dave"])
    w.observe(g)
    assert w.observe(None) == []
    assert said(w, X01(["Sam"])) == ["Sam to throw first. Game on!"]


# ------------------------------------------------------------------- each dart
def test_dart_words():
    assert dart_words("T20") == "Treble twenty"
    assert dart_words("D16") == "Double sixteen"
    assert dart_words("S5") == "five"
    assert dart_words("SB") == "Outer bull" and dart_words("DB") == "Bullseye"
    assert dart_words("MISS") == "Miss"
    assert dart_words("T19", "points") == "fifty seven"
    assert dart_words("MISS", "points") == "No score"


def test_each_dart_called_then_the_total():
    g, w = X01(["Dave", "Sam"]), TurnWatcher()
    assert said(w, g) == ["Dave to throw first. Game on!"]
    throw(g, T20)
    assert said(w, g) == ["Treble twenty"]
    assert said(w, g) == []                        # once
    throw(g, S20)
    assert said(w, g) == ["Twenty"]
    throw(g, ("S1", 1))
    assert said(w, g) == ["Eighty one"]            # straight to the score, not "One" first
    g.next_player()
    assert said(w, g) == []


def test_correcting_a_finished_turn_only_calls_the_new_score():
    g, w = X01(["Dave"]), TurnWatcher("points")
    w.observe(g)
    throw(g, T20, T20, S20)
    assert said(w, g) == ["One hundred and forty"]
    g.set_dart(2, *T20)
    assert said(w, g) == ["One hundred and eighty!"]


def test_each_dart_in_points_style():
    g, w = X01(["Dave"]), TurnWatcher("points")
    w.observe(g)
    throw(g, T20)
    assert said(w, g) == ["Sixty"]
    throw(g, ("MISS", 0))
    assert said(w, g) == ["No score"]


def test_busting_or_winning_dart_not_called_on_its_own():
    g, w = X01(["Dave", "Sam"], start=101), TurnWatcher()
    w.observe(g)
    throw(g, T20)
    assert said(w, g) == ["Treble twenty"]
    throw(g, T20)                                  # 41 - 60: bust
    assert said(w, g) == ["Bust"]
    g.next_player()
    said(w, g)
    g.next_player()                                # back to Dave on 101
    said(w, g)
    throw(g, T20, ("S1", 1))
    assert said(w, g) == ["Treble twenty", "One"]
    throw(g, D20)
    assert said(w, g) == ["Game shot, and the match!"]


def test_corrected_or_undone_dart_called_again():
    g, w = X01(["Dave"]), TurnWatcher()
    w.observe(g)
    throw(g, S20)
    assert said(w, g) == ["Twenty"]
    g.set_dart(0, *T20)                            # a correction from the phone
    assert said(w, g) == ["Treble twenty"]
    g.undo()
    assert said(w, g) == []
    throw(g, T20)                                  # thrown again: called again
    assert said(w, g) == ["Treble twenty"]


def test_win_called_again_after_a_correction_takes_it_back():
    g, w = X01(["Dave", "Sam"], start=40), TurnWatcher()
    w.observe(g)
    throw(g, D20)                                  # misread as the winning double
    assert said(w, g) == ["Game shot, and the match!"]
    g.set_dart(0, *S20)                            # corrected: it was a single 20
    assert said(w, g) == ["Twenty"]
    throw(g, ("D10", 20))                          # the real winning dart
    assert said(w, g) == ["Game shot, and the match!"]


def test_win_called_again_when_a_dart_of_the_winning_turn_is_corrected():
    g, w = X01(["Dave", "Sam"], start=60), TurnWatcher()
    w.observe(g)
    throw(g, ("S5", 5))                            # misread: it was a 1
    throw(g, ("S15", 15))
    said(w, g)
    throw(g, D20)
    assert said(w, g) == ["Game shot, and the match!"]
    g.set_dart(0, "S1", 1)                         # corrected after the win (Close on the banner, then a fix)
    g.set_dart(1, "S19", 19)                       # 1 + 19 + D20 = 60: still a win
    assert said(w, g)[-1] == "Game shot, and the match!"
    assert said(w, g) == []                        # once per correction


def test_win_called_again_after_correcting_the_winning_dart_to_another_double():
    g, w = X01(["Dave", "Sam"], start=40), TurnWatcher()
    w.observe(g)
    throw(g, ("S20", 20), ("D10", 20))
    assert said(w, g) == ["Twenty", "Game shot, and the match!"]
    g.set_dart(0, "D5", 10)
    g.set_dart(1, "D15", 30)                       # still a win
    assert "Game shot, and the match!" in said(w, g)


def test_win_called_after_a_misread_last_dart_is_corrected():
    g, w = X01(["Dave", "Sam"], start=40), TurnWatcher()
    w.observe(g)
    throw(g, S20)
    assert said(w, g) == ["Twenty"]
    g.set_dart(0, *D20)
    assert said(w, g) == ["Game shot, and the match!"]


def test_cricket_calls_each_dart():
    g, w = Cricket(["Dave", "Sam"]), TurnWatcher()
    w.observe(g)
    throw(g, T20)
    assert said(w, g) == ["Treble twenty"]


def test_sound_names_for_recorded_clips():
    g, w = X01(["Dave"], start=101), TurnWatcher()
    names = [sound_name(e) for e in w.observe(g)]
    for d in (T20, ("MISS", 0), ("S1", 1)):
        throw(g, d)
        names += [sound_name(e) for e in w.observe(g)]
    assert names == ["game_on", "require_101", "dart_T20", "dart_MISS", "score_61"]
    assert sound_name({"kind": "dart", "label": "T20", "style": "points"}) == "points_60"
    assert sound_name({"kind": "score", "total": 0}) == "no_score"
    assert sound_name({"kind": "win", "x01": True, "match": False}) == "game_shot_leg"


# ------------------------------------------------------------------- speaking
def test_speaker_runs_the_engine_in_the_background():
    import threading
    done, got = threading.Event(), []
    sp = Speaker("auto", runner=lambda argv: (got.append(argv), done.set()))
    if not sp.available:                           # no speech program on this machine
        sp.cmd = lambda t: ["fake-say", t]
        import threading as th
        th.Thread(target=sp._run, daemon=True).start()
    sp.say("Bust")
    assert done.wait(5)
    assert got[0][-1].endswith("Bust") or "Bust" in got[0][-1]


def test_engine_off():
    assert find_engine("off") is None
    assert not Speaker("off").available


# -------------------------------------------------------------------- lights
def test_lights_flash_and_end_on():
    seen = []
    li = Lights({"flashes": 3, "interval": 0}, switch=seen.append, sleep=lambda s: None)
    assert li.flash_now()
    assert seen == [0.0, 1.0] * 3 + [1.0]


def test_lights_go_back_to_dimmed_level():
    seen = []
    li = Lights({"flashes": 1, "interval": 0, "brightness": 0.4}, switch=seen.append, sleep=lambda s: None)
    li.flash_now()
    assert seen == [0.0, 1.0, 0.4]
    li.set_level(2)                                # clamped
    assert seen[-1] == 1.0


def test_lights_survive_a_broken_switch():
    def bad(on):
        raise OSError("plug not answering")
    assert Lights({"flashes": 2, "interval": 0}, switch=bad, sleep=lambda s: None).flash_now()


def test_no_lights_configured():
    li = Lights({"type": "none"})
    assert not li.enabled and not li.flash_now()


def test_http_lights_need_both_urls():
    assert not Lights({"type": "http", "on_url": "http://x/on"}).enabled
    assert Lights({"type": "http", "on_url": "http://x/on", "off_url": "http://x/off"}).enabled


# ------------------------------------------------------------- test button on the start screen
def test_start_screen_has_test_flash_button():
    from dartvision import ui, web
    from dartvision.games import MODES
    out, hits = ui.draw_menu(1600, 860, MODES, 0, 0, [("Legs", "single leg")], ["Dave"], "")
    x0, y0, x1, y1 = hits["test_flash"]
    assert y1 < 860 and not (x0 <= hits["mode0"][0] <= x1 and y0 <= hits["mode0"][1] <= y1)
    assert "type:'test_flash'" in web.PAGE


def test_speaker_keeps_espeak_running(tmp_path):
    """espeak is started once and sent each call as a line (no start-up wait per call)."""
    import time
    out = tmp_path / "said.txt"
    sp = Speaker("off")
    sp.cmd = lambda t: ["never-run", t]
    sp.stream = [sys.executable, "-c",
                 f"import sys\nfor l in sys.stdin: open({str(out)!r}, 'a').write(l); sys.stdout.flush()"]
    import threading
    threading.Thread(target=sp._run, daemon=True).start()
    sp.say("Sixty")
    sp.say("Dave, you require\n40")
    t0 = time.time()
    while time.time() - t0 < 5 and (not out.exists() or out.read_text().count("\n") < 2):
        time.sleep(0.05)
    assert out.read_text().splitlines() == ["Sixty", "Dave, you require 40"]
    first = sp.proc
    sp.say("Bust")
    time.sleep(0.3)
    assert sp.proc is first                     # still the same espeak
    first.kill(); first.wait()
    sp.say("Game shot")                          # it died: a new one is started
    t0 = time.time()
    while time.time() - t0 < 5 and "Game shot" not in out.read_text():
        time.sleep(0.05)
    assert "Game shot" in out.read_text()


def test_a_new_call_takes_over_from_a_passing_one(tmp_path):
    """A dart's clip is cut short by the next call; a score never is, and only stale darts are skipped."""
    import threading
    import time
    out = tmp_path / "log.txt"
    code = ("import sys,time\nf=open(sys.argv[1],'a');f.write('+'+sys.argv[2]+' ');f.flush()\n"
            "time.sleep(float(sys.argv[3]))\nf.write('-'+sys.argv[2]+' ')")
    sp = Speaker("off")
    sp.play = lambda p: [sys.executable, "-c", code, str(out), *p.split(":")]
    threading.Thread(target=sp._run, daemon=True).start()

    def wait(text):
        t0 = time.time()
        while time.time() - t0 < 8 and not (out.exists() and text in out.read_text()):
            time.sleep(0.02)
        return time.time() - t0
    sp.say("Sixty", ["dart1:6"], passing=True)
    wait("+dart1")
    sp.say("One hundred", ["score:0.5"])
    assert wait("+score") < 3                      # not the 6 s the dart's clip lasts
    sp.say("Twenty", ["dart2:6"], passing=True)
    sp.say("Five", ["dart3:0"], passing=True)
    wait("-dart3")
    assert out.read_text().split() == ["+dart1", "+score", "-score", "+dart3", "-dart3"]


def test_which_calls_are_passing():
    from dartvision import web
    from dartvision.caller import is_passing
    assert all(is_passing(n) for n in ("dart_T20", "points_60", "require_40"))
    assert not any(is_passing(n) for n in ("score_140", "no_score", "bust", "game_on", "game_shot_leg", "win_match"))
    assert "/^(dart|points|require)_/" in web.PAGE


def test_espeak_engine_offers_a_warm_mode():
    import shutil
    if not (shutil.which("espeak-ng") or shutil.which("espeak")):
        return
    assert find_engine("espeak").stream[-2:] == ["-s", "150"]
    assert Speaker("espeak", warm=False).stream is None
