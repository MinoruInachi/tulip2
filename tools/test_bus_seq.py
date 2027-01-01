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

# ---- synth.py's two: the common one, and an app's own
synth.reset()
synth.tempo(120)
game = synth.Group("game", bpm=132)
band = synth.Group("band")
own = game.sequencer
check("a Group is on the common sequencer", band.sequencer is synth.common)
check("...and one with a bpm is on its own bus's",
      own is not synth.common and own.number == game.bus() and own is game.sequencer)
time.sleep(0.1)
check("...at that tempo, and nobody else's moved",
      c_amy.seq_tempo(own.number) == 132 and synth.tempo() == 120
      and c_amy.seq_tempo(0) == 120 and c_amy.seq_tempo(band.bus()) == 120)
song, beat = game.Seq(4), band.Seq(4)
i = game.Synth(polyphony=1, patch=0)
song.set(0, tick=0, period=192, synth=i.number, note=40, vel=0.01)
beat.set(0, tick=0, period=192, synth=i.number, note=40, vel=0.01)
check("each plays on its own", c_amy.seq_count(own.number) == 1 and c_amy.seq_count(0) == 1)
# fit= is in ticks; amy only knows the machine's tempo, so on a sequencer
# with its own the ticks go to amy as fit_ms at that sequencer's tempo.
j = band.Synth(polyphony=1, patch=0)
m = amy.message(synth=i.number, fit=48)
check("fit= on a sequencer of its own goes as ms at its tempo",
      "pF48" in m and "pM454.5" in m, m)      # 48 ticks at 132 bpm
m = amy.message(synth=j.number, fit=48)
check("...and on the common one stays in ticks", "pF48" in m and "pM0" in m, m)
m = amy.message(synth=j.number, fit=96, ticks=song._at(0, 192, song.slot(1)))
check("...a ticks= that names a sequencer decides it", "pM909.09" in m, m)
m = amy.message(synth=i.number, fit=0)
check("...fit=0 gives the ms up", "pF0" in m and "pM0" in m, m)
m = amy.message(synth=i.number, fit=48, fit_ms=250)
check("...and a fit_ms of the caller's own is left alone", "pM250" in m, m)
song.set(0, tick=48, period=192, synth=i.number, note=40, vel=0.01)
check("...is rewritten there", c_amy.seq_count(own.number) == 1)
game.mute()
check("...and muted there", c_amy.seq_count(own.number) == 0 and c_amy.seq_count(0) == 1)
check("a muted one is not playing", not own.playing() and synth.common.playing())
game.unmute()
check("...and comes back", c_amy.seq_count(own.number) == 1 and own.playing())
a, b = own.downbeat(), synth.downbeat()
check("they keep separate bars", own.downbeat() == a and synth.downbeat() == b
      and synth.common.downbeat() == b)
own.tempo(60)
synth.tempo(90)
time.sleep(0.1)
check("and separate tempos", c_amy.seq_tempo(own.number) == 60 and own.tempo() == 60
      and synth.tempo() == 90 and c_amy.seq_tempo(0) == 90)
r = rate(own.number)
check("...really", near(r, 60), "%.1f ticks/s" % r)
check("ms_ticks is the sequencer's", own.ms_ticks(1000) == 48 and synth.ms_ticks(1000) == 72)
got = []
tk = game.Ticks(lambda t0, t1: got.append((t0, t1)), ahead=48)
synth.tick_poll()
check("Ticks counts its ticks", got and abs(got[0][1] - own.tick() - 48) <= 2, got)
tk.release()
n = c_amy.seq_count(own.number)
game.fade(200)
check("fade() is scheduled on it", c_amy.seq_count(own.number) == n + 8)
two = synth.Group("game bass", sequencer=own)
check("a second Group can share it", two.sequencer is own and two.bus() != own.number)
c_amy.seq_tempo(own.number, 200)            # as an overload would leave it
synth.resync()
check("resync puts the tempo back", c_amy.seq_tempo(own.number) == 60)
was = synth.owner("game")
x = synth.Group("whose", bpm=77)
xs = x.Seq(1)
xs.set(0, tick=0, period=48, synth=i.number, note=40, vel=0.01)
synth.owner(was)
check("sequencer_of: an app with its own", synth.sequencer_of("game") is x.sequencer
      and not synth.sequenced("game"))
xs.mute()
check("...and one that is stopped", synth.sequencer_of("game") is None)
x.release()
num = own.number
two.release()
game.release()
next_ = synth.Group("next")
next_.bus()
time.sleep(0.1)
check("the next app on that bus is on the common tempo",
      next_.bus() == num and c_amy.seq_tempo(num) == 90)
next_.release()
band.release()
i.live = False

if fails:
    print("\nFAIL —", ", ".join(fails))
    sys.exit(1)
print("\nOK — one sequencer a bus, and the old messages still work")
