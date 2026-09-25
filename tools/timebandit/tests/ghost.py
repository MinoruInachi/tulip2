import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
G.load_level(12, 0, 60, 49)
G.set_ghost(True); G.set_invincible(True)
p=surfer.pad(0)
def up(): p.set_dpad(surfer.DPAD_UP)
def rep():
    out("at %d,%d (wall above start was %d)\n"%(G.ux//4, G.uy//4, G.grid[48][29]))
    p.set_dpad(0)
task.after(300, up)
task.after(14000, rep)
