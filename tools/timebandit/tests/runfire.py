# Fire while moving keeps him moving (the ST's $26914); fire from a
# standstill only turns him. Welkin 1A, the open row 21..40,41.
import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.set_invincible(True)
G.load_level(14, 0, 21, 41)
def a(): p.set_dpad(surfer.DPAD_RIGHT); out("walk from %d\n"%(G.ux//4))
def b(): p.set_buttons(surfer.BTN_A); out("fire at %d\n"%(G.ux//4))
def c():
    shots=sum(1 for sh in G.shots if sh[4])
    out("after a second of fire: at %d moving %r shots live %d (want past the fire point, moving)\n"%(G.ux//4,G.moving,shots))
    p.set_dpad(0)
def d():
    x=G.ux//4; p.set_dpad(surfer.DPAD_LEFT)
    task.after(600, lambda: out("from standstill, fire+left: %d -> %d dir %d (want no move, dir 3)\n"%(x,G.ux//4,G.dir)))
task.after(400, a); task.after(900, b); task.after(1900, c); task.after(2600, d)
task.after(3600, lambda: (p.set_dpad(0), p.set_buttons(0)))
