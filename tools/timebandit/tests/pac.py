import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.load_level(5, 0, 8, 15)
G.set_invincible(True)
steps=[(300,surfer.DPAD_UP),(1500,surfer.DPAD_LEFT),(3000,surfer.DPAD_UP),(4500,0)]
for t,d in steps: task.after(t, (lambda d=d: p.set_dpad(d)))
def rep():
    out("dots %d score %d at %d,%d patches %d changed %d\n"%(G.dots,G.score,G.ux//4,G.uy//4,len(G.patches),len(G.changed)))
    G.dots=180
    x,y=G.ux//4,G.uy//4
    # put a dot next to him and walk onto it
    G.grid[y][x+1]=233
    p.set_dpad(surfer.DPAD_RIGHT)
task.after(4600, rep)
def rep2():
    p.set_dpad(0)
    out("after 181: level %d completed %r at %d,%d (the ST: hub, {5: 0}, 11,10)\n"%(G.level, G.completed, G.ux//4, G.uy//4))
    G.end_script() if G.script else None
    G.power=120
task.after(6000, rep2)
def rep3():
    out("power %d pal %r word15 %x combo %d\n"%(G.power,G.pal_sfx,G.pal_words[15],G.combo))
task.after(6600, rep3)
