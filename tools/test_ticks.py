"""Headless test of synth.Ticks — the musical-clock callback.

Run by `make test-ticks`. What is checked here is what an app leaning on
this cannot check for itself:

  * THE WINDOW IS IN THE FUTURE. The whole discipline is that a handler
    SCHEDULES rather than sounds, and that only works if every tick it
    is handed has not happened yet. A window that starts at or behind
    the playhead is a handler writing events into the past, which amy
    fires immediately — a stutter, not a note.
  * IT IS CONTIGUOUS AND COVERED ONCE. A gap is a dropped beat and an
    overlap is a doubled one, and both are invisible in anything but a
    tick-by-tick ledger: the test accumulates every window and asserts
    the union is exactly one unbroken run.
  * A STALL RE-ANCHORS. `sequencer_check_and_fill` drains every elapsed
    tick in one call, so a frame that took a second hands over a second
    of ticks. Covering them is right for a small gap and wrong for a
    big one — catching up on four bars of missed drums by playing them
    all at once is worse than not playing them.
  * MUTE STOPS IT AND UNMUTE OWES NOTHING. A paused app must not be
    handed the span it was paused for.
  * A HANDLER THAT RAISES IS DROPPED, once, with its traceback — it
    runs in the host tick, so throwing sixty times a second buries the
    console and takes the frame. The OTHER handlers must survive it.
  * IT IS POLLED FROM THE HOST TICK AND NOT FROM ui.tick(). That is the
    entire reason the facility exists rather than being four lines in
    an app's frame(), and no scenario test can see it — a handler fires
    either way when a test drives it by hand. So the SOURCE is read,
    the way test-edit checks pye's `yield from`.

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
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


def eq(what, got, want):
    check(what, got == want, "got %r, wanted %r" % (got, want))


# The C sequencer's tick advances as AUDIO IS RENDERED, so a loop of
# frames barely moves it. Stub it with a counter — ui._frame_dt's idiom,
# and the only way to drive a hundred bars past a handler in a test.
clock = [500]
synth.seq_tick = lambda: clock[0]

surfer.init(ui.W, ui.H)

AHEAD = 48
snd = synth.Group("ticktest")
seen = []               # every (t0, t1) the handler was handed
heads = []              # ...and where the playhead was at the time


def record(t0, t1):
    seen.append((t0, t1))
    heads.append(clock[0])


h = snd.Ticks(record, ahead=AHEAD)
check("it registered", h.live and h.kind == "ticks", repr(h))
eq("it is owned by the group", h.tag, snd.name)


def tick(n=1, dt=1):
    for _ in range(n):
        clock[0] += dt
        synth.tick_poll()


# ---- 1. the window is ahead of the playhead, always --------------------
tick(200)
check("it fired", len(seen) > 0, str(len(seen)))
check("every window starts in the FUTURE",
      all(t0 > 500 for t0, _ in seen), str(seen[:3]))
check("...and every window is non-empty",
      all(t1 > t0 for t0, t1 in seen), str(seen[:3]))
eq("the first window opens `ahead` in front", seen[0][1], 501 + AHEAD)

# The window START is only a full `ahead` in front in the steady state --
# the FIRST one bridges from the anchor up to the lookahead, so it is
# shorter by construction. What must hold for every one of them is that
# the whole window is still in front of the playhead that asked for it.
check("no window ever opens at or behind the playhead",
      all(t0 > c for (t0, _), c in zip(seen, heads)),
      str([(w, c) for w, c in zip(seen, heads) if w[0] <= c][:3]))
# The HORIZON is the invariant, not the window start: the window always
# ends exactly `ahead` in front, and begins wherever the last one stopped.
check("the horizon is always exactly `ahead` in front",
      all(t1 == c + AHEAD for (_, t1), c in zip(seen, heads)),
      str([(w, c) for w, c in zip(seen, heads) if w[1] != c + AHEAD][:3]))


# ---- 2. contiguous, and covered exactly once ---------------------------
def union_is_one_run(ws):
    ws = sorted(ws)
    lo, hi = ws[0]
    for t0, t1 in ws[1:]:
        if t0 != hi:
            return False, "gap/overlap at %d vs %d" % (t0, hi)
        hi = t1
    return True, "%d..%d" % (lo, hi)


ok, detail = union_is_one_run(seen)
check("the windows tile the timeline exactly once", ok, detail)


# ---- 3. a slow frame is covered; a STALL loses what went by ------------
# A gap the lookahead still reaches over is handed to the handler whole,
# in ONE call -- that is the difference between this and a per-tick
# callback, and it is what lets a handler schedule a span.
seen[:] = []
clock[0] += AHEAD // 2
synth.tick_poll()
eq("a slow frame produced one call", len(seen), 1)
eq("...covering every tick of it in one window",
   seen[0][1] - seen[0][0], AHEAD // 2)

# Past the lookahead the window has fallen behind the playhead, and those
# ticks are gone: they cannot be scheduled, only skipped.
seen[:] = []
before = clock[0]
clock[0] += AHEAD * 100          # a very long frame
synth.tick_poll()
eq("a stall produced one call", len(seen), 1)
check("...opening in the FUTURE, not where it left off",
      seen[0][0] > clock[0], "%r vs playhead %d" % (seen[0], clock[0]))
check("...so the slept-through span was dropped, not replayed",
      seen[0][0] > before + AHEAD, "%r vs %d" % (seen[0], before))
eq("...and it still ends on the horizon", seen[0][1], clock[0] + AHEAD)


# ---- 4. mute / unmute ---------------------------------------------------
seen[:] = []
h.mute()
tick(100)
eq("a muted handler is not called", len(seen), 0)
h.unmute()
tick(1)
check("unmute owes nothing for the pause",
      seen[0][1] - seen[0][0] <= AHEAD + 1,
      "covered %d ticks" % (seen[0][1] - seen[0][0]))


# ---- 5. the transport stopping stops it, with no check of its own -------
seen[:] = []
tick(50, dt=0)              # seq_tick() does not advance while stopped
eq("a stopped clock fires nothing", len(seen), 0)


# ---- 6. a raising handler is dropped, and takes nobody with it ---------
survivor = []
bad = snd.Ticks(lambda t0, t1: 1 // 0, ahead=AHEAD)
good = snd.Ticks(lambda t0, t1: survivor.append((t0, t1)), ahead=AHEAD)
tick(60)
eq("the raising handler was released", bad.live, False)
check("...and the other one carried on", len(survivor) > 0, str(len(survivor)))
check("...as did the first", len(seen) > 0, str(len(seen)))
tick(10)
n = len(survivor)
tick(10)
check("the dropped one is not retried", bad.live is False and len(survivor) > n,
      "still %r" % bad.live)
good.release()


# ---- 6b. a live handler HOLDS THE SHARED BAR --------------------------
# An app driven by Ticks schedules one-shots, and `oneshot` records
# nothing -- so an events-only "is anything playing" test cannot see it,
# and `downbeat()` re-anchors under a generative app that is very much
# playing. Start a pattern app over the top and it takes a fresh bar
# while the generative one keeps the old: off each other's grid for good.
# It looked right exactly half the time, which is what hid it.
held = snd.Ticks(lambda t0, t1: None, ahead=AHEAD)
h.mute()                       # leave `held` the only thing holding it
anchor = synth.downbeat()
tick(30)
eq("a live handler holds the downbeat", synth.downbeat(), anchor)
check("...even with no events anywhere",
      not any(a.kind == "seq" and a._events for a in synth.owned()),
      "something else was holding it")
held.mute()
tick(30)
check("...and a muted one lets the bar restart",
      synth.downbeat() != anchor, "still %d" % anchor)
held.release()
h.unmute()


# ---- 7. release, and the group takes it with it ------------------------
seen[:] = []
snd.release()
tick(60)
eq("a released group's handler is silent", len(seen), 0)
eq("...and it is out of the registry",
   [a for a in synth.owned() if a.kind == "ticks"], [])


# ---- 8. it is polled from the HOST tick, not from an app's frame -------
def source(name):
    """The module's own file, found on sys.path — the test runs from
    surfer's directory, so a relative path finds nothing."""
    import os
    for p in sys.path:
        try:
            os.stat(p + "/" + name)
        except OSError:
            continue
        return open(p + "/" + name).read()
    return ""


src = source("tulip.py")
check("tulip's host tick polls it", "synth.tick_poll()" in src,
      "not in python/tulip.py")
uisrc = source("ui.py")
check("...and ui.tick() does NOT", "tick_poll" not in uisrc,
      "found in python/ui.py — it would die with the app on screen")
# it has to run before the app's frame, so an app sees this frame's window
# ...inside _tick, and BEFORE the app frames, so an app sees this frame's
# window. Indices are taken from _tick's own body: "ui.tick()" appears in
# a comment long before the call, and a naive find lands on that.
def call_line(text, call):
    """The line that IS the call, not a comment mentioning it -- "Before
    ui.tick(), so an app's frame..." sits above the poll and a plain
    find lands on it."""
    for n, line in enumerate(text.split("\n")):
        if line.strip().startswith(call):
            return n
    return -1


body = src[src.index("def _tick()"):]
_poll, _frames = call_line(body, "synth.tick_poll()"), call_line(body, "ui.tick()")
check("...before ui.tick()", 0 <= _poll < _frames,
      "poll at %d, frames at %d" % (_poll, _frames))

print("")
print("FAIL: " + "; ".join(fails) if fails else "OK")
sys.exit(1 if fails else 0)
