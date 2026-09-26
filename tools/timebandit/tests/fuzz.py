# Any level, all 16 variants: TB_LEVEL=n TB_CELL=x,y (the hub's exit
# record for it). Random-walks and shoots, escapes any text screen,
# reports what is alive per variant; a traceback is a failure.
import os, sys, surfer, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
N=int(os.getenv("TB_LEVEL"))
CX,CY=[int(c) for c in os.getenv("TB_CELL").split(",")]
G.load_level(N, 0, CX, CY)
def t1():
    out("1A pal %r cyc %d\n" % (G.pal_sfx, len(G.cyc)))
    G.set_invincible(True)
st={'n':0,'v':0}
def jig():
    st['n']+=1
    r=G.rng()
    p.set_dpad((surfer.DPAD_UP,surfer.DPAD_RIGHT,surfer.DPAD_DOWN,surfer.DPAD_LEFT)[r&3])
    p.set_buttons(surfer.BTN_A if r&16 else 0)
    if G.script: surfer._key(surfer.KEY_ESC, "", False)
    if st['n']%8==0:
        kinds={}
        for m in G.actors: kinds[m.kind]=kinds.get(m.kind,0)+1
        out("OK %s %s tick %d at %d,%d kinds %r\n"%(G.L.NAME,G.L.LABEL,G.tick_n,G.ux//4,G.uy//4,kinds))
        st['v']+=1
        if st['v']<16: G.load_level(N, st['v'], CX, CY)
        elif st['v']==16: G.load_level(N, 0, CX, CY)
    return True
task.after(300, t1)
task.after(1000, lambda: task.every(250, jig))
