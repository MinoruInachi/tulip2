#!/usr/bin/env python3
"""Screenshot every app, for the README and the docs.  `make shots`

    make shots                      # everything
    make shots APPS="tb303 world"   # just these (a shot name or an app)
    make shots APPS=world/          # just the TULIP WORLD apps

Two sets, into two places:

  docs/img/<shot>.png         the apps that ship (ui.FROZEN_APPS), plus a
                              few extra views (world's games tab, ...)
  docs/img/world/<app>.png    the apps in worldapps/, which the shorepine
                              account publishes to TULIP WORLD

and docs/gallery.md, a page of all of them grouped the way the launcher
groups them.

Every picture is the desktop build's own framebuffer at 1024x600: one
PROCESS per shot, so each app is alone on screen with nothing else's
chrome or sound in the frame.

**It runs in a SCRATCH user directory** (/tmp/tulipcc2), never yours:
apps save data as they run, and the nes app plays any .nes it finds in
the user directory -- a public screenshot of somebody's ROM collection
is the last thing a README wants. Settings are the defaults, except your
TULIP WORLD sign-in, copied from your own tulip_settings.py so friend
and world are signed in as you.

SETUP is the per-shot exception list: which app, extra REPL lines to put
it in an interesting state, and which frame to shoot on (the default is
frame 12, enough for a static panel to lay itself out; anything that
animates, deals or fetches gets longer).

The PPM the framebuffer dumps is converted here with the stdlib: there
is no PIL on the build machines.
"""
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "docs", "img")
WORLD_OUT = os.path.join(OUT, "world")
# /tmp/tulipcc2, not somewhere under the repo: friend and the task bar
# print the working directory, and this reads like a Tulip's own drawer
HOME = "/tmp/tulipcc2"


def _type(text):
    """REPL lines that type `text` into whatever app is on screen, through
    surfer's own key queue -- the path a keyboard takes."""
    return ("import surfer\n"
            "for _c in %r:\n"
            "    surfer._key(surfer.KEY_TEXT, _c)\n\n" % text)


