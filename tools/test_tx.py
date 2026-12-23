"""`make test-tx`: an exclusive app's files and TULIP WORLD, for real.

calls.tx (tools/tx/calls.c) makes every call and logs what came of it;
this runs it signed in, signed out and offline against a world_api on
this machine, and looks at what it left on the disk and the server.
"""
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    import fastapi                                   # noqa: F401
except ImportError:
    print("test-tx: no fastapi here -- pip install -r server/requirements.txt")
    sys.exit(0)
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URL = "http://127.0.0.1:%d" % PORT
work = tempfile.mkdtemp(prefix="tulip_tx_")
asked = []


class Web(http.server.BaseHTTPRequestHandler):
    """The rest of the internet, as far as calls.tx is concerned."""

    def answer(self, status, body=b"", length=True, **heads):
        self.send_response(status)
        for k, v in heads.items():
            self.send_header(k, v)
        if length:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass                                 # it hung up: too much

    def do_GET(self):
        asked.append(dict(self.headers))
        if self.path == "/slow":
            time.sleep(0.5)
        if self.path in ("/bytes", "/slow"):
            self.answer(200, b"a\0\xff\nz")
        elif self.path == "/moved":
            self.answer(302, Location="/bytes")
        elif self.path == "/round":
            self.answer(302, Location="/round")
        elif self.path.startswith("/huge"):
            self.answer(200, bytes(3 << 20), length=self.path == "/huge")
        else:
            self.answer(404, b"no")

    def do_POST(self):
        asked.append(dict(self.headers))
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.answer(200, self.headers["Content-Type"].encode() + b"\0" + body)

    def log_message(self, *_a):
        pass


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Web)
threading.Thread(target=web.serve_forever, daemon=True).start()
WEB = "http://127.0.0.1:%d" % web.server_port
srv = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "world_api:app", "--host", "127.0.0.1",
     "--port", str(PORT)], cwd=os.path.join(ROOT, "server"),
    env=dict(os.environ, WORLD_DIR=work + "/store", WORLD_PBKDF2_ROUNDS="1000"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def get(path, body=None):
    r = urllib.request.Request(URL + path, body and json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=5).read())


fails = []


def check(what, ok, detail=""):
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  %s" % (detail,)))
    if not ok:
        fails.append(what)


