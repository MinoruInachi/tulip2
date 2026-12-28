"""Headless test of gamma9001's pattern export — a beat as a .py module.

Run by `make test-gamma-export`. Two halves:

  * `export_text()` and the MODULE it writes, imported from a scratch
    directory and driven for real — start / pattern / stop / update /
    release against the same allocator gamma9001 itself is holding.
    The checks are on the registry and on the Seq's own events, because
    the whole point of the export is playing BESIDE other apps: the
    numbers must not collide, importing must allocate nothing until
    start(), and stop() must mute only its own slots.
  * the app's panel, through surfer's real touch and key queues: the
    button on the pattern page opens it, a typed name lands in the
    field (a textinput has no keyboard of its own — a test that assigns
    .text passes on a broken app), export writes the file, the
    overwrite is ARMED rather than taken, and ^Q closes the panel
    instead of the app (holds_quit_key).

Prints OK or FAIL and exits non-zero on failure.
"""
import os
import sys

import surfer

import synth      # noqa: E402
import ui         # noqa: E402

# A test that writes files must not write among the user's own — chdir
# into a scratch dir first (the files test's rule). argv[0] is the
# abspath of this file, so the repo is two levels up.
_repo = sys.argv[0].rsplit("/", 2)[0]
_work = _repo + "/build/gexport"
for _part in (_repo + "/build", _work):
    try:
        os.mkdir(_part)
    except OSError:
        pass
os.chdir(_work)
for _f in os.listdir("."):
    try:
        os.remove(_f)
    except OSError:
        pass
sys.path.insert(0, _work)

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-56s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


surfer.init(ui.W, ui.H)
host = ui.UIScreen("host")          # stand-in for the REPL: app #0
host.present()

import gamma9001                    # noqa: E402  — presents on import

state = gamma9001.state


def tap(x, y):
    surfer._touch(x, y, 0)
    surfer.tick()
    surfer._touch(x, y, 2)
    surfer.tick()


def mid(r):
    return r[0] + r[2] // 2, r[1] + r[3] // 2


# ------------------------------------------------- the length strip
# Tap column 7 (index 6) on the strip over the pads: the pattern is 7
# long, the steps past it are CLEARED FROM THE SEQUENCER and kept in the
# state, and every surviving event's period is the short loop — which is
# what makes it loop at 7 with no Python in the path.
gseq = gamma9001.seq
lit = sum(1 for ch in range(gamma9001.NUM_CH)
          for st in range(gamma9001.NUM_STEPS)
          if state["patterns"][0][ch][st])
check("the starter beat is in the sequencer",
      len(gseq._events) == lit and lit == 14, str(len(gseq._events)))

sx = gamma9001.PAD_X + 6 * gamma9001.PAD_PITCH + gamma9001.PAD_W // 2
sy = gamma9001.LEN_Y + gamma9001.LEN_H // 2
tap(sx, sy)
check("a tap on the strip sets the pattern's length",
      state["lengths"][0] == 7, str(state["lengths"][0]))
inside = sum(1 for ch in range(gamma9001.NUM_CH) for st in range(7)
             if state["patterns"][0][ch][st])
check("...keeping only the events inside it",
      len(gseq._events) == inside and inside == 7,
      str(len(gseq._events)))
check("...every one on the short loop",
      all(p == 7 * gamma9001.TICK for (_t, p, _m) in gseq._events.values()),
      str([(p) for (_t, p, _m) in gseq._events.values()]))
check("...and the pads keep their state",
      state["patterns"][0][4][8] == 1)      # a hat past the length

