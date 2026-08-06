"""Drives apps/world.py against a real world_api — the app half.

tools/world_drive.py covers the protocol; this covers the SCREEN, and the
split is the same one test_atlas makes. What is worth checking here is
what a screenshot cannot show:

  * a tap on a row really reaches the detail view — through surfer's own
    touch queue, because the handler is on a GROUP and a handler on the
    background rect would leave the labels dead and still look identical
    in a picture;
  * `frame()` is what acts, so a tap that only sets `todo` does nothing
    until a frame runs — which is the rule this app would break silently;
  * download writes the file, and REFUSES the second time rather than
    clobbering, then replaces when the confirm is answered;
  * a folder arrives expanded rather than as a tar nobody asked for;
  * chat lines land in the grid's backing list, wrapped.

Nodes cannot be walked from Python, so the app reports what it drew —
`taskbar.layout()`'s answer to the same problem.
"""
import sys
import time

import surfer
import ui

sys.path.insert(0, ".")

# From the environment, because this is exec'd inside a booted tulip and
# MicroPython's built-in `sys` cannot be given an `argv`. `os.getenv` is
# unix-only, which is fine: this test is a desktop one by construction.
import os                                           # noqa: E402
PORT = int(os.getenv("WORLD_PORT") or "8079")

# INTO A SCRATCH DIRECTORY FIRST. tulip's fs.setup() chdirs into the
# user's real Tulip folder at boot, so a driver that writes files -- and
# this one writes several, by design -- drops them among somebody's actual
# apps and songs. It did, for a while: app_folder/ nested nine deep in a
# real user directory before anyone noticed.
_work = os.getenv("WORLD_WORK") or "."
os.chdir(_work)

import net                                          # noqa: E402
import worldnet                                     # noqa: E402
worldnet.SERVER = "http://127.0.0.1:%d" % PORT

import world                                        # noqa: E402

fails = []


def out(s):
    """stdout, NOT print. tulip.py rebinds `print` to the on-glass console
    at boot, so a driver running inside a booted machine that used it
    would report into a window nobody is capturing."""
    sys.stdout.write(s + "\n")


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    out("%-54s %s%s" % (what, "ok" if ok else "FAIL",
                        "" if ok else "  " + detail))


app = ui.current().owner
check("the app came up", isinstance(app, world.World))

# The token is a PREF, so registering below writes the real settings file.
# Keep what was there and put it back at the end.
import prefs                                        # noqa: E402
_saved = (prefs.get("world_token", ""), prefs.get("world_name", ""))


def spin(n=40):
    """Frames, the way the host runs them: compose, pump, let it act."""
    for _ in range(n):
        surfer.tick()
        net.poll()
        ui.tick()
        time.sleep(0.005)


def settle(pred, n=400):
    for _ in range(n):
        spin(1)
        if pred():
            return True
    return False


# ---- signing in --------------------------------------------------------
app.s_name.text = "appdriver"
app.s_pw.text = "a-good-password"
app.s_email.text = "a@example.com"
app.do_register()
check("register lands and the app knows who I am",
      settle(lambda: worldnet.whoami() == "appdriver"), worldnet.whoami())

# ---- TYPING, through surfer's own key queue -----------------------------
# The checks above set `.text` directly, which is exactly why they did not
# catch the bug this section exists for: a surfer textinput has NO
# KEYBOARD OF ITS OWN, so an app that never drains surfer.keys() draws a
# caret and accepts nothing. Reported from the mac as "I cannot focus
# these boxes to type in them", and invisible to every test that assigns
# the field instead of typing into it.
app._ask("close_signin")
spin(2)
app._ask("signin")
spin(3)
check("opening sign-in focuses the first field",
      app.focused is app.s_name, str(app.focused))

# SETTLE, NOT A FIXED SPIN. A key is delivered on the frame the app
# drains the queue, and how many frames that takes is not ours to
# predict: the board's icon batch can land in the middle of one of these
# and cost a frame. A fixed `spin(4)` read the field mid-word and failed
# with a plausible-looking off-by-one-keystroke ('dquery' for 'query'),
# which is a flake that looks exactly like a real input bug.
app.s_name.text = ""
for ch in "typed-in":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("KEYS REACH THE FOCUSED FIELD",
      settle(lambda: app.s_name.text == "typed-in"), repr(app.s_name.text))

surfer._key(surfer.KEY_TEXT, "\t", False)
spin(3)
check("tab moves to the next field", app.focused is app.s_pw,
      str(app.focused))
