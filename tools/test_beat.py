"""The beat tracker, and rack's two uses of it, on a loop of known tempo.

A kick on every beat and a hat between, played at the prompt: the tempo it
hears, that the beat is the kick and not the hat, the echo's time, and the
sequencer brought onto the same beat -- with rack in the background. Every
fourth kick is louder and deeper: the bar, which the tracker has to find,
the sequencer be turned onto, and a pattern started later come in on.
Needs an audio device; skips without one.
"""
import math
import random
import struct
import sys
import time

import surfer
import ui

surfer.init(ui.W, ui.H)

import audiofile
import c_amy
import synth
import task

amy = synth.amy
BPM = 97.0
bad = [0]


def check(what, ok, why=""):
    print("%s %s%s" % ("ok  " if ok else "FAIL", what,
                       "" if ok else ": %s" % (why,)))
    if not ok:
        bad[0] += 1


def drive(secs):
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        surfer.tick()
        task.poll()
        ui.tick()
        audiofile.poll()


def host(fn, *args):
    prev = synth.owner("rack")
    fn(*args)
    synth.owner(prev)


def loop(name, bpm, beats):
    n = 24000
    half = n * 60 / bpm / 2
    d = bytearray(int(half * 2 * beats) * 2)
    kick = [int(14000 * math.exp(-i / 900) * math.sin(
        2 * math.pi * (60 + 90 * math.exp(-i / 300)) * i / n))
        for i in range(4000)]
    hat = [int(5000 * math.exp(-i / 250) * (random.random() * 2 - 1))
           for i in range(1200)]
    one = [int(26000 * math.exp(-i / 1500) * math.sin(
        2 * math.pi * (45 + 60 * math.exp(-i / 400)) * i / n))
        for i in range(6000)]
    for k in range(beats * 2):
        at = int(k * half)
        for i, v in enumerate(hat if k & 1 else kick if k % 8 else one):
            struct.pack_into("<h", d, (at + i) * 2, v)
    with open(name, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt "
                + struct.pack("<IHHIIHH", 16, 1, 1, n, n * 2, 2, 16)
                + b"data" + struct.pack("<I", len(d)) + d)


if not c_amy.blocks():
    c_amy.start()
    time.sleep_ms(300)
k = c_amy.blocks()
time.sleep_ms(300)
if c_amy.blocks() - k < 20:
    print("skip  this machine has no audio device running")
    sys.exit(0)

loop("b.wav", BPM, 32)
home = ui.UIScreen("home")
home.present()
ui.start("rack")
app = sys.modules["rack"].APP
drive(0.7)
check("both are off to begin with", not app.board.sync and not app.lead
      and not app.lead_box.value)
host(app.choose, "REPL")
was = app.board.val("ec_time")
host(app.set_sync, 1)
host(app.set_lead, True)
drive(2.6)
check("nothing playing: it says so, and changes nothing",
      app.board.val("ec_time") == was and synth.tempo() == 108.0
      and app.bpm_say == "no audio..." and app.row == "free", app.bpm_say)
t = audiofile.play("b.wav", loop=True)
drive(0.5)
check("something is: it is listening", app.bpm_say == "listening...", app.bpm_say)
home.present()                          # and rack goes on in the background
sent = []
real = synth._send


def spy(**kw):
    if "tempo" in kw:
        sent.append(kw["tempo"])
    real(**kw)


synth._send = spy
drive(15)


def late(n=12):
    """How far the sequencer's beat is from the kick, in ms, on average."""
    beat = 60000.0 / BPM
    tot = 0
    for _ in range(n):
        drive(0.15)
        a = (synth.seq_tick() - synth.downbeat_tick()) % 48 / 48.0 * 60000.0 / synth.tempo()
        b = t.position * 1000 % beat
        tot += (a - b + beat / 2) % beat - beat / 2
    return tot / n


bpm = app.board.beat()[1]
check("it hears the tempo", abs(bpm - BPM) < 0.5, bpm)
ms = 60000.0 / BPM / 2
check("the echo is a 1/8 note", abs(app.board.val("ec_time") - ms) < 4,
      (ms, app.board.val("ec_time")))
