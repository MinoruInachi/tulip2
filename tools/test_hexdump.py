"""Headless test of hexdump("x.bin") -- `make test-hexdump`.

The rows are checked against the system's own `hexdump -v -C` of the same
file (the Makefile writes x.txt), and a screen reached by scrolling is
checked against the FRAMEBUFFER of the same offset drawn from nothing: a
scroll shifts pixels and draws only what it exposed, so a mistake there
leaves a listing that looks right and is not.
"""
import os
import sys

import surfer

import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    sys.stdout.write("%-58s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + detail))


D = os.getenv("HEX_TMP") + "/"
with open(D + "x.txt") as f:
    want = [r.rstrip("\n") for r in f]
with open(D + "empty.bin", "wb"):
    pass
surfer.init(ui.W, ui.H)
import hexdump                                       # noqa: E402


def spin(n=2):
    for _ in range(n):
        surfer.tick()
        ui.tick()


def key(k, text="", n=1):
    for _ in range(n):
        surfer._key(k, text)
        spin(1)


def screen():
    surfer.tick()
    return surfer.fb_read(0, 0, ui.W, ui.APP_H)


hexdump.hexdump(D + "x.bin")
spin()
a = ui.current().owner
last = len(want) - a.vis


def here(what, top):
    check(what, a.top == top and a.lines == want[top:top + a.vis],
          "top %d, wanted %d; %r / %r" % (a.top, top, a.lines[0], want[top]))


here("it opens at the first byte, as hexdump -C has it", 0)
key(surfer.KEY_UP)
here("up at the top stays put", 0)
key(surfer.KEY_DOWN, n=3)
here("down is a row", 3)
key(surfer.KEY_UP)
here("up is a row back", 2)
key(surfer.KEY_PGDN)
here("PgDn is a screen, less a row", 2 + a.vis - 1)
key(surfer.KEY_PGDN, n=40)
here("PgDn stops with the length on the last row", last)
key(surfer.KEY_PGUP)
here("PgUp is a screen back", last - a.vis + 1)
key(surfer.KEY_HOME)
here("Home", 0)
key(surfer.KEY_END)
here("End", last)
key(surfer.KEY_UP, n=5)
key(surfer.KEY_DOWN, n=2)
here("up and down from the end", last - 3)
scrolled = screen()
a.draw(range(a.vis))
check("a scrolled screen is the one drawn from nothing",
      scrolled == screen())

key(surfer.KEY_HOME)
surfer._touch(300, 300, surfer.TOUCH_DOWN)
spin(1)
surfer._touch(300, 300 - 4 * a.ch, surfer.TOUCH_MOVE)
spin(1)
surfer._touch(300, 300 - 4 * a.ch, surfer.TOUCH_UP)
spin(1)
here("a finger drags a row for a row's height", 4)
surfer._wheel(300, 300, 0, -2 * a.ch)
spin(1)
here("a wheel goes the way the finger does", 6)

f = a.f
key(surfer.KEY_TEXT, "q")
check("q closes it", "hexdump" not in ui.running)
try:
    f.read(1)
    check("...and the file", False)
except (OSError, ValueError):
    check("...and the file", True)

hexdump.hexdump(D + "empty.bin")
spin()
check("an empty file is just its length",
      ui.current().owner.lines[:2] == ["00000000", ""])
ui.current().quit()
n = len(ui.running)
for p in ("nothing.bin", D):
    try:
        hexdump.hexdump(p)
        check("%s is refused" % p, False)
    except OSError:
        check("%s is refused, with no screen left behind"
              % ("a folder" if p == D else "a missing file"),
              len(ui.running) == n)

sys.stdout.write("%s\n" % ("%d FAILED" % len(fails) if fails else "OK"))
sys.exit(1 if fails else 0)
