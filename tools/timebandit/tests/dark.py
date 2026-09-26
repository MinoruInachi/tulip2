# DARKSIDE DARE 1A: walking into a hidden wall ($eb) turns it into a
# visible one ($8f-$91) for a point, and it stays; walking on it again
# changes nothing. Entered at 1,4; 2,4 is hidden.
import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.set_invincible(True)
G.load_level(9, 0, 1, 4)
st={}
def a():
    st['s']=G.score; out("2,4 is %d, at %d,%d\n"%(G.grid[4][2],G.ux//4,G.uy//4)); p.set_dpad(surfer.DPAD_RIGHT)
def b():
    out("after the bump: 2,4 is %d, score +%d, at %d,%d (want 143-145, +1, 1,4)\n"%(G.grid[4][2],G.score-st['s'],G.ux//4,G.uy//4))
    p.set_dpad(0)
task.after(500, a); task.after(1500, b)
