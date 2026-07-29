"""Time the editor's redraw paths on a real file.

`make bench-edit`. The numbers that matter are the ones a finger feels:
a one-line scroll (arrow down past the margin), a page, and the full
repaint everything else is measured against. Desktop microseconds are not
device microseconds — the P4X runs this same Python at ~1/8 the speed —
but the RATIOS are the whole point, and a path that costs one full screen
per line pressed is wrong on any machine.
"""
import sys
import time

import surfer

import edit
import vt
import tulip_pye

FILE = sys.argv[1] if len(sys.argv) > 1 else "apps/tb303.py"
REPS = int(sys.argv[2]) if len(sys.argv) > 2 else 20


def us():
    return time.ticks_us() if hasattr(time, "ticks_us") else int(
        time.time() * 1000000)


surfer.init(1024, 600)
term = vt.Terminal(edit.GRID_W, edit.GRID_H)
io = edit._TulipIO(term)
ed = tulip_pye.Editor(4, 50, io)
ed.get_file(FILE)
ed.total_lines = len(ed.content)
ed.redraw(True)
ed.display_window()
surfer.tick()

print("%s: %d lines, grid %dx%d" %
      (FILE, ed.total_lines, tulip_pye.Editor.width, tulip_pye.Editor.height))


def timed(label, setup, n=REPS):
    """Run `setup(i)` then a redraw, n times; report the mean.

    display_window ONLY — surfer.tick() is vsync-locked on the desktop
    and every path measures 16.6 ms with it in the loop, which is the
    frame clock, not the editor. The cost being chased here is the
    Python-and-binding cost of putting the text on the grid; the compose
    that follows is the compositor's own problem and is already damaged
    by exactly the cells that changed."""
    total = 0
    for i in range(n):
        setup(i)
        t0 = us()
        ed.display_window()
        total += us() - t0
        surfer.tick()
    print("%-34s %7.2f ms" % (label, total / n / 1000.0))
    return total / n


H = tulip_pye.Editor.height

# a full repaint: every row differs, which is the worst case and the one
# a page key pays
def full(i):
    ed.cur_line = 200 + (i % 2) * H
    ed.top_line = ed.cur_line
    tulip_pye.Editor.scrbuf = [(False, "\x00")] * H


timed("full repaint (page)", full)

# one line down, the way holding the arrow key does it
ed.cur_line = 200
ed.top_line = 200 - H + 1 + max(1, H // 5)
ed.display_window()
surfer.tick()


def one_line(i):
    ed.cur_line += 1


timed("one line down (arrow held)", one_line, 60)


# ...and one line up
def one_up(i):
    ed.cur_line -= 1


timed("one line up", one_up, 60)


# the caret moving INSIDE the margin: no scroll at all, two rows differ.
# This is the floor everything else should be compared against.
ed.cur_line = 200
ed.top_line = 200 - H // 2
ed.display_window()
surfer.tick()


def inside(i):
    ed.cur_line = 200 + (i % 2)


timed("caret move, no scroll", inside, 60)

# ---- where a full repaint's time actually goes.
# Three probes against the same 22x102 screen: the whole path, the same
# with the syntax scanner off (so the difference IS tokenize), and the
# raw cost of the binding calls underneath everything.
tulip_pye.Editor.syntax = False
plain = timed("full repaint, syntax off", full)
tulip_pye.Editor.syntax = True

W, HH = tulip_pye.Editor.width, tulip_pye.Editor.height
fg, bg = term.fg_default, term.bg_default
t0 = us()
for r in range(HH):
    for c in range(W):
        term.grid.set_cell(c, r, "x", fg, bg)
cells = us() - t0
print("%-34s %7.2f ms  (%d cells)" % ("  ...raw set_cell for that many",
                                      cells / 1000.0, HH * W))

t0 = us()
for i in range(REPS):
    for line in ed.content[200:200 + HH]:
        tulip_pye.tokenize(line)
tok = (us() - t0) / REPS
print("%-34s %7.2f ms" % ("  ...tokenize alone", tok / 1000.0))
term.close()
