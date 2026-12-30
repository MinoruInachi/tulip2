"""The player app, by its own buttons: folders, the playlist, taking things
off it, and going on to the next track with another app on screen.
Needs an audio device for the playing half; skips that without one.
"""
import math
import os
import struct
import sys
import time

import surfer
import ui

surfer.init(ui.W, ui.H)

import audiofile
import c_amy
import fs
import synth
import task

bad = [0]


def check(what, ok, why=""):
    print("%s %s%s" % ("ok  " if ok else "FAIL", what,
                       "" if ok else ": %s" % (why,)))
    if not ok:
        bad[0] += 1


def drive(secs):
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        scr = ui.current()              # as tulip.py's tick has it
        prev = synth.owner(scr.name)
        surfer.tick()
        synth.owner(prev)
        task.poll()
        ui.tick()
        audiofile.poll()


def touch(x, y, x1=None, y1=None):
    prev = synth.owner(ui.current().name)
    surfer._touch(x, y, 0)
    if y1 is not None:
        for i in range(1, 6):
            surfer._touch(x, y + (y1 - y) * i // 5, 1)
        y = y1
    surfer._touch(x, y, 2)
    synth.owner(prev)
    drive(0.08)


def wav(name, secs, hz=440, amp=12000):
    n = int(8000 * secs)
    d = bytearray(n * 2)
    for i in range(n):
        struct.pack_into("<h", d, i * 2, int(amp * math.sin(6.2832 * hz * i / 8000)))
    with open(name, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt "
                + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
                + b"data" + struct.pack("<I", len(d)) + d)


root = fs.root()
os.mkdir(root + "songs")
for n in ("a.wav", "b.wav", "c.WAV"):
    wav(root + "songs/" + n, 1.2)
wav(root + "long.wav", 20)
wav(root + ".hidden.wav", 0.1)
with open(root + "notes.txt", "w") as f:
    f.write("no")
with open(root + "bad.mp3", "w") as f:
    f.write("this is not a sound")

home = ui.UIScreen("home")
home.present()
ui.start("player")
app = sys.modules["player"].APP
drive(0.2)
F, L = app.files, app.plays
pl = sys.modules["player"]
Z = pl.F            # the app's own fit: its 1024x546 numbers on this screen


def row(rows, name, minus=False):
    """The middle of the row that says that."""
    k = [t for t, _f in rows.items].index(name)
    x = rows.x + (rows.w - pl.BAR_W - Z(4) - Z(24) if minus else Z(120))
    return x, rows.y + (k - rows.top) * pl.ROW_H + pl.ROW_H // 2


def names(rows):
    return [t for t, _f in rows.items]


ADD = (F.x + Z(100), ui.APP_H - pl.PAD - pl.BTN_H // 2)
PLAY = (F.x + F.w - Z(100), ui.APP_H - pl.PAD - pl.BTN_H // 2)

check("it opens at the root, folders and sounds and nothing else",
      app.here == root and "songs" in names(F) and "long.wav" in names(F)
      and "notes.txt" not in names(F) and ".hidden.wav" not in names(F), names(F))
touch(*ADD)
check("nothing chosen, nothing added", app.list == [] and "choose" in app.shown)
touch(*row(F, "songs"))
check("a tap goes into a folder", app.here == root + "songs/"
      and names(F) == ["..", "a.wav", "b.wav", "c.WAV"], (app.here, names(F)))
for n in ("a.wav", "b.wav", "c.WAV"):
    touch(*row(F, n))
    touch(*ADD)
check("three on the playlist", names(L) == ["a.wav", "b.wav", "c.WAV"], names(L))
touch(*row(L, "b.wav", True))
check("- takes one off", names(L) == ["a.wav", "c.WAV"], names(L))
touch(*row(F, ".."))
check("and back up", app.here == root, app.here)
touch(*row(F, "bad.mp3"))
touch(*PLAY)
check("one that will not play says so", "bad.mp3" in app.shown
      and app.ours() is None, app.shown)

many = type(F)(app, 0, 0, 300, 4, lambda k: hits.append(k))
hits = []
many.set([("%d" % i, None) for i in range(1000)])
touch(100, Z(150), 100, Z(30))
check("a drag scrolls and does not tap", many.top == 3 and not hits, (many.top, hits))
touch(100, Z(50))
check("a tap taps", hits == [4], hits)
for g in many.rows:
    g[0].destroy()
many.bar.node.destroy()

if not c_amy.blocks():
    c_amy.start()
    time.sleep_ms(300)
k = c_amy.blocks()
time.sleep_ms(300)
if c_amy.blocks() - k < 20:
    print("skip  this machine has no audio device running")
else:
    touch(*row(F, "long.wav"))
    touch(*PLAY)
    drive(1)
    t = app.ours()
    check("Play plays it", t and t.playing and app.shown == "long.wav", app.shown)
    check("it is the player's sound", "player" in synth.sources(), synth.sources())
    check("the meter moves", app.vu.lit[0] > 5 and app.vu.lit[1] > 5, app.vu.lit)
    was = app.vu.db[0]
    prev = synth.owner("player")
    app.set_volume(0.5)
    synth.owner(prev)
    drive(1)
    check("the volume is 6 dB for half", 4.5 < was - app.vu.db[0] < 7.5,
          (was, app.vu.db))
    app.set_volume(1.0)
    ui.start("rack")
    rack = sys.modules["rack"].APP
    prev = synth.owner("rack")
    rack.choose("player")
    rack.tick("EQ", True)
    synth.owner(prev)
    ui.start("player")
    drive(1)
    check("...and with rack on it", abs(app.vu.db[0] - was) < 1.5, (was, app.vu.db))
    rack.ui.quit()
    ui.start("player")
    app._seek(0.5)
    drive(0.6)
    check("the slider seeks", 9.5 < t.position < 12, t.position)
    surfer._key(surfer.KEY_TEXT, " ", False)
    drive(0.2)
    check("space pauses", not t.playing and app.ours() is t)
    touch(pl.PAD + Z(12 + 68 + 30), pl.PAD + Z(56 + 25))
    check("the play button goes on", t.playing)
    touch(pl.PAD + Z(12 + 68 * 2 + 30), pl.PAD + Z(56 + 25))
    check("stop stops", app.ours() is None and audiofile.current() is None)

    touch(*row(L, "a.wav"))
    check("a tap in the playlist plays it", app.at == 0 and app.shown == "a.wav",
          (app.at, app.shown))
    home.present()
    drive(1.8)
    check("the next one follows, from the background", app.at == 1
          and app.shown == "c.WAV" and app.ours() is not None, (app.at, app.shown))
    check("...and is still the player's", "player" in synth.sources()
          and synth.REPL not in synth.sources()[1:], synth.sources())
    drive(1.6)
    check("...and then it ends", app.ours() is None and app.at == -1, app.at)
    ui.start("player")
    app.play_at(0)
    app.remove(0)
    drive(0.1)
    check("taken off while it plays, it plays on", app.ours() is not None
          and names(L) == ["c.WAV"])
    drive(1.6)
    check("...and what followed it follows", app.shown == "c.WAV" and app.at == 0,
          (app.shown, app.at))

app.save()
app.ui.quit()
drive(0.2)
check("quitting stops it", audiofile.current() is None
      and "player" not in synth.sources(), synth.sources())
ui.start("player")
app = sys.modules["player"].APP
drive(0.1)
check("the playlist is kept", app.list[-1:] == [root + "songs/c.WAV"], app.list)
app.ui.quit()
print("player: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
