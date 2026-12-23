"""TULIP WORLD end to end — `make test-world`.

Starts server/world_api.py on a port, points python/worldnet.py at it and
drives the pair from real MicroPython. test_atlas.py's shape and for its
reason: this harness is CPython because it starts uvicorn, and
tools/world_drive.py is MicroPython because that is the interpreter the
client actually runs on — `net.py` is non-blocking and only a real poll
loop exercises it.

The service gets a TEMPORARY store, so a run never touches a real board,
and the driver works in a scratch directory, because it writes files by
design and half of what it checks is where they land.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.getenv("WORLD_TEST_PORT", "8231"))
PY_ = os.getenv("WORLD_TEST_PY", sys.executable)

try:
    subprocess.run([PY_, "-c", "import fastapi"], check=True,
                   capture_output=True)
except Exception:                                  # noqa: BLE001
    print("test-world: no fastapi here — "
          "pip install -r server/requirements.txt")
    sys.exit(0)

mpy = os.path.join(ROOT, "micropython/ports/unix/build-standard/micropython")
if not os.path.exists(mpy):
    print("test-world: no micropython here — run `make mac` first")
    sys.exit(0)

store = tempfile.mkdtemp(prefix="tulip_world_e2e_", dir="/tmp")
work = tempfile.mkdtemp(prefix="tulip_world_run_", dir="/tmp")

# THE DRIVERS SIGN IN, AND SIGNING IN WRITES prefs. `worldnet._remember`
# (and `logout`) call `prefs.save()`, which is anchored at `fs.root()` —
# so a scratch CWD does NOT protect the real settings file the way it
# once did, and a run without this resets the machine's wifi, fonts,
# colours and World token to defaults. `world_drive` keeps its own
# in-memory copy of the token and puts it back, which restores the VALUE
# and cannot un-write the FILE. TULIP_HOME is the thing that can.
home = os.path.join(work, "home")
os.makedirs(home, exist_ok=True)

srv = subprocess.Popen(
    [PY_, "-m", "uvicorn", "world_api:app", "--host", "127.0.0.1",
     "--port", str(PORT)],
    cwd=os.path.join(ROOT, "server"),
    env=dict(os.environ, WORLD_DIR=store, WORLD_PBKDF2_ROUNDS="1000"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(80):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/health" % PORT,
                                   timeout=1).read()
            break
        except Exception:                          # noqa: BLE001
            time.sleep(0.25)
    else:
        print("test-world: the service never came up")
        sys.exit(1)

    # amy/ too: synth.py has no no-AMY fallback any more, so the app half
    # died at `import world` with "no module named 'amy'" without it
    mp_path = ":".join([".frozen", ROOT + "/amy", ROOT + "/python",
                        ROOT + "/apps",
                        ROOT + "/build/gen",
                        ROOT + "/surfer/bindings/surfer"])

    # Stage one: the protocol, with no screen in the way.
    r = subprocess.run(
        [mpy, "-X", "heapsize=64m",
         os.path.join(ROOT, "tools/world_drive.py"), str(PORT)],
        cwd=work, env=dict(os.environ, MICROPYPATH=mp_path,
                           TULIP_HOME=home))
    if r.returncode:
        sys.exit(r.returncode)

    # An exclusive app for the driver to send, assembled by hand so this
    # needs no RISC-V compiler: it calls present() for ever, and carries
    # an icon the way mktx.py --icon packs one.
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import struct
    import mktx
    code = struct.pack("<4I", 0x00050413,       # mv   s0, a0   (the table)
                       0x01842283,              # lw   t0, 24(s0)  present
                       0x000280e7,              # jalr t0
                       0xff9ff06f)              # j    -8
    pic = open(os.path.join(
        ROOT, "surfer/assets/kenney/playerShip1_blue.png"), "rb").read()
    img = code + pic + bytes(-len(pic) % 4)
    with open(os.path.join(work, "probe.tx"), "wb") as fh:
        fh.write(mktx.pack(img, len(img), 0, [], (len(code) >> 2) << 8))

    # Stage two: the app, booted for real. It runs from surfer/ because
    # that is where the SDL host expects to find its assets, and it feeds
    # the driver through the REPL so tulip.py owns the boot -- importing
    # tulip as a script would build a second machine (see CLAUDE.md).
    print()
    r = subprocess.run(
        [mpy, "-X", "heapsize=64m", "-c", "import tulip"],
        cwd=os.path.join(ROOT, "surfer"),
        env=dict(os.environ, MICROPYPATH=mp_path + ":" + work,
                 TULIP_HOME=home,
                 # The port rides in the ENVIRONMENT, not in argv:
                 # MicroPython's built-in `sys` is immutable, so
                 # `sys.argv = [...]` raises rather than being ignored.
                 WORLD_PORT=str(PORT), WORLD_WORK=work,
                 # A REAL png for the icon half: the app DECODES what
                 # comes back, so the protocol test's magic-plus-zeros
                 # would land in the "a bad icon costs that row its
                 # picture" branch and pass for the wrong reason.
                 WORLD_TEST_PNG=os.path.join(
                     ROOT, "surfer/assets/kenney/playerShip1_blue.png"),
                 SURF_REPL_FEED="exec(open('%s').read())\n"
                                % os.path.join(
                                    ROOT, "tools/world_app_drive.py"),
                 SURF_SHOT=os.path.join(work, "world.ppm")),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    out = r.stdout.decode("utf-8", "replace")
    print(out, end="")
    if r.returncode:
        sys.exit(r.returncode)
    # A TRACEBACK INSIDE THE BOOTED MACHINE EXITS 0: tulip's crash handler
    # catches it and the REPL carries on, so the exit code alone passed a
    # run whose app half never started (`no module named 'amy'`). The
    # driver's own last line is the proof it got to the end.
    if "world app driver: all good" not in out:
        print("world app driver did not finish -- see above")
        sys.exit(1)

    # Stage three: THE SEAM BETWEEN THE TWO SERVICES.
    #
    # friend resolves a request's TULIP WORLD account by asking this
    # service `/api/world/me` with the token the client sent. That is
    # one HTTP hop between two processes that share nothing but this
    # repo — no schema, no import, no type — so it is exactly the join
    # that breaks silently: rename the route or the JSON key and friend
    # simply logs everybody as anonymous for ever, with no error
    # anywhere. Neither service's own tests can see it, since each one
    # is the half the other is missing.
    print("\n== friend can put a name to a world token")
    sys.path.insert(0, os.path.join(ROOT, "server"))
    fails = []

    def check(what, ok, detail=""):
        print("%-52s %s%s" % (what, "ok" if ok else "FAIL",
                              "" if ok else "  " + detail))
        if not ok:
            fails.append(what)

    import urllib.request as _u                        # noqa: E402
    import json as _j                                  # noqa: E402
    body = _j.dumps({"name": "seamtest", "password": "a-good-password"})
    req = _u.Request("http://127.0.0.1:%d/api/world/register" % PORT,
                     data=body.encode(),
                     headers={"Content-Type": "application/json"})
    tok = _j.loads(_u.urlopen(req, timeout=20).read())["token"]

    import friend_api                                  # noqa: E402
    friend_api.WORLD_URL = "http://127.0.0.1:%d" % PORT
    friend_api._world_seen.clear()
    check("a live token resolves to its account",
          friend_api.world_name(tok) == "seamtest",
          repr(friend_api.world_name(tok)))
    friend_api._world_seen.clear()
    check("...and a token that is not one resolves to nobody",
          friend_api.world_name("not-a-real-token") == "")
    # ...AND SIGNING OUT REALLY UNDOES IT, which is the half a cache can
    # quietly break: the entry has to be dropped, not merely stale.
    _u.urlopen(_u.Request("http://127.0.0.1:%d/api/world/logout" % PORT,
                          data=b"", headers={"X-World-Token": tok}),
               timeout=20)
    friend_api._world_seen.clear()
    check("...and a token that has been signed out is nobody again",
          friend_api.world_name(tok) == "")
    print()
    sys.exit(1 if fails else 0)
finally:
    srv.terminate()
    shutil.rmtree(store, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
