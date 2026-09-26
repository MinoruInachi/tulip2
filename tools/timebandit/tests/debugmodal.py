# The DEBUG button and its modal, by taps through surfer's touch queue:
# open it, choose GRIDVILLE 2B, press GO; open it again and close it by
# tapping the scrim. The game must not tick while it is open.
import sys, task, surfer, ui
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
M=sys.modules[G.__class__.__module__]
top = G.vy + M.VIEW_PX - 36 - 24      # the DEBUG button's row, less 24
dx, dy = (M.W - 440) // 2, (M.H - 290) // 2
def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN, 0); surfer._touch(x, y, surfer.TOUCH_UP, 0)
def a(): tap(G.px + 50, top + 42)
def b():
    t=G.tick_n
    out("open %r\n" % G.dbg_open)
    task.after(500, lambda: out("paused: %d ticks while open (want 0)\n" % (G.tick_n - t)))
def c():
    for i,p in enumerate(M.PORTED):
        if p[1]==11: G.pick_level.value=i
    G.pick_var.value=5
    tap(dx + 80, dy + 144)       # GO
def d(): out("after GO: level %d variant %d open %r\n" % (G.level, G.variant, G.dbg_open)); a()
def e(): out("reopened %r\n" % G.dbg_open); tap(20, 20)   # the scrim
def f(): out("after scrim tap: open %r\n" % G.dbg_open); a()   # left up for the shot
task.after(500,a); task.after(900,b); task.after(1800,c); task.after(2400,d); task.after(2900,e); task.after(3300,f)