off = late()
check("the sequencer is on the kick, not the hat", abs(off) < 45, off)
check("...at its tempo", abs(synth.tempo() - BPM) < 0.5, synth.tempo())
del sent[:]
drive(6)
check("and it stays there: no hunting", all(abs(v - BPM) < 0.006 * BPM for v in sent), sent)
synth._send = real

# ---- the bar: every fourth kick is the one
BEAT = 60000.0 / BPM


def bar_off(n=9):
    """How many beats the sequencer's bar is ahead of the song's, -2..2:
    the middle one of several looks."""
    got = []
    for _ in range(n):
        drive(0.12)
        a = (synth.seq_tick() - synth.downbeat_tick()) % 192 / 48.0
        b = t.position * 1000 / BEAT % 4
        got.append((a - b + 2) % 4 - 2)
    got.sort()
    return got[n // 2]


for _ in range(20):                     # it has to be sure, and for a while
    if app.seq_barred:
        break
    drive(1)
nb, _b, _c, _l, nxt, _o, _v, now = app.board.beat()
one, conf, _sums = app.board.bar()
song = int((t.position * 1000 + (nxt - now)) / BEAT + 0.5) % 4
check("the tracker is sure which beat is the one", conf >= 0.12, conf)
check("...and it is the loud one", (nb - one) % 4 == song, (nb, one, song))
check("rack has turned the sequencer's bar", app.seq_barred)
off = bar_off()
check("...onto the song's", abs(off) < 0.2, off)
check("the bar is held while it leads", synth.common.held)
a = synth.downbeat_tick()
check("a pattern started now joins that bar, and starts none",
      synth.downbeat() == a and synth.downbeat() == a
      and synth.downbeat_tick() == a, (a, synth.downbeat_tick()))
prev = synth.owner("late")
g = synth.Group("late")
v = g.Synth(polyphony=1, patch=0)
q = g.Seq(1)
q.set(0, tick=synth.downbeat() % 192, period=192, synth=v.number, note=40, vel=0.05)
synth.owner(prev)
drive(3)
off = bar_off()
check("...and the sequencer is still on the song's bar", abs(off) < 0.2, off)
g.release()
host(app.choose, "REPL")
host(app._bar_later, True)
off = bar_off()
check("bar>: its one is a beat later", abs((off + 1 + 2) % 4 - 2) < 0.2, off)
_g, out = app.rows["free"]
x = _g.x_pos + out.x_pos + out.w + 12 + 120
knob = app.mains["volume"][0]
check("bar> is on the screen, clear of the knobs' column",
      x + 52 < ui.W - 12, (x + 52, ui.W))
app.ui.present()
drive(0.3)
for ph in (0, 2):
    surfer._touch(x + 26, _g.y_pos + 14, ph)
    drive(0.1)
off = bar_off()
check("...by hand as well: two beats now", abs(abs(off) - 2) < 0.2, off)
host(app._bar_later, True)
host(app._bar_later, True)
off = bar_off()
check("four presses come round", abs(off) < 0.2, off)
check("...and the tracker is not asked again", app.seq_barred)
home.present()
host(app.set_lead, False)
check("letting go lets the bar go", not synth.common.held)
a = synth.downbeat()
drive(0.3)
check("...so a pattern started alone begins its own", synth.downbeat() != a,
      (a, synth.downbeat()))
host(app.set_lead, True)
drive(6)

app.ui.present()
host(app.set_sync, 0)
check("a 1/4 note is twice as long", abs(app.board.val("ec_time") - 2 * ms) < 8,
      app.board.val("ec_time"))
host(app.set_sync, 3)
check("...and a 1/32 a quarter", abs(app.board.val("ec_time") - ms / 4) < 2,
      app.board.val("ec_time"))
host(app.choose, None)
check("the delay is each sound's own", not app.board.sync
      and not app.lead_box.value and app.lead == ["REPL"])
host(app.choose, "REPL")
check("...as it was left", app.board.sync and app.board.note == 3
      and app.lead_box.value)
check("the readout is this bus's", app.bpm_say == "%.1f BPM" % app.board.known,
      app.bpm_say)
host(app._timesed(2.0), True)
drive(8)
check("x2: the readout, the echo and the sequencer",
      app.bpm_say == "%.1f BPM" % (2 * app.board.known)
      and abs(app.board.val("ec_time") - max(20, ms / 8)) < 6
      and abs(synth.tempo() - 2 * BPM) < 1,
      (app.bpm_say, app.board.val("ec_time"), synth.tempo()))
host(app._timesed(0.5), True)
host(app._timesed(0.5), True)
drive(8)
check("/2, and /2 again", abs(synth.tempo() - BPM / 2) < 0.5, synth.tempo())
off = (synth.seq_tick() - synth.downbeat_tick()) % 48 / 48.0 * 120000.0 / BPM
beat = 60000.0 / BPM
off = (off - t.position * 1000 % beat + beat / 2) % beat - beat / 2
check("...still on the kick", abs(off) < 60, off)
host(app._timesed(2.0), True)
drive(4)
app._turned("ec_time")(0.5)
check("turning the time knob takes it back", not app.board.sync
      and app.board.val("ec_time") > 300, app.board.val("ec_time"))

# an app with a sequencer of its own: nothing to guess, and it can lead
prev = synth.owner("game")
g = synth.Group("game", bpm=132)
v = g.Synth(polyphony=1, patch=0)
s = g.Seq(4)
for k in range(4):
    s.set(k, tick=k * 48, period=192, synth=v.number, note=40, vel=0.5)
synth.owner(prev)
app.refresh()
host(app.choose, "game")
drive(0.5)
check("one of its own: its row, and its tempo at once",
      app.row == "own" and app.bpm_say == "132.0 BPM", (app.row, app.bpm_say))
host(app.set_lead, True)
check("...and it does not lead", app.lead is None)
g.release()
host(app.choose, "REPL")
host(app.set_lead, True)
drive(4)

# an app on the sequencer: its tempo is known, and it cannot lead
prev = synth.owner("drums")
g = synth.Group("drums")
s = g.Synth(polyphony=1, patch=0)
q = g.Seq(1)
q.set(0, tick=0, period=48, synth=s.number, note=40, vel=0.1)
synth.owner(prev)
drive(0.7)
host(app.choose, "drums")
host(app.set_sync, 0)
drive(0.5)
want = 60000.0 / app.seq_bpm
check("an app on the synced sequencer has its tempo",
      abs(app.board.val("ec_time") - want) < 8, (want, app.board.val("ec_time")))
check("...and says so", app.row == "common"
      and app.bpm_say == "%.1f BPM" % synth.tempo(), app.bpm_say)
host(app.set_lead, True)
check("...and cannot lead it", app.lead is None and not app.lead_box.value)
synth.tempo(97.2)
host(app._stepped(1), True)
a1 = synth.tempo()
host(app._stepped(1), True)
a2 = synth.tempo()
host(app._stepped(-1), True)
check("- and + go by halves", (a1, a2, synth.tempo()) == (97.5, 98.0, 97.5)
      and app.bpm_say == "97.5 BPM", (a1, a2, synth.tempo(), app.bpm_say))
host(app.choose, "REPL")
host(app.set_lead, True)
host(app.choose, "drums")
host(app._stepped(1), True)
drive(1)
check("...and whatever led it lets go", app.lead is None and synth.tempo() == 98.0,
      (app.lead, synth.tempo()))
# a finger on +, where it is drawn
_g, out = app.rows["common"]
x, y = _g.x_pos + out.x_pos + out.w + 12 + 60 + 40, _g.y_pos + 14
for ph in (0, 2):
    surfer._touch(x, y, ph)
    drive(0.1)
check("...by hand as well", synth.tempo() == 98.5, (synth.tempo(), x, y))
now = synth.tempo()
app.ui.quit()
drive(0.4)
check("quitting stops it all", not synth._taps and synth.tempo() == now)
t.stop()
print("beat: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
