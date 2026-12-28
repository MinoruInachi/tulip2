"""synth.Tap and rack: one app's sound through another's effects.

An 880 Hz sine from an app, one from the prompt and a WAV, all measured at
the output: the same level when rack takes it with everything flat, gone
when its filter is shut (so nothing goes round it), and back when rack is
muted, quits or is never told. Needs an audio device; skips without one.
"""
import math
import struct
import sys
import time

import surfer
import ui

surfer.init(ui.W, ui.H)

import audiofile
import c_amy
import c_bus
import synth

amy = synth.amy
bad = [0]


def check(what, ok, why=""):
    print("%s %s%s" % ("ok  " if ok else "FAIL", what,
                       "" if ok else ": %s" % (why,)))
    if not ok:
        bad[0] += 1


def drive(secs):
    peak = 0
    c_amy.levels()
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        surfer.tick()
        ui.tick()
        audiofile.poll()
        peak = max(peak, max(c_amy.levels()))
    return peak


def level():
    drive(0.25)
    return drive(0.25)


def same(a, b):
    return 0.93 < a / b < 1.07


def pick(name):
    prev = synth.owner("rack")        # as the host has it for a tap
    app.choose(name)
    synth.owner(prev)


def host(fn, *args):
    prev = synth.owner("rack")
    fn(*args)
    synth.owner(prev)


def shut(on):
    """The filter, all the way down or all the way up, and on."""
    app._turned("cutoff")(0.0 if on else 1.0)
    app._turned("reso")(0.0)
    host(app.tick, "filter", True)


class Tone(ui.App):
    def build(self):
        self.snd = synth.Group("tone things")   # not the app's own name
        self.o = self.snd.Oscs(1)
        self.o.send(0, wave=amy.SINE, freq=880, vel=1, amp=2)


if not c_amy.blocks():
    c_amy.start()
    time.sleep_ms(300)
k = c_amy.blocks()
time.sleep_ms(300)
if c_amy.blocks() - k < 20:
    print("skip  this machine has no audio device running")
    sys.exit(0)

home = ui.UIScreen("home")
home.present()
drive(0.3)
tone = Tone()
tone.present()
plain = level()
check("the tone is heard", plain > 0.05, plain)
ui.start("rack")
app = sys.modules["rack"].APP
drive(0.6)
check("the menu has the input, the REPL and the app, and not rack",
      app.names == [None, "REPL", "tone"], app.names)
got = level()
check("nothing changes until it is chosen", same(got, plain), (plain, got))

def touch(x, y):
    for ph in (0, 2):
        surfer._touch(x, y, ph)
        drive(0.05)


# the menu, by finger: open it, then the last row of three
for y in range(230, 60, -12):
    touch(200, 48)
    touch(200, y)
    if app.source:
        break
check("the menu chooses it", app.source == "tone", app.source)
check("choosing it takes nothing yet", same(level(), plain)
      and not c_bus.stats()[0])
host(app.tick, "EQ", True)              # flat, so it changes nothing
got = level()
check("an effect on it: no louder or softer", same(got, plain), (plain, got))
check("...and it is the tap that plays it", c_bus.stats()[0] == 1)
host(app.on_mix, 0.5)
got = level()
check("...half dry as well", same(got, plain), (plain, got))
host(app.on_mix, 1.0)


shut(True)
got = level()
check("the filter works on it, and nothing goes round it",
      got < plain / 20, (plain, got))
tone.ui.present()
got = level()
check("still, with the app itself on screen", got < plain / 20, got)
shut(False)
wide = level()
tone.snd.volume(0.5)
got = level()
check("the app's own level works through it", 0.45 < got / wide < 0.55,
      (wide, got))
tone.snd.volume(1.0)
host(app.on_volume, 0.25)
got = level()
check("...and so does the volume knob", 0.45 < got / wide < 0.55, (wide, got))
host(app.tick, "filter", False)
host(app.tick, "EQ", False)
got = level()
check("...with nothing ticked as well", 0.45 < got / plain < 0.55
      and not c_bus.stats()[0], (plain, got))
host(app.on_volume, 0.0)
got = level()
check("...all the way down", got < plain / 100, got)
host(app.tick, "EQ", True)
got = level()
check("...with a chain too", got < plain / 100, got)
host(app.on_volume, 0.5)
shut(False)
got = level()
check("...and back", same(got, wide), (wide, got))


def lit():
    drive(0.6)
    return app.vu.lit[:]


was = ui.current()
app.ui.present()                        # it only looks while it is seen
drive(0.5)
one = lit()
check("the meter moves", 5 < one[0] < 28 and abs(one[0] - one[1]) < 2, one)
v = drive(0.5)
check("...and says what comes out", abs(app.vu.db[0] - 20 * math.log10(v)) < 1.5,
      (app.vu.db, v))
