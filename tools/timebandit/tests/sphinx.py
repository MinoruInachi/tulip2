import sys, task, surfer
G=[m for m in sys.modules.values() if hasattr(m,"Timebandit")][0].Timebandit.last
out=sys.stdout.write
G.load_level(12, 0, 61, 23)
def typ():
    for ch in "YES": surfer._key(surfer.KEY_TEXT, ch, False, False)
    out("script %r x,y %d,%d color %r\n"%(G.script is not None, G.text.x, G.text.y, G.text.color))
task.after(1500, typ)
