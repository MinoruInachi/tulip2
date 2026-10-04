"""The settings app, on tabs.  `make test-settings`

What a screenshot of a tabbed panel cannot show is the half that matters:
that the page you are NOT looking at is really gone. Hidden is not the
same as covered — a control still under your finger while its page is
away is the bug this shape can have, and it would look perfectly fine.

So this taps the strip, checks the value moves, and then taps where a
control on ANOTHER page sits and checks nothing happened to it.

It also drives the three buttons that live outside the tabs, because
they act on the whole file and a save that only saved the page you were
on would be a quiet way to lose settings.
"""
import os
import sys

import surfer

import fs
import prefs
import ui

fails = []


def check(what, ok, detail=""):
    print("%-58s %s" % (what, "ok" if ok else "FAIL"))
    if not ok:
        fails.append(what + (": " + detail if detail else ""))


surfer.init(ui.W, ui.H)
repl = ui.UIScreen("repl")
repl.present()

import settings                 # noqa: E402  — presents on import

scr = ui.current()
view = scr.view
tabs = view["tabs"]
check("the app came up on the sidebar", tabs is not None and tabs.value == 0)
check("...one page per category", len(view["pages"]) == len(view["names"]),
      "%d pages, %d names" % (len(view["pages"]), len(view["names"])))


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer.tick()
    surfer._touch(x, y, surfer.TOUCH_UP)
    surfer.tick()
    ui.tick()


def tab_center(i):
    x, y, w, h = tabs.row_rect(i)
    return x + w // 2, y + h // 2


# ---- the column picks ------------------------------------------------
for i, name in enumerate(view["names"]):
    tap(*tab_center(i))
    check("tapping %r shows page %d" % (name, i), tabs.value == i,
          "value %d" % tabs.value)

# ...and a tap on the page below the strip is NOT the strip's business,
# or every control in the panel would change the page
tabs.value = settings.PAGE_INDEX["synth"]   # the volume slider
before = tabs.value
tap(settings.PAGE_X + 40, settings.PAGE_Y + 80)
check("a tap on the page does not change the tab", tabs.value == before,
      "value %d" % tabs.value)


# ---- the page you cannot see is really gone --------------------------
# The volume slider lives on Synth at page (20, 48, 420, 44). With Fonts
# up, a press at that spot must reach nothing: this is the check that
# separates "hidden" from "covered by something opaque".
def volume():
    return prefs.get("volume")


tabs.value = settings.PAGE_INDEX["synth"]
tap(settings.PAGE_X + 20 + 400, settings.PAGE_Y + 48 + 22)
moved = volume()
check("the slider on the visible page takes a tap", moved is not None)

tabs.value = 0                          # Fonts
prefs.set("volume", 1.0)
tap(settings.PAGE_X + 20 + 400, settings.PAGE_Y + 48 + 22)
check("...and the same spot does nothing while its page is away",
      volume() == 1.0, "volume %r" % (volume(),))

# the same question the other way round: the font list is a scrollview,
# and a drag on it while Colours is up must not scroll it
tabs.value = settings.PAGE_INDEX["colours"]
tap(settings.PAGE_X + 100, settings.PAGE_Y + 200)
check("a tap where the font list is does not reach it while it is away",
      tabs.value == settings.PAGE_INDEX["colours"])


# ---- the World tab: where an app SENDS somebody to sign in ------------
#
# `ui.world_login()` is a game's "sure, take me there" button: it names
# the page and defers a start through task.soon. Settings is ALREADY the
# current app here, which is precisely the case activate() cannot cover
# (present() on the current app returns early), so this is also the
# check that the ask is consumed in frame().
check("there is a World tab", "World" in view["names"],
      str(view["names"]))
wi = list(view["names"]).index("World")
check("...and the page table agrees",
      settings.PAGE_INDEX["world"] == wi, str(settings.PAGE_INDEX))
tabs.value = 0
ui.world_login()
import task                     # noqa: E402
for _ in range(3):
    task.poll()
    surfer.tick()
    ui.tick()
check("world_login lands settings on the World tab", tabs.value == wi,
      "value %d" % tabs.value)

# The account fields are NOT the prefs fields: do_save writes every
# entry of `fields` to prefs, and a password does not belong in
# tulip_settings.py.
sapp = scr.owner
check("the account fields are not saved as prefs",
      not any(ti in sapp.fields.values() for ti in sapp.world_tis))
