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

    mp_path = ":".join([".frozen", ROOT + "/python", ROOT + "/apps",
                        ROOT + "/build/gen",
                        ROOT + "/surfer/bindings/surfer"])

    # Stage one: the protocol, with no screen in the way.
    r = subprocess.run(
        [mpy, "-X", "heapsize=64m",
         os.path.join(ROOT, "tools/world_drive.py"), str(PORT)],
        cwd=work, env=dict(os.environ, MICROPYPATH=mp_path))
    if r.returncode:
        sys.exit(r.returncode)

    # Stage two: the app, booted for real. It runs from surfer/ because
    # that is where the SDL host expects to find its assets, and it feeds
    # the driver through the REPL so tulip.py owns the boot -- importing
    # tulip as a script would build a second machine (see CLAUDE.md).
    print()
    r = subprocess.run(
        [mpy, "-X", "heapsize=64m", "-c", "import tulip"],
        cwd=os.path.join(ROOT, "surfer"),
        env=dict(os.environ, MICROPYPATH=mp_path + ":" + work,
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
                 SURF_SHOT=os.path.join(work, "world.ppm")))
    sys.exit(r.returncode)
finally:
    srv.terminate()
    shutil.rmtree(store, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
