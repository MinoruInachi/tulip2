# The TIMEGATES JOURNAL (hub script 0): the page, a save into buffer 1,
# a load of an empty buffer, and a load of buffer 1 that puts the game
# back where it was saved. The app's saved data is swapped for a dict so
# the test never touches the drawer. Leaves the page up for SURF_SHOT.
import sys, task
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
store={}
G.ui.save_data=lambda d: store.update(d)
G.ui.load_data=lambda default: dict(store) if store else default
def fail(m): out("FAIL %s\n" % m)
def journal(*answers):
    G.load_level(0, 0, 12, 10)
    G.run_script(0)
    for a in answers:
        if not G.script: break
        G.resume(a)
def t1():
    G.completed={5:0, 1:5, 13:15, 16:3}
    G.vars[6]=4|128
    G.score=1234
    journal(b"S", b"1")
    s=store.get("journal", {}).get(0)
    if not s or s["score"]!=1234 or s["completed"][13]!=15: fail("save %r" % s)
    else: out("OK saved buffer 1\n")
    G.end_script()
    journal(b"L", b"2")
    if G.item_strs.get(0)!=b"B": fail("empty load item %r" % G.item_strs.get(0))
    else: out("OK buffer 2 empty\n")
    G.end_script()
    G.load_level(6, 3, 22, 32); G.score=5; G.completed={}; G.vars[6]=0
    journal(b"L", b"1")
    if G.script or G.level!=0 or G.score!=1234 or G.completed.get(5)!=0 or G.vars[6]!=132:
        fail("load level %d score %d completed %r" % (G.level, G.score, G.completed))
    else: out("OK loaded buffer 1 at %d,%d\n" % (G.ux//4, G.uy//4))
    journal()
    out("page up %r\n" % G.text.shown)
task.after(500, t1)
