"""Headless test of appdata and the midicontrol app.

Run by `make test-midicontrol`. Two halves, and the first is the one
other apps will lean on:

  * `appdata` — the round trip, and the three ways it is allowed to fail
    (no file, a broken file, a value that repr cannot round-trip). The
    format is `repr` out and `exec` back, so an object of your own comes
    back as `<Foo object at 0x...>` and is a SyntaxError on the way IN:
    save() has to refuse it at write time or the failure lands next boot,
    a long way from the mistake.
  * `UIScreen.save_data` keying off `self.app` and not `self.name`. The
    bar de-duplicates a second instance to "edit 2"; its settings are
    still the editor's, and getting this wrong gives every instance after
    the first its own private, empty configuration.

Then the app itself. What is checked here is what cannot be seen in a
screenshot:

  * a tap on the READOUT'S TEXT opening that control's window, not its
    neighbour's and not nothing. The readout is a group with the handler
    on the group, because a handler on the background rect leaves the two
    lines of type dead and only the gap between them tappable — the
    settings-font-list bug, which this repo has now made twice.
  * save writing through to the config, the readout, the widget's tint
    AND the file; cancel writing through to none of them.
  * the CC actually going out, and the dedupe: a widget reports a float
    and MIDI carries seven bits, so most of a slow drag is the same
    number twice.
  * "send to apps" reaching a `midi.add` subscriber, through amy's own
    receive path and back out of the ring. That is the whole feature and
    nothing outside this test would notice it breaking.
  * ^Q closing the window rather than quitting the app, and quitting the
    app once the window is shut.

Prints OK or FAIL and exits non-zero on failure.
"""
import os
import sys

import surfer

# A test that writes app data must not write the USER'S app data. Nothing
# here calls fs.setup(), so the cwd is wherever make left it — put it
# somewhere disposable inside the repo instead, worked out from this
# file's own path so it does not matter where it was run from.
_repo = sys.argv[0].rsplit("/", 2)[0]
_work = _repo + "/build/mcdata"
for _part in (_repo + "/build", _work):
    try:
        os.mkdir(_part)
    except OSError:
        pass
os.chdir(_work)

import appdata          # noqa: E402
import midi             # noqa: E402
import synth            # noqa: E402  — starts AMY, which the echo needs
import ui               # noqa: E402

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-56s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


# ---------------------------------------------------------------- appdata
for _name in appdata.apps():
    appdata.forget(_name)

check("a missing file loads as the default",
      appdata.load("nobody", {"x": 1}) == {"x": 1})

data = {"v": 1, "rows": [{"cc": 7, "chan": 3}], "on": True, "name": "hi"}
check("save reports success", appdata.save("probe", data) is True)
check("...and comes back equal", appdata.load("probe") == data)
check("...listed by apps()", "probe" in appdata.apps())


class _Thing:
    pass


check("a value repr cannot round-trip is refused",
      appdata.save("probe2", {"o": _Thing()}) is False)
check("...and no file is left behind", appdata.load("probe2") is None)

f = open(appdata.path("broken"), "w")
f.write("{this is not python")
f.close()
check("a broken file loads as the default",
      appdata.load("broken", "fallback") == "fallback")

check("forget removes it", appdata.forget("probe") is True)
check("...and says so when there was nothing",
      appdata.forget("probe") is False)

# ------------------------------------------------- keyed by app, not name
surfer.init(ui.W, ui.H)
repl = ui.UIScreen("repl")
repl.present()

a = ui.UIScreen("demo")
b = ui.UIScreen("demo")
check("a second instance gets its own bar name",
      a.name == "demo" and b.name == "demo 2", "%s / %s" % (a.name, b.name))
check("...but both are the same app", a.app == "demo" and b.app == "demo")
a.save_data({"k": 9})
check("...so they share one set of settings", b.load_data() == {"k": 9})
a.quit()
b.quit()
appdata.forget("demo")

# ------------------------------------------------------------ the app
appdata.forget("midicontrol")
import midicontrol            # noqa: E402,F401  — presents on import

scr = ui.current()
view = scr.view
ctl = view["controls"]
edit = view["edit"]

N = midicontrol.N
check("20 controls: ten faders and ten knobs",
      len(ctl) == 2 * N
      and len([c for c in ctl if c["kind"] == "slider"]) == N
      and len([c for c in ctl if c["kind"] == "knob"]) == N,
      str(len(ctl)))
check("every one on its own controller number",
      len(set(c["cfg"]["cc"] for c in ctl)) == 2 * N)
