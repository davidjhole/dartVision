"""Scoreboard + remote control in a web browser (phone, iPad, TV), so the Pi can run with no screen.

The game loop puts its state here with publish(); the page polls /state and sends taps to /action,
which the game loop picks up with take_actions(). Standard library only.

Calibration from the page: set_calibrator() hands over an object (calibrate.WebCalibrator) that
serves /calib/cams, /calib/frame?cam=NAME (a JPEG), /calib/preview and /calib/save, and for
Compare cameras /calib/check, /calib/above?cam=NAME (a JPEG; no cam: every camera joined up),
/calib/measure and /calib/line_up (try a changed calibration: only /calib/save keeps one).
"""
import atexit
import base64
import json
import os
import queue
import socket
import threading
import time
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_state = {"v": 0, "data": {}}
BOOT = os.urandom(4).hex()          # changes every start: the page reloads itself when it sees a new one
_last_poll = {"t": 0.0}
_lock = threading.Lock()
_actions = queue.Queue()
_voice_seen = {"t": 0.0}     # last time a page with its voice switched on asked for the state
VOICE_TIMEOUT = 3.0
_calib = {"h": None}
_camsetup = {"h": None}
_report = {"fn": None}
_rec = {"root": None, "current": None, "save": "all"}
_test = {"h": None}
_storage = {}
_clips = {"h": None}


def set_report(fn):
    """fn(max_lines) -> the text bundle served at /report.txt (Settings > Log: Download / Copy)."""
    _report["fn"] = fn


def set_calibrator(c):
    """Let the page calibrate the cameras (None turns it off)."""
    _calib["h"] = c


def set_recordings(root, current=None, save="all"):
    """Let the Settings page show how well darts have been read (from the saved throws) and their
    pictures: /rec/accuracy, /rec/pic?id=SESSION/THROW&cam=NAME&which=before|after and
    /rec/wires?id=...&cam=... (that camera's calibration, drawn over its picture).
    current: this session's folder (or None)."""
    _rec.update(root=root, current=current, save=save)


def set_scoring_test(t):
    """Settings > Test the scoring (replay.ScoringTest): its state is served at /rec/test. The page
    starts and stops it with the test_start / test_stop actions."""
    _test["h"] = t


def set_storage(opts):
    """What Settings > Storage needs besides the recordings folder: storage.summary()'s config,
    max_mb and testset_mb. Served at /rec/storage and /rec/storage/session?id=SESSION."""
    _storage.clear()
    _storage.update(opts)


def set_clips(c):
    """Your own announcer sounds (clips.Clips; None turns it off): /sounds/list, /sounds/play/NAME,
    and the Announcer sounds screen's POSTs, /sounds/add?name=FILE (the file is the body),
    /sounds/remove?name=, /sounds/undo?name= and /sounds/clear."""
    _clips["h"] = c


def set_camsetup(c):
    """Let the page set up the cameras (camsetup.CameraSetup; None turns it off). Its pictures are
    served at /setup/frame?index=N; the page's choices come in as setup_* actions."""
    _camsetup["h"] = c


def publish(data):
    """Share the latest state with the page. The version goes up whenever anything in it changed.

    data is copied (via JSON) before it's kept: the game loop hands over its own lists, such as the
    player list, and changes them in place later. Keeping a reference meant the stored copy changed
    too, so the comparison saw no difference, the version never went up and the phone never redrew
    (adding a player on the computer didn't show on the phone).
    """
    snap = json.loads(json.dumps(data))
    with _lock:
        if snap != _state["data"]:
            _state["data"] = snap
            _state["v"] += 1


def snapshot():
    """What /state serves right now."""
    with _lock:
        return {"v": _state["v"], "boot": BOOT, **_state["data"]}


def announce_stop(wait=1.5):
    """Tell open pages the program is closing (they show 'closed on the computer' instead of
    waiting for scores that will never come). Waits briefly so they get it, but only if a page has
    been polling recently, so quitting with no phone open isn't held up."""
    with _lock:
        _state["data"] = {"screen": "stopped"}
        _state["v"] += 1
    if server and time.monotonic() - _last_poll["t"] < 5:
        time.sleep(wait)


def voice_listening():
    """True while a phone / TV page with its voice switched on is open (it then does the talking)."""
    return time.monotonic() - _voice_seen["t"] < VOICE_TIMEOUT


def take_actions():
    out = []
    while True:
        try:
            out.append(_actions.get_nowait())
        except queue.Empty:
            return out


def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype, cache="no-store"):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/state"):
            _last_poll["t"] = time.monotonic()
            if "voice=1" in self.path:
                _voice_seen["t"] = time.monotonic()
            body = json.dumps(snapshot())
            self._send(200, body, "application/json")
        elif self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path.startswith("/log.json"):
            from . import logbuf
            q = parse_qs(urlparse(self.path).query)
            try:
                n = max(1, min(logbuf.MAX, int(q.get("n", ["1000"])[0])))
            except ValueError:
                n = 1000
            self._json(200, logbuf.for_web(n))
        elif self.path.startswith("/report.txt"):
            q = parse_qs(urlparse(self.path).query)
            try:
                n = int(q.get("lines", ["0"])[0]) or None
            except ValueError:
                n = None
            fn = _report["fn"]
            if fn is None:
                from . import health
                text = health.report(max_lines=n)
            else:
                text = fn(n)
            b = text.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            if "download=1" in self.path:
                stamp = time.strftime("%Y%m%d-%H%M")
                self.send_header("Content-Disposition", f'attachment; filename="dartvision-report-{stamp}.txt"')
            self.end_headers()
            self.wfile.write(b)
        elif self.path.startswith("/calib/"):
            self._calib_get()
        elif self.path.startswith("/rec/"):
            self._rec_get()
        elif self.path.startswith("/sounds/"):
            self._sounds_get()
        elif self.path.startswith("/setup/frame"):
            c = _camsetup["h"]
            idx = parse_qs(urlparse(self.path).query).get("index", [""])[0]
            jpg = c.frame_jpeg(idx) if c else None
            if jpg is None:
                return self._send(404, "no picture", "text/plain")
            self._send(200, jpg, "image/jpeg")
        else:
            self._send(404, "not found", "text/plain")

    def _rec_get(self):
        from . import recorder, storage
        root, u = _rec["root"], urlparse(self.path)
        if root is None:
            return self._json(404, {"ok": False, "error": "recordings aren't available"})
        if u.path == "/rec/accuracy":
            return self._json(200, {**recorder.accuracy(root, _rec["current"]), "save": _rec["save"]})
        if u.path == "/rec/test":
            t = _test["h"]
            return self._json(200, t.state()) if t else self._json(404, {"ok": False, "error": "not available"})
        if u.path == "/rec/storage":
            return self._json(200, storage.summary(root, **_storage))
        if u.path == "/rec/storage/session":
            rows = storage.throws(root, parse_qs(u.query).get("id", [""])[0])
            return self._json(404 if rows is None else 200, {"items": rows or []})
        if u.path == "/rec/pic":
            q = parse_qs(u.query)
            got = recorder.picture(root, q.get("id", [""])[0], q.get("cam", [""])[0], q.get("which", ["after"])[0])
            if got is None:
                return self._send(404, "no picture", "text/plain")
            return self._send(200, got[0], got[1])
        if u.path == "/rec/wires":
            q = parse_qs(u.query)
            return self._json(200, {"lines": recorder.wires(root, q.get("id", [""])[0], q.get("cam", [""])[0])})
        self._send(404, "not found", "text/plain")

    def _sounds_get(self):
        c, u = _clips["h"], urlparse(self.path)
        p = u.path
        if c is not None and p == "/sounds/list":
            return self._json(200, c.summary())
        name = p[len("/sounds/play/"):] if p.startswith("/sounds/play/") else ""
        wav = c.read(name) if c is not None else None
        if wav is None:
            return self._send(404, "no such sound", "text/plain")
        # v is that very recording's: the browser can keep it and not ask again
        same = parse_qs(u.query).get("v", [""])[0] == c.have.get(name)
        self._send(200, wav, "audio/wav", "private, max-age=31536000, immutable" if same else "no-store")

    def _sounds_post(self, n):
        from .clips import MAX_BYTES
        c, u = _clips["h"], urlparse(self.path)
        if c is None:
            return self._json(404, {"ok": False, "error": "announcer sounds aren't available"})
        if n > MAX_BYTES:
            self.close_connection = True
            return self._json(413, {"ok": False, "error": "the file is too big"})
        body, q = self.rfile.read(n), parse_qs(u.query)
        try:
            if u.path == "/sounds/clear":
                c.clear()
                return self._json(200, {"ok": True})
            if u.path in ("/sounds/remove", "/sounds/undo"):
                (c.remove if u.path == "/sounds/remove" else c.undo)(q.get("name", [""])[0])
                return self._json(200, {"ok": True})
            return self._json(200, {"ok": True, "name": c.add(q.get("name", [""])[0], body, "recorded" in q)})
        except ValueError as e:
            return self._json(400, {"ok": False, "error": str(e)})
        except OSError as e:
            return self._json(500, {"ok": False, "error": f"couldn't save it ({e.strerror or e})"})

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json")

    def _calib_get(self):
        c = _calib["h"]
        u = urlparse(self.path)
        if c is None:
            return self._json(404, {"ok": False, "error": "calibration isn't available"})
        if u.path == "/calib/cams":
            return self._json(200, c.cameras())
        if u.path == "/calib/frame":
            name = parse_qs(u.query).get("cam", [""])[0]
            jpg = c.frame_jpeg(name)
            if jpg is None:
                return self._send(503, "no picture from that camera", "text/plain")
            return self._send(200, jpg, "image/jpeg")
        if u.path == "/calib/check":
            return self._json(200, c.check())
        if u.path == "/calib/above":
            jpg = c.above_jpeg(parse_qs(u.query).get("cam", [None])[0])
            if jpg is None:
                return self._send(404, "no picture", "text/plain")
            return self._send(200, jpg, "image/jpeg")
        self._send(404, "not found", "text/plain")

    def _calib_post(self, body):
        c = _calib["h"]
        if c is None:
            return self._json(404, {"ok": False, "error": "calibration isn't available"})
        try:
            if not isinstance(body, dict):
                raise ValueError("bad request")
            name, pts = str(body.get("cam", "")), body.get("points")
            tg = body.get("targets")
            if self.path == "/calib/preview":
                return self._json(200, c.preview(name, pts, tg))
            if self.path == "/calib/measure":
                return self._json(200, c.measure(name, body.get("H")))
            if self.path == "/calib/line_up":
                return self._json(200, c.line_up(name, body.get("H")))
            if self.path == "/calib/save":
                r = c.save(name, pts, tg)
                _actions.put({"type": "calibrated", "cam": name})     # the game loop reloads it
                return self._json(200, r)
        except ValueError as e:
            return self._json(400, {"ok": False, "error": str(e)})
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        if urlparse(self.path).path in ("/sounds/add", "/sounds/clear", "/sounds/remove", "/sounds/undo"):
            return self._sounds_post(int(self.headers.get("Content-Length", 0) or 0))
        if self.path not in ("/action", "/calib/preview", "/calib/measure", "/calib/line_up", "/calib/save"):
            return self._send(404, "not found", "text/plain")
        n = int(self.headers.get("Content-Length", 0) or 0)
        if self.path.startswith("/calib/"):
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return self._json(400, {"ok": False, "error": "bad request"})
            return self._calib_post(body)
        try:
            a = json.loads(self.rfile.read(n) or b"{}")
            if isinstance(a, dict) and isinstance(a.get("type"), str):
                _actions.put(a)
                return self._send(200, '{"ok":true}', "application/json")
        except ValueError:
            pass
        self._send(400, '{"ok":false}', "application/json")


server = None
_secure = {"srv": None}


class _SecureHandler(_Handler):
    timeout = 30                    # a connection that never says anything doesn't keep its thread


class _SecureServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass                        # browsers hang up while they show their warning: not worth a traceback


def start_secure(folder="secure", port=8443, host="0.0.0.0"):
    """The same page over https, for recording announcer sounds (browsers only give the microphone to a
    secure page). Returns its port, or 0 if it can't be started."""
    from .secure import context
    ctx = context(folder)
    if ctx is None:
        return 0
    try:
        srv = _SecureServer((host, port), _SecureHandler)
    except OSError as e:
        print(f"secure page for recording sounds not started (port {port}: {e})")
        return 0
    # the handshake happens in each connection's own thread, so a slow one can't hold the others up
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    _secure["srv"] = srv
    return srv.server_address[1]


def start(port=8080, host="0.0.0.0"):
    """Start the web server in the background. Returns the address to open, or None."""
    global server
    try:
        srv = ThreadingHTTPServer((host, port), _Handler)
    except OSError as e:
        print(f"web scoreboard not started (port {port}: {e})")
        return None
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    server = srv
    atexit.register(announce_stop)        # quit, Ctrl+C or a crash: pages are told it's closed
    return f"http://{local_ip()}:{srv.server_address[1]}"


def stop():
    global server
    sec, _secure["srv"] = _secure["srv"], None
    if sec:
        sec.shutdown()
        sec.server_close()
    if server:
        server.shutdown()
        server.server_close()
        server = None