tap(gamma9001.PAD_X + 15 * gamma9001.PAD_PITCH + gamma9001.PAD_W // 2, sy)
check("tapping column 16 restores the full pattern",
      state["lengths"][0] == 16 and len(gseq._events) == lit,
      "%d, %d events" % (state["lengths"][0], len(gseq._events)))

# a second pattern, hits on channel 3 at steps 0 and 10, SEVEN long —
# so the export carries a short pattern whose kept state runs past it
# (the starter beat lives in pattern 0 -> exported key 1)
state["patterns"][2][3][0] = 1
state["patterns"][2][3][10] = 1
state["lengths"][2] = 7

# ------------------------------------------------------------ the text
import beatexport                   # noqa: E402

check("an unimportable name is refused",
      not beatexport.name_ok("my beat")
      and not beatexport.name_ok("1beat")
      and not beatexport.name_ok("")
      and beatexport.name_ok("beats_2"))

text = gamma9001.export_text("beats")
check("export_text returns source", text is not None and "import synth" in text)
check("...carrying the tempo", "BPM = 120" in text)
# starter beat uses channels 0, 1, 4; our extra pattern adds 3 — and
# nothing else should ride along: an importer pays per synth
_chan_block = text.split("CHANNELS = [", 1)[1].split("]", 1)[0]
check("...only the four channels in use",
      len([ln for ln in _chan_block.split("\n")
           if ln.strip().startswith("(")]) == 4, _chan_block)
check("...and only the two patterns with a lit step",
      "    1: [" in text and "    3: [" in text and "    2: [" not in text)
check("...and the short pattern's length, alone",
      "LENGTHS = {3: 7}" in text, text)
# start() phase-shifts onto the running clock instead. RESET_TIMEBASE
# rewinds every clock AMY has while the render thread is reading them:
# measured, a machine up a few seconds smears the pattern into a
# continuous roll for over a second — reported from the bench as "an
# oscillating tone instead of the beat".
check("...and it never resets the machine's timebase",
      "send(reset" not in text and "_phase" in text)

f = open("beats.py", "w")
f.write(text)
f.close()

# ------------------------------------------------------- the module, live
import beats                        # noqa: E402

check("import allocates nothing", not synth.owned("beats"),
      str(synth.owned("beats")))
check("...and makes no sound (no seq yet)", beats._seq is None)

beats.start()
check("start() allocates under the module's name",
      len(synth.owned("beats")) > 0, str(synth.owned("beats")))
check("...and asserts the exported tempo", int(synth.tempo()) == 120,
      str(synth.tempo()))

g_synths = set(a.number for a in synth.owned("gamma9001")
               if a.kind == "synth")
b_synths = set(a.number for a in synth.owned("beats") if a.kind == "synth")
check("its synth numbers are its own, not gamma9001's",
      b_synths and not (b_synths & g_synths),
      "%s vs %s" % (sorted(b_synths), sorted(g_synths)))

g_seq = [a for a in synth.owned("gamma9001") if a.kind == "seq"][0]
b_seq = [a for a in synth.owned("beats") if a.kind == "seq"][0]
g_span = set(range(g_seq.base, g_seq.base + g_seq.count))
b_span = set(range(b_seq.base, b_seq.base + b_seq.count))
check("its sequencer slots do not overlap gamma9001's",
      not (g_span & b_span), "%d+%d vs %d+%d" % (g_seq.base, g_seq.count,
                                                 b_seq.base, b_seq.count))

# the starter beat's distinct steps: kick {0,4,8,12}, snare {4,12},
# hats every 2nd -> union is the 8 even steps, ONE slot each
check("one slot per lit step, 8 for the starter beat",
      len(beats._seq._events) == 8, str(sorted(beats._seq._events)))
tick4, per4, msgs4 = beats._seq._events[4]
check("step 4 is one tag firing three channels",
      len(msgs4) == 3 and per4 == 16 * beats.TICK, str(msgs4))
w4 = beats._seq._wires[4]
check("...as one wire, schedule leading once",
      w4[:1] == "H" and "H" not in w4[1:] and w4.count("Z") == 3, repr(w4))
_t0, _p0, msgs0 = beats._seq._events[0]
check("the accent is half again as loud",
      any(abs(m["vel"] - 1.2) < 1e-6 for m in msgs0), str(msgs0))

step = beats.update()
check("update() answers a step while playing",
      isinstance(step, int) and 0 <= step < 16, str(step))

beats.pattern(3)
check("pattern(3) plays only the steps inside its length",
      len(beats._seq._events) == 1 and 0 in beats._seq._events,
      str(sorted(beats._seq._events)))
_t, p3, pm = beats._seq._events[0]
check("...on the seven-step loop", p3 == 7 * beats.TICK, str(p3))
check("...on beats' own channel-3 synth, not gamma9001's",
      pm[0]["synth"] in b_synths, str(pm))
check("...with the step past the length kept in the data",
      beats.PATTERNS[3][2][10] == 1)
step = beats.update()
check("update() wraps at the pattern's length",
      isinstance(step, int) and 0 <= step < 7, str(step))

beats.pattern(99)                   # complains, must not raise or wipe
check("an unknown pattern changes nothing",
      len(beats._seq._events) == 1)

beats.stop()
check("stop() mutes and update() goes quiet",
      b_seq.muted and beats.update() is None)
check("...and gamma9001 still holds its own block",
      len(synth.owned("gamma9001")) > 0)

beats.start()
check("start() after stop() resumes the current pattern",
      not b_seq.muted and len(beats._seq._events) == 1)

# ------------------------- the harmonized API: bus, volume, transpose,
# fades (beatexport's TAIL — shared with pattern's export)
b_bus = synth.bus_of("beats")
check("the beat holds a bus of its own",
      isinstance(b_bus, int) and b_bus > 0
      and b_bus != synth.bus_of("gamma9001"),
      "%s vs %s" % (b_bus, synth.bus_of("gamma9001")))
beats.volume(0.5)
check("volume() is the beat's own level",
      abs(synth._busvols.get("beats", 0) - 0.5) < 1e-6,
      str(synth._busvols.get("beats")))
_t, _p, pm0 = beats._seq._events[0]
n_before = pm0[0]["note"]
beats.transpose(-12)
_t, _p, pm1 = beats._seq._events[0]
check("transpose(-12) drops every note an octave",
      pm1[0]["note"] == n_before - 12,
      "%s -> %s" % (n_before, pm1[0]["note"]))
check("...and the bar kept its place (still one slot, short loop)",
      len(beats._seq._events) == 1 and _p == 7 * beats.TICK)
beats.transpose(0)
beats.fade_out(100)
check("fade_out() goes quiet for update()", beats.update() is None)
beats.start(fade_in=100)
check("start(fade_in=) resumes playing", beats.update() is not None)

# ---------------------------- the shared downbeat: a beat started over
# playing music adopts its bar rather than asserting one of its own.
# The tick is STUBBED far forward first — in a fast test every anchor
# lands near tick 0, so without the stub "adopted the old anchor" and
# "took a fresh one" are the same number and the check proves nothing.
gamma9001.state["phase"] = synth.downbeat()
gamma9001.snd_pattern()
gamma9001.snd_transport(True)
anchor = gamma9001.state["phase"]
_real_tick = synth.seq_tick
synth.seq_tick = lambda *a: _real_tick(*a) + 5000
beats.stop()
beats.start()
check("started beside playing music, the beat adopts its downbeat",
      beats._phase == anchor, "%s vs %s" % (beats._phase, anchor))
gamma9001.snd_transport(False)
beats.stop()
d_idle = synth.downbeat()
check("...and with everything stopped the bar re-anchors to now",
      d_idle >= 5000, str(d_idle))
synth.seq_tick = _real_tick
beats.start()

beats.release()
check("release() hands everything back", not synth.owned("beats"),
      str(synth.owned("beats")))
beats.start()
check("...and start() after release() re-allocates",
      len(synth.owned("beats")) > 0)
beats.release()

# ------------------------------------------------------------- the panel
view = gamma9001.export_view

# the pattern page is behind the `controls >` button (720, 9, 128, 30)
tap(720 + 64, 9 + 15)
bx, by = mid(view["layout"]["button"])
tap(bx, by)
check("the export button opens the panel", view["open"])
check("...defaulting into the scratch cwd", view["dir"] == _work,
      repr(view["dir"]))

# a tap on the scrim, off the panel, closes it
tap(20, 480)
check("a tap anywhere else closes it", not view["open"])
tap(bx, by)
check("...and it opens again", view["open"])

# type a name THROUGH THE QUEUE: 5 backspaces over the prefill, then ours
for _ in range(5):
    surfer._key(surfer.KEY_BACKSPACE, "", False)
for ch in "mybeat":
    surfer._key(surfer.KEY_TEXT, ch, False)
ui.tick()
check("typed keys land in the name field",
      view["name_ti"].text == "mybeat", repr(view["name_ti"].text))

ex, ey = mid(view["layout"]["export"])
tap(ex, ey)
check("export writes the file", "mybeat.py" in os.listdir(_work),
      str(os.listdir(_work)))
check("...and says so", view["note"].startswith("exported"),
      repr(view["note"]))

# the same name again: ARMED, not taken and not refused
tap(ex, ey)
check("an existing file arms instead of overwriting",
      view["armed"] and "exists" in view["note"], repr(view["note"]))
tap(ex, ey)
check("...and the second tap replaces it",
      view["note"].startswith("exported"), repr(view["note"]))

# a name that import would refuse
for _ in range(6):
    surfer._key(surfer.KEY_BACKSPACE, "", False)
for ch in "my beat":
    surfer._key(surfer.KEY_TEXT, ch, False)
ui.tick()
tap(ex, ey)
check("a non-module name is refused with a reason",
      "module name" in view["note"], repr(view["note"]))

# ^Q while the panel is up closes the PANEL, not the drum machine
surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
ui.tick()
check("^Q closes the panel", not view["open"])
check("...and the app survived it",
      any(s.name == "gamma9001" for s in ui.apps()),
      str([s.name for s in ui.apps()]))

# the exported file round-trips through the real importer
sys.modules.pop("mybeat", None)
import mybeat                       # noqa: E402
mybeat.start()
check("the file the panel wrote plays",
      len(synth.owned("mybeat")) > 0 and len(mybeat._seq._events) == 8)
mybeat.release()

print()
if fails:
    print("FAIL (%d):" % len(fails))
    for f_ in fails:
        print("  " + f_)
    sys.exit(1)
print("OK — a beat is a module, and it plays beside its maker")