check("...faders 1..10, knobs 11..20",
      [c["cfg"]["cc"] for c in ctl if c["kind"] == "slider"]
      == list(range(1, N + 1))
      and [c["cfg"]["cc"] for c in ctl if c["kind"] == "knob"]
      == list(range(N + 1, 2 * N + 1)))
check("...and none of them named", all(c["cfg"]["label"] == "" for c in ctl))


def tap(x, y):
    surfer._touch(x, y, 0)
    surfer.tick()
    surfer._touch(x, y, 2)
    surfer.tick()


def lcd_box(i, kind):
    x = midicontrol.MARGIN + i * midicontrol.PITCH \
        + (midicontrol.PITCH - midicontrol.LCD_W) // 2
    y = (midicontrol.Y_SLIDER_LCD if kind == "slider"
         else midicontrol.Y_KNOB_LCD)
    return x, y


# The readout's TEXT, not the gap between its two lines: a handler on the
# background rect would leave this pixel dead.
x, y = lcd_box(4, "knob")
tap(x + 10, y + 12)
check("a tap on the readout's type opens that control's window",
      edit["open"] and edit["c"]["kind"] == "knob" and edit["c"]["i"] == 4,
      repr(edit["open"]))

target = edit["c"]
was_cc, was_color = target["cfg"]["cc"], target["cfg"]["color"]

# a tap anywhere else puts it away, and changes nothing
tap(10, 300)
check("a tap outside closes it", not edit["open"])
check("...changing nothing", target["cfg"]["cc"] == was_cc)

# reopen, move both fields, cancel
tap(x + 10, y + 12)
PX, PY = midicontrol.PX, midicontrol.PY
tap(PX + 116, PY + 180)                  # cc +
tap(PX + 116, PY + 268)                  # channel +
tap(PX + 355, PY + 414)                  # cancel
check("cancel leaves the config alone",
      not edit["open"] and target["cfg"]["cc"] == was_cc
      and target["cfg"]["chan"] == 1)

# ...and again, with save
tap(x + 10, y + 12)
for _ in range(3):
    tap(PX + 116, PY + 180)              # cc + three times
tap(PX + 116, PY + 268)                  # channel +
tap(PX + 400, PY + 165)                  # a colour, off the picker's square
saved_color = edit["color"]
tap(PX + 485, PY + 414)                  # save
check("save writes the config",
      target["cfg"]["cc"] == was_cc + 3 and target["cfg"]["chan"] == 2,
      "cc %d chan %d" % (target["cfg"]["cc"], target["cfg"]["chan"]))
check("...and retints the widget", target["w"].color == target["cfg"]["color"])
check("...with the colour the picker reported",
      target["cfg"]["color"] == saved_color)
check("...a colour the picker actually moved to", saved_color != was_color)

on_disk = appdata.load("midicontrol")
check("...and reaches the file",
      on_disk["knobs"][4]["cc"] == was_cc + 3
      and on_disk["knobs"][4]["chan"] == 2)

# ------------------------------------------------------------ the wire
sent = []
_real_send = midi.send


def _spy(data):
    sent.append(bytes(data))
    return _real_send(data)


midi.send = _spy

fader = ctl[0]                      # slider 1: CC 1, channel 1
sx = midicontrol.MARGIN + (midicontrol.PITCH - midicontrol.SLIDER_W) // 2 \
    + midicontrol.SLIDER_W // 2
surfer._touch(sx, midicontrol.Y_SLIDER, 0)          # top: full
surfer.tick()
check("a fader move sends a CC", len(sent) == 1, str(sent))
check("...the right controller, channel and value",
      sent and sent[0] == bytes((0xB0, 1, 127)), repr(sent[-1:]))

surfer._touch(sx, midicontrol.Y_SLIDER + 1, 1)      # the same 7 bits
surfer.tick()
check("...and does not repeat a value it already sent", len(sent) == 1,
      str(len(sent)))

surfer._touch(sx, midicontrol.Y_SLIDER + midicontrol.SLIDER_H, 1)
surfer._touch(sx, midicontrol.Y_SLIDER + midicontrol.SLIDER_H, 2)
surfer.tick()
check("...and sends again when it really moves",
      len(sent) == 2 and sent[1] == bytes((0xB0, 1, 0)), repr(sent[-1:]))