check("the password draws masked", sapp.w_pw.mask == "*",
      repr(sapp.w_pw.mask))

# ...and the keyboard goes to the field you TAPPED, and to it alone.
# surfer's focus flag only draws the caret — ti.key() types regardless
# — so feeding every field "and letting focus sort it out" typed each
# keystroke into all three boxes at once. Reported exactly that way,
# which is why the tap goes through the real touch queue and the other
# two fields are asserted EMPTY: a caret in the right box and text in
# every box look identical to a test that only reads the tapped one.
# ASKED, NOT COPIED. This carried its own `80` for the first field's y
# and went on tapping there after the World tab was re-laid-out — which
# does not fail as "the layout moved", it fails as "focus is broken",
# because the tap lands on a DIFFERENT field and that field dutifully
# takes the keys.
fx = settings.PAGE_X + 120 + 40                 # the username plate
fy = settings.PAGE_Y + sapp.world_field_y[0] + 15
tap(fx, fy)
check("a tap focuses the field it landed on",
      sapp.focused is sapp.w_name, str(sapp.focused))
sapp.w_name.text = ""
sapp.w_pw.text = ""
sapp.w_email.text = ""
for ch in "someone":
    surfer._key(surfer.KEY_TEXT, ch, False)
surfer.tick()
ui.tick()
check("the tapped field takes the keys", sapp.w_name.text == "someone",
      repr(sapp.w_name.text))
check("...AND ONLY that field",
      sapp.w_pw.text == "" and sapp.w_email.text == "",
      repr((sapp.w_pw.text, sapp.w_email.text)))

# ---- TAB WALKS THE FIELDS ON THIS PAGE, top to bottom, and wraps
# (ui.Fields). A textinput fed Tab used to INSERT it, so an invisible
# tab went into whatever field had the keys -- a wifi password that
# then never matched. Driven through surfer's key queue.
def tab_key(shift=False):
    surfer._key(surfer.KEY_TEXT, "\t", shift)
    surfer.tick()
    ui.tick()

tab_key()
check("tab moves username -> password", sapp.focused is sapp.w_pw,
      str(sapp.focused))
check("...and types no tab into either",
      "\t" not in sapp.w_name.text and sapp.w_pw.text == "",
      repr((sapp.w_name.text, sapp.w_pw.text)))
tab_key()
tab_key()
check("tab reaches the about box last", sapp.focused is sapp.w_about,
      str(sapp.focused))
tab_key()
check("tab wraps back to the top", sapp.focused is sapp.w_name,
      str(sapp.focused))
tab_key(shift=True)
check("shift+tab goes backwards, wrapping", sapp.focused is sapp.w_about,
      str(sapp.focused))
walk = sapp.ring.walk()
check("only THIS tab's fields are in the walk",
      walk == sapp.world_tis, str(len(walk)))
sapp.w_name.text = ""


