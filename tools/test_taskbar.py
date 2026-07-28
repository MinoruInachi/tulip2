"""Headless test of the task bar: layout, slots, and the close box.

Run by `make test-taskbar`. It uses bare UIScreens rather than real apps
— they cost nothing to open, they do not need AMY or their assets, and
the bar cannot tell the difference anyway.

Everything checked here was wrong at some point while writing it:

  * the seventh slot fitting. SLOT_W times SLOTS plus the control area
    came to more than the screen is wide, so the last app button drew
    over the clock. The width is derived from the space that is actually
    left now, and this is the check that keeps it derived.
  * nothing overlapping anything, at every count from no apps to more
    than there are slots.
  * the SUNKEN button being the app on screen, and only that one — the
    bevel is the bar's one way of saying where you are.
  * Apps and REPL having no close box and every app slot having one. The
    REPL is app #0, the thing there is nothing to quit to.
  * the close box quitting THAT app rather than whatever is on screen.
  * a build surviving an exhausted node pool. The bar is the last thing
    built and the first that should give way, because an exception out
    of present() is a machine you cannot switch away from.
  * a colour DRAG not allocating. This one killed the bar outright:
    set_color rebuilt the whole strip on every picker callback, and
    surfer's registry_add pins every node object Python creates in a
    permanent GC root that destroy() never unpins, so each rebuild leaked
    ~4.4 KB — `memory allocation failed` within a few seconds of a drag.
    set_color repaints the baked skins in place now.

Prints OK or FAIL and exits non-zero on failure.
"""
import gc
import sys

import surfer

import taskbar
import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-54s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


surfer.init(ui.W, ui.H)

# app #0 is the REPL, exactly as under tulip
repl = ui.UIScreen("repl")
repl.present()


def overlaps(bs):
    for i in range(len(bs)):
        for j in range(i + 1, len(bs)):
            _n, ax, ay, aw, ah, _s, _c = bs[i]
            _n, bx, by, bw, bh, _s, _c = bs[j]
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                return (bs[i][0], bs[j][0])
    return None


# ---- geometry, from no apps up to more than there are slots ---------------
made = []
for n in range(0, taskbar.SLOTS + 3):
    if n:
        s = ui.UIScreen("app%d" % n)
        s.present()
        made.append(s)
    bs = taskbar.layout()
    slots = min(n, taskbar.SLOTS)
    check("%d apps: Apps + REPL + %d slots" % (n, slots),
          len(bs) == slots + 2, "got %d" % len(bs))
    check("%d apps: nothing overlaps" % n, overlaps(bs) is None,
          str(overlaps(bs)))
    right = max(x + w for _nm, x, _y, w, _h, _s, _c in bs)
    limit = ui.W - taskbar.CTRL_W - taskbar.PAD
    check("%d apps: clear of the control area" % n, right <= limit,
          "rightmost %d, control area at %d" % (right, limit))
    inside = all(ui.APP_H <= y and y + h <= ui.H
                 for _nm, _x, y, _w, h, _s, _c in bs)
    check("%d apps: every button inside the bar" % n, inside)

check("more apps than slots: the extra ones are not on the bar",
      len(taskbar.layout()) == taskbar.SLOTS + 2 and
      len(ui.apps()) == taskbar.SLOTS + 3,
      "%d buttons, %d running" % (len(taskbar.layout()), len(ui.apps())))


# ---- the sunken button is the app on screen -------------------------------
for target in (repl, made[0], made[3]):
    target.present()
    down = [nm for nm, _x, _y, _w, _h, s, _c in taskbar.layout() if s]
    want = "REPL" if target is repl else target.name
    check("present(%s): exactly it is sunken" % want, down == [want],
          str(down))


# ---- close boxes ----------------------------------------------------------
repl.present()
closeable = [nm for nm, _x, _y, _w, _h, _s, c in taskbar.layout() if c]
plain = [nm for nm, _x, _y, _w, _h, _s, c in taskbar.layout() if not c]
check("Apps and REPL have no close box", sorted(plain) == ["Apps", "REPL"],
      str(plain))
check("every app slot has one", len(closeable) == taskbar.SLOTS,
      str(closeable))


# ---- the close box quits ITS app, not the current one ---------------------
repl.present()
victim = made[1]
name = victim.name
before = len(ui.apps())
victim.quit()                      # what the red x calls
check("quitting a backgrounded app drops it from the bar",
      name not in ui.running and len(ui.apps()) == before - 1 and
      name not in [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()])
check("...and the app on screen is untouched", ui.current() is repl)


# ---- an exhausted pool must not break switching ---------------------------
hog = []
try:
    while True:
        hog.append(surfer.rect(0, 0, 1, 1, 0))
except Exception:
    pass
ok, detail = True, ""
try:
    made[0].present()              # rebuilds the bar with no nodes to be had
except Exception as e:
    ok, detail = False, str(e)
check("a full node pool does not take down present()", ok, detail)
for r in hog:
    r.destroy()


# ---- a colour drag must not allocate -------------------------------------
# 200 events all on the LIGHT side of the luminance split, so the label
# colour never flips and nothing has any business building a node. The
# bound is slack because MicroPython's heap accounting is not exact; the
# bug this catches leaked ~4.4 KB an event, i.e. ~880 KB here.
repl.present()
taskbar.set_color(surfer.rgb(200, 200, 200))
gc.collect()
base = gc.mem_alloc()
for i in range(200):
    taskbar.set_color(surfer.rgb(180 + i % 60, 190, 200 - i % 40))
gc.collect()
grew = gc.mem_alloc() - base
check("200 colour-drag events allocate ~nothing", grew < 32 * 1024,
      "grew %d bytes" % grew)
check("...and did not re-bake the skins", len(taskbar._skins) <= 8,
      "%d skins" % len(taskbar._skins))

print("OK" if not fails else "FAIL: %d" % len(fails))
sys.exit(1 if fails else 0)
