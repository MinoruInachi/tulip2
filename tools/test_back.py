"""Quitting an app goes BACK to the one you came from — `make test-back`.

`ui._recent` is FOCUS order and `ui._order` is START order, and quit()
used to hand back to `_order[0]`, which is always the REPL. So /run an
app from friend, quit it, and you were at the prompt rather than back in
friend, however deep you had gone.

The cases that make it more than one line: a chain has to unwind, ^Tab
counts as focus (everything goes through present()), and an app that
quit while BACKGROUNDED must never be handed back to — it is destroyed,
and presenting it would be a use-after-free of its node tree.
"""
import sys, surfer, ui
surfer.init(ui.W, ui.H)
fails = []
def check(w, ok, d=""):
    if not ok: fails.append(w)
    print("%-52s %s%s" % (w, "ok" if ok else "FAIL", "" if ok else "  "+d))

repl = ui.UIScreen("repl"); repl.present()          # app #0
a = ui.UIScreen("friend"); a.present()
b = ui.UIScreen("ball"); b.present()
check("the new app is on screen", ui.current() is b, str(ui.current()))
b.quit()
check("quitting it goes BACK to friend, not the REPL",
      ui.current() is a, str(ui.current()))

# a chain, and quitting unwinds it
c = ui.UIScreen("c"); c.present()
d = ui.UIScreen("d"); d.present()
d.quit(); check("...and unwinds a chain: d -> c", ui.current() is c)
c.quit(); check("...c -> friend", ui.current() is a)
a.quit(); check("...friend -> the REPL, the floor", ui.current() is repl)

# switching counts as focus, not just starting
e = ui.UIScreen("e"); e.present()
f = ui.UIScreen("f"); f.present()
e.present()                       # ^Tab back to e
f.present()                       # and on to f again
f.quit()
check("^Tab counts: leaving e for f means f quits back to e",
      ui.current() is e, str(ui.current()))

# a screen that quits while NOT on screen must not be handed back to
g = ui.UIScreen("g"); g.present()
h = ui.UIScreen("h"); h.present()
g.quit()                          # g dies in the background
h.quit()
check("a background quit is not resurrected", ui.current() is not g,
      str(ui.current()))
check("...and we land somewhere alive", ui.current() in ui.apps(),
      str(ui.current()))

print()
if fails: print("FAIL"); sys.exit(1)
print("BACK-TO-PREVIOUS OK")
