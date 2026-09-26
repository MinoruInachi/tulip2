# The same laps as hatari/probe_climb.py: Welkin 1A, 21,41 <-> 37,41,
# rating 387 at the start; report the rating at each turn.
import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.set_invincible(True)
G.load_level(14, 0, 21, 41)
G.rating=387
st={'d':1,'legs':0,'t0':G.tick_n}
def go():
    x=G.ux//4
    if st['d']==1 and x>=37 or st['d']==-1 and x<=21:
        out("turn at %d,%d rating %d tick %d\n"%(x,G.uy//4,G.rating,G.tick_n-st['t0']))
        st['d']=-st['d']; st['legs']+=1
    p.set_dpad(surfer.DPAD_RIGHT if st['d']==1 else surfer.DPAD_LEFT)
    if st['legs']>=10: p.set_dpad(0); out("end rating %d\n"%G.rating); return False
    return True
task.after(500, lambda: task.every(20, go))
