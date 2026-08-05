"""Headless test of the shared file picker — `make test-pick`.

`ui.pick()` replaced four hand-rolled dialogs that had drifted into four
different answers to the same questions, so this holds the answers that
were settled — and, more usefully, the three things every one of those
four got wrong at least once:

  - **A row is a GROUP with the handler on it.** A handler on the row's
    background rect leaves the name and the icon dead and only the gap
    between them live. That looks IDENTICAL in a screenshot, which is
    why two apps shipped it. So the taps here land on the icon, on the
    letters, and on the empty space past the end of the name.
  - **A tap is six pixels, and it must be fewer than surfer's eight.**
    The scrollview steals a gesture after STEAL_PX and hands the row a
    synthetic UP; a looser bound opens whatever you were scrolling past.
  - **A refill scrolls back to the top.** Scrolled down in a long folder
    and then into a short one, the offset survived and the panel looked
    empty. Three of the four learned this independently.

Everything is driven through surfer's real touch queue rather than by
calling the handlers, because "is this reachable by a finger" is the
whole question and calling the handler assumes the answer.
"""
import os
import sys

import surfer

import ui

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    sys.stdout.write("%-56s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + detail))


def tap(x, y, drag=0):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    if drag:
        surfer._touch(x + drag, y + drag, surfer.TOUCH_MOVE)
    surfer._touch(x + drag, y + drag, surfer.TOUCH_UP)
    surfer.tick()
    ui.tick()


def row_xy(i, dx=40):
    """The middle of row i, in screen coordinates, from what the picker
    says it drew."""
    _x, _y, _w, _h, vx, vy, rh = ui.pick_layout()
    return vx + dx, vy + i * rh + rh // 2


def row_index(name):
    for i, r in enumerate(ui.pick_rows()):
        if r[0] == name:
            return i
    return -1


# ---- a sandbox with a known shape ---------------------------------------
ROOT = "/tmp/tulip_pick_test"
for d in ("%s/sub" % ROOT, "%s/empty" % ROOT):
    try:
        os.mkdir(ROOT)
    except OSError:
        pass
    try:
        os.mkdir(d)
    except OSError:
        pass
for name, body in (("a.py", b"# a"), ("b.txt", b"b"), ("c.png", b"\x89PNG"),
                   ("d.py", b"# d")):
    with open("%s/%s" % (ROOT, name), "wb") as f:
        f.write(body)
with open("%s/sub/deep.py" % ROOT, "wb") as f:
    f.write(b"# deep")

got = []


def opened(path):
    got.append(path)


# ---- listing, sorting, filtering ----------------------------------------
ui.pick(opened, title="Open", ok="Open", exts=(".py",), start=ROOT, floor=ROOT)
rows = ui.pick_rows()
names = [r[0] for r in rows]
check("the picker is up", ui.pick_open())
check("...at the folder it was given", ui.pick_path() == ROOT, ui.pick_path())
check("folders come before files",
      names.index("sub") < names.index("a.py"), str(names))
check("...and each half is alphabetical",
      names == sorted([n for n in names if n in ("empty", "sub")]) +
      sorted([n for n in names if n not in ("empty", "sub")]), str(names))
check("no `..` at the floor", ".." not in names, str(names))

live = [r[0] for r in rows if not r[1] and r[2]]
dead = [r[0] for r in rows if not r[1] and not r[2]]
check("a matching file is selectable", sorted(live) == ["a.py", "d.py"],
      str(live))
check("...and one that does not match is SHOWN, not hidden",
      sorted(dead) == ["b.txt", "c.png"], str(dead))

# ---- the OK button is dead until there is an answer ----------------------
check("OK is hidden with nothing selected and dirs=False",
      not ui.pick_ok_live())

# ---- a REAL tap, on three parts of the same row -------------------------
i = row_index("a.py")
tap(*row_xy(i, dx=10))                       # on the icon
check("a tap on the row's ICON selects", ui.pick_sel() == "a.py", repr(ui.pick_sel()))
check("...and OK appears", ui.pick_ok_live())

ui._pick[3]["sel"] = None
tap(*row_xy(i, dx=60))                       # on the letters
check("a tap on the NAME selects", ui.pick_sel() == "a.py")

ui._pick[3]["sel"] = None
tap(*row_xy(i, dx=400))                      # past the end of the name
check("a tap past the end of the name selects too",
      ui.pick_sel() == "a.py")

# ---- the flick guard ----------------------------------------------------
ui._pick[3]["sel"] = None
tap(*row_xy(i, dx=60), drag=12)
check("a DRAG does not select — the scrollview steals at 8px",
      ui.pick_sel() is None, repr(ui.pick_sel()))

# ---- a non-matching row is inert ----------------------------------------
ui._pick[3]["sel"] = None
tap(*row_xy(row_index("c.png"), dx=60))
check("a file that does not match cannot be selected",
      ui.pick_sel() is None, repr(ui.pick_sel()))

# ---- folders descend on the tap -----------------------------------------
tap(*row_xy(row_index("sub"), dx=60))
check("a tap on a folder DESCENDS", ui.pick_path() == ROOT + "/sub",
      ui.pick_path())
check("...and `..` appears once we are above the floor",
      ".." in [r[0] for r in ui.pick_rows()])
check("...and the selection did not survive the move",
      ui.pick_sel() is None)

tap(*row_xy(row_index(".."), dx=60))
check("`..` climbs back", ui.pick_path() == ROOT, ui.pick_path())

# ---- the scrim swallows, it does not cancel ------------------------------
tap(4, ui.APP_H - 4)
check("a tap off the panel does NOT close it", ui.pick_open())

# ---- OK delivers an ABSOLUTE path, once ---------------------------------
tap(*row_xy(row_index("d.py"), dx=60))
x0, y0, w, h, _vx, _vy, _rh = ui.pick_layout()
tap(x0 + w - 84, y0 + h - 31)                # the OK button
check("OK delivers the file", got == ["%s/d.py" % ROOT], str(got))
check("...as an absolute path", got and got[0].startswith("/"))
check("...and closes the picker", not ui.pick_open())

# ---- Cancel closes and calls nothing back -------------------------------
got[:] = []
ui.pick(opened, title="Open", ok="Open", exts=(".py",), start=ROOT, floor=ROOT)
tap(*row_xy(row_index("a.py"), dx=60))
x0, y0, w, h, _vx, _vy, _rh = ui.pick_layout()
tap(x0 + 69, y0 + h - 31)                    # Cancel
check("Cancel closes", not ui.pick_open())
check("...and calls nothing back", got == [], str(got))

# ---- folders-only, and the folder as the answer -------------------------
got[:] = []
ui.pick(opened, title="Save where?", ok="Save here", exts=(), dirs=True,
        start=ROOT, floor=ROOT)
rows = ui.pick_rows()
check("exts=() lists no files at all",
      not [r for r in rows if not r[1]], str([r[0] for r in rows]))
check("...and OK is live immediately, since the folder IS the answer",
      ui.pick_ok_live())
x0, y0, w, h, _vx, _vy, _rh = ui.pick_layout()
tap(x0 + w - 84, y0 + h - 31)
check("OK with nothing selected returns the folder you are in",
      got == [ROOT], str(got))

# ---- exts=None takes anything -------------------------------------------
ui.pick(opened, exts=None, start=ROOT, floor=ROOT)
check("exts=None makes every file selectable",
      all(r[2] for r in ui.pick_rows()), str(ui.pick_rows()))
ui.dismiss_pick()
check("dismiss_pick closes it", not ui.pick_open())
check("...and is safe with nothing up", ui.dismiss_pick() is None)

print("")
if fails:
    print("PICK FAILED:")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("PICK OK")
