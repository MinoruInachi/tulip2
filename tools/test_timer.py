"""Headless test of the SCREEN timers — `make test-timer`.

task.py already has timers; these exist because an app wants two
properties task.py deliberately has not got, and both are exactly what a
screenshot cannot show:

  * APP TIME. A backgrounded app's timers freeze the way its frame()
    does — so the test arms a timer, switches away, lets plenty of wall
    time pass, and asserts NOTHING fired and nothing was even counted
    down. This is the property the whole design hangs on; everything
    else is bookkeeping.
  * DEATH WITH THE SCREEN. A timer armed and then quit must never fire,
    and its handle must say so — task.soon() into a quit app is a
    callback into freed nodes, and this is the API that cannot do that.

Everything is driven through ui.tick() — the real dispatch path — with
`ui._frame_dt` stubbed to a fixed step, because MicroPython's C `time`
module is immutable and a test on real sleeps is a test that flakes on a
loaded build box. The stub is the documented seam, not a back door.

Also covered, because each is a decision rather than an accident: a
repeat re-anchors instead of replaying a backlog after a stall (due()'s
rule); a callback returning False stops its own `every`, frame()'s
contract; cooldown() answering False while hot and True again after; a
callback scheduling a follow-up landing on the LIVE list rather than the
one being walked; a callback that quits the screen stopping the rest of
that frame's due list; and an exception PROPAGATING out of tick() rather
than being swallowed — the host's crash handler is supposed to see it,
blame the app and record it, and a timer API that ate the traceback
would break `fix`.
"""
import sys

import surfer

import ui

surfer.init(ui.W, ui.H)

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


# The seam: one tick is 16 ms of app time, deterministically.
STEP = 16
ui._frame_dt = lambda: STEP


def ticks(n):
    for _ in range(n):
        ui.tick()


repl = ui.UIScreen("repl")
repl.present()                     # app #0, the floor
app = ui.UIScreen("timerapp")
app.present()
ticks(1)                           # settle the anchor


# ------------------------------------------------------------- after()
fired = []
t = app.after(50, lambda: fired.append("a"))
ticks(2)                           # 32 ms
check("after(50) has not fired at 32ms", not fired, str(fired))
check("...and the handle reads active", t.active)
ticks(2)                           # 64 ms
check("...fires once past 50ms", fired == ["a"], str(fired))
check("...and the handle reads spent", not t.active)
ticks(4)
check("...exactly once", fired == ["a"], str(fired))

fired = []
app.after(10, lambda x, y: fired.append(x + y), 2, 3)
ticks(2)
check("args pass through", fired == [5], str(fired))

fired = []
t = app.after(50, lambda: fired.append("no"))
t.cancel()
t.cancel()                         # idempotent
ticks(8)
check("a cancelled after() never fires", not fired, str(fired))

fired = []
app.soon(lambda: fired.append("s"))
check("soon() has not fired before the tick", not fired)
ticks(1)
check("...and fires on it, once", fired == ["s"], str(fired))
ticks(3)
check("...exactly once", fired == ["s"], str(fired))


# ------------------------------------------------------------- every()
beats = []
t = app.every(48, lambda: beats.append(len(beats)))
ticks(12)                          # 192 ms -> 4 firings
check("every(48) beats on the cadence", len(beats) == 4, str(len(beats)))
t.cancel()
ticks(6)
check("...and cancel() stops it", len(beats) == 4, str(len(beats)))

beats = []
app.every(32, lambda: beats.append(1) or len(beats) < 3)
ticks(20)
check("a repeat returning False stops itself", len(beats) == 3,
      str(len(beats)))

# a stall: one giant frame must fire a repeat ONCE, not replay the burst
beats = []
t = app.every(48, lambda: beats.append(1))
ui._frame_dt = lambda: 480         # ten periods in one frame
ticks(1)
ui._frame_dt = lambda: STEP
check("a stalled frame fires a repeat once, not ten times",
      len(beats) == 1, str(len(beats)))
ticks(3)                           # 48 ms: re-anchored, beats again
check("...and it re-anchored on the cadence", len(beats) == 2,
      str(len(beats)))
t.cancel()


# ---------------------------------------------------------- suspension
# THE property: timers freeze with the app. Arm, background, wait long
# past due, come back — it fires only once ITS OWN time has passed.
fired = []
t = app.after(50, lambda: fired.append("bg"))
ticks(1)                           # 16 ms of its 50 spent
left_before = t.left
repl.present()                     # timerapp is now backgrounded
ticks(20)                          # 320 ms of wall time elapse
check("a backgrounded app's timer does not fire", not fired, str(fired))
check("...and did not even count down", t.left == left_before,
      "%d -> %d" % (left_before, t.left))
app.present()
ticks(1)                           # present() drained keys; settle
ticks(3)                           # ...and 48 more ms of app time
check("...and fires once its own time has passed after return",
      fired == ["bg"], str(fired))


# ------------------------------------------------------------ cooldown
check("cooldown arms on first ask", app.cooldown("hit", 100))
check("...and refuses while hot", not app.cooldown("hit", 100))
ticks(4)                           # 64 ms
check("...still hot at 64ms", not app.cooldown("hit", 100))
ticks(3)                           # 112 ms
check("...and re-arms once expired", app.cooldown("hit", 100))
check("...which makes it hot again", not app.cooldown("hit", 100))
check("a different name is a different lockout", app.cooldown("other", 100))


# ------------------------------------- callbacks that mutate the lists
# a follow-up scheduled from a callback lands on the live list: the
# X-mark chain, and MicroPython's silent skip-under-mutation trap
order = []
app.soon(lambda: (order.append(1), app.soon(lambda: order.append(2)))[0])
ticks(1)
check("a callback scheduling a follow-up does not fire it same-tick",
      order == [1], str(order))
ticks(1)
check("...it fires next tick", order == [1, 2], str(order))

# a timer callback may destroy nodes — it runs outside surfer's dispatch
r = app.add(surfer.rect(10, 10, 20, 20, 0xFFFF))
app.after(10, lambda: r.destroy())
ticks(2)
check("a callback destroying a node it owns does not throw", True)


# --------------------------------------------------- death with the app
victim = ui.UIScreen("victim")
victim.present()
fired = []
t = victim.after(20, lambda: fired.append("dead"))
victim.cooldown("gone", 1000)      # a cooldown dies with it too
victim.quit()
ticks(8)
check("a quit app's timer never fires", not fired, str(fired))
check("...and its handle reads inactive", not t.active)

# quitting from INSIDE a timer callback: the rest of that frame's due
# list must not fire into the destroyed group
victim = ui.UIScreen("victim2")
victim.present()
fired = []
victim.after(10, lambda: victim.quit())
victim.after(10, lambda: fired.append("late"))
ticks(2)
check("quit from a callback stops the rest of the due list",
      not fired, str(fired))
check("...and the screen is really gone", "victim2" not in ui.running)
app.present()
ticks(1)


# ------------------------------------------------- exceptions propagate
# NOT caught here — the host's _frame handler is supposed to see it,
# blame the app and record the crash. Swallowing it would break `fix`.
app.after(10, lambda: 1 // 0)
raised = False
try:
    ticks(2)
except ZeroDivisionError:
    raised = True
check("a callback's exception propagates out of tick()", raised)
ticks(4)
check("...and the machine still ticks afterwards", True)


# ---------------------------------------------------------------- done
if fails:
    sys.stdout.write("FAIL: %d\n" % len(fails))
    sys.exit(1)
sys.stdout.write("OK\n")