try:
    for _ in range(80):
        try:
            get("/health")
            break
        except Exception:                            # noqa: BLE001
            time.sleep(0.25)
    token = get("/api/world/register", {"name": "callsdriver",
                                        "password": "a-good-password"})["token"]
    os.makedirs(work + "/home/games/calls")
    shutil.copy(ROOT + "/tools/tx/calls.tx", work + "/home/games/calls.tx")
    open(work + "/home/games/calls/url", "w").write(WEB)
    open(work + "/home/secret", "w").write("keep out")
    driver = work + "/drive.py"
    open(driver, "w").write('''
import os, sys, prefs, net, worldnet, exclusive, tulip, midi, c_exec
W = sys.stdout.write
worldnet.SERVER = %r
real = worldnet._offline
other = []
for mode in "sox":
    prefs.set("world_token", "" if mode == "o" else %r)
    prefs.set("world_name", "" if mode == "o" else "callsdriver")
    worldnet._offline = (lambda: True) if mode == "x" else real
    for n in ("save.dat", "deep/er/x"):
        try:
            __import__("os").remove("games/calls/" + n)
        except OSError:
            pass
    with open("games/calls/mode", "w") as f:
        f.write(mode)
    with open("games/calls/jacks", "w") as f:
        f.write("1" if mode == "s" else "0")
    # MIDI: a note before it starts, which it must not see, one while it
    # runs, and what is sent for it once it has gone. No real port is used.
    heard, sent = [], []
    midi.add(heard.append)
    midi.inject(b"\\x90\\x01\\x01")
    midi.send = lambda d, port=None: sent.append(d)
    c_exec.jacks_loop(mode == "s")
    def polls():
        try:
            os.remove("games/calls/ready")
        except OSError:
            return
        midi.inject(b"\\x92\\x40\\x50")
    tulip._exclusive_polls = polls
    W("== mode %%s\\n" %% mode)
    if mode == "s":           # somebody else's request, already in the air
        net.get(%r + "/health", done=lambda r: other.append(exclusive_on[0]))
    exclusive_on = [True]
    real_print = exclusive.print if hasattr(exclusive, "print") else None
    exclusive.print = lambda *a: W(" ".join([str(x) for x in a]) + "\\n")
    code = tulip.exclusive("games/calls.tx")
    exclusive_on[0] = False
    W("exit %%s\\n" %% code)
    midi.poll()
    W("jacks %%s %%s %%s\\n" %% (c_exec.jacks_loop(False)[-2:], sent, heard))
    midi.remove(heard.append)
    if mode == "s":           # what was in the air when it left lands now
        for _ in range(300):
            net.poll()
            __import__("time").sleep_ms(5)
        W("other %%s\\n" %% other)
W("DRIVER DONE\\n")
''' % (URL, token, URL))
    path = ":".join([".frozen"] + [ROOT + p for p in (
        "/amy", "/python", "/apps", "/build/gen", "/surfer/bindings/surfer",
        "/surfer/bindings/surfer/examples")])
    r = subprocess.run(
        [ROOT + "/micropython/ports/unix/build-standard/micropython", "-X",
         "heapsize=64m", "-c", "import tulip"], cwd=ROOT + "/surfer",
        env=dict(os.environ, MICROPYPATH=path, TULIP_HOME=work + "/home",
                 TULIP_STDIN="0", SURF_SHOT=work + "/s.ppm", SURF_SHOT_FRAME="20",
                 SURF_REPL_FEED="exec(open(%r).read())\n" % driver),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    out = r.stdout.decode("utf-8", "replace")
    print(out)
    check("the driver finished", "DRIVER DONE" in out)
    check("nothing the program checked failed", "FAIL" not in out)
    check("it ran to its end all three times", out.count("exit 7") == 3)
    check("the moment a jack is booked for gets through",
          "jacks [(1, 500, 123456), (2, 0, 123476)]" in out)
    check("a note it left on is turned off, once",
          out.count("[b'\\x83M\\x00']") == 1)
    check("another app hears none of its MIDI",
          out.count("'\\x83M\\x00'] []\n") == 1 and out.count("[] [] []\n") == 2)
    check("another app's request waited for the program to go",
          "other [False]" in out)
    home = work + "/home/"
    check("its files are in its own folder",
          open(home + "games/calls/save.dat").read() == "bye")
    check("nothing was written anywhere else",
          open(home + "secret").read() == "keep out"
          and sorted(os.listdir(home + "games")) == ["calls", "calls.tx"],
          os.listdir(home + "games"))
    kv = {k["k"]: k for k in get("/api/world/kv/all")["kv"]}
    check("its shelf is its own name", {k["app"] for k in kv.values()}
          == {"calls.tx"}, kv)
    check("the score is in the leaderboard's shape",
          kv["high_scores"]["value"] == {"callsdriver": 120}, kv)
    check("what it sent as it left arrived", kv.get("parting", {}).get("value")
          is True, kv)
    check("the web was asked, and told nothing about the person",
          len(asked) > 15 and token not in str(asked)
          and "callsdriver" not in str(asked), asked[:1])
    check("the console says who was asked",
          "calls.tx contacted 127.0.0.1:%d, 127.0.0.1:1" % web.server_port
          in out)
finally:
    web.shutdown()
    srv.terminate()
    srv.wait()
    shutil.rmtree(work, ignore_errors=True)
print("%d FAILED" % len(fails) if fails else "test-tx: all good")
sys.exit(1 if fails else 0)
