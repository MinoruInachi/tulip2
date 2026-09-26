# UNDERWORLD ARENA 4D: the worm's pieces, and var 4 after shooting each.
import sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
G.visits[15]=15
G.load_level(15, 15, 14, 10)
def census(tag):
    k={}
    for m in G.actors:
        if m.life<0: k[(m.kind, hex(m.flags))]=k.get((m.kind, hex(m.flags)),0)+1
    out("%s tick %d var4 %d var16 %d var17 %d %r\n"%(tag,G.tick_n,G.vars[4],G.vars[16],G.vars[17],sorted(k.items())))
def kill():
    census("before")
    n=r=0
    G.lives=99
    for m in list(G.actors):
        if m in G.actors and m.life<0 and m.flags & 0xC00:
            if n <= r:
                G.shot_hits([None,m.ux,m.uy,0,5,0], m); n+=1
            else:
                G.ux,G.uy=m.ux,m.uy; G.invuln=0; m.cool=0; m.wait=0
                G.monsters(); r+=1
                out(" ram %d at %d,%d var4 %d pieces %d\n"%(r,m.ux,m.uy,G.vars[4],len([a for a in G.actors if a.life<0 and a.flags&0xC00])))
    out("shot %d, rammed %d, lives %d; the exit wants var4 == 24\n"%(n,r,G.lives))
    census("after")
def t3():
    census("later")
    G.load_level(0,0,12,10)
    G.load_level(15, 15, 14, 10)
task.after(3000, kill)
def star():
    G.load_level(15, 15, 14, 10)
    G.vars[4]=24
    G.ux,G.uy=14*4,33*4; G.run_script(1)
    out("star with var4 24: level %d script %r var43 %d\n"%(G.level,G.script is not None,G.vars[43]))
task.after(9000, t3)
task.after(10000, star)
