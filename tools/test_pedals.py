"""synth.tap() and pedals: one app's sound through another's effects.

An 880 Hz sine from an app, one from the prompt and a WAV, all measured at
the output: the same level when pedals takes it with everything flat, gone
when its filter is shut (so nothing goes round it), and back when pedals is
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
    prev = synth.owner("pedals")        # as the host has it for a tap
    app.choose(name)
    synth.owner(prev)


def shut(on):
    app.vals["cutoff"] = 40.0 if on else 12000.0
    app.apply("cutoff")
    app.mix.value = 1.0
    app.on_mix(1.0)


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
ui.start("pedals")
app = sys.modules["pedals"].APP
drive(0.6)
check("the menu has the input, the REPL and the app, and not pedals",
      app.names == [None, "REPL", "tone"], app.names)
got = level()
check("nothing changes until it is chosen", same(got, plain), (plain, got))

def touch(x, y):
    for ph in (0, 2):
        surfer._touch(x, y, ph)
        drive(0.05)


# the menu, by finger: open it, then the last row of three
for y in range(130, 40, -8):
    touch(ui.W - 100, 24)
    touch(ui.W - 100, y)
    if app.source:
        break
check("the menu chooses it", app.source == "tone", app.source)
got = level()
check("chosen: no louder or softer", same(got, plain), (plain, got))
check("...and it is the tap that plays it", c_bus.stats()[0])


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
pick(synth.REPL)
got = level()
check("the REPL is the other way about", same(got, plain), (plain, got))
tone.o.off(0)
got = level()
check("...and is what was played at the prompt", got < plain / 20, got)
extra.release()

n = 24000
d = b"".join(struct.pack("<h", int(16000 * math.sin(2 * math.pi * 880 * i / n)))
             for i in range(n))
with open("t.wav", "wb") as f:
    f.write(b"RIFF" + struct.pack("<I", 36 + len(d)) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, n, n * 2, 2, 16)
            + b"data" + struct.pack("<I", len(d)) + d)
t = audiofile.play("t.wav", loop=True)
check("a file played at the prompt goes through too", level() < plain / 20)
synth.tap(None)
got = level()
check("...and is heard without it", got > 0.05, got)
pick(synth.REPL)
for g in ("dry", "wet"):
    getattr(sys.modules["pedals"], g).mute()
back = level()
check("a tap nobody reads takes nothing", same(back, got), (got, back))
sys.modules["pedals"].wet.unmute()
check("...and takes it again when somebody does", level() < plain / 20)
app.ui.quit()
back = level()
check("quitting pedals plays it plain", t.playing and same(back, got),
      (got, back))
t.stop()

ui.start("pedals")
app = sys.modules["pedals"].APP
pick("tone")
tone.ui.quit()
drive(0.6)
check("an app that quit stays chosen", app.names[-1] == "tone"
      and "not making" in app.said, (app.names, app.said))
shut(True)
tone = Tone()
tone.present()
check("...and is taken when it comes back", level() < plain / 20)
app.ui.present()
pick(None)
home.present()
got = level()
check("the input is for pedals on screen only, and the app is let go",
      app.wet.muted
      and same(got, plain), (plain, got))
app.ui.quit()
tone.ui.quit()
check("nothing is left", level() < 0.002 and not synth._tapped[0])
print("pedals: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