app.s_pw.text = ""              # it still holds the register password
for ch in "secret":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("...and the password takes keys too",
      settle(lambda: app.s_pw.text == "secret"), repr(app.s_pw.text))
check("...while still being MASKED on screen", app.s_pw.mask == "*",
      repr(app.s_pw.mask))

# a tap on a field focuses it -- through the queue, on the group
app._ask("focus", app.s_email)
spin(2)
check("focus follows a tap", app.focused is app.s_email)

app._ask("close_signin")
spin(3)
check("closing hands focus back to the search box",
      app.focused is app.q, str(app.focused))
for ch in "query":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("...which is typable too", settle(lambda: app.q.text == "query"),
      repr(app.q.text))
app.q.text = ""

# ---- uploading, so there is something to look at ------------------------
with open("app_probe.bin", "wb") as f:
    f.write(bytes(range(256)) * 8)
app.upload_path = "app_probe.bin"
app.u_desc.text = "from the app driver"
app.do_send()
check("the app can upload", settle(lambda: app.todo == ("uploaded", None)
                                   or app.items), "")
spin(40)

app.refresh()
check("the listing arrives", settle(lambda: len(app.items) >= 1),
      str(len(app.items)))
check("...and the row carries what it needs to draw",
      app.items and app.items[0]["name"] == "app_probe.bin"
      and app.items[0]["descr"] == "from the app driver",
      str(app.items[:1]))

# ---- a REAL tap on a row, through surfer's queue ------------------------
# The scrollview sits at y=50 INSIDE the tabs page, and the page begins
# below the tab strip -- so the screen coordinate is the page offset plus
# the widget offset plus half a row. Getting this wrong is why the first
# run of this test tapped the toolbar and reported an empty `todo`.
ROW_Y = world.TAB_H + 50 + world.ROW_H // 2
app.close_detail()
spin(2)
surfer._touch(200, ROW_Y, surfer.TOUCH_DOWN, 0)
surfer._touch(200, ROW_Y, surfer.TOUCH_UP, 0)
spin(4)
check("a tap on a row opens the detail view", app.detail_open,
      "todo=%s" % str(app.todo))
check("...and it is the row that was tapped",
      app.detail_id == app.items[0]["id"])

# ---- download, and the refusal to clobber -------------------------------
# The file we UPLOADED is still sitting here, so without this the very
# first download would (correctly) hit the overwrite confirm and there
# would be no clean-save case left to check.
os.remove("app_probe.bin")
app.do_download()
check("download writes the file",
      settle(lambda: worldnet._exists("app_probe.bin")
             and "saved" in (app.d_note_text or "")),
      app.d_note_text)

app.do_download()                       # the file is there now
check("...and the SECOND time it asks instead of clobbering",
      settle(lambda: app.confirm_open), "no confirm")
app._ask("confirm_yes")
spin(4)
check("...and replaces once the confirm is answered",
      settle(lambda: "saved" in (app.d_note_text or "")), app.d_note_text)

# ---- a folder, arriving expanded ---------------------------------------
try:
    os.mkdir("app_folder")
except OSError:
    pass
with open("app_folder/inside.txt", "wb") as f:
    f.write(b"inside the folder")
# ...and the app's OWN picture, where an app keeps it. Nothing below ever
# mentions it again: that is the point of the `picture...` button going.
#
# A REAL PNG, not the magic-plus-zeros the protocol test uses. That one is
# enough for the server, which only reads the first eight bytes — but this
# end DECODES it, and `surfer.image()` on a fake would raise into the
# handler that skips a bad icon, leaving the row on the generic folder and
# the assertion below passing for the wrong reason.
with open(os.getenv("WORLD_TEST_PNG"), "rb") as f:
    REAL_PNG = f.read()
with open("app_folder/icon.png", "wb") as f:
    f.write(REAL_PNG)
# THROUGH THE PICKER, not by setting upload_path. Assigning the
# attribute tests the upload and never the wiring that fills it — the
# same gap that let an unusable search box pass its own test. This is
# also the one caller whose picker answers with a FOLDER.
app.open_picker("what would you like to send?", app._chose_upload)
_rows = ui.pick_rows()
check("the picker offers the folder", "app_folder" in [r[0] for r in _rows],
      str([r[0] for r in _rows]))
