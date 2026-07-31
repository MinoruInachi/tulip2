#!/usr/bin/env python3
"""Shoot every app for the README gallery.  `make shots`

One PROCESS per app, deliberately. Apps are meant to run several at once,
but a screenshot wants one app alone on screen with nothing else's chrome
or audio in the frame — and a few of them take global things (parallax
owns the frame rate, the music boxes own AMY numbers) that are tidier to
hand back by exiting than by unwinding.

Each app gets frames before its picture is taken, because several only
look like themselves once they have run: parallax is a moving scene,
rally deals a hand, the tracker builds a pattern. SETUP is the per-app
exception list — extra REPL lines to put an app in an interesting state,
and how long to wait.

The PPM the framebuffer dumps is converted here rather than by a
dependency: there is no PIL on the build machines, which is the same
reason gen_cards.py and gen_icon.py carry their own codecs.
"""
import os
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "img")

# (extra REPL lines, frame to shoot on). The default is a bare import at
# frame 5 and the shot at 12 — enough for a static panel to lay itself
# out. Anything that animates or deals gets longer.
SETUP = {
    "parallax": ("", 90),          # a moving scene: let it fly
    "space": ("", 60),
    "forest": ("", 60),
    "pulse": ("", 45),
    "rally": ("", 40),             # deals, then the AI takes its turn
    "solitaire": ("", 30),
    "tracker": ("", 30),
    "gamma9001": ("", 30),
    "tb303": ("", 30),
    "voices": ("", 25),
    # fontshow QUITS after its last page (~frame 16), and the run ends
    # with the app — so the picture has to be taken before it goes
    "fontshow": ("", 10),
    # a control surface at rest is twenty controls all at zero, which
    # says nothing about what it does. Move them into a wave — through
    # the widgets, so the picture is of the real thing being driven — and
    # name the knobs, since the names are half of why there are ten
    # columns rather than sixteen.
    "midicontrol": (
        "import math, ui\n"
        "_v = ui.current().view\n"
        "_n = ('cutoff', 'reso', 'attack', 'decay', 'drive',"
        " 'chorus', 'delay', 'reverb', 'pan', 'level')\n"
        "for _i, _c in enumerate(_v['controls']):\n"
        "    _c['w'].value = 0.5 + 0.42 * math.sin(_i * 0.8)\n"
        "    if _c['kind'] == 'knob':\n"
        "        _c['cfg']['label'] = _n[_c['i']]\n"
        "        _c['refresh']()\n"
        "\n", 20),
    # an empty chat window is a picture of a box. Send it something —
    # through submit(), which is the same path a typed line takes.
    "friend": ("friend.submit('how do I play a note with amy?')\n", 20),
    # a scope with nothing to look at is a flat line, so play something
    # first — and give it long enough that the timeline views have some
    # history in them rather than one column at the left edge.
    "audioview": (
        "import synth\n"
        "_g = synth.Group('shot')\n"
        "_s = _g.Synth(polyphony=4, patch=0)\n"
        "for _n in (48, 55, 60, 64):\n"
        "    _s.send(vel=0.8, note=_n)\n"
        "\n", 60),
    # the monitor is empty until something arrives, so give it traffic
    "midimon": (
        "import midi, c_amy\n"
        "for _r in (b'\\x90\\x3c\\x64', b'\\xb0\\x4a\\x40', b'\\x80\\x3c\\x00',"
        " b'\\x92\\x40\\x00', b'\\xc0\\x05', b'\\xe0\\x00\\x60',"
        " b'\\xb0\\x01\\x7f', b'\\xd0\\x40', b'\\x91\\x43\\x50',"
        " b'\\xb0\\x40\\x7f', b'\\xa0\\x3c\\x30', b'\\xb0\\x07\\x64'):\n"
        "    c_amy.midi_bytes(_r)\n"
        "    midi.poll()\n", 25),
    # The editor with a real file in it says more than an empty buffer.
    # ABSOLUTE path: fs.setup() chdirs into the user's own directory at
    # boot, so a repo-relative name resolves to nothing and the status
    # line just says the file may not exist.
    # ...and chdir first rather than passing the absolute path to edit():
    # the status line prints the name it was given, and a screenshot in a
    # public README should not carry somebody's build directory.
    "editor": ("import os\nos.chdir('$ROOT/apps')\nedit('tracker.py')\n", 25),
}