host(app.on_volume, 0.25)
drive(1)
got = lit()
check("...half as loud is 6 dB, 4 segments", abs(one[0] - got[0] - 4) < 2, (one, got))
host(app.on_volume, 0.5)
host(app.tick, "filter", False)
host(app.tick, "EQ", False)
drive(0.5)
got = lit()
check("...the same with no effects", abs(one[0] - got[0]) < 2, (one, got))
host(app.on_volume, 0.0)
drive(2)
check("...and goes out", lit() == [0, 0], app.vu.lit)
was.present()
host(app.on_volume, 0.5)
host(app.tick, "EQ", True)
drive(0.5)
synth.send(volume=0.5)
got = level()
check("the master is in it once", 0.45 < got / wide < 0.55, (wide, got))
synth.send(volume=1.0)

shut(True)
extra = synth.Group("more")             # the prompt's: not the app's
o = extra.Oscs(1)
o.send(0, wave=amy.SINE, freq=880, vel=1, amp=2)
got = level()
check("only that app is taken", same(got, plain), (plain, got))
host(app.tick, "filter", False)
host(app.tick, "EQ", False)
pick(synth.REPL)
shut(True)
got = level()
check("the REPL is the other way about", same(got, plain), (plain, got))
tone.o.off(0)
got = level()
check("...and is what was played at the prompt", got < plain / 20, got)
host(app.tick, "filter", False)
bare = level()
app.tick("EQ", True)                    # called by nobody in particular
got = level()
check("a chain made from the prompt does not swallow itself",
      same(got, bare) and got > plain / 4, (bare, got))
host(app.tick, "EQ", False)
extra.release()

# two at once: a filter on the app, reverb on the prompt's
host(app.tick, "filter", False)
host(app.tick, "reverb", True)
pick("tone")
check("a board remembers its own", not app.ticks["reverb"].value
      and not app.ticks["filter"].value and app.knobs["cutoff"].value < 0.01)
tone.o.send(0, wave=amy.SINE, freq=880, vel=1, amp=2)
shut(True)
extra = synth.Group("more")
o = extra.Oscs(1)
drive(0.3)
check("two apps, two chains", c_bus.stats()[0] == 3, c_bus.stats())
check("...the filter is on the one", level() < plain / 20)
o.send(0, wave=amy.SINE, freq=880, vel=1, amp=2)
check("...and not on the other", level() > plain * 0.8)
o.off(0)
drive(0.1)
check("...which has the reverb: it rings on", drive(0.15) > plain / 20)
pick(synth.REPL)
check("back to the first, as it was left", app.ticks["reverb"].value
      and not app.ticks["filter"].value)
app.ui.present()
check("the glass says who has what", app.summed is not None
      and drive(0.6) >= 0 and "tone: filter" in app.summed
      and "REPL: reverb" in app.summed, app.summed)
host(app.tick, "reverb", False)
extra.release()
tone.o.off(0)
shut(True)

n = 24000
d = b"".join(struct.pack("<h", int(16000 * math.sin(2 * math.pi * 880 * i / n)))
             for i in range(n))
with open("t.wav", "wb") as f:
    f.write(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, n, n * 2, 2, 16)
            + b"data" + struct.pack("<I", len(d)) + d)
t = audiofile.play("t.wav", loop=True)
check("a file played at the prompt goes through too", level() < plain / 20)
host(app.tick, "filter", False)
got = level()
check("...and is heard without it", got > 0.05, got)
host(app.tick, "filter", True)
app.board.wet.mute()
back = level()
check("a tap nobody reads takes nothing", same(back, got), (got, back))
app.board.wet.unmute()
check("...and takes it again when somebody does", level() < plain / 20)
app.ui.quit()
back = level()
check("quitting rack plays it plain", t.playing and same(back, got),
      (got, back))
t.stop()

ui.start("rack")
app = sys.modules["rack"].APP
pick("tone")
shut(True)
tone.ui.quit()
drive(0.6)
check("an app that quit stays chosen", app.names[-1] == "tone"
      and app.bpm_say == "no audio...", (app.names, app.bpm_say))
tone = Tone()
tone.present()
check("...and is taken when it comes back", level() < plain / 20)
app.ui.present()
pick(None)
drive(0.1)
heard = app.board.wet is not None
home.present()
check("the input is for rack on screen only",
      heard and app.board.wet is None)
check("...and an app is not", level() < plain / 20)
host(app.choose, "tone")
host(app.on_volume, 0.1)
app.ui.quit()
got = level()
check("quit, and the app is plain, its volume too", same(got, plain), (plain, got))
tone.ui.quit()
check("nothing is left", level() < 0.002 and not synth._taps
      and not [n for n in synth._buses if n.startswith("rack")])
print("rack: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
