# Enter TB_LEVEL at TB_CELL (variant TB_VAR, default 0), stand still for
# TB_TICKS game ticks, report vars and live actor kinds -- what
# dumpcheck.py reads off a Hatari dump taken the same way.
import os, sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
N=int(os.getenv("TB_LEVEL")); V=int(os.getenv("TB_VAR", "0"))
CX,CY=[int(c) for c in os.getenv("TB_CELL").split(",")]
T=int(os.getenv("TB_TICKS", "120"))
G.load_level(N, V, CX, CY)
G.set_invincible(True)
def rep():
    if G.script:
        return True                   # a text screen pauses the game
    if G.tick_n < T:
        return True
    kinds={}
    for m in G.actors: kinds[m.kind]=kinds.get(m.kind,0)+1
    v=G.vars
    out("STILL %s %s tick %d vars %r kinds %r\n" % (G.L.NAME, G.L.LABEL, G.tick_n,
        [(k, v[k]) for k in range(256) if v[k] and k not in (25, 26)], kinds))
    cells = os.getenv("TB_CELLS")
    if cells:
        for c in cells.split(";"):
            x, y = [int(n) for n in c.split(",")]
            out("CELL %d,%d tile %d item %r\n" % (x, y, G.tile(x, y), G.items.get((x, y))))
    return False
task.every(100, rep)
