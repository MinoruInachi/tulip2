"""An editor notices when something else rewrites its file — `make
test-reload`.

friend writes an app's files; if you had one of them open in the editor
you were still looking at the version from before, with a save button
that would put it back over the new one.

Two things this has to get right, and they pull opposite ways. A CLEAN
buffer is re-read, because staying in step is the whole point. A DIRTY
one is refused and NAMED, because somebody's unsaved typing is worth
more than staying in step — the same judgement the quit dialog makes.

The path test is file IDENTITY, not string equality, and this test is
where that was learned: on macOS /tmp is a symlink to /private/tmp, so
comparing absolute paths made reload() silently find nothing.
"""
import os
import sys

import surfer

import ui

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()
import edit

D = "/tmp/tulip_reload_test"
try: os.mkdir(D)
except OSError: pass
P = D + "/main.py"
open(P, "w").write("print('one')\n")
os.chdir(D)

fails = []
def check(w, ok, d=""):
    if not ok: fails.append(w)
    print("%-52s %s%s" % (w, "ok" if ok else "FAIL", "" if ok else "  " + d))

edit.edit("main.py")
scr = [s for s in ui.apps() if getattr(s, "app", None) == "edit"][0]
# pye is a GENERATOR driven by frame(); io.editor does not exist until
# the first next() has run, so the buffer has to be pumped into being.
for _ in range(6):
    ui.tick(); surfer.tick()
ed = scr.owner.io.editor
check("the editor opened the file", "one" in ed.content[0], str(ed.content[:1]))

# somebody else (friend) rewrites it
open(P, "w").write("print('two')\nprint('three')\n")
check("...and the buffer is still the OLD text", "one" in ed.content[0])

r = edit.reload(P)
check("reload() finds the editor showing it", len(r) == 1, str(r))
check("...and says it reloaded", r and r[0][1] == "reloaded", str(r))
check("...and the buffer is the NEW text", "two" in ed.content[0],
      str(ed.content[:2]))
check("...with the line count updated", ed.total_lines == 2,
      str(ed.total_lines))
check("...and clean, so no phantom unsaved marker",
      ed.hash == ed.hash_buffer())

# a DIRTY buffer must never be clobbered
ed.content[0] = "print('mine')"
open(P, "w").write("print('theirs')\n")
r = edit.reload(P)
check("a dirty buffer is REFUSED, not overwritten",
      r and r[0][1] == "unsaved", str(r))
check("...and keeps the typing", "mine" in ed.content[0], str(ed.content[:1]))

# a file no editor has open
check("a file nobody has open reloads nothing",
      edit.reload(D + "/other.py") == [], str(edit.reload(D + "/other.py")))

print()
print("FAIL" if fails else "EDITOR RELOAD OK")
sys.exit(1 if fails else 0)
