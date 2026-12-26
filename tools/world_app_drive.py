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

# ...AND THE SCRATCH DIRECTORY IS THE DRAWER, not merely the place we are
# standing. On a real machine those are the same thing at boot —
# `fs.setup()` chdirs into `fs.root()` — and the picker asks BOTH
# questions: it opens at the working directory and floors `..` at the
# drawer. Leaving `fs.root()` pointing at the tester's own Tulip folder
# made this driver the one environment where they differ for no reason,
# which is how "at HOME the folder cannot be sent" came to pass for the
# wrong reason: World used to pass the cwd as the floor too, so the check
# held whatever `fs.root()` said.
import fs                                           # noqa: E402
_here = os.getcwd().rstrip("/") or "/"
fs.root = lambda: _here + "/"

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


import task                                         # noqa: E402


def spin(n=40):
    """Frames, the way the host runs them: compose, pump, let it act.
    task.poll() is in the loop because ui.world_login defers its
    app-start through task.soon — the host tick runs it, so this must."""
    for _ in range(n):
        surfer.tick()
        net.poll()
        task.poll()
        ui.tick()
        time.sleep(0.005)


def settle(pred, n=400):
    for _ in range(n):
        spin(1)
        if pred():
            return True
    return False


# ---- signing in --------------------------------------------------------
# Through worldnet, because the app no longer HAS a sign-in dialog:
# accounts live on the settings app's World tab now, and the app's route
# there — the offer, the trip, signing in on the other side — is driven
# at the end of this file, where being signed OUT is the state it needs.
worldnet.register("appdriver", "a-good-password", "a@example.com")
check("register lands and the app knows who I am",
      settle(lambda: worldnet.whoami() == "appdriver"), worldnet.whoami())

# ---- TYPING, through surfer's own key queue -----------------------------
# Setting `.text` directly is exactly how the bug this section exists for
# went unseen: a surfer textinput has NO KEYBOARD OF ITS OWN, so an app
# that never drains surfer.keys() draws a caret and accepts nothing.
# Reported from the mac as "I cannot focus these boxes to type in them",
# and invisible to every test that assigns the field instead of typing.
app._ask("focus", app.q)
spin(3)
check("a tap's focus lands on the search box", app.focused is app.q,
      str(app.focused))

# SETTLE, NOT A FIXED SPIN. A key is delivered on the frame the app
# drains the queue, and how many frames that takes is not ours to
# predict: the board's icon batch can land in the middle of one of these
# and cost a frame. A fixed `spin(4)` read the field mid-word and failed
# with a plausible-looking off-by-one-keystroke ('dquery' for 'query'),
# which is a flake that looks exactly like a real input bug.
app.q.text = ""
for ch in "typed-in":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("KEYS REACH THE FOCUSED FIELD",
      settle(lambda: app.q.text == "typed-in"), repr(app.q.text))

# TAB STAYS ON THE PAGE YOU ARE LOOKING AT (ui.Fields): the files tab
# has one field, so Tab keeps it -- and types no tab character into it,
# which a textinput fed Tab used to do. On the chat tab it lands there.
surfer._key(surfer.KEY_TEXT, "\t", False)
spin(3)
check("tab with one field on the page stays put", app.focused is app.q,
      str(app.focused))
check("...and types no tab into it", app.q.text == "typed-in",
      repr(app.q.text))
app.tabs.value = 1                     # TAB_CHAT
spin(2)
surfer._key(surfer.KEY_TEXT, "\t", False)
spin(3)
check("tab moves to the chat tab's field", app.focused is app.say_in,
      str(app.focused))
app.say_in.text = ""
for ch in "secret":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("...which takes keys too",
      settle(lambda: app.say_in.text == "secret"), repr(app.say_in.text))
app.say_in.text = ""

app.tabs.value = 0
app._ask("focus", app.q)
spin(2)
check("focus follows a tap back again", app.focused is app.q)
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
# THE DIALOG TAKES THE KEYBOARD ITSELF, and it is measured AFTER it is
# up. Reported as ten seconds before the description field would focus:
# the weigh ran in the frame that opened the panel, so the panel was on
# screen and the frame loop was not running -- which from the outside
# looks like a dialog ignoring taps.
# THE DIALOG TAKES THE KEYBOARD ITSELF, and the folder is weighed AFTER
# it is up. Reported as ten seconds before the description field would
# focus: the weigh ran in the frame that opened the panel, so the panel
# was on screen and the frame loop was not -- which from the outside is
# indistinguishable from a dialog ignoring taps.
#
# Driven through _chose_upload directly, because the ORDER is the whole
# point and any spin() in between would hide it.
app._chose_upload("app_folder")
check("the upload dialog focuses its field on open",
      app.focused is app.u_desc, str(app.focused))
check("...WITHOUT having walked the tree first",
      app.u_size == 0 and app.u_weigh is not None,
      "%s %s" % (app.u_size, app.u_weigh))
app.u_desc.text = ""
for ch in "typed straight in":
    surfer._key(surfer.KEY_TEXT, ch, False)
check("...so typing lands with no tap at all",
      settle(lambda: app.u_desc.text == "typed straight in"),
      repr(app.u_desc.text))
check("...and the weigh landed a frame later", app.u_size > 0,
      str(app.u_size))

# ---- the confirm draws ON TOP of the dialog that asked -----------------
# Nodes draw in the ORDER THEY WERE ADDED, and `hidden` does not change
# that — so the confirm, built before the upload dialog, came up behind
# it and the question about the upload was covered by the upload.
# Reported from a Tulip as "the replace-this-upload confirmation pops up
# behind the edit-this-description popup".
#
# Read the FRAMEBUFFER, because this is precisely the failure a
# screenshot assertion misses by being about the wrong pixel: both
# panels are open and both are "not hidden" either way. The confirm's
# top-left corner sits inside the upload panel, so if the confirm is on
# top that pixel CHANGES when it opens, and if it is behind it does not.
# Colour is compared against itself rather than a constant — the
# framebuffer is RGB565 and a named colour does not survive the round
# trip exactly.
_CX, _CY = 260, 200                      # the confirm panel's own corner
surfer.tick(); ui.tick()
_before = bytes(surfer.fb_read(_CX, _CY, 1, 1))
app.ask_confirm("this will replace your thing (1 KB)", lambda: None)
surfer.tick(); ui.tick()
_after = bytes(surfer.fb_read(_CX, _CY, 1, 1))
check("a confirm over the upload dialog is drawn ON TOP of it",
      _before != _after, "%r stayed %r" % (_before, _after))