_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
_i = [r[0] for r in _rows].index("app_folder")
surfer._touch(_vx + 60, _vy + _i * _rh + _rh // 2, surfer.TOUCH_DOWN)
surfer._touch(_vx + 60, _vy + _i * _rh + _rh // 2, surfer.TOUCH_UP)
surfer.tick(); ui.tick(); app.frame()
check("...and a tap on it descends, since a folder is a place",
      ui.pick_path().endswith("/app_folder"), ui.pick_path())
# ...so the FOLDER is sent with the button, which is what dirs=True means
surfer._touch(_x + _w - 84, _y + _h - 31, surfer.TOUCH_DOWN)
surfer._touch(_x + _w - 84, _y + _h - 31, surfer.TOUCH_UP)
surfer.tick(); ui.tick(); app.frame()
check("...and the button hands the folder to the upload",
      (app.upload_path or "").endswith("/app_folder"), str(app.upload_path))
app.u_desc.text = "a folder from the app"
app.do_send()
spin(60)
app.refresh()
settle(lambda: any(i["kind"] == "folder" for i in app.items))
fid = [i for i in app.items if i["kind"] == "folder"]
check("the folder went up as a folder", bool(fid), str(app.items))

# THE ROW DRAWS THE APP'S OWN PICTURE, and that is asked of the app
# rather than of a screenshot: all three answers here (own icon, generic
# folder, generic page) put a 26px sprite in the same place, so an image
# proves only that SOMETHING was drawn. `_icon_image` is the decision.
if fid:
    settle(lambda: fid[0]["id"] in app.icons)
    check("...and its own icon.png reached the board",
          fid[0]["id"] in app.icons, str(sorted(app.icons)))
    check("...and the row draws THAT, not the generic folder",
          app._icon_image(fid[0]) is app.icons.get(fid[0]["id"]))
    _file = [i for i in app.items if i["kind"] == "file"]
    if _file:
        check("...while a file with no icon falls back to the page",
              app._icon_image(_file[0]) is ui.file_icons()[1])
if fid:
    # The folder we just sent is still on disk, so this also exercises the
    # overwrite confirm for a FOLDER -- the case where getting it wrong
    # means expanding a stranger's archive over somebody's work.
    app.detail_id = fid[0]["id"]
    app.close_detail()
    app.do_download()
    check("a folder that is already here asks before expanding",
          settle(lambda: app.confirm_open), "no confirm")
    app._ask("confirm_yes")
    check("...and comes back EXPANDED, not as a tar",
          settle(lambda: worldnet._exists("app_folder/app_folder/inside.txt")
                 or "expanded" in (app.d_note_text or "")),
          app.d_note_text)

# ---- chat ---------------------------------------------------------------
app.say_in.text = "hello from the app"
app.do_say()
check("saying a thing clears the box", app.say_in.text == "")
check("...and it comes back into the grid's lines",
      settle(lambda: any("hello from the app" in l
                         for l in app.chat_lines)),
      str(app.chat_lines[-2:]))

# THE DUPLICATE. Sending starts a poll and the periodic one can fire in
# the same breath: two requests carrying the same `since`, both answered
# with the same new message. Reported as "chats appear twice when I send
# them". Forced here by polling twice back to back before either lands --
# the in-flight guard stops one, so this reaches past it and calls
# worldnet directly, which is the shape the bug actually had.
# The message has to EXIST before the two polls go out, or they both
# answer with nothing and the race never happens -- which is exactly how
# the first version of this test passed against the unfixed app.
mark = "a line said exactly once"
posted = worldnet.say(mark)
settle(lambda: posted.done())
worldnet.chat(since=app.chat_last, done=app._chat_landed)
worldnet.chat(since=app.chat_last, done=app._chat_landed)
spin(80)
check("a sent line appears EXACTLY ONCE, not twice",
      sum(1 for l in app.chat_lines if mark in l) == 1,
      "%d copies" % sum(1 for l in app.chat_lines if mark in l))

long_one = "word " * 60
app.say_in.text = long_one
app.do_say()
check("a long line WRAPS rather than running off the grid",
      settle(lambda: sum(1 for l in app.chat_lines if "word" in l) > 1),
      str(len(app.chat_lines)))
check("...and every line fits the grid",
      all(len(l) <= world.CHAT_COLS for l in app.chat_lines),
      str(max(len(l) for l in app.chat_lines)))

prefs.set("world_token", _saved[0])
prefs.set("world_name", _saved[1])
prefs.save()

out("")
if fails:
    out("world app driver: %d FAILED" % len(fails))
    for f in fails:
        out("  " + f)
    sys.exit(1)
out("world app driver: all good")