PAGE = r"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>dartvision</title>
<style>
:root{--bg:#141618;--panel:#1d2023;--card:#292d31;--line:#33383d;--text:#f5f5f5;--muted:#9aa0a6;--dim:#5f656b;
--accent:#ffc800;--active:#e86e28;--good:#5ad25a;--bad:#e63c3c;--m0:#ffc800;--m1:#3ca0ff;--m2:#ff5ac8}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--text);font:16px/1.3 -apple-system,system-ui,Segoe UI,Roboto,sans-serif}
body{padding:max(12px,env(safe-area-inset-top)) 14px 14px;min-height:100vh}
button{font:inherit;color:inherit;border:0;border-radius:12px;background:var(--card);padding:12px 14px;cursor:pointer}
button:active{filter:brightness(1.3)}
.hidden{display:none!important}
h1{font-size:22px;margin:4px 0 14px;font-weight:800}
.sub{color:var(--muted);font-size:14px;margin:14px 0 6px}
.list button{display:block;width:100%;text-align:left;margin:6px 0;font-weight:700;font-size:18px;background:var(--panel)}
.list button.on{background:var(--card);box-shadow:inset 6px 0 0 var(--active)}
.row{display:flex;gap:8px;align-items:center}
.opt{display:flex;justify-content:space-between;align-items:center;background:var(--panel);border-radius:12px;padding:10px 14px;margin:6px 0}
.opt b{color:var(--accent)}
input{font:inherit;flex:1;padding:12px;border-radius:12px;border:1px solid var(--line);background:var(--panel);color:var(--text)}
.start{width:100%;margin-top:16px;background:var(--good);color:#111;font-weight:800;font-size:20px;padding:16px}
.start:disabled{background:var(--card);color:var(--muted);cursor:default}
.wrap{display:grid;grid-template-columns:1fr;gap:14px;max-width:1400px;margin:auto}
@media(min-width:900px){.wrap{grid-template-columns:1.1fr 1fr}}
.title{color:var(--muted);font-size:15px}
#pcards{display:grid;grid-template-columns:repeat(var(--pc,2),1fr);gap:10px;margin:8px 0 12px}
.pcard{background:var(--panel);border-radius:16px;padding:10px 12px 12px;text-align:center;border-top:6px solid transparent}
.pcard.on{background:var(--card);border-top-color:var(--active)}
.pturn{font-size:15px;color:var(--muted);min-height:22px;margin-top:2px}
#pcards.many .pbig{font-size:clamp(34px,5vw,54px)}
#pcards.many .pname{font-size:18px}
#pcards.many .pcard{padding:6px 10px 8px}
.pturn b{color:var(--text);font-size:22px;font-weight:900;margin-left:4px}
.pname{font-weight:800;font-size:clamp(18px,3vw,30px)}
.psmall{color:var(--muted);font-size:14px}
.pdarts{font-weight:700;font-size:16px}
.pbig{font-weight:900;font-size:clamp(44px,8vw,84px);letter-spacing:-1px;line-height:1.05}
.pcard.on .pbig{color:var(--accent)}
.dots span{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--dim);margin-right:5px}
.dots span.w{background:var(--good)}
.darts{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.dart{background:var(--panel);border-radius:14px;padding:14px 6px;text-align:center;border-top:6px solid transparent;min-height:92px}
.dart.has{background:var(--card)}
.dart .l{font-weight:900;font-size:clamp(24px,5vw,40px)}
.dart .p{color:var(--muted)}
.totalrow{display:flex;justify-content:space-between;align-items:baseline;margin:10px 2px}
.total{font-size:34px;font-weight:900}
#hint{margin:12px 0 4px}
.hint,.bust{display:block;text-align:center;font-weight:900;font-size:clamp(28px,4.5vw,40px);padding:6px 8px 10px;border-radius:16px}
.hint{color:var(--good);border:2px solid var(--good);background:rgba(80,200,90,.10)}
.bust{color:var(--bad);border:2px solid var(--bad);background:rgba(230,60,60,.10)}
.hint.setup{color:var(--accent);border-color:var(--accent);background:rgba(255,200,0,.10)}
.hint .k{display:block;font-size:12px;font-weight:700;letter-spacing:2px;color:var(--muted);margin-bottom:0}
.hint .lv{font-size:.6em;color:#ccc;font-weight:700}
.status{color:var(--accent);font-size:15px;min-height:20px}
.ctl{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-top:10px}
.board{width:100%;max-width:640px;margin:auto;display:block}
table.cr{width:100%;border-collapse:separate;border-spacing:0 5px}
table.cr td{background:var(--panel);text-align:center;padding:6px;font-size:22px;font-weight:800}
table.cr td.n{color:var(--text)} table.cr td.closed{color:var(--dim)}
.mk{color:var(--text)} .mk.c{color:var(--good)}
.overlay{position:fixed;inset:0;background:#000a;display:flex;align-items:center;justify-content:center;padding:16px;z-index:5}
.panel{background:var(--card);border-radius:18px;padding:18px;width:min(560px,100%);box-shadow:0 10px 40px #000}
.panel h2{margin:0 0 8px}
.panel button{background:#3a3f45}
.panel .mult button.on{background:var(--active)}
@media(min-width:1200px){body:not(.nozoom){zoom:1.25}}
#infot{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--muted);flex:1;min-width:0;font-size:13px}
.logrow{gap:10px;cursor:pointer}
.lv-warn{color:var(--accent)!important} .lv-error{color:var(--bad)!important}
.logp{max-height:85vh;display:flex;flex-direction:column}
#logl{overflow:auto;font:12px/1.45 ui-monospace,Menlo,Consolas,monospace;background:#111;border-radius:10px;padding:10px;margin:8px 0;flex:1;min-height:200px}
#logl div{white-space:pre-wrap;word-break:break-word}
.lv-good{color:var(--good)!important}
.hcard{background:var(--panel);border-radius:12px;padding:10px 12px;font-size:14px;line-height:1.45}
.hcard b{font-size:20px}
#lfilt button{padding:7px 10px;font-size:14px}
.lbtns{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
.lbtns a{display:block;text-align:center;text-decoration:none;color:inherit;border-radius:12px;background:#3a3f45;padding:12px 14px}
#lcopy{width:100%;height:120px;margin-top:8px;font:11px ui-monospace,Menlo,Consolas,monospace;background:#111;color:var(--text);border-radius:10px;border:1px solid var(--line)}
.kp{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;margin-top:10px}
.kp button{padding:14px 0;font-weight:800;font-size:19px}
.mult{display:grid;grid-template-columns:repeat(3,1fr);gap:7px}
.mult button.on{background:var(--active)}
.banner{text-align:center}
.banner h2{font-size:34px}
.small{font-size:13px;color:var(--dim)}
.vbtn{font-size:14px;padding:8px 12px;background:var(--panel);flex:none}
.vbtn.on{background:var(--good);color:#111;font-weight:800}
.calbtn{width:100%;margin-top:10px;background:var(--panel)}
.warn{color:var(--accent);font-weight:700;margin:6px 0}
#cal{max-width:1100px;margin:0 auto}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.tabs button{background:var(--panel);font-weight:700}
.tabs button.on{background:var(--card);box-shadow:inset 0 -4px 0 var(--active)}
.calstep{display:flex;gap:10px;align-items:center;margin:6px 0 8px}
.calstep svg{width:150px;height:150px;flex:none;cursor:pointer}
#calmsg{font-weight:800;font-size:17px}
#calwrap{position:relative}
.calbox{width:100%;max-height:65vh;background:#000;border-radius:10px;overflow:auto;line-height:0;overscroll-behavior:contain}
#calinner{position:relative;width:100%;margin:0 auto}
.calbox img{width:100%;display:block;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
#calsvg{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
#loupe{position:absolute;top:8px;width:150px;height:150px;border:2px solid var(--accent);border-radius:50%;pointer-events:none;background:#000}
.good{color:var(--good)} .bad{color:var(--bad)}
#setup{max-width:1100px;margin:auto}
.accrow{display:flex;gap:10px;align-items:center;background:var(--panel);border-radius:12px;padding:10px 14px;margin:6px 0;cursor:pointer}
.accrow b{min-width:4.5em} .accrow.on{box-shadow:inset 4px 0 0 var(--accent)}
.accpics{position:relative;line-height:0;background:#000;border-radius:10px;overflow:hidden;width:100%}
.accpics img{width:100%;display:block}
.acctip{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border:3px solid var(--bad);border-radius:50%}
/* the whole screen, no page scroll: only the list scrolls. Tall screens: picture above the list; wide: beside it */
#acco,#cmpo,#sto,#snd,#reco,#scr{position:fixed;inset:0;z-index:5;background:var(--bg);display:flex;flex-direction:column;gap:10px;
padding:max(12px,env(safe-area-inset-top)) max(14px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left))}
#acco h2,#cmpo h2,#sto h2,#snd h2{margin:0;flex:1}
#acco .small,#cmpo .small,#sto .small,#snd .small{color:var(--muted)}
.accbody{flex:1;min-height:0;display:flex;flex-direction:column;gap:10px}
#accview,#cmpview{flex:none;display:flex;flex-direction:column;min-width:0}
#acclist,#cmplist{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}
.accrow:first-child{margin-top:0}
@media(min-aspect-ratio:1/1){.accbody{flex-direction:row-reverse}
#accview,#cmpview{flex:1;min-height:0} #acclist,#cmplist{flex:0 0 clamp(230px,28%,340px)}
.accstage{flex:1;min-height:0;display:flex;align-items:flex-start;justify-content:center}}
/* Storage: phone = the kinds, then one kind's files; wide = side by side */
.scard,.kind{background:var(--panel);border-radius:12px;padding:12px 14px;margin:0 0 8px}
.scard b{font-size:24px} .scard .dot{width:11px;height:11px;margin-right:6px}
.sbar{display:flex;gap:2px;height:22px;border-radius:8px;overflow:hidden;background:var(--card);margin:8px 0}
.sbar i{min-width:3px}
.skey{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:13px;color:var(--muted)}
.kind{cursor:pointer} .kind b{flex:1} .kind.on{background:var(--card);box-shadow:inset 4px 0 0 var(--accent)}
.sz{font-weight:800;white-space:nowrap}
.lim{height:6px;border-radius:3px;background:#3a3f45;margin:7px 0 5px;overflow:hidden} .lim i{display:block;height:100%}
.sbody{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain}
.frow{display:flex;gap:10px;align-items:center;background:var(--panel);border-radius:10px;padding:9px 14px;margin:0 0 6px}
.frow.op{cursor:pointer} .frow .ch{color:var(--muted);flex:0 0 12px} .frow .nm{flex:1;min-width:0;overflow-wrap:anywhere}
.frow .nm span{color:var(--muted)} .frow.in{margin-left:22px;padding:7px 14px;opacity:.9}
#sto.one #stocard,#sto.one #stokinds,#sto.one #storef,#sto:not(.one) #stofiles,#sto:not(.one) #stoback{display:none}
@media(min-width:900px){#sto #stocard,#sto #stokinds,#sto #stofiles,#sto #storef{display:block!important} #sto #stoback{display:none!important}
.sbody{overflow:hidden;display:grid;grid-template:auto minmax(0,1fr)/2fr 3fr;gap:4px 14px} #stocard{grid-column:span 2} #stokinds,#stofiles{overflow:auto}}
/* Announcer sounds */
.sg{display:flex;gap:4px} .sg button{padding:8px 11px;font-size:14px;background:#3a3f45} .sg button.on{background:var(--good);color:#111;font-weight:800}
.sg button:disabled{opacity:.4;cursor:default}
#sndbody{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain} #snd .frow button{font-size:14px;padding:8px 12px;flex:none}
#snd .frow .small{overflow-wrap:anywhere} #snd .frow .small.warn{margin:0;color:var(--accent)} #sndbody .start{margin-top:10px}
@media(max-width:599px){.opt.st{flex-direction:column;align-items:stretch;gap:8px} .st .sg button{flex:1}}
@media(min-width:900px){#sndrows{display:grid;grid-template-columns:1fr 1fr;gap:4px 18px}}
@media(max-width:899px){#sndrows{display:flex;flex-direction:column} #sndmiss{order:-1}}
button.opt{width:100%;padding:12px 14px;text-align:left} .more span+span{color:var(--muted)}
#scr h2{margin:0;flex:1;text-align:center} #scr .small{color:var(--muted);text-align:center}
#scrg{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain} #scrg>div{display:grid;grid-template-columns:repeat(auto-fill,minmax(54px,1fr));gap:7px}
#scrg button{padding:13px 0;font-weight:800;background:var(--panel)} #scrg .mine{box-shadow:inset 0 -4px 0 var(--good)}
#scrg .none{background:none;outline:1px dashed #888;outline-offset:-1px;color:var(--muted)}
.dt{display:inline-block;width:11px;height:11px;border-radius:3px;margin:0 6px 0 10px}
.opts{display:grid;gap:8px;margin:14px 0 10px} .opts button{text-align:left;padding:14px} #chgo .small{color:var(--muted)}
#sndall{margin:0 0 8px;font-weight:800}
#reco{align-items:center} #reco>*{width:100%;max-width:520px}
#recn{flex:1;text-align:center} #reco .small{color:var(--muted)} .recc{text-align:center;margin-top:14px;min-height:36px}
.say{font-weight:900;font-size:44px;line-height:1.1;text-align:center;margin:36px 0 30px} .say .small{font-weight:400;margin-bottom:8px}
#recb{display:block;margin:0 auto;width:150px;height:150px;border-radius:50%;background:var(--bad);color:#fff;font-size:40px;line-height:1}
#recb span{display:block;font-size:19px;font-weight:800;margin-top:8px}
#recb.on{animation:rp 1s ease-in-out infinite alternate} @keyframes rp{to{box-shadow:0 0 0 14px rgba(230,60,60,.3)}}
#recw{display:flex;gap:4px;align-items:center;justify-content:center;height:80px;background:var(--panel);border-radius:14px;margin-bottom:12px} #recw i{width:6px;border-radius:3px;background:var(--good)}
.three{display:grid;grid-template-columns:1fr 1fr 1.5fr;gap:8px} #reckeep{background:var(--good);color:#111;font-weight:800}
.accsvg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.dot{display:inline-block;width:14px;height:14px;border-radius:50%;flex:none;vertical-align:-1px}
.tabs .dot{margin-right:7px}
.above{display:block;margin:0 auto;width:min(100%,48vh);aspect-ratio:1/1}
@media(min-aspect-ratio:1/1){.accstage .above{width:auto;height:100%;max-width:100%}}
.above text{font:800 13px -apple-system,system-ui,sans-serif;fill:#fff;text-anchor:middle;dominant-baseline:central}
.cmpc{background:var(--panel);border-radius:12px;padding:12px 14px;margin:0 0 8px;cursor:pointer}
.cmpc.on{box-shadow:inset 4px 0 0 var(--accent)}
.cmpc .row b{flex:1} .cmpc .mm{font-size:22px;font-weight:800}
.cmpc button{margin-top:8px;width:100%;background:var(--card)} .cmpc button:disabled{opacity:.4;cursor:default}
.cmpc .go{background:var(--active);font-weight:800} .cmpc .save{background:var(--good);color:#111;font-weight:800}
.arrows{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px} .arrows button{margin:0;padding:12px 4px}
.two{display:flex;gap:8px}
.adjbox{position:relative;overflow:hidden;background:#0d0f10;border-radius:10px;touch-action:none;cursor:grab;user-select:none;-webkit-user-select:none}
#adjin{position:absolute} #adjimg{position:absolute;left:0;top:0;width:100%;height:100%;transform-origin:0 0;opacity:.75;pointer-events:none}
#adjsvg{position:absolute;inset:0;pointer-events:none} #adjsvg svg{width:100%;height:100%;max-width:none}
#tsto{position:fixed;inset:0;z-index:5;background:var(--bg);display:flex;flex-direction:column;gap:10px;
padding:max(12px,env(safe-area-inset-top)) max(14px,env(safe-area-inset-right)) max(12px,env(safe-area-inset-bottom)) max(14px,env(safe-area-inset-left))}
#tsto h2{margin:0;flex:1} #tsto .small{color:var(--muted)}
.tsbody{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;display:flex;flex-direction:column;gap:12px}
#tsleft{display:flex;flex-direction:column;gap:12px;flex:none}
#tsleft>button{background:var(--card)} #tsleft>.start{margin:0;font-size:18px;padding:14px;background:var(--good)}
.tscard{background:var(--panel);border-radius:14px;padding:14px}
.tsbig{font-size:38px;font-weight:900;line-height:1.1;margin-bottom:4px}
.tsbar{height:14px;border-radius:7px;background:var(--card);overflow:hidden;margin:12px 0 8px} .tsbar i{display:block;height:100%;background:var(--good)}
.tschips{display:flex;gap:8px;margin-top:10px} .tschips div{flex:1;background:var(--card);border-radius:10px;padding:8px 10px;font-size:14px;color:var(--muted)}
.tschips b{display:block;font-size:22px}
.tsover{display:grid;grid-template-columns:auto 1fr auto;gap:5px 12px;align-items:center;font-size:15px;margin:8px 0}
.tsover i{display:block;height:10px;border-radius:5px;background:#4a5157;min-width:3px} .tsover i.now{background:var(--good)}
#tslist{max-height:34vh;overflow:auto;margin-bottom:10px}
@media(min-aspect-ratio:1/1){.tsbody{flex-direction:row;overflow:hidden} #tsleft{flex:0 0 38%;overflow:auto} #tsright{flex:1;min-width:0;overflow:auto}}
.scams{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px;margin:10px 0}
.scam{background:var(--panel);border-radius:14px;padding:10px;border:2px solid transparent}
.scam.on{border-color:var(--good)}
.scam canvas{width:100%;display:block;background:#000;border-radius:8px;aspect-ratio:16/9}
.scam .row{justify-content:space-between;margin-top:8px}
.scam .nm{font-weight:800}
.scam label{display:flex;gap:8px;align-items:center;font-weight:800;font-size:17px}
.scam input[type=checkbox]{width:24px;height:24px}
#awake{position:fixed;left:0;bottom:0;width:2px;height:2px;opacity:.01;pointer-events:none}
#flash{position:fixed;inset:0;z-index:9;pointer-events:none;display:flex;align-items:center;justify-content:center;
font-weight:900;font-size:min(40vw,60vh);color:var(--accent);border:24px solid var(--accent);animation:fl .4s steps(2) infinite}
@keyframes fl{0%{background:#ffc80055;border-color:var(--accent);color:var(--accent)}50%{background:transparent;border-color:var(--bad);color:var(--bad)}}
</style></head><body>
<div id="flash" class="hidden">180</div>
<video id="awake" src="data:video/mp4;base64,@AWAKE@" playsinline disableremoteplayback x-webkit-airplay="deny" preload="auto" tabindex="-1" aria-hidden="true"></video>
<div id="menu" class="hidden">
  <div class="row"><h1 style="flex:1">dartvision</h1><button class="vbtn" onclick="toggleVoice()">Voice off</button><button onclick="openSettings()">&#9881; Settings</button></div>
  <div id="needset" class="hidden"><div class="panel" style="width:100%;margin:10px 0">
    <h2>Set up before playing</h2><div id="needmsg" class="title"></div>
    <button class="start" id="needbtn" style="background:var(--good);color:#111" onclick="needGo()"></button></div></div>
  <div id="menugame">
  <div class="sub">Game</div><div id="modes" class="list"></div>
  <div class="sub">Options</div><div id="opts"></div>
  <div class="sub">Players</div><div id="players"></div>
  <div class="row"><input id="pname" placeholder="Add a player" maxlength="14" autocomplete="off">
  <button onclick="addPlayer()">Add</button></div>
  <button id="startb" class="start" onclick="act({type:'start'})">Start</button>
  </div>
</div>
<div id="settings" class="hidden">
  <div class="row"><h1 style="flex:1">Settings</h1><button onclick="closeSettings()">Back</button></div>
  <div class="sub">Cameras</div>
  <div id="camwarn" class="warn hidden">No cameras set up yet - tap Set up cameras</div>
  <div id="setnote" class="small"></div>
  <button id="setopen" class="calbtn hidden" onclick="act({type:'setup_open'})">Set up cameras</button>
  <div id="calwarn" class="warn hidden"></div>
  <button id="calopen" class="calbtn hidden" onclick="openCal()">Calibrate cameras</button>
  <button id="cmpopen" class="calbtn hidden" onclick="openCmp()">Compare cameras</button>
  <div class="sub">Accuracy <span class="small">(from the darts saved while playing)</span></div>
  <div class="opt"><span>This game session</span><b id="accthis" style="color:var(--text)">-</b></div>
  <div class="opt"><span>All saved darts</span><b id="accall" style="color:var(--text)">-</b></div>
  <button class="calbtn" id="accbtn" onclick="openAcc()">Darts it got wrong</button>
  <button class="calbtn hidden" id="tstbtn" onclick="openTest()">Test the scoring</button>
  <div class="sub">Sound</div>
  <div class="opt"><span>Caller's voice on this phone / screen</span><button class="vbtn" onclick="toggleVoice()">Voice off</button></div>
  <div class="opt st"><span>Announcer</span><span class="sg" id="annc"><button data-v="mine" onclick="act({type:'announcer',v:'mine'})">My sounds</button><button data-v="computer" onclick="act({type:'announcer',v:'computer'})">Computer voice</button></span></div>
  <div class="opt st"><span>Call each dart</span><span class="sg" id="eachd"><button data-v="points" onclick="act({type:'each_dart',v:'points'})">Sixty</button><button data-v="segment" onclick="act({type:'each_dart',v:'segment'})">Treble twenty</button><button data-v="off" onclick="act({type:'each_dart',v:'off'})">Off</button></span></div>
  <button class="opt more" onclick="openSnd()"><span>Announcer sounds</span><span>&rsaquo;</span></button>
  <div class="small" id="sndnote" style="margin-top:6px"></div>
  <div class="sub">Light</div>
  <button id="tflash" class="calbtn" style="font-weight:800;color:var(--accent)" onclick="act({type:'test_flash'})">Test 180 flash</button>
  <div class="sub">Log and health</div>
  <div class="opt logrow" onclick="toggleLog()"><span id="hsum" style="flex:1;min-width:0;font-size:14px">health: not measured yet</span></div>
  <div class="opt logrow" onclick="toggleLog()"><span id="infot">connecting...</span><button>Show log</button></div>
  <div class="sub">Storage <span class="small">(what's saved and the space it takes)</span></div>
  <button id="stobtn" class="calbtn" style="margin-top:0" onclick="openSto()">Storage</button>
  <div class="sub">dartvision</div>
  <div class="opt"><span>Version</span><b id="ver" style="color:var(--text)"></b></div>
  <div class="small" id="updnote"></div>
  <button class="calbtn" onclick="if(confirm('Restart dartvision? It checks for an update first, so give it a minute.'))act({type:'restart'})">Restart and update</button>
  <button id="rebootb" class="calbtn hidden" onclick="if(confirm('Reboot the whole computer? dartvision starts again by itself (and updates) in a minute or two.'))act({type:'reboot'})">Reboot the Pi</button>
  <div class="small" style="margin-top:6px">Both install a newer version from GitHub if there is one, then start again. The page reconnects by itself.</div>
</div>
<div id="setup" class="hidden">
  <div class="row"><h1 style="flex:1">Cameras</h1></div>
  <div class="status" id="setmsg"></div>
  <div class="small">Tick the cameras on the board and turn each one so the <b>board is at the bottom</b> of its
   picture (darts pointing up). Keep each camera in the same USB port afterwards - that's how it's recognised.</div>
  <div id="scams" class="scams"></div>
  <div class="ctl" style="grid-template-columns:repeat(3,1fr)">
    <button onclick="setScan()">Look again</button>
    <button onclick="act({type:'setup_cancel'})">Cancel</button>
    <button id="setsave" style="background:var(--good);color:#111;font-weight:800" onclick="setSave()">Save</button>
  </div>
</div>
<div id="cal" class="hidden">
  <div class="row"><h1 style="flex:1;white-space:nowrap">Calibrate</h1><button id="caldone" onclick="closeCal()">Done</button></div>
  <div id="caltabs" class="tabs"></div>
  <div class="calstep"><svg id="calguide" viewBox="-240 -240 480 480"></svg>
    <div><div id="calmsg"></div><div class="small" id="calsub"></div>
    <div class="small" style="margin-top:4px">Tap a dot on the little board to place that one next.</div></div></div>
  <div class="row" style="margin-bottom:6px"><button onclick="calZoom(-1)">&minus;</button><b id="calz">1x</b>
    <button onclick="calZoom(1)">+</button><span class="small">tap = place the next point &middot; drag a point = nudge it &middot; drag the picture = move around</span></div>
  <div id="calwrap"><div class="calbox" id="calbox"><div id="calinner"><img id="calimg" alt=""><svg id="calsvg"></svg></div></div>
    <canvas id="loupe" class="hidden" width="300" height="300"></canvas></div>
  <div class="ctl">
    <button onclick="calUndo()">Undo</button><button id="calskip" onclick="calSkipIt()">Can't see it</button>
    <button onclick="calPic()">New picture</button><button id="calsave" onclick="calSave()">Save</button>
  </div>
  <button class="calbtn" onclick="calReset()">Start this camera again</button>
  <div class="status" id="calstat"></div>
  <div class="small" id="calfoot"></div>
</div>
<div id="play" class="hidden"><div class="wrap">
  <div>
    <div class="row"><div class="title" id="gtitle" style="flex:1"></div><button class="vbtn" onclick="toggleVoice()">Voice off</button></div>
    <div id="pcards"></div>
    <div class="darts" id="darts"></div>
    <div id="hint"></div>
    <div class="status" id="status"></div>
    <div class="ctl">
      <button onclick="act({type:'undo'})">Undo</button>
      <button onclick="act({type:'miss'})">Miss</button>
      <button onclick="act({type:'darts_out'})">Darts out</button>
      <button onclick="if(confirm('Leave this game?'))act({type:'menu'})">Menu</button>
    </div>
  </div>
  <div><div id="table"></div><svg id="board" class="board" viewBox="-240 -240 480 480"></svg></div>
</div></div>
<div id="kpo" class="overlay hidden" onclick="if(event.target===this)closeKp()"><div class="panel">
  <h2 id="kpt">Dart</h2>
  <div class="mult"><button data-m="S" class="on">Single</button><button data-m="D">Double</button><button data-m="T">Treble</button></div>
  <div class="kp" id="kp"></div>
  <div class="kp"><button onclick="pick('SB')" style="grid-column:span 2">Outer bull</button>
  <button onclick="pick('DB')" style="grid-column:span 2">Bull</button><button onclick="pick('MISS')">Miss</button></div>
  <button style="width:100%;margin-top:10px" onclick="closeKp()">Cancel</button>
</div></div>
<div id="bano" class="overlay hidden"><div class="panel banner">
  <h2 id="bant"></h2><div id="banl" class="title"></div><br>
  <button class="start" id="banb" onclick="act({type:'next_leg'})"></button>
  <div class="small" style="margin-top:8px">a dart was wrong? close this and tap it</div>
  <button style="margin-top:8px" onclick="hideBanner=true;render()">Close</button>
</div></div>
<div id="lost" class="overlay hidden"><div class="panel banner">
  <h2 id="lostt">Lost connection</h2><div id="lostl" class="title"></div><br>
  <div class="small">This page reconnects by itself when dartvision is running again.</div>
</div></div>
<div id="acco" class="hidden">
  <div class="row"><h2>Darts it got wrong</h2><button onclick="closeAcc()">Close</button></div>
  <div class="small">Newest first. Tap one to see what each camera saw. Red ring: where that camera put the tip.</div>
  <div class="accbody"><div id="accview"></div><div id="acclist"></div></div></div>
<div id="tsto" class="hidden">
  <div class="row"><h2>Test the scoring</h2><button onclick="closeTest()">Close</button></div>
  <div class="small">Scores your saved darts again with this version, to see if it's getting better. Nothing is changed or deleted.</div>
  <div class="tsbody"><div id="tsleft"></div><div id="tsright"></div></div></div>
<div id="cmpo" class="hidden">
  <div class="row"><h2>Compare cameras</h2><button onclick="loadCmp()">Refresh</button><button onclick="closeCmp()">Close</button></div>
  <div class="small">Take the darts out first. White: the real board. Coloured: where each camera thinks the double and treble rings are.</div>
  <div class="accbody"><div id="cmpview"></div><div id="cmplist"></div></div></div>
<div id="sto" class="hidden">
  <div class="row"><button id="stoback" onclick="stoPick('')">&lsaquo; Back</button><h2 id="stot">Storage</h2><button id="storef" onclick="loadSto()">Refresh</button><button onclick="closeSto()">Close</button></div>
  <div class="sbody" id="stobody"><div id="stocard"></div><div id="stokinds"></div><div id="stofiles"></div></div></div>
<div id="snd" class="hidden">
  <div class="row"><h2>Announcer sounds</h2><button onclick="closeSnd()">Close</button></div>
  <div id="sndbody"><div class="scard"><span id="sndn"></span><div class="small">Name files by what they say: 60.wav, bust.wav, gameon.wav</div>
   <button class="start" id="sndadd" onclick="sndPick('')">Add sounds</button>
   <div class="small" id="sndmsg" style="margin-top:6px"></div></div>
   <input type="file" id="sndf" class="hidden" accept=".wav,audio/wav,audio/x-wav" multiple onchange="sndUp(this)">
   <div id="sndrows"></div>
   <button class="calbtn hidden" id="snddel" style="color:var(--bad)" onclick="sndClear()">Remove all sounds</button></div></div>
<div id="scr" class="hidden">
  <div class="row"><button onclick="scrClose()">&lsaquo; Back</button><h2>Turn scores</h2><span style="width:76px"></span></div>
  <div class="small">Tap a number to hear it or change it.</div>
  <div id="scrg"><div id="scrn"></div></div>
  <div class="small"><i class="dt" style="background:var(--good)"></i>recorded by you<i class="dt" style="border:1px dashed #888"></i>no sound, computer voice</div></div>
<div id="reco" class="hidden">
  <div class="row"><button onclick="recClose()">&lsaquo; List</button><span class="small" id="recn"></span><button id="recskip" onclick="recNext()">Skip</button></div>
  <div class="say"><div class="small">Say</div><span id="recsay"></span></div>
  <div id="recgo"><button id="recb" onclick="recTap()"></button></div>
  <div id="rectake"><div id="recw"></div><div class="three"><button onclick="recPlay()">&#9654; Play</button><button onclick="recRedo()">Redo</button><button id="reckeep" onclick="recKeep()"></button></div></div>
  <div class="small recc" id="recmsg"></div></div>
<div id="chgo" class="overlay hidden" onclick="if(event.target===this)chgClose()"><div class="panel">
  <div class="row"><div style="flex:1;min-width:0"><h2 id="chgt" style="margin:0"></h2><div class="small" id="chgf"></div></div><button id="chgp" onclick="chgPlay()">&#9654; Play</button></div>
  <div class="opts"><button id="chgr" onclick="chgRec()"></button><button id="chgw" onclick="sndPick(chgKey)"></button>
   <button id="chgu" onclick="chgDo('undo')">Put the old one back</button><button id="chgx" style="color:var(--bad)" onclick="chgDo('remove')">Remove it</button></div>
  <div class="small" id="chgm" style="min-height:36px"></div>
  <button style="width:100%" onclick="chgClose()">Close</button></div></div>
<div id="mico" class="overlay hidden"><div class="panel">
  <h2>Turn on the microphone</h2>
  <p>Your browser only lets a secure page use the microphone, so dartvision has one just for recording.</p>
  <p>It will warn you that <b>the connection isn't private</b>. That's expected: the page comes from your own computer, not the internet.</p>
  <p><b>iPhone, or Safari:</b> tap Show Details, then visit this website.<br><b>Chrome:</b> tap Advanced, then Proceed.</p>
  <p>Then tap <b>Allow</b> when it asks for the microphone.</p>
  <button class="start" style="margin-top:4px;background:var(--good);color:#111" onclick="micGo()">Continue</button>
  <button style="width:100%;margin-top:8px" onclick="$('mico').classList.add('hidden')">Cancel</button></div></div>
<div id="logo" class="overlay hidden" onclick="if(event.target===this)toggleLog()"><div class="panel logp">
  <h2>Log</h2>
  <div class="hcard" id="hcard"></div>
  <div class="tabs" id="lfilt" style="margin:8px 0 0"></div>
  <div id="logl"></div>
  <div class="lbtns"><button onclick="copyReport()">Copy for sharing</button>
   <a href="/report.txt?download=1" download>Download</a><button onclick="toggleLog()">Close</button></div>
  <div class="small" id="lmsg" style="margin-top:6px">Copy or Download gives one text file: version, settings, health and the log - paste or send it to Claude.</div>
  <textarea id="lcopy" class="hidden" readonly></textarea></div></div>
<script>
let voiceOn=false, lastCall=null, flashT=0;
try{voiceOn=localStorage.getItem('dv_voice')==='1'}catch(e){}
function updV(){document.querySelectorAll('.vbtn').forEach(b=>{b.textContent=voiceOn?'Voice on':'Voice off';b.classList.toggle('on',voiceOn)})}
// Calls are said one after another: your clips through one audio player, words by the phone's own voice.
// A passing call (one dart, "you require") is soon out of date, so the next call takes over from it.
// Browsers only allow sound after a tap, so the player is started by the first tap on the page.
const PASSING=/^(dart|points|require)_/;
let AC=null, sayL=[], sayNow=null, rawFor='';const bufs=new Map(), raws=new Map();
function audioOn(){try{if(!AC){AC=new (window.AudioContext||window.webkitAudioContext)();
  if(navigator.audioSession)navigator.audioSession.type='playback'}      // iPhone: play even with the silent switch on
 if(AC.state!=='running')AC.resume().catch(()=>{})}catch(e){}}
addEventListener('click',()=>{if(voiceOn)audioOn()},true);
async function clipBuf(n){let b=bufs.get(n);bufs.delete(n);
 if(!b){let d=raws.get(n);if(!d){const r=await fetch('/sounds/play/'+n);if(!r.ok)throw 0;d=await r.arrayBuffer();raws.set(n,d)}
  b=await new Promise((ok,no)=>AC.decodeAudioData(d.slice(0),ok,no))}
 bufs.set(n,b);if(bufs.size>30)bufs.delete(bufs.keys().next().value);return b}      // the last 30 stay ready to play
// Fetch every clip ahead of time, one at a time, so no call waits for the Pi (it's busy when a dart lands).
async function fetchClips(){const want=voiceOn&&S.announcer==='mine'?S.sounds+'':'';if(want===rawFor)return;rawFor=want;if(!want)return;
 try{const V=(await (await fetch('/sounds/list',{cache:'no-store'})).json()).versions;
  for(const n in V){if(rawFor!==want)return;const k=n+'?v='+V[n];if(raws.has(k))continue;
   try{const r=await fetch('/sounds/play/'+k);if(r.ok)raws.set(k,await r.arrayBuffer())}catch(e){}
   await new Promise(ok=>setTimeout(ok,20))}
  const live=new Set(Object.keys(V).map(n=>n+'?v='+V[n]));for(const k of [...raws.keys()])if(!live.has(k))raws.delete(k)}
 catch(e){rawFor=''}}
// run: {cut: stop it, set while it plays; off: it was stopped; begun: called when the sound starts}
async function playClips(l,run={}){if(!AC||AC.state!=='running')throw 0;const B=await Promise.all(l.map(clipBuf));
 for(const b of B){if(run.off)return;await new Promise(ok=>{const s=AC.createBufferSource(),g=AC.createGain();s.buffer=b;s.connect(g);g.connect(AC.destination);s.onended=ok;s.start();
  if(run.begun)run.begun();setTimeout(ok,b.duration*1000+500);
  run.cut=()=>{g.gain.setValueAtTime(1,AC.currentTime);g.gain.linearRampToValueAtTime(0,AC.currentTime+0.06);s.stop(AC.currentTime+0.07);ok()}})}}
function spoken(run){return new Promise(ok=>{const t0=Date.now(),i=setInterval(()=>{let b=false;try{b=speechSynthesis.speaking||speechSynthesis.pending}catch(e){}
 if((!b&&Date.now()-t0>250)||Date.now()-t0>8000)end()},60),end=()=>{clearInterval(i);ok()};
 run.cut=()=>{try{speechSynthesis.cancel()}catch(e){} setTimeout(end,60)}})}
function sayCall(x){sayL=sayL.filter(y=>!PASSING.test(y.sound)).slice(-2);x.at=performance.now();sayL.push(x);
 if(!sayNow)sayRun();else if(PASSING.test(sayNow.x.sound)){sayNow.off=true;if(sayNow.cut)sayNow.cut()}}
async function sayRun(){while(sayL.length){const x=sayL.shift(),run=sayNow={x};if(!voiceOn)continue;
  run.begun=()=>{const ms=Math.round(performance.now()-x.at);run.begun=null;if(ms>700)act({type:'voice_late',n:x.n,ms})};
  try{if(x.play&&x.play.length)try{await playClips(x.play,run);continue}catch(e){}
   if(x.text&&!run.off){speak(x.text);run.begun();await spoken(run)}}catch(e){}}
 sayNow=null}
function speak(t){try{const u=new SpeechSynthesisUtterance(t);u.lang='en-GB';
 const v=speechSynthesis.getVoices().find(v=>v.lang==='en-GB');if(v)u.voice=v;speechSynthesis.speak(u)}catch(e){}}
function toggleVoice(){voiceOn=!voiceOn;try{localStorage.setItem('dv_voice',voiceOn?'1':'0')}catch(e){}
 if(voiceOn){audioOn();speak('Voice on')}else try{speechSynthesis.cancel()}catch(e){} fetchClips();updV();poll()}
function flash(){$('flash').classList.remove('hidden');clearTimeout(flashT);flashT=setTimeout(()=>$('flash').classList.add('hidden'),3000)}
function calls(s){const c=s.calls||[],top=c.length?c[c.length-1].n:0;
 if(lastCall===null||top<lastCall){lastCall=top;return}
 c.filter(x=>x.n>lastCall).forEach(x=>{if(voiceOn&&s.web_voice)sayCall({...x,sound:x.sound||''});if(x.flash)flash()});lastCall=top}
let S={}, V=-1, kpDart=0, mult='S', hideBanner=false, lastLeg='';
const $=id=>document.getElementById(id);
const esc=t=>String(t).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function act(a){fetch('/action',{method:'POST',body:JSON.stringify(a)}).then(()=>setTimeout(poll,60))}
function addPlayer(){const n=$('pname').value.trim(); if(n){act({type:'add_player',name:n}); $('pname').value=''}}
$('pname').addEventListener('keydown',e=>{if(e.key==='Enter')addPlayer()});
document.querySelectorAll('.mult button').forEach(b=>b.onclick=()=>{mult=b.dataset.m;
  document.querySelectorAll('.mult button').forEach(x=>x.classList.toggle('on',x===b))});
(function(){let h='';for(let n=1;n<=20;n++)h+=`<button onclick="pick(mult+${n})">${n}</button>`;$('kp').innerHTML=h})();
function openKp(i){kpDart=i;$('kpt').textContent='Dart '+(i+1)+' was:';$('kpo').classList.remove('hidden')}
function closeKp(){$('kpo').classList.add('hidden')}
function pick(l){act({type:'set_dart',i:kpDart,label:l});closeKp()}
const SECT=[20,1,18,4,13,6,10,15,2,17,3,19,7,16,8,11,14,9,12,5];
function boardSVG(marks){const R=[6.35,15.9,99,107,162,170];let s='';
 const arc=(r0,r1,a0,a1,c)=>{const p=(r,a)=>[r*Math.sin(a),-r*Math.cos(a)];const[a,b]=p(r1,a0),[c2,d]=p(r1,a1),[e,f]=p(r0,a1),[g,h]=p(r0,a0);
  return `<path d="M${a} ${b}A${r1} ${r1} 0 0 1 ${c2} ${d}L${e} ${f}A${r0} ${r0} 0 0 0 ${g} ${h}Z" fill="${c}"/>`};
 s+='<circle r="226" fill="#1b1b1b"/>';
 for(let i=0;i<20;i++){const a0=(i*18-9)*Math.PI/180,a1=(i*18+9)*Math.PI/180,dark=i%2==0,
  bg=dark?'#141414':'#ead9b5',ring=dark?'#d83030':'#249447';
  s+=arc(R[1],R[2],a0,a1,bg)+arc(R[2],R[3],a0,a1,ring)+arc(R[3],R[4],a0,a1,bg)+arc(R[4],R[5],a0,a1,ring);
  const t=(i*18)*Math.PI/180;s+=`<text x="${196*Math.sin(t)}" y="${-196*Math.cos(t)+6}" fill="#bbb" font-size="17" text-anchor="middle">${SECT[i]}</text>`}
 s+=`<circle r="${R[1]}" fill="#249447"/><circle r="${R[0]}" fill="#d83030"/>`;
 const col=['var(--m0)','var(--m1)','var(--m2)'];
 (marks||[]).forEach(m=>{s+=`<circle cx="${m.x}" cy="${-m.y}" r="9" fill="${col[m.i%3]}" stroke="#111" stroke-width="2"/>`});
 return s}
let setOpen=false;
function openSettings(){setOpen=true;render();scrollTo(0,0);loadAcc();loadTest()}
let ACC=null, accSel=null, accCam='', accWhich='after', accWires=true;
async function loadAcc(){try{const r=await fetch('/rec/accuracy',{cache:'no-store'});if(!r.ok)throw 0;ACC=await r.json()}catch(e){ACC=null}renderAcc()}
function accText(c,mode){if(!c||!c.saved)return 'nothing saved yet';
 const x=[];if(c.corrected)x.push(c.corrected+' corrected');if(c.entered)x.push(c.entered+' typed in');
 if(c.false)x.push(c.false+' false');if(c.unread)x.push(c.unread+" couldn't read");
 if(mode==='unknown'||c.pct==null)return (x.join(', ')||c.saved+' saved')+(mode==='unknown'?' (only misread darts are saved)':'');
 return `${c.right} of ${c.judged} right (${c.pct}%)`+(x.length?' - '+x.join(', '):'')}
function renderAcc(){const off=!ACC;$('accbtn').classList.toggle('hidden',off||!ACC.wrong.length);
 $('accthis').textContent=off?'recording is off':ACC.session?accText(ACC.this,ACC.save):'not recording';
 $('accall').textContent=off?'-':accText(ACC.all,ACC.save)+(ACC.sessions>1?` - ${ACC.sessions} sessions`:'');
 if(!$('acco').classList.contains('hidden'))renderAccList()}
function openAcc(){$('acco').classList.remove('hidden');document.documentElement.style.overflow='hidden';
 $('acclist').scrollTop=0;if(ACC&&ACC.wrong.length)accPick(0);else renderAccList()}
function closeAcc(){$('acco').classList.add('hidden');document.documentElement.style.overflow=''}
// The picture box is as big as fits and exactly the picture's shape (what's drawn on it is placed in %).
// Worked out as a ratio, so the page zoom on big screens doesn't matter.
function accFit(){const i=$('accimg');if(!i||!i.naturalWidth)return;const b=i.parentNode,s=b.parentNode.getBoundingClientRect();
 b.style.width=matchMedia('(min-aspect-ratio:1/1)').matches&&s.width?Math.min(100,100*s.height/s.width*i.naturalWidth/i.naturalHeight)+'%':''}
addEventListener('resize',accFit);
function accPick(i){accSel=i;const w=ACC.wrong[i];accCam=w.cams[0]||'';accWhich='after';renderAccList()}
function renderAccList(){const W=(ACC&&ACC.wrong)||[];
 const what=w=>w.source==='undone'?`<b>${esc(w.read)}</b> no dart there (undone)`:w.source==='unread'?`<b>?</b> couldn't read it`:
  `<b>${esc(w.true)}</b> read as ${esc(w.read)}${w.source==='entered'?' (typed in)':''}`;
 $('acclist').innerHTML=W.map((w,i)=>`<div class="accrow${i===accSel?' on':''}" onclick="accPick(${i})">${what(w)}<span class="small" style="margin-left:auto">${esc(w.session.slice(14,16)+'/'+w.session.slice(12,14))} ${esc(w.time.slice(0,5))}</span></div>`).join('')||'<div class="small">none</div>';
 const v=$('accview');if(accSel==null||!W[accSel]){v.innerHTML='';return}
 const w=W[accSel];if(!w.cams.length){v.innerHTML='<div class="small">No pictures kept for this one.</div>';return}
 const tip=w.tips[accCam];
 const bd=accWhich==='board';
 v.innerHTML=`<div class="tabs">${w.cams.map((c,j)=>`<button class="${c===accCam&&!bd?'on':''}" onclick="accCam=ACC.wrong[accSel].cams[${j}];if(accWhich==='board')accWhich='after';renderAccList()">${camDot(c,w.cams)}${esc(c)}</button>`).join('')}
  <button class="${accWhich==='before'?'on':''}" onclick="accWhich='before';renderAccList()">Before</button>
  <button class="${accWhich==='after'?'on':''}" onclick="accWhich='after';renderAccList()">After</button>
  <button class="${accWires&&accWhich!=='board'?'on':''}" onclick="accWires=accWhich==='board'||!accWires;if(accWhich==='board')accWhich='after';renderAccList()">Wires</button>
  <button class="${accWhich==='board'?'on':''}" onclick="accWhich='board';renderAccList()">All on the board</button></div>
  <div class="accstage">${bd?accBoard(w)+'</div>':`<div class="accpics"><img id="accimg" src="/rec/pic?id=${encodeURIComponent(w.id)}&cam=${encodeURIComponent(accCam)}&which=${accWhich}">
  <svg class="accsvg" id="accwires"></svg>${tip&&accWhich==='after'?'<div class="acctip" id="acctip"></div>':''}</div></div>`}`;
 if(bd)return;
 const img=$('accimg');img.onload=()=>{accFit();if(accWires)drawWires(w,accCam,img);const t=$('acctip');if(t&&tip){t.style.left=(100*tip[0]/img.naturalWidth)+'%';t.style.top=(100*tip[1]/img.naturalHeight)+'%'}}}
// one colour per camera, the same everywhere
const CAMC=['#3ca0ff','#ffc800','#ff5ac8','#5ad25a','#ff8a3c','#b48cff'];
function camCol(n,all){const m=/(\d+)$/.exec(n);return CAMC[(m?m[1]-1:Math.max(0,all.indexOf(n)))%CAMC.length]||CAMC[0]}
function camDot(n,all){return `<i class="dot" style="background:${camCol(n,all)}"></i>`}
async function drawWires(w,cam,img,into='accwires'){try{const r=await fetch(`/rec/wires?id=${encodeURIComponent(w.id)}&cam=${encodeURIComponent(cam)}`);const j=await r.json();
  const s=$(into);if(!s||!img.isConnected||!j.lines)return;const W=img.naturalWidth,H=img.naturalHeight,c=camCol(cam,w.cams);
  s.setAttribute('viewBox',`0 0 ${W} ${H}`);
  s.innerHTML=j.lines.map(l=>`<polyline points="${l.map(p=>p.join(',')).join(' ')}" fill="none" stroke="${c}" stroke-width="${W/500}"/>`).join('')}catch(e){}}
// ---- Test the scoring: the saved test darts scored again by this version
let TS=null,tsTab='',tsSel=null,tsCam='',tsWhich='after',tsT=0,tsWait=0;
const tsOpen=()=>!$('tsto').classList.contains('hidden');
async function loadTest(){clearTimeout(tsT);let ok=false;
 try{const r=await fetch('/rec/test',{cache:'no-store'});if(r.ok||r.status===404){TS=r.ok?await r.json():null;ok=true}}catch(e){}
 $('tstbtn').classList.toggle('hidden',!TS);
 if(TS&&TS.running)tsWait=0;
 if(tsOpen()){if(ok)renderTest();if(!ok||TS&&TS.running||tsWait-->0)tsT=setTimeout(loadTest,1000)}}
function openTest(){$('tsto').classList.remove('hidden');document.documentElement.style.overflow='hidden';tsTab='';tsSel=null;loadTest()}
function closeTest(){$('tsto').classList.add('hidden');document.documentElement.style.overflow='';clearTimeout(tsT)}
function tsGo(b){b.disabled=true;tsTab='';tsSel=null;tsWait=4;act({type:'test_start'});clearTimeout(tsT);tsT=setTimeout(loadTest,400)}
function tsStop(b){b.disabled=true;b.textContent='Stopping...';act({type:'test_stop'})}
function tsLeft(s){return s==null?'':s>90?` About ${Math.round(s/60)} minutes left.`:s>45?' About a minute left.':' Nearly done.'}
const tsTrue=d=>d.true==='FALSE'?'No dart':d.true==='MISS'?'Miss':d.true, tsSay=v=>v==='?'?'unreadable':v==='nothing'?'no dart seen':v==='MISS'?'a miss':v;
const tsRow=d=>d.is==='fixed'?`now right, was ${tsSay(d.was)}`:`now: ${tsSay(d.now)}`;
function renderTest(){const L=$('tsleft'),R=$('tsright'),r=TS&&TS.result;
 if(TS&&TS.running){R.innerHTML='';L.innerHTML=`<div class="tscard"><div class="tsbig">${TS.done} of ${TS.total}</div><div class="tsbar"><i style="width:${100*TS.done/TS.total}%"></i></div>
  <div class="small">${TS.right} right so far.${tsLeft(TS.left_s)} You can close this and come back. Starting a game stops it.</div></div><button onclick="tsStop(this)">Stop</button>`;return}
 const err=TS&&TS.error?`<div class="warn">${esc(TS.error)}</div>`:'',n=TS?TS.saved:0;
 if(!r){R.innerHTML='';L.innerHTML=err+`<div class="tscard">${n?`<div class="tsbig">${n} dart${n===1?'':'s'}</div><div class="small">saved to test with. The more you play, and correct, the better the test.</div>`
  :'No darts saved to test with yet. Play a game and correct any dart it gets wrong.'}</div>${n?'<button class="start" onclick="tsGo(this)">Start the test</button>':''}`;return}
 const chip=(k,c,w)=>`<div><b style="color:${k?c:'var(--text)'}">${k} ${w}</b>since ${esc(r.since)}</div>`;
 L.innerHTML=err+`<div class="tscard"><div class="tsbig">${r.right} of ${r.total} right</div>
  <div class="small">${(100*r.right/Math.max(1,r.total)).toFixed(1)}%. Lower than in a game, because this set keeps every dart it got wrong. Tested ${esc(r.time.slice(8,10)+'/'+r.time.slice(5,7)+r.time.slice(10))} on ${esc(r.version)}.</div>
  <div class="tschips">${chip(r.fixed,'var(--good)','fixed')}${chip(r.broken,'var(--bad)','broken')}</div></div>
  ${r.over.length?`<div class="tscard"><b>Over time</b><div class="tsover">${r.over.map((o,i)=>`<span>${esc(o.name)}</span><i class="${i===r.over.length-1?'now':''}" style="width:${o.pct}%"></i><b>${o.pct.toFixed(1)}%</b>`).join('')}</div>
  <div class="small">On the ${r.same} darts that all of these were tested on.</div></div>`:''}
  <button class="start" onclick="tsGo(this)">Test again</button><button onclick="tsCopy()">Copy results</button><div class="small" id="tsmsg"></div><textarea id="tscopy" class="hidden" style="width:100%;height:120px" readonly></textarea>`;
 tsDarts()}
function tsDarts(){const r=TS.result,by=k=>r.darts.filter(d=>d.is===k),T=[['broken','Broken'],['wrong','Still wrong'],['fixed','Fixed']];
 if(!tsTab)tsTab=(T.find(t=>by(t[0]).length)||T[1])[0];
 const D=by(tsTab);if(!D.some(d=>d.id===tsSel)){tsSel=D.length?D[0].id:null;tsWhich='after';tsCam=''}
 const top=$('tslist')?$('tslist').scrollTop:0,d=D.find(x=>x.id===tsSel);
 if(d&&!d.cams.includes(tsCam))tsCam=d.cams[0]||'';
 const tip=d&&d.tips[tsCam],id=d&&'testset/'+d.id;
 $('tsright').innerHTML=`<div class="tabs">${T.map(t=>`<button class="${t[0]===tsTab?'on':''}" onclick="tsTab='${t[0]}';tsSel=null;tsDarts()">${t[1]} ${by(t[0]).length}</button>`).join('')}</div>
  <div id="tslist">${D.map(x=>`<div class="accrow${x.id===tsSel?' on':''}" onclick="tsSel='${esc(x.id)}';tsDarts()"><b>${esc(tsTrue(x))}</b> ${esc(tsRow(x))}<span class="small" style="margin-left:auto">${x.id.slice(12,14)}/${x.id.slice(10,12)}</span></div>`).join('')||'<div class="small">none</div>'}</div>
  ${d&&tsCam?`<div class="tabs">${d.cams.map((c,j)=>`<button class="${c===tsCam?'on':''}" onclick="tsCam=TS.result.darts.find(x=>x.id===tsSel).cams[${j}];tsDarts()">${camDot(c,d.cams)}${esc(c)}</button>`).join('')}
  <button class="${tsWhich==='before'?'on':''}" onclick="tsWhich='before';tsDarts()">Before</button><button class="${tsWhich==='after'?'on':''}" onclick="tsWhich='after';tsDarts()">After</button></div>
  <div class="accpics"><img id="tsimg" src="/rec/pic?id=${encodeURIComponent(id)}&cam=${encodeURIComponent(tsCam)}&which=${tsWhich}"><svg class="accsvg" id="tswires"></svg>${tip&&tsWhich==='after'?'<div class="acctip" id="tstip"></div>':''}</div>
  <div class="small" style="margin-top:6px">${tip?'Red ring: where this camera puts the tip now.':"This camera isn't used for the score now."}</div>`:''}`;
 $('tslist').scrollTop=top;
 const img=$('tsimg');if(img)img.onload=()=>{drawWires({id,cams:d.cams},tsCam,img,'tswires');const t=$('tstip');if(t){t.style.left=100*tip[0]/img.naturalWidth+'%';t.style.top=100*tip[1]/img.naturalHeight+'%'}}}
function tsCopy(){const r=TS.result,line=d=>`${d.is}: ${d.id} really ${d.true==='FALSE'?'no dart':d.true}, now ${d.now}, in the game ${d.then}`;
 const t=[`dartvision scoring test, ${r.version}, ${r.time}`,`${r.right} of ${r.total} right; ${r.fixed} fixed, ${r.broken} broken since ${r.since}`,
  `on the same ${r.same} darts: `+r.over.map(o=>`${o.name} ${o.pct}%`).join(', '),...r.darts.map(line)].join('\n');
 const box=$('tscopy'),msg=$('tsmsg');box.value=t;box.classList.remove('hidden');box.focus();box.select();try{box.setSelectionRange(0,t.length)}catch(e){}
 let ok=false;try{ok=document.execCommand('copy')}catch(e){}
 if(ok)box.classList.add('hidden');msg.textContent=ok?'Copied - paste it into the chat with Claude':'Your browser blocked copying: the text is selected below - use Copy'}
// The board from above, in mm (y up on the board, down on the screen)
const BR=[6.35,15.9,99,107,162,170],SEC=[20,1,18,4,13,6,10,15,2,17,3,19,7,16,8,11,14,9,12,5];
function boardPt(r,deg){const t=deg*Math.PI/180;return [r*Math.cos(t),-r*Math.sin(t)]}
function boardSvg(R,under,over,line,clear){let s='';
 for(const r of BR)s+=`<circle r="${r}" fill="none"/>`;
 for(let i=0;i<20;i++){const a=boardPt(15.9,81-18*i),b=boardPt(170,81-18*i);s+=`<line x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}"/>`}
 let n='';for(let i=0;i<20;i++){const p=boardPt(188,90-18*i);n+=`<text x="${p[0].toFixed(1)}" y="${p[1].toFixed(1)}" stroke="#000" stroke-width="3" paint-order="stroke">${SEC[i]}</text>`}
 return `<svg class="above" viewBox="${-R} ${-R} ${2*R} ${2*R}">${clear?'':`<circle r="${R}" fill="#0d0f10"/>`}${under}<g stroke="#fff" stroke-width="${line}">${s}</g>${over}${n}</svg>`}
function accBoard(w){let o='';
 for(const [c,[p,u]] of Object.entries(w.lines||{})){const k=camCol(c,w.cams),b=p[0]*u[0]+p[1]*u[1],q=Math.sqrt(Math.max(0,b*b-p[0]*p[0]-p[1]*p[1]+215*215));
  const at=t=>[p[0]+u[0]*t,-(p[1]+u[1]*t)],a=at(-b-q),z=at(-b+q);
  o+=`<line x1="${a[0]}" y1="${a[1]}" x2="${z[0]}" y2="${z[1]}" stroke="${k}" stroke-width="2"/>`}
 if(w.pos)o+=`<circle cx="${w.pos[0]}" cy="${-w.pos[1]}" r="6" fill="none" stroke="#e63c3c" stroke-width="3"/>`;
 return boardSvg(215,'',o,.8)}
let CMP=null, cmpCam='', cmpPic=true, cmpN=0, cmpUndo=null, cmpNote='', ADJ=null;
function openCmp(){cmpCam='';cmpUndo=null;cmpNote='';ADJ=null;$('cmpo').classList.remove('hidden');document.documentElement.style.overflow='hidden';
 document.body.classList.add('nozoom');loadCmp()}
function closeCmp(){if(!adjLeave())return false;$('cmpo').classList.add('hidden');document.documentElement.style.overflow='';document.body.classList.remove('nozoom');return true}
async function loadCmp(){if(!adjLeave())return;CMP=null;$('cmplist').innerHTML='<div class="small">Taking a picture from each camera...</div>';
 try{const r=await fetch('/calib/check',{cache:'no-store'});if(!r.ok)throw 0;CMP=await r.json();cmpN=Date.now();renderCmp()}
 catch(e){$('cmpview').innerHTML='';$('cmplist').innerHTML='<div class="warn">Couldn\'t get pictures from the cameras.</div>'}}
function cmpPick(i){if(!CMP||!adjLeave())return;cmpCam=i<0?'':CMP.cameras[i].name;renderCmp()}
function cmpFix(i){const n=CMP.cameras[i].name;if(closeCmp())openCal(n)}
// A camera's rings: the real ones, moved by the gaps measured at each wire
function ringSvg(c,k){let o='';
 for(const [bed,ro,ri] of [['double',170,162],['treble',107,99]]){const P=c.points.filter(p=>p.bed===bed),by={};P.forEach(p=>by[p.wire]=p);
  for(const p of P){const d=81-18*p.wire,a=boardPt(ri,d),b=boardPt(ro,d);
   o+=`<line x1="${a[0]+p.dx}" y1="${a[1]-p.dy}" x2="${b[0]+p.dx}" y2="${b[1]-p.dy}"/>`;
   const q=by[(p.wire+1)%20];if(!q)continue;
   for(const r of [ro,ri]){const pts=[];for(let j=0;j<=9;j++){const f=j/9,e=boardPt(r,d-18*f);pts.push((e[0]+p.dx+(q.dx-p.dx)*f).toFixed(2)+','+(e[1]-p.dy-(q.dy-p.dy)*f).toFixed(2))}
    o+=`<polyline points="${pts.join(' ')}"/>`}}}
 return `<g fill="none" stroke="${k}" stroke-width="2" stroke-linecap="round">${o}</g>`}
function cmpWord(t){return t==null?["couldn't measure it",'lv-warn']:t<1.5?['good','good']:t<2.5?['a bit out','lv-warn']:['far out','bad']}
function cmpState(c){return !c.calibrated?['not calibrated','bad']:!c.picture?['no picture','bad']:cmpWord(c.typical)}
function cmpTabs(C,N){return `<div class="tabs"><button class="${cmpCam?'':'on'}" onclick="cmpPick(-1)">All</button>${C.map((c,i)=>`<button class="${c.name===cmpCam?'on':''}" onclick="cmpPick(${i})">${camDot(c.name,N)}${esc(c.name)}</button>`).join('')}
  <button class="${cmpPic?'on':''}" onclick="cmpPic=!cmpPic;renderCmp()">Picture</button></div>`}
function renderCmp(){if(!CMP)return;if(ADJ)return renderAdj();
 const C=CMP.cameras,N=C.map(c=>c.name),show=C.filter(c=>!cmpCam||c.name===cmpCam),R=CMP.r;
 const pic=cmpPic&&show.some(c=>c.calibrated&&c.picture)?`<image href="/calib/above?${cmpCam?'cam='+encodeURIComponent(cmpCam)+'&':''}t=${cmpN}" x="${-R}" y="${-R}" width="${2*R}" height="${2*R}" opacity=".6"/>`:'';
 $('cmpview').innerHTML=cmpTabs(C,N)+`<div class="accstage">${boardSvg(R,pic,show.map(c=>ringSvg(c,camCol(c.name,N))).join(''),.8)}</div>`;
 $('cmplist').innerHTML=(cmpNote?`<div class="cmpc" style="cursor:default"><div class="good">${esc(cmpNote)}</div>${cmpUndo?'<button onclick="cmpUndoSave()">Put the old one back</button>':''}</div>`:'')+
  C.map((c,i)=>{const [t,k]=cmpState(c),adj=c.handles&&c.handles.length;return `<div class="cmpc${c.name===cmpCam?' on':''}" onclick="cmpPick(${i})"><div class="row">${camDot(c.name,N)}<b>${esc(c.name)}</b><span class="mm ${k}">${c.typical==null?'':c.typical.toFixed(1)+' mm'}</span></div>
  <div class="${k}">${t}</div>${c.worst==null?'':`<div class="small">Worst ${c.worst.toFixed(1)} mm, at the ${c.worst_at[0]} / ${c.worst_at[1]} wire</div>`}
  <button onclick="event.stopPropagation();${adj?'adjOpen':'cmpFix'}(${i})">${adj?'Adjust':'Calibrate'} ${esc(c.name)}</button></div>`}).join('')}
// ---- adjusting one camera on the board. H maps the board (mm) to the camera's picture. Its picture,
// laid flat with the saved H, is moved about under the white board; what's under it then is the new H.
const mul=(A,B)=>A.map(r=>[0,1,2].map(j=>r[0]*B[0][j]+r[1]*B[1][j]+r[2]*B[2][j]));
function inv3(m){const [[a,b,c],[d,e,f],[g,h,i]]=m,D=a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g);
 return [[e*i-f*h,c*h-b*i,b*f-c*e],[f*g-d*i,a*i-c*g,c*d-a*f],[d*h-e*g,b*g-a*h,a*e-b*d]].map(r=>r.map(v=>v/D))}
function mapPt(H,p){const w=H[2][0]*p[0]+H[2][1]*p[1]+H[2][2];return [(H[0][0]*p[0]+H[0][1]*p[1]+H[0][2])/w,(H[1][0]*p[0]+H[1][1]*p[1]+H[1][2])/w]}
// the H that takes 4 board points to 4 picture points (null if they're in a line)
function fit4(from,to){const M=[];from.forEach(([x,y],i)=>{const [u,v]=to[i];M.push([x,y,1,0,0,0,-u*x,-u*y,u],[0,0,0,x,y,1,-v*x,-v*y,v])});
 for(let c=0;c<8;c++){let p=c;for(let r=c+1;r<8;r++)if(Math.abs(M[r][c])>Math.abs(M[p][c]))p=r;
  if(Math.abs(M[p][c])<1e-9)return null;[M[c],M[p]]=[M[p],M[c]];
  for(let r=0;r<8;r++)if(r!==c){const f=M[r][c]/M[c][c];for(let k=c;k<9;k++)M[r][k]-=f*M[c][k]}}
 const h=M.map((r,i)=>r[8]/r[i]);return [[h[0],h[1],h[2]],[h[3],h[4],h[5]],[h[6],h[7],1]]}
function adjLeave(){if(ADJ&&ADJ.hist.length&&!confirm(`Leave without saving the changes to ${ADJ.c.name}?`))return false;ADJ=null;return true}
function adjOpen(i){if(!adjLeave())return;const c=CMP.cameras[i];cmpCam=c.name;cmpNote='';cmpUndo=null;
 ADJ={c,H0:c.H,H:c.H,m:c,hist:[],sel:2,zoom:false,msg:'',busy:false,seq:0,home:c.handles.map(t=>c.mm[c.targets.indexOf(t)]),drag:null};renderCmp()}
function adjCancel(){if(adjLeave())renderCmp()}
function renderAdj(){const A=ADJ,c=A.c,C=CMP.cameras,N=C.map(x=>x.name),R=CMP.r;
 $('cmpview').innerHTML=cmpTabs(C,N)+`<div class="accstage"><div class="above adjbox" id="adjbox"><div id="adjin"><img id="adjimg" draggable="false" src="/calib/above?cam=${encodeURIComponent(c.name)}&t=${cmpN}"><div id="adjsvg"></div></div></div></div>`;
 $('adjimg').style.display=cmpPic?'':'none';const b=$('adjbox');b.onpointerdown=adjDown;b.onpointermove=adjMove;b.onpointerup=b.onpointercancel=adjUp;
 adjPanel();adjDraw()}
function adjPanel(){const A=ADJ,[t,k]=cmpWord(A.m.typical),n=A.hist.length;
 $('cmplist').innerHTML=`<div class="cmpc on" style="cursor:default"><div class="row">${camDot(A.c.name,CMP.cameras.map(x=>x.name))}<b>Adjusting ${esc(A.c.name)}</b><span class="mm ${k}">${A.m.typical==null?'':A.m.typical.toFixed(1)+' mm'}</span></div>
  <div class="${k}">${t}${n&&A.c.typical!=null?` <span class="small">(saved one: ${A.c.typical.toFixed(1)} mm)</span>`:''}</div>
  <button class="go" ${A.busy?'disabled':''} onclick="adjAuto()">${A.busy?'Working...':'Line it up for me'}</button>${A.msg?`<div class="small" style="margin-top:6px">${esc(A.msg)}</div>`:''}
  <div class="small" style="margin-top:10px">Or tap a dot, then drag it or use the arrows, until the picture's wires sit on the white ones.</div>
  <div class="arrows"><i></i><button aria-label="Up" onclick="adjNudge(0,1)">&#9650;</button><i></i><button aria-label="Left" onclick="adjNudge(-1,0)">&#9664;</button><button onclick="adjZoom()">${A.zoom?'Zoom out':'Zoom in'}</button><button aria-label="Right" onclick="adjNudge(1,0)">&#9654;</button><i></i><button aria-label="Down" onclick="adjNudge(0,-1)">&#9660;</button><i></i></div>
  <div class="two"><button ${n?'':'disabled'} onclick="adjUndo()">Undo</button><button onclick="adjCancel()">Cancel</button></div>
  <button class="save" ${n&&!A.busy?'':'disabled'} onclick="adjSave()">Save ${esc(A.c.name)}</button>
  <button onclick="cmpFix(${CMP.cameras.indexOf(A.c)})">Start again from scratch</button></div>`}
function adjDraw(){const A=ADJ,b=$('adjbox');if(!A||!b)return;const R=CMP.r,z=A.zoom?3:1,h=A.home[A.sel],W=b.clientWidth*z,k=W/(2*R),inr=$('adjin');
 const lim=v=>Math.min(0,Math.max(b.clientWidth-W,v));inr.style.width=inr.style.height=W+'px';
 inr.style.left=lim(b.clientWidth/2-(h[0]+R)*k)+'px';inr.style.top=lim(b.clientWidth/2-(R-h[1])*k)+'px';
 const T=[[k,0,k*R],[0,-k,k*R],[0,0,1]];let m=mul(mul(T,mul(inv3(A.H),A.H0)),inv3(T));m=m.map(r=>r.map(v=>v/m[2][2]));
 $('adjimg').style.transform=`matrix3d(${[m[0][0],m[1][0],0,m[2][0],m[0][1],m[1][1],0,m[2][1],0,0,1,0,m[0][2],m[1][2],0,1].join(',')})`;
 const col=camCol(A.c.name,CMP.cameras.map(x=>x.name)),d=A.drag&&A.drag.d||[0,0];
 const dots=A.home.map((p,i)=>`<circle cx="${p[0]+(i===A.sel?d[0]:0)}" cy="${-p[1]-(i===A.sel?d[1]:0)}" r="${7/z}" fill="${i===A.sel?col:'#0008'}" fill-opacity="${i===A.sel?.45:1}" stroke="${col}" stroke-width="${2.5/z}"/>`).join('');
 $('adjsvg').innerHTML=boardSvg(R,'',(A.drag||A.busy?'':ringSvg(A.m,col))+dots,A.zoom?.5:.8,true)}
function adjAt(e){const r=$('adjin').getBoundingClientRect(),R=CMP.r;return [(e.clientX-r.left)/r.width*2*R-R,R-(e.clientY-r.top)/r.height*2*R]}
// the picture pulled by one dot: the other three stay where they are
function adjPull(H,sel,d){const p=ADJ.home.map(q=>mapPt(H,q)),b=ADJ.home.map((q,i)=>i===sel?[q[0]+d[0],q[1]+d[1]]:q);return fit4(b,p)}
function adjDown(e){const A=ADJ;if(!A||A.busy)return;e.preventDefault();const p=adjAt(e);let n=-1,best=A.zoom?12:30;
 A.home.forEach((q,i)=>{const g=Math.hypot(q[0]-p[0],q[1]-p[1]);if(g<best){best=g;n=i}});
 if(n>=0&&n!==A.sel){A.sel=n;if(A.zoom){adjDraw();return}}
 try{$('adjbox').setPointerCapture(e.pointerId)}catch(_){}
 A.drag={id:e.pointerId,p,H:A.H,d:[0,0]};adjDraw()}
function adjMove(e){const A=ADJ,g=A&&A.drag;if(!g||e.pointerId!==g.id)return;const p=adjAt(e),d=[p[0]-g.p[0],p[1]-g.p[1]],l=Math.hypot(...d),f=l>40?40/l:1;
 const H=adjPull(g.H,A.sel,[d[0]*f,d[1]*f]);if(H){g.d=[d[0]*f,d[1]*f];A.H=H;adjDraw()}}
function adjUp(e){const A=ADJ,g=A&&A.drag;if(!g||e.pointerId!==g.id)return;A.drag=null;
 if(Math.hypot(...g.d)<.2){A.H=g.H;adjDraw();return}A.hist.push(g.H);A.msg='';adjMeasure()}
function adjNudge(x,y){const A=ADJ;if(!A||A.busy||A.drag)return;const H=adjPull(A.H,A.sel,[x*.5,y*.5]);if(!H)return;A.hist.push(A.H);A.H=H;A.msg='';adjMeasure()}
function adjUndo(){const A=ADJ;if(!A||A.busy||!A.hist.length)return;A.H=A.hist.pop();A.msg='';adjMeasure()}
function adjZoom(){ADJ.zoom=!ADJ.zoom;adjPanel();adjDraw()}
async function adjPost(path,o){const r=await fetch(path,{method:'POST',body:JSON.stringify({cam:ADJ.c.name,...o})}),j=await r.json().catch(()=>({}));
 if(!r.ok||!j.ok)throw new Error(j.error||'The computer said no');return j}
async function adjMeasure(){const A=ADJ,q=++A.seq;adjPanel();adjDraw();
 try{const m=await adjPost('/calib/measure',{H:A.H});if(ADJ!==A||A.seq!==q)return;A.m=m}catch(e){if(ADJ!==A||A.seq!==q)return;A.msg=e.message}
 adjPanel();if(!A.drag)adjDraw()}
async function adjAuto(){const A=ADJ;if(A.busy||A.drag)return;A.busy=true;A.seq++;A.msg='';adjPanel();
 try{const r=await adjPost('/calib/line_up',{H:A.H});if(ADJ!==A)return;
  if(r.found){A.hist.push(A.H);A.H=r.H;A.m=r;A.msg="Check it on the picture, then Save."}else A.msg="It couldn't find a better fit than this one."}
 catch(e){if(ADJ!==A)return;A.msg=e.message}
 A.busy=false;adjPanel();adjDraw()}
async function cmpSaveH(c,H){const r=await fetch('/calib/save',{method:'POST',body:JSON.stringify({cam:c.name,targets:c.targets,points:c.mm.map(p=>mapPt(H,p))})}),j=await r.json().catch(()=>({}));
 if(!r.ok||!j.ok)throw new Error(j.error||'The computer said no')}
async function adjSave(){const A=ADJ;if(A.busy||!A.hist.length)return;A.busy=true;adjPanel();
 try{await cmpSaveH(A.c,A.H)}catch(e){if(ADJ!==A)return;A.busy=false;A.msg="Couldn't save: "+e.message;adjPanel();return}
 cmpUndo={c:A.c,H:A.H0};cmpNote=`Saved ${A.c.name}. It's in use now.`;ADJ=null;cmpCam='';loadCmp()}
async function cmpUndoSave(){const u=cmpUndo;cmpUndo=null;try{await cmpSaveH(u.c,u.H);cmpNote=`Put ${u.c.name}'s old calibration back.`}catch(e){cmpNote="Couldn't put it back: "+e.message;cmpUndo=u}loadCmp()}
addEventListener('resize',()=>{if(ADJ&&!$('cmpo').classList.contains('hidden'))adjDraw()});
// ---- Settings > Storage: what's saved and the space it takes (only looks, never deletes)
let STO=null,stoKind='',stoSort='new',stoSub={},stoSeq=0;
const STOC={pictures:'#e86e28',testset:'#3ca0ff',program:'#ff5ac8',other:'#ffc800'},stoCol=k=>STOC[k]||'#5ad25a';
function openSto(){stoKind='';stoSort='new';$('sto').classList.remove('hidden');document.documentElement.style.overflow='hidden';loadSto()}
function closeSto(){$('sto').classList.add('hidden');document.documentElement.style.overflow=''}
async function loadSto(){const q=++stoSeq;STO=null;stoSub={};renderSto('<div class="small">Adding up the files...</div>');
 let j=null;try{const r=await fetch('/rec/storage',{cache:'no-store'});if(!r.ok)throw 0;j=await r.json()}catch(e){}
 if(q!==stoSeq)return;STO=j;renderSto('<div class="warn">Couldn\'t look at the files. Tap Refresh to try again.</div>')}
function sizeText(b){return b<1000?b+' B':b<1e6?Math.round(b/1e3)+' KB':b<1e7?(b/1e6).toFixed(1)+' MB':b<1e9?Math.round(b/1e6)+' MB':+(b/1e9).toFixed(b<1e10?2:1)+' GB'}
function whenText(w){const d=w?new Date(w):null;return d&&!isNaN(d)?d.toLocaleDateString('en-GB',{weekday:'short',day:'numeric',month:'short'})+', '+w.slice(11,16):''}
function stoPick(k){stoKind=k;renderSto();(innerWidth<900?$('stobody'):$('stofiles')).scrollTop=0}
async function stoOpen(id){if(stoSub[id]){delete stoSub[id];return renderSto()}
 const box=stoSub;box[id]='load';renderSto();let v='bad';
 try{const r=await fetch('/rec/storage/session?id='+encodeURIComponent(id),{cache:'no-store'});if(r.ok)v=(await r.json()).items}catch(e){}
 if(box===stoSub&&box[id]){box[id]=v;renderSto()}}
function renderSto(msg){const one=STO&&stoKind;$('sto').classList.toggle('one',!!one);
 if(!STO){$('stot').textContent='Storage';$('stocard').innerHTML=msg;$('stokinds').innerHTML=$('stofiles').innerHTML='';return}
 const K=STO.kinds,D=STO.disk,sel=K.find(k=>k.key===stoKind)||K[0],wide=innerWidth>=900;
 $('stot').textContent=one&&!wide?sel.name:'Storage';
 const small=k=>!STOC[k.key],used=D.total-D.free,rest=Math.max(0,used-K.reduce((a,k)=>a+k.disk,0)),tiny=K.filter(small).reduce((a,k)=>a+k.disk,0);
 const seg=[[STO.card==='SD card'?'Pi system and other files '+sizeText(rest):'Everything else '+sizeText(rest),rest,'#5f656b'],...K.filter(k=>!small(k)).map(k=>[k.key==='program'?'Program':k.name,k.disk,stoCol(k.key)]),['Games and settings',tiny,'#5ad25a']];
 $('stocard').innerHTML=`<div class="scard"><b>${sizeText(D.free)} free</b> <span class="small">of ${sizeText(D.total)} on the ${esc(STO.card)}</span>
  <div class="sbar">${seg.map(s=>s[1]?`<i style="flex:${s[1]/D.total} 0 0;background:${s[2]}"></i>`:'').join('')}<i style="flex:${D.free/D.total} 0 0"></i></div>
  <div class="skey">${seg.map(s=>`<span><i class="dot" style="background:${s[2]}"></i>${esc(s[0])}</span>`).join('')}</div></div>`;
 $('stokinds').innerHTML=K.map(k=>`<div class="kind${wide&&k===sel?' on':''}" onclick="stoPick('${k.key}')"><div class="row"><i class="dot" style="background:${stoCol(k.key)}"></i><b>${esc(k.name)}</b><span class="sz">${sizeText(k.bytes)}</span></div>
  ${k.limit?`<div class="lim"><i style="width:${Math.min(100,100*k.bytes/k.limit)}%;background:${stoCol(k.key)}"></i></div>`:''}<div class="small">${k.limit?'of '+sizeText(k.limit)+'. ':''}${esc(k.note)}</div></div>`).join('');
 const I=[...sel.items].sort((a,b)=>stoSort==='big'?b.bytes-a.bytes:b.when<a.when?-1:b.when>a.when?1:0);
 const line=(x,c)=>`<div class="frow in"><span class="nm">${esc(x.title)} <span class="small">${esc(x.detail)}</span></span><span class="sz">${sizeText(x.bytes)}</span></div>`;
 $('stofiles').innerHTML=(wide?'':`<div class="small" style="margin-bottom:8px">${sizeText(sel.bytes)}${sel.limit?' of '+sizeText(sel.limit):''}. ${esc(sel.note)}</div>`)+
  `<div class="tabs"><button class="${stoSort==='new'?'on':''}" onclick="stoSort='new';renderSto()">Newest</button><button class="${stoSort==='big'?'on':''}" onclick="stoSort='big';renderSto()">Biggest</button></div>`+
  (I.map(x=>{const s=stoSub[x.file];return `<div class="frow${x.open?' op':''}"${x.open?` onclick="stoOpen('${x.file}')"`:''}>${x.open?`<span class="ch">${s?'&#9662;':'&#9656;'}</span>`:''}<span class="nm"><b>${esc(x.title||whenText(x.when)||x.file)}</b> <span>${esc(x.detail)}</span><div class="small">${esc(x.file)}</div></span><span class="sz">${sizeText(x.bytes)}</span></div>`+
   (!x.open||!s?'':s==='load'?'<div class="small" style="margin:0 0 8px 36px">Looking...</div>':s==='bad'?'<div class="small" style="margin:0 0 8px 36px">Couldn\'t open it. It may have just been deleted to make room.</div>':s.map(line).join(''))}).join('')||'<div class="small">Nothing saved yet.</div>')}
addEventListener('resize',()=>{if(STO&&!$('sto').classList.contains('hidden'))renderSto()});
// ---------------------------------------------------------------- announcer sounds
let SND=null, sndBusy=false;
const sndMsg='Pick as many files as you like in one go.';
function openSnd(){$('snd').classList.remove('hidden');document.documentElement.style.overflow='hidden';if(!sndBusy)$('sndmsg').textContent=sndMsg;loadSnd()}
function closeSnd(){if(location.protocol==='https:'&&S.port){location.href=`http://${location.hostname}:${S.port}/#settings`;return}
 $('snd').classList.add('hidden');document.documentElement.style.overflow=''}
async function loadSnd(){try{const r=await fetch('/sounds/list',{cache:'no-store'});if(!r.ok)throw 0;SND=await r.json()}catch(e){SND=null}renderSnd()}
function renderSnd(){if(!SND){$('sndn').innerHTML="<span class=\"warn\">Couldn't load the list. Close this and try again.</span>";$('sndrows').innerHTML='';return}
 $('sndn').innerHTML=`<b>${SND.count}</b> sound${SND.count===1?'':'s'} loaded`;
 const change=r=>`<button onclick="chgOpen('${r.key}')">Change</button>`,all=r=>r.all?'<button onclick="scrOpen()">See all</button>':'';
 const btn=(r,k,i)=>k?all(r)+(r.key?change(r):'')+(r.play.length?`<button onclick="sndPlay('${k}',${i})">&#9654; Play</button>`:''):
  all(r)+(r.key?`<button onclick="recOpen('${r.key}')">&#9679; Record</button>`:'')+(r.key&&SND.old.includes(r.key)?change(r):`<button onclick="sndPick('${r.key||''}')">Add</button>`);
 const row=(r,k,i)=>`<div class="frow"><span class="nm">${esc(r.name)}<div class="small${r.warn?' warn':''}">${esc(r.note)}</div></span>${btn(r,k,i)}</div>`;
 const sec=(t,L,k,top)=>L.length?`<div class="sub">${t}</div>${top||''}`+L.map((r,i)=>row(r,k,i)).join(''):'';
 const n=SND.missing.filter(r=>r.key).length,every=n>1?`<button class="calbtn" id="sndall" onclick="recOpen('')">&#9679; Record the ${n} missing ones</button>`:'';
 $('sndrows').innerHTML=`<div>${sec('Your sounds',SND.have,'have')}${sec('Not used',SND.unused,'unused')}</div><div id="sndmiss">${sec('Missing',SND.missing,'',every)}</div>`;
 $('snddel').classList.toggle('hidden',!SND.count&&!SND.old.length);renderScr();renderChg()}
async function sndPlay(k,i){const p=SND[k][i].play,n=p[Math.floor(Math.random()*p.length)];$('sndmsg').textContent='Playing '+n+'.wav';
 if(!await playOne(n))$('sndmsg').textContent="Couldn't play "+n+'.wav on this phone / screen'}
// key: the call it's for, so the one file picked needn't be named after it
let sndKey='';function sndPick(key){sndKey=key;$('sndf').multiple=!key;$('sndf').click()}
async function sndUp(el){const F=[...el.files],key=sndKey;el.value='';if(!F.length||sndBusy)return;sndBusy=true;$('sndadd').disabled=true;
 let done=0,ok=0,at=0;const bad=[];
 const one=async()=>{while(at<F.length){const f=F[at++];try{const r=await fetch('/sounds/add?name='+encodeURIComponent(key?key+'.wav':f.name),{method:'POST',body:f});
   const j=await r.json();if(j.ok)ok++;else bad.push(f.name+': '+j.error)}catch(e){bad.push(f.name+": couldn't send it")}
  $('sndmsg').textContent=`Adding ${++done} of ${F.length}...`}};
 await Promise.all([one(),one(),one()]);
 $('sndmsg').textContent=`Added ${ok} sound${ok===1?'':'s'}.`+(bad.length?` Not added: ${bad.slice(0,5).join('; ')}${bad.length>5?` and ${bad.length-5} more`:''}`:'');
 sndBusy=false;$('sndadd').disabled=false;if(key&&key===chgKey)chgNote=ok?'Done. This is the new one.':'Not added: '+bad[0];loadSnd();poll()}
async function sndClear(){if(!confirm('Remove all your announcer sounds? The computer voice does the calls until you add them again.'))return;
 let ok=false;try{ok=(await fetch('/sounds/clear',{method:'POST'})).ok}catch(e){} $('sndmsg').textContent=ok?'All removed.':"Couldn't remove them. Try again.";loadSnd();poll()}
// ---- every score, and changing one sound
function scrOpen(){$('scr').classList.remove('hidden');renderScr();$('scrg').scrollTop=0}
function scrClose(){$('scr').classList.add('hidden')}
function renderScr(){if(!SND||$('scr').classList.contains('hidden'))return;
 $('scrn').innerHTML=SND.totals.map(n=>`<button class="${SND.recorded.includes(''+n)?'mine':SND.versions[n]?'':'none'}" onclick="chgOpen('${n}')">${n}</button>`).join('')}
let chgKey='', chgNote='';
function chgOpen(key){chgKey=key;chgNote='';$('chgo').classList.remove('hidden');renderChg()}
function chgClose(){chgKey='';$('chgo').classList.add('hidden')}
function renderChg(){if(!SND||!chgKey)return;const k=chgKey,on=!!SND.versions[k];
 $('chgt').textContent=SND.words[k]||k;$('chgf').textContent=!on?'no sound':SND.recorded.includes(k)?'recorded by you':k+'.wav';
 $('chgp').classList.toggle('hidden',!on);$('chgx').classList.toggle('hidden',!on);$('chgu').classList.toggle('hidden',!SND.old.includes(k));
 $('chgr').innerHTML='&#9679; '+(on?'Record over it':'Record it');$('chgw').textContent=on?'Swap for another WAV':'Add a WAV';
 $('chgm').textContent=chgNote}
async function playOne(n){audioOn();try{if(AC.state!=='running')await AC.resume();await playClips([n+'?v='+SND.versions[n]]);return true}catch(e){return false}}
async function chgPlay(){if(!await playOne(chgKey)){chgNote="Couldn't play it on this phone / screen.";renderChg()}}
async function chgDo(what){const k=chgKey;let j={error:"couldn't reach dartvision"};
 try{j=await (await fetch(`/sounds/${what}?name=${k}`,{method:'POST'})).json()}catch(e){}
 if(chgKey===k)chgNote=!j.ok?'Not done: '+j.error+'.':what==='undo'?'The old one is back.':/^[0-9]+$/.test(k)||SND.missing.concat(SND.have).some(r=>r.key===k)?'Removed. Another sound or the computer voice covers it.':'Removed.';
 loadSnd();poll()}
function chgRec(){const k=chgKey;chgClose();recOpen(k)}
// ---- recording: the missing calls one after another, or just one
let recL=[], recI=0, recTake=null, recMic=null, recRun=null, recWant='', recId=0;
const micOK=()=>!!(navigator.mediaDevices&&navigator.mediaDevices.getUserMedia);
function recOpen(key){recWant=key;
 if(!micOK()){if(location.protocol==='http:'&&S.secure)$('mico').classList.remove('hidden');else $('sndmsg').textContent="Can't record here: this browser won't let the page use a microphone.";$('sndbody').scrollTop=0;return}
 recL=key?[{key}]:SND.missing.filter(r=>r.key);if(!recL.length)return;
 recI=0;recTake=null;$('reco').classList.remove('hidden');recMsg();renderRec()}
function micGo(){location.href=`https://${location.hostname}:${S.secure}/#record=${recWant||'all'}`}
const recWords=r=>SND.words[r.key]||r.key;
function recMsg(t){$('recmsg').textContent=t||(recTake?(recI+1<recL.length?`Next: "${recWords(recL[recI+1])}"`:''):'Tap, say it, and it stops by itself when you go quiet.')}
function renderRec(){const r=recL[recI],many=recL.length>1;$('recn').textContent=many?`${recI+1} of ${recL.length}`:'';$('recskip').style.visibility=many?'':'hidden';
 $('recsay').textContent=recWords(r);$('recgo').classList.toggle('hidden',!!recTake);$('rectake').classList.toggle('hidden',!recTake);
 $('recb').classList.toggle('on',!!recRun);$('recb').innerHTML=recRun?'&#9632;<span>Listening</span>':'&#9679;<span>Record</span>';
 $('reckeep').textContent=recI+1<recL.length?'Keep, next':'Keep';
 if(recTake){const x=recTake.x,n=30,w=Math.ceil(x.length/n);let h='';for(let i=0;i<n;i++){let m=0;for(let j=i*w;j<Math.min(x.length,(i+1)*w);j++)m=Math.max(m,Math.abs(x[j]));h+=`<i style="height:${Math.round(5+65*m)}px"></i>`}$('recw').innerHTML=h}}
function recStop(){recId++;const r=recRun;recRun=null;if(r)r()}
// Safari plays quietly while the microphone is on, so there it's let go after each one. Others keep it
// until the list is closed, or they'd ask permission every time.
function micOff(all){if(recMic&&(all||navigator.audioSession)){recMic.getTracks().forEach(t=>t.stop());recMic=null}
 if(!recMic&&navigator.audioSession)navigator.audioSession.type='playback'}
function recClose(){recStop();micOff(true);recTake=null;$('reco').classList.add('hidden');loadSnd()}
function recNext(){recStop();recTake=null;if(recI+1>=recL.length)return recClose();recI++;recMsg();renderRec()}
function recRedo(){recTake=null;recMsg();renderRec()}
async function recTap(){if(recRun){recRun(true);return}const id=++recId;audioOn();recMsg('Getting the microphone...');
 try{if(navigator.audioSession)navigator.audioSession.type='play-and-record';
  if(!recMic||!recMic.active){const m=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:true,autoGainControl:true}});
   if(id!==recId){m.getTracks().forEach(t=>t.stop());return}recMic=m}
  await AC.resume()}catch(e){if(id===recId){micOff(true);recMsg(e.name==='NotAllowedError'?'The browser blocked the microphone. Allow it for this page, then tap Record again.':e.name==='NotFoundError'?'No microphone found on this device.':"Couldn't start the microphone. Tap Record to try again.")}return}
 if(id!==recId)return;
 // loud = clearly above the quietest moment so far; it ends after 0.9 s of quiet
 const src=AC.createMediaStreamSource(recMic),sp=AC.createScriptProcessor(2048,1,1),B=[],L=[],dt=2048/AC.sampleRate;let first=-1,last=-1;
 const end=ok=>{sp.onaudioprocess=null;src.disconnect();sp.disconnect();recRun=null;micOff();
  if(ok===undefined)return;
  const t=ok&&first>=0?recTidy(B,first,last,dt):null;recTake=t;recMsg(t?'':"Didn't hear anything. Tap Record and try again, a bit closer.");renderRec()};
 sp.onaudioprocess=e=>{const x=new Float32Array(e.inputBuffer.getChannelData(0));let q=0;for(const v of x)q+=v*v;B.push(x);L.push(Math.sqrt(q/x.length));
  const i=L.length-1,floor=Math.min(...L.slice(Math.round(0.1/dt)).filter(v=>v>0),0.02),on=Math.max(0.008,floor*3);
  if(i*dt>0.1&&L[i]>on&&L[i-1]>on){if(first<0)first=i-1;last=i}
  if(first>=0?(i-last)*dt>0.9||(i-first)*dt>6:i*dt>6)end(true)};
 src.connect(sp);sp.connect(AC.destination);recRun=end;recMsg('Say it now.');renderRec()}
// Cut to the words, and as loud as the other announcer sounds (they're about this level, peaks rounded off).
function recTidy(B,first,last,dt){const N=B[0].length,all=new Float32Array(B.length*N);B.forEach((b,i)=>all.set(b,i*N));
 const x=all.slice(Math.max(0,first*N-Math.round(0.12*AC.sampleRate)),Math.min(all.length,(last+1)*N+Math.round(0.2*AC.sampleRate)));
 let q=0,n=0;for(let i=first*N;i<(last+1)*N;i++){q+=all[i]*all[i];n++}
 const g=Math.min(30,0.18/Math.sqrt(q/n)),f=Math.round(0.02*AC.sampleRate);
 for(let i=0;i<x.length;i++)x[i]=Math.tanh(x[i]*g)*Math.min(1,i/f,(x.length-1-i)/f);
 return {x,rate:AC.sampleRate}}
function recWav(t){const n=t.x.length,d=new DataView(new ArrayBuffer(44+2*n)),w=(o,s)=>[...s].forEach((c,i)=>d.setUint8(o+i,c.charCodeAt(0)));
 w(0,'RIFF');d.setUint32(4,36+2*n,true);w(8,'WAVEfmt ');d.setUint32(16,16,true);d.setUint16(20,1,true);d.setUint16(22,1,true);d.setUint32(24,t.rate,true);
 d.setUint32(28,2*t.rate,true);d.setUint16(32,2,true);d.setUint16(34,16,true);w(36,'data');d.setUint32(40,2*n,true);
 for(let i=0;i<n;i++)d.setInt16(44+2*i,Math.round(t.x[i]*32767),true);return new Blob([d.buffer],{type:'audio/wav'})}
async function recPlay(){if(!recTake)return;audioOn();try{await AC.resume();const b=AC.createBuffer(1,recTake.x.length,recTake.rate);b.getChannelData(0).set(recTake.x);
  const s=AC.createBufferSource();s.buffer=b;s.connect(AC.destination);s.start()}catch(e){recMsg("Couldn't play it on this device.")}}
async function recKeep(){const b=$('reckeep');if(!recTake||b.disabled)return;b.disabled=true;let j={error:"couldn't reach dartvision"};
 try{j=await (await fetch('/sounds/add?recorded=1&name='+recL[recI].key+'.wav',{method:'POST',body:recWav(recTake)})).json()}catch(e){}
 b.disabled=false;if(!j.ok){recMsg('Not saved: '+j.error+'. Tap Keep to try again.');return}recNext()}
// Where the other page sent us: #record=... (this is the secure one) or #settings (back from it)
async function fromLink(){const h=location.hash.slice(1);if(!h)return;history.replaceState(null,'',location.pathname);
 const m=/^record=([a-z0-9]+)$/.exec(h);if(h!=='settings'&&!m)return;setOpen=true;render();if(!m)return;
 openSnd();await loadSnd();if(!SND)return;if(/^[0-9]+$/.test(m[1]))scrOpen();recOpen(m[1]==='all'?'':m[1])}
function renderSndSet(){fetchClips();const n=S.sounds||0;document.querySelectorAll('#annc button').forEach(b=>{b.classList.toggle('on',b.dataset.v===S.announcer);b.disabled=b.dataset.v==='mine'&&!n});
 document.querySelectorAll('#eachd button').forEach(b=>b.classList.toggle('on',b.dataset.v===S.each_dart));
 $('sndnote').textContent=n?`${n} sound${n===1?'':'s'} loaded. Computer voice fills in anything missing.`:'No sounds of your own yet. The computer voice does the calls.'}
function closeSettings(){setOpen=false;render();scrollTo(0,0)}
function needGo(){if(S.no_cameras&&S.can_setup)act({type:'setup_open'});else if(S.can_calibrate)openCal();else openSettings()}
function render(){
 const setup=S.screen==='setup';$('setup').classList.toggle('hidden',!setup);
 if(setup){if(calOpen)closeCal();['menu','play','settings'].forEach(id=>$(id).classList.add('hidden'));renderSetup();return}
 if(S.screen==='calibrate'){['menu','play','settings'].forEach(id=>$(id).classList.add('hidden'));if(!calOpen)openCal();return}
 const menu=S.screen==='menu',sett=setOpen&&menu&&!calOpen;
 $('settings').classList.toggle('hidden',!sett);
 $('menu').classList.toggle('hidden',!menu||calOpen||sett);$('play').classList.toggle('hidden',menu||calOpen);
 const notReady=S.ready===false;$('needset').classList.toggle('hidden',!notReady);$('menugame').classList.toggle('hidden',notReady);
 $('needmsg').textContent=S.no_cameras?'No cameras are set up yet.':'Not calibrated yet: '+(S.uncalibrated||[]).join(', ')+'. Games unlock once every camera is calibrated.';
 $('needbtn').textContent=S.no_cameras&&S.can_setup?'Set up cameras':'Calibrate cameras';
 $('ver').textContent=S.version||'';$('updnote').textContent=S.update_note||'';renderHealth();renderSndSet();$('rebootb').classList.toggle('hidden',!S.can_reboot);
 $('setopen').classList.toggle('hidden',!S.can_setup);$('camwarn').classList.toggle('hidden',!(S.can_setup&&S.no_cameras));$('setnote').textContent=S.setup_note||'';
 const unc=S.uncalibrated||[];['calopen','cmpopen'].forEach(i=>$(i).classList.toggle('hidden',!S.can_calibrate));
 $('calwarn').classList.toggle('hidden',!unc.length);
 $('calwarn').textContent=unc.length?'Not calibrated yet: '+unc.join(', ')+' - games are locked until '+(unc.length>1?'they are':'it is'):'';
 if(menu){const M=S.menu;
  $('modes').innerHTML=M.modes.map((m,i)=>`<button class="${i==M.mode?'on':''}" onclick="act({type:'mode',i:${i}})">${esc(m)}</button>`).join('');
  $('opts').innerHTML=M.opts.map((o,i)=>`<div class="opt"><span>${o[0]}</span><span><button onclick="act({type:'opt',row:${i+1},step:-1})">&lsaquo;</button> <b>${o[1]}</b> <button onclick="act({type:'opt',row:${i+1},step:1})">&rsaquo;</button></span></div>`).join('');
  $('players').innerHTML=M.players.length?M.players.map((p,i)=>`<div class="opt"><b style="color:var(--text)">${esc(p)}</b><button onclick="act({type:'remove_player',i:${i}})">remove</button></div>`).join(''):'<div class="opt" style="color:var(--muted)">No players yet</div>';
  $('startb').disabled=!M.players.length;$('startb').textContent=M.players.length?'Start':'Add a player to start';
  $('kpo').classList.add('hidden');$('bano').classList.add('hidden');return}
 const G=S.game;$('gtitle').textContent=G.title;
 // player boxes side by side: up to 3 a row on a wide screen (laptop / TV), 2 on a phone
 $('pcards').classList.toggle('many',G.players.length>3);
 $('pcards').style.setProperty('--pc',Math.max(1,Math.min(G.players.length,innerWidth>=900?3:2)));
 $('pcards').innerHTML=G.players.map(p=>`<div class="pcard ${p.active?'on':''}"><div class="pname">${esc(p.name)}</div><div class="pbig">${p.big}</div><div class="psmall">${p.small}</div>
  <div class="pdarts">${p.darts} dart${p.darts===1?'':'s'}</div>
  ${G.legs_to_win>1?'<div class="dots">'+Array.from({length:G.legs_to_win},(_,k)=>`<span class="${k<p.legs?'w':''}"></span>`).join('')+'</div>':''}
  <div class="pturn">${p.active?`Turn <b>${G.total}</b>`:''}</div></div>`).join('');
 const cols=['var(--m0)','var(--m1)','var(--m2)'];
 $('darts').innerHTML=[0,1,2].map(i=>{const d=G.turn[i];return `<div class="dart ${d?'has':''}" style="${d?'border-top-color:'+cols[i]:''}" onclick="${i<=G.turn.length?'openKp('+i+')':''}">
  <div class="l">${d?d[0]:'-'}</div><div class="p">${d?d[1]:''}</div></div>`}).join('');
 const hm=(G.hint||'').match(/^(.*) leaves (\d+)$/);
 $('hint').innerHTML=G.bust?'<span class="bust">BUST - pull the darts</span>':(!G.hint?'':hm?`<span class="hint setup"><span class="k">Set up for next turn</span>${hm[1]} <span class="lv">leaves ${hm[2]}</span></span>`:`<span class="hint"><span class="k">Checkout</span>${G.hint}</span>`);
 $('status').textContent=S.status||'';
 $('table').innerHTML=G.table?'<table class="cr">'+'<tr><td></td>'+G.players.map(p=>`<td style="font-size:15px;color:${p.active?'var(--accent)':'var(--muted)'}">${esc(p.name)}</td>`).join('')+'</tr>'+
  G.table.map(r=>`<tr><td class="${r[2]?'closed':'n'}">${r[0]}</td>`+r[1].map(m=>`<td class="mk ${m>=3?'c':''}">${['','/','X','&#9711;'][Math.min(m,3)]}</td>`).join('')+'</tr>').join('')+'</table>':'';
 $('board').innerHTML=boardSVG(G.marks);
 const won=G.leg_winner; if(won!==lastLeg){hideBanner=false;lastLeg=won}
 $('bano').classList.toggle('hidden',!won||hideBanner);
 if(won){$('bant').textContent=G.match_winner?`${won} wins!`:`${won} wins the leg`;
  $('banl').textContent=G.legs_to_win>1?'legs  '+G.players.map(p=>p.name+' '+p.legs).join('  -  '):'';
  $('banb').textContent=G.match_winner?'Back to the menu':'Next leg';}
}
let offline=false, logOpen=false, fails=0, boot=null, lastOk=Date.now();
function showLost(){const stopped=S.screen==='stopped', down=fails>=3;
 $('lost').classList.toggle('hidden',!(stopped||down));
 $('lostt').textContent=stopped?'dartvision was closed on the computer':'Lost connection to the computer';
 $('lostl').textContent=stopped?'':'last heard from it '+Math.round((Date.now()-lastOk)/1000)+' s ago - retrying...'}
function hhmm(t){const d=new Date(t*1000);return d.toTimeString().slice(0,8)}
let LOG=null, logF='all', REP='', logT=null, repT=0;
const LF=[['all','All'],['problems','Problems'],['timing','Timing'],['health','Health'],['other','Other']];
function kindOf(e){const t=e[2];return t.startsWith('timing:')?'timing':t.startsWith('health:')?'health':'other'}
function logMatch(e){return logF==='all'||(logF==='problems'?e[1]!=='info':kindOf(e)===logF)}
function setLogF(f){logF=f;renderLog(true)}
async function fetchLog(){try{const r=await fetch('/log.json?n=3000',{cache:'no-store'});LOG=await r.json();renderLog(false,true)}catch(e){}
 if(Date.now()-repT>10000){repT=Date.now();try{const r=await fetch('/report.txt?lines=400',{cache:'no-store'});REP=await r.text()}catch(e){}}}
function toggleLog(){logOpen=!logOpen;$('logo').classList.toggle('hidden',!logOpen);$('lcopy').classList.add('hidden');
 clearInterval(logT);if(logOpen){repT=0;fetchLog();logT=setInterval(fetchLog,2000)}else LOG=null;renderLog(true)}
function copyReport(){const box=$('lcopy'),msg=$('lmsg');
 if(!REP){msg.textContent='Still fetching the report - try again in a second';repT=0;fetchLog();return}
 box.value=REP;box.classList.remove('hidden');box.focus();box.select();try{box.setSelectionRange(0,REP.length)}catch(e){}
 let ok=false;try{ok=document.execCommand('copy')}catch(e){}
 if(!ok&&navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(REP).then(()=>{msg.textContent='Copied - paste it into the chat with Claude'}).catch(()=>{});}
 msg.textContent=ok?'Copied - paste it into the chat with Claude (the last 400 lines; Download has everything)':'Your browser blocked copying: the text is selected below - use Copy, or use Download';
 repT=0}
function f1(x){return x==null?'?':(+x).toFixed(1)}
function renderHealth(){const H=S.health,h=$('hsum'),c=$('hcard');
 if(!H){h.textContent='health: not measured on this computer';h.className='';c.innerHTML='<div class="small">no health readings</div>';return}
 const hot=H.temp!=null&&H.temp>=70, warn=H.level!=='info';
 const parts=[];if(H.temp!=null)parts.push(f1(H.temp)+'°C '+H.band);
 if(H.now&&H.now.length)parts.push('NOW: '+H.now.join(', '));else if(H.since&&H.since.length)parts.push('since boot: '+H.since.join(', '));
 if(H.cpu!=null)parts.push('CPU '+H.cpu+'%');
 h.textContent='health: '+parts.join(' · ');h.className=warn||hot||(H.since&&H.since.length)?'lv-warn':'';
 const thr=H.throttled==null?'':(H.now.length?`<div class="lv-error">Pi is ${esc(H.now.join(', '))} right now</div>`:'<div class="lv-good">Pi not slowed down right now</div>')+
  (H.since.length?`<div class="lv-warn">since boot: ${esc(H.since.join(', '))} <span class="small">(${H.throttled})</span></div>`:'');
 c.innerHTML=`<div><b class="${H.temp>=80?'lv-error':hot?'lv-warn':''}">${H.temp==null?'':f1(H.temp)+'°C'}</b> ${esc(H.band||'')}`+
  (H.temp_max!=null?` <span class="small">hottest ${f1(H.temp_max)}°C since start (${esc(H.up)})</span>`:'')+'</div>'+thr+
  '<div class="small" style="color:var(--muted)">'+[H.freq?`CPU ${f1(H.freq)}${H.freq_max?'/'+f1(H.freq_max):''} GHz`:'',
   H.cpu!=null?`CPU ${H.cpu}% (dartvision ${H.own_cpu==null?'?':H.own_cpu}%)`:'',H.load!=null?`load ${H.load} on ${H.cores} cores`:'',
   H.mem_total?`memory ${H.mem_used}/${H.mem_total} MB`:'',H.disk_free!=null?`disk ${H.disk_free} GB free`:'',H.fan!=null?`fan ${H.fan} rpm`:'']
   .filter(Boolean).join(' · ')+'</div>'}
function renderLog(scroll,fresh){
 const L=S.log||[], i=$('infot');
 if(offline){i.textContent="can't reach the computer - is dartvision running?";i.className='lv-error'}
 else{const e=L[L.length-1];
  if(!e){i.textContent='no messages';i.className=''}
  else{i.textContent=hhmm(e[0])+'  '+e[2];const fresh=Date.now()/1000-e[0]<60;i.className=e[1]!=='info'&&fresh?'lv-'+e[1]:''}}
 if(logOpen&&(scroll||fresh||!LOG)){const box=$('logl'),end=box.scrollTop+box.clientHeight>=box.scrollHeight-20;
  const A=LOG||L, M=A.filter(logMatch);
  $('lfilt').innerHTML=LF.map(([k,n])=>`<button class="${k===logF?'on':''}" onclick="setLogF('${k}')">${n} <span class="small">${A.filter(e=>k==='all'||(k==='problems'?e[1]!=='info':kindOf(e)===k)).length}</span></button>`).join('');
  box.innerHTML=M.slice(-800).map(e=>`<div class="lv-${e[1]}">${hhmm(e[0])}  ${esc(e[2])}</div>`).join('')||'<div>nothing here yet</div>';
  if(scroll||end)box.scrollTop=box.scrollHeight}}
async function poll(){try{const ac=new AbortController(),to=setTimeout(()=>ac.abort(),2500);
 const r=await fetch('/state'+(voiceOn?'?voice=1':''),{cache:'no-store',signal:ac.signal});clearTimeout(to);const s=await r.json();
 if(boot&&s.boot&&s.boot!==boot){location.reload();return}   // restarted (maybe updated): fresh page
 boot=s.boot||boot;fails=0;lastOk=Date.now();
 if(s.screen==='stopped'){S=s;V=s.v;offline=false;showLost();return}
 const was=offline;offline=false;if(s.v!==V){V=s.v;S=s;calls(s);render();renderLog()}else if(was)renderLog()}
 catch(e){fails++;if(fails>=3&&!offline){offline=true;renderLog()}}
 showLost();keepOn()}
// ---------------------------------------------------------------- keep the screen on during a game
// Browsers only offer their "stay awake" switch (wakeLock) to a secure page, and this one is plain http.
// So a blank, silent video plays instead, which a phone or iPad treats as watching something. For Safari
// to count it, it needs a sound track and must not be muted or have the loop attribute (WebKit,
// HTMLMediaElement::shouldDisableSleep), so it's wound back by hand. It can only start after a tap: the
// first tap anywhere unlocks it. Let go in the menu, and when nothing has happened for AWAKE_MIN minutes.
const AWAKE_MIN=30;
let akGame='', akMove=Date.now(), akTap=false, akTry=0, akLock=null, akSound=null;
const akWant=()=>S.screen==='play'&&!document.hidden&&Date.now()-akMove<AWAKE_MIN*60000;
function akAudio(on){const a=navigator.audioSession;if(!a)return;     // voice off: don't take over the sound
 if(on){if(akSound===null)akSound=a.type;a.type=voiceOn?'playback':'ambient'}
 else if(akSound!==null){if(a.type==='ambient')a.type=akSound;akSound=null}}
function akStop(){$('awake').pause();akAudio(false);if(akLock){akLock.release().catch(()=>{});akLock=null}}
async function akStart(){akTry=Date.now();
 if(navigator.wakeLock)try{const l=await navigator.wakeLock.request('screen');if(akLock)akLock.release().catch(()=>{});akLock=l;
  l.addEventListener('release',()=>{if(akLock===l)akLock=null});if(!akWant())akStop();return}catch(e){}
 akAudio(true);try{await $('awake').play();akTap=true}catch(e){}
 if(!akWant())akStop()}
function keepOn(){const g=S.screen==='play'?JSON.stringify(S.game):'';if(g!==akGame){akGame=g;akMove=Date.now()}
 const on=!!akLock||!$('awake').paused;
 if(!akWant()){if(on)akStop()}else if(on){if(!akLock)akAudio(true)}else if(Date.now()-akTry>2000)akStart()}
addEventListener('click',()=>{akMove=Date.now();if(!akLock&&$('awake').paused&&(!akTap||akWant()))akStart()},true);
$('awake').addEventListener('timeupdate',()=>{const v=$('awake');if(v.currentTime>v.duration-5)v.currentTime=0});
document.addEventListener('visibilitychange',()=>{akTry=0;keepOn()});
// ---------------------------------------------------------------- calibration
// calPts: [{t: target number, p: [x, y] in camera pixels}]. CAL.targets: 0 = bull, 1-20 = where each
// sector wire meets the outer edge of the double ring. CAL.default = the usual 5 to ask for.
let calOpen=false, CAL=null, calCam=null, calPts=[], calW=0, calH=0, calLines=null, calErr=null, calChecked=false,
 drag=null, calNext=null, calSkip=new Set();
const NUDGE=0.35;      // dragging moves a point slower than the finger, for fine adjustment
function calStat(t,c){$('calstat').textContent=t||'';$('calstat').className='status '+(c||'')}
function openCal(want){calOpen=true;$('cal').classList.remove('hidden');
 // no page zoom while calibrating: some browsers (Safari) report tap positions and element positions
 // in different units under CSS zoom, so the point landed away from where you tapped
 document.body.classList.add('nozoom');
 ['menu','play','settings'].forEach(id=>$(id).classList.add('hidden'));
 const only=S.screen==='calibrate';$('caldone').classList.toggle('hidden',only);
 $('calfoot').textContent=only?'When every camera is done, stop calibrate on the computer (Ctrl+C) and start play.':'';
 loadCal(false,want)}
function closeCal(){calOpen=false;drag=null;document.body.classList.remove('nozoom');$('cal').classList.add('hidden');render()}
async function loadCal(keep,want){
 try{const r=await fetch('/calib/cams',{cache:'no-store'});if(!r.ok)throw 0;CAL=await r.json()}
 catch(e){calStat("Couldn't load the cameras from the computer",'bad');return}
 CAL.min=CAL.min||5;CAL.default=CAL.default||[0,1,2,3,4];
 const cams=CAL.cameras;if(!cams.length){calStat('No cameras','bad');return}
 if(!keep||!cams.some(c=>c.name===calCam)){const c=cams.find(c=>c.name===want)||cams.find(c=>!c.saved)||cams[0];calCam=c.name;
  if(!keep)return selectCam(cams.indexOf(c))}
 calTabs()}
function calTabs(){$('caltabs').innerHTML=CAL.cameras.map((c,i)=>
 `<button class="${c.name===calCam?'on':''}" onclick="selectCam(${i})">${esc(c.name)}${c.saved?' &#10003;':''}</button>`).join('')}
function selectCam(i){const c=CAL.cameras[i];calCam=c.name;drag=null;calLines=null;calErr=null;calNext=null;calSkip=new Set();
 const same=c.points&&c.point_targets&&c.image_size&&c.size&&c.image_size[0]==c.size[0]&&c.image_size[1]==c.size[1];
 calPts=same?c.points.map((p,k)=>({t:c.point_targets[k],p:[p[0],p[1]]})):[];
 calStat(c.saved?'saved '+c.saved+(same?' - these are the saved points':''):'');calTabs();calPic(true)}
function calPic(first){const img=$('calimg');
 img.onload=()=>{calW=img.naturalWidth;calH=img.naturalHeight;$('calsvg').setAttribute('viewBox',`0 0 ${calW} ${calH}`);
  if(first){calZ=0;const n=calPts.length,c=n?[calPts.reduce((a,q)=>a+q.p[0],0)/n/calW,calPts.reduce((a,q)=>a+q.p[1],0)/n/calH]:[0.5,0.6];
   requestAnimationFrame(()=>calZoom(window.innerWidth<700?2:0,c))}else calZoom(0);
  calDraw();if(calPts.length>=CAL.min)calPreview()};
 img.onerror=()=>calStat('No picture from '+calCam+' - is it plugged in?','bad');
 img.src='/calib/frame?cam='+encodeURIComponent(calCam)+'&t='+Date.now()}
function calUsed(t){return calPts.some(q=>q.t===t)}
function calTarget(){   // the point to place next: one picked on the little board, else the next usual one
 if(calNext!==null&&!calUsed(calNext))return calNext;
 const d=CAL.default.find(t=>!calUsed(t)&&!calSkip.has(t));return d===undefined?null:d}
function calU(){const w=$('calsvg').getBoundingClientRect().width;return w?calW/w:1}   // image px per screen px
function calEdge(p){return p[0]<3||p[1]<3||p[0]>calW-3||p[1]>calH-3}
function calDraw(){if(!CAL)return;const u=calU(),n=calPts.length,T=CAL.targets,nx=calTarget();let s='';
 if(calLines&&n>=CAL.min)s+=calLines.map(l=>`<polyline points="${l.map(p=>p.join(',')).join(' ')}" fill="none" stroke="#3cf03c" stroke-width="${1.5*u}"/>`).join('');
 calPts.forEach((q,i)=>{const p=q.p,on=drag&&drag.i===i,c=calEdge(p)?'#e63c3c':'#ffc800';
  s+=`<circle cx="${p[0]}" cy="${p[1]}" r="${(on?14:10)*u}" fill="none" stroke="${c}" stroke-width="${2*u}"/>`+
   `<circle cx="${p[0]}" cy="${p[1]}" r="${1.5*u}" fill="${c}"/>`+
   `<text x="${p[0]+12*u}" y="${p[1]-12*u}" fill="${c}" font-size="${16*u}" font-weight="800" stroke="#000" stroke-width="${3*u}" paint-order="stroke">${i+1}</text>`});
 $('calsvg').innerHTML=s;
 let g=boardSVG([]);
 T.forEach((t,i)=>{const k=calPts.findIndex(q=>q.t===i),x=t.mm[0],y=-t.mm[1];
  if(k>=0)g+=`<circle cx="${x}" cy="${y}" r="22" fill="#5ad25a" stroke="#000" stroke-width="4"/><text x="${x}" y="${y+9}" font-size="26" font-weight="900" text-anchor="middle" fill="#111">${k+1}</text>`;
  else if(i===nx)g+=`<circle cx="${x}" cy="${y}" r="26" fill="#ffc800" stroke="#000" stroke-width="5"/>`;
  else g+=`<circle cx="${x}" cy="${y}" r="${calSkip.has(i)?9:12}" fill="${calSkip.has(i)?'#555':'#9aa0a6'}" stroke="#000" stroke-width="3"/>`});
 $('calguide').innerHTML=g;
 const edge=calPts.findIndex(q=>calEdge(q.p));
 if(nx!==null&&n<CAL.default.length){$('calmsg').textContent=`Tap point ${n+1}: ${T[nx].name}`;
  $('calsub').textContent=nx===0?'The exact centre of the bull.':"Where that wire meets the outside of the double ring. Can't see it in the picture? Tap Can't see it, or pick a different wire point on the little board."}
 else if(n<CAL.min){$('calmsg').textContent=nx!==null?`Tap point ${n+1}: ${T[nx].name}`:`Pick another wire point on the little board (${CAL.min-n} more needed)`;
  $('calsub').textContent='Choose wire points you can see clearly, spread around the board.'}
 else{const q=calErr==null?'':!calChecked?'':calErr<2?'good':calErr<5?'ok':'check the points';
  $('calmsg').innerHTML=calErr==null?n+' points placed':calChecked?`Fit ${calErr} px <span class="${calErr<5?'good':'bad'}">${q}</span>`:'4 points: add a 5th to check the fit';
  $('calsub').textContent='Nudge points until the green wires sit exactly on the real wires, then Save. More points (tap one on the little board) give a better fit.'}
 if(edge>=0)$('calsub').innerHTML=`<span class="bad">Point ${edge+1} is on the edge of the picture: that spot is probably out of view. Undo it, tap Can't see it and pick another point.</span>`;
 $('calskip').disabled=nx===null;$('calsave').disabled=n<CAL.min}
function calPos(e){const r=$('calsvg').getBoundingClientRect();
 return [Math.min(calW,Math.max(0,(e.clientX-r.left)*calW/r.width)),Math.min(calH,Math.max(0,(e.clientY-r.top)*calH/r.height))]}
function calLoupe(){const c=$('loupe');if(!drag){c.classList.add('hidden');return}
 const p=calPts[drag.i].p,box=$('calbox').getBoundingClientRect(),r=$('calsvg').getBoundingClientRect();
 const left=r.left+(p[0]/calW)*r.width-box.left>box.width/2;c.style.left=left?'8px':'';c.style.right=left?'':'8px';
 const g=c.getContext('2d'),S2=c.width,src=36;   // 36 camera pixels across the loupe
 g.imageSmoothingEnabled=false;g.fillStyle='#000';g.fillRect(0,0,S2,S2);
 g.drawImage($('calimg'),p[0]-src/2,p[1]-src/2,src,src,0,0,S2,S2);
 g.strokeStyle='#ffc800';g.lineWidth=2;g.beginPath();g.moveTo(S2/2-30,S2/2);g.lineTo(S2/2+30,S2/2);g.moveTo(S2/2,S2/2-30);g.lineTo(S2/2,S2/2+30);g.stroke();
 c.classList.remove('hidden')}
const ZOOMS=[1,1.5,2,3,4];let calZ=0;
function calZoom(d,center){const bx=$('calbox'),inner=$('calinner'),w0=inner.offsetWidth||1,h0=inner.offsetHeight||1;
 const c=center||[(bx.scrollLeft+bx.clientWidth/2)/w0,(bx.scrollTop+bx.clientHeight/2)/h0];
 calZ=Math.max(0,Math.min(ZOOMS.length-1,calZ+d));
 // 1x = the whole picture fits on screen (it used to be cut off at the bottom on a wide screen)
 const maxH=parseFloat(getComputedStyle(bx).maxHeight)||window.innerHeight*0.65;
 const fit=calW&&calH?Math.min(bx.clientWidth,maxH*calW/calH):bx.clientWidth;
 inner.style.width=Math.round(fit*ZOOMS[calZ])+'px';$('calz').textContent=ZOOMS[calZ]+'x';
 bx.scrollLeft=c[0]*inner.offsetWidth-bx.clientWidth/2;bx.scrollTop=c[1]*inner.offsetHeight-bx.clientHeight/2;calDraw()}
let ptr=null;
(function(){const sv=$('calsvg'),bx=$('calbox');
 sv.addEventListener('pointerdown',e=>{if(!calW||ptr)return;const p=calPos(e),u=calU();let near=-1,bd=24*u;
  calPts.forEach((q,i)=>{const d=Math.hypot(q.p[0]-p[0],q.p[1]-p[1]);if(d<bd){bd=d;near=i}});
  ptr={id:e.pointerId,x:e.clientX,y:e.clientY,p,near,moved:false,sl:bx.scrollLeft,st:bx.scrollTop,o:near>=0?calPts[near].p.slice():null};
  try{sv.setPointerCapture(e.pointerId)}catch(_){}e.preventDefault()});
 sv.addEventListener('pointermove',e=>{if(!ptr||e.pointerId!==ptr.id)return;const dx=e.clientX-ptr.x,dy=e.clientY-ptr.y;
  if(!ptr.moved&&Math.hypot(dx,dy)>6){ptr.moved=true;if(ptr.near>=0){drag={i:ptr.near};calLoupe()}}
  if(!ptr.moved)return;
  if(drag){const u=calU();calPts[drag.i].p=[Math.min(calW,Math.max(0,ptr.o[0]+dx*u*NUDGE)),Math.min(calH,Math.max(0,ptr.o[1]+dy*u*NUDGE))];
   calLines=null;calDraw();calLoupe()}
  else{bx.scrollLeft=ptr.sl-dx;bx.scrollTop=ptr.st-dy}});
 const up=e=>{if(!ptr||e.pointerId!==ptr.id)return;const was=ptr;ptr=null;let changed=!!drag;
  if(!was.moved){const t=calTarget();if(t!==null){calPts.push({t,p:was.p});calNext=null;changed=true;calLines=null;calErr=null}}
  drag=null;calLoupe();calDraw();if(changed&&calPts.length>=CAL.min)calPreview()};
 sv.addEventListener('pointerup',up);sv.addEventListener('pointercancel',up);
 // the little board: tap a point on it to place that one next
 $('calguide').addEventListener('click',e=>{if(!CAL)return;const r=$('calguide').getBoundingClientRect();
  const x=(e.clientX-r.left)/r.width*480-240,y=-((e.clientY-r.top)/r.height*480-240);let best=-1,bd=45;
  CAL.targets.forEach((t,i)=>{const d=Math.hypot(t.mm[0]-x,t.mm[1]-y);if(d<bd){bd=d;best=i}});
  if(best<0||calUsed(best))return;calNext=best;calSkip.delete(best);calDraw()});
 window.addEventListener('resize',()=>{if(calOpen)calZoom(0)})})();
function calSkipIt(){const t=calTarget();if(t===null)return;calSkip.add(t);if(calNext===t)calNext=null;calDraw();
 if(calTarget()===null)calStat("Pick a wire point you can see on the little board - it doesn't matter which",'')}
async function calPost(path){const r=await fetch(path,{method:'POST',body:JSON.stringify({cam:calCam,points:calPts.map(q=>q.p),targets:calPts.map(q=>q.t)})});
 const j=await r.json().catch(()=>({}));if(!r.ok||!j.ok)throw new Error(j.error||'the computer said no');return j}
async function calPreview(){const cam=calCam,n=calPts.length;try{const j=await calPost('/calib/preview');
 if(cam===calCam&&calPts.length===n){calLines=j.lines;calErr=j.err;calChecked=!!j.checked;calDraw()}}catch(e){calStat(e.message,'bad')}}
function calUndo(){calPts.pop();calNext=null;calLines=null;calErr=null;calDraw();if(calPts.length>=CAL.min)calPreview()}
function calReset(){calPts=[];calNext=null;calSkip=new Set();calLines=null;calErr=null;calStat('');calDraw()}
async function calSave(){if(calPts.length<CAL.min)return;
 try{const j=await calPost('/calib/save');calStat(`Saved ${calCam}`+(j.err!=null&&calPts.length>CAL.min?` (fit ${j.err} px)`:''),'good');
  await loadCal(true);const next=CAL.cameras.findIndex(c=>!c.saved);
  if(next>=0)setTimeout(()=>{selectCam(next);calStat('Saved - now '+CAL.cameras[next].name,'good')},900);
  else calStat('All cameras calibrated'+(S.screen==='calibrate'?'':' - tap Done'),'good')}
 catch(e){calStat("Couldn't save: "+e.message,'bad')}}
// ---------------------------------------------------------------- camera setup
let SET={at:-1,cams:[]};
function setScan(){act({type:'setup_scan'})}
function renderSetup(){const st=S.setup||{};
 $('setmsg').textContent=st.message||'';$('setmsg').className='status '+(/^Not saved|No cameras/.test(st.message||'')?'bad':'');
 const busy=!!st.scanning;$('setsave').disabled=busy||!SET.cams.some(c=>c.use);
 if(st.scanned_at===SET.at&&!busy)return;
 if(busy){$('scams').innerHTML='';SET.at=-1;$('setsave').disabled=true;return}
 SET={at:st.scanned_at,cams:(st.cameras||[]).map(c=>({...c}))};
 $('scams').innerHTML=SET.cams.map((c,i)=>`<div class="scam" id="sc${i}"><canvas id="scv${i}" width="320" height="180"></canvas>
  <div class="row"><label><input type="checkbox" id="scu${i}" onchange="setUse(${i},this.checked)"> Use</label>
  <button onclick="setRot(${i})">Turn &#8635;</button></div>
  <div class="small"><span class="nm">${esc(c.cam||'new camera')}</span> &middot; ${esc(c.name)} &middot; ${c.width}x${c.height}${c.builtin?' &middot; this computer&#39;s own camera':''}</div></div>`).join('');
 SET.cams.forEach((c,i)=>{const im=new Image();im.onload=()=>{c.img=im;setDraw(i)};im.src='/setup/frame?index='+c.index+'&t='+st.scanned_at;setDraw(i)});
 $('setsave').disabled=!SET.cams.some(c=>c.use)}
function setDraw(i){const c=SET.cams[i],cv=$('scv'+i);if(!cv)return;const g=cv.getContext('2d');
 $('sc'+i).classList.toggle('on',!!c.use);$('scu'+i).checked=!!c.use;
 g.fillStyle='#000';g.fillRect(0,0,cv.width,cv.height);if(!c.img)return;
 const r=c.rotate%180!==0,iw=r?c.img.height:c.img.width,ih=r?c.img.width:c.img.height,k=Math.min(cv.width/iw,cv.height/ih);
 g.save();g.translate(cv.width/2,cv.height/2);g.rotate(c.rotate*Math.PI/180);
 g.drawImage(c.img,-c.img.width*k/2,-c.img.height*k/2,c.img.width*k,c.img.height*k);g.restore()}
function setUse(i,on){SET.cams[i].use=on;setDraw(i);$('setsave').disabled=!SET.cams.some(c=>c.use)}
function setRot(i){const c=SET.cams[i];c.rotate=(c.rotate+90)%360;setDraw(i)}
function setSave(){act({type:'setup_save',cams:SET.cams.map(c=>({index:c.index,use:!!c.use,rotate:c.rotate}))})}
updV();setInterval(poll,250);poll().then(fromLink);
</script></body></html>"""

# A minute of black with a silent sound track, inside the page because Safari won't play a video from a
# server that can't send part of a file. Made with: ffmpeg -f lavfi -i color=black:s=16x16:r=1
# -f lavfi -i anullsrc=r=8000:cl=mono -t 60 -c:v libx264 -profile:v baseline -pix_fmt yuv420p -g 5
# -c:a aac -b:a 8k -movflags +faststart awake.mp4
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "awake.mp4"), "rb") as _f:
    PAGE = PAGE.replace("@AWAKE@", base64.b64encode(_f.read()).decode())