def ppm_to_png(src, dst):
    """P6 -> PNG. Stdlib only (no PIL on the build machines)."""
    with open(src, "rb") as f:
        data = f.read()
    parts = data.split(b"\n", 3)
    if parts[0] != b"P6":
        raise SystemExit("%s: not a P6 ppm" % src)
    w, h = (int(v) for v in parts[1].split())
    px = parts[3]
    rows = b"".join(b"\x00" + px[y * w * 3:(y + 1) * w * 3] for y in range(h))

    def chunk(tag, payload):
        body = tag + payload
        return (struct.pack(">I", len(payload)) + body
                + struct.pack(">I", zlib.crc32(body)))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows, 9))
           + chunk(b"IEND", b""))
    with open(dst, "wb") as f:
        f.write(png)
    return w, h, len(png)


def shoot(app, mpy, path):
    extra, at = SETUP.get(app, ("", 12))
    # a previous run's self-shot leftovers, before the glob below looks
    import glob as _g
    for stale in _g.glob(os.path.join(OUT, app + "*.ppm")):
        os.remove(stale)
    ppm = os.path.join(OUT, app + ".ppm")
    png = os.path.join(OUT, app + ".png")
    env = dict(os.environ)
    env["MICROPYPATH"] = path
    env["SURF_REPL_FEED"] = "import %s\n%s" % (app, extra.replace("$ROOT", ROOT))
    env["SURF_SHOT"] = ppm
    env["SURF_SHOT_FRAME"] = str(at)
    env["SURF_SHOT_QUIT"] = "1"
    r = subprocess.run([mpy, "-c", "import tulip"], env=env, cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=180)
    out = r.stdout.decode("utf-8", "replace")
    if "Traceback" in out:
        print("  %-11s FAILED" % app)
        for line in out.splitlines():
            if "Error" in line or "Traceback" in line:
                print("      " + line.strip())
        return False
    if not os.path.exists(ppm):
        # fontshow and voices read SURF_SHOT THEMSELVES — they were
        # written to shoot their own pages for their own tests — and write
        # a derived name like "<base>_fontshow0.ppm". Take the first one
        # rather than giving those two a private code path, which also
        # covers the next app that does the same.
        import glob
        mine = sorted(glob.glob(ppm + "_*.ppm"))
        if not mine:
            print("  %-11s no framebuffer dump" % app)
            return False
        for extra_ppm in mine[1:]:
            os.remove(extra_ppm)
        os.rename(mine[0], ppm)
    w, h, n = ppm_to_png(ppm, png)
    os.remove(ppm)
    # fontshow shoots every page; keep the one and drop the rest
    for stale in sorted(__import__("glob").glob(os.path.join(OUT, app + "*.ppm"))):
        os.remove(stale)
    print("  %-11s %dx%d  %d KB" % (app, w, h, n // 1024))
    return True


def frozen_apps():
    """ui.FROZEN_APPS, parsed out of the source."""
    import re
    src = open(os.path.join(ROOT, "python", "ui.py")).read()
    m = re.search(r"FROZEN_APPS = \((.*?)\)", src, re.S)
    if not m:
        raise SystemExit("could not find FROZEN_APPS in python/ui.py")
    return re.findall(r'"([a-z0-9_]+)"', m.group(1))


def main():
    mpy = os.path.join(ROOT, "micropython", "ports", "unix",
                       "build-standard", "micropython")
    if not os.path.exists(mpy):
        raise SystemExit("build the desktop first: make mac")
    path = os.environ.get("TULIP_PATH")
    if not path:
        raise SystemExit("TULIP_PATH not set (run via `make shots`)")
    os.makedirs(OUT, exist_ok=True)
    apps = sys.argv[1:]
    if not apps:
        # the launcher's own list, so the gallery cannot drift from what
        # the machine actually offers. READ, not imported: ui.py imports
        # surfer, which is a MicroPython C module and does not exist in
        # the CPython running this script.
        apps = frozen_apps()
    print("shooting %d apps into docs/img/" % len(apps))
    ok = sum(1 for a in sorted(apps) if shoot(a, mpy, path))
    print("%d/%d" % (ok, len(apps)))
    return 0 if ok == len(apps) else 1


if __name__ == "__main__":
    sys.exit(main())
