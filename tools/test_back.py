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


# ---- and the app you asked for is the app that runs -------------------
# EVERY FOLDER APP'S MODULE IS CALLED `main`, and `sys.path` accumulates
# every folder ever launched without ever giving an entry back. `_launch`
# used to insert a folder only when it was NEW, so an app that had run
# before kept whatever position it already had — behind anything
# launched since — and `__import__("main")` takes the FIRST match.
#
# Reported from a Tulip: download and run walker2, then `/open trippy`
# and `/run`, and walker2 runs. Restarting friend does not help, because
# sys.path belongs to the machine and outlives the app that changed it.
import os                                             # noqa: E402
# MICROPYTHON'S `os` HAS NEITHER `path` NOR `makedirs`, and this file
# runs under the real VM — `os.path.join` raised AttributeError on the
# import line, so every check below it had been dead for as long as it
# was written that way, with the target simply failing. Paths are
# joined with a slash (fs.py's and pysh's idiom) and directories are
# made one level at a time, which is all `mkdir` will do.
ROOT = "/tmp/tulip_launch_test"
ran = ROOT + "/ran.txt"
try:
    os.mkdir(ROOT)
except OSError:
    pass
for name in ("first", "second"):
    d = ROOT + "/" + name
    try:
        os.mkdir(d)
    except OSError:
        pass
    with open(d + "/main.py", "w") as f:
        # It records WHICH folder's main.py executed, which is the only
        # thing that can tell these apart from the outside.
        f.write("open(%r, 'w').write(%r)\n" % (ran, name))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def launched(name):
    ui._launch(name)
    with open(ran) as f:
        return f.read()


check("a folder app runs its own main.py", launched("first") == "first")
check("...and so does the next one", launched("second") == "second")
# THE ONE THAT WAS BROKEN: `first` is already on sys.path by now, so the
# old code left it sitting behind `second` and imported second/main.py.
check("...and going BACK to the first one runs the FIRST one",
      launched("first") == "first",
      "ran the wrong app — sys.path order")
check("...repeatedly, in either direction",
      launched("second") == "second" and launched("first") == "first")

# an app that never reads its keys must not be one you cannot leave
deaf = ui.UIScreen("deaf"); deaf.present()
for i in range(200):
    surfer._key(surfer.KEY_TEXT, "x", False)
    if i % 10 == 0: ui.tick()
surfer._key(surfer.KEY_TEXT, ui.SWITCH_KEY, False)
ui.tick()
check("^Tab leaves an app that ignores 200 keys", ui.current() is not deaf)
check("...and they are not typed into the next one", surfer.keys() == [])
deaf.present()
for i in range(200):
    surfer._key(surfer.KEY_TEXT, "x", False)
    if i % 10 == 0: ui.tick()
surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
ui.tick()
check("...and ^Q quits it", "deaf" not in ui.running)

print()
if fails: print("FAIL"); sys.exit(1)
print("BACK-TO-PREVIOUS OK")
