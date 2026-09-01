"""Headless test of `atlas` against a LOCAL asset_search — `make test-atlas`.

Starts server/asset_api.py on a port, points atlas at it and drives a
real search, a real fetch and a real save. Skips itself where fastapi is
not installed, the way test-web skips without a browser — but it does
need the NETWORK, because the art lives in surfer's repo and pretending
otherwise would test a mock instead of the thing.

Two halves in two interpreters, which is why there are two files: the
harness is CPython because it starts uvicorn, and tools/atlas_drive.py is
MicroPython because it needs surfer.

What only a live run shows: that the PNG bytes the server bakes are bytes
`surfer.image()` accepts, and that saving MERGES into assets.py rather
than replacing it — friend's art-deleting bug in a different app, with
the manifest block having to survive and stay last.
"""
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("ATLAS_TEST_PORT", "8079"))
PY_ = os.environ.get("ATLAS_TEST_PY", sys.executable)

try:
    subprocess.run([PY_, "-c", "import fastapi"], check=True,
                   capture_output=True)
except Exception:                                  # noqa: BLE001
    print("test-atlas: no fastapi here — "
          "pip install -r server/requirements.txt")
    sys.exit(0)

srv = subprocess.Popen(
    [PY_, "-m", "uvicorn", "asset_api:app", "--host", "127.0.0.1",
     "--port", str(PORT)],
    cwd=os.path.join(ROOT, "server"),
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(60):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/health" % PORT,
                                   timeout=1).read()
            break
        except Exception:                          # noqa: BLE001
            time.sleep(0.25)
    else:
        print("test-atlas: the service never came up")
        sys.exit(1)
    mpy = os.path.join(ROOT, "micropython/ports/unix/build-standard/"
                             "micropython")
    r = subprocess.run(
        [mpy, os.path.join(ROOT, "tools/atlas_drive.py"), str(PORT)],
        cwd=os.path.join(ROOT, "surfer"),
        env=dict(os.environ, MICROPYPATH=":".join(
            [".frozen", ROOT + "/amy", ROOT + "/python", ROOT + "/apps",
             ROOT + "/build/gen", ROOT + "/surfer/bindings/surfer",
             ROOT + "/surfer/bindings/surfer/examples"])))
    sys.exit(r.returncode)
finally:
    srv.terminate()