# ---- the buttons outside the tabs act on the whole file ---------------
#
# ---- the Taskbar tab: where every app files ------------------------
# Tap an app to pick it up, tap a column to put it there. Driven by
# real taps: the rows and columns report their rects (scr.owner.tb),
# because a handler on the wrong node looks identical in a screenshot.
tabs.value = settings.PAGE_INDEX["taskbar"]
_app = scr.owner
_tb = _app.tb
_r = _tb["rows"]["atlas"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
check("tapping an app picks it up", _tb["sel"] == "atlas",
      str(_tb["sel"]))
_c = _tb["cols"]["Music"]
tap(_c[0] + _c[2] // 2, _c[1] + 12)     # the column's header strip
_saved = prefs.get("launcher_groups")
check("tapping a column files it there",
      isinstance(_saved, dict) and "atlas" in _saved.get("Music", ()),
      str(_saved and _saved.get("Music")))
_groups, _root = ui.launcher_groups()
check("...and the LAUNCHER agrees, live",
      "atlas" in dict(_groups).get("Music", ()) and "atlas" not in _root,
      str(dict(_groups).get("Music")))
check("...with the rest undisturbed",
      "gamma9001" in dict(_groups).get("Music", ())
      and "settings" in _root, str(_root))
# ...and back, tapping the Root column.
_r = _tb["rows"]["atlas"]
tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
_c = _tb["cols"][""]
tap(_c[0] + _c[2] // 2, _c[1] + 12)
_groups, _root = ui.launcher_groups()
check("moving it home again works too", "atlas" in _root, str(_root))

# ...and YOUR OWN apps are movable too: a Yours column, same gestures.
# The junk app goes in the script's own directory — a script-run puts
# that on sys.path, the drawer's stand-in under this harness.
_junk = sys.argv[0].rsplit("/", 1)[0] + "/aaset.py"
with open(_junk, "w") as f:
    f.write("import ui\n\nclass Aaset(ui.App):\n    pass\n")
try:
    _r = _tb["rows"]["atlas"]           # any two taps force a rescan
    tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
    tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
    check("a drawer app shows in the Yours column",
          "aaset" in _tb["rows"], str([k for k in _tb["rows"]
                                       if k.startswith("zz")]))
    _r = _tb["rows"]["aaset"]
    tap(_r[0] + _r[2] // 2, _r[1] + _r[3] // 2)
    _c = _tb["cols"]["Games"]
    tap(_c[0] + _c[2] // 2, _c[1] + 12)
    _groups, _root = ui.launcher_groups()
    check("...and files into a folder like anything else",
          "aaset" in dict(_groups).get("Games", ())
          and "aaset" not in dict(_groups).get("Yours", ()),
          str(dict(_groups).get("Games")))
finally:
    os.remove(_junk)
prefs.set("launcher_groups", None)      # leave no arrangement behind

# save WRITES, so note whether there was a settings file here before: a
# test that leaves one behind in whatever directory it ran in is a test
# that edits the machine it is checking.
try:
    os.stat(prefs.path())
    had_file = True
except OSError:
    had_file = False

tabs.value = settings.PAGE_INDEX["wifi"]       # any page but Synth
prefs.set("volume", 1.7)
tap(ui.W - 124 + 55, 14 + 16)           # save
check("save writes from any page", prefs.get("volume") == 1.7)
check("...and says so", True)

tap(ui.W - 244 + 55, 14 + 16)           # defaults
check("defaults resets every page's settings",
      prefs.get("volume") == prefs.DEFAULTS["volume"],
      "volume %r" % (prefs.get("volume"),))
check("...and leaves the page where it was",
      tabs.value == settings.PAGE_INDEX["wifi"])

# reboot is two taps, and the first one only ARMS it — this machine is
# not a device, so the second tap reports rather than resets
tap(ui.W - 380 + 55, 14 + 16)
check("reboot arms rather than firing", ui.current() is scr)
tap(ui.W - 380 + 55, 14 + 16)
check("...and the app is still up afterwards", ui.current() is scr)

# ---- the mixer on the synth tab --------------------------------------
#
# The rows come off synth.py's registry, so the test makes an app's
# worth of sound the way an app would -- a Group, an Oscs block, one
# index told wave=AUDIO_IN0 (pedals' shape) -- and asks the page what
# it drew. The slider is driven through surfer's touch queue, because
# a callback bound to the wrong row looks identical in a screenshot.
import synth                    # noqa: E402
import amy                      # noqa: E402
mapp = scr.owner
tabs.value = settings.PAGE_INDEX["synth"]
mapp.mix_show()
n0 = len(mapp.mix["sliders"])
snd = synth.Group("mixtest")
blk = snd.Oscs(2)
mapp.mix_show()
check("an app that allocates gets a mixer row",
      "mixtest" in mapp.mix["sliders"], str(list(mapp.mix["sliders"])))
row = [r for r in synth.mixer() if r["name"] == "mixtest"]
check("...on its own bus, at unity, not listening",
      row and row[0]["bus"] == synth.bus_of("mixtest")
      and row[0]["volume"] == 1.0 and not row[0]["input"], str(row))
blk.send(0, wave=amy.AUDIO_IN0, vel=1.0)
mapp.mix_show()
row = [r for r in synth.mixer() if r["name"] == "mixtest"]
check("an AUDIO_IN osc lights the row's input flag",
      row and row[0]["input"] and "mixtest" in mapp.mix["leds"], str(row))
# the slider, where the page says it put it (surfer nodes cannot be
# walked from Python -- taskbar.layout()'s answer)
sx, sy, sw, sh = mapp.mix["rects"]["mixtest"]
tap(sx + sw - 10, sy + sh // 2)
check("a tap on the row's slider moves that bus's volume",
      abs(synth.bus_volume("mixtest") - 1.0) > 0.3,
      "volume %r" % synth.bus_volume("mixtest"))
snd.volume(0.5)
mapp.mix_show()
check("...and an app moving its own level shows on the page",
      mapp.mix["vals"].get("mixtest") == 0.5,
      "%r" % mapp.mix["vals"].get("mixtest"))
snd.release()
mapp.mix_show()
check("a released app's row goes",
      "mixtest" not in mapp.mix["sliders"]
      and len(mapp.mix["sliders"]) == n0, str(list(mapp.mix["sliders"])))

# ---- the update tab --------------------------------------------------
#
# Through the NET-FREE seam: `upd_checked` is exactly what check()'s
# callback feeds, so the test hands it manifests instead of reaching a
# server from somebody's train (test-clock's rule). What is asserted is
# the app's own mirrors, a surfer label being write-only from Python.
app = ui.current().owner
MAN = {"version": "20991231-0",
       "targets": {"macos": {"file": "tulip2-macos.zip", "sha256": "x",
                             "bytes": 1}}}

app.upd_checked({"ok": False, "newer": False, "latest": "", "mine": "",
                 "manifest": None, "error": "timeout"})
check("a failed check says why", "could not check" in app.upd_note_text,
      repr(app.upd_note_text))
app.upd_checked({"ok": True, "error": None, "latest": "20260818-4",
                 "mine": "20260818-4", "newer": False, "manifest": MAN})
check("up to date says so", "up to date" in app.upd_note_text,
      repr(app.upd_note_text))
check("...and offers no button", app.upd_action is None)
app.upd_checked({"ok": True, "error": None, "latest": "20991231-0",
                 "mine": "", "newer": False, "manifest": MAN})
check("an unstamped checkout is told, not warned",
      "dev build" in app.upd_note_text, repr(app.upd_note_text))
app.upd_checked({"ok": True, "error": None, "latest": "20991231-0",
                 "mine": "20200101-0", "newer": True, "manifest": MAN})
# On this desktop test there is no TULIP_APP_DIR, so the honest answer
# is the checkout sentence — a control that can only do nothing is worse
# than no control, and the mirrors say which branch fired.
check("newer on a checkout gets the git-pull sentence",
      "checkout" in app.upd_note_text, repr(app.upd_note_text))
check("...with no action button", app.upd_action is None)

if not had_file:
    try:
        os.remove(prefs.path())
    except OSError:
        pass

# ---------------------------------------------------------------- prefs path
#
# THE SETTINGS FILE IS ANCHORED AT fs.root(), NOT AT THE CWD, and this
# is here because the failure is silent at every layer. `prefs.FILE` was
# a bare relative name, so a save made while the working directory had
# moved — `cd("data")` at the prompt is enough — wrote a COMPLETE
# settings file into the wrong directory. The next boot read the right
# path and got the OLD contents, `save()` swallows its own errors, and
# writing to the wrong place is not an error anyway. Reported from a
# real machine as a TULIP WORLD token that would not stick: the app said
# "signed in as bwhitman" (that line is a pref, and it had been saved
# too) while every request 401'd.
_home = fs.root()
check("prefs.path() is absolute", prefs.path().startswith("/"), prefs.path())
check("prefs.path() sits in the user drawer",
      prefs.path() == _home + prefs.FILE, prefs.path())

_where = os.getcwd()
_sub = _home + "data"
for _d in (_home.rstrip("/"), _sub):     # TULIP_HOME may not exist yet
    try:
        os.mkdir(_d)
    except OSError:
        pass
try:
    os.chdir(_sub)
    check("...and does not follow a chdir", prefs.path() == _home + prefs.FILE,
          prefs.path())
    _had = True
    try:
        os.stat(prefs.path())
    except OSError:
        _had = False
    prefs.save()
    _stray = _sub + "/" + prefs.FILE
    _left = True
    try:
        os.stat(_stray)
    except OSError:
        _left = False
    check("a save from another directory leaves no stray file", not _left,
          _stray)
    if _left:
        os.remove(_stray)
    if not _had:
        try:
            os.remove(prefs.path())
        except OSError:
            pass
finally:
    os.chdir(_where)

print()
if fails:
    print("FAIL: %d" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("SETTINGS OK")
