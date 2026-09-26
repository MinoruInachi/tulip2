# OMEGA COMPLEX (level 6): its tick script paints palette 12 per variant
# and four entries colour-cycle. Reports 1A's palette, the cycle masks and
# their tints over a few ticks, then fuzzes all 16 variants.
import sys, surfer, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
p=surfer.pad(0)
G.load_level(6, 0, 22, 32)
def t1():
    out("1A pal %r words %r\n" % (G.pal_sfx, ["%x" % w for w in G.pal_words]))
    out("cyc %r tints %r phase %d\n" % ([row for m, i, row in G.cyc],
        [hex(i.tint) for m, i, row in G.cyc], G.cyc_phase))
    G.set_invincible(True)
def t2():
    out("later tints %r phase %d\n" % ([hex(i.tint) for m, i, row in G.cyc], G.cyc_phase))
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
        out("OK %s %s cyc %d tick %d at %d,%d kinds %r\n"%(G.L.NAME,G.L.LABEL,len(G.cyc),G.tick_n,G.ux//4,G.uy//4,kinds))
        st['v']+=1
        if st['v']<16: G.load_level(6, st['v'], 22, 32)
        elif st['v']==16: G.load_level(6, 0, 22, 32)
    return True
task.after(300, t1)
task.after(700, t2)
task.after(1000, lambda: task.every(250, jig))
