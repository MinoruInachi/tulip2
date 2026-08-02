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

import friend                        # noqa: E402  (after surfer.init)

app = friend.screen
app.present()
scr = app.ui
st = app.state
lay = app.layout()


def texts():
    return [t for t, _fg, _mark in st["lines"]]


def type_line(s, enter=True):
    for ch in s:
        surfer._key(surfer.KEY_TEXT, ch, False)
    if enter:
        surfer._key(surfer.KEY_ENTER, "", False)
    ui.tick()


# ---- the keyboard, all the way through -----------------------------
before = len(st["lines"])
type_line("hello friend")
said = texts()
check("a typed line reaches the transcript",
      any(t.startswith("> hello friend") for t in said))
# It no longer ECHOES: with nothing open, a line is read as the answer
# to "what shall we work on", and a two-word answer is not a name.
# A SLASH IS A COMMAND AND ANYTHING ELSE IS A REQUEST, always — `new X`
# used to switch apps when nothing was open and be a change request when
# something was, which rewrote somebody's app when they meant to start a
# fresh one.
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
w = ui.start("friend").owner      # the App behind the screen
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
w.submit("new ball")
check("...nor does the bare command", live.state["app"] is None)
w.submit("/new ball")
check("`/new ball` opens a folder", live.state["app"] == "ball")
w.submit("new pong")
check("...and `new pong` with one open is caught, not sent",
      live.state["app"] == "ball" and live.state["busy"] is None
      and any("with a slash" in t for t, _f, _m in live.state["lines"]))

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

sent = live.read_app("ball")
check("an existing app is read back to be CHANGED",
      "UIScreen" in sent.get("main.py", ""), sent)
check("...but baked art is NOT sent back", "assets.py" not in sent)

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
check("...in music notes the mono font can draw",
      (live.NOTE_A in a or live.NOTE_B in a) and
      all(ord(c) in surfer.font(ui.FONT_MONO).codepoints()
          for c in (live.NOTE_A, live.NOTE_B)))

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


print("OK" if not fails else "FAIL: %d" % len(fails))
sys.exit(1 if fails else 0)
