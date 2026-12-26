"""Headless test of the tracker: the keyboard, the transport, the budget.

Run by `make test-tracker`. Everything here was either wrong while
writing the app or is a rule the app would break silently:

  * `1` MEANS TWO THINGS and which one depends on the field the cursor
    is in — a note cut in the note column, the hex digit 1 in a velocity
    column. The first version tested for it before the field split, so
    typing a velocity of 0x1f wrote `===` over the note instead. That
    overloading is how every tracker keyboard works and it has no other
    guard, so it is checked in both directions.
  * THE SLOT BUDGET. AMY has 256 sequencer slots for the whole machine
    and this app takes 128, so a 4x64 grid can be filled past what will
    play. Dropping notes silently is the worst thing a sequencer can do,
    so a full pattern has to report the overflow and must not raise.
  * A MUSIC APP DOES NOT STOP WHEN YOU SWITCH AWAY FROM IT. That is the
    repo's rule and the reason playback lives in AMY's C sequencer at
    all, and it is one line away from being broken by a `deactivate`
    that mutes — which is exactly what a game's deactivate should do.
    So: play, background it, and check the block is still live.
  * `sequencer_run=0` IS THE MACHINE'S CLOCK. Stopping the transport
    here must mute this app's own Seq and nothing else, or the drum
    machine in the next window stops too. Every wire message is
    captured and the whole session is checked for one.
  * THE PICKER IS AUDITIONED AS YOU MOVE, so cancelling has to put the
    old patch back — otherwise looking through the list changes the
    instrument whether you chose anything or not.
  * SAVE/LOAD round-trips, since a tracker you cannot save is a toy.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

import synth
import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-52s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


def eq(what, got, want):
    check(what, got == want, "got %r, wanted %r" % (got, want))


# ---- capture the wire, the way test_synth does --------------------------
sent = []
_amy = synth._wire
if _amy is not None:
    _real = _amy.send_raw

    def _spy(m):
        for part in m.split("Z"):
            if part:
                sent.append(part + "Z")
        _real(m)
    _amy.send_raw = _spy


surfer.init(ui.W, ui.H)
host = ui.UIScreen("host")          # stand-in for the REPL: app #0
host.present()

import tracker                      # noqa: E402  -- builds on import

t = tracker
app = t.screen
scr = app.ui


def frame(n=1):
    for _ in range(n):
        app.frame()


def key(text, shift=False):
    surfer._key(surfer.KEY_TEXT, text, shift)
    frame()


def special(kind):
    surfer._key(kind, "", False)
    frame()


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    frame()


def cell(row, chan, pat=None):
    return t.pattern(pat)[row][chan]


# ---- 1. it came up, and the demo is in it -------------------------------
check("the app presented", ui.current() is scr, str(ui.current()))
check("a sequencer block was allocated", t.seq.count > 0, str(t.seq))
check("the demo has events", t.state["events"] > 40,
      str(t.state["events"]))
check("...and they fit the budget", t.state["over"] == 0,
      "over by %d" % t.state["over"])
eq("channel 4 is a drum kit", t.is_kit(t.chans[3].patch), True)
eq("a melodic channel is polyphonic", t.chans[0].melodic.polyphony, t.POLY)


# A kit column holds its OWN DrumSynth on an allocated number — the
# class that states the kit flags a bare patch= load would strip (a
# Synth's reconfigure sends synth_flags, and amy applies an event's
# flags AFTER the patch load: note 50 then plays as a pitched-down
# first drum instead of picking one). isinstance is the check that the
# column went through it.
for _i, _c in enumerate(t.chans):
    if t.is_kit(_c.patch):
        check("channel %d's kit is a DrumSynth" % (_i + 1),
              isinstance(_c.drums, synth.DrumSynth), str(_c.drums))
        check("...on an allocated number, not a MIDI channel",
              _c.number() >= synth.FIRST_SYNTH, str(_c.number()))
eq("the kit patch folded into the bank", t.chans[3].drums.patch,
   t.KIT_BASE)
check("a melodic channel is on its own synth",
      t.chans[0].number() != t.chans[3].number(),
      str(t.chans[0].number()))

# ---- 2. the layout adds up ----------------------------------------------
check("the pattern block fits the grid", t.X0 + t.BLOCK <= t.COLS,
      "%d + %d vs %d" % (t.X0, t.BLOCK, t.COLS))
check("enough rows to be worth looking at", t.VIS >= 8, str(t.VIS))
check("the buttons fit inside the block",
      all(x1 <= t.X0 + t.BLOCK for _x0, x1, _a in app.buttons),
      str(app.buttons))
check("the cell fits its column", t.CIN + t.CELLW <= t.CHW,
      "%d + %d vs %d" % (t.CIN, t.CELLW, t.CHW))

# ---- 3. typing notes ----------------------------------------------------
t.state["pat"] = 6                  # an empty one, away from the demo
t.state["row"], t.state["chan"], t.state["field"] = 0, 0, 0
t.state["oct"], t.state["step"] = 4, 1
t.state["vel"] = 0x60
key("z")
eq("z at octave 4 writes middle C", cell(0, 0), (60, 0x60))
eq("...and the cursor dropped by the step", t.state["row"], 1)
key("q")
eq("q is the octave above", cell(1, 0), (72, 0x60))
t.state["step"] = 0
t.state["row"] = 2
key("m")
eq("m is a B", cell(2, 0), (71, 0x60))

# ---- 4. the `1` overload, in both directions ----------------------------
t.state["row"], t.state["field"] = 3, 0
key("z")
key("1")
eq("1 in the NOTE field is a cut", cell(3, 0), (-1, 0))
t.state["row"] = 4
key("z")
t.state["field"] = 1
key("1")
t.state["field"] = 2
key("f")
eq("1 in a VELOCITY field is the digit", cell(4, 0), (60, 0x1f))
t.state["field"] = 1
key("f")
eq("...and velocity clamps at 127", cell(4, 0), (60, 127))
t.state["field"] = 0

# ---- 5. clearing --------------------------------------------------------
special(surfer.KEY_DELETE)
eq("delete clears the cell", cell(4, 0), None)

# ---- 6. the transport ---------------------------------------------------
t.state["pat"] = 0                  # back to the demo
t.need_rebuild()
frame()
before = len(sent)
key(" ")
check("space starts it", t.state["playing"], "")
check("...and the block is live", not t.seq.muted, "")
check("...and events went out",
      any("H" in m and "H0,0," not in m for m in sent[before:]),
      "%d messages" % (len(sent) - before))

# ---- 7. THE RULE: backgrounded, it keeps playing ------------------------
app.deactivate()
check("deactivate does NOT mute the pattern", not t.seq.muted,
      "a music app that stops when you look away is the bug this "
      "whole design exists to prevent")
app.activate()
frame()

# ---- 8. stopping is OURS, not the machine's -----------------------------
key(" ")
check("space stops it", not t.state["playing"], "")
check("...by muting our own block", t.seq.muted, "")
check("...and never with sequencer_run=0",
      not any("zY0" in m for m in sent),
      [m for m in sent if "zY0" in m])

# ---- 9. the instrument picker -------------------------------------------
t.state["chan"] = 2
was = t.chans[2].patch
special(surfer.KEY_ENTER)
eq("enter opens the picker", t.state["mode"], "pick")
special(surfer.KEY_DOWN)
special(surfer.KEY_DOWN)
check("moving auditions a different patch", t.chans[2].patch != was,
      "%r" % t.chans[2].patch)
key(ui.QUIT_KEY)
eq("cancel closes it", t.state["mode"], "pattern")
eq("...and puts the patch back", t.chans[2].patch, was)

special(surfer.KEY_ENTER)
opened_on = t.state["pick"]["bank"]
eq("it opens on the bank the patch is in", opened_on, 1)   # 141 is DX7
key("\t")
eq("tab moves to the next bank", t.state["pick"]["bank"], 2)
key("\t")
eq("...and wraps", t.state["pick"]["bank"], 0)
key("\t")
special(surfer.KEY_DOWN)
picked = t.state["pick"]["sel"]
special(surfer.KEY_ENTER)
eq("enter sets it", t.chans[2].patch, picked)
check("...from the DX7 bank", 128 <= picked < 256, str(picked))

# ...and round the houses: a melodic channel sent through the Drums bank
# and back must come out on its own synth again, with its voices.
t.state["chan"] = 1
mel_was = t.chans[1].patch
mel_num = t.chans[1].melodic.number
special(surfer.KEY_ENTER)
t.picker_set_bank(2)
frame()
check("a kit sends that channel to its own DrumSynth",
      t.chans[1].number() == t.chans[1].drums.number
      and t.chans[1].number() >= synth.FIRST_SYNTH,
      str(t.chans[1].number()))
check("...and two kit columns do NOT share a synth",
      t.chans[1].number() != t.chans[3].number(),
      "both on %d" % t.chans[1].number())
t.picker_set_bank(0)
frame()
special(surfer.KEY_ENTER)
eq("...and coming back gives its own synth back",
   t.chans[1].number(), mel_num)
t.chans[1].set_patch(mel_was)

# ---- 10. muting ---------------------------------------------------------
t.state["chan"] = 0
evs = t.state["events"]
key("\x0b")                          # ^K
frame()
check("^K mutes the channel", t.chans[0].muted, "")
check("...and its events leave the sequencer", t.state["events"] < evs,
      "%d -> %d" % (evs, t.state["events"]))
key("\x0b")
frame()
eq("...and come back", t.state["events"], evs)

# ---- 11. touch ----------------------------------------------------------
t.state["row"], t.state["chan"], t.state["field"] = 0, 0, 0
t.state["top"] = 0
want_row = min(5, t.VIS - 1)
tap(t.GX + (t.cell_x(2) + t.FIELD_X[1]) * t.CW + t.CW // 2,
    t.GY + (t.R_FIRST + want_row) * t.CH + t.CH // 2)
eq("a tap lands on that row", t.state["row"], want_row)
eq("...that channel", t.state["chan"], 2)
eq("...and that field", t.state["field"], 1)

x0, _x1, _a = app.buttons[0]
tap(t.GX + (x0 + 1) * t.CW, t.GY + t.R_BTN * t.CH + t.CH // 2)
check("the play button plays", t.state["playing"], "")
x0, _x1, _a = app.buttons[1]
tap(t.GX + (x0 + 1) * t.CW, t.GY + t.R_BTN * t.CH + t.CH // 2)
check("the stop button stops", not t.state["playing"], "")

# following the song: the view holds still inside a page and turns one
# when the playhead leaves it, with the playhead always in the window
t.state["dirty"] = False
t.state["top"] = 0
moved = []
for r in range(t.ROWS):
    was = t.state["top"]
    t.follow(r)
    if t.state["top"] != was:
        moved.append(r)
    if not t.state["top"] <= r < t.state["top"] + t.VIS:
        check("the playhead stays on the screen", False, "row %d" % r)
check("following turns pages rather than scrolling",
      len(moved) <= t.ROWS // t.VIS + 1, str(moved))
t.follow(0)
eq("...and goes back to the top with the loop", t.state["top"], 0)

# all notes off: it has to be drawn, and a tap has to reach every channel
hits = [b for b in app.buttons if b[2] == "panic"]
check("the all notes off button is on the row", len(hits) == 1,
      str(app.buttons))
if hits:
    let_go = []
    was = [ch.all_off for ch in t.chans]
    for i, ch in enumerate(t.chans):
        ch.all_off = lambda i=i, f=was[i]: (let_go.append(i), f())
    t.transport(True)
    del let_go[:]
    tap(t.GX + (hits[0][0] + 1) * t.CW, t.GY + t.R_BTN * t.CH + t.CH // 2)
    eq("...and a tap lets go of every channel", let_go,
       list(range(t.CHANNELS)))
    check("...without stopping the song", t.state["playing"], "")
    t.transport(False)
    for ch, f in zip(t.chans, was):
        ch.all_off = f

# ---- 12. the budget, filled past its end --------------------------------
t.state["pat"] = 7
full = t.pattern(7)
for r in range(t.ROWS):
    for c in range(t.CHANNELS):
        full[r][c] = (48 + (r % 12), 0x40)
t.rebuild()
eq("a full grid writes exactly the budget", t.state["events"], t.seq.count)
eq("...and reports the rest", t.state["over"],
   t.ROWS * t.CHANNELS - t.seq.count)
check("...rather than raising", True, "")

# ---- 13. save and load --------------------------------------------------
t.state["pat"] = 6
path = "test_tracker_song.trk"
t.save_song(path)
keep = [[cell(r, c, 6) for c in range(t.CHANNELS)] for r in range(t.ROWS)]
kept_patch = t.chans[2].patch
t.state["patterns"][6] = None
t.chans[2].set_patch(0)
t.load_song(path)
back = [[cell(r, c, 6) for c in range(t.CHANNELS)] for r in range(t.ROWS)]
eq("a song round-trips", back, keep)
eq("...with its patches", t.chans[2].patch, kept_patch)
try:
    import os
    os.remove(path)
except OSError:
    pass

t.load_song("no_such_song.trk")
check("a missing file is a message, not a traceback",
      t.state["msg"].find("could not read") >= 0, t.state["msg"])

# ---- 14. quitting is silence and the numbers back -----------------------
held = len(synth.owned("tracker"))
check("it holds AMY numbers while running", held > 0, str(held))
scr.quit()
eq("quit gives them all back", len(synth.owned("tracker")), 0)
check("...and never stopped the machine's clock",
      not any("zY0" in m for m in sent), "")

print()
if fails:
    print("TRACKER FAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("TRACKER OK")
