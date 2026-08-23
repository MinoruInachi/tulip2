"""Headless test of `friend` — the parts a screenshot cannot show.

Run by `make test-friend`. A picture of this app proves the logo and the
box are on screen and nothing else: what it actually has to get right is
what happens when you TYPE, and every one of those paths is invisible in
a still.

  * a whole line typed through surfer's own key queue reaching the
    transcript, rather than through submit() — which is the call a test
    reaches for and the one no user ever makes.
  * WRAPPING. A reply longer than the box has to break at spaces, hang
    under its own mark, and never drop a character. A word wider than the
    box (a path, a URL — the thing you most wanted to read) is broken
    rather than lost.
  * ...and a line that FITS coming back untouched, spaces and all. That
    is not cosmetic: splitting on " " collapses runs of them, so `/help`
    would silently lose its columns.
  * scrolling being clamped at both ends, and anything new snapping back
    to live. A chat scrolled up that then says nothing when a reply
    arrives is the worst bug this app could have.
  * a tap in the box putting the caret where you pointed, since the
    machine may have no keyboard plugged in at all.
  * /quit going through the FRAME rather than calling quit() from inside
    a handler that is drawing into the group quit() destroys.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-56s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


surfer.init(ui.W, ui.H)

repl = ui.UIScreen("repl")          # app #0, exactly as under tulip
repl.present()

# SIGNED IN, so the suite drives an ungated friend — the gate has its
# own section at the end.
import prefs                         # noqa: E402
prefs.set("world_name", "tester")
prefs.set("world_token", "tok")

import friend                        # noqa: E402  (after surfer.init)

app = friend.screen
app.present()
scr = app.ui
st = app.state
lay = app.layout()


def texts():
    return [t for t, _fg, _mark in st["lines"]]


# TYPING HAS TO BE METERED, and this is not a detail of the test — it
# is the same 64 that tulip.py's `_Stdin` is built around. surfer's key
# ring is KEY_Q_LEN (64) deep and DROPS SILENTLY when it is full
# ("typing outran the reader", keys.c), so a line pushed in one go with
# no tick between arrives about 63 characters long with no error
# anywhere. That is invisible for every short line in this file and it
# quietly gutted the one check that types a long one: 230 characters
# became 63, which fits the box, so "a line past two rows scrolls the
# box" was asserting against a line that never got past one.
#
# 24 is `_Stdin.PER_FRAME`, and for its reason: comfortably under 64
# with room for anything else the same frame pushes.
PER_TICK = 24


def push(keys):
    """Push (kind, text) pairs through the real queue, ticking often
    enough that none of them are dropped."""
    for i in range(0, len(keys), PER_TICK):
        for kind, text in keys[i:i + PER_TICK]:
            surfer._key(kind, text, False)
        ui.tick()
    if not keys:
        ui.tick()               # an empty push is still a frame


def type_line(s, enter=True):
    keys = [(surfer.KEY_TEXT, ch) for ch in s]
    if enter:
        keys.append((surfer.KEY_ENTER, ""))
    push(keys)


# ---- the keyboard, all the way through -----------------------------
before = len(st["lines"])
type_line("hello friend")
said = texts()
check("a typed line reaches the transcript",
      any(t.startswith("> hello friend") for t in said))
# It no longer ECHOES: with nothing open, a line is read as the answer
# to "what shall we work on", and "hello friend" is not a command shape
# — a command word and at most a name is, and that runs the command
# rather than asking about it.
check("...and is answered by asking what to work on",
      any("nothing open yet" in t for t in said))
check("...and the box is empty again", st["line"] == "" and st["cursor"] == 0)
check("...and the transcript grew", len(st["lines"]) > before)

# line editing: type, walk back, delete, insert. "wrold" -> "wool":
# home, right past the w, delete the r, type an o, end, rub out the d.
for ch in "wrold":
    surfer._key(surfer.KEY_TEXT, ch, False)
surfer._key(surfer.KEY_HOME, "", False)
surfer._key(surfer.KEY_RIGHT, "", False)
surfer._key(surfer.KEY_DELETE, "", False)
surfer._key(surfer.KEY_TEXT, "o", False)
surfer._key(surfer.KEY_END, "", False)
surfer._key(surfer.KEY_BACKSPACE, "", False)
ui.tick()
check("home/right/delete/end/backspace edit the line",
      st["line"] == "wool", repr(st["line"]))
surfer._key(surfer.KEY_ENTER, "", False)
ui.tick()

# the history is what you SENT, walked with up/down
surfer._key(surfer.KEY_UP, "", False)
ui.tick()
check("up recalls the last thing sent", st["line"] == "wool", st["line"])
surfer._key(surfer.KEY_UP, "", False)
ui.tick()
check("...and again, the one before", st["line"] == "hello friend", st["line"])
surfer._key(surfer.KEY_DOWN, "", False)
surfer._key(surfer.KEY_DOWN, "", False)
ui.tick()
check("down walks back to an empty box", st["line"] == "")

# a control character is not a glyph. ^L clears; anything else is dropped
# rather than typed into the box as a hole.
surfer._key(surfer.KEY_TEXT, "\x01", False)
ui.tick()
check("a control character does not type", st["line"] == "")

# ---- wrapping ------------------------------------------------------
w = lay["width"]
long_word = "x" * (w + 20)
check("a word wider than the box is broken, not dropped",
      "".join(friend.wrap(long_word, w)) == long_word)
check("...into lines that fit",
      all(len(l) <= w for l in friend.wrap(long_word, w)))

para = ("the quick brown fox jumps over the lazy dog " * 6).strip()
lines = friend.wrap(para, w)
check("a long line wraps at spaces", len(lines) > 1)
check("...losing no words", " ".join(lines).split(" ") == para.split(" "))
check("...and every line fits", all(len(l) <= w for l in lines))

spaced = "/help    this"
check("a line that fits keeps its runs of spaces",
      friend.wrap(spaced, w) == [spaced])

friend.clear()
friend.say_friend(para)
first = st["lines"][0][0]
rest = st["lines"][1][0]
check("a wrapped reply is marked once", st["lines"][0][2] is not None
      and st["lines"][1][2] is None)
check("...and hangs under its own mark",
      first.startswith(friend.THEM) and rest.startswith("  "))
check("...within the chat width", all(len(t) <= w for t in texts()))

# ---- scrolling -----------------------------------------------------
friend.clear()
rows = lay["chat"][1]
for i in range(rows * 3):
    friend.note("line %d" % i)
check("a new message snaps back to live", st["scroll"] == 0)
surfer._key(surfer.KEY_PGUP, "", False)
ui.tick()
up = st["scroll"]
check("pgup scrolls back", up > 0)
for _i in range(20):
    surfer._key(surfer.KEY_PGUP, "", False)
    ui.tick()
check("...and stops at the top",
      st["scroll"] == max(0, len(st["lines"]) - rows), str(st["scroll"]))
type_line("anything")
check("sending while scrolled back returns you to live", st["scroll"] == 0)
for _i in range(5):
    surfer._key(surfer.KEY_PGDN, "", False)
    ui.tick()
check("pgdn cannot scroll past live", st["scroll"] == 0)

# a drag on the transcript scrolls it, one line per cell of travel
friend.clear()
for i in range(rows * 3):
    friend.note("line %d" % i)
y0 = friend.GY + (lay["chat"][0] + 2) * friend.CH
friend.touch(surfer.TOUCH_DOWN, 400, y0)
friend.touch(surfer.TOUCH_MOVE, 400, y0 + 5 * friend.CH)
check("dragging down scrolls back", st["scroll"] == 5, str(st["scroll"]))
friend.touch(surfer.TOUCH_UP, 400, y0 + 5 * friend.CH)
check("...and lifting ends the drag", st["drag"] is None)

# ---- the box takes a finger ----------------------------------------
st["line"] = "abcdefgh"
st["cursor"] = 8
st["off"] = 0
x = friend.GX + (friend.BOX_X + 2 + len(friend.PROMPT) + 3) * friend.CW
friend.touch(surfer.TOUCH_DOWN, x, friend.GY + lay["input"] * friend.CH)
check("a tap in the box moves the caret", st["cursor"] == 3, str(st["cursor"]))
friend.touch(surfer.TOUCH_UP, x, friend.GY + lay["input"] * friend.CH)

# ---- the box holds more than it shows ------------------------------
# A THIRD ROW'S WORTH MUST SCROLL, NOT OVERWRITE. box_pos used to clamp
# the row with min(BOX_ROWS - 1, ...) while the column kept wrapping, so
# text past two rows was drawn back over the second row — and the scroll
# that should have prevented it snapped `off` to 0 for every value the
# first overflow produces, so the box never scrolled at all. Reported as
# "the 3rd line appears on the second line overwriting the existing
# line". None of this is visible in a screenshot of a SHORT line.
st["line"], st["cursor"], st["off"] = "", 0, 0
type_line("y" * (friend.ROOM + 40), enter=False)
check("a line past two rows scrolls the box", st["off"] > 0, str(st["off"]))
check("...keeping the caret inside it",
      0 <= st["cursor"] - st["off"] <= friend.ROOM - 1,
      "%d - %d" % (st["cursor"], st["off"]))
_at = friend.box_pos(st["cursor"] - st["off"])
# box_pos answers in GRID rows, so the window is R_INPUT..+BOX_ROWS and
# not 0..BOX_ROWS. Asked the other way this reads `0 <= 24 < 2`, which
# is false for every position the box has — so the check could only ever
# fail, and did, saying nothing about the caret either way.
check("...on a real row",
      _at is not None
      and friend.R_INPUT <= _at[1] < friend.R_INPUT + friend.BOX_ROWS,
      str(_at))
# THE CLAMP ITSELF: anything past the window has no position at all, so
# it cannot be drawn on top of the last row.
check("a character past the window has no position",
      friend.box_pos(friend.ROOM) is None
      and friend.box_pos(friend.ROOM + 500) is None)
# ...and no row runs into the padding or the border, which the old draw
# loop did by measuring against the border column.
for _r in range(friend.BOX_ROWS):
    _cap = friend.TEXT_W if _r == 0 else friend.INNER
    _x0 = friend.box_pos(0 if _r == 0 else friend.TEXT_W)[0]
    check("row %d ends inside the box" % _r,
          _x0 + _cap - 1 <= friend.BOX_X + 2 + friend.INNER - 1,
          "%d + %d" % (_x0, _cap))
# Walking back to the start brings the window back with it — metered,
# like the typing above, since 230 arrows outrun the ring exactly the
# same way and would leave the caret stranded mid-line.
push([(surfer.KEY_LEFT, "")] * st["cursor"])
check("...and walking back to the start scrolls it home", st["off"] == 0,
      str(st["off"]))
st["line"], st["cursor"], st["off"] = "", 0, 0

# ---- slash commands ------------------------------------------------
friend.clear()
st["line"], st["cursor"], st["off"] = "", 0, 0   # the tap above left one
type_line("/help")
check("/help says what it can do", any("/clear" in t for t in texts()))
type_line("/hlep")
check("an unknown command is not sent as a message",
      any("I only know" in t for t in texts())
      and not any("You said... /hlep" in t for t in texts()))
type_line("/clear")
check("/clear empties the transcript", st["lines"] == [])

friend.note("still here")
surfer._key(surfer.KEY_TEXT, "\f", False)          # ^L
ui.tick()
check("^L clears it too", st["lines"] == [])

# /quit goes through the frame — quit() from inside the key handler
# would be tearing down the group that handler is drawing into. So the
# command only ASKS; the frame it was typed on is the one that answers.
friend.submit("/quit")
check("/quit asks rather than quitting in place",
      scr.running and st["quit"] is True)
ui.tick()
check("...and the frame takes the app down", not scr.running)
check("...leaving the REPL on screen", ui.current() is repl)

# ...and it comes back. A module only executes on FIRST import, so an
# app that has quit needs dropping from sys.modules before it will run
# again — ui.start does that, and this is the check that says so. (The
# module object above is the DEAD session's; the live one is on screen.)
again = ui.start("friend")
check("it starts again after quitting",
      again is not None and again.running and ui.current() is again)
check("...as a fresh session",
      again is not scr and again.owner.state["sent"] == 0)

# ---------------------------------------------------------- the workbench
#
# What this canNOT test is the model — that needs a server and twenty
# seconds. What it CAN test is everything around it, which is where the
# bugs are: which folder is open, whether an existing app is sent to be
# CHANGED rather than rewritten, and that a reply lands in a folder.
# `landed()` is fed a fake response directly, so no socket is involved.
import os                                     # noqa: E402

ROOT = "/tmp/tulip_friend_test"
try:
    os.mkdir(ROOT)
except OSError:
    pass
# friend is MULTI now, so a second ui.start() would open a SECOND
# session rather than handing back the one from the check above — the
# workbench keeps working on `again`.
w = again.owner                   # the App behind the screen
w.state["root"] = ROOT
# THE MODULE OBJECT AT THE TOP OF THIS FILE IS THE DEAD SESSION'S.
# `ui.start` drops the app from sys.modules and imports it again, so the
# functions that read module-level `state` have to come from the LIVE
# module or they operate on a state dict nothing is drawing. The test
# above already says this about `again`; here it matters because
# `landed()` would write into the wrong folder — which it did, as an
# ENOENT nobody could read.
live = sys.modules["friend"]

check("it opens with nothing open", live.state["app"] is None)
w.submit("a bouncing ball")
check("...and a bare line opens nothing", live.state["app"] is None)
# A BARE COMMAND WORD IS THE COMMAND, whatever is open. The shape of the
# line decides and nothing else does, so these two spellings do the same
# thing — and neither costs a generation.
w.submit("new ball")
check("...while `new ball` IS `/new ball`", live.state["app"] == "ball")
w.submit("/open ball")
check("`/open ball` opens a folder", live.state["app"] == "ball")
w.submit("new pong")
check("...and `new pong` with one open SWITCHES, without asking the model",
      live.state["app"] == "pong" and live.state["busy"] is None)
w.submit("open ball")
check("...and `open ball` goes back", live.state["app"] == "ball")
# EVERY command word, not just the three that take a name. `run` went to
# the model and sat there thinking, typed by somebody who had just been
# told to say `/run`.
w.submit("run")
check("a lone `run` runs, it does not ask the model",
      live.state["busy"] is None and live.state["run"] is True,
      str(live.state["busy"]))
live.state["run"] = False
w.submit("pwd")
check("...and so does any other lone command word",
      live.state["busy"] is None
      and any(ROOT in t for t, _f, _m in live.state["lines"][-3:]))
# ...BUT ONLY ONE WORD, because /run takes no argument: `run faster` is
# a request, and reading it as a command would launch the app and throw
# `faster` away without saying so.
w.submit("run faster")
check("...while `run faster` is still a REQUEST", live.state["busy"] is not None)
live.cancel()
# THE WIDTH IS THE GUARD. Five words beginning with `new` is a sentence
# about an app, not a command, so it goes where a request goes.
w.submit("new thought about the space ship: make it red")
check("...but a SENTENCE starting with `new` is still a request",
      live.state["app"] == "ball" and live.state["busy"] is not None)
live.cancel()

def deliver(r):
    """Hand friend a reply as the network would.

    landed() drops a reply for a request nobody is waiting on any more —
    that is how Esc works, and it is the guard that stops a cancelled
    request printing "no luck: cancelled" under the line that already
    says `stopped.`. So a test calling it directly has to arm it first:
    net hands the SAME object to done() that post() returned."""
    live.state["busy"] = r
    live.landed(r)


class FakeReply:
    """Just enough of net.Request. `ok` and `text` are PROPERTIES there
    and `json()` is a method — a mix-up that cost a real bug, so the
    fake keeps the same shape."""
    status = 200
    ok = True
    text = ""
    def __init__(self, d):
        self._d = d
    def json(self):
        return self._d

deliver(FakeReply({"files": {"main.py": "import ui\nscr = ui.UIScreen('ball')\n"},
                         "note": "a ball", "assets": [], "problems": []}))
check("a reply is written into the folder",
      "main.py" in os.listdir(ROOT + "/ball"))
check("...and the folder is then one of yours", "ball" in live.folders())
check("...and it said so", any("wrote ball/" in t
                              for t, _f, _m in live.state["lines"]))

# ---- the art, as FILES ---------------------------------------------
# It used to come back as an `assets.py` of PNG byte literals, replaced
# wholesale by every answer. It is PNGs in the folder now, so the two
# things worth proving are that bytes survive the trip (base64 through a
# JSON field, written "wb") and that an ANIMATED one arrives animated —
# which is the whole of "animated assets just work": nothing in the
# generated app says which kind it asked for.
import binascii                                     # noqa: E402
import anim                                          # noqa: E402
import art                                           # noqa: E402

# A REAL PNG, because `art` DECODES what it writes and a fake one would
# land in the "a broken picture costs that row its art" branch and pass
# for the wrong reason. The Makefile runs this from surfer/, which is
# where the SDL host expects its assets, so this path is relative to
# there — the same assumption `SURF_SHOT` in that recipe already makes.
with open("assets/kenney/playerShip1_blue.png", "rb") as _f:
    STILL = _f.read()
WALK = anim.tag(STILL, {"frames": 2, "fps": 8, "loop": 1})
deliver(FakeReply({"files": {"main.py": "import ui, art\n"
                             "scr = ui.UIScreen('ball')\n"},
                   "binaries": {"ship.png": binascii.b2a_base64(STILL)
                                .decode().strip(),
                                "walk.png": binascii.b2a_base64(WALK)
                                .decode().strip()},
                   "note": "a ship", "assets": [], "problems": []}))
check("a picture is written into the app folder, as bytes",
      "ship.png" in os.listdir(ROOT + "/ball"))
with open(ROOT + "/ball/ship.png", "rb") as _f:
    check("...byte for byte", _f.read() == STILL)

art.here(ROOT + "/ball")
art.forget()
# EVERY surfer node is the same `Node` class exposing the same names, so
# `hasattr(n, "fps")` tells you nothing — it is true of a rect. What
# separates them is the VALUE: a still is 0.0, and a filmstrip is only
# as wide as ONE frame.
_s = art.node("ship.png", 0, 0)
check("art.node on a still gives a plain sprite", _s.fps == 0, str(_s.fps))
_n = art.node("walk.png", 0, 0)
check("...and on an ANIMATION it gives a filmstrip that PLAYS",
      _n.fps == 8, str(_n.fps))
check("...one frame wide, not the whole strip", _n.w == _s.w // 2,
      "%s vs %s" % (_n.w, _s.w))
check("...at the frame count the FILE carries", art.frames("walk.png") == 2)
# A NAME THAT IS A PATH IS REFUSED HERE TOO. The server will not bake one
# (assets._NAME), and this is the lock on the machine that holds the
# files -- the two exist separately on purpose.
_bad = live.write_art("ball", {"../escaped.png": binascii.b2a_base64(STILL)
                               .decode().strip()})
check("a picture named like a path is not written", _bad == [],
      str(_bad))
check("...and really did not land", "escaped.png" not in os.listdir(ROOT))

# ---- art a turn moves OFF is pruned --------------------------------
# Generation 671: an app's smiley PNGs were swapped for real emoji, the
# PNGs stayed in the folder because nothing in the protocol deletes a
# file, and the NEXT request advertised them back to the model as art
# the folder already has — which swapped them straight back in. The rule
# is the TRANSITION: pruned iff the main.py this answer replaced drew it
# and nothing in the folder draws it now — and only an id-shaped name,
# which the library can always re-supply.
check("an asset id is exact, not a heuristic",
      live._asset_id("Z35B6") and not live._asset_id("SHIPS")
      and not live._asset_id("icon"))
_PNG = b"\x89PNG\r\n\x1a\n"
for _n in ("Z35B6.png", "Q86GH.png", "M7NX6.png"):
    with open(ROOT + "/ball/" + _n, "wb") as _f:
        _f.write(_PNG)
with open(ROOT + "/ball/beats.py", "w") as _f:
    _f.write('"""a beat"""\nHIT = "Q86GH.png"\n')
_OLD = ('import ui, art\nscr = ui.UIScreen("ball")\n'
        'a = art.node("Z35B6.png", 0, 0)\n'
        'b = art.node("Q86GH.png", 0, 0)\n'
        'c = art.node("ship.png", 0, 0)\n')
with open(ROOT + "/ball/main.py", "w") as _f:
    _f.write(_OLD)
deliver(FakeReply({"files": {"main.py": "import ui\n"
                             "scr = ui.UIScreen('ball')\n"
                             "# emoji as characters now\n"},
                   "note": "emoji", "assets": [], "problems": []}))
_here = os.listdir(ROOT + "/ball")
check("art the answer stopped drawing is pruned",
      "Z35B6.png" not in _here, str(_here))
check("...to .bak, not gone", "Z35B6.png" + live.BAK in _here)
check("...and it says so", any("removed Z35B6.png" in t
                               for t, _f, _m in live.state["lines"]))
check("...while one a COMPANION still draws is kept",
      "Q86GH.png" in _here, str(_here))
check("...one no code ever drew — saved for later — is kept",
      "M7NX6.png" in _here, str(_here))
check("...and a hand-named file is never touched, id or no id",
      "ship.png" in _here, str(_here))
live.revert_app("ball")
check("/revert puts the pruned picture back beside the main.py "
      "that drew it",
      "Z35B6.png" in os.listdir(ROOT + "/ball")
      and 'Z35B6.png' in open(ROOT + "/ball/main.py").read())
for _n in ("Z35B6.png", "Z35B6.png" + live.BAK, "Q86GH.png",
           "M7NX6.png", "beats.py"):
    os.remove(ROOT + "/ball/" + _n)
with open(ROOT + "/ball/main.py", "w") as _f:
    _f.write("import ui, art\nscr = ui.UIScreen('ball')\n")

sent = live.read_app("ball")
check("an existing app is read back to be CHANGED",
      "UIScreen" in sent.get("main.py", ""), sent)
# The NAMES of the pictures, so the model reuses them -- and none of the
# bytes, which are most of a request and have nothing in them to read.
check("...and the art is named, not sent",
      sent.get("assets") == "ship.png\nwalk.png", repr(sent.get("assets")))
check("...with no PNG bytes anywhere in it",
      not any("PNG" in str(v) for v in sent.values()), str(sent.keys()))

# A COMPANION MODULE RIDES UP WITH main.py. "music is in beats.py" with
# beats.py never sent had the model writing its own drum machine from
# scratch -- it cannot call an API it has never seen. assets.py stays
# home: the byte-literal art module of the old era is kilobytes with
# nothing in it to read.
with open(ROOT + "/ball/beats.py", "w") as _f:
    _f.write('"""a companion beat"""\nX = 1\n')
with open(ROOT + "/ball/assets.py", "w") as _f:
    _f.write("SHIP = b'\\x89PNG fake bytes'\n")
sent = live.read_app("ball")
check("a companion .py in the folder rides up with main.py",
      "companion beat" in sent.get("beats.py", ""), str(list(sent)))
check("...main.py still whole beside it",
      "UIScreen" in sent.get("main.py", ""))
check("...and the old era's assets.py stays home",
      "assets.py" not in sent, str(list(sent)))
os.remove(ROOT + "/ball/assets.py")

# ...AND IT GOES WHOLE. A companion used to be cut at 24000, which is a
# HALF-SEEN library: the model reads an API with no end and then calls a
# second half it never saw, or reinvents it -- read_app's own bug with a
# subtler symptom. The number was never about source either; it is the
# server's reference.MAX_READ_CHARS, the cap on reading DOCS through a
# tool. What bounds a request now is a refusal that names its number.
with open(ROOT + "/ball/beats.py", "w") as _f:
    _f.write('"""a companion beat"""\n')
    _f.write("".join("Z%04d = %d\n" % (i, i) for i in range(3000)))
_long = os.stat(ROOT + "/ball/beats.py")[6]
sent = live.read_app("ball")
check("a companion past 24k goes up WHOLE, never cut",
      _long > 24000 and "Z2999" in sent.get("beats.py", ""),
      "%d bytes, sent %d" % (_long, len(sent.get("beats.py", ""))))
os.remove(ROOT + "/ball/beats.py")

# ...BUT A COPY OF THE APP IS NOT A COMPANION. `main_backup.py` beside a
# main.py is somebody's own undo, and sending it is worse than wasteful:
# the server names every companion as a MODULE TO IMPORT AND CALL, so a
# second copy of the app goes up described as an API to build on.
with open(ROOT + "/ball/main_backup.py", "w") as _f:
    _f.write(open(ROOT + "/ball/main.py").read())
with open(ROOT + "/ball/beats.py", "w") as _f:
    # A REAL library that names ui.App IN ITS DOCSTRING is still a
    # library -- _code_only strips those first, which is is_app's own
    # lesson (synth.py's docstring shows `class Parallax(ui.App)`).
    _f.write('"""a beat. Use it from a class Foo(ui.App)."""\nX = 1\n')
sent = live.read_app("ball")
check("a spare copy of the app is NOT sent as a companion",
      "main_backup.py" not in sent, str(list(sent)))
check("...while a real library still is", "beats.py" in sent, str(list(sent)))
check("...and main.py is untouched by the rule",
      "UIScreen" in sent.get("main.py", ""))
os.remove(ROOT + "/ball/main_backup.py")
os.remove(ROOT + "/ball/beats.py")

# ...AND NEITHER IS A DOT FILE. macOS writes an AppleDouble `._main.py`
# beside main.py whenever a folder crosses a filesystem with no xattrs,
# and it ends in .py -- so 163 bytes of resource fork went up as source,
# named to the model as a module to import and call, and its first eight
# bytes are not UTF-8, so every request also carried three lines
# complaining about files nobody wrote. Reported from a real app folder
# with three of them in it.
_APPLEDOUBLE = b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X" + b"\x00" * 8
with open(ROOT + "/ball/._main.py", "wb") as _f:
    _f.write(_APPLEDOUBLE)
with open(ROOT + "/ball/._ship.png", "wb") as _f:
    _f.write(_APPLEDOUBLE)
with open(ROOT + "/ball/ship.png", "wb") as _f:
    _f.write(b"\x89PNG\r\n\x1a\n")
_before = len(live.state["lines"])
sent = live.read_app("ball")
check("a macOS AppleDouble is NOT sent as a companion module",
      "._main.py" not in sent, str(list(sent)))
check("...and does not complain about bytes nobody wrote",
      not any("UTF-8" in t for t, _f, _m in live.state["lines"][_before:]),
      " ".join(t for t, _f, _m in live.state["lines"][_before:]))
_art = live.art_files("ball")
check("...nor is one listed as art the app already has",
      "._ship.png" not in _art and "ship.png" in _art, str(_art))
check("...while main.py is still sent", "main.py" in sent, str(list(sent)))
os.remove(ROOT + "/ball/._main.py")
os.remove(ROOT + "/ball/._ship.png")
os.remove(ROOT + "/ball/ship.png")

# ONE BYTE THAT IS NOT UTF-8 COSTS THAT CHARACTER, NOT THE FILE. It used
# to cost the file: MicroPython's text read() raises UnicodeError, so
# main.py was NOT SENT and the server -- reading no source -- wrote a
# whole new app over the top of the one somebody asked for one line of.
_GOOD = open(ROOT + "/ball/main.py", "rb").read()
with open(ROOT + "/ball/main.py", "wb") as _f:
    _f.write(_GOOD + b'\nWHAT = "caf\xe9"\n')      # latin-1, on a known line
_before = len(live.state["lines"])
sent = live.read_app("ball")
check("a file with a byte that is not UTF-8 is still SENT",
      "UIScreen" in sent.get("main.py", ""), str(list(sent)))
check("...with a ? where the byte was, and everything else kept",
      'WHAT = "caf?"' in sent["main.py"], repr(sent.get("main.py", "")[-30:]))
_said = " ".join(t for t, _f, _m in live.state["lines"][_before:])
check("...and it says WHICH LINE, since UnicodeError carries no message",
      "main.py" in _said and "line %d" % (_GOOD.count(b"\n") + 2) in _said,
      _said)
with open(ROOT + "/ball/main.py", "wb") as _f:
    _f.write(_GOOD)

# AN APP THAT EXISTS MAY NEVER GO UP AS A NEW ONE. Unreachable through
# read_app now, which is why the stub: the invariant outlives its one
# cause, and the price of finding out the other way is somebody's app
# overwritten by a stranger.
_real, live.read_app = live.read_app, lambda _n: {}
try:
    _before = len(live.state["lines"])
    w.submit("show the drum name on the track")
    check("a change to an app whose main.py could not be read is REFUSED",
          live.state["busy"] is None, str(live.state["busy"]))
    check("...and says why rather than failing at the far end",
          any("could not read it" in t
              for t, _f, _m in live.state["lines"][_before:]),
          " ".join(t for t, _f, _m in live.state["lines"][_before:]))
finally:
    live.read_app = _real

deliver(FakeReply({"files": {}, "note": "x"}))
check("an empty reply says so rather than writing nothing",
      any("nothing came back" in t for t, _f, _m in live.state["lines"]))

class FakeFail(FakeReply):
    status = 422
    ok = False

deliver(FakeFail({"detail": "it sits in `while surfer.tick()`"}))
check("a refusal shows the server's REASON, not a status",
      any("while surfer.tick()" in t for t, _f, _m in live.state["lines"]))

w.submit("/run")
check("/run asks rather than launching in place", live.state["run"] is True)
ui.tick()
check("...and the frame launches it",
      any(s.name == "ball" for s in ui.apps()))


# ---- thinking, and calling it off ---------------------------------
# `live.`, not `friend.`, for the same reason the comment above gives:
# the module at the top of this file is the DEAD session's, and these
# functions read module-level `state`.
# The wait used to be a static "writing it..." in the transcript and a
# "writing..." in the status bar, with no way out of either. Now the
# transcript line dances and the status bar says how to stop.
a, b = live.dance(0), live.dance(1)
check("the dance animates", a != b)
check("...at a fixed width, so the line does not jitter",
      len(a) == len(b) == live.DANCE_W + 2)
# DRAWABLE, which for an emoji is not a question about the mono face.
# The notes are 🎵/🎶 now, and an emoji is a fallback FACE — a codepoint
# no text face carries is found in the colour set instead — so asking
# `font(FONT_MONO).codepoints()` about one is asking the wrong object and
# would fail on a perfectly good picture. Either answer is a picture on
# screen; neither is a '?'.
_drawable = set(surfer.font(ui.FONT_MONO).codepoints())
_emoji = {surfer.emoji(n) for n in surfer.emoji()}
check("...in notes something can actually draw",
      (live.NOTE_A in a or live.NOTE_B in a) and
      all(ord(c) in _drawable or c in _emoji
          for c in (live.NOTE_A, live.NOTE_B)))
# ...and the CELL width is what must not jitter, which is the number
# `len` stops answering the moment a glyph is two columns wide.
check("...at a fixed CELL width, emoji and all",
      live.dwidth(a) == live.dwidth(b))

live.state["lines"] = []
live.say_friend(live.THINKING)
live.state["think"] = live.last_said()
live.state["beat"] = 3
live.redance()
check("the thinking line carries the dance",
      any(live.THINKING in t and (live.NOTE_A in t or live.NOTE_B in t)
          for t, _f, _m in live.state["lines"]))

class FakeReq:
    def __init__(self):
        self.cancelled = False
    def cancel(self):
        self.cancelled = True

posted = []
_realpost = live.net.post
live.net.post = lambda url, **kw: (posted.append(url), FakeReq())[1]
req = FakeReq()
live.state["busy"] = req
live.state["reqid"] = "ball-1-0"
live.cancel()
check("Esc cancels the in-flight request", req.cancelled)
check("...and asks the SERVER to stop too -- an answer nobody reads is "
      "still somebody's money",
      any(u.endswith("/api/friend/stop") for u in posted))
check("...and the line stops dancing and says so",
      any("stopped." in t for t, _f, _m in live.state["lines"]) and
      not any(live.NOTE_A in t or live.NOTE_B in t for t, _f, _m in live.state["lines"]))

# cancel() clears busy and THEN cancels, which calls landed() straight
# back with error="cancelled". Without the guard there, that prints
# "no luck: cancelled" under the line that already says `stopped.`
before = len(live.state["lines"])
class FakeCancelled(FakeReply):
    status = None
    ok = False
    error = "cancelled"
# NOT deliver(): the point is that nothing is in flight, which is the
# state cancel() leaves behind. Arming it would test the opposite.
live.landed(FakeCancelled({}))
check("a reply for a cancelled request is dropped, not printed",
      len(live.state["lines"]) == before)
live.net.post = _realpost



# ---- an app that broke ---------------------------------------------
# THE HOLE THIS FILLS: the server can tell whether generated code parses
# and imports, and cannot tell whether it RUNS. A `TypeError: can't
# convert tuple to int` on line 33 of frame() gets past every check
# there is, the app is quit by the host, and the person is left at the
# prompt holding a traceback about code they did not write. Friend never
# heard a word about it, because by then friend is backgrounded.
#
# So there are three routes in and all three are here: the launch that
# throws (recorded by ui itself), the crash that happens LATER in the
# app's own frame (recorded by the host and read when friend comes back
# to the screen), and `fix` typed at the prompt.
live.state["busy"] = None
live.state["fixing"] = False
live.state["broke"] = None
ui.clear_crash()

try:
    os.mkdir(ROOT + "/boom")
except OSError:
    pass
with open(ROOT + "/boom/main.py", "w") as _f:
    _f.write("import ui\n"
             "scr = ui.UIScreen('boom')\n"
             "raise TypeError(\"can't convert tuple to int\")\n")
try:
    live.run_app("boom")
    check("an app that will not start raises", False, "it did not")
except Exception:
    check("an app that will not start raises", True)
crash = ui.last_crash()
check("...and the MACHINE recorded it, not just whoever was watching",
      crash is not None and crash["app"] == "boom", str(crash))
check("...with the traceback, which is where the line number is",
      "can't convert tuple to int" in (crash or {}).get("tb", ""))
check("...and a folder here is something that CAN be repaired",
      ui.repairable("boom") and not ui.repairable("tracker"))
check("...and a half-built app is not left in the task bar",
      "boom" not in ui.running)

# THE SMOKE CHECK. An app that runs is started, driven a few frames and
# put away again — the whole point being that it is gone afterwards, and
# that friend is what is on screen. A test that left it up would be
# testing `/run`.
with open(ROOT + "/boom/main.py", "w") as _f:
    _f.write("import ui\n"
             "class Boom(ui.App):\n"
             "    def build(self):\n"
             "        self.n = 0\n"
             "    def frame(self):\n"
             "        self.n += 1\n"
             "        open('%s/boom/ran', 'w').write(str(self.n))\n"
             "        return True\n"
             "Boom().present()\n" % ROOT)
live.smoke("boom")
with open(ROOT + "/boom/ran") as _f:
    ran = int(_f.read())
check("the check after a write really runs the app's frames",
      ran == live.SMOKE_FRAMES, str(ran))
check("...and puts it away again", "boom" not in ui.running)
check("...leaving friend on screen", ui.current() is w.ui)

# ...and one that breaks on a LATER frame, which is the case the server
# cannot see and `/run` alone would not catch either — it starts fine.
with open(ROOT + "/boom/main.py", "w") as _f:
    _f.write("import ui\n"
             "class Boom(ui.App):\n"
             "    def build(self):\n"
             "        self.n = 0\n"
             "    def frame(self):\n"
             "        self.n += 1\n"
             "        if self.n > 1:\n"
             "            raise TypeError(\"can't convert tuple to int\")\n"
             "        return True\n"
             "Boom().present()\n")
try:
    live.smoke("boom")
    check("a crash on a LATER frame is caught by the check", False,
          "it did not raise")
except Exception as e:
    check("a crash on a LATER frame is caught by the check",
          "tuple" in str(e), str(e))
check("...and that app is put away too", "boom" not in ui.running)
check("...and friend is back on screen", ui.current() is w.ui)

# AN APP THAT BUILDS AND NEVER PRESENTS IS A FAILURE, not a pass. This
# returned normally after note()ing the complaint, which the caller
# reads as success — so friend printed "it built but never showed
# itself" and "...and it ran for 30 frames without breaking" one line
# apart, about an app that never appeared. Reported from a Tulip
# exactly that way.
with open(ROOT + "/boom/main.py", "w") as _f:
    _f.write("import ui\n"
             "class Boom(ui.App):\n"
             "    def frame(self):\n"
             "        return True\n"
             "Boom()\n")           # ...and never .present()
try:
    live.smoke("boom")
    check("an app that never presents itself FAILS the check", False,
          "it returned as though it had passed")
except Exception as e:
    check("an app that never presents itself FAILS the check",
          "present()" in str(e), str(e))
check("...and friend is still the app on screen", ui.current() is w.ui)
check("...and friend was not the thing quit", w.ui.running)
# ...AND THE SCREEN IT DID BUILD IS PUT AWAY. A UIScreen registers
# itself when it is CONSTRUCTED, so `Boom()` is in ui.running and in the
# task bar the instant that file runs — presenting has nothing to do
# with it. smoke() used to tear down `ui.current()`, which on THIS path
# is friend, so it quit nothing and left a slot that does nothing for
# the rest of the session; the next attempt then de-duplicated to
# `boom 2`. It is the dead slot run_app's docstring is about, arriving
# by the one door run_app cannot see — from its side the launch
# returned. Every check below inherited the mess, which is how one
# missing teardown read as six unrelated failures.
check("...and the screen it DID build is not left in the task bar",
      "boom" not in ui.running, str(sorted(ui.running)))

# WHAT LANDING A REPLY NOW DOES: writes, then checks. The note has to
# say both, or an app that was written and never started reads as one
# that was written and works.
live.state["app"] = "boom"
live.state["fixing"] = False
posted = []
# The body is a JSON STRING under `body=`, not a `json=` kwarg —
# net.py takes bytes and has no serialiser of its own.
live.net.post = lambda url, **kw: (posted.append(kw.get("body")), FakeReq())[1]
deliver(FakeReply({"files": {"main.py": "import ui\n"
                             "class Boom(ui.App):\n"
                             "    def frame(self):\n"
                             "        return True\n"
                             "Boom().present()\n"},
                   "note": "fixed", "assets": [], "problems": []}))
check("a write asks for the app to be started", live.state["smoke"] is True)
ui.tick()
check("...and the frame does it, then says it starts",
      any("without breaking" in t for t, _f, _m in live.state["lines"]))
check("...without leaving it running", "boom" not in ui.running)

# ...and when it does NOT start, the traceback goes straight back up
# with no question asked. They asked for a working app.
with open(ROOT + "/boom/main.py", "w") as _f:
    _f.write("raise TypeError(\"can't convert tuple to int\")\n")
live.state["fixing"] = False
live.state["smoke"] = True
posted = []
ui.tick()
check("a broken app is reported", any("did not start" in t
                                      for t, _f, _m in live.state["lines"]))
check("...and repaired without being asked",
      any("tuple to int" in str(p) for p in posted), str(posted))
check("...ONCE. A second failure stops rather than looping on somebody's "
      "quota", live.state["fixing"] is True)
live.state["smoke"] = True
posted = []
ui.tick()
check("...so the second time it says so and sends nothing",
      not posted and any("still broken" in t
                         for t, _f, _m in live.state["lines"]), str(posted))
# THAT REPAIR IS STILL IN FLIGHT. It is a real request — that is the
# point of the two checks above — so the machine is still thinking, and
# the next scenario is about one that is NOT. Every other block here
# ends the same way; this one could not, back when the repair never
# went out at all.
live.cancel()

# ---- the crash friend never saw ------------------------------------
# The app was started, ran for a while, and threw in its own frame. The
# HOST caught that, printed it at the prompt and quit it; friend was
# backgrounded and heard nothing. Coming back to the screen is when it
# finds out.
live.state["fixing"] = False
live.state["broke"] = None
ui.note_crash("boom", "boom", "Traceback (most recent call last):\n"
              "  File \"main.py\", line 33, in frame\n"
              "TypeError: can't convert tuple to int\n")
live.crash_notice()
check("friend is told what died while it was away",
      any("boom crashed while it was running" in t
          for t, _f, _m in live.state["lines"]))
check("...naming the error, which is the line worth reading",
      any("can't convert tuple to int" in t
          for t, _f, _m in live.state["lines"]))
check("...and it ASKS rather than spending a generation on its own",
      live.state["busy"] is None)
before = len(live.state["lines"])
live.crash_notice()
check("...and says it once, not every time you switch back",
      len(live.state["lines"]) == before)

posted = []
w.submit("/fix")
check("/fix hands the traceback back", any("line 33" in str(p)
                                           for p in posted), str(posted))
live.cancel()

# `fix` AT THE PROMPT is the same thing for somebody who never had
# friend open: it defers to friend's own frame rather than opening a
# folder from inside the REPL's exec.
live.state["app"] = None
live.state["fixing"] = False
live.fix_now("boom", "Traceback:\n  File \"main.py\", line 33\n"
                     "TypeError: can't convert tuple to int\n")
check("`fix` at the prompt asks rather than acting in place",
      live.state["fixme"] is not None and live.state["app"] is None)
posted = []
ui.tick()
check("...and the frame opens the folder that died",
      live.state["app"] == "boom")
check("...and asks for the repair", any("line 33" in str(p) for p in posted),
      str(posted))
live.cancel()
live.net.post = _realpost

# ------------------------------------------------- the wait music resumes
# Tab away while friend thinks and the music stops — what you were
# waiting for is not on screen. Tab BACK and it comes back WHERE IT
# LEFT OFF: same step, same place in the arpeggio, fading in. Reported
# as tab-away-tab-back silence.
_m = live.state["music"]
if _m["snd"] is not None:
    live.music_start()
    for _ in range(40):                    # walk the tune somewhere
        live.music_frame()
    _step = _m["step"]
    check("the music runs while thinking", _m["on"] and _step > 0,
          str(_step))
    live.state["busy"] = object()          # a request still in flight
    # A REAL tab-away: present the REPL, which deactivates friend.
    # Calling deactivate() by hand leaves friend still "current", and
    # present() on the current screen returns early — activate would
    # never run and the test would be checking nothing.
    repl.present()
    check("tabbing away stops it", not _m["on"])
    w.ui.present()
    check("tabbing back RESUMES it", _m["on"])
    check("...where it left off, not from the top",
          _m["step"] >= _step, str((_m["step"], _step)))
    check("...fading in, not slamming", _m["fade_to"] == 1.0
          and _m["fade"] < 1.0, str(_m["fade"]))
    live.state["busy"] = None
    live.music_stop()
    # ...and with NOTHING in flight, coming back stays quiet.
    repl.present()
    w.ui.present()
    check("with no request in flight, coming back stays quiet",
          not _m["on"])
else:
    check("the music runs while thinking (no AMY on this build)", True)


# ------------------------------------------------- the gate
# Signed out, friend is a SIGN that points at settings: orange text,
# the whole transcript tappable, and coming back greets you by name.
# REBOUND first: the restart test reimported the module, so the names
# bound at the top of this file point at the DEAD one — a write there
# is a write into a transcript nobody draws.
live = sys.modules["friend"]
w = live.screen
st = live.state


def alltext():
    """The transcript as one string — wrapping splits any phrase this
    would search for across lines."""
    return " ".join(t for t, _fg, _m in st["lines"])


prefs.set("world_token", "")
check("signed out fails the gate", not live._gate_ok())
live.gate_show()
check("the gate says so in the transcript",
      st["gated"] and "logged into Tulip World" in alltext(),
      alltext()[-120:])
_gates = alltext().count("Tap here")
type_line("make me a game")
check("a gated line is refused, message repeated",
      st["gated"] and st["busy"] is None
      and alltext().count("Tap here") == _gates + 1,
      str(alltext().count("Tap here")))
live.touch(surfer.TOUCH_DOWN, 400,
           live.GY + (live.R_CHAT + 1) * live.CH)
check("a tap on the message heads for settings' World tab",
      ui.settings_page_asked() == "world")
prefs.set("world_token", "tok")
prefs.set("world_name", "tester")
repl.present()
w.ui.present()
check("coming back signed in greets by name",
      not st["gated"] and "Hey tester" in alltext(),
      alltext()[-120:])

# SIGNING OUT WHILE FRIEND IS OPEN, which is the half that was missing
# and the way this actually broke. The block above signs out and then
# calls `gate_show()` BY HAND, so it only ever proved that a gate which
# is already up stays up — the question of who puts it up was never
# asked. Nobody did: `activate` only ever turned the gate OFF, so a
# session that started signed in stayed open for business for ever, and
# the server logged the generation against no account at all.
prefs.set("world_token", "")
repl.present()
w.ui.present()                     # the trip to settings and back
check("signing out while friend is open gates it again", st["gated"])

_gates = alltext().count("Tap here")
type_line("make me a game")
check("a line typed after signing out never leaves the machine",
      st["busy"] is None and "make me a game" not in alltext()
      and alltext().count("Tap here") == _gates + 1)

# ...AND THE FLAG IS NOT THE GUARANTEE. `reply()` is reached directly by
# `ask_repair` — the automatic crash repair and `/fix` — which never
# goes near submit() or the gate, so a request nobody typed could still
# be sent. It is also the only thing that can catch `world.logout()` at
# the prompt, where friend never leaves the screen and no activate hook
# ever runs. So the check is at the send, on the LIVE answer, and a
# stale False here must not be enough.
st["gated"] = False
st["app"] = "ball"
live.reply("It does not run. Fix this and change nothing else: boom")
check("reply refuses without a live sign-in, whatever the flag says",
      st["busy"] is None and st["gated"])

prefs.set("world_token", "tok")     # leave the machine as it was found

print("OK" if not fails else "FAIL: %d" % len(fails))
sys.exit(1 if fails else 0)
