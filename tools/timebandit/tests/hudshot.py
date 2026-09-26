# The right-hand panel and the rank. Welkin 1A: stand still (the rank
# should sink), then keep moving (it should climb), and a kill should
# pay the rank's multiplier. Leaves the panel up for SURF_SHOT with a
# key and two artifacts held.
import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.set_invincible(True)
G.load_level(14, 0, 21, 41)
H=G.__class__.__module__
import tbdata as T
def rep(tag):
    out("%s tick %d rating %d rank %s x%d at %d,%d\n"%(tag,G.tick_n,G.rating,T.HUD["ranks"][G.rank][0],G.mult,G.ux//4,G.uy//4))
st={'n':0}
def still(): rep("still")
def pace():
    st['n']+=1
    p.set_dpad(surfer.DPAD_RIGHT if (st['n']//6)%2==0 else surfer.DPAD_LEFT)
    if st['n']%10==0: rep("pacing")
    return st['n']<60
def end():
    p.set_dpad(0)
    s=G.score
    for m in list(G.actors):
        if m.life<0 and m.kind>=100:
            G.shot_hits([None,m.ux,m.uy,0,5,0], m); break
    out("kill paid %d (mult %d)\n"%(G.score-s, G.mult))
    G.keys=1; G.vars[6]=1|4
    G.hud()
    rep("end")
task.after(2000, still)
task.after(4000, still)
task.after(4500, lambda: task.every(200, pace))
task.after(17000, end)
