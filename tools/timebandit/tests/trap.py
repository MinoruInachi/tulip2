# WELKIN ISLAND's traps ($27b26), as Hatari measured one (probe_trap.py):
# step from 14,19 onto the trap at 15,19 -> tile 232 becomes 157 and a
# life goes (14 -> 13). Then again with INVINCIBLE: springs, keeps lives.
import sys, surfer, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
def setup():
    G.load_level(14, 0, 22, 4)
    G.actors and [G.remove(m) for m in list(G.actors)]
    G.ux, G.uy = 14 * 4, 19 * 4
    out("before lives %d tile %d\n" % (G.lives, G.tile(15, 19)))
    p.set_dpad(surfer.DPAD_RIGHT)
def check():
    p.set_dpad(0)
    out("after lives %d tile %d at %d,%d\n" % (G.lives, G.tile(15, 19), G.ux//4, G.uy//4))
    G.load_level(14, 0, 22, 4)
    G.set_invincible(True)
    G.ux, G.uy = 14 * 4, 19 * 4
    n = G.lives
    p.set_dpad(surfer.DPAD_RIGHT)
    task.after(1000, lambda: (p.set_dpad(0), out("invincible: lives %d -> %d tile %d\n" % (n, G.lives, G.tile(15, 19)))))
task.after(300, setup)
task.after(1300, check)
