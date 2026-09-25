import sys, surfer, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.load_level(7, 0, 3, 6)
def t1():
    v=G.vars
    out("1A pal %r vars %r\n" % (G.pal_sfx, [(k,v[k]) for k in range(256) if v[k] and k not in (25,26)]))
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
        out("OK %s %s pal %r tick %d at %d,%d kinds %r\n"%(G.L.NAME,G.L.LABEL,G.pal_sfx,G.tick_n,G.ux//4,G.uy//4,kinds))
        st['v']+=1
        if st['v']<16: G.load_level(7, st['v'], 3, 6)
        elif st['v']==16: G.load_level(7, 0, 3, 6)
    return True
task.after(300, t1)
task.after(500, lambda: task.every(250, jig))