# ------------------------------------------- ...and back in, on request
# The negative half is asserted on midi.inject and NOT on what arrives,
# and that is not laziness. amy's macOS backend sends to EVERY CoreMIDI
# destination and listens to EVERY source (macos_midi.m), so on a host
# with an IAC bus enabled anything this app puts on the wire comes
# straight back in — a real loop, nothing to do with the checkbox, and
# reason enough that "nothing arrived" cannot be a stable assertion. What
# is ours to check is whether the app CHOSE to inject.
injected = []
_real_inject = midi.inject


def _spy_inject(data):
    injected.append(bytes(data))
    return _real_inject(data)


midi.inject = _spy_inject

fader["last"] = -1
surfer._touch(sx, midicontrol.Y_SLIDER, 0)
surfer._touch(sx, midicontrol.Y_SLIDER, 2)
surfer.tick()
check("with 'send to apps' off, nothing is fed to midi in", not injected,
      str(injected))

heard = []
midi.add(lambda m: heard.append((m.kind, m.chan, m.a, m.b)))
midi.poll()                          # drop anything the host looped back
del heard[:]

tap(674, 28)                         # the "to Tulip apps" checkbox
fader["last"] = -1
# ...and mind the last pixel: the widget clips its group to exactly the
# size it was asked for, so a DOWN at Y_SLIDER + SLIDER_H is one past the
# bottom edge and hits nothing. The MOVE above got away with it only
# because a slider CAPTURES the pointer and a captured move ignores where
# it is.
bottom = midicontrol.Y_SLIDER + midicontrol.SLIDER_H - 2
surfer._touch(sx, bottom, 0)
surfer._touch(sx, bottom, 2)
surfer.tick()
check("with it on, the same CC is fed in",
      injected == [bytes((0xB0, 1, 0))], str(injected))
midi.poll()
check("...and reaches a midi.add subscriber, as if a controller sent it",
      (midi.CC, 1, 1, 0) in heard, str(heard))

check("...and the setting is on disk",
      appdata.load("midicontrol")["to_apps"] is True)

# ---- and the OTHER exit, which is on by default and can be turned off.
# Two destinations, two checkboxes: turning the wire off must not stop
# the apps hearing it, or they were never independent.
del sent[:]
del injected[:]
fader["last"] = -1
tap(484, 28)                         # "to MIDI out" -> off
surfer._touch(sx, midicontrol.Y_SLIDER, 0)
surfer._touch(sx, midicontrol.Y_SLIDER, 2)
surfer.tick()
check("with 'to MIDI out' off, nothing reaches the wire", not sent, str(sent))
check("...but the apps still hear it", len(injected) == 1, str(injected))
check("...and that is on disk too",
      appdata.load("midicontrol")["to_midi"] is False)
tap(484, 28)                         # back on, for whatever comes next

# ------------------------------------------------------------ the name
# A textinput has no keyboard of its own: it is the app that must hand it
# what surfer.keys() reports, and only while its window is up. Typed
# through ui.tick(), which is the path a real keystroke takes.
def typed(s):
    for ch in s:
        surfer._key(surfer.KEY_TEXT, ch, False)
    ui.tick()


tap(x + 10, y + 12)
typed("cutoff")
tap(PX + 485, PY + 414)                  # save
check("a typed name reaches the config", target["cfg"]["label"] == "cutoff",
      repr(target["cfg"]["label"]))
check("...and the readout shows it",
      target["lcd"]["l2"].w > 0)
check("...and the file has it",
      appdata.load("midicontrol")["knobs"][4]["label"] == "cutoff")

# 15 characters is a WIDTH, so the 16th is dropped rather than refused —
# a field that stops accepting keys reads as a broken keyboard.
tap(x + 10, y + 12)
typed("!" * 30)
tap(PX + 485, PY + 414)
check("a name is capped at %d characters" % midicontrol.NAME_MAX,
      len(target["cfg"]["label"]) == midicontrol.NAME_MAX,
      repr(target["cfg"]["label"]))

# cancel puts the old name back, like every other field in this window
tap(x + 10, y + 12)
typed("xyz")
tap(PX + 355, PY + 414)                  # cancel
check("cancel leaves the name alone",
      len(target["cfg"]["label"]) == midicontrol.NAME_MAX)

# ------------------------------------------------------------- the key
tap(x + 10, y + 12)
check("the window is up", edit["open"])
surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
ui.tick()
check("^Q closes the window", not edit["open"])
check("...and does not quit the app", ui.current() is scr)

surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
ui.tick()
check("^Q with no window quits the app", ui.current() is not scr)

# leave nothing behind
appdata.forget("midicontrol")
appdata.forget("broken")

print()
if fails:
    print("FAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("MIDICONTROL OK")
