"""The per-bus sequencer, in the real build with audio running.

Run by `make test-bus-seq`. tests/test_bus_seq.c checks the sequencer
itself against amy with no MicroPython and no clock; this checks what
that cannot: that the c_amy drivers install it, that amy's render thread
ticks it, and that the messages every app already sends — ticks=, tempo=,
sequencer_run=, reset= — still do what they did when the sequencer was
amy's.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys
import time

import synth
import amy
import c_amy

fails = []


def check(what, ok, detail=""):
    print("%-58s %s %s" % (what, "ok" if ok else "FAIL", detail))
    if not ok:
        fails.append(what)


def rate(bus, secs=1.0):
    a = c_amy.seq_tick(bus)
    time.sleep(secs)
    return (c_amy.seq_tick(bus) - a) / secs


def near(got, bpm):
    want = bpm * 48 / 60.0
    return abs(got - want) <= want * 0.08 + 2


# ---- the clock runs, at the machine's tempo, on every bus
r = rate(0)
check("bus 0 ticks at the default 108 bpm", near(r, 108), "%.1f ticks/s" % r)
check("synth.seq_tick() is bus 0's count", abs(synth.seq_tick() - c_amy.seq_tick(0)) <= 2)

synth.tempo(150)
time.sleep(0.1)
check("tempo= reaches the sequencers", c_amy.seq_tempo(0) == 150 and c_amy.seq_tempo(5) == 150,
      "%r" % c_amy.seq_tempo(0))
r = rate(0)
check("...and bus 0 ticks at 150 bpm", near(r, 150), "%.1f ticks/s" % r)

# ---- a bus with a tempo of its own, alongside
c_amy.seq_tempo(3, 75)
t0, t3 = c_amy.seq_tick(0), c_amy.seq_tick(3)
time.sleep(2.0)
r0, r3 = (c_amy.seq_tick(0) - t0) / 2.0, (c_amy.seq_tick(3) - t3) / 2.0
check("bus 3 at 75 bpm while bus 0 stays at 150", near(r0, 150) and near(r3, 75),
      "%.1f and %.1f ticks/s" % (r0, r3))
synth.tempo(120)
time.sleep(0.1)
check("the machine's tempo leaves bus 3's alone", c_amy.seq_tempo(3) == 75 and c_amy.seq_tempo(0) == 120)
c_amy.seq_tempo(-1, 108)
time.sleep(0.1)
check("seq_tempo(-1) brings every bus back", c_amy.seq_tempo(3) == 108 and c_amy.seq_tempo(0) == 108)
synth.send(tempo=108)   # so synth.tempo() agrees

# ---- ticks= on the wire lands here, not in amy
n = c_amy.seq_count()
amy.send(osc=0, wave=amy.SINE, freq=440, vel=0.0001, ticks=[synth.seq_tick() + 20])
check("a one-off ticks= is stored", c_amy.seq_count() == n + 1)
time.sleep(0.5)
check("...and gone once it has played", c_amy.seq_count() == n)

amy.send(osc=0, vel=0.0001, ticks=[0, 48, 900])
amy.send(osc=0, vel=0, ticks=[24, 48, 900])
check("two repeating events on one tag", c_amy.seq_count() == n + 2)
amy.send(ticks=[0, 0, 900])
check("ticks=[0, 0, tag] clears the tag", c_amy.seq_count() == n)

# ---- the C API: a pattern on another bus
check("seq_add on bus 4", c_amy.seq_add(4, 0, 24, 7, amy.message(osc=0, vel=0.0001)) and c_amy.seq_count(4) == 1)
c_amy.seq_clear(4, 7)
check("seq_clear(bus, tag)", c_amy.seq_count(4) == 0)

# ---- transport and reset, as apps send them
synth.send(sequencer_run=0)
time.sleep(0.1)
a = c_amy.seq_tick(0)
time.sleep(0.5)
check("sequencer_run=0 holds every bus", c_amy.seq_tick(0) == a and not c_amy.seq_run(0))
synth.send(sequencer_run=1)
time.sleep(0.5)
check("sequencer_run=1 resumes", c_amy.seq_tick(0) > a and c_amy.seq_run(0))

amy.send(osc=0, vel=0, ticks=[0, 48, 901])
c_amy.seq_add(6, 0, 48, None, amy.message(osc=0, vel=0))
check("events on two buses", c_amy.seq_count() == n + 2)
amy.send(reset=amy.RESET_SEQUENCER)
time.sleep(0.2)
check("reset=RESET_SEQUENCER clears them all", c_amy.seq_count() == 0, "%d left" % c_amy.seq_count())

time.sleep(0.3)
amy.send(reset=amy.RESET_TIMEBASE)
time.sleep(0.2)
check("reset=RESET_TIMEBASE restarts every count", c_amy.seq_tick(0) < 60 and c_amy.seq_tick(7) < 60,
      "%d" % c_amy.seq_tick(0))

if fails:
    print("\nFAIL —", ", ".join(fails))
    sys.exit(1)
print("\nOK — one sequencer a bus, and the old messages still work")