check("...and both are open at once, which is why it has to be",
      app.confirm_open and app.upload_open,
      "confirm=%s upload=%s" % (app.confirm_open, app.upload_open))
app._ask("confirm_no")
surfer.tick(); ui.tick(); app.frame()
# ---- THE REPORTED BUG, exactly as it was hit ---------------------------
# `cd("brick_em")` at the prompt, THEN open World, THEN tap upload. The
# picker opens where you are standing, and World used to pass that as the
# floor as well — so the app folder read as the root of everything: no
# `..` to leave by, and `send this folder` dead because `root_ok` took it
# for the whole drawer. Both halves of the dialog, from one line.
#
# It has to be driven in this order to mean anything. Descending INTO the
# folder through the dialog (just above) is a different code path — the
# floor was already decided when the picker opened.
_was = os.getcwd()
os.chdir("app_folder")
app.open_picker("what would you like to send?", app._chose_upload)
spin(2)
check("opened from INSIDE an app folder, the folder is sendable",
      ui.pick_ok_label() == "send this folder", repr(ui.pick_ok_label()))
check("...and there is a way back up to the drawer",
      ".." in [r[0] for r in ui.pick_rows()], str(ui.pick_rows()))
_r2 = ui.pick_rows()
_x2, _y2, _w2, _h2, _vx2, _vy2, _rh2 = ui.pick_layout()
_ui2 = [r[0] for r in _r2].index("..")
surfer._touch(_vx2 + 60, _vy2 + _ui2 * _rh2 + _rh2 // 2, surfer.TOUCH_DOWN)
surfer._touch(_vx2 + 60, _vy2 + _ui2 * _rh2 + _rh2 // 2, surfer.TOUCH_UP)
surfer.tick(); ui.tick(); app.frame()
check("...which really does land on the drawer",
      ui.pick_path().rstrip("/") == _was.rstrip("/"), ui.pick_path())
check("...where the whole drawer is refused again",
      ui.pick_ok_label() == "", repr(ui.pick_ok_label()))
ui.dismiss_pick()
os.chdir(_was)

# ---- the button says WHICH THING it will send --------------------------
# Four rules, none of which a screenshot shows, and every one of them
# reported: one legend for two acts, no way to unpick a file, "send this
# folder" offered at home, and a size nobody counted until the upload
# had already failed.
app.open_picker("what would you like to send?", app._chose_upload)
spin(2)
check("at HOME the folder cannot be sent", ui.pick_ok_label() == "",
      repr(ui.pick_ok_label()))
check("...and there is nothing above home to climb to",
      ".." not in [r[0] for r in ui.pick_rows()], str(ui.pick_rows()))
_rows = ui.pick_rows()
_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
_i = [r[0] for r in _rows].index("app_folder")
surfer._touch(_vx + 60, _vy + _i * _rh + _rh // 2, surfer.TOUCH_DOWN)
surfer._touch(_vx + 60, _vy + _i * _rh + _rh // 2, surfer.TOUCH_UP)
surfer.tick(); ui.tick(); app.frame()
check("...but inside one it offers the FOLDER",
      ui.pick_ok_label() == "send this folder", repr(ui.pick_ok_label()))
check("...with a way back out of it",
      ".." in [r[0] for r in ui.pick_rows()], str(ui.pick_rows()))
_rows = ui.pick_rows()
_fi = [r[0] for r in _rows].index("inside.txt")
def _tap_file():
    surfer._touch(_vx + 60, _vy + _fi * _rh + _rh // 2, surfer.TOUCH_DOWN)
    surfer._touch(_vx + 60, _vy + _fi * _rh + _rh // 2, surfer.TOUCH_UP)
    surfer.tick(); ui.tick(); app.frame()
_tap_file()
check("...picking a file makes it the FILE",
      ui.pick_ok_label() == "send this file", repr(ui.pick_ok_label()))
# THE ONE THERE WAS NO WAY BACK FROM. Tapping it again unpicks it.
_tap_file()
check("...and tapping it again goes back to the folder",
      ui.pick_ok_label() == "send this folder", repr(ui.pick_ok_label()))
ui.dismiss_pick()
spin(2)

app.upload_path = "app_folder"
app.u_size, app.u_files = app._weigh("app_folder")
app.u_desc.text = "a folder from the app"
app.do_send()
spin(60)
app.refresh()
settle(lambda: any(i["kind"] == "folder" for i in app.items))
fid = [i for i in app.items if i["kind"] == "folder"]
check("the folder went up as a folder", bool(fid), str(app.items))

# ...AND ONE OVER THE CEILING IS REFUSED BEFORE A BYTE GOES OUT. The tar
# is built in memory, so an oversized folder fails on THIS machine and
# after the wait — which reads as a broken upload rather than a full one.
_was = app.u_size
app.upload_path = "app_folder"      # the successful send above cleared it
app.u_size = app.MAX_SEND + 1
app.unote("")
app.do_send()
check("an oversized upload is refused before sending",
      "limit" in app.u_note_text, repr(app.u_note_text))
app.u_size = _was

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

# ---- download AND RUN ---------------------------------------------------
# Almost everything on this board is an app, so the two-tap version of
# the commonest intention is worth a button. What is worth testing is
# not the launch -- `ui.start` is the launcher's own route and has its
# own tests -- but that the INTENT survives the overwrite question,
# which is where a flag like this quietly gets dropped.
app._ask("detail", [i["kind"] for i in app.items].index("folder"))
spin(3)
app._ask("download_run")
check("download-and-run asks about the copy already here",
      settle(lambda: app.confirm_open), "no confirm")
app._ask("confirm_yes")
# The OUTCOME, not the flag: `frame()` consumes `todo` on the very next
# pass, so a settle() on it races the thing it is watching.
#
# `app_folder` here has no main.py, which is the case that would have
# gone silent: MicroPython imports a directory with no __init__.py
# without importing, running or raising anything, so `ui.start` returns
# happily having done nothing at all.
check("...and after answering, the run really was attempted",
      settle(lambda: "not an app" in app.d_note_text),
      repr(app.d_note_text))
check("...and it stayed on world rather than half-starting something",
      ui.current().name == "world", ui.current().name)
spin(2)

# ---- a big download says how far it is, and holds its popup open -------
class _Slow:
    """A request that moves when the test says."""
    ok, status, error, into, data = True, 200, None, None, None
    at, cancelled = 0, False

    def progress(self):
        return self.at, 9 * 1048576 + 104858

    def cancel(self):
        self.cancelled = True


_slow, _fetch, _save = _Slow(), worldnet.fetch, worldnet.save
_done = []


def _slow_fetch(item_id, done=None, **k):
    _done.append(done)
    return _slow


worldnet.fetch = _slow_fetch
worldnet.save = lambda *a, **k: (True, "expanded it")
app.do_download(True)
spin(2)
check("before the first byte it says how big",
      app.d_note_text == "downloading 9.1 MB ...", app.d_note_text)
_slow.at = 1258292
spin(2)
check("then how far", app.d_note_text == "downloading 1.2 of 9.1 MB",
      app.d_note_text)
app._ask("close_detail")
spin(2)
check("close does nothing meanwhile", app.detail_open)
app._ask("download")
spin(2)
check("nor does a second download", len(_done) == 1, str(len(_done)))
_done[0](_slow)
check("a folder says it is unpacking before it does",
      app.d_note_text == "unpacking ...", app.d_note_text)
spin(5)
check("...then that it is done", app.d_note_text == "expanded it",
      app.d_note_text)
app.do_download(True)
_slow.ok, _slow.error = False, "timed out"
_done[1](_slow)
spin(2)
check("a failure says so", app.d_note_text.startswith("could not"),
      app.d_note_text)
_slow.ok, _slow.error = True, None
app.do_download(True)
app.closing()
check("quitting cancels it", _slow.cancelled)
worldnet.fetch, worldnet.save = _fetch, _save
for _b in (app.d_dl, app.d_run, app.d_close):
    _b.node.hidden = False
app._ask("close_detail")
spin(2)
check("and the popup closes again", not app.detail_open)

# ---- an exclusive app goes up with its icon and a picture of its screen -
app._chose_upload("probe.tx")
check("a .tx is known for what it is before it is sent",
      app.u_tx and not app.u_app and "exclusive app" in app.u_img_text,
      app.u_img_text)
app.do_send()
_tx = lambda: [i for i in app.items if i["name"] == "probe.tx"]


def _tx_up():
    if app.todo == ("uploaded", None) or not _tx():
        return False
    return _tx()[0]["id"] in app.icons


check("...and lands with an icon, a screenshot and no `app` tag",
      settle(_tx_up) and _tx()[0]["icon"] and _tx()[0]["shot"]
      and not _tx()[0]["app"] and app._row_tag(_tx()[0]) == "tx",
      str(_tx()))
app.open_detail(app.items.index(_tx()[0]))
check("...which the detail panel draws",
      settle(lambda: app.detail_shot()[0] == _tx()[0]["id"]),
      str(app.detail_shot()))
app.close_detail()

# ---- uploading it AGAIN asks before it replaces -------------------------
# The board shows one row per (name, owner) and the second upload really
# does replace the first, so this is the question that must not be
# skipped: the board is the only copy some of this has.
app.upload_path = "app_folder"
app.u_size, app.u_files = app._weigh("app_folder")
app.u_desc.text = "the second time"
app.do_send()
check("uploading a name I already have ASKS first",
      settle(lambda: app.confirm_open), "no confirm")
check("...and says what it will replace",
      "replace your app_folder" in app.c_text_text, repr(app.c_text_text))
check("...over buttons that say what they DO",
      app.c_labels == ("replace", "cancel"), str(app.c_labels))
check("...and has NOT sent anything yet", app.pending is None,
      str(app.pending))
app._ask("confirm_yes")
check("...then replaces when told to",
      settle(lambda: app.todo == ("uploaded", None) or not app.confirm_open),
      "")
spin(40)
app.refresh()
settle(lambda: any(i["kind"] == "folder" for i in app.items))
_folders = [i for i in app.items if i["name"] == "app_folder"]
check("...leaving ONE row, not two", len(_folders) == 1, str(len(_folders)))
check("...the newer one", _folders and _folders[0]["descr"] == "the second time",
      str(_folders[:1]))


# ---- A REAL APP, REALLY RUN, REALLY PHOTOGRAPHED ------------------------
#
# The one test in the tree that closes this loop, and it has to be here:
# `world_drive.py` has no screen (so nothing can be run or composed) and
# `test_world_api.py` has no MicroPython at all. Everything below is the
# difference between "the protocol carries a flag and a PNG" and "the
# machine works out what somebody's folder IS".
import appshot                                            # noqa: E402

os.mkdir("shooter")
with open("shooter/main.py", "w") as f:
    f.write("import surfer, ui\n"
            "\n"
            "class Shooter(ui.App):\n"
            "    def build(self):\n"
            "        self.ui.add(surfer.rect(0, 0, ui.W, ui.APP_H,\n"
            "                                surfer.rgb(20, 30, 90)))\n"
            "        self.n = 0\n"
            "\n"
            "    def frame(self):\n"
            "        self.n += 1\n"
            "        return True\n"
            "\n"
            "Shooter().present()\n")
# ...and a folder that is NOT one, to prove the predicate says no. A
# `main.py` with no UIScreen in it is the honest negative — a folder
# with no main.py at all is refused a step earlier and would pass this
# for the wrong reason.
os.mkdir("notapp")
with open("notapp/main.py", "w") as f:
    f.write("print('I am a script, not an app')\n")

check("a folder with a UIScreen in it looks like an app",
      appshot.looks_like_app("shooter"))
check("...a folder whose main.py declares nothing does not",
      not appshot.looks_like_app("notapp"))
check("...and a plain FILE is not a folder app either",
      not appshot.looks_like_app("wt_upload.bin")
      if worldnet._exists("wt_upload.bin") else
      not appshot.looks_like_app("shooter/main.py"))

# RUNNING IT IS THE OTHER HALF, and what it must leave behind is
# NOTHING. `ui.smoke` sweeps what the launch made — a UIScreen registers
# itself when it is CONSTRUCTED, so an app that crashed halfway through
# building has already taken a task-bar slot that nothing else will ever
# collect.
_before = list(ui.apps())
_png, _note = appshot.shoot("shooter")
check("running it comes back with a picture", _png is not None, _note)
check("...which is a PNG", bool(_png) and _png[:8] == b"\x89PNG\r\n\x1a\n")
check("...and world is back on screen afterwards",
      ui.current() is app.ui, ui.current().name)
check("...leaving no app behind in the task bar",
      list(ui.apps()) == _before,
      str([s.name for s in ui.apps()]))

# THE CAPTURE IS THE APP AREA, NOT THE SCREEN. `ui.APP_H` rows, so the
# task bar is not in it — and the scaling is a CEILING, so a picture
# that already fits comes back at its own size rather than blown up.
_img = surfer.image(_png)
check("...at the app area's OWN size, full res and no thumbnail",
      (_img.w, _img.h) == (ui.W, ui.APP_H),
      "%dx%d, wanted %dx%d" % (_img.w, _img.h, ui.W, ui.APP_H))
_img.destroy()
# ...and a caller that DOES want a thumbnail gets one, scaled down and
# never up. The ceiling came off the default; it did not come off the
# call.
_small = surfer.image(appshot.capture(max_w=160, max_h=160))
check("...while a ceiling still scales it down",
      _small.w <= 160 and _small.h <= 160 and _small.w > 1,
      "%dx%d" % (_small.w, _small.h))
_small.destroy()
_huge = surfer.image(appshot.capture(max_w=ui.W * 4, max_h=ui.APP_H * 4))
check("...and a ceiling above life never blows it up",
      (_huge.w, _huge.h) == (ui.W, ui.APP_H), "%dx%d" % (_huge.w, _huge.h))
_huge.destroy()

# AN APP THAT WILL NOT RUN IS STILL AN APP. The upload is what was
# asked for and the picture was a bonus, so this reports a sentence and
# never raises — and, just as important, leaves nothing running.
os.mkdir("boom")
with open("boom/main.py", "w") as f:
    f.write("import ui\n"
            "class Boom(ui.App):\n"
            "    def build(self):\n"
            "        raise ValueError('nope')\n"
            "Boom().present()\n")
check("a broken app still LOOKS like one", appshot.looks_like_app("boom"))
_bp, _bnote = appshot.shoot("boom")
check("...but running it gives no picture, and says why",
      _bp is None and "did not run" in _bnote, repr(_bnote))
check("...and it left nothing running either",
      list(ui.apps()) == _before, str([s.name for s in ui.apps()]))

# ---- ...and that is what the upload panel does on its own ---------------
app._chose_upload("shooter")
spin(2)
check("the panel says the folder is an app", app.u_app)
check("...and warns that it is about to be run",
      "run once for a picture" in app.u_img_text, repr(app.u_img_text))
app.u_desc.text = "a real app"
app.do_send()
spin(90)
check("...and the send took a picture on the way out",
      settle(lambda: app.u_shot is not None or app.todo == ("uploaded", None)
             or not app.upload_open),
      repr(app.u_note_text))
app.refresh()
settle(lambda: any(i["name"] == "shooter" for i in app.items))
_shot_rows = [i for i in app.items if i["name"] == "shooter"]
check("the app is on the board", bool(_shot_rows), str(len(app.items)))
check("...tagged as an app", _shot_rows and _shot_rows[0]["app"] is True,
      str(_shot_rows[:1]))
check("...with a picture the board can serve",
      _shot_rows and _shot_rows[0]["shot"] is True, str(_shot_rows[:1]))

# THE PILL, asked of the app rather than of a screenshot: a surfer node
# is write-only from Python, so the decision has to be reported or a
# test can only prove that SOMETHING was added to the row.
check("...and the row draws an `app` pill",
      app._row_tag(_shot_rows[0]) == "app", repr(app._row_tag(_shot_rows[0])))
_plain = [i for i in app.items if i["name"] == "app_folder"]
check("...while an ordinary folder draws none",
      _plain and app._row_tag(_plain[0]) is None,
      repr(_plain and app._row_tag(_plain[0])))

# ---- ...and the detail view shows it ------------------------------------
_idx = [i["name"] for i in app.items].index("shooter")
app._ask("detail", _idx)
spin(3)
check("the detail view opens on the app", app.detail_open)
check("...in the TALLER panel, the one with room for a picture",
      app.detail_has_shot)
check("...saying `app` rather than `folder`",
      app.d_meta_text.startswith("app"), repr(app.d_meta_text))
check("...and it says it is fetching the picture rather than nothing",
      app.detail_shot()[1].startswith("loading"), repr(app.detail_shot()))
check("...and the picture arrives and is drawn",
      settle(lambda: app.detail_shot()[0] == _shot_rows[0]["id"], 600),
      repr(app.detail_shot()))
app._ask("close_detail")
spin(2)

# ...AND AN ORDINARY ITEM GETS THE SHORT PANEL BACK. One panel sized for
# a picture would be a 180-row hole in every row that is not an app, on
# a machine whose whole app area is 546 rows — which is why this is
# rebuilt rather than built once, and why the rebuild has to go BOTH
# ways.
_pidx = [i["name"] for i in app.items].index("app_folder")
app._ask("detail", _pidx)
spin(3)
check("an ordinary item goes back to the short panel",
      app.detail_open and not app.detail_has_shot)
check("...with nothing in the picture area", app.detail_shot() == (None, ""),
      repr(app.detail_shot()))
app._ask("close_detail")
spin(2)

# ---- "made on a newer Tulip" ------------------------------------------
# The warning compares the item's built_on against THIS machine's
# VERSION. EVERY case here is driven by standing in for built_on() — a
# test that waits for a real newer firmware to exist is not a test, and
# the no-version machine stopped being this driver's own state the day
# `make mac` grew $(BUILD_INFO): build/gen is on this driver's path, so
# a built checkout HAS a version, and asserting it hasn't failed on
# every tree that had ever built.
_real_built_on = worldnet.built_on
try:
    # A machine with no version of its own must say NOTHING, whatever
    # the item claims — a wrong warning teaches people to ignore the
    # real one.
    worldnet.built_on = lambda: ""
    app.items[_pidx]["built_on"] = "20991231-0"
    app.open_detail(_pidx)
    check("a machine with no version warns about nothing, "
          "whatever the item claims",
          app.d_newer_text == "", repr(app.d_newer_text))
    app.close_detail()
    worldnet.built_on = lambda: "20260101-0"
    app.items[_pidx]["built_on"] = "20991231-0"
    app.open_detail(_pidx)
    check("an item made on a newer Tulip warns",
          "newer" in app.d_newer_text, repr(app.d_newer_text))
    app.close_detail()
    app.items[_pidx]["built_on"] = "20250101-0"
    app.open_detail(_pidx)
    check("...an older one does not", app.d_newer_text == "",
          repr(app.d_newer_text))
    app.close_detail()
    # The two-digit trap the tuple compare exists for: as STRINGS,
    # "20260101-10" < "20260101-2", and the warning would go missing on
    # every tenth build of a day.
    worldnet.built_on = lambda: "20260101-2"
    app.items[_pidx]["built_on"] = "20260101-10"
    app.open_detail(_pidx)
    check("...and build ten of a day is newer than build two",
          "newer" in app.d_newer_text, repr(app.d_newer_text))
    app.close_detail()
    app.items[_pidx]["built_on"] = ""
    app.open_detail(_pidx)
    check("...and an untagged item stays silent", app.d_newer_text == "",
          repr(app.d_newer_text))
    app.close_detail()
finally:
    worldnet.built_on = _real_built_on
    app.items[_pidx]["built_on"] = ""
spin(2)


# ---- DELETE ASKS IN THE RIGHT WORDS -------------------------------------
#
# Reported from a Tulip, and it is two faults in one dialog: the
# question said "off the board" — on a machine that IS a board — and
# the buttons said `replace` and `keep`, because this call site was the
# one that never passed a pair and inherited the OVERWRITE default.
# `replace` is not an answer to "delete this?".
#
# Asserted on the app's own mirrors, since a surfer label and a button
# legend are both write-only from Python.
_didx = [i["name"] for i in app.items].index("shooter")
app._ask("detail", _didx)
spin(3)
app._ask("delete")
spin(3)
check("delete asks before it destroys", app.confirm_open)
check("...naming TULIP WORLD rather than 'the board'",
      "TULIP WORLD" in app.c_text_text and "the board" not in app.c_text_text,
      repr(app.c_text_text))
check("...saying it goes for everybody, not just this Tulip",
      "everybody" in app.c_text_text, repr(app.c_text_text))
check("...over buttons that are answers to THAT question",
      app.c_labels == ("delete", "cancel"), str(app.c_labels))
# THE WHOLE QUESTION HAS TO FIT, which is why there are two lines now:
# it was ONE label cut at 60 characters, and that was a ceiling on what
# a confirm could afford to say. Compared against what was ASKED, so a
# question that grows past the panel fails here rather than on a Tulip.
check("...and the whole question reached the screen, not just line one",
      " ".join(app.c_lines_text).split() == app.c_text_text.split(),
      repr(app.c_lines_text))
# ...and `cancel` really cancels: the item is still there afterwards.
app._ask("confirm_no")
spin(4)
_before_del = len(app.items)
app.refresh()
settle(lambda: app.items)
check("...and cancelling leaves it on the board",
      any(i["name"] == "shooter" for i in app.items), str(_before_del))
app._ask("close_detail")
spin(2)

# ---- surfer.textarea, the multiline field ------------------------------
#
# surfer's textinput is ONE LINE, so `about` needed a widget. This was a
# textgrid with a caret painted into it by hand in Python — monospaced
# by construction, re-wrapped on every keystroke, and a second opinion
# about where a word breaks. The real one wraps with the same layout
# walker every label uses, so it is proportional and kerned.
_ta = surfer.textarea(0, 0, 200, 3, 0xffff, ui.FONT_SMALL)
_ta.focus(True)
for _ch in "hello there world":
    _ta.key((surfer.KEY_TEXT, _ch, False, False))
check("a textarea takes typing", _ta.text == "hello there world",
      repr(_ta.text))
check("...and it is five lines of the FACE, not of pixels",
      _ta.rows == 3 and _ta.h > 0, "%d rows, %dpx" % (_ta.rows, _ta.h))
_ta.key((surfer.KEY_BACKSPACE, "", False, False))
check("backspace takes one off", _ta.text == "hello there worl")
# ENTER IS A NEW LINE HERE AND THE CALLER'S IN A ONE-LINE FIELD, which
# is the one behaviour a textarea cannot leave to its caller.
_took = _ta.key((surfer.KEY_ENTER, "", False, False))
check("enter starts a line in a textarea", _took and "\n" in _ta.text,
      repr(_ta.text))
_ti = surfer.textinput(0, 0, 200, 0xffff, ui.FONT_SMALL)
check("...and is still the caller's in a one-line field",
      _ti.key((surfer.KEY_ENTER, "", False, False)) is False)
check("a one-line field says it has no rows", _ti.rows == 0)
# IT WRAPS, and `lines` is what the TEXT takes rather than what the box
# shows — which is how anything asks "is there more than fits".
_ta.text = "one two three four five six seven eight nine ten eleven twelve"
check("a long line wraps to more lines than one", _ta.lines > 1,
      str(_ta.lines))
check("...and a short one does not", surfer.textarea(
    0, 0, 200, 3, 0xffff, ui.FONT_SMALL).lines == 1)

# ---- ...AND WHO SOMEBODY IS ---------------------------------------------
_r = worldnet.set_about("i make drum machines\nfind me at the bench")
settle(lambda: _r.done())
check("the account takes a blurb", _r.ok, worldnet.why(_r))

# THROUGH A REAL TAP on the owner's name in a row — its own group over
# the row's, since a hit walks UP and the row's handler is its ancestor.
# A handler on the label would look identical in a screenshot and be
# dead everywhere but the letters.
app.tabs.value = 0
spin(3)
app.refresh()
settle(lambda: app.items)
surfer._touch(world.W - 120, world.TAB_H + 50 + world.ROW_H // 2,
              surfer.TOUCH_DOWN, 0)
surfer._touch(world.W - 120, world.TAB_H + 50 + world.ROW_H // 2,
              surfer.TOUCH_UP, 0)
spin(4)
check("tapping an owner's name opens their card", app.who_open,
      str(app.todo))
check("...naming them", app.who_name == "appdriver", app.who_name)
check("...and it does NOT open the item, which the row's own tap does",
      not app.detail_open)
check("...and the blurb arrives",
      settle(lambda: "drum machines" in app.k_about_text),
      repr(app.k_about_text))
check("...with how long they have been here and what they have up",
      "thing" in app.k_meta_text, repr(app.k_meta_text))
# THE ONE THING THIS CARD MUST NEVER SHOW.
check("...AND NO E-MAIL ANYWHERE ON IT",
      "@" not in app.k_about_text and "@" not in app.k_meta_text,
      repr(app.k_meta_text))
# THE COUNT IS A BUTTON, and tapping it searches for their things —
# through a REAL tap, since the handler is on a group inside the card
# and one on the label would be dead on the gaps between the words.
check("...saying how many things they have up",
      "thing" in app.k_meta_text, repr(app.k_meta_text))
_mx, _my = world._panel(600, 360)[0] + 60, world._panel(600, 360)[1] + 58
surfer._touch(_mx, _my, surfer.TOUCH_DOWN, 0)
surfer._touch(_mx, _my, surfer.TOUCH_UP, 0)
spin(4)
check("tapping the count runs a search for their things",
      app.q.text == "from:appdriver", repr(app.q.text))
check("...IN THE BOX, so it can be read, edited and cleared",
      app.focused is app.q and not app.who_open)
check("...on the files tab, whichever one you came from",
      app.tabs.value == 0, str(app.tabs.value))
check("...and the board comes back with only their things",
      settle(lambda: app.items and
             all(i["owner"] == "appdriver" for i in app.items)),
      str([i["owner"] for i in app.items[:4]]))
app.q.text = ""
app.refresh()
settle(lambda: len(app.items) > len([i for i in app.items
                                     if i["owner"] == "appdriver"]) or True)
spin(4)

app._ask("close_who")
spin(2)
check("...and it closes", not app.who_open)

# ...and from the CHAT, where the name is a column of a textgrid and the
# same handler is already a scroll — so a tap has to be a release that
# went nowhere, or scrolling past a name opens that person's card.
app.tabs.value = 1
spin(3)
app.chat_scroll = 0
app._draw_chat()
_who_row = 0
for _r2 in range(min(world.CHAT_ROWS, len(app.chat_lines))):
    if app.chat_whos[max(0, len(app.chat_lines) - world.CHAT_ROWS) + _r2]:
        _who_row = _r2
        break
_ty = world.TAB_H + 10 + _who_row * world._cell.cell_h + 2
surfer._touch(20, _ty, surfer.TOUCH_DOWN, 0)
surfer._touch(20, _ty, surfer.TOUCH_UP, 0)
spin(4)
check("tapping a name in the chat opens the same card", app.who_open,
      str(app.todo))
app._ask("close_who")
spin(2)
# ...while a DRAG over the same name scrolls and opens nothing.
surfer._touch(20, _ty, surfer.TOUCH_DOWN, 0)
surfer._touch(20, _ty + world._cell.cell_h * 3, surfer.TOUCH_MOVE, 0)
surfer._touch(20, _ty + world._cell.cell_h * 3, surfer.TOUCH_UP, 0)
spin(4)
check("...but a DRAG over a name scrolls instead of opening it",
      not app.who_open, str(app.who_name))
app.chat_scroll = 0
app._draw_chat()
app.tabs.value = 0
spin(2)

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

# ---- THE ROOM SAYS HOW LONG AGO, AND KEEPS SAYING IT ------------------
#
# The age is the one thing on a chat line that changes when nothing
# else does, so it is RENDERED ON EVERY DRAW rather than kept from when
# the message arrived. That is the whole reason `chat_msgs` exists
# beside `chat_lines`: the old code appended finished strings, so every
# line in a room left open said "just now" for ever.
# ---- THE THREE COLUMNS ARE THREE COLOURS ------------------------------
#
# Read out of the FRAMEBUFFER, because this is the one thing about a
# textgrid that the app's own mirrors cannot answer: `chat_lines` is
# the same string whichever colour it was painted, and `set_cells` takes
# one colour per call — so a name drawn in the body's ink and a name
# drawn in purple are identical everywhere except on the glass.
app.tabs.value = 1
spin(3)


def _has(x0, x1, y0, y1, rgb, slack=24):
    """Is anything in this box near that colour? RGB565 rounds, and the
    face is antialiased, so an exact match would only ever find the
    solid middle of a stroke."""
    raw = surfer.fb_read(x0, y0, x1 - x0, y1 - y0)
    for i in range(0, len(raw), 3):
        if (abs(raw[i] - rgb[0]) <= slack and abs(raw[i + 1] - rgb[1]) <= slack
                and abs(raw[i + 2] - rgb[2]) <= slack):
            return True
    return False


def _rgb(c):
    """A surfer.rgb() value back to (r, g, b), the way fb_read reports it.
    The colours come FROM the app rather than being written down here: a
    retheme must not turn this into a test of the old palette, which is
    how all three of these went red when the app went dark."""
    return ((c >> 8) & 0xf8, (c >> 3) & 0xfc, (c << 3) & 0xf8)


_gx, _gy = world.CHAT_X, world.TAB_H + world.CHAT_Y
_cw, _ch = world._cell.cell_w, world._cell.cell_h
_rows = _gy + _ch * min(6, world.CHAT_ROWS)
check("the name column is drawn in its own colour",
      _has(_gx, _gx + _cw * world.World.CHAT_NAME_W, _gy, _rows,
           _rgb(world.C_WHO)))
check("...and the age column in its own",
      _has(_gx + _cw * (world.CHAT_COLS - world.CHAT_AGE_W),
           _gx + _cw * world.CHAT_COLS, _gy, _rows, _rgb(world.C_AGE)))
check("...while the message between them stays the body ink",
      _has(_gx + _cw * world.World.CHAT_NAME_W,
           _gx + _cw * (world.CHAT_COLS - world.CHAT_AGE_W), _gy, _rows,
           _rgb(world.C_INK)))
# ...and the purple really is only in the name column.
check("...and the name colour does not leak into the message",
      not _has(_gx + _cw * (world.World.CHAT_NAME_W + 2),
               _gx + _cw * (world.CHAT_COLS - world.CHAT_AGE_W), _gy, _rows,
               _rgb(world.C_WHO), slack=10))
app.tabs.value = 0
spin(2)

check("a message carries when it was said",
      any("ago" in l or "just now" in l for l in app.chat_lines),
      repr(app.chat_lines[-1:]))
# Wind ONE message's timestamp back an hour and redraw: the line has to
# follow. Reading a real clock would mean sleeping for a minute.
_msg = app.chat_msgs[-1]
_msg["ts"] = _msg["ts"] - 3600 * 1000
app._draw_chat()
check("...and the age is recomputed, not frozen when it arrived",
      any("hour" in l for l in app.chat_lines), repr(app.chat_lines[-1:]))
_msg["ts"] = _msg["ts"] + 3600 * 1000
app._draw_chat()

# ---- ...AND IT SCROLLS BACK ------------------------------------------
for _i in range(world.CHAT_ROWS * 2):
    app.chat_msgs.append({"id": 90000 + _i, "who": "filler",
                          "text": "line %d" % _i, "ts": 0})
app._draw_chat()
_live = list(app.chat_lines[-world.CHAT_ROWS:])
check("there is more room than screen now",
      len(app.chat_lines) > world.CHAT_ROWS, str(len(app.chat_lines)))
# THROUGH A REAL DRAG on the grid, not by setting the offset: the
# handler is on the textgrid node and a scroll nobody's finger can
# reach looks identical in a screenshot.
# ON THE CHAT TAB, or the grid is on a hidden page and no finger can
# reach it — which is exactly what a scroll handler nobody can touch
# looks like, and it passed every assertion above.
app.tabs.value = 1
spin(3)
_gy = world.TAB_H + 10 + world.CHAT_ROWS * world._cell.cell_h // 2
surfer._touch(300, _gy, surfer.TOUCH_DOWN, 0)
surfer._touch(300, _gy + world._cell.cell_h * 5, surfer.TOUCH_MOVE, 0)
surfer._touch(300, _gy + world._cell.cell_h * 5, surfer.TOUCH_UP, 0)
spin(3)
check("a drag DOWN on the transcript looks back", app.chat_scroll == 5,
      str(app.chat_scroll))
check("...and the window really moved", app.chat_lines[-world.CHAT_ROWS:]
      == _live and app._drag_y is None)
# ...and it cannot be dragged past the top, however far the finger goes.
# 200 cells, not 9999: a surfer coordinate is an int16, so `cell_h *
# 9999` is 220,000 and wraps NEGATIVE — the drag then goes the other
# way and the test failed reporting a scroll of 0, which looks exactly
# like a clamp that clamped to the wrong end.
_far = world._cell.cell_h * 200
surfer._touch(300, _gy, surfer.TOUCH_DOWN, 0)
surfer._touch(300, _gy + _far, surfer.TOUCH_MOVE, 0)
surfer._touch(300, _gy + _far, surfer.TOUCH_UP, 0)
spin(3)
check("...and it stops at the oldest line it has",
      app.chat_scroll == len(app.chat_lines) - world.CHAT_ROWS,
      "%d of %d" % (app.chat_scroll, len(app.chat_lines)))
# SAYING SOMETHING SNAPS TO LIVE — the console's rule.
app.say_in.text = "back to the bottom"
app.do_say()
check("...and saying something snaps back to live", app.chat_scroll == 0,
      str(app.chat_scroll))
# THE ROOM IS BOUNDED. Four screens, not the whole history.
for _i in range(world.CHAT_ROWS * 8):
    app.chat_msgs.append({"id": 91000 + _i, "who": "filler",
                          "text": "flood %d" % _i, "ts": 0})
app._draw_chat()
check("...and it keeps about four screens, not everything",
      len(app.chat_lines) == world.CHAT_ROWS * world.CHAT_SCREENS,
      "%d lines, %d rows a screen"
      % (len(app.chat_lines), world.CHAT_ROWS))

# ---- kv, through the APP'S OWN SURFACE ----------------------------------
# `self.ui.kv_set` / `kv_get` are the whole game-facing API: the app name
# never crosses it, which is the namespacing WORKING rather than being
# remembered. Driven here because this is the one test with a real screen
# and a real service at once.
_kerr = []
app.ui.kv_set("high_scores", {"appdriver": 5}, done=lambda e: _kerr.append(e))
check("self.ui.kv_set lands", settle(lambda: _kerr) and _kerr[0] is None,
      str(_kerr))
_kval = []
app.ui.kv_get("high_scores", done=lambda v, e: _kval.append((v, e)))
check("self.ui.kv_get reads it back",
      settle(lambda: _kval) and _kval[0] == ({"appdriver": 5}, None),
      str(_kval))
_other = []
worldnet.kv_get("some_other_app", "high_scores",
                done=lambda v, e: _other.append((v, e)))
check("...and it went in under THIS app's name, nobody else's",
      settle(lambda: _other) and _other[0] == (None, None), str(_other))
_named = []
worldnet.kv_get("world", "high_scores",
                done=lambda v, e: _named.append((v, e)))
check("...spelled out: the key sits under the screen's app name",
      settle(lambda: _named) and _named[0] == ({"appdriver": 5}, None),
      str(_named))

# ---- signed out, the app OFFERS the trip to settings --------------------
# The dialog went; what is left is a question in the app's own confirm
# ("sure"/"nah") and a door: ui.world_login() starts settings on its
# World tab. The line someone typed STAYS IN THE BOX either way —
# switching apps must not eat a half-written message.
worldnet.logout()
app.say_in.text = "hello unsigned"
app.do_say()
check("saying while signed out ASKS instead of failing",
      app.confirm_open and "sign in" in app.c_text_text,
      repr(app.c_text_text))
check("...in the offer's own words", app.c_labels == ("sure", "nah"),
      str(app.c_labels))
check("...with the line still in the box",
      app.say_in.text == "hello unsigned", repr(app.say_in.text))
app._ask("confirm_no")
spin(3)
check("nah stays in world", ui.current().name == "world",
      ui.current().name)

app.do_say()
check("asking again still asks", settle(lambda: app.confirm_open), "")
app._ask("confirm_yes")
check("sure lands on the settings app",
      settle(lambda: ui.current().name == "settings"), ui.current().name)
import settings as settings_mod                     # noqa: E402
s = ui.current().owner
check("...open on its World tab",
      s.tabs.value == settings_mod.PAGE_INDEX["world"],
      str(s.tabs.value))

# ---- and sign in FROM settings, the way a person would ------------------
s.w_name.text = "appdriver"
s.w_pw.text = "a-good-password"
s.w_do_login(None)
check("settings signs the machine in",
      settle(lambda: worldnet.whoami() == "appdriver"), worldnet.whoami())
check("...and says so", s.w_note_text == "", repr(s.w_note_text))

# ---- ...AND THE BLURB IS THERE WHEN THE TAB IS ------------------------
# The account already has one (set through worldnet far above). It lives
# on the ACCOUNT rather than in prefs — so a second Tulip signing in has
# to see what was written on the first — which means the box is filled
# from the server and cannot be filled from anything local.
check("signing in fills the about box from the server",
      settle(lambda: "drum machines" in (s.w_about.text or "")),
      repr(s.w_about.text))
s.w_about.text = "wiped locally"
s._world_show()
check("...and showing the tab again re-reads it",
      settle(lambda: "drum machines" in (s.w_about.text or "")),
      repr(s.w_about.text))

# ...AND THE CASE A PERSON ACTUALLY MEETS: already signed in from a
# previous session (the token is a PREF and survives a reboot), open
# settings, look at the tab. Nothing signs in here — the app is built
# fresh with the token already on disk, which is what a page load is.
s.ui.quit()
spin(4)
ui.start("settings")
spin(4)
s2 = ui.current().owner
check("a settings opened while ALREADY signed in knows who I am",
      "appdriver" in (s2.w_who_text or ""), repr(s2.w_who_text))
check("...and its about box fills itself from the server",
      settle(lambda: "drum machines" in (s2.w_about.text or "")),
      repr(s2.w_about.text))

# ---- THE TAB IS WHAT LOADS, NOT ONLY THE APP ---------------------------
# `activate` fires when the APP is presented; tapping through to World
# inside a settings that was already up fired nothing, so the box held
# whatever it had when the app was last presented. That is why the bug
# read as "sometimes empty" — on a fresh open activate had just run.
s2.tabs.value = 0                       # away to Fonts...
spin(3)
s2.w_about.text = "wiped while looking elsewhere"
s2.tabs.value = settings_mod.PAGE_INDEX["world"]      # ...and back
check("moving TO the World tab re-reads the account",
      settle(lambda: "drum machines" in (s2.w_about.text or "")),
      repr(s2.w_about.text))

# ...AND A REQUEST THAT FAILS SAYS SO. `signed in as X` is read from a
# PREF, so it is true about this machine's memory and says nothing about
# whether the token still works — and a silent failure under it is an
# empty box that cannot be told from an empty blurb.
_tok = worldnet.token()
import prefs as _prefs                                # noqa: E402
_prefs.set("world_token", "not-a-real-token-any-more")
s2.tabs.value = 0
spin(3)
s2.tabs.value = settings_mod.PAGE_INDEX["world"]
check("a stale token is reported rather than shown as an empty blurb",
      settle(lambda: "could not read your account" in (s2.w_note_text or "")),
      repr(s2.w_note_text))
check("...and it does not throw away what was in the box",
      s2.w_about.text != "", repr(s2.w_about.text))
_prefs.set("world_token", _tok)
s2.tabs.value = 0
spin(3)
s2.tabs.value = settings_mod.PAGE_INDEX["world"]
settle(lambda: "drum machines" in (s2.w_about.text or ""))

ui.start("world")
spin(3)
check("back in world, signed in and the message survived",
      ui.current().name == "world" and worldnet.signed_in()
      and app.say_in.text == "hello unsigned", repr(app.say_in.text))
app.do_say()
check("...and saying now goes through",
      settle(lambda: any("hello unsigned" in l for l in app.chat_lines)),
      str(app.chat_lines[-2:]))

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
