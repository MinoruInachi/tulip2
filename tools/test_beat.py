"""The beat tracker, and pedals' two uses of it, on a loop of known tempo.

A kick on every beat and a hat between, played at the prompt: the tempo it
hears, that the beat is the kick and not the hat, the echo's time, and the
sequencer brought onto the same beat -- with pedals in the background.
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
    prev = synth.owner("pedals")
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
    for k in range(beats * 2):
        at = int(k * half)
        for i, v in enumerate(hat if k & 1 else kick):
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
ui.start("pedals")
app = sys.modules["pedals"].APP
drive(0.7)
check("both are off to begin with", not app.board.sync and not app.seq_sync
      and not app.sync_box.value and not app.seq_box.value)
host(app.choose, "REPL")
was = app.board.val("ec_time")
host(app.set_sync, True)
host(app._seq_picked, app.names.index("REPL"))
host(app.set_seq, True)
check("nothing playing: it listens, and changes nothing",
      app.board.val("ec_time") == was and synth.tempo() == 108.0
      and app.sync_say == "listening..." == app.seq_say)
t = audiofile.play("b.wav", loop=True)
home.present()                          # and pedals goes on in the background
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
check("and it stays there: no hunting", len(sent) <= 2
      and all(abs(v - BPM) < 0.015 * BPM for v in sent), sent)
synth._send = real

app.ui.present()
host(app.set_note, 0)
check("a 1/4 note is twice as long", abs(app.board.val("ec_time") - 2 * ms) < 8,
      app.board.val("ec_time"))
host(app.set_note, 3)
check("...and a 1/32 a quarter", abs(app.board.val("ec_time") - ms / 4) < 2,
      app.board.val("ec_time"))
host(app.choose, None)
check("the delay is each sound's own", not app.board.sync
      and not app.sync_box.value and app.seq_box.value)
host(app.choose, "REPL")
check("...as it was left", app.sync_box.value and app.notes.value == 3)
app._turned("ec_time")(0.5)
check("turning the time knob takes it back", not app.board.sync
      and app.board.val("ec_time") > 300, app.board.val("ec_time"))

# an app on the sequencer: its tempo is known, and it cannot lead
prev = synth.owner("drums")
g = synth.Group("drums")
s = g.Synth(polyphony=1, patch=0)
q = g.Seq(1)
q.set(0, tick=0, period=48, synth=s.number, note=40, vel=0.1)
synth.owner(prev)
drive(0.7)
host(app.choose, "drums")
host(app.set_note, 0)
host(app.set_sync, True)
drive(0.5)
want = 60000.0 / app.seq_bpm
check("an app on the synced sequencer has its tempo",
      abs(app.board.val("ec_time") - want) < 8, (want, app.board.val("ec_time")))
host(app._seq_picked, app.names.index("drums"))
now = synth.tempo()
drive(1.5)
check("...and does not lead it", synth.tempo() == now
      and "already" in app.seq_say, app.seq_say)

host(app.set_seq, False)
app.ui.quit()
drive(0.4)
check("quitting stops it all", not synth._taps and synth.tempo() == now)
t.stop()
print("beat: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
