#!/usr/bin/env python3
"""Ask Tulip Friend for a set of apps, then RUN each one and report.

    make friend-eval                    # against the deployed server
    make friend-eval SERVER=http://localhost:8077
    make friend-eval ASKS=3             # a shorter run

**GENERATING IS NOT THE HARD PART; RUNNING IS.** The server already
checks that an app parses, builds a UIScreen, does not seize the host
loop and imports nothing missing — and every failure this has actually
found sailed past all four:

    surfer.rgb(255, 255, 255, 60)   -> takes 3 positional arguments
    node.y_pos += 0.5               -> can't convert float to int
    def activate():                 -> takes 1 positional arguments, got 2
    surfer.image(w, h)              -> object with buffer protocol required
    import assets                   -> no module named 'assets'

Each one is a fact about this API that was nowhere in the docs the
generator reads. That is the loop this tool exists to close: run a
batch, read the tracebacks, write the fact down, run it again. It was
done by hand three times before it became a file.

What it is NOT is a pass/fail gate. It costs real API calls and the
model is not deterministic, so a number here is a temperature reading
rather than a test — which is why it is not in `make test`.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SERVER = os.getenv("SERVER", "https://tulip-friend-production.up.railway.app")
OUT = os.getenv("FRIEND_EVAL_DIR", "/tmp/friend_eval")

# Deliberately spread across what people ask for, and each is a
# different corner of the API: sound, sprites, per-frame animation,
# touch, text, and one that should reach for Kenney art.
ASKS = [
    ("bounce", "a ball that bounces off the walls"),
    ("drums", "a drum machine with 4 tracks and 16 steps"),
    ("fly", "a spaceship you fly with the arrow keys, with stars"),
    ("bubbles", "bubbles that float up and pop when you tap them"),
    ("keys", "a synth you play by tapping the screen"),
    ("watch", "a stopwatch with start and reset buttons"),
    ("snake", "the game snake, with the arrow keys"),
    ("paint", "a paint program with colour buttons"),
]


def generate(name, ask):
    body = json.dumps({"request": ask, "app": name}).encode()
    req = urllib.request.Request(SERVER + "/api/friend/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            why = json.load(e).get("detail", "")
        except Exception:
            why = "HTTP %s" % e.code
        return None, why, time.time() - t0
    except Exception as e:                      # noqa: BLE001
        return None, "%s: %s" % (type(e).__name__, e), time.time() - t0
    return d, "", time.time() - t0


def run(name):
    """Import the app under a real tulip and return the first error.

    The SAME headless path `make test` uses, because "it runs" has to
    mean what it means everywhere else here — the frame loop, the task
    bar, the crash handler all present.
    """
    surfer = os.path.join(REPO, "surfer")
    mpy = os.path.join(REPO, "micropython/ports/unix/build-standard/micropython")
    if not os.path.exists(mpy):
        return "no micropython built — run `make mac` first"
    path = ":".join([OUT, ".frozen",
                     os.path.join(REPO, "amy"),
                     os.path.join(REPO, "python"),
                     os.path.join(REPO, "apps"),
                     os.path.join(REPO, "build/gen"),
                     os.path.join(surfer, "bindings/surfer"),
                     os.path.join(surfer, "bindings/surfer/examples")])
    env = dict(os.environ, MICROPYPATH=path,
               SURF_REPL_FEED="import %s\n" % name)
    try:
        p = subprocess.run([mpy, "-X", "heapsize=64m", "-c", "import tulip"],
                           cwd=surfer, env=env,
                           capture_output=True, text=True, timeout=90)
    except subprocess.TimeoutExpired:
        return "hung"
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.splitlines():
        line = line.strip()
        # the traceback's last line is the exception; the app's own
        # frames name the file, which is what makes it OUR error and not
        # the host tripping over something else
        if line.endswith("Error") or ": " in line and line.split(":")[0].endswith("Error"):
            return line[:120]
    return ""


def main():
    n = int(os.getenv("ASKS", str(len(ASKS))))
    asks = ASKS[:max(1, min(n, len(ASKS)))]
    os.makedirs(OUT, exist_ok=True)
    print("server: %s\n%d apps\n" % (SERVER, len(asks)))
    rows = []
    for name, ask in asks:
        d, why, secs = generate(name, ask)
        if d is None:
            rows.append((name, secs, 0, "GENERATE: " + why[:70]))
            print("%-8s %5.1fs  GENERATE FAILED  %s" % (name, secs, why[:60]))
            continue
        files = d.get("files") or {}
        with open(os.path.join(OUT, name + ".py"), "w") as f:
            f.write(files.get("main.py", ""))
        if "assets.py" in files:
            # the generated app does `import assets`, so it must be
            # importable by that name — one at a time is fine here
            with open(os.path.join(OUT, "assets.py"), "w") as f:
                f.write(files["assets.py"])
        lines = files.get("main.py", "").count("\n")
        err = run(name)
        rows.append((name, secs, lines, err))
        print("%-8s %5.1fs %4d lines  %s"
              % (name, secs, lines, err or "runs"))

    ok = [r for r in rows if not r[3]]
    print("\n%d/%d ran clean. mean %.1fs, mean %d lines."
          % (len(ok), len(rows),
             sum(r[1] for r in rows) / max(1, len(rows)),
             sum(r[2] for r in rows) / max(1, len(rows))))
    bad = [r for r in rows if r[3]]
    if bad:
        print("\nwhat broke — each one is a fact to write into "
              "docs/tulip2_api.md and server/prompt.py:")
        for name, _s, _l, err in bad:
            print("  %-8s %s" % (name, err))
    print("\napps in %s" % OUT)


main()
