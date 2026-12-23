"""Headless test of the files manager — `make test-files`.

Two things here fail in ways a screenshot cannot show, and they are the
reason this exists rather than a smoke test.

THE COLUMNS. Every row is an icon, a mark, a name and a size written at
four COMPUTED columns, and an emoji owns two cells while `set_cells`
advances by one — deliberately, because that advance is `set_row`'s
business (surfer's textgrid.c). Get it wrong by one and the picture
covers the first letter of every name: a listing that still looks like a
listing, in a picture and in `repr`. So this reads the FRAMEBUFFER and
asks which cells have ink in them.

THE FILE OPERATIONS. This app deletes things. A test that only drove the
UI would prove the button lit up; what matters is the state of the disk
afterwards, and — more than that — the state of the disk after a question
was answered NO. Everything below therefore runs in a SCRATCH DIRECTORY
and checks os.stat, not the screen.

...and a scratch directory is not optional. `fs.setup()` chdirs into the
user's real Tulip directory at boot, so a driver that writes where it
stands writes among somebody's actual apps and songs — which the world
app's driver did for a while, leaving nine levels of nested leftovers
behind it.
"""
import os
import sys

import surfer

import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    sys.stdout.write("%-58s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + detail))


# ---------------------------------------------------------------- scratch
def rm_tree(path):
    try:
        st = os.stat(path)
    except OSError:
        return
    if st[0] & 0x4000:
        for name in os.listdir(path):
            rm_tree(path + "/" + name)
        os.rmdir(path)
    else:
        os.remove(path)


SCRATCH = os.getenv("FILES_TMP") or (os.getcwd() + "/build/files_test")
rm_tree(SCRATCH)
os.mkdir(SCRATCH)

# a tree with one of everything the app has an opinion about
os.mkdir(SCRATCH + "/left")
os.mkdir(SCRATCH + "/right")
os.mkdir(SCRATCH + "/left/inner")
for name, body in (("/left/note.txt", "hello\n"),
                   ("/left/app.py", "print(1)\n"),
                   ("/left/song.trk", "{}\n"),
                   ("/left/blob.xyz", "?\n"),
                   ("/left/inner/deep.txt", "deep\n")):
    with open(SCRATCH + name, "w") as f:
        f.write(body)

os.chdir(SCRATCH)

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

import files                          # noqa: E402  (needs the screen up)

app = [s for s in ui.apps() if s.name == "files"][0].owner
L, R = app.pans[0], app.pans[1]


# ------------------------------------------------------------- the driver
def step():
    surfer.tick()
    ui.tick()


def px(col, row):
    """The top-left pixel of a grid cell, in screen coordinates."""
    return (files.GX + col * files.CW, files.GY + row * files.CH)


def tap_cell(col, row):
    x, y = px(col, row)
    x += files.CW // 2
    y += files.CH // 2
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    step()


def type_in(s):
    """Through surfer's own key QUEUE. A test that pokes state["ask"]
    directly passes on an app whose keyboard was never wired up — the
    emoji sheet shipped exactly that bug for an hour."""
    for ch in s:
        surfer._key(surfer.KEY_TEXT, ch, False)
    step()


def key(kind, txt=""):
    surfer._key(kind, txt, False)
    step()


def press(action):
    """Tap the button that does `action`, wherever the row put it."""
    for x0, _x1, a in app.buttons:
        if a == action:
            tap_cell(x0 + 1, files.R_BTN)
            return True
    return False


def row_of(pn, name):
    for i, r in enumerate(pn["rows"]):
        if r[0] == name:
            return i
    return -1


def names(pn):
    return [r[0] for r in pn["rows"]]


def screen_row(pn, name):
    """Which SCREEN row a name is on, or -1 if it is scrolled off."""
    i = row_of(pn, name)
    if i < 0 or not pn["top"] <= i < pn["top"] + files.VIS:
        return -1
    return files.R_FIRST + (i - pn["top"])


def there(rel):
    try:
        os.stat(SCRATCH + "/" + rel)
        return True
    except OSError:
        return False


# ------------------------------------------------------------ where we are
check("it opened where the machine is standing",
      L["path"] == SCRATCH and R["path"] == SCRATCH,
      "%s | %s" % (L["path"], R["path"]))
check("...listing what is on the disk",
      "left" in names(L) and "right" in names(L), str(names(L)))
check("folders come before files",
      names(L).index("left") < names(L).index("blob.xyz")
      if "blob.xyz" in names(L) else True)
check("somewhere with a parent offers a `..`",
      not files.at_root(SCRATCH) and names(L)[0] == "..", str(names(L)[:2]))
check("...and the root of the tree does not — there is no way out of it",
      files.at_root("/") and files.parent("/") == "/")

# ------------------------------------------------------- what opens what
check("a .py opens in the editor", files.opener("a.py") == "edit")
check("a .txt opens in the editor", files.opener("a.txt") == "edit")
check("a .json opens in the editor", files.opener("a.json") == "edit")
check("a .png opens in pixie", files.opener("a.png") == "pixie")
check("...and case does not matter", files.opener("A.PNG") == "pixie")
check("an unknown kind opens nothing", files.opener("a.xyz") is None,
      str(files.opener("a.xyz")))
check("a folder's picture is not a file's",
      files.icon_for("x", True) != files.icon_for("x", False))
check("a .py's picture is not the generic one",
      files.icon_for("a.py", False) != files.ICON_FILE)

# -------------------------------------------------- the DOUBLE-WIDTH claim
#
# This is the whole drawing premise, and every way it goes wrong still
# draws a plausible listing. Read the framebuffer.
i = row_of(L, "left")
L["sel"] = i
files.clamp(L)
files.draw_all()
surfer.tick()

y = screen_row(L, "left")


def cell_varies(col, row):
    """Is anything DRAWN in this cell, or is it a flat background?"""
    x0, y0 = px(col, row)
    b = surfer.fb_read(x0, y0, files.CW, files.CH)
    first = b[0:3]
    for k in range(3, len(b), 3):
        if b[k:k + 3] != first:
            return True
    return False


x0 = files.pan_x0(0)
check("the folder icon has ink in its first cell",
      cell_varies(x0 + files.ICON_AT, y))
check("...AND in its second — an emoji is two cells wide",
      cell_varies(x0 + files.ICON_AT + 1, y))
check("the cell after the picture is empty, not half a name",
      not cell_varies(x0 + files.MARK_AT, y))
check("...and the name starts one further along",
      cell_varies(x0 + files.NAME_AT, y))
check("dwidth counts an emoji as two cells",
      files.dwidth(files._e("folder") + "ab") == 4,
      str(files.dwidth(files._e("folder") + "ab")))

# ------------------------------------------------------ a tap chooses
#
# Through the real dispatch: a handler on the wrong node looks identical
# in a picture and is dead everywhere it matters.
target = "right"
ty = screen_row(R, target)
check("the right panel shows the row to tap", ty > 0, str(ty))
before = R["path"]
tap_cell(files.pan_x0(1) + files.NAME_AT, ty)
check("a tap in the other panel takes the focus", app.state["act"] == 1)
check("...and picks that row", R["rows"][R["sel"]][0] == target)
check("...but does NOT open it — one tap is not two", R["path"] == before,
      R["path"])

tap_cell(files.pan_x0(1) + files.NAME_AT, ty)
check("a SECOND tap on the same row goes in",
      R["path"] == SCRATCH + "/right", R["path"])
check("...and the panel it went into has a way back", ".." in names(R))

# `..` goes up, and lands ON the folder you came out of rather than at
# the top of a directory you now have to find it in
tap_cell(files.pan_x0(1) + files.NAME_AT, files.R_FIRST)
tap_cell(files.pan_x0(1) + files.NAME_AT, files.R_FIRST)
check("`..` climbs back out", R["path"] == SCRATCH, R["path"])
check("...landing on the folder you left",
      R["rows"][R["sel"]][0] == "right", R["rows"][R["sel"]][0])

# ------------------------------------------------------------- new folder
app.state["act"] = 0
files.dirty()
step()
press("mkdir")
check("the new-folder button asks a question",
      app.state["mode"] == "prompt", app.state["mode"])
check("...and holds ^Q while it is open", app.ui.holds_quit_key())
type_in("made up")
check("the question takes TYPED keys", app.state["ask"]["text"] == "made up",
      repr(app.state["ask"]["text"]))
key(surfer.KEY_ENTER)
check("enter makes the folder", there("made up"))
check("...and the app goes back to browsing", app.state["mode"] == "browse")
check("...with the cursor on what it just made",
      L["rows"][L["sel"]][0] == "made up", L["rows"][L["sel"]][0])

press("mkdir")
type_in("../escape")
key(surfer.KEY_ENTER)
check("a NAME is not a path — `../escape` is refused",
      not there("../escape") and not there("escape"))
check("...and it says so", "path" in app.state["status_text"],
      app.state["status_text"])

press("mkdir")
type_in("cancelled")
key(surfer.KEY_ESC)
check("esc answers no", not there("cancelled"))
check("...and closes the question", app.state["mode"] == "browse")

# ----------------------------------------------------------------- rename
files.refill(L, "made up")
press("rename")
check("rename opens pre-filled with the name you are on",
      app.state["ask"]["text"] == "made up", repr(app.state["ask"]["text"]))
for _ in range(len("made up")):
    surfer._key(surfer.KEY_BACKSPACE, "", False)
type_in("renamed")
key(surfer.KEY_ENTER)
check("rename moves it", there("renamed") and not there("made up"))
check("...and the cursor follows it to its new name",
      L["rows"][L["sel"]][0] == "renamed", L["rows"][L["sel"]][0])

# ------------------------------------------------------------------- copy
files.go(L, SCRATCH + "/left")
files.go(R, SCRATCH + "/right")
app.state["act"] = 0
files.refill(L, "note.txt")
press("copy")
check("copy puts the file in the other panel", there("right/note.txt"))
check("...and leaves the original alone", there("left/note.txt"))
check("...and the other panel is showing it now", "note.txt" in names(R))

# copying onto something that is already there ASKS first
files.refill(L, "note.txt")
press("copy")
check("copying over an existing name asks", app.state["mode"] == "confirm",
      app.state["mode"])
press("no")
check("...and answering no leaves it", there("right/note.txt"))
check("...and closes the question", app.state["mode"] == "browse")

files.refill(L, "note.txt")
press("copy")
press("yes")
check("...answering yes overwrites it", there("right/note.txt"))

# a FOLDER copies whole
files.refill(L, "inner")
press("copy")
check("a folder copies with what is in it", there("right/inner/deep.txt"))

# ------------------------------------------------------------------- move
files.refill(L, "song.trk")
press("move")
check("move puts it in the other panel", there("right/song.trk"))
check("...and takes it out of this one", not there("left/song.trk"))

# ------------------------------------------------------------------ marks
files.refill(L, "app.py")
n_before = len(L["marks"])
key(surfer.KEY_TEXT, " ")
check("space marks the row", len(L["marks"]) == n_before + 1,
      str(L["marks"]))
check("...and moves down, the way a marking key does",
      L["rows"][L["sel"]][0] != "app.py")
key(surfer.KEY_TEXT, " ")
check("two marks", len(L["marks"]) == 2, str(L["marks"]))
marked = sorted(L["marks"].keys())
press("move")
check("an operation acts on the MARKS, not the highlight",
      all(there("right/" + m) for m in marked)
      and not any(there("left/" + m) for m in marked), str(marked))
check("...and the marks are dropped with the listing they named",
      not L["marks"])

# `..` can never be a target — the parent is a way out, not a file
files.go(L, SCRATCH + "/left")
L["sel"] = row_of(L, "..")
check("the cursor is on `..`", L["rows"][L["sel"]][0] == "..")
check("...which is not something to act on", files.targets(L) == [])
press("delete")
check("...so delete has nothing to do rather than eating the parent",
      app.state["mode"] == "browse" and there("left"),
      app.state["status_text"])

# a folder cannot be copied into itself
app.state["act"] = 0
files.go(R, SCRATCH + "/left/inner")
files.refill(L, "inner")
press("copy")
if app.state["mode"] == "confirm":
    press("yes")
check("a folder is not copied into itself",
      not there("left/inner/inner"), app.state["status_text"])

# ----------------------------------------------------------------- delete
files.go(L, SCRATCH + "/right")
files.go(R, SCRATCH)
app.state["act"] = 0
files.refill(L, "note.txt")
press("delete")
check("delete asks first", app.state["mode"] == "confirm", app.state["mode"])
check("...naming what it would delete", "note.txt" in app.state["status_text"],
      app.state["status_text"])
press("no")
check("NO leaves the file exactly where it was", there("right/note.txt"))

files.refill(L, "note.txt")
press("delete")
press("yes")
check("YES deletes it", not there("right/note.txt"))

files.refill(L, "inner")
press("delete")
press("yes")
check("a folder deletes with everything in it",
      not there("right/inner") and not there("right/inner/deep.txt"))

# -------------------------------------------------------------------- run
#
# The button is there for an app's folder and a .tx and for nothing else,
# and it starts the one that is HIGHLIGHTED: a namesake in the working
# directory, which is where a bare name is looked for first, must not win.
def has_run():
    files.draw_all()
    return "run" in [b[2] for b in app.buttons]


APP = ("import ui\n\n\nclass Tiny(ui.App):\n    where = %r\n\n\n"
       "Tiny().present()\n")
os.mkdir(SCRATCH + "/right/tiny")
os.mkdir(SCRATCH + "/tiny")
os.mkdir(SCRATCH + "/right/plain")
for name, body in (("/right/tiny/main.py", APP % "picked"),
                   ("/tiny/main.py", APP % "namesake"),
                   ("/right/plain/main.py", "print(1)\n"),
                   ("/right/game.tx", "TTX1...."),
                   ("/right/fake.tx", "not one")):
    with open(SCRATCH + name, "w") as f:
        f.write(body)
files.go(L, SCRATCH + "/right")
app.state["act"] = 0
for name, want in (("tiny", True), ("plain", False), ("game.tx", True),
                   ("fake.tx", False), ("song.trk", False), ("..", False)):
    L["sel"] = row_of(L, name)
    check("run is %s for %s" % ("offered" if want else "absent", name),
          has_run() == want, str(app.buttons))
files.refill(L, "plain")
files.draw_all()
others = [b for b in app.buttons]
files.refill(L, "tiny")
files.draw_all()
check("...and no other button moves when it appears",
      app.buttons[:len(others)] == others, str(app.buttons))
press("run")
step()
tiny = ui.current()
check("run starts the app", tiny.app == "tiny", tiny.app)
check("...the one highlighted, not its namesake",
      getattr(tiny.owner, "where", None) == "picked")
check("...leaving the working directory alone", os.getcwd() == SCRATCH,
      os.getcwd())
tiny.quit()
app.present()
step()
files.refill(L, "song.trk")
files.draw_all()

# ------------------------------------------------------------- reporting
check("the info line names what is highlighted",
      app.state["info_text"] != "", app.state["info_text"])
check("the buttons report where they were drawn",
      len(app.buttons) >= 5 and app.buttons[0][0] < app.buttons[0][1],
      str(app.buttons))
check("...and they are the browse set again",
      "delete" in [b[2] for b in app.buttons], str([b[2] for b in app.buttons]))

# the two panels are two independent places
check("the panels hold different paths", L["path"] != R["path"],
      "%s | %s" % (L["path"], R["path"]))

# ...and the paths survive a quit
app.closing()
saved = None
try:
    import appdata
    saved = appdata.load("files", {})
except Exception as e:                                    # noqa: BLE001
    saved = {"error": str(e)}
check("quitting remembers both paths",
      saved.get("left") == L["path"] and saved.get("right") == R["path"],
      str(saved))

# ------------------------------------------------------------------- out
os.chdir("/")
rm_tree(SCRATCH)

print("")
if fails:
    print("FILES FAILED:")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("FILES OK")