# shot name -> (app to start, extra REPL lines, frame to shoot on)
SETUP = {
    # Five apps shoot THEMSELVES when SURF_SHOT is set (their own old
    # smoke tests) and then quit: parallax at its frame 75, pulse 75,
    # forest 90, space 60 -- so these shoot before that -- and voices,
    # gamma9001 and fontshow write "<shot>_<suffix>.ppm", which shoot()
    # prefers over the host's own dump when there is one.
    "parallax": ("parallax", "", 60),        # a moving scene: let it fly
    "forest": ("forest", "", 60),
    "pulse": ("pulse", "", 45),
    "isostage": ("isostage", "", 90),
    "lowpoly": ("lowpoly", "", 45),
    "oscdemo": ("oscdemo", "", 45),
    "shaders": ("shaders", "", 45),
    "tweens": ("tweens", "", 60),
    "lifetv": ("lifetv", "", 60),
    "solitaire": ("solitaire", "", 30),
    "nes": ("nes", "", 120),                 # the fallback cart's title screen
    "gamma9001": ("gamma9001", "", 30),
    "pattern": ("pattern", "", 30),
    "tb303": ("tb303", "", 30),
    "voices": ("voices", "", 25),
    "player": ("player", "", 30),
    "rack": ("rack", "", 30),
    "tasks": ("tasks", "", 90),              # the graph needs some history
    # an empty grid says nothing: search, through the app's own box
    "atlas": ("atlas", "import atlas\natlas.search('space ship')\n", 150),
    # fontshow QUITS after its last page (~frame 16), and the run ends
    # with the app -- so the picture has to be taken before it goes
    "fontshow": ("fontshow", "", 10),
    # a control surface at rest is twenty controls all at zero. Move
    # them into a wave through the widgets, and name the knobs.
    "midicontrol": (
        "midicontrol",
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
    # a request typed into the box, NOT sent: sending would spend a real
    # generation (and somebody's quota) on every run of this script
    "friend": ("friend", _type("make me an app that bounces a ball"), 25),
    # a scope with nothing to look at is a flat line: play a chord, and
    # give the timeline views some history
    "audioview": (
        "audioview",
        "import synth\n"
        "_g = synth.Group('shot')\n"
        "_s = _g.Synth(polyphony=4, patch=0)\n"
        "for _n in (48, 55, 60, 64):\n"
        "    _s.send(vel=0.8, note=_n)\n"
        "\n", 60),
    # the monitor is empty until something arrives
    "midimon": (
        "midimon",
        "import midi, c_amy\n"
        "for _r in (b'\\x90\\x3c\\x64', b'\\xb0\\x4a\\x40', b'\\x80\\x3c\\x00',"
        " b'\\x92\\x40\\x00', b'\\xc0\\x05', b'\\xe0\\x00\\x60',"
        " b'\\xb0\\x01\\x7f', b'\\xd0\\x40', b'\\x91\\x43\\x50',"
        " b'\\xb0\\x40\\x7f', b'\\xa0\\x3c\\x30', b'\\xb0\\x07\\x64'):\n"
        "    c_amy.midi_bytes(_r)\n"
        "    midi.poll()\n", 25),
    # the editor with a real file in it, opened from the prompt so there
    # is one editor on the bar. chdir first rather than passing an
    # absolute path: the status line prints the name it was given
    "editor": ("",
               "import os\nos.chdir('$ROOT/docs/firstapp')\n"
               "edit('main.py')\n", 30),
    # the pixel editor with a picture in it
    "pixie": ("pixie",
              "import ui\nui.current().owner.open_file('$ROOT/assets/"
              "kenney-picks/2d/Space Shooter Remastered/"
              "playerShip1_blue.png')\n", 30),
    # TULIP WORLD fetches the board, so give it time; then its other tabs
    "world": ("world", "", 150),
    "world_games": ("world", "import ui\nui.current().owner.tabs.value = 2\n",
                    180),
    "world_chat": ("world", "import ui\nui.current().owner.tabs.value = 1\n",
                   150),
    # the machine at rest: the prompt, and the launcher open over it
    "repl": ("",
             "print('hello, tulip ' + surfer.emoji('tulip'))\n"
             "[n * n for n in range(10)]\n"
             "amy.send(synth=1, note=60, vel=1)\n"
             "import synth\n"
             "lead = synth.Synth(polyphony=4, patch=128)\n"
             "for n in (60, 64, 67, 71): lead.send(note=n, vel=1)\n\n"
             "synth.tempo()\n"
             "ls\n", 60),
    "launcher": ("", "import ui\nui.open_launcher()\nclear\n", 30),
}

# worldapps/ that need more than the default
WORLD_SETUP = {
    "acid": ("", 240),            # let the tunnel fill
    "rally": ("", 40),            # deals, then the AI takes its turn
    "space": ("", 60),
    "tracker": ("", 30),
    "track": ("", 90),
    "pipes": ("", 60),
    "amyload": ("", 60),
    "cvscope": ("", 60),
    "tempo": ("", 45),
    "nodes": ("", 30),
}


def ppm_to_png(src, dst):
    """P6 -> PNG, stdlib only."""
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


def real_home():
    """Where the desktop build keeps the user's own directory (fs.root)."""
    home = os.environ.get("HOME", ".")
    base = os.path.join(home, ".local", "share")
    if not os.path.isdir(base):
        base = os.path.join(home, "Documents")
    return os.path.join(base, "tulipcc2")


def fresh_home():
    """An empty user directory whose settings are the DEFAULTS plus your
    TULIP WORLD sign-in -- so the pictures look like a fresh Tulip, not
    like your colours and folders, and friend and world are signed in."""
    shutil.rmtree(HOME, ignore_errors=True)
    os.makedirs(HOME)
    prefs = os.path.join(real_home(), "tulip_settings.py")
    keep = []
    if os.path.exists(prefs):
        keep = [l for l in open(prefs)
                if l.startswith(("WORLD_NAME =", "WORLD_TOKEN ="))]
    if keep:
        with open(os.path.join(HOME, "tulip_settings.py"), "w") as f:
            f.writelines(keep)


def shoot(name, app, extra, at, out_dir, mpy, path):
    """One shot. `app` is started with run(); "" means none (the REPL)."""
    fresh_home()
    ppm = os.path.join(out_dir, name + ".ppm")
    png = os.path.join(out_dir, name + ".png")
    import glob
    for f in [ppm, png] + glob.glob(ppm + "_*.ppm"):
        if os.path.exists(f):
            os.remove(f)
    # a leading newline: the first key the REPL feed types can be eaten
    feed = "\n"
    if app:
        feed += "run(%r)\n" % app
    feed += extra.replace("$ROOT", ROOT)
    env = dict(os.environ)
    env.update(MICROPYPATH=path, TULIP_HOME=HOME, TULIP_STDIN="0",
               SURF_REPL_FEED=feed, SURF_SHOT=ppm,
               SURF_SHOT_FRAME=str(at), SURF_SHOT_QUIT="1")
    try:
        r = subprocess.run([mpy, "-X", "heapsize=64m", "-c", "import tulip"],
                           env=env, cwd=ROOT, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=180)
        out = r.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        print("  %-14s TIMED OUT" % name)
        return False
    if "Traceback" in out:
        print("  %-14s FAILED" % name)
        for line in out.splitlines():
            if "Error" in line or "Traceback" in line or "File " in line:
                print("      " + line.strip())
        return False
    # an app that shot itself ("<shot>_voices.ppm", "<shot>_p1.ppm") took
    # that picture on purpose, of itself in a good state -- and then quit,
    # so the host's own dump, if any, is of the REPL. Prefer the app's.
    import glob
    mine = sorted(glob.glob(ppm + "_*.ppm"))
    if mine:
        os.replace(mine[0], ppm)
        for more in mine[1:]:
            os.remove(more)
    if not os.path.exists(ppm):
        print("  %-14s no framebuffer dump" % name)
        return False
    w, h, n = ppm_to_png(ppm, png)
    os.remove(ppm)
    print("  %-14s %dx%d  %d KB" % (name, w, h, n // 1024))
    return True


def _ui_source():
    return open(os.path.join(ROOT, "python", "ui.py")).read()


def frozen_apps():
    """ui.FROZEN_APPS, read out of the source (ui.py imports surfer, a
    MicroPython C module, so CPython cannot import it)."""
    m = re.search(r"FROZEN_APPS = \((.*?)\)", _ui_source(), re.S)
    if not m:
        raise SystemExit("could not find FROZEN_APPS in python/ui.py")
    return re.findall(r'"([a-z0-9_]+)"', m.group(1))


def launcher_groups():
    """[(folder, [apps])] out of ui.LAUNCHER_GROUPS, then the root panel."""
    m = re.search(r"LAUNCHER_GROUPS = \((.*?)\n\)\n", _ui_source(), re.S)
    groups = []
    for title, body in re.findall(r'\("(\w+)", \((.*?)\)\)', m.group(1), re.S):
        groups.append((title, re.findall(r'"([a-z0-9_]+)"', body)))
    grouped = set(a for _t, apps in groups for a in apps)
    groups.insert(0, ("", [a for a in frozen_apps() if a not in grouped]))
    return groups


def world_apps():
    d = os.path.join(ROOT, "worldapps")
    return sorted(f[:-3] for f in os.listdir(d) if f.endswith(".py"))


# One line per shipped app, for the gallery. The world apps' lines are
# world_publish.DESCR, the same words the board shows.
DESCR = {
    "files": "a two-panel file manager",
    "friend": "the coding assistant: describe an app and it writes it",
    "settings": "fonts, colours, wifi, your TULIP WORLD account",
    "world": "TULIP WORLD: shared apps and files, high scores, and a chat room",
    "amyboard": "the AMYboard synth panel, and a page that runs its sketches",
    "audioview": "scope, waveform, spectrum and spectrogram of what AMY plays",
    "gamma9001": "the drum machine: 8 channels x 16 steps",
    "midicontrol": "ten faders and ten knobs that send MIDI CC",
    "midimon": "incoming MIDI, as hex and in plain English",
    "pattern": "a four-voice piano-roll sequencer",
    "player": "sound files: your folders, a playlist and a level meter",
    "rack": "volume and effects for each app that makes sound, in time with it",
    "tb303": "a Roland TB-303 bass line, panel and all",
    "voices": "Juno-6 and DX7 patches on a multitouch keyboard",
    "forest": "an elf in a scrolling forest",
    "isostage": "an isometric platformer diorama that plays itself",
    "lifetv": "Conway's Life, sent out as a USB camera",
    "lowpoly": "spinning low-poly 3D models",
    "oscdemo": "a choir sung by an oscillator written in C",
    "pulse": "colour cycling with tinted masks",
    "shaders": "procedural drawing: fire, noise, plasma, filters",
    "tweens": "nodes gliding with node.tween()",
    "widgets": "every widget, with live readouts",
    "parallax": "a scrolling shooter with music",
    "nes": "a NES in a window",
    "solitaire": "Klondike and Golf",
    "atlas": "search Kenney's art library and save pictures into your apps",
    "editor": "the text editor",
    "pixie": "the pixel editor: animation cels and hitboxes",
    "ssh": "a terminal on another computer",
    "tasks": "what is running, and what it costs",
    "padtest": "try a gamepad",
    "fontshow": "every font, and the emoji",
    "sting": "the startup sound, with a knob for everything",
    "hwtest": "a hardware test, one page per part of the board",
    "cvbench": "a synth played from gate in and CV in, and its latency",
    "cvgate": "a scale on the CV and gate outputs",
    "cvnote": "AMY's own notes sent out as CV and gate",
    "screenshare": "your screen, or a crop of it, as a USB camera",
    "cvscope": "CV in 1, CV in 2 and gate in on one scrolling axis",
    "repl": "the prompt Tulip boots into",
    "launcher": "the launcher, from the tulip button on the task bar",
    "world_games": "TULIP WORLD's games tab: every game's high scores",
    "world_chat": "TULIP WORLD's chat room",
}


def descriptions():
    """app -> one line, for the gallery."""
    out = dict(DESCR)
    sys.path.insert(0, HERE)
    try:
        import world_publish
        out.update(world_publish.DESCR)
    except Exception:                               # noqa: BLE001
        pass
    return out


def gallery(shot_ok):
    """docs/gallery.md: every picture that exists, grouped. Its image
    paths are relative to docs/, so the page reads on GitHub."""
    desc = descriptions()
    lines = ["# Tulip 2 gallery", "",
             "Every app, as the machine draws it. Made by `make shots`.", ""]

    def cell(rel, name):
        return ("| ![%s](%s) | **%s**<br>%s |"
                % (name, rel, name, desc.get(name, "")))

    for title, apps in launcher_groups():
        rows = [a for a in apps if os.path.exists(os.path.join(OUT, a + ".png"))]
        if not rows:
            continue
        lines += ["## %s" % (title or "Built in"), "", "| | |", "|---|---|"]
        lines += [cell("img/%s.png" % a, a) for a in rows]
        lines.append("")
    extra = [s for s in ("repl", "launcher", "world_games", "world_chat")
             if os.path.exists(os.path.join(OUT, s + ".png"))]
    if extra:
        lines += ["## The machine", "", "| | |", "|---|---|"]
        lines += [cell("img/%s.png" % s, s) for s in extra]
        lines.append("")
    rows = [a for a in world_apps()
            if os.path.exists(os.path.join(WORLD_OUT, a + ".png"))]
    if rows:
        lines += ["## On TULIP WORLD", "",
                  "Published by the shorepine account; download them from "
                  "the `world` app.", "", "| | |", "|---|---|"]
        lines += [cell("img/world/%s.png" % a, a) for a in rows]
        lines.append("")
    with open(os.path.join(ROOT, "docs", "gallery.md"), "w") as f:
        f.write("\n".join(lines))


def main():
    mpy = os.path.join(ROOT, "micropython", "ports", "unix",
                       "build-standard", "micropython")
    if not os.path.exists(mpy):
        raise SystemExit("build the desktop first: make mac")
    path = os.environ.get("TULIP_PATH")
    if not path:
        raise SystemExit("TULIP_PATH not set (run via `make shots`)")
    # worldapps FIRST: surfer's examples directory is on the path too and
    # carries its own space.py, which would otherwise win the import
    wpath = os.path.join(ROOT, "worldapps") + ":" + path
    os.makedirs(WORLD_OUT, exist_ok=True)

    # every shot there is: (name, app, extra, frame, dir, path)
    shots = []
    for app in frozen_apps():
        a, extra, at = SETUP.get(app, (app, "", 12))
        shots.append((app, a, extra, at, OUT, path))
    for name, (a, extra, at) in SETUP.items():
        if name not in frozen_apps():
            shots.append((name, a, extra, at, OUT, path))
    for app in world_apps():
        extra, at = WORLD_SETUP.get(app, ("", 20))
        shots.append((app, app, extra, at, WORLD_OUT, wpath))

    want = sys.argv[1:]
    if want:
        pick = []
        for w in want:
            if w in ("world/", "world/*"):
                pick += [s for s in shots if s[4] == WORLD_OUT]
            elif w.startswith("world/"):
                pick += [s for s in shots
                         if s[4] == WORLD_OUT and s[0] == w[len("world/"):]]
            else:
                pick += [s for s in shots if s[0] == w]
        shots = [s for i, s in enumerate(pick) if s not in pick[:i]]
        if not shots:
            raise SystemExit("nothing matches %s" % " ".join(want))

    print("shooting %d pictures" % len(shots))
    ok = 0
    for s in shots:
        # ONE retry: the REPL feed is typed through the key queue at boot and
        # now and then a character goes missing ("NameError: name 'e'")
        if (shoot(s[0], s[1], s[2], s[3], s[4], mpy, s[5])
                or shoot(s[0], s[1], s[2], s[3], s[4], mpy, s[5])):
            ok += 1
    shutil.rmtree(HOME, ignore_errors=True)
    gallery(ok)
    print("%d/%d  (gallery: docs/gallery.md)" % (ok, len(shots)))
    return 0 if ok == len(shots) else 1


if __name__ == "__main__":
    sys.exit(main())
