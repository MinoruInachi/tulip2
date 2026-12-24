"""Tulip 2's app model: several apps alive at once, one on screen.

Ported from tulipcc's ui.py, with LVGL replaced by surfer nodes. A
UIScreen is a group to put widgets in, a name, and four optional hooks.

AN APP IS A `ui.App`, which is a thin wrapper over one:

    class Myapp(ui.App):
        def build(self):                 # once, while the screen is made
            self.beats = 0
            self.ui.add(surfer.label("hello", 10, 10))

        def frame(self):                 # every frame; False quits
            self.beats += 1
            return True


    Myapp().present()

Its state is ATTRIBUTES. The machine is on `self.ui` and six names are
reserved — `ui` and the five hooks — so `self.name`, `self.group` and
everything else are the app's own. The name on the task bar comes from
the class, lower-cased. See App's own docstring for why it wraps a
UIScreen rather than subclassing one.

    build(self)        once, while the screen is being made
    activate(self)     became the visible app
    deactivate(self)   another app took over; still running, no frames
    closing(self)      going away for good; False REFUSES the quit
    frame(self)        once per frame while active; False quits

THE ONE RULE that differs from how tulip2 apps used to be written: the
HOST owns the frame loop. An app must build its UI and return — it may
not sit in `while surfer.tick()`, because a loop that never returns is a
loop no other app can run beside. Per-frame work goes in `frame`, which
is called only while the app is on screen.

`ui.UIScreen` is still there and still works, for a screen with no class
behind it — the REPL is one. Its hooks are then callbacks taking the
screen (`frame(scr)`, `quit(scr)`), and `quit` is what `closing` renames.

Backgrounded apps are FULLY SUSPENDED: hidden, and frame() stops being
called, so a game's loop sleeps with no code of its own. Anything running
in C carries on — AMY keeps sequencing, so a drum machine still plays
while you read the REPL; only its on-screen playhead pauses.

The chrome is a TASK BAR along the bottom (taskbar.py), always there, and
the screen an app gets is `APP_H` tall rather than `H`. It used to be
floating switch/quit/apps buttons sitting on top of the running app,
which is a rectangle an animating app damages every frame and the chrome
then has to be repaired over — see taskbar.py for why that had to go.
"""
import os
import sys
import time

import prefs
import surfer

import appicon
import art

# ---- the screen: ASK, never write one down ---------------------------
#
# THE MACHINE ANSWERS; this file guesses only where nobody can. It is the
# desktop, the browser, iOS, and two different device panels, so a screen
# size written down here is right for at most one of them:
#
#   device   `c_panel.size()`  the panel that is actually plugged in
#   iOS      `c_ios.screen()`  the viewport in UIKit points
#   web      `c_web.screen()`  the viewport in CSS pixels
#   desktop  the default below, or TULIP_SCREEN=402x874 to pretend
#
# Each reports THE SCREEN — what surfer composes — which on the 8.8" is
# the transpose of the panel's own 480x1920 raster, because the P4 hal
# turns each dirty rect on the way to the scanout (PANEL_ROT in
# drivers/port_p4.c).
#
# Getting this wrong is not a layout bug, it is a MEMORY bug.
# `surfer.init(W, H)` sizes surfer's idea of the screen while the
# framebuffer is the panel's, so a disagreement composes W-wide rows into
# the wrong stride — 1024 into 480 writes 1088 bytes past the end of
# every row. It boots, banners, and dies seconds later somewhere in the
# Python heap. drivers/port_p4.c shouts about the mismatch on the
# console; asking is how it stops happening in the first place.
#
# The DPI rides along because a pixel is not a length. See SCALE below.
_DEFAULT = (1024, 600, 169)     # the 7" EK79007, and what a desktop pretends


def _ask_screen():
    """(w, h, dpi) from whoever on this target actually knows."""
    for mod, fn in (("c_panel", "size"), ("c_ios", "screen"),
                    ("c_web", "screen")):
        try:
            got = getattr(__import__(mod), fn)()
        except Exception:       # noqa: BLE001 — not this target, or too early
            continue
        if got and len(got) >= 2 and got[0] > 0 and got[1] > 0:
            return (int(got[0]), int(got[1]),
                    int(got[2]) if len(got) > 2 and got[2] else _DEFAULT[2])
    # ...and the desktop, where the window is whatever we ask for and so
    # is the one target that can PRETEND to be any of the others.
    # TULIP_SCREEN=402x874 boots the machine an iPhone's shape without an
    # iPhone, which is the only way most of this gets tested at all.
    # os.getenv is unix-only (the esp32 port has no environment), and the
    # loop above has already answered on every target that is not unix.
    try:
        w, h = os.getenv("TULIP_SCREEN").lower().split("x")
        return int(w), int(h), int(os.getenv("TULIP_DPI") or _DEFAULT[2])
    except Exception:           # noqa: BLE001 — unset, or not a size
        return _DEFAULT


W, H, DPI = _ask_screen()

# ---- ...and what a pixel is WORTH ------------------------------------
#
# A PIXEL IS NOT A LENGTH, and every hit box in this machine is really a
# statement about a fingertip: 6.9 mm is Apple's floor, 9.0 Google's, and
# a fingertip patch is 8-10. Those are millimetres, so the pixel count
# that satisfies them is a fact about the SCREEN — 54 px is 8.1 mm on the
# 7" panel (169 dpi) and 6.1 on the 8.8" (224), which is under the floor
# on a panel with FINER pixels. The bar used to answer that with a
# hardcoded 1.5x for one panel; this is the same answer derived from the
# thing that actually causes it.
#
# So chrome is sized in POINTS and multiplied by SCALE. A point is
# 1/160 inch — Android's dp, near enough iOS's 1/163 that no target
# needs to care — and SCALE is px per point:
#
#   7" 1024x600    169 dpi -> 1.06 -> 1.0     (unchanged)
#   8.8" 1920x480  224 dpi -> 1.40 -> 1.5     (was a hardcoded hack)
#   iPhone, web    points already -> 1.0
#
# QUANTISED TO A QUARTER, and that is not tidiness. Two things here are
# baked pictures at a fixed size — the task bar's icons, an app's 32 px
# icon — and a sprite scaled by 1.06 is a soft picture with a seam in it
# for no visible gain, where 1.5 is a scale the eye reads as deliberate.
# It also keeps `px()` from rounding two things sized off one constant to
# a pixel apart. The quarter step lands the 8.8" on exactly the 1.5 that
# was arrived at by eye, which is the check on the arithmetic.
SCALE = max(1.0, int(DPI / 160.0 * 4 + 0.5) / 4.0)


def px(n):
    """Points -> pixels on this screen. Rounded once, here."""
    return int(n * SCALE + 0.5)


# The screen in POINTS: what a layout that wants to be about FINGERS
# rather than about pixels should ask. Apps still draw in pixels — ui.W
# and ui.H — and on every target but the 8.8" the two are the same number.
W_PT, H_PT = int(W / SCALE), int(H / SCALE)

# SCREEN SHAPES, not screens. An app that lays out differently on the
# 8.8" bar or on a phone held upright asks these rather than testing for
# a resolution: "1920x480" is a fact about one piece of hardware where
# "much wider than it is tall" is the thing that actually changes a
# layout. midicontrol was the first to want WIDE; the task bar is the
# first to want TALL.
#
# 3 separates the 8.8"'s 4.0 from the 7"'s 1.71 with room either way.
# TALL is just PORTRAIT and deliberately not a ratio to match: a phone
# is 2.2 and an iPad 1.4, and both want the same answer — lay out down
# the screen, and expect no room across it. Nothing decides a WIDTH from
# this; the bar measures the room it actually has.
WIDE = W >= 3 * H
TALL = H > W

# The task bar owns the bottom strip and is ALWAYS on screen, so an app's
# screen is this tall. Apps should lay out against APP_H; anything drawn
# below it is behind the bar. (W is unchanged — the bar is full width.)
#
# 54 POINTS, not 40 and not 54 pixels. At the 7" panel's 169 dpi a pixel
# is 0.15 mm, so a 40px bar made every target in it 6.0 mm TALL at best —
# under Apple's 6.9 mm floor and well under Google's 9.0, against a
# fingertip patch of 8-10. Vertical is the binding constraint: nothing in
# the bar can be taller than the bar, so no amount of invisible margin
# fixes it. 54 pt buys 8.6 mm on any screen that reports its dpi
# honestly, and costs 54 px of app height on the 7" (2.5%) — the Windows
# 95 trade this bar already made once, going 34 -> 40 for this reason.
#
# It was a hardcoded 1.5x on the 8.8" and an auto-hide with it. The 1.5
# is now what SCALE derives on its own; the auto-hide is gone. It bought
# the strip's 81 rows back out of 480 by sliding the bar away ten seconds
# after boot, and the price was a two-finger swipe to get it back — a
# gesture the app underneath also sees, on the one panel whose apps are
# most cramped. Always-on is what every other target does and what the
# reserved strip was designed around; the 8.8" gets 399 rows and the same
# machine as everywhere else.
def _board():
    """The board name the firmware was built for ("EV", "TAB5", ...), or
    None where there is no board (desktop, web)."""
    try:
        import c_amy
        b = c_amy.pins().get("board")
        if b:
            return b
    except Exception:           # noqa: BLE001 — no c_amy, or no pins()
        pass
    # the desktop has no board; TULIP_BOARD=TAB5 beside TULIP_SCREEN and
    # TULIP_DPI pretends to be one, the way those two pretend a screen
    try:
        import os
        return os.getenv("TULIP_BOARD")
    except Exception:           # noqa: BLE001 — os.getenv is unix-only
        return None


# 54 points is 8.6 mm, a fingertip with margin. The Tab5 is the exception:
# its screen is 5" and 294 dpi, so the same 8.6 mm is 95 px of 720 -- 13%
# of the glass, against 9% on the 7" -- and the bar read as far too thick
# beside text that does not scale. It went to 44 and then, asked for
# thinner still, to 36: 5.7 mm, 63 px, under Apple's 6.9 mm floor. The
# buttons it draws shrink with it (taskbar.BTN_H) and every hit box is
# still the full height of the strip.
_BAR_PT = {"TAB5": 36}
BAR_H = px(_BAR_PT.get(_board(), 54))

# An app's screen. The bar is reserved rather than overlaid, on every
# target, so this is simply what is left. Apps lay out against it and
# need know nothing else.
APP_H = H - BAR_H

# ---- FIT: an app laid out for 1024x546, on a bigger screen -----------
#
# Every app here was laid out by eye on the 7" panel: 1024 wide, 546 of
# app above the bar. SCALE (above) cannot carry that layout anywhere,
# because it is a statement about FINGERS: the Tab5's 1280x720 is 294 dpi,
# SCALE 1.75, and a 1024-wide design at 1.75 is 1792 px. What a design in
# pixels wants on a bigger screen is the other number -- how much bigger
# the ROOM is -- so the panel that filled the 7" fills this one too, with
# its parts the same fraction of it instead of a 1024x546 island in the
# top-left corner and a fifth of the glass left empty.
#
#   1024x600 (546 of app)          1.0   unchanged, by construction
#   1280x720 (657 of app, Tab5)    1.2   min(1.25, 1.203)
#   1920x480, a phone              1.0   never SHRINK: under 1.0 a
#                                        layout is a different design
#
# Quantised DOWN to a twentieth, so the room is never overfilled and two
# things sized off one constant cannot round a pixel apart.
#
#   ui.fit(396)       a coordinate or a size from the 1024 design
#   ui.face(name)     the face that is the same size at FIT
#
# fit(n) is n exactly at FIT 1.0, which is the contract every app leans
# on: a 1024x600 machine draws the same pixels it always did.
DESIGN_W, DESIGN_H = 1024, 546
FIT = max(1.0, int(min(W / DESIGN_W, APP_H / DESIGN_H) * 20) / 20.0)


def fit(n):
    """A length from the 1024x546 design, on this screen. Rounded half
    away from zero, so fit(-n) == -fit(n)."""
    if FIT == 1.0:
        return int(n)
    v = n * FIT
    return int(v + 0.5) if v >= 0 else -int(-v + 0.5)


# Faces come in a few sizes and nothing in between, so a face is matched
# by LINE HEIGHT (what a layout reserves for it) to the nearest one in
# the same family. Measured off surfer's registry: a ui16 line is 22 px,
# and 22 x 1.2 is 26.4, which is nearer ui16's 22 than ui23's 32 -- so at
# FIT 1.2 ui12 -> ui16, ui16 stays, ui28 -> ui36. A face in no family
# here (the bitmap monos, whose cell IS the layout) is left alone.
_FACE_FAMILIES = (
    (("ui12", 17), ("ui16", 22), ("ui23", 32), ("ui28", 38), ("ui36", 48),
     ("ui48", 65)),
    (("helvR08", 12), ("helvR10", 16), ("helvR12", 18), ("helvR14", 20),
     ("helvR18", 27), ("helvR24", 35)),
    (("helvB08", 12), ("helvB10", 16), ("helvB12", 18), ("helvB14", 21),
     ("helvB18", 27), ("helvB24", 35)),
    (("ncenR08", 12), ("ncenR10", 16), ("ncenR12", 17), ("ncenR14", 20),
     ("ncenR18", 26), ("ncenR24", 36)),
    (("kpixel16", 12), ("kpixel32", 24), ("kpixel48", 36), ("kpixel64", 48)),
    (("kmini16", 20), ("kmini32", 40)),
)


def face(name, k=None):
    """The face in `name`'s family nearest `name`'s size times FIT (or
    times `k`). `name` itself where FIT is 1.0 or it has no family."""
    k = FIT if k is None else k
    if k == 1.0 or not name:
        return name
    for fam in _FACE_FAMILIES:
        for n, lh in fam:
            if n == name:
                want = lh * k
                best = min(fam, key=lambda e: (abs(e[1] - want), e[1]))
                return best[0]
    return name

# What the host loop paces itself to when no app has asked for something
# else. NOT a preference: surfer.frame_rate(0) means UNCAPPED, and with
# nothing damaged a tick costs ~0.02 ms, so an unpaced loop spins at
# thousands of empty frames a second and holds a core at ~99% (measured
# on the P4X with gamma9001 idle). One vsync per frame is all a REPL or a
# settled app can use.
#
# An app that wants a different rate calls surfer.frame_rate(n) on
# activate and hands it back with release_frame_rate() -- NOT
# frame_rate(0), which hands back no pacing at all.
HOST_FPS = 60


# ...and the browser does not honour it, which is why the rate goes
# through HERE rather than straight to surfer. `surfer.frame_rate` is a
# vsync DIVISOR, waited on inside `tick()` — and on web that wait is a
# no-op by necessity: the tab's loop is requestAnimationFrame and a
# blocking wait would stall the page. So a game asking for 30 got
# whatever the display runs at, which is 60 on a phone and **120 on a
# ProMotion screen**: parallax played at two to four times its own speed,
# reported from the deployed page as "it feels fast to control".
#
# So the divisor is enforced in Python on the one target that ignores it,
# by DROPPING the frames in between — which is exactly what the divisor
# does on the device, where `tick()` waits N vsyncs and the app's own
# `frame()` runs once per N. Nothing an app can see differs.
#
# Timed, not counted: a rAF is 8.3 ms on one screen and 16.7 on another,
# so counting them would fix the phone and break the laptop.
_rate = [HOST_FPS, 0]           # fps asked for, when the next one is due
_WEB = sys.platform == "webassembly"


def frame_rate(fps):
    """Ask the host for a frame rate, and mean it on every target.

    Returns the rate actually in force. Apps should use this rather than
    `surfer.frame_rate` — see the note above.
    """
    hz = surfer.frame_rate(fps)
    _rate[0] = fps if fps and fps > 0 else 0
    _rate[1] = 0
    return float(fps) if (_WEB and _rate[0]) else hz


def release_frame_rate():
    """Give the host its pacing back. The mirror of an app's frame_rate()."""
    frame_rate(HOST_FPS)


def due():
    """Is this the frame we want? (Always yes where the host paces us.)"""
    if not _WEB or _rate[0] <= 0:
        return True
    now = time.ticks_ms()
    period = 1000 // _rate[0]
    nxt = _rate[1]
    if nxt and time.ticks_diff(now, nxt) < 0:
        return False
    # anchor on the cadence, but never bank a BACKLOG: a tab that was
    # hidden for a minute gets no rAF at all, and a game that then ran
    # 3600 catch-up frames would teleport rather than resume.
    nxt = nxt + period if nxt else now + period
    if time.ticks_diff(now, nxt) > period:
        nxt = now + period
    _rate[1] = nxt
    return True

# name -> UIScreen for lookup, plus an explicit start-ordered list.
# MicroPython dicts are NOT insertion-ordered (CPython's are, since 3.7),
# so relying on dict order made "switch" cycle by hash — deterministic,
# but not the order the apps started in.
running = {}
_order = []
_current = [None]
# Focus order, most-recently-left first, and never containing the app on
# screen. What quit() hands back to. Distinct from _order, which is START
# order and is what the task bar and ^Tab walk.
_recent = []


# The most apps that can be alive at once, not counting the REPL. This
# is the TASK BAR's number: six slots a page and two pages is what the
# strip can show with the buttons still readable, and an app you cannot
# reach is an app that may as well not be running. It is also a real
# ceiling on surfer's 4096-node pool, which several full panels can
# exhaust between them — but the bar is what sets it.
MAX_APPS = 12


def apps():
    """Every running app, in the order it started. The REPL is first."""
    return list(_order)


# ------------------------------------------------------ the last crash
#
# WHAT DIED, KEPT WHERE SOMETHING ELSE CAN READ IT. tulip.py's crash
# handler prints a traceback and hands the screen back to the REPL, and
# that is where the news used to end: the app that WROTE the broken code
# — friend, in the next window along — never heard a word about it. So
# the machine now remembers its last one.
#
# It lives in ui.py rather than in tulip.py because friend may not
# import tulip (that name BOOTS a Tulip; see synth.py's note), and
# because this is a fact about the app registry, which is ui's. One
# slot, not a log: the question anybody asks is "what broke just now",
# and a queue of these is a machine keeping a grudge.
_crashed = [None]


def tb_text(e, limit=2000):
    """A whole traceback as text.

    `str(e)` is "can't convert tuple to int" — true, and it does not say
    WHICH line, which is the entire difference between a fix and a
    guess. MicroPython has no `traceback` module and `sys.print_exception`
    wants a file-like, so a tiny sink collects it.
    """
    class Sink:
        def __init__(self):
            self.parts = []

        def write(self, s):
            self.parts.append(s)

    sink = Sink()
    try:
        sys.print_exception(e, sink)
        return "".join(sink.parts)[:limit]
    except Exception:                # noqa: BLE001 — a report may not throw
        return "%s: %s" % (type(e).__name__, e)


def note_crash(app, name, tb):
    """Record that `app` died, with its traceback.

    `app` is the MODULE/folder name and `name` is the task bar's, which
    are not the same thing once the bar has de-duplicated a second
    instance to `edit 2` — a repair has to open the folder, so the app
    name is the one that matters and the bar's is only for saying it out
    loud. `n` is a counter, so a reader can tell a crash it has already
    reported from an identical one that has just happened again.
    """
    was = _crashed[0]
    _crashed[0] = {"app": app, "name": name or app, "tb": tb,
                   "n": (was["n"] + 1) if was else 1}
    return _crashed[0]


def last_crash():
    """The last app crash, or None. See note_crash."""
    return _crashed[0]


def clear_crash():
    """Forget it — what a repair, or a clean run, has earned."""
    _crashed[0] = None


def repairable(app):
    """Can this app be opened and rewritten by whatever fixes apps?

    A FOLDER IN THE USER'S OWN DRAWER, and nothing else. The shipped
    apps are frozen into the firmware on two of the three targets and
    have no file to edit at all, so offering to repair `tracker` is an
    offer that cannot be kept.
    """
    return bool(app) and app_folder(app) is not None


def full():
    """Is the machine at its app ceiling? (The REPL does not count.)"""
    return len(_order) - 1 >= MAX_APPS


class TooManyApps(RuntimeError):
    """Raised by UIScreen() when the machine is full.

    A constructor cannot return None, so refusing has to be an exception
    — and it has to be IN THE CONSTRUCTOR, because that is the only gate
    every route goes through. `ui.start()` checks first and never
    reaches it; `ui.run()` at the prompt rides the constructor's own
    refusal (the alert still shows, and the REPL prints this as one
    line); and `edit('a')` at the prompt builds a UIScreen with its own
    hands, as does any app anyone writes. The bar filling up with a
    thirteenth row was exactly that: a rule enforced at the launcher is
    a rule with a door beside it."""


def _room_or_raise():
    if full():
        msg = "You can only boot %d Tulip apps." % MAX_APPS
        alert(msg)
        raise TooManyApps(msg)

# chrome. The bar itself lives in taskbar.py, imported LAZILY (first
# present()) rather than at the top: it needs this module's app model, and
# a top-level import each way is a cycle MicroPython resolves badly.
#
# ...but imported lazily ONCE, into here, and not per call. An `import`
# statement is not free even when the module is already in sys.modules:
# measured on the P4X, `import taskbar` inside a function costs 3.41 ms,
# and this used to sit at the top of tick() — 3.4 ms off EVERY FRAME of
# every app, a fifth of a 60 fps budget, for a name we already had.
# (A built-in C module is far worse still: `import time` in a hot
# function measured 54 ms, because a builtin with a const globals dict is
# never stored in sys.modules and each import rebuilds it. midimon's
# per-message timestamp was doing exactly that.)
_taskbar = [None]


def _bar():
    """taskbar, resolved once."""
    if _taskbar[0] is None:
        import taskbar
        _taskbar[0] = taskbar
    return _taskbar[0]
_popup = [None]         # the launcher, when open
_overlay = [None]       # machine chrome over the APP area (vpad.py's pad):
                        # fronted with the bar so a newly started app's
                        # group cannot bury it
_overlay_tick = [None]  # ...and its per-frame poll, run from tick()
_hl = [None]            # the launcher row lit under a finger
_scrim = [None]         # the tap-anywhere-else catcher, while it is open
_panel_img = [None]     # the launcher's backing image — freed by hand, see below
_panel_at = [None]      # (x, y, w, h) of the panel, for launcher_layout()
_rows_shown = [()]      # [(name, kind)] the root panel drew
_sub = [None, None, None, None, ()]   # cascade: group, image, at, title, names
_bar_sync = [None, -1]  # (bar, scrollview, content_h, view_h), last offset
_sub_sync = [None, -1]  # ...and the cascade's own, same shape
_pending = [None]       # what a tapped row asked for, for the next tick

C_BAR = surfer.rgb(68, 52, 101)
C_PANEL = surfer.rgb(45, 33, 74)
C_TEXT = surfer.rgb(232, 224, 244)
C_TITLE = surfer.rgb(255, 177, 77)
C_ROW = surfer.rgb(23, 16, 43)


# ---- the house faces ----
#
# ONE place, because every app draws with them and the point of a house
# style is being able to change it in a single edit. All surfer built-ins,
# reached by name; nothing is baked in this repo.
#
# These are the ANTIALIASED ramp — Roboto for the UI, JetBrains Mono for
# the console. surfer's fontbake used to read SIZE as ascent-descent, so
# every face came out ~32% smaller than its name, and stb_truetype
# interprets no hints, so a stem thinner than a pixel spread across two
# columns at 30-50% each and never reached ink: `ui12` was a 9.1ppem bake
# with 0.0% solid coverage. With ppem sizes and FreeType's autohinter
# those names finally mean what they say and the stems are solid, which
# is what makes an AA face readable at UI sizes at all.
#
# The bitmap alternative is still there and still good: helvR08/12/18 (a
# separately DESIGNED Adobe X11 bitmap at each size) and bigblue12 for the
# console. Swap these four names to go back.
# ...and the user can change them: prefs holds what they picked (and the
# same defaults), read from their own file at boot. tulip.py loads it
# before anything draws.
#
# ON A SCREEN WITH ROOM (FIT > 1) THE DEFAULTS GROW WITH THE LAYOUT:
# ui12/ui16/ui28 become face()'s answer (ui16/ui16/ui36 at 1.2). A slot
# that still holds the 1024 default is read as "the default" -- prefs
# saves every key, so a machine that ever pressed save holds "ui12"
# without anybody having CHOSEN it -- and anything else is a choice and
# stays. prefs.DEFAULTS follows, so settings' `defaults` button and the
# next save both agree with what is on the glass. Mono is left alone: a
# textgrid that gets more columns is already using the room, and the
# only bigger monos are bitmap faces of a different design.
_FONT_BASE = dict((k, prefs.DEFAULTS.get(k))
                  for k in ("font_small", "font_mid", "font_big"))


def fit_fonts():
    """Scale the house-font defaults to FIT. Idempotent; tulip.py calls it
    again straight after prefs.load(), which replaces what import read."""
    if FIT == 1.0:
        return
    for k, base in _FONT_BASE.items():
        big = face(base)
        if prefs.get(k) == base:
            prefs.set(k, big)
        prefs.DEFAULTS[k] = big


fit_fonts()


def unfit(name):
    """The 1024 face behind a house face fit_fonts() grew, else `name`.
    For chrome sized in POINTS (the task bar), which SCALE already sizes
    and FIT must not size twice."""
    if name in _FONT_BASE.values():     # ui16 is mid's base AND small's
        return name                     # growth: a base is never grown
    for base in _FONT_BASE.values():
        if name == face(base):
            return base
    return name
FONT_SMALL = prefs.get("font_small")
FONT_MID = prefs.get("font_mid")
FONT_BIG = prefs.get("font_big")
FONT_MONO = prefs.get("font_mono")   # the console: a textgrid needs mono

# Button and dropdown labels are drawn inside surfer, which has its own
# default — so the house has to SAY so, or every piece of chrome in the
# system quietly disagrees with the text beside it. Widgets built after
# this call follow (a button bakes its label node when it is made), and
# nothing here is built before it.
#
# It is NOT made at import. surfer's contract is init() first, and this
# module is imported long before tulip.py reaches surfer.init() — which
# on a SOFT RESET is fatal: MicroPython does not clear a C module's GC
# roots on Ctrl-D but does wipe the heap under them, and surfer drops its
# stale roots inside init(). Calling in before that appends to a list
# that no longer exists: a store fault and a dead machine, every Ctrl-D.
# tulip.py makes the call itself once prefs are loaded; a standalone app
# gets it from the first UIScreen, which cannot exist before init either.
_chrome_font = False


def chrome_font():
    """Point surfer's widget chrome at the house face. Idempotent, and
    safe to call only once surfer.init() has run."""
    global _chrome_font
    if not _chrome_font:
        surfer.widget_font(FONT_SMALL)
        _chrome_font = True


def check_fonts():
    """Any house face this build has not got falls back to the default.

    **A SETTINGS FILE THAT PARSES CAN STILL LOCK YOU OUT**, and that is
    what this exists to stop. prefs.py's own header promises "a broken
    file is reported and ignored, so you cannot lock yourself out" — but
    that was only ever true of a file that fails to PARSE. A file that
    reads perfectly and names a face that no longer exists took the boot
    down at `surfer.font(ui.FONT_MONO)`, which is BEFORE there is a
    console to print the traceback to: a black screen and a drop to the
    serial REPL, with nothing on the glass to say why.

    Found on the bench, on a P4X whose saved `FONT_MONO = 'mono16g'`
    predated the font cull that removed it. Nothing was wrong with the
    firmware; the machine had simply remembered a name.

    THE MONO SLOT FALLS BACK TO A MONO FACE. A textgrid sizes its cell
    from 'M' and surfer refuses to build one from a proportional face, so
    handing the console `ui12` here would trade this crash for the next
    one.

    MUST run AFTER `surfer.init()` — `surfer.fonts()` reads the registry,
    and the session boundary rule says nothing may reach surfer before
    that call.
    """
    global FONT_SMALL, FONT_MID, FONT_BIG, FONT_MONO
    have = surfer.fonts()
    mono = surfer.fonts(True)

    def pick(name, key, fixed):
        pool = mono if fixed else have
        if name in pool:
            return name, None
        # the default from prefs.py, then ANY face of the right kind —
        # a fallback that can itself be missing is not a fallback
        for cand in (prefs.DEFAULTS.get(key), (pool[0] if pool else None)):
            if cand and cand in pool:
                return cand, "%s: no font %r, using %r" % (key, name, cand)
        return name, "%s: no font %r and no replacement" % (key, name)

    notes = []
    for name, key, fixed, slot in (
            (FONT_SMALL, "font_small", False, 0),
            (FONT_MID, "font_mid", False, 1),
            (FONT_BIG, "font_big", False, 2),
            (FONT_MONO, "font_mono", True, 3)):
        got, note = pick(name, key, fixed)
        if note:
            notes.append(note)
        if slot == 0:
            FONT_SMALL = got
        elif slot == 1:
            FONT_MID = got
        elif slot == 2:
            FONT_BIG = got
        else:
            FONT_MONO = got
    # printed rather than raised: this runs before the console exists, so
    # stdout (the serial port) is the only place it can be said at all
    for n in notes:
        print("settings: " + n)
    return notes

# ---- what can be run ----
#
# Scanned off sys.path, so a .py dropped next to tulip.py shows up with no
# edit here. The catch: MicroPython cannot enumerate FROZEN modules, and on
# device (and web) every shipped app is frozen — invisible to a directory
# scan. So those are named, and only used where the scan can't see them.
# Two lists because the two builds freeze different sets — keep each in
# step with its manifest.
# What a frozen target can `import` — the boot banner's list, and what
# the launcher scans. MicroPython cannot enumerate frozen modules, so on
# device and on web this tuple IS the answer; on the desktop nothing is
# frozen and the same names are found by scanning sys.path.
#
# ONE LIST FOR BOTH FROZEN TARGETS, because they freeze one manifest
# (bindings/tulip_manifest.py). There used to be a second, WEB_MODULES,
# kept by hand — and it had drifted: it was missing `amy` and `midi`,
# which the web build has frozen all along, as well as atlas and pixie,
# which nothing froze anywhere. `tools/check_manifests.py` compares this
# against what the manifests actually freeze, in `make lint`.
#
# It is a CURATED subset rather than everything frozen: ui, fs, vt,
# taskbar and the baked `_assets` tables are all frozen too and are not
# things to type at a prompt. FROZEN_APPS below is the narrower subset
# that is an app — the launcher's list.
FROZEN_MODULES = ("amy", "amyboard", "anim", "appdata", "appicon",
                  "appshot", "art", "atlas", "audiofile", "audioview", "beatexport",
                  "bt", "btmidi", "camera", "cc", "clock", "cvbench", "cvgate", "cvnote", "cvscope", "exclusive",
                  "editor", "files", "fontshow", "forest",
                  "friend", "gamma9001", "gate", "hwtest", "isostage", "lifetv",
                  "lowpoly", "midi", "midicontrol", "midimon", "music",
                  "nes", "net", "oscdemo", "padtest", "parallax", "pattern",
                  "pixie", "player", "prefs", "pulse", "rack", "sd", "sdbench", "servers",
                  "screenshare", "settings", "shaders", "solitaire", "splash", "ssh",
                  "sshclient", "sshcrypt", "sting", "stings", "synth",
                  "task", "tasks",
                  "tb303", "tweens",
                  "update", "usbdisk", "viewfinder", "voices", "vpad", "vumeter", "widgets", "wifi",
                  "world", "worldnet")
# ...plus these on the DEVICE only, and they are the only three that
# differ: two benchmarks and a frame profiler, all of which measure a
# board and none of which is an app (they print rather than present, so
# FROZEN_APPS is right not to carry them).
DEVICE_MODULES = ("amybench", "bench", "framebench")

# on the path but not things to type at a prompt: the environment itself,
# its tests, and the generated data/asset tables that apps import
_NOT_MODULES = ("tulip", "repl", "main", "boot", "setup", "test_surfer",
                "fs", "pysh", "vt", "edit", "hexdump", "tulip_pye", "ui",
                "txcalls",
                "wifi",
                "task", "net", "clock", "amyoled", "amyworld",
                "patches",            # a data table, like voices_patches
                "prefs", "taskbar")   # plumbing
_DATA_TAILS = ("_assets", "_sounds", "_patches", "_font", "_models")


# FOLDERS `_launch` PUT ON `sys.path`, so `modules()` can leave them
# alone. Recorded rather than DETECTED, and the difference is not
# academic: the obvious test — "a directory holding a main.py is an app
# folder" — classifies the USER'S DRAWER as an app the moment somebody
# leaves a stray main.py in it, which one real machine had; and on the
# DEVICE the drawer is `/`, where MicroPython's own boot main.py lives,
# so every board would have listed nothing at all. `_launch` is the only
# thing that ever adds one of these, so `_launch` is what knows.
_launched_paths = set()


def modules():
    """Sorted names the user can `import` from here.

    **AN APP FOLDER IS NEVER SCANNED, and that was a real bug on
    somebody's machine.** `_launch` puts a folder app's directory on
    `sys.path` and never takes it off — deliberately, since the app
    imports its companions lazily while it runs — and this walked
    `sys.path`. So the moment you RAN a downloaded app, every `.py`
    beside its main.py became a name in this list: `plop_splat` shipped
    with its author's own undo history (`main_pre_gemini.py`,
    `main_pre_classes.py`, `main_pre_cleanup.py`), each one a copy of
    main.py declaring a UIScreen, so `is_app` said yes to all three and
    the launcher grew three apps nobody wrote. Reported as the app
    having "uploaded a bunch of files to my Yours folder", which is
    exactly what it looks like from outside and is not what happened:
    the files were always in the folder, and the LIST went and found
    them.

    So a directory holding `main.py` contributes its own name and
    NOTHING ELSE. That is the rule stated plainly — one launcher entry
    per app folder, and only for a folder with a main.py in it — and it
    holds however the folder got onto the path.

    What is left to scan is therefore the drawers apps actually live in
    (`fs.roots()`: the user directory and a mounted card, both on
    `sys.path` from `fs.setup`) and the shipped directories, which is
    the other half of the same rule.
    """
    g = _modules_steps()
    try:
        while True:
            next(g)
    except StopIteration as e:
        return e.value


# EXCLUSIVE APPS IN THE DRAWER: name ("game.tx") -> its path, as the
# last scan found them. A .tx is not a module -- nothing imports it --
# but it is something the launcher can start, so the scan that already
# lists the drawer notes them on the way past rather than listing a
# slow card a second time. The launcher files them under Yours.
_tx_found = {}


def tx_apps():
    """The exclusive apps (.tx files) the last scan found, sorted."""
    return sorted(_tx_found.keys())


def tx_path(name):
    """Where a .tx the launcher listed lives; the name itself if this
    scan never saw it (a path typed at the prompt)."""
    return _tx_found.get(name, name)


def is_tx(name):
    return isinstance(name, str) and name.lower().endswith(".tx")


def _start_tx(name):
    """Run an exclusive app. Through the HOST where there is one, which
    keeps the radio and Bluetooth polled and, in a browser, hands the
    program to the frame loop instead of blocking; never `import
    tulip`, which boots a second machine."""
    path = tx_path(name)
    host = sys.modules.get("tulip")
    run_ = getattr(host, "exclusive", None)
    try:
        if run_ is not None:
            return run_(path)
        import exclusive
        return exclusive.run(path)
    except Exception as e:           # noqa: BLE001 -- said, not raised:
        alert("%s will not run: %s" % (name, e))   # a tap has no prompt
        return None


def _modules_steps():
    """modules() as a generator: it yields after each directory listing
    and after each entry it had to stat, and RETURNS the sorted names.
    modules() drains it in one go; the launcher's background rescan
    (_rescan_steps) steps it a frame at a time, because on a mounted
    card the listing is slow and each stat is tens of milliseconds."""
    import os
    names = {}
    found = {}
    if sys.platform in ("webassembly", "win32"):
        # frozen into the .wasm / the .exe: the same list, nothing extra
        for n in FROZEN_MODULES:
            names[n] = True
    elif sys.platform not in ("linux", "darwin"):
        # device: the apps are frozen, so a scan would show nothing.
        # Same list as web, plus the three the board alone carries.
        for n in FROZEN_MODULES:
            names[n] = True
        for n in DEVICE_MODULES:
            names[n] = True
    for p in sys.path:
        if not p or p == ".frozen":
            continue
        if p in _launched_paths:
            # An APP, not a drawer. Its own name is listed by whichever
            # entry CONTAINS it; what is inside it is the app's own
            # business — companions, art, and whatever backups its
            # author happened to ship.
            continue
        try:
            entries = listdir(p)
        except OSError:
            continue                    # not a directory we can read
        yield
        for e in entries:
            if hidden_name(e):
                continue            # `._foo.py` is macOS, not a module
            if is_tx(e):
                if e not in found:  # the first drawer on the path wins
                    found[e] = p.rstrip("/") + "/" + e
                continue
            if e.endswith(".py"):
                n = e[:-3]
            else:
                try:
                    os.stat(p + "/" + e + "/__init__.py")   # a package
                    n = e
                except OSError:
                    try:
                        # ...or a FOLDER APP, which is what Friend
                        # writes: `myapp/main.py`. It belongs in this
                        # list for the same reason a .py does — it is a
                        # name the user can run — and it is what puts a
                        # generated app in the launcher beside the ones
                        # that ship.
                        os.stat(p + "/" + e + "/main.py")
                        n = e
                    except OSError:
                        yield
                        continue
                yield
            if n.startswith("_") or n in _NOT_MODULES:
                continue
            data = False
            for tail in _DATA_TAILS:     # MP's endswith takes no tuple
                if n.endswith(tail):
                    data = True
            if not data:
                names[n] = True
    _tx_found.clear()
    _tx_found.update(found)
    return sorted(names.keys())



# Apps the build ships frozen. On device and web a module has no readable
# source, so the launcher cannot look for the marker below and takes this
# list as read — keep it in step with the manifests.
# "editor" is here for a different reason from the rest: its source has
# no `ui.UIScreen(` to find, because edit() builds the screen in
# python/edit.py. This list is the escape hatch for a module the scan
# cannot judge, which is exactly that case.
FROZEN_APPS = ("amyboard", "atlas", "audioview", "cvbench", "cvgate",
               "cvnote", "cvscope", "editor", "files",
               "fontshow", "forest", "friend", "gamma9001", "hwtest",
               "isostage", "lifetv", "lowpoly", "midicontrol", "midimon", "nes",
               "oscdemo", "padtest", "parallax", "pattern", "pixie", "player",
               "pulse", "rack", "screenshare", "settings", "shaders", "solitaire", "ssh", "sting",
               "tasks", "tb303", "tweens", "viewfinder", "voices", "widgets", "world")

_UTF8_BAD_LEADS = tuple(bytes([c]) for c in (0xc0, 0xc1) + tuple(range(0xf5, 0x100)))


def utf8_text(data):
    """Bytes as valid text. -> (text, bad bytes replaced, first line).

    **THE MACHINE'S ONE ANSWER TO A FILE THAT IS NOT UTF-8**, and it is
    here rather than in any of its three callers for `tb_text`'s reason:
    friend sends the file, the launcher classifies it and the editor
    opens it, and three spellings of "mend it" is how they start
    disagreeing about what is in somebody's source.

    MicroPython's text-mode `read()` runs `utf8_check` and raises
    UnicodeError on a byte that is not part of a legal sequence — so one
    latin-1 character off a desktop editor made a whole file unreadable,
    and every reader here answered by dropping the file: friend sent a
    change request with no source in it (and got a whole new app back
    over the top), `is_app` took the app out of the launcher while
    `run()` kept working, and the editor — the one tool that could have
    fixed the byte — would not open it.

    So the bytes are walked and anything illegal becomes `?`. The COUNT
    and the LINE come back because MicroPython's UnicodeError carries no
    message at all, and "save it as UTF-8" is not something anybody can
    act on without being told where to look.

    Stricter than `utf8_check`: overlongs and anything past U+10FFFF are
    refused here too, so the result is valid by construction rather than
    by agreeing with one implementation.

    **A SEQUENCE CUT OFF AT THE END IS DROPPED, NOT COUNTED.** A caller
    that reads to a byte ceiling (friend truncates a companion at 24 KB)
    splits a multi-byte character there as a matter of course, and
    reporting that would name a fault in a file that has none.
    """
    # THE C DECODER FIRST, AND THE WALK ONLY FOR A FILE THAT NEEDS
    # MENDING. The walk below is a Python loop over every byte, and
    # measured on the P4X it cost 604 ms over the 64 KB of source in one
    # user's drawer against 3 ms for `decode()` -- which was the whole of
    # the launcher's first-tap delay, since is_app reads every file once
    # a session. decode() raises on exactly the bytes the walk mends,
    # bar two classes it lets through that the walk refuses: the
    # overlong two-byte leads C0/C1 and the leads past F4. Those can
    # never be continuation bytes (80..BF), so a plain find() for each
    # settles it at C speed, and a file that passes both answers
    # exactly what the walk would have -- the text as it is, no bad
    # bytes, no line. A cut-off tail fails decode() and takes the walk,
    # which drops it, as before.
    try:
        text = data.decode()
    except UnicodeError:
        text = None
    if text is not None:
        for lead in _UTF8_BAD_LEADS:
            if data.find(lead) >= 0:
                text = None
                break
        if text is not None:
            return text, 0, 0
    out = bytearray()
    bad = 0
    first = 0                     # 1-based line of the first bad byte
    line = 1
    i, n = 0, len(data)
    while i < n:
        c = data[i]
        if c < 0x80:
            out.append(c)
            if c == 0x0a:
                line += 1
            i += 1
            continue
        if 0xc2 <= c <= 0xdf:
            need = 1
        elif 0xe0 <= c <= 0xef:
            need = 2
        elif 0xf0 <= c <= 0xf4:
            need = 3
        else:
            need = 0
        if need and i + need >= n:
            break                 # cut off by the read: drop the tail
        ok = need > 0
        for k in range(1, need + 1):
            if data[i + k] & 0xc0 != 0x80:
                ok = False
                break
        if ok:
            out.extend(data[i:i + need + 1])
            i += need + 1
        else:
            out.append(0x3f)      # '?'
            bad += 1
            if not first:
                first = line
            i += 1
    return bytes(out).decode(), bad, first


def listdir(path):
    """`os.listdir` that survives a name that is not UTF-8.

    **A DIRECTORY ENTRY CAN BE GARBAGE, AND MICROPYTHON RAISES ON IT.**
    `os.listdir` builds a str per name and a name that is not valid
    UTF-8 raises UnicodeError — which nothing here caught, since every
    caller was written for OSError. A board that resets in the middle
    of a download (a World app untarring, the FAT's directory sector
    half-written) leaves exactly such an entry, and the launcher's scan
    then threw on EVERY tap of the tulip button for as long as the
    entry stayed on the disk.

    So the fallback steps `ilistdir` BY HAND and skips each entry that
    raises: the iterator raises per entry and carries on past it
    (measured on a P4X whose root directory sector was left erased — 119
    entries of 0xFF, each its own UnicodeError, and a clean
    StopIteration at the end). Listing by a BYTES path is not the
    answer, because at `/` the VFS root hands back the mounted
    filesystem's names as str whatever the path's type. Skips are
    reported once per directory. Raises OSError as `os.listdir` does.
    """
    import os
    try:
        return os.listdir(path)
    except UnicodeError:
        pass
    out, bad = [], 0
    it = os.ilistdir(path)
    while True:
        try:
            n = next(it)[0]
        except StopIteration:
            break
        except UnicodeError:
            bad += 1
            continue
        out.append(n.decode() if isinstance(n, bytes) else n)
    if bad and path not in _BAD_DIRS:
        _BAD_DIRS[path] = True
        print("%s: skipped %d entries whose names are not UTF-8 -- the "
              "directory is damaged" % (path, bad))
    return out


_BAD_DIRS = {}


def hidden_name(name):
    """Is this directory entry somebody's filesystem talking, not a file?

    **A DOT FILE IS METADATA WEARING A SOURCE FILE'S NAME**, and macOS
    makes the ones that hurt: copy a folder to anything without native
    xattrs — a FAT card, a share, a zip somebody mailed you — and every
    `main.py` gains an AppleDouble `._main.py` beside it, 163 bytes of
    resource fork whose first eight are not UTF-8 and whose extension
    says Python. `.DS_Store` rides along in the same folder.

    It is here rather than in each caller for `utf8_text`'s reason: the
    launcher lists a folder, friend SENDS one and the picker draws one,
    and three spellings of "that is not a file" is how they start
    disagreeing about what is in somebody's app. It answers on the NAME
    alone — no stat, no read — because every caller is already walking a
    listing and this has to be free.

    The rule is the leading dot, not the `._` in particular. An
    AppleDouble is only the case that was REPORTED (three of them in one
    app folder, each named as an importable companion module in a
    request to the model — see friend's read_app); `.DS_Store`,
    `.gitignore` and whatever the next filesystem leaves behind are the
    same statement, which is that the name begins with a dot precisely
    so that tools do not treat it as content.

    What does NOT use this is `files`, the file manager: showing you
    everything on the disk is its whole job, and hiding the turd is not
    much use when deleting it is why you opened the app.
    """
    return name.startswith(".")


def version_tuple(v):
    """`'20260818-3'` -> `(20260818, 3)`, or None for anything else.

    build_info.VERSION's format, made comparable. THE STRING MUST NEVER
    BE COMPARED DIRECTLY — `20260818-10` sorts before `20260818-2` as
    text — so this is the one place the format is parsed, for the
    `utf8_text` reason: the world app compares an item's `built_on`
    against this machine today, settings' update check compares a
    manifest against it next, and two parsers is how they start
    disagreeing about which build is newer.

    A trailing `+` (a dirty tree's build) is stripped before parsing:
    for ORDERING, a dev build of a commit is that commit. None for ""
    and for anything unparseable, and callers must treat None as "say
    nothing" — an old item with no tag, a hand-edited pref, a future
    format this build has never heard of. A wrong warning teaches
    people to ignore the real one.
    """
    if not v:
        return None
    if v.endswith("+"):
        v = v[:-1]
    parts = v.split("-")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    return (int(parts[0]), int(parts[1]))


_is_app_cache = {}


def is_app(name):
    """Does this module follow the UIScreen protocol?

    Decided by reading the source for `ui.UIScreen(` rather than by
    importing it — importing to find out would RUN it, which for a
    half-finished scratch file in the user's directory is exactly the
    thing they did not ask for. A library (amy), a benchmark that just
    prints (bench, amybench) and a scratch file (dog.py) all fail it.

    The marker has to be in CODE, not in prose about code: synth.py's
    own docstring shows `ui.UIScreen(...)` in an example, and a library
    turning up in the launcher as something to run is worse than the
    scratch file this test exists to exclude. So docstrings and comments
    come out first — see _code_only.

    Either shape counts: a `ui.UIScreen(` call, or a class that
    subclasses `ui.App` — which is what an app written today looks like,
    and which never mentions UIScreen at all.

    Frozen modules have no source to read, hence FROZEN_APPS."""
    if name in FROZEN_APPS:
        return True
    hit = _is_app_cache.get(name)
    if hit is not None:
        return hit
    found = False
    for p in sys.path:
        if not p or p == ".frozen":
            continue
        try:
            f = open(p + "/" + name + ".py", "rb")
        except OSError:
            try:
                # a folder app
                f = open(p + "/" + name + "/main.py", "rb")
            except OSError:
                continue
        try:
            # BYTES, AND MENDED — never a text-mode read. This is where
            # a file that is not UTF-8 used to be DROPPED: the catch
            # below took the UnicodeError and answered "not an app", so
            # one latin-1 character in somebody's own main.py took their
            # app out of the launcher while `run("probably")` carried on
            # working — start() imports and never scans, which is
            # exactly what makes it read as a task bar bug rather than
            # as a bad file. A byte the file cannot carry says nothing
            # about whether the source declares a UIScreen, so it is not
            # allowed a vote: `utf8_text` puts a `?` there and the scan
            # reads on.
            #
            # And SAY SO, once — the cache below means once a session
            # rather than once a tap, and this is the only place in the
            # machine that will ever mention the file at all unless the
            # user happens to open it in friend.
            src, bad, line = utf8_text(f.read())
            if bad:
                print("%s: %d byte%s that %s not UTF-8, first on line %d"
                      % (name, bad, "" if bad == 1 else "s",
                         "is" if bad == 1 else "are", line))
            found = _declares_app(src)
        except Exception as e:
            # NO FAILURE OF THIS READ IS WORTH TAKING THE LAUNCHER DOWN
            # FOR, which is what a narrower catch did: `(OSError,
            # MemoryError)` let `UnicodeError` straight through, so a
            # bad file meant every tap on the Apps button ended in a
            # traceback at the prompt. Decoding cannot raise here any
            # more, so what is left is a real filesystem failure or a
            # file too big for the heap.
            #
            # Fail toward NOT an app, _code_only's own safe direction:
            # a file we are unsure about is one the launcher should leave
            # alone rather than offer to run.
            #
            # The exception's TYPE, not its str(): MicroPython's
            # UnicodeError carries no message at all, so "(%s)" % e
            # prints an empty pair of brackets and says nothing.
            print("%s: not readable as source (%s)" % (name, type(e).__name__))
            found = False
        finally:
            f.close()
        break
    _is_app_cache[name] = found
    return found


def _declares_app(src):
    """Does this SOURCE follow the UIScreen protocol?

    Split out of `is_app` because there are two ways to ask the
    question and only one of them has a module name to ask with.
    `is_app("gamma9001")` walks sys.path; **an upload asks about a
    PATH** — a folder somebody picked, which may not be importable by
    name at all — and `appshot.looks_like_app` is that caller. The
    marker string is the whole decision, so it lives in one place
    rather than in two that agree until somebody edits one:
    `ui.utf8_text`'s rule, one layer down.

    Either shape counts: a `ui.UIScreen(` call, or a class that
    subclasses `ui.App` — which is what an app written today looks
    like, and which never mentions UIScreen at all.

    Comments and docstrings come out FIRST (see _code_only): synth.py's
    own docstring shows `class Parallax(ui.App)` in an example, and a
    library offered as something to run is worse than the scratch file
    this test exists to exclude.
    """
    # a file with neither marker ANYWHERE needs no stripping -- most of
    # a drawer is libraries and scratch, and _code_only is a split per
    # docstring quote and a find per line (108 ms over one drawer's 64 KB
    # on the P4X, all of it spent proving what one `in` already says)
    if "ui.UIScreen(" not in src and "(ui.App)" not in src:
        return False
    src = _code_only(src)
    return "ui.UIScreen(" in src or "(ui.App)" in src


def _code_only(src):
    """Source with triple-quoted blocks and # comments removed.

    A scanner would be more correct and this is not one: it splits on the
    quote runs and keeps the even pieces, so a stray unbalanced `\"\"\"`
    inside a normal string throws the parity off. That fails toward NOT
    an app, which is the safe direction — a file we are unsure about is
    one the launcher should leave alone rather than offer to run."""
    for q in ('"""', "'''"):
        if q in src:
            src = "".join(src.split(q)[::2])
    out = []
    for line in src.split("\n"):
        i = line.find("#")
        out.append(line if i < 0 else line[:i])
    return "\n".join(out)


def available():
    """Apps that exist, follow the protocol, and are not running."""
    return [n for n in modules() if n not in running and is_app(n)]


def app_folder(name):
    """`<name>/main.py` under the user's drawer, or None.

    AN APP CAN BE A FOLDER NOW — that is what Tulip Friend writes, and
    where an app with its own art and data was always going to end up.
    Checked BEFORE the module import rather than after, because
    `__import__("myapp")` on a directory with no __init__.py SUCCEEDS
    QUIETLY in MicroPython: it imports nothing, runs nothing, raises
    nothing, and `run("myapp")` then hands back whatever was already on
    screen. Which is exactly what it looked like — a UIScreen, and no
    app.
    """
    if not name or "/" in name or name.startswith("."):
        return None
    # SEARCHED ON sys.path, not just in the working directory, which is
    # what `modules()` and `is_app()` already do — and what makes
    # `run("myapp")` work from wherever you happen to be standing. The
    # first version looked only in os.getcwd(), so a `cd` at the prompt
    # (or an app that changed it) made a folder app vanish: the module
    # import then failed and the app that had been running a minute ago
    # simply did not.
    #
    # The working directory goes first regardless, because that is where
    # a folder somebody just made is, and it may not be on the path yet.
    here = []
    try:
        here = [os.getcwd()]
    except OSError:
        pass
    for base in here + sys.path:
        if not base or base.startswith("."):
            continue
        folder = "%s/%s" % (base, name)
        try:
            os.stat("%s/main.py" % folder)
            return folder
        except OSError:
            continue
    return None


# The folder app being started right now, for the screen it builds to
# claim as its name — see the note in _launch.
_launching = [None]

# The synth-owner placeholder a launch allocates under until a screen
# exists to be named — a key no screen can ever collide with, since a
# screen's name comes from a folder or a class. The first screen the
# launch builds adopts everything stamped with it (see UIScreen.__init__)
# and `_owning` is the consume-once flag saying one is pending.
_OWNING = "\x00launching"
_owning = [False]


def _drop_user_modules():
    """Drop from sys.modules every COMPANION module the user keeps in
    their own directory, so a re-launch re-reads an edited one exactly
    the way it already re-reads main.py.

    Douglas's report: `import my_tune` at the top of an app, edit
    my_tune.py, relaunch — and the second import hands back the copy
    from the first run (Python caches every import in sys.modules), so
    the edit is invisible. The machine already drops the app's ENTRY
    module (main/assets, or the plain name) below; this closes the gap
    for the modules that entry then imports.

    Only the USER'S OWN files, decided by __file__ AND BY THE DISK. The
    path test alone is not enough, and it took the device down: a
    FROZEN module carries a RELATIVE __file__ on this MicroPython
    ('ui.py', 'synth.py' — measured on the P4, against this docstring's
    own earlier claim that it had none), and fs.root() on device is
    '/', so every launch dropped the entire frozen environment. The
    launched app's `import ui` then re-executed ui.py into a SECOND
    registry: the app presented itself (and started its sound) in the
    new one while the host loop went on ticking the old one — reported
    from the bench as "the screen is frozen once the audio starts", on
    every target whose environment is frozen and on no other.

    So a module is only dropped if its file actually EXISTS: a module
    with no file behind it cannot have been edited, and dropping it
    buys nothing and costs the registry — re-importing synth would
    reset the whole allocation registry. The desktop is unchanged
    either way (its environment lives in the repo, outside root, and a
    real companion's file stats fine). A still-running app that holds
    one of these modules keeps its object (the binding is not
    sys.modules); only the next import re-reads."""
    try:
        import os
        import fs
        root = fs.root()
    except Exception:
        return
    for nm in list(sys.modules):
        m = sys.modules.get(nm)
        f = getattr(m, "__file__", None)
        if not f or (f[0] == "/" and not f.startswith(root)):
            continue
        try:
            os.stat(f)
        except OSError:
            continue        # no file behind it — frozen, not editable
        del sys.modules[nm]


# (exception, app name) of the last launch that threw.
_failed = [None]


def failed_launch(e):
    """The app whose LAUNCH raised `e`, or None. The host's crash handler
    asks, because the app on screen then is only whoever was in front
    when the launcher was tapped, and it did nothing wrong."""
    f = _failed[0]
    return f[1] if f is not None and f[0] is e else None


def _launch(name):
    """Run an app's code: a folder's main.py, or a plain module.

    A folder goes on sys.path and its `main` is imported, dropped first
    so a second run picks up an edit. Two folder apps both define a
    module called `main`, which is fine because only one is being
    imported at a time — the SCREEN each builds is what persists, and
    that is named after the app rather than after the module.

    Every companion the app imports is dropped too (see
    _drop_user_modules), so an edited `my_tune.py` beside the app is
    re-read on relaunch the same way main.py is.
    """
    _drop_user_modules()
    # EVERYTHING THE IMPORT ALLOCATES IS OWNED — stamped with a
    # placeholder the first screen built during the launch adopts
    # (UIScreen.__init__), because module-level allocation before any
    # screen exists is the documented normal shape (`snd =
    # synth.Group(...)` above the class). The sweep in the finally is
    # for a launch that ends with nothing having claimed its audio — a
    # module that allocated and never presented, or an import that
    # crashed before its screen was made. No quit is ever coming for
    # those, so this is the only place they can be handed back.
    # (A build that crashes AFTER its screen exists is the other case,
    # and needs nothing here: the screen adopted the allocations when
    # it was constructed, so quitting its dead task-bar slot sweeps
    # them — see synth.release_app.)
    import synth
    _owning[0] = True
    prev = synth.owner(_OWNING)
    before = list(apps())
    try:
        _launch_import(name)
    except Exception as e:
        # NOTHING HALF-BUILT STAYS. A UIScreen registers itself when it
        # is constructed, so an app whose build() threw was already on
        # the bar, and the first frame it was given threw again. Its
        # hooks are dropped first: they belong to an app that was never
        # finished, and one could refuse the quit.
        _failed[0] = (e, name)
        for dead in list(apps()):
            if dead in before:
                continue
            dead.quit_cb = dead.deactivate_cb = None
            try:
                dead.quit()
            except Exception as e2:           # noqa: BLE001
                sys.print_exception(e2)
        raise
    finally:
        _owning[0] = False
        synth.owner(prev)
        synth.release_app(_OWNING)


def _launch_import(name):
    """The import half of _launch, under its owner scope."""
    folder = app_folder(name)
    if folder is None:
        sys.modules.pop(name, None)
        try:
            __import__(name)
        except Exception as e:
            note_crash(name, name, tb_text(e))
            raise
        return
    # THE FOLDER GOES TO THE FRONT, EVERY TIME — not only when it is new.
    #
    # `sys.path` accumulates every folder app ever launched this session
    # and never gives an entry back, and every folder app's module is
    # called `main`. `__import__("main")` takes the FIRST match on the
    # path, so `if folder not in sys.path` left an app that had run
    # before sitting at whatever position it already had — behind
    # anything launched since. Run trippy, then walker2, then ask for
    # trippy again and you get WALKER2, for the rest of the session:
    # dropping `main` from sys.modules makes the import happen again,
    # against a path that still finds the wrong file.
    #
    # Reported exactly that way — "/open trippy then /run runs walker2,
    # and restarting friend does not help". It does not help because
    # sys.path belongs to the machine and outlives any app that changed
    # it; only a reboot cleared it.
    #
    # The comment below already knew about this accumulation and fixed
    # the half it was about (which folder's PICTURES to draw). This is
    # the same disease in the module itself.
    if folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
    # ...AND REMEMBERED AS AN APP, so `modules()` does not go looking
    # for modules inside it. This entry never comes off `sys.path` (the
    # app imports its companions lazily while it runs), so without this
    # every `.py` beside a main.py became a launcher entry the moment
    # the app was run — see modules().
    _launched_paths.add(folder)
    # WHICH FOLDER IS RUNNING, for `art` to find the app's own pictures
    # in. sys.path alone is not enough: it accumulates every folder app
    # ever launched this session, so two apps that both ship a
    # `ship.png` would draw whichever was started first. The one being
    # launched is the honest answer and this is the only place that
    # knows it.
    art.here(folder)
    # `assets` is dropped too, and only for the app folders written
    # BEFORE the art became PNG files: nothing generates an assets.py
    # any more, but the ones already on people's machines still import
    # one, and a stale module cached from another folder app would hand
    # them somebody else's pictures.
    for mod in ("main", "assets"):
        sys.modules.pop(mod, None)
    # AN APP THAT WILL NOT EVEN START IS A CRASH TOO, and it is the one
    # the host's own handler never sees: this raises out through
    # whoever called it — the REPL's `run("exploder")`, the launcher's
    # tap — rather than out of a frame. Recorded here because this is
    # the only place that knows the app's NAME while the exception is
    # still in hand; re-raised unchanged, so every caller's own cleanup
    # is exactly as it was.
    #
    # AND THE FOLDER'S NAME IS THE APP'S NAME, stamped here for the
    # screen main.py builds to claim — art.here()'s reasoning, one
    # shelf up. Without it the name came from the CLASS, lower-cased,
    # and a folder called face_ball holding `class FaceBall` was two
    # apps wearing one folder: "face_ball" in the launcher and on
    # World, "faceball" on the bar — and, far worse, in `scr.app`, so
    # its saved data and its kv shelf were keyed under a name no other
    # machine could guess. The leaderboard read face_ball's shelf and
    # the game wrote faceball's, and both were right. Consume-once, so
    # a main.py that builds a second screen names the rest itself, and
    # cleared in the finally so a failed import cannot mislabel
    # whatever app starts next.
    _launching[0] = name
    try:
        __import__("main")
    except Exception as e:
        note_crash(name, name, tb_text(e))
        raise
    finally:
        _launching[0] = None


SMOKE_FRAMES = 8


def smoke(name, frames=SMOKE_FRAMES, compose=False, watch=None, done=None):
    """Start an app, run it for a few frames, and put it away again.

    **NOTHING ELSE CAN TELL YOU WHETHER AN APP RUNS.** friend's server
    checks that the code parses, that it declares a UIScreen and that it
    imports nothing missing, and a `TypeError` on line 33 of `frame()`
    sails past every one of those; `is_app` reads the source and never
    executes a line of it. Running it is the only answer, so friend runs
    what it has just written and **world runs what you are about to
    upload** — the second caller is why this is here rather than in
    friend, where it was. Two copies of a teardown this delicate is the
    four-file-pickers mistake with somebody's task bar as the cost.

    IT DRIVES THE FRAMES BY HAND, and that is the one unusual thing.
    `tick()` only ever calls the CURRENT app's frame, so the moment the
    app under test presents itself the CALLER is backgrounded and the
    caller's own frame — the code doing the testing — stops being
    called. They are called straight, inside the one frame that started
    it.

    **`compose` DECIDES WHETHER ANY OF IT REACHES THE GLASS**, and the
    two callers want opposite answers. friend asks "does it throw", so
    nothing composes in between and nothing flickers. appshot asks
    "what does it LOOK like", and an app's frame writes nodes and
    images while the framebuffer is `surfer.tick()`'s business — the
    same trap `make test-nes` exists for, where a picture that never
    composed is indistinguishable from an emulator that never ran. So
    `compose=True` ticks between frames, the app is briefly and
    honestly on screen, and `watch(scr)` is handed the LAST composed
    frame, which is the only moment a screenshot means anything. It is
    `watch` and not `after` because `UIScreen.after` is this module's
    TIMER and a second meaning for that word here would be a trap
    (`make lint` said so first).

    `done()` runs after the sweep and BEFORE the caller is put back,
    because presenting the caller fires its `activate` hook — friend's
    reads `last_crash()` and would report the failure this call is
    about to report itself.
    """
    home = current()
    # WHAT WAS ALREADY THERE, so the teardown puts away everything the
    # launch made and nothing it did not. A UIScreen registers itself
    # when it is CONSTRUCTED, so "what the launch made" is not the same
    # question as "what is on screen" — see the sweep.
    before = list(apps())
    try:
        _launch(name)                # raises if it will not even build
        scr = current()
        # AN APP THAT BUILT AND NEVER PRESENTED LEAVES US AS THE CURRENT
        # SCREEN, and that is not hypothetical — a main.py that forgets
        # its final `.present()` does exactly this. Driving frames then
        # means driving OUR OWN, from inside our own frame. Raising is
        # what makes it a failure rather than a silent pass, and the
        # message IS the fix.
        if scr is home:
            raise RuntimeError(
                "it built but never showed itself - a folder app has to "
                "end in `.present()`")
        # The frames are driven by hand, so tick()'s owner scope never
        # sees them: without this, what the app under test allocates in
        # a frame would be stamped with the CALLER — friend — and
        # outlive the sweep below by friend's whole session.
        import synth
        prev = synth.owner(scr.name)
        try:
            for i in range(frames):
                if not scr.active or scr.frame_cb is None:
                    break
                if scr.frame_cb(scr) is False:
                    break            # it asked to quit; that is not a crash
                if compose:
                    surfer.tick()
        finally:
            synth.owner(prev)
        if watch is not None:
            watch(scr)
    finally:
        # PUT IT AWAY, WHATEVER HAPPENED. A check that leaves the app it
        # was testing on screen is not a check, it is a launch — and one
        # that leaves it in the task bar after a crash is a dead slot
        # nothing else will ever collect.
        #
        # AND IT IS A SWEEP OF WHAT IS NEW, NOT OF WHAT IS IN FRONT.
        # The one case this exists to catch is the app that never
        # presented, where the current screen is the CALLER: quitting
        # `current()` there quits the wrong app and leaves the right one
        # registered for the rest of the session, so the next attempt
        # de-duplicates to `boom 2`.
        for dead in apps():
            if dead in before or dead is home:
                continue
            try:
                dead.quit()
            except Exception:        # noqa: BLE001 — a quit hook may throw
                pass
        if done is not None:
            try:
                done()
            except Exception:        # noqa: BLE001
                pass
        try:
            if home is not None and current() is not home:
                home.present()
        except Exception:            # noqa: BLE001
            pass


class App:
    """Subclass this to write an app. Your attributes are your own.

        class Bounce(ui.App):
            def build(self):
                self.x, self.vx = 40, 3
                self.dot = surfer.rect(self.x, 60, 20, 20, INK)
                self.ui.add(self.dot)

            def frame(self):
                self.x += self.vx
                if not 0 < self.x < ui.W - 20:
                    self.vx = -self.vx
                self.dot.x_pos = int(self.x)
                return True

        Bounce().present()

    **THE MACHINE LIVES ON `self.ui`, AND THAT IS THE WHOLE POINT.** A
    UIScreen owns nineteen ordinary names — `name`, `app`, `group`,
    `game`, `running`, `active`, `add`, `present`, `quit`, `switch`,
    `retitle`… — and an app that subclassed it would be sharing one
    namespace with all of them. `self.name = "player one"` breaks the
    task bar; `self.app = "wizard"` silently corrupts which file your
    saved data goes in; `self.game` is both a flag the host reads and
    the first word anybody writing a game reaches for. Composition
    reserves SIX names instead of nineteen — `ui`, and the five hooks —
    and everything else is yours.

    The hooks are METHODS, which is the other half. `scr.frame_cb =
    frame` needs `def frame(scr)`, and forgetting that argument is one
    of the commonest ways a generated app fails — with a TypeError that
    fires when you switch AWAY from the app rather than at startup, so
    it presents as a switching bug. `def frame(self)` is what anybody
    writes without being told.

    Every hook is optional and does nothing by default:

        build()        once, while the screen is being made
        frame()        every frame while on screen; False quits the app
        activate()     came to the front
        deactivate()   went to the back, still alive
        closing()      going away for good; False REFUSES to quit

    `closing` rather than `quit` because quitting is a thing you DO
    (`self.ui.quit()`) as well as a thing you are told about, and one
    name cannot be both.
    """

    def __init__(self, name=None, game=False, multi=False):
        # The class name, lower-cased, unless told otherwise: `class
        # Bounce(ui.App)` is the `bounce` app, which is the name in the
        # task bar and the name its saved data is keyed by. Explicit
        # beats clever, so `App("my name")` still wins.
        # `multi=True` says several copies of this app may run at once:
        # launching it while it is up opens ANOTHER one instead of
        # focusing the first. Pair it with `self.ui.retitle("what this
        # copy holds")` — the bar's second line is how anyone tells the
        # copies apart.
        if name is None:
            name = type(self).__name__.lower()
        self.ui = UIScreen(name, game=game, multi=multi,
                           frame=lambda _s: self.frame(),
                           activate=lambda _s: self.activate(),
                           deactivate=lambda _s: self.deactivate(),
                           quit=lambda _s: self.closing())
        # The screen points back, so anything holding one — the task
        # bar, a test, ui.current() — can reach the app that owns it.
        self.ui.owner = self
        # build() runs under the screen's name, so what it allocates is
        # the machine's to sweep at quit — for `Myapp().present()` typed
        # at the prompt as much as for a launch, where the launch scope
        # already set the same name and this is a harmless re-set.
        # (`self.ui.owner` above is the unrelated app-object backref;
        # synth's owner is a NAME. See synth.owner().)
        import synth
        prev = synth.owner(self.ui.name)
        was = _building[0]
        _building[0] = self.ui
        try:
            self.build()
        finally:
            synth.owner(prev)
            _building[0] = was

    # ---- hooks. Override what you need; the rest cost nothing. ----
    def build(self):
        """Make the screen. Called once, from __init__."""

    def frame(self):
        """One frame. Return False to quit; None and True carry on."""
        return True

    def activate(self):
        """Came to the front."""

    def deactivate(self):
        """Went to the back, still alive and still yours."""

    def closing(self):
        """Going away for good. Return False to refuse."""

    # ---- the two things an app does often enough to be worth it ----
    def present(self):
        """Put this app on screen. Returns self, so `App().present()`
        is one line and still hands you the object."""
        self.ui.present()
        return self

    def quit(self):
        """Ask to go away. The same call the task bar's red x makes."""
        self.ui.quit()
        return self


# The screen whose build() is running, or None. ui.current() is still the
# app that was on screen BEFORE this one while build() runs -- present()
# comes after -- so something asked for "the app that is asking" from
# inside build() (tulip.usb_display) reads this first.
_building = [None]


def asking():
    """The screen whose code is running: the one being BUILT if a build()
    is under way, else the one on screen."""
    return _building[0] or current()


def start(name):
    """Launch an app by module name or by folder, or focus it if
    already running.

    Unless it declared `multi=True`: a MULTI app (the editor, ssh,
    pixie, files, friend, or any app that says so) opens ANOTHER copy
    instead — that is what the flag means, and the bar's second line
    (`retitle`) is how the copies stay tellable apart. The flag is read
    off the running instance, which is the only way it can be: the
    single-instance question only arises when an instance exists to
    ask.

    A module only executes on FIRST import, so an app that has quit has
    to be dropped from sys.modules before it will run again."""
    if is_tx(name):
        return _start_tx(name)       # an exclusive app: no screen of ours
    scr = running.get(name)
    if scr is not None and not scr.multi:
        return scr.present()
    # REFUSED, and said out loud. A launcher tap that silently does
    # nothing is indistinguishable from one the machine missed, and this
    # is the one place a user meets the ceiling. Nothing is imported, so
    # nothing half-runs.
    if full():
        alert("You can only boot %d Tulip apps." % MAX_APPS)
        return None
    _launch(name)
    return _current[0]


def run(name):
    """Run an app from the prompt — `start()` with a friendlier name.

    A running single-instance app is FOCUSED, exactly as the launcher
    and the task bar would: tapping a name in a list should not throw
    away the state behind it, and neither should typing it. A MULTI app
    (`multi=True` — the editor, ssh, pixie, files, friend) opens
    ANOTHER copy, which is what the flag means everywhere.

    It used to QUIT a running instance and start over — the edit,
    `run("mine")`, look, repeat loop. That loop still exists and costs
    one more word: quit the app (^Q, the red x, or `.quit()` on what
    this returned) and `run` it again — `_launch` drops the module from
    sys.modules every time, so the re-import always picks up the edit.

    Takes a name or a module."""
    name = getattr(name, "__name__", name)
    if is_tx(name):
        return _start_tx(name)
    scr = running.get(name)
    if scr is not None and not scr.multi:
        return scr.present()
    _launch(name)
    return _current[0]


def current():
    """The app on screen, or None before anything is presented."""
    return _current[0]


# ------------------------------------------------- TULIP WORLD, for apps
#
# The three questions a game with a high-score table asks, surfaced here
# so an app never imports worldnet or learns the protocol: who am I
# (world_user), read/write my shelf (self.ui.kv_get / kv_set, on the
# screen because they are keyed by the app's name), and "send me
# somewhere I can sign in" (world_login) — for the game-over screen that
# says "Log in to save your high score!" with a nah and a sure.

_settings_page = [None]        # which page settings should open on


def world_user():
    """The TULIP WORLD name this machine is signed in as, or "".
    Instant — it reads prefs, not the network — so a game-over screen
    can ask it every frame."""
    try:
        import worldnet
        return worldnet.whoami()
    except ImportError:
        return ""


def open_settings(page=None):
    """Start (or focus) the settings app, optionally on a named tab.
    DEFERRED to the machine's next tick via task.soon, so it is safe to
    call from anywhere — a button's touch handler included, which is
    exactly where "sure, take me there" lives. Presenting an app from
    inside surfer's touch dispatch is the launcher's forbidden move,
    and an API most callers reach from a button must not offer it."""
    if page:
        _settings_page[0] = page
    import task
    task.soon(lambda: start("settings"))


def world_login():
    """Send somebody to sign in to TULIP WORLD: the settings app, open
    on its World tab. That tab is where accounts live — apps offer the
    trip rather than growing sign-in dialogs of their own."""
    open_settings("world")


def world_scores(app, done):
    """ANOTHER app's high-score table: `done(value, err)`, where value
    is the machine-wide schema — key "high_scores", a dict of player
    name to that player's best score — or None where the game has never
    written one. Reads are open, so this works signed out.

    This is the fourth question, and the one `self.ui.kv_get` cannot
    answer BY DESIGN: the screen's own calls are keyed to the calling
    app so a typo cannot land in somebody else's drawer, which also
    means a leaderboard VIEWER — an app whose whole job is reading
    every game's table — needs a door with the app name on it. This is
    that door, read-only, and only for the one conventional key."""
    try:
        import worldnet
        return worldnet.kv_get(app, "high_scores", done)
    except ImportError:
        if done:
            done(None, "not connected")
        return None


def settings_page_asked():
    """Which page a caller asked settings to open on; reading TAKES it,
    so a request cannot go stale and fire again on the next launch.
    Settings reads this in build() and activate() — both, because the
    ask arrives whether the app is unbuilt, backgrounded or on screen."""
    page, _settings_page[0] = _settings_page[0], None
    return page


QUIT_KEY = "\x11"        # ^Q — quits the app on screen, like the red x
# ^Tab — the next app in start order, wrapping, the REPL included. Tab is
# not a letter, so the drivers cannot turn the chord into a control
# character the way they do ctrl+letter; there is no standard code for it
# either, so they send 0x1e (RS), which nothing else here uses.
SWITCH_KEY = "\x1e"


class Timer:
    """A pending screen timer — what `scr.after()` / `scr.every()` hand
    back. `cancel()` is idempotent and `active` says whether it can still
    fire. Nothing else on it is API: `left` is app-time remaining in ms,
    and a test may read it, but an app that steers by it is re-inventing
    `every()`."""

    def __init__(self, ms, fn, args, period):
        self.fn = fn
        self.args = args
        self.left = int(ms)
        self.period = int(period)
        self.active = True

    def cancel(self):
        self.active = False


# One frame's worth of APP TIME, for the screen timers. A module
# function rather than inline in tick() so a headless test can replace
# it (`ui._frame_dt = lambda: 16`) — MicroPython's C `time` module is
# immutable, so the clock cannot be stubbed any closer to the source.
# Clamped: a pathological stall (an import, a smoke test, a debugger)
# advances timers by at most _DT_MAX rather than firing everything that
# "happened" while the panel was frozen.
_DT_MAX = 500
_dt_anchor = [None]


def _frame_ms():
    """One frame in ms, for a Python tween's step. The timers already
    measure app time in ms, so a tween that asked for 1 ms would fire
    once a frame anyway — naming it says so and keeps the arithmetic
    honest if the frame rate ever becomes a preference."""
    return 16


def _frame_dt():
    now = time.ticks_ms()
    last = _dt_anchor[0]
    _dt_anchor[0] = now
    if last is None:
        return 0
    dt = time.ticks_diff(now, last)
    if dt < 0:
        return 0
    return dt if dt < _DT_MAX else _DT_MAX


def _run_timers(scr, dt):
    """Advance one screen's timers by dt ms and fire what came due.

    Called from tick() for the CURRENT screen only, which is the whole
    suspension story: a backgrounded app's timers freeze exactly the way
    its frame() does, with no code of their own.

    The list is REASSIGNED before anything fires, so a callback that
    schedules a follow-up appends to the live list rather than the one
    being walked — the same mutation-under-iteration trap task.py's
    _run_timers documents. A repeat fires ONCE however late it is and
    re-anchors (`due()`'s rule: anchor on the cadence, never bank a
    BACKLOG) — a UI timer that catches up is a stutter, and drift-free
    beats belong to the C sequencer, not here.

    A callback that RAISES is deliberately not caught: it propagates out
    of ui.tick() to tulip's _frame handler, which blames the app on
    screen — whose timer it is, by construction — quits it and records
    the crash for `fix`. task.py catches instead because a machine-wide
    timer has nobody to quit; these belong to somebody."""
    timers = scr._timers
    if not timers:
        return
    due = []
    live = []
    for t in timers:
        if not t.active:
            continue                 # cancelled: falls out of the list here
        t.left -= dt
        if t.left > 0:
            live.append(t)
            continue
        due.append(t)
        if t.period:
            t.left += t.period
            if t.left <= 0:          # more than a whole period late: skip,
                t.left = t.period    # don't replay the burst
            live.append(t)
        else:
            t.active = False
    scr._timers = live
    for t in due:
        if not scr.running:
            # a callback quit the screen; quit() deadened every handle,
            # so what is left of `due` must not fire into freed nodes
            return
        if t.fn is not None and t.fn(*t.args) is False and t.period:
            t.cancel()


KEYS_KEPT = 40


def _take_hotkeys():
    """Pull the host's own chords out of the key queue.

    Returns (quit, switch). ^Q quits the app on screen and ^Tab moves to
    the next one.

    ^Q quits the app on screen and does exactly what the task bar's red x
    does — the editor included, so it raises the unsaved-changes window
    rather than pye's own status-line y/N/f. Every app should have a way
    out from the keyboard, and a machine with a keyboard attached should
    not need you to reach for the glass.

    It has to happen HERE because the key queue belongs to whoever is on
    screen: every app drains `surfer.keys()` for itself, so the host's
    tick is the only place that sees every app's keys. `surfer.keys()`
    is a queue and not something you can peek at, so this drains it,
    drops the ^Q and puts the rest back IN ORDER. That is a handful of
    events a frame.

    An app can keep ^Q for itself for as long as it needs to, by setting
    `holds_quit_key` to a predicate — the editor does while one of pye's
    prompts is open, because there ^Q is the only Cancel there is and
    quitting the whole app instead would be a nasty surprise."""
    scr = _current[0]
    hold = getattr(scr, "holds_quit_key", None) if scr else None
    held = hold is not None and hold()
    quit_it = switch = False
    back = []
    for k in surfer.keys():
        if k[0] == surfer.KEY_TEXT and k[1] == QUIT_KEY and not held:
            quit_it = True
            if _order and scr is not _order[0]:
                back = []       # typed at what is going, not at what is next
        elif k[0] == surfer.KEY_TEXT and k[1] == SWITCH_KEY:
            # ...never held back: switching away leaves the app alive and
            # exactly where it was, so there is nothing for an app to
            # protect itself from. A prompt is still open when you come
            # back to it.
            switch = True
            back = []
        else:
            # PUT BACK EVERY FIELD, including ones this function has no
            # opinion about. The hotkey scan is the one place the whole
            # machine's keys pass through, so a field dropped here is a
            # field NO app can ever see — and it fails silently, since
            # the key still arrives and still works, just without its
            # modifier. ctrl was added to the event after this line was
            # written, and re-pushing the first three would have made
            # ctrl+Delete dead everywhere while looking perfectly fine.
            back.append(k)
    # NOT ALL OF THEM: the queue holds 64 and drops what does not fit, so
    # an app that never reads its keys filled it for good, and then ^Tab
    # and ^Q were what did not fit.
    for k in back[:KEYS_KEPT]:
        surfer._key(k[0], k[1], k[2], k[3])
    return quit_it, switch


def tick():
    """One frame for the active app. The host calls this; an app that
    returns False from frame() is asking to quit."""
    _bar().tick()
    launcher_tick()
    alert_tick()
    pick_tick()
    if _overlay_tick[0] is not None:
        _overlay_tick[0]()       # the virtual pad's touch poll (vpad.py)
    _host_chrome_tick()
    scr = _current[0]
    quit_it, switch = _take_hotkeys()
    if switch and scr is not None:
        scr.switch()
        return                   # the frame belongs to the new app now
    # ...but ^Q never takes app #0. The REPL is the thing there is
    # nothing to quit to, which is why the bar gives it no close box.
    if quit_it and scr is not None and _order and scr is not _order[0]:
        scr.quit()
        return
    # Screen timers run HERE, from the host's own tick — after surfer's
    # touch dispatch has returned, before the frame — which is what makes
    # a timer callback a safe place to destroy nodes, and `soon()` the
    # ask-then-act idiom with a name. Only the current screen's: a
    # backgrounded app's timers are as suspended as its frame().
    dt = _frame_dt()
    if scr is not None and scr.active:
        # Timers and the frame are the app's code, so they run under
        # its name: a synth allocated mid-game is stamped and swept at
        # quit like one from build(). See synth.owner(). (The active
        # re-check between them is the old second `if` — a timer
        # callback can quit the screen.)
        import synth
        prev = synth.owner(scr.name)
        try:
            # APP TIME, advanced with the timers and by the same dt, so
            # `now()` and `after()` can never disagree about how long
            # half a second is. See UIScreen.now().
            scr._age += dt
            _run_timers(scr, dt)
            if scr.active and scr.frame_cb is not None:
                if scr.frame_cb(scr) is False:
                    scr.quit()
        finally:
            synth.owner(prev)


def run_standalone():
    """`micropython myapp.py` — be the host ourselves. Under tulip this is
    never called; tulip's own loop drives tick()."""
    while surfer.tick():
        tick()
        if not _order:
            return


# A held direction waits this many frames before it starts repeating, and
# then steps every this-many — a keyboard's shape, because holding right
# to cross a line is the whole point and one step per press is not it.
# Frames, not milliseconds: the panel is 60.4 Hz on the P4X and 69.7 on
# the older board, so this is a touch faster there, which nobody minds.
DPAD_DELAY = 22
DPAD_RATE = 3


class PadCursor:
    """The d-pad of any connected gamepad, as arrow keys.

    Moving a text cursor is what a d-pad is FOR, and the P4 is a machine
    you may well be sitting at with a controller and no keyboard — the
    Qw/ST Pad plugs into the same i2c connector the panel does. So the
    editor and the REPL each poll one of these and get events shaped like
    `surfer.keys()` — the same (kind, text, shift, ctrl) tuples, so
    nothing downstream ever learns where they came from. A pad has no
    modifier keys, so both flags are always False; they are there so the
    two streams can be concatenated and read by one loop, which is what
    tulip.py and edit.py both do.

    Only readers of TEXT do this, and it is deliberately NOT global: a
    game reads `surfer.pad()` itself, and a d-pad that also typed into
    whatever was on screen would fly parallax's ship and walk the caret
    at the same time. The rule is the one the key queue already follows —
    input goes to the app on screen, and this is that app's choice.

    Any of the four pad slots drives it, so it does not matter which
    address a Qw/ST Pad is strapped to or whether the USB pad enumerated
    first."""

    def __init__(self, pads=4):
        # The Pad objects are made ONCE. They are index wrappers, and
        # building four of them per direction per frame is 960 objects a
        # second for a question that is four register reads.
        self.pads = [surfer.pad(i) for i in range(pads)]
        self.held = [0, 0, 0, 0]
        # which directions are currently the keyboard's reflection; see
        # the latch in poll()
        self.ghosted = [False, False, False, False]

    def poll(self):
        """Events for this frame, [] when nothing is held."""
        out = []
        ghost = keyboard_dirs()
        for i in range(4):
            down = False
            for p in self.pads:
                if (p.up if i == 0 else p.down if i == 1 else
                        p.left if i == 2 else p.right):
                    down = True
                    break
            # LATCH the ghost, do not test it per frame. The pad is
            # written by surfer's pad_pump_keys inside surfer.tick(), and
            # keys_held() is read here, later in the same frame — so on
            # the frame the key is RELEASED the pad still reads the tick's
            # stale true while the keyboard already reads false, and a
            # ghost arrives after all. That is one extra event per press,
            # which is exactly what a keytest on the P4X still showed
            # after the first attempt at this: `events: 2`.
            #
            # So once a direction is known to be the keyboard's, keep
            # suppressing it until the PAD ITSELF lets go. Both halves
            # then come from the same cached value and cannot disagree.
            if down and ghost[i]:
                self.ghosted[i] = True
            if not down:
                self.ghosted[i] = False
            elif self.ghosted[i]:
                down = False
            if not down:
                self.held[i] = 0
                continue
            n = self.held[i]
            if n == 0 or (n >= DPAD_DELAY and (n - DPAD_DELAY) % DPAD_RATE == 0):
                out.append((_DPAD_KEYS[i], "", False, False))
            self.held[i] = n + 1
        return out


_DPAD_KEYS = (surfer.KEY_UP, surfer.KEY_DOWN, surfer.KEY_LEFT,
              surfer.KEY_RIGHT)

# 'w'/'s'/'a'/'d' -> the index into _DPAD_KEYS they stand for
_WASD = {"w": 0, "s": 1, "a": 2, "d": 3}


def dirs_from_held(held):
    """Which of (up, down, left, right) the KEYBOARD is asserting.

    surfer routes held keys into a pad slot (`surfer.pad_keys`, slot 0 by
    default) so a keyboard can play a game: arrows AND WASD become a
    d-pad. That is a good feature and games depend on it — but it means
    `surfer.pad(0)` also reports the keyboard, and a PadCursor reading it
    sees every arrow TWICE, once as the key event and once as its own
    reflection in the pad. Measured on the P4X: one press of Down,
    `events: 2`. Worse, 's' is DPAD_DOWN, so typing in the editor would
    have walked the caret.

    So subtract exactly what surfer added, computed from the same source
    it reads (`surfer.keys_held()`) with the same mapping — the inverse
    of its pad_pump_keys, and the reason this is a function of the held
    list rather than of anything global: it stays honest if that mapping
    changes, and `make test-edit` can hand it a list.

    The alternative was turning the mapping off while a text app is on
    screen (`surfer.pad_keys(-1)`), which is machine-wide state and would
    have to be handed back on every activate — a lot of ceremony, and one
    forgotten hook away from a game with no keyboard."""
    out = [False, False, False, False]
    for kind, text in held:
        for i, k in enumerate(_DPAD_KEYS):
            if kind == k:
                out[i] = True
        if kind == surfer.KEY_TEXT and text:
            i = _WASD.get(text[0].lower())
            if i is not None:
                out[i] = True
    return out


def keyboard_dirs():
    """dirs_from_held for what is held right now."""
    return dirs_from_held(surfer.keys_held())


class UIScreen:
    def __init__(self, name, activate=None, deactivate=None, quit=None,
                 frame=None, game=False, multi=False):
        # The house chrome face, for a standalone app that has no tulip to
        # set it. Here because a screen needs a node pool, so surfer.init()
        # has certainly run — and an app builds its widgets after making
        # its screen, so nothing chrome is baked before this.
        chrome_font()
        # A FOLDER APP IS NAMED BY ITS FOLDER, whatever its class is
        # called: _launch stamps the name and the first screen built
        # during the launch claims it. The folder is the app's public
        # identity — the launcher lists it, World serves it, the
        # leaderboard reads its shelf by it — and a class-derived
        # "faceball" beside a folder called face_ball keyed the app's
        # data under a name no other machine could guess.
        got = _launching[0]
        if got:
            _launching[0] = None
            name = got
        # What this app is CALLED, before the de-duplication below makes
        # it unique. Saved data is keyed off this, and has to be: the
        # second editor is "edit 2" on the bar but its settings are the
        # editor's, not a second app's.
        self.app = name
        # a second instance of the same app gets its own slot rather than
        # silently replacing the first
        if name in running:
            n = 2
            while "%s %d" % (name, n) in running:
                n += 1
            name = "%s %d" % (name, n)
        self.name = name
        # A second line for this app's task-bar slot, and the reason it
        # exists: the editor. Several instances are alive at once and
        # they are all called "edit", so the name alone cannot tell you
        # which button holds the file you want. The bar has the room —
        # BTN_H is 40 and one line of the chrome face is 14 — and this
        # is the only honest place to keep it, because what an app is
        # SHOWING is the app's business and the bar's job is to draw it.
        # Set it and call `retitle()`; nothing else looks at it.
        self.subtitle = ""
        # ADOPT THE LAUNCH'S AUDIO. Everything allocated since _launch
        # started — a module-level Group, the docstring's own shape —
        # was stamped with a placeholder, and this screen takes it over
        # under its BAR name, which is unique among live screens where
        # the app's name is not ("face_ball 2"): sweeping by the shared
        # name on quit would silence the instance that did nothing,
        # _unique_group's lesson one layer down. Consume-once,
        # _launching's rule — a main.py that builds a second screen
        # owns naming its audio itself. From here to the end of the
        # launch, allocations are stamped with this screen directly.
        if _owning[0]:
            _owning[0] = False
            import synth
            synth.owner(self.name, retag=_OWNING)
        # BEFORE anything is allocated: a refusal that has already made
        # a surfer group has leaked one, and the node pool is 4096 for
        # the whole machine.
        _room_or_raise()
        self.group = surfer.group(0, 0)
        self.group.hidden = True
        surfer.screen().add(self.group)
        self.activate_cb = activate
        self.deactivate_cb = deactivate
        self.quit_cb = quit
        self.frame_cb = frame
        self.game = game
        # An app that can run SEVERAL COPIES at once — the editor, ssh,
        # pixie, files, friend, and any third-party app that says so.
        # `start()` and `run()` read it off a RUNNING instance: True
        # means launch another copy, False (the default) means focus the
        # one that is up. An app that sets it owes the bar a subtitle
        # (`retitle()`), or its slots are identical buttons.
        self.multi = multi
        self.active = False
        self.running = True
        self._timers = []        # this screen's Timers; see after()
        self._cooldowns = {}     # name -> Timer; see cooldown()
        self._owned = []         # images freed after the group; see own()
        self._age = 0            # ms of APP TIME so far; see now()
        running[name] = self
        _order.append(self)

    # -------------------------------------------------------------- data
    def save_data(self, obj):
        """Keep this, under the app's name, until next time. One file per
        app in `data/`, holding a Python literal — see appdata.py for the
        format and what it cannot hold.

        Keyed by `self.app`, so every instance of an app shares one set of
        settings. That is right for what this is for (an app's own
        configuration) and would be wrong for a document, which is what
        the filesystem and the editor are for."""
        import appdata
        return appdata.save(self.app, obj)

    def load_data(self, default=None):
        """What save_data() last wrote, or `default`. Never raises."""
        import appdata
        return appdata.load(self.app, default)

    # THE SHARED HALF of the same idea: save_data is this machine's
    # drawer, these are the app's shelf on TULIP WORLD — a high-score
    # table every player of this game reads and writes. Keyed by
    # `self.app` exactly like save_data and for the same reason (the
    # second instance is "edit 2" on the bar and its scores are still
    # the editor's), which is also what keeps an app inside its own
    # keys: the name never crosses the API, so there is nothing to
    # spell wrong or borrow.
    #
    # Both return AT ONCE and the answer arrives in `done`, from the
    # host's tick — so a callback may touch nodes, and a machine that
    # is offline answers immediately with "not connected" rather than
    # stalling a game-over screen on a socket. See worldnet.kv_get.
    def kv_set(self, key, value, done=None):
        """Put `value` (anything JSON carries: dicts, lists, strings,
        numbers) on this app's shelf. `done(err)` — err is None on
        success, "not connected" offline, "not signed in" with no
        account (ui.world_login() is the way to offer one)."""
        import worldnet
        return worldnet.kv_set(self.app, key, value, done)

    def kv_get(self, key, done=None):
        """The value last set under `key`, from anybody's machine.
        `done(value, err)` — value is None for a key nobody has written
        yet, err as in kv_set (reading needs no sign-in)."""
        import worldnet
        return worldnet.kv_get(self.app, key, done)

    # ---------------------------------------------------------------- ui
    def add(self, node, x=None, y=None):
        if x is not None:
            node.x_pos = x
        if y is not None:
            node.y_pos = y
        self.group.add(node)
        return node

    # ------------------------------------------------------------ timers
    # APP TIME, not wall time: these advance only on frames this screen
    # actually runs, so they freeze while the app is backgrounded and die
    # when it quits — the two properties `task.after()` deliberately has
    # not got. The split: task.py is the MACHINE's timer (wall clock,
    # runs while you are hidden, survives your quit — net, chrome, slow
    # work); these are the APP's (an X mark that fades, a cooldown, a
    # deferred teardown). Anything musical is neither — the C sequencer
    # (synth.Seq) keeps time backgrounded and on the machine's one tempo.
    #
    # Milliseconds, matching task.after(500) — one unit machine-wide,
    # because two `after`s that disagree about what 0.5 means is a trap.

    def now(self):
        """Seconds of APP TIME since this app started, as a float.

        **REACH FOR THIS WHEREVER YOU WOULD HAVE WRITTEN
        `time.time()`**, because on a board that one is a trap and a
        silent one: MicroPython there has SINGLE-precision floats, so
        at epoch scale (1.75e9) the gap between representable values is
        about 82 SECONDS and

            self.next = time.time() + 9.4      # stores NO offset
            if time.time() >= self.next: ...   # true on the next frame

        fires every frame for ever. Measured on this build: offsets of
        1, 9.4, 12 and 60 seconds all store as 0.0. It works perfectly
        on the desktop, whose unix port has double precision, so the
        app is written on a laptop and is broken on every board with no
        error anywhere — which is how it arrived, as a game off TULIP
        WORLD throwing all of its balls out at once.

        Counting from the app's own start rather than from 1970 is what
        fixes it: the number stays in the seconds, where single
        precision still holds milliseconds.

            if self.ui.now() >= self.next_spawn:
                self.spawn()
                self.next_spawn = self.ui.now() + 9.4

        **It is the SAME CLOCK `after()` and `every()` run on**, dt for
        dt, so the two can never disagree about how long half a second
        is — and it stops while the app is backgrounded, exactly as
        they do. That is the point rather than a limitation: a game
        that spent a minute behind the REPL should come back to the
        gap it left, not to a minute of spawns it owes. For time that
        keeps running while you are away, `tulip.ticks_ms()` is the
        machine's clock; for what time it actually is, `clock.local()`.
        """
        return self._age / 1000.0

    def after(self, ms, fn, *args):
        """Call fn(*args) once, `ms` of app time from now. Returns a
        Timer with cancel() and .active.

        Fires from the host's tick, NOT from surfer's touch dispatch, so
        the callback may destroy nodes — the thing a touch handler may
        never do. Capture loop variables by default argument
        (`lambda m=mark: m.destroy()`), or every callback shares the
        loop's last value."""
        t = Timer(ms, fn, args, 0)
        self._timers.append(t)
        return t

    def soon(self, fn, *args):
        """Next frame — the ask-then-act idiom with a name. What a touch
        handler calls when it wants to do something illegal right now
        (destroy the tree being dispatched into, present another app).
        Unlike task.soon() it dies with this screen, so it cannot fire
        into an app that quit in between."""
        return self.after(0, fn, *args)

    def every(self, ms, fn, *args):
        """Call fn(*args) every `ms` of app time, until it returns False
        or you cancel(). A late repeat fires once and re-anchors rather
        than replaying the backlog — for drift-free beats use synth.Seq,
        which also keeps playing while you are backgrounded."""
        t = Timer(ms, fn, args, ms)
        self._timers.append(t)
        return t

    def tween(self, a, b, ms, fn, ease="linear"):
        """Walk a number from `a` to `b` over `ms`, calling fn(v) with
        each step. Returns the Timer, so `.cancel()` stops it.

        **THIS IS THE ONE FOR VALUES A NODE HAS NOT GOT** — a game's own
        angle, a volume, a camera offset, a colour channel. Anything
        that IS a node property (`x_pos`, `y_pos`, `opacity`, `scale`)
        should use `node.tween(...)` instead, which runs in C: no Python
        per frame, and it keeps going while the app is backgrounded.
        This one is Python on the app's own timers, so it costs a call a
        frame and FREEZES with the app — which is right for gameplay and
        wrong for chrome, the same split `after`/`every` already make
        against task.py.

        It lands EXACTLY on `b`, and that is worth stating because the
        obvious loop does not: stepping by a computed delta accumulates
        float error and stops a hair short, which for an opacity is
        invisible and for a position is a sprite that never quite
        arrives. The last call is `fn(b)` with the endpoint itself.
        """
        t = ("linear", "in", "out", "in_out")
        if ease not in t:
            raise ValueError("ease is 'linear', 'in', 'out' or 'in_out'")
        t0 = self.now()
        step = _frame_ms()

        def walk():
            # PROGRESS COMES FROM THE CLOCK, not from counting firings.
            # `every` re-anchors on a late repeat rather than replaying
            # the backlog (its own rule, and the right one) — so adding a
            # fixed step per call makes a tween run SLOWER than it was
            # asked for exactly when frames are slow, which is when
            # anything is moving. now() is app time and freezes with the
            # app, so the two agree about what a second is.
            el = (self.now() - t0) * 1000.0
            if el >= ms:
                fn(b)                 # the ENDPOINT, not a computed near-miss
                return False
            p = el / float(ms)
            if ease == "in":
                p = p * p
            elif ease == "out":
                p = 1.0 - (1.0 - p) * (1.0 - p)
            elif ease == "in_out":
                p = 2 * p * p if p < 0.5 else 1.0 - 2 * (1.0 - p) * (1.0 - p)
            fn(a + (b - a) * p)
            return True

        if ms <= 0:
            fn(b)
            return None
        return self.every(step, walk)

    def cooldown(self, name, ms):
        """Am I allowed to do this again yet? True arms the named
        lockout for `ms` and means go; False means still hot. One line
        at the site of the action, in place of a flag declared in
        build(), set at the collision and cleared in a callback:

            if self.ui.cooldown("hit", 300):
                self.bounce(a, b)

        Names are the app's own; an expired entry is replaced on the
        next ask, so the dict holds at most one Timer per distinct name
        ever used."""
        t = self._cooldowns.get(name)
        if t is not None and t.active:
            return False
        t = Timer(ms, None, (), 0)
        self._timers.append(t)
        self._cooldowns[name] = t
        return True

    def own(self, *images):
        """Free these images when this screen quits, AFTER its nodes.

            sky = self.ui.own(surfer.image_new(W, H))

        A surfer Image is not freed when Python drops it -- only
        destroy() frees the pixels -- so an app that builds its art in
        build() and never destroys it leaks every picture on every
        launch. parallax did: about ten launches, then `image_new
        failed`. And an app cannot free them itself, because the only
        hook it has on the way out is `closing`, which runs BEFORE the
        group is destroyed: a sprite still in the tree after its image
        is gone draws from freed memory, and that exits with no
        traceback anywhere. So the screen does it, in the one order that
        is safe -- group first, then everything it owned -- and it
        happens on every quit, including one that follows a build() that
        threw halfway. Returns the first image, so it wraps a
        constructor."""
        self._owned.extend(images)
        return images[0] if images else None

    # ------------------------------------------------------------ switch
    def present(self):
        """Make this the app on screen."""
        was = _current[0]
        if was is self:
            return self
        # WHAT IS QUEUED BELONGS TO THE APP THAT WAS ON SCREEN. Keys go
        # to the app on screen — that is the rule the whole key path is
        # built on — and a queue carried across a switch breaks it in
        # the one direction nobody looks.
        #
        # An app is only expected to drain `surfer.keys()` if it WANTS
        # keys, and a game does not: it reads `surfer.pad()`, which is
        # the same presses seen as a d-pad. So nothing drains the queue
        # while a game is up, `_take_hotkeys` dutifully puts every one
        # back each frame, and the space bar you have been jumping with
        # for five minutes is still sitting there. Switch to `friend`
        # and it types all of them into the box at once.
        #
        # Reported exactly that way. The fix is here rather than in the
        # game, because "every app that ignores keys must remember to
        # throw them away" is a rule that gets forgotten once and then
        # silently fills somebody's editor.
        surfer.keys()
        if was is not None:
            was.deactivate()
            # ...and it becomes the app quitting this one goes BACK to.
            # See _recent: focus order, which is not start order.
            if was in _recent:
                _recent.remove(was)
            _recent.insert(0, was)
        if self in _recent:
            _recent.remove(self)
        _current[0] = self
        self.active = True
        self.group.hidden = False
        # last added draws last: keep the app above older apps, and the
        # chrome above everything
        self.group.detach()
        surfer.screen().add(self.group)
        _build_bar()
        _front_bar()
        if self.activate_cb is not None:
            # Netted for deactivate's reason: an activate hook that
            # throws must not stop the screen it belongs to from
            # ARRIVING — the switch has already happened. And run under
            # this screen's own name: parallax REBUILDS its song tags
            # in activate, and present() is called from quit() — so
            # without the scope those would be stamped with whatever
            # app was dying when this one arrived.
            import synth
            prev = synth.owner(self.name)
            try:
                self.activate_cb(self)
            except Exception as e:            # noqa: BLE001
                self._hook_crashed("activate", e)
            finally:
                synth.owner(prev)
        return self

    def _hook_crashed(self, hook, e):
        tb = tb_text(e)
        print("%s's %s hook crashed:" % (self.name, hook))
        print(tb, end="")
        note_crash(getattr(self, "app", self.name), self.name, tb)

    def deactivate(self):
        """Off screen, still alive. No frames from here until present().

        THE HOOK IS NETTED, and the net is load-bearing: present() runs
        the outgoing screen's deactivate, and present() is also how the
        CRASH HANDLER puts the REPL back after an app dies. A hook that
        throws there escapes through the handler and takes the whole
        machine down — reported exactly that way, a generated app whose
        build() died before `self.snd` existed throwing AttributeError
        out of the recovery itself, burying the original traceback
        under the secondary one. Printed and recorded for `fix`; the
        switch completes regardless."""
        if not self.active:
            return
        self.active = False
        self.group.hidden = True
        if self.deactivate_cb is not None:
            import synth
            prev = synth.owner(self.name)
            try:
                self.deactivate_cb(self)
            except Exception as e:            # noqa: BLE001
                self._hook_crashed("deactivate", e)
            finally:
                synth.owner(prev)

    def quit(self):
        """Gone for good: hooks run, nodes freed, slot released.

        An app may REFUSE, by returning False from its quit hook: it stays
        alive and on screen and nothing here runs. That exists for one
        honest case — the editor with an unsaved buffer, which has to be
        able to put a question on the screen and act on the answer, and
        cannot do that from inside a teardown that has already started.
        An app that answers the question quits by calling quit() again.

        It costs the other apps nothing: a hook that returns None, which
        is all of them, goes straight through. The hook now runs BEFORE
        deactivate rather than after — it has to, since a refused quit
        must not leave the app hidden — and that is safe because every
        quit hook in the tree is already self-sufficient (parallax's
        calls its own deactivate first, and deactivate is idempotent).

        **A REFUSAL IS `False`; AN EXCEPTION IS NOT ONE.** The hook is
        netted for activate's and deactivate's reason and one worse:
        an app that throws out of `closing` was UNCLOSABLE. The
        teardown stopped on the way out — before `running.pop`, before
        `_order.remove`, before the group was destroyed — so the app
        kept its slot on the bar, and the red x ran the same broken
        hook again, and again. Reported exactly that way: a generated
        app died in `frame()` with a missing attribute, the crash
        handler's own `scr.quit()` hit `AttributeError: no attribute
        'snd'` in `closing`, and what the machine was left holding was
        a dead app nobody could remove.

        A hook that throws has said nothing about whether the app
        wants to stay; it has only proved it is broken, and a broken
        app must still be closable. So it is printed, recorded for
        `fix`, and the teardown carries on."""
        if not self.running:
            return
        if self.quit_cb is not None:
            import synth
            prev = synth.owner(self.name)
            try:
                if self.quit_cb(self) is False:
                    return
            except Exception as e:            # noqa: BLE001
                self._hook_crashed("closing", e)
            finally:
                synth.owner(prev)
        self.deactivate()
        self.running = False
        # Timers die WITH the screen, deadened one by one so a handle
        # somebody kept reads .active False rather than lying — and so a
        # quit from inside a timer callback stops the rest of that
        # frame's due list firing into a destroyed group (_run_timers
        # checks scr.running between callbacks).
        for t in self._timers:
            t.active = False
        del self._timers[:]
        self._cooldowns.clear()
        # THE MACHINE TAKES BACK WHAT THE APP FORGOT. Everything this
        # app allocated — stamped by the host wherever its code ran —
        # goes back now, however it was tagged: a Group the closing
        # hook never released, and the bare `synth.DrumHitSynth(n)`
        # that no Group's release could ever reach (face_ball's leak:
        # two untagged synths and a bus outliving every quit, visible
        # only in synth.report()). A well-written app's own release()
        # has already run in the hook above, so this finds nothing.
        # AFTER the hook — a refused quit must sweep nothing — and
        # netted, because a broken sweep must not make an app
        # unclosable: the closing hook's own lesson.
        try:
            import synth
            synth.release_app(self.name)
        except Exception as e:                # noqa: BLE001
            sys.print_exception(e)
        running.pop(self.name, None)
        if self in _order:
            _order.remove(self)
        if self in _recent:
            _recent.remove(self)     # never hold a destroyed screen
        self.group.destroy()
        # sprites first (just now, with the group), THEN their images
        owned, self._owned = self._owned, []
        for im in owned:
            try:
                im.destroy()
            except Exception as e:            # noqa: BLE001
                sys.print_exception(e)
        if _current[0] is self:
            _current[0] = None
            # BACK TO WHERE YOU CAME FROM, not to the REPL. Quitting is
            # how you finish with an app, and what you were doing before
            # it is almost always what you want next: /run an app from
            # friend, quit it, and you are in friend again. This used to
            # present _order[0] — the oldest survivor, i.e. always the
            # REPL — so every quit dropped you at the prompt however deep
            # you were.
            #
            # _recent is focus order, which is NOT start order: ^Tab, the
            # launcher and an app presenting itself all go through
            # present(), so all of them count. Entries are dropped as
            # they quit, so the loop cannot resurrect a destroyed screen;
            # _order[0] is the floor, and with nothing else running that
            # is the REPL, which is right.
            nxt = None
            for scr in _recent:
                if scr in _order:
                    nxt = scr
                    break
            if nxt is None and _order:
                nxt = _order[0]
            if nxt is not None:
                nxt.present()
        _build_bar()

    def switch(self):
        """The next app in start order, wrapping."""
        if len(_order) < 2:
            return
        i = _order.index(self) if self in _order else -1
        _order[(i + 1) % len(_order)].present()

    def retitle(self, subtitle):
        """Change this app's second line on the bar, and redraw it.

        A REBUILD, which is the expensive answer — the bar bakes its
        skins and this throws them away. That is right here and would be
        wrong in a loop: a subtitle changes when a file is opened or
        saved, not per frame. Callers must compare before calling, and
        this returns early if nothing moved so that a caller who forgets
        is merely wasteful rather than fatal."""
        if subtitle == self.subtitle:
            return
        self.subtitle = subtitle
        _build_bar()


# ------------------------------------------------------------------ chrome
_ios = [False, None]     # tried yet, and the module if there is one


def _host_chrome_tick():
    """The host's own key bar, where the host draws one (iOS today).

    Two things per frame and both are cheap: let the bar re-place itself
    (the keyboard moves and the device rotates without telling anybody),
    and pick up its pad button — the bar is UIKit and cannot reach
    vpad.py, so the button COUNTS and this acts on the count. A count
    rather than a flag because a press during a frame the VM was busy in
    should still arrive."""
    if not _ios[0]:
        _ios[0] = True
        try:
            import c_ios
            _ios[1] = c_ios
        except ImportError:
            return               # every other target: nothing to do, ever
    c_ios = _ios[1]
    if c_ios is None:
        return
    c_ios.tick()
    n = c_ios.pad_taps()
    if n:
        import vpad
        for _ in range(n & 1):   # an even number of presses is where it was
            vpad.toggle()
        _bar().build()           # the pad button's state lives in the bar
    # ...and the reboot key, which the bar only shows once the device is
    # being held the other way up. The machine is the shape it BOOTED —
    # surfer's framebuffer is allocated once and SDL locks the app to
    # its aspect — so turning the phone can do nothing by itself, and a
    # machine that ignores you is indistinguishable from one that has
    # hung. This is the way through.
    #
    # `sys.modules` and never `import tulip`: that name BOOTS a Tulip
    # (see its own note), and this is the host we are already inside.
    if getattr(c_ios, "reboot_asked", None) and c_ios.reboot_asked():
        host = sys.modules.get("tulip")
        if host is not None:
            host.reboot()        # does not return


def _front_bar():
    # the overlay (the virtual pad) first, so it rides above every app
    # group but below the bar and the launcher panel
    if _overlay[0] is not None:
        _overlay[0].detach()
        surfer.screen().add(_overlay[0])
    _bar().front()
    # the bar sits above the scrim, so its buttons still work with the
    # launcher open; the panel goes above both
    if _popup[0] is not None:
        _popup[0].detach()
        surfer.screen().add(_popup[0])


def _build_bar():
    _bar().build()


def _quit_current():
    """Quit the app on screen. The REPL is app #0 and has nothing to quit
    to, so it is never the one that goes."""
    scr = _current[0]
    first = _order[0] if _order else None
    if scr is not None and scr is not first:
        scr.quit()


# ---------------------------------------------------------------- launcher
#
# One flat list of every app on the machine, opened by the tulip button.
# NOT split into running and available: that split made you look in two
# places for a name you already knew, and the answer to "what happens if
# I tap it" is the same either way — you end up in that app. start()
# already focuses one that is running rather than importing it twice.
#
# Styled from the TASK BAR's palette rather than a colour scheme of its
# own (it used to be a purple panel on a grey bar), so a user who
# recolours the bar recolours this with it.
# ...and the LAUNCHER is in POINTS like the bar it comes out of, or a
# 1.5x strip opens a 1x menu and the thing you tap in the menu is
# smaller than the thing you tapped to get there.
_px = px


# The launcher's own face, up with everything else — a 12px name in a
# 72px row is the same mismatch the bar had.
ROW_FACE = unfit(FONT_MID if SCALE > 1 else FONT_SMALL)

PANEL_W = _px(240)
# 48, not 28. 28px is 4.2 mm on the panel and the list is the one place
# you pick from a column of near-identical targets, which is where a
# too-small row stops being awkward and starts being wrong.
ROW_H = _px(48)
# How far a finger may wander and still count as a tap. Past this the
# scrollview takes the gesture (STEAL_PX is 8 in surfer's input.c) and
# synthesises an UP to the row, so without this check every scroll would
# launch whatever it started on.
# A TAP IS SIX PIXELS, AND IT HAS TO BE FEWER THAN SURFER'S EIGHT.
#
# surfer's scrollview steals a gesture after STEAL_PX (8) along its axis
# and hands the node that had it a synthetic UP. If a row calls anything
# past that distance a "tap", then every drag of 9 pixels launches the
# app it started on — and, worse, tears down the list while surfer is
# mid-steal. That is what locked up the web build on Safari: the freed
# scrollview was captured a line later and the next move called through
# a recycled slot ("Out of bounds memory access" in the console).
#
# surfer is hardened against the second half now, but the number still
# has to be under 64: a steal must never look like a tap.
TAP_SLOP2 = 36


def toggle_launcher():
    if _popup[0] is not None:
        close_launcher()
        return
    open_launcher()


def launcher_open():
    """Is the app list up? The task bar asks, so it can draw the tulip
    button pressed while it is."""
    return _popup[0] is not None


def launcher_layout():
    """(x, y, w, h) of the panel as DRAWN, or None when it is shut —
    taskbar.layout()'s answer to taskbar.layout()'s problem: surfer nodes
    cannot be walked from Python, so a test that wants to know where the
    list landed has to be told rather than recompute the arithmetic and
    then agree with itself."""
    return _panel_at[0] if _popup[0] is not None else None


def launcher_rows():
    """[(name, kind)] as the root panel drew them, top to bottom —
    kind is "app" or "folder". The same contract as launcher_layout:
    told, not recomputed."""
    return list(_rows_shown[0]) if _popup[0] is not None else None


def launcher_sub():
    """(folder, (x, y, w, h), names) of the open cascade, or None."""
    if _popup[0] is None or _sub[0] is None:
        return None
    return (_sub[3], _sub[2], tuple(_sub[4]))


# The launcher's folder GROUPS, Windows 95's arrangement: a folder row
# wears an arrow and opens a cascade beside the panel. Which apps sit
# where is POLICY, so it is a table — and an app the machine has that
# no list names is the user's own, gathered under "Yours" at the top,
# because the thing you made or downloaded is the thing you are most
# likely opening. framebench and the benchmarks are not here: they
# print rather than present and were never apps.
LAUNCHER_GROUPS = (
    ("Music", ("amyboard", "audioview", "gamma9001", "midicontrol",
               "midimon", "pattern", "player", "rack", "tb303", "voices")),
    ("Demos", ("forest", "isostage", "lifetv", "lowpoly", "oscdemo", "pulse",
               "shaders", "tweens", "viewfinder", "widgets", "parallax")),
    ("Games", ("nes", "solitaire")),
    # friend is deliberately NOT in Dev: writing an app by asking for
    # one is the machine's front door, not a developer tool, so it sits
    # on the root panel with files, settings and world.
    ("Dev", ("atlas", "editor", "pixie", "ssh", "tasks", "padtest",
             "fontshow", "screenshare", "sting", "hwtest", "cvbench", "cvgate",
             "cvscope", "cvnote")),
)


def launcher_place(names=None):
    """Every app -> the folder it files under ("" = the root panel,
    "Yours" = the user drawer's own): the built-in table with the
    user's arrangement (prefs "launcher_groups", written by settings'
    Taskbar tab) laid over it. `names` is the machine's scan, so the
    user's OWN apps get a placement too — they default to Yours and
    can be filed anywhere the shipped ones can. An app a future build
    ships that the saved blob never heard of falls to the built-in
    placement rather than vanishing; a saved name the machine no
    longer has is skipped the same way."""
    place = {}
    for n in FROZEN_APPS:
        place[n] = ""
    for t, members in LAUNCHER_GROUPS:
        for m in members:
            if m in place:
                place[m] = t
    if names:
        for n in names:
            if n not in place:
                place[n] = "Yours"
    try:
        import prefs
        saved = prefs.get("launcher_groups", None)
    except ImportError:
        saved = None
    if isinstance(saved, dict):
        titles = [t for t, _m in LAUNCHER_GROUPS]
        for t, members in saved.items():
            if t == "Root":
                want = ""
            elif t == "Yours" or t in titles:
                want = t
            else:
                continue          # a folder this build has not got
            for m in members:
                if m in place:
                    place[m] = want
    return place


def warm_launcher():
    """The launcher's cold scan, spread one module a frame: a generator
    for task.run(), started by tulip.py a moment after boot. is_app
    reads every source in the drawer ONCE a session, and the first tap
    on the tulip button used to pay for all of it in one frame -- close
    to a second on the P4X before utf8_text took the C decoder, and
    still a visible hitch after. Done here, out of sight, the first tap
    costs what every later one does. A module a frame so a boot with a
    hundred files in the drawer never stalls a frame for the lot."""
    yield from _rescan_steps()


# THE LAUNCHER'S SCAN IS CACHED, AND REVALIDATED BEHIND THE OPEN LIST.
# open_launcher and every folder tap used to call modules() afresh: a
# listdir of each drawer on sys.path and two stats per folder in it,
# which on a mounted SD card is a large part of a second -- paid between
# the tap and the panel appearing, every time, and again for each
# cascade. Now the list draws from the last scan at once; the rescan
# runs a step a frame afterwards (task.run), and if it finds the drawer
# changed the open launcher is rebuilt where it stands (launcher_tick).
# So a new app shows up a moment after the list opens rather than the
# list waiting for the disk every time.
_scan = [None, None]      # [app names from the last scan, the running Task]
_stale = [False]          # the open launcher was drawn from an old scan
_groups_shown = [()]      # the groups the open launcher drew: the cascade's


def _rescan_steps():
    names = yield from _modules_steps()
    out = []
    for n in names:
        known = n in FROZEN_APPS or n in _is_app_cache
        if is_app(n):
            out.append(n)
        if not known:
            yield                 # that one read a file
    out += tx_apps()              # exclusive apps, after the Python ones
    if _scan[0] is not None and out != _scan[0] and _popup[0] is not None:
        _stale[0] = True
    _scan[0] = out
    _scan[1] = None


def _rescan():
    """Start the background rescan unless one is already stepping."""
    t = _scan[1]
    if t is not None and not t.finished and not t.cancelled:
        return
    try:
        import task
        _scan[1] = task.run(_rescan_steps())
    except ImportError:
        _scan[0] = None           # no scheduler: scan in full next time


def launcher_names():
    """The apps the launcher lists: the last scan's, or a full scan now
    when there has not been one."""
    if _scan[0] is None:
        _scan[0] = [n for n in modules() if is_app(n)] + tx_apps()
    return _scan[0]


def launcher_groups(fresh=True):
    """(groups, root): the folder list as it will DRAW — a group only
    appears when at least one of its apps exists on this build — and
    the root apps, the ones filed under no folder."""
    if fresh:
        _scan[0] = None           # a caller asking by hand gets the disk
    names = launcher_names()
    place = launcher_place(names)
    yours = tuple(n for n in names if place.get(n) == "Yours")
    root = [n for n in names if place.get(n) == ""]
    out = []
    if yours:
        out.append(("Yours", yours))
    for title, _members in LAUNCHER_GROUPS:
        have = tuple(n for n in names if place.get(n) == title)
        if have:
            out.append((title, have))
    return out, root


def open_launcher(revalidate=True):
    """Every app, over the tulip button — folders first, Windows 95's
    arrangement: Yours (the machine's own drawer, when it has one),
    then the shipped groups, each opening a cascade beside the panel;
    then the root apps. Tap one to go to it; tap anywhere else to put
    the list away."""
    p = _bar().palette()

    groups, root = launcher_groups(fresh=False)
    _groups_shown[0] = groups
    _stale[0] = False
    if revalidate:
        _rescan()
    rows = ([(t, "folder") for t, _m in groups]
            + [(n, "app") for n in root])
    if not rows:
        return
    _rows_shown[0] = tuple(rows)
    content = len(rows) * ROW_H
    h = min(APP_H - 20, content + 12)
    # IT STANDS ON THE BAR, and lines up with the button it came out of:
    # its left edge is the tulip plate's and its foot is the strip's top
    # pixel, with no bevel between them (panel_skin's `foot`). It used to
    # float 2px clear on both, which is a menu hovering over a task bar
    # rather than a menu that is part of one — and 2px of app showing
    # through the joint is the whole difference.
    x0, y0 = _bar().apps_x(), APP_H - h
    _panel_at[0] = (x0, y0, PANEL_W, h)

    # The SCRIM is why a tap anywhere else closes this: a full-screen
    # group with a handler, under the panel and under the bar. It has to
    # be a group with a clip size — that is the only thing that makes a
    # group hittable — and it must sit BELOW the bar, or the bar's own
    # buttons would stop working while the list is open.
    scrim = surfer.group(0, 0)
    scrim.set_clip(W, H)
    scrim.on_touch = lambda _phase, _x, _y: close_launcher()
    surfer.screen().add(scrim)
    _scrim[0] = scrim

    g = surfer.group(0, 0)
    # held, because a surfer Image is NOT freed when Python drops it —
    # only destroy() releases the pixels, so the panel is torn down by
    # hand in close_launcher rather than leaking one per open
    _panel_img[0] = _bar().panel_skin(PANEL_W, h, foot=False)
    g.add(surfer.sprite(_panel_img[0], x0, y0))
    # A BAR, because this is the case the scrollbar rules describe: a
    # bounded list you cannot eyeball. It also says the list scrolls at
    # all, which nothing else here did — and it is a second way to move
    # it, which matters on a desktop browser where a click-drag may not
    # reach us the way it does elsewhere (Safari, reported).
    sv = surfer.scrollview(x0 + 4, y0 + 6, PANEL_W - 14, h - 12)
    g.add(sv)
    bar = surfer.scrollbar(x0 + PANEL_W - 9, y0 + 6, h - 12)
    g.add(bar)
    bar.set_range(content, h - 12, 0)
    bar.callback = lambda pos: sv.scroll_to(0, int(pos))

    y = 0
    for name, kind in rows:
        _launch_row(sv, 0, y, name, kind, p)
        y += ROW_H

    surfer.screen().add(g)
    _popup[0] = g
    _bar_sync[0] = (bar, sv, content, h - 12)
    _bar().set_apps_down(True)
    _front_bar()


def _launch_row(parent, x, y, name, kind, p):
    """One launcher row, app or folder — a ROW is a group with the
    handler on it, never a rect with a label stacked over it: a hit
    walks UP from the topmost node, so a handler on the background
    would never see a tap that landed on the text (CLAUDE.md, learned
    three times now)."""
    cur = _current[0]
    scr = running.get(name) if kind == "app" else None
    row = surfer.group(x, y)
    row.set_clip(PANEL_W - 14, ROW_H)
    parent.add(row)
    if scr is not None and scr is cur:
        row.add(surfer.rect(0, 1, PANEL_W - 14, ROW_H - 2, p.face))
    # Pressed feedback, added ABOVE the on-screen-app fill and BELOW
    # the text so it reads as the row lighting up rather than the
    # label being covered. Hidden until a finger is on it; `hidden`
    # is write-only on a node, so which one is lit is remembered in
    # _hl rather than read back off the tree.
    hl = surfer.rect(0, 1, PANEL_W - 14, ROW_H - 2, p.light)
    hl.hidden = True
    row.add(hl)
    # THE ICON, and here every row gets one — the default folder
    # included, which for a FOLDER row is not a stand-in but the
    # literal picture of what it is. A list where some rows have a
    # picture and some do not reads as broken.
    # ...a FOLDER row's own name reaches the atlas too: the launcher
    # groups have pictures there now (headphones, a demo disc, a die, a
    # hammer), and one the atlas has not got — Yours — falls through to
    # the default folder, which for that row is the honest picture.
    # appicon.SIZE is the BAKED size — scaling it would only move the
    # centring, so the SPRITE scales and the arithmetic uses what lands
    # on the glass. Same rule as the bar's own icons.
    isz = _px(appicon.SIZE)
    ico = appicon.node(name, _px(8), (ROW_H - isz) // 2, default=True)
    ind = _px(10)
    if ico is not None:
        if SCALE != 1:
            ico.scale = SCALE
        row.add(ico)
        ind = _px(8) + isz + _px(10)
    tx = kind == "app" and is_tx(name)
    row.add(surfer.label((name[:-3] if tx else name)[:24], ind,
                         (ROW_H - _px(12)) // 2, p.text, ROW_FACE))
    if tx:
        # AN EXCLUSIVE APP WEARS A TAG, World's own orange one: tapping
        # it takes the whole machine, which is not what the rows around
        # it do. Measured round its word (world's pill, and its rule),
        # the word built first and added after the plate.
        lab = surfer.label("tx", 0, 0, surfer.rgb(255, 255, 255), FONT_SMALL)
        pw, ph = lab.w + _px(12), lab.h + _px(4)
        px = PANEL_W - 14 - pw - _px(8)
        py = (ROW_H - ph) // 2
        row.add(surfer.rect(px, py, pw, ph, surfer.rgb(196, 84, 20)))
        lab.x_pos = px + (pw - lab.w) // 2
        lab.y_pos = py + (ph - lab.h) // 2
        row.add(lab)
    if kind == "folder":
        # Windows 95's arrow: the row says a cascade comes out of it.
        row.add(surfer.label(">", PANEL_W - _px(32), (ROW_H - _px(12)) // 2,
                             p.text, ROW_FACE))
        _tappable(row, ("folder", name), hl)
        return
    if scr is not None:
        # a running app gets a dot, so the list still tells you what
        # is up without needing a section to say so
        row.add(surfer.rect(PANEL_W - 30, ROW_H // 2 - 4, 8, 8, p.dark))
    # A running SINGLE app's row carries its screen, so the tap focuses
    # it. A MULTI app's row carries the NAME even while copies run —
    # tapping the launcher entry means "another one", the flag's rule —
    # and start() is what knows that.
    _tappable(row, scr if scr is not None and not scr.multi else name, hl)


def _close_sub():
    _sub_sync[0] = None
    _sub_sync[1] = -1
    if _sub[0] is not None:
        _clear_hl()
        _sub[0].destroy()
        _sub[0] = None
    if _sub[1] is not None:
        _sub[1].destroy()
        _sub[1] = None
    _sub[2] = _sub[3] = None
    _sub[4] = ()


def _toggle_sub(title):
    """The cascade: a folder's own panel, standing beside the root one
    with the same foot on the bar. Tapping the folder again — or a
    different folder — is handled here, and both arrive DEFERRED
    through launcher_tick, never from inside the dispatch that is
    walking the row's own tree."""
    if _sub[3] == title:
        _close_sub()
        return
    _close_sub()
    names = ()
    for t, members in _groups_shown[0]:
        if t == title:
            names = members
            break
    if not names:
        return
    p = _bar().palette()
    h = min(APP_H - 20, len(names) * ROW_H + 12)
    x0 = _panel_at[0][0] + PANEL_W
    # THE CASCADE COMES OUT OF ITS ARROW, Windows 95's own geometry: the
    # sub-panel's top lines up with the folder row that opened it,
    # clamped so the whole thing stays on screen. Bottom-anchoring it
    # read as a second, unrelated menu standing on the bar.
    row_y = APP_H - h
    for i, (n, k) in enumerate(_rows_shown[0]):
        if k == "folder" and n == title:
            off = 0
            st = _bar_sync[0]
            if st is not None and st[1] is not None:
                off = st[1].scroll_offset()[1]
            row_y = _panel_at[0][1] + 6 + i * ROW_H - off
            break
    y0 = max(10, min(row_y, APP_H - h))
    g = surfer.group(0, 0)
    # ...and a cascade that floats gets its foot bevel back; only one
    # standing on the bar leaves that edge flat.
    _sub[1] = _bar().panel_skin(PANEL_W, h, foot=(y0 + h < APP_H))
    g.add(surfer.sprite(_sub[1], x0, y0))
    # A CASCADE SCROLLS, exactly like the root panel it came out of.
    # It did not, and the height above is why that showed: `h` is
    # CLAMPED to the screen, so a folder with more apps in it than fit
    # drew its rows straight down past the clamp and the ones past the
    # bottom were simply unreachable — no bar, nothing to drag, and no
    # way to tell a cut-off list from a short one. `Yours` is the folder
    # that hits it first, because it is where everything the user makes
    # or downloads goes.
    content = len(names) * ROW_H
    sv = surfer.scrollview(x0 + 4, y0 + 6, PANEL_W - 14, h - 12)
    g.add(sv)
    bar = surfer.scrollbar(x0 + PANEL_W - 9, y0 + 6, h - 12)
    g.add(bar)
    bar.set_range(content, h - 12, 0)
    bar.callback = lambda pos: sv.scroll_to(0, int(pos))
    y = 0
    for name in names:
        _launch_row(sv, 0, y, name, "app", p)
        y += ROW_H
    _sub_sync[0] = (bar, sv, content, h - 12)
    _sub_sync[1] = -1
    surfer.screen().add(g)
    _sub[0] = g
    _sub[2] = (x0, y0, PANEL_W, h)
    _sub[3] = title
    _sub[4] = names
    _front_bar()


# --------------------------------------------------------------- fields
class Fields:
    """The text fields on one screen, and which one has the keyboard.

        self.ring = ui.Fields(on=FIELD_ON, off=FIELD)
        self.ring.add(ti, plate=bg, where=g, on_enter=self.save,
                      live=lambda: self.tabs.value == 2)
        ...
        for k in surfer.keys():
            if not self.ring.key(k):
                ...                  # not a field's: the app's own keys

**A TEXTINPUT HAS NO KEYBOARD OF ITS OWN**, so every app drains
`surfer.keys()` and hands each key to the field it thinks is focused
-- and settings, world, pixie and nodes each wrote that by hand, with
Tab doing something different in each (world moved on; settings typed
an invisible tab INTO the wifi password). This is the one answer:

- **Tab moves on, shift+Tab moves back, and both wrap.** ctrl+Tab never
  arrives here -- the host takes it to switch apps.
- **ORDER IS TOP TO BOTTOM, THEN LEFT TO RIGHT**, read off each field's
  own position when it is added (`where`, the node that was placed --
  usually the plate's group, since a textinput sits at a fixed inset
  inside it), ties in the order added. No tabindex: a screen is laid out
  to be read in that order already. Positions are parent-relative, so
  one ring is for fields in ONE layout, and `live` is how fields on a
  tab page or a dialog that is not up stay out of the walk -- `hidden`
  is write-only on a node, so the app says what is showing.
- **Enter submits where the field has `on_enter`, and moves on where it
  has not** -- world's rule, and the one a form wants (ssid, Enter,
  password). A textarea takes its Enter as a new line before either.
- **Focus SHOWS**: the caret flag, and the plate recoloured when
  `on`/`off` colours were given (a rect's colour can change; a label's
  cannot, rally's rule).
- A key for a field that is not live goes nowhere rather than into a
  box on a page you cannot see.
"""

    def __init__(self, on=None, off=None):
        self.on, self.off = on, off
        self.rows = []               # [order, ti, plate, on_enter, live]
        self.focused = None

    def add(self, ti, plate=None, on_enter=None, live=None, where=None):
        n = where if where is not None else ti
        self.rows.append([(n.y_pos, n.x_pos, len(self.rows)), ti, plate,
                          on_enter, live])
        return ti

    def forget(self, ti):
        """Drop a field whose node is about to be destroyed."""
        self.rows = [r for r in self.rows if r[1] is not ti]
        if self.focused is ti:
            self.focused = None

    def _live(self, r):
        try:
            return r[4] is None or bool(r[4]())
        except Exception:        # noqa: BLE001 -- a predicate may not wedge typing
            return False

    def walk(self):
        """The live fields, in tab order."""
        rows = [r for r in self.rows if self._live(r)]
        rows.sort(key=lambda r: r[0])   # orders are unique: stable enough
        return [r[1] for r in rows]

    def focus(self, ti):
        """Give `ti` the keyboard (None takes it from everybody)."""
        self.focused = ti
        for r in self.rows:
            mine = r[1] is ti
            r[1].focus(mine)
            if r[2] is not None and self.on is not None:
                r[2].set_color(self.on if mine else self.off)

    def step(self, d=1):
        """Move the focus d fields along the walk, wrapping."""
        order = self.walk()
        if not order:
            return
        if self.focused in order:
            i = (order.index(self.focused) + d) % len(order)
        else:
            i = 0 if d > 0 else len(order) - 1
        self.focus(order[i])

    def _row(self, ti):
        for r in self.rows:
            if r[1] is ti:
                return r
        return None

    def key(self, k):
        """One event from surfer.keys(). True if a field (or the ring)
        took it; False is the app's."""
        if k[0] == surfer.KEY_TEXT and k[1] == "\t":
            self.step(-1 if len(k) > 2 and k[2] else 1)
            return True
        ti = self.focused
        r = self._row(ti) if ti is not None else None
        if r is None or not self._live(r):
            return False
        if ti.key(k):
            return True
        if k[0] == surfer.KEY_ENTER:
            if r[3] is not None:
                r[3]()
            else:
                self.step(1)
            return True
        return False


# ---------------------------------------------------------------- alert
#
# A system modal: the machine saying something the app on screen did not.
# There is exactly one at a time — a second `alert` replaces the first,
# because a queue of these is a machine arguing with itself.
_alert = [None, None, False]     # [group, image, dismiss asked for]
ALERT_W, ALERT_H = fit(520), fit(170)


def alert(text, ok="OK"):
    """Put a message up over everything and wait for a tap.

    Over EVERYTHING, task bar included: it is the machine talking, not an
    app, so it is added last and `_front_bar()` is deliberately not
    called after it. That is also why it is not a UIScreen — it has no
    slot, cannot be switched to, and quitting is not what dismissing it
    means.

    The tap does NOT destroy it. The handler runs inside surfer's touch
    dispatch, from a node inside the very group a destroy would free —
    the task bar's rule, learned there — so it asks, and tick() does the
    work one frame later."""
    dismiss_alert()
    g = surfer.group(0, 0)
    g.set_clip(W, H)             # a clipped group is what makes it hittable
    # the scrim is the group itself: it draws nothing, so what is behind
    # stays visible, and it swallows every tap that misses the panel
    x0, y0 = (W - ALERT_W) // 2, (APP_H - ALERT_H) // 2
    p = _bar().palette()
    img = _bar().panel_skin(ALERT_W, ALERT_H)
    _alert[1] = img
    g.add(surfer.sprite(img, x0, y0))
    lb = surfer.label(text, 0, y0 + fit(46), p.text, FONT_MID)
    lb.x_pos = x0 + max(fit(12), (ALERT_W - lb.w) // 2)   # centred by MEASURING
    g.add(lb)
    b = surfer.button(x0 + (ALERT_W - fit(110)) // 2, y0 + ALERT_H - fit(62),
                      fit(110), fit(40), ok)
    b.callback = lambda _v: _ask_dismiss()
    g.add(b)
    g.on_touch = lambda _phase, _x, _y: _ask_dismiss()
    surfer.screen().add(g)
    _alert[0] = g
    _alert[2] = False
    return g


def alert_open():
    """Is a modal up? For the tests, and for anything that wants to know
    whether the machine is waiting on an answer."""
    return _alert[0] is not None


def chrome_grabbing():
    """Is MACHINE CHROME intercepting the glass right now — the Apps
    launcher, a file picker, or an alert?

    This is the question a POLLED app must ask, and only a polled one.
    `surfer.touches()` reports the raw finger from the HAL: it does not
    know the launcher panel is drawn on top of the app, that a pick has
    a scrim, or that dispatch already handed the tap to a bar button.
    So an app that reads it (pixie, pattern, voices...) draws UNDER the
    launcher a note nobody meant. A DISPATCHED app never sees this — the
    chrome is a sibling above it and eats the touch on the way up — so
    this exists for the poll alone. Drain the poll while it is true; do
    not act on it. (The task bar strip itself is not chrome that grabs:
    it sits below APP_H, so a tap on it is outside any app's own area to
    begin with — this is about the modals the bar OPENS.)"""
    return _popup[0] is not None or _pick[0] is not None \
        or _alert[0] is not None


def _ask_dismiss():
    _alert[2] = True


def dismiss_alert():
    """Take it down. Safe when there is nothing up."""
    if _alert[0] is not None:
        _alert[0].destroy()
        _alert[0] = None
    if _alert[1] is not None:
        # nodes first, then the image they were drawn from — the
        # launcher's rule, and for its reason: a surfer Image is not
        # freed when Python drops it.
        _alert[1].destroy()
        _alert[1] = None
    _alert[2] = False


def alert_tick():
    """Do what a tap asked for, one frame later."""
    if _alert[2]:
        dismiss_alert()


# ------------------------------------------------------------- the picker
#
# ONE file picker for the whole machine, because there were four and they
# had drifted into four different answers to the same questions.
#
# pixie's was a copy of the editor's down to the comment wording; world's
# docstring says it is atlas's dialog widened. Between them they
# disagreed on every decision worth making: tap-selects-then-OK (editor,
# pixie) against tap-acts (atlas, world); `os.chdir` on the whole machine
# (editor, pixie) against a private path (atlas, world); a non-matching
# file shown dim (editor, pixie) against hidden (world); floored at home
# (atlas, world) against able to walk to `/` (editor, pixie). Three of
# the four had independently learned to reset the scroll on a refill and
# the fourth had not; three had a flick guard and the fourth fired on
# TOUCH_DOWN with none.
#
# What is settled here, and why:
#
#   - **A TAP SELECTS, THE BUTTON COMMITS.** The caller names that
#     button ("Save", "Upload", "Open"), so it is the whole point of the
#     dialog and a tap that committed for it would make it a decoration.
#     A FOLDER is the exception and descends on the tap, because
#     "select a folder and press OK to go into it" is a second meaning
#     for OK and the wrong one.
#   - **A PRIVATE PATH, never `os.chdir`.** A picker moving the whole
#     machine's working directory is a side effect on every other app,
#     and it made the result path depend on when you asked. What comes
#     back is ABSOLUTE, so a caller needs nothing else.
#   - **A file that does not match is SHOWN, and inert.** You should be
#     able to see the .png is there — the editor's argument, and world's
#     hiding had no counter-argument.
#   - **`..` stops at home.** Above it is the host's filesystem on a
#     desktop, which is not somewhere an app should be writing. The
#     editor is the one real exception and passes `floor="/"`.
#
# It lives here beside `alert` because it is the same kind of thing: a
# machine-level modal with a scrim, an ask-then-act tick, and one at a
# time. Putting it in its own module would mean every app remembering to
# drive its tick, which is a rule that gets forgotten once and then
# silently does nothing.

PICK_W, PICK_H = fit(560), fit(468)
PICK_ROW_H = fit(40)                 # 6.0mm on the 169dpi panel; 20 was 3.0
PICK_ROWS = 9
PICK_TITLE_H = fit(52)
PICK_ICON = 16
# A selection needs a colour the bar's palette has not got — face/dim/
# text are the only shades it derives, and none of them says "this one".
PICK_SEL = surfer.rgb(52, 92, 148)

# [group, panel image, asked, state] — the shape `_alert` uses, plus the
# browsing state a picker has and an alert does not.
_pick = [None, None, None, None]
# The two row icons, decoded ONCE for the session and deliberately never
# freed: every picker the machine opens draws from them, and a surfer
# Image is not released when Python drops it, so decoding per dialog
# would leak 16x16 twice a time. Separate from _pick[1] — they had one
# slot between them at first, and the panel skin overwrote the icons on
# every open, which is why the first draft drew "[name]" instead.
_pick_ico = [None, None, False]


def file_icons():
    """The machine's (folder, page) pictures, or (None, None).

    THE SAME TWO the file picker draws, and that is the point of it
    being public: `world`'s board lists folders and files the same way
    `ui.pick` does, and a board that invented its own pair would mean
    two pictures for "this is a folder" on one machine. Decoded once for
    the session and never freed — every picker the machine opens draws
    from these.
    """
    return _pick_icons()


def _pick_icons():
    """(folder, page) images, or (None, None) on a build without them.

    Moved here from edit.py, which is where they were baked for and
    which is now one of five callers. A build that never ran
    tools/gen_editor_icons.py still gets a working picker with no icons
    rather than an ImportError at the worst moment.
    """
    if _pick_ico[2]:
        return _pick_ico[0], _pick_ico[1]
    try:
        import editor_assets
        _pick_ico[0] = surfer.image(editor_assets.FOLDER)
        _pick_ico[1] = surfer.image(editor_assets.PAGE)
    except Exception:
        _pick_ico[0] = _pick_ico[1] = None
    _pick_ico[2] = True
    return _pick_ico[0], _pick_ico[1]


def _pick_home():
    """The floor `..` stops at: the user's own drawer."""
    try:
        import fs
        return fs.root().rstrip("/") or "/"
    except Exception:
        return "/"


def _pick_isdir(path):
    """os.stat's mode, S_ISDIR by hand — MicroPython has no `stat`
    module on every build, and this is the one line all four pickers
    had their own copy of."""
    try:
        return bool(os.stat(path)[0] & 0x4000)
    except OSError:
        return False


def _pick_ok_ext(name, exts):
    """Is this file one the caller will accept?

    `exts is None` accepts every file. MicroPython's `str.endswith`
    takes no tuple, which is why this is a loop rather than one call.
    """
    if exts is None:
        return True
    dot = name.rfind(".")
    tail = name[dot:].lower() if dot >= 0 else ""
    for e in exts:
        if tail == e.lower():
            return True
    return False


def pick(on_ok, title="Open a file", ok="Open", exts=None, dirs=False,
         start=None, floor=None, root_ok=True):
    """Put up the file picker. -> the group, so a test can find it.

        ui.pick(self.load, title="Open a picture", ok="Open",
                exts=(".png",))
        ui.pick(self.save_into, title="Save where?", ok="Save here",
                exts=(), dirs=True)

    `on_ok(path)` gets ONE argument, an absolute path, and is called
    from `pick_tick()` — never from the touch handler that asked for it,
    which is inside the very tree closing the dialog destroys.

    exts   a tuple of acceptable extensions, `None` for any file, or
           `()` for none at all — which also stops files being listed,
           since a dialog whose answer is a folder has no use for them.
    dirs   True if the folder you are STANDING IN is a valid answer; the
           OK button then applies to it whenever no file is selected.
           That is atlas's "Save here" and world's "send this folder".
    start  where to open; defaults to the working directory.
    floor  how far up `..` goes; defaults to the user's drawer.
    """
    dismiss_pick()
    try:
        here = start or os.getcwd()
    except OSError:
        here = "/"
    st = {"cwd": here.rstrip("/") or "/", "sel": None, "rows": [],
          "bgs": [],
          "on_ok": on_ok, "exts": exts, "dirs": dirs, "root_ok": root_ok,
          "floor": (floor or _pick_home()).rstrip("/") or "/",
          "want": None}
    _pick[3] = st

    g = surfer.group(0, 0)
    g.set_clip(W, H)
    # the scrim SWALLOWS rather than cancels. A picker has a Cancel
    # button of its own, and a mis-aimed tap should not throw away the
    # folder you had navigated to.
    g.on_touch = lambda _p, _x, _y: None

    x0, y0 = (W - PICK_W) // 2, (APP_H - PICK_H) // 2
    p = _bar().palette()
    img = _bar().panel_skin(PICK_W, PICK_H)
    _pick[1] = img
    g.add(surfer.sprite(img, x0, y0))

    g.add(surfer.label(title, x0 + fit(14), y0 + fit(8), p.text, FONT_MID))
    st["path_lb"] = surfer.label("", x0 + fit(14), y0 + fit(32), p.dim,
                                  FONT_SMALL)
    g.add(st["path_lb"])

    st["view"] = surfer.scrollview(x0 + fit(8), y0 + PICK_TITLE_H,
                                   PICK_W - fit(16), PICK_ROWS * PICK_ROW_H)
    g.add(st["view"])

    fy = y0 + PICK_H - fit(50)
    cancel = surfer.button(x0 + fit(14), fy, fit(110), fit(38), "Cancel")
    cancel.callback = lambda _v: _pick_ask(("close", None))
    g.add(cancel)
    # TWO BUTTONS, ONE SHOWING. `ok` may be a single legend or the PAIR
    # (folder, file), and a surfer button's legend is baked when the node
    # is made — `set_label` is the tabs widget's, not the button's. So a
    # legend that changes is a second button, which is atlas's answer to
    # the same wall (there it is a colour that cannot change, and the
    # fix is a second label).
    #
    # It matters here because "send this" is the question the dialog
    # cannot answer: standing in a folder with nothing picked, it sends
    # the FOLDER, and with a file picked it sends the FILE. One legend
    # for two acts is how somebody ends up uploading the wrong thing.
    ok_dir, ok_file = (ok, ok) if isinstance(ok, str) else (ok[0], ok[1])
    st["ok_btn"] = surfer.button(x0 + PICK_W - fit(154), fy, fit(140),
                                 fit(38), ok_file)
    st["ok_btn"].callback = lambda _v: _pick_ask(("ok", None))
    g.add(st["ok_btn"])
    st["ok_dir_btn"] = surfer.button(x0 + PICK_W - fit(154), fy, fit(140),
                                     fit(38), ok_dir)
    st["ok_dir_btn"].callback = lambda _v: _pick_ask(("ok", None))
    g.add(st["ok_dir_btn"])
    st["ok_labels"] = (ok_dir, ok_file)
    st["ok_label"] = ""

    surfer.screen().add(g)
    _pick[0] = g
    _pick[2] = None
    _pick_fill()
    return g


def _pick_ask(what):
    """A tap ASKS; pick_tick acts. Every row and both buttons live
    inside the group that closing this destroys, and they run from
    inside surfer's touch dispatch."""
    _pick[2] = what


def _pick_listing(st):
    """`..` if we are above the floor, then folders, then files.

    Both halves alphabetical and folders first, because where you are
    GOING is a different question from what you are opening and a
    directory buried among fifty .py files is a door you have to hunt
    for. Asked directly rather than by re-sorting, since MicroPython's
    `sorted` is not stable.
    """
    cwd = st["cwd"]
    ds, fs_ = [], []
    try:
        for e in listdir(cwd):
            if hidden_name(e):
                continue              # not a file anybody meant to pick
            if _pick_isdir("%s/%s" % (cwd.rstrip("/"), e)):
                ds.append(e)
            else:
                fs_.append(e)
    except OSError:
        pass
    ds.sort()
    fs_.sort()
    if st["exts"] == ():
        fs_ = []                      # folders-only: files are not an answer
    # EQUALITY IS THE RIGHT TEST HERE, which is worth a line because
    # "how far up `..` goes" reads like it wants containment. It does
    # not: going up is one `rsplit`, so a walk from `~/drawer/app` under
    # a floor of `~/drawer` lands EXACTLY on the floor and stops. It can
    # never step over it. Containment would only change the case where
    # the cwd is outside the floor altogether — and there it would offer
    # no `..` at all, stranding somebody who had `cd`'d to /tmp, which
    # is the same complaint this whole area exists to answer.
    lead = [".."] if cwd != st["floor"] and cwd != "/" else []
    return lead, ds, fs_


def _pick_fill():
    st = _pick[3]
    if st is None:
        return
    for r in st["rows"]:
        r.destroy()
    st["rows"] = []
    st["bgs"] = []
    st["sel"] = None

    home = _pick_home()
    shown = st["cwd"]
    if shown.startswith(home) and home != "/":
        shown = "~" + shown[len(home):]
    st["path_lb"].set_text(shown[-52:])

    folder_img, page_img = _pick_icons()
    p = _bar().palette()
    lead, ds, files = _pick_listing(st)
    i = 0
    for name in lead + ds + files:
        is_dir = name == ".." or name in ds
        live = is_dir or _pick_ok_ext(name, st["exts"])
        row = surfer.group(0, i * PICK_ROW_H)
        # THE ROW IS A GROUP AND THE HANDLER IS ON IT. A handler on the
        # background rect leaves the name itself dead and only the gap
        # around it live — the settings font-list bug, which is the
        # easiest mistake in this repo to make twice.
        row.set_clip(PICK_W - fit(20), PICK_ROW_H - 2)
        # zebra, because nine identical plates read as a wall and the eye
        # has nothing to track along. The shade is derived from the bar's
        # own face so it follows the colour pref like everything else.
        bg = surfer.rect(0, 0, PICK_W - fit(20), PICK_ROW_H - 3,
                         p.face if i % 2 else p.bar)
        row.add(bg)
        img = folder_img if is_dir else page_img
        tx = fit(8)
        if img is not None:
            row.add(surfer.sprite(img, fit(6),
                                  (PICK_ROW_H - PICK_ICON) // 2))
            tx = PICK_ICON + fit(14)
        row.add(surfer.label(name if img is not None or not is_dir
                             else "[%s]" % name,
                             tx, (PICK_ROW_H - 22) // 2,
                             p.text if live else p.dim, FONT_MID))
        if live:
            row.on_touch = _pick_row_touch(name, is_dir, bg, i)
        st["view"].add(row)
        st["rows"].append(row)
        # kept because a surfer node cannot be walked from Python: there
        # is no row.child(0) to recolour when the selection moves
        st["bgs"].append(bg)
        i += 1
    # A REFILL SCROLLS BACK TO THE TOP. Scrolled down in a long folder
    # and then into a short one, the offset survived: every row was
    # above the window, so the panel looked EMPTY and the only clue was
    # a scrollview that would not go down. Three of the four pickers
    # learned this independently; the fourth never did.
    st["view"].scroll_to(0, 0)
    _pick_sync_ok()


def _pick_sync_ok():
    """The OK button is dead when there is nothing it would do.

    surfer's button has no disabled state and a label's colour is baked
    when the node is made, so this hides it rather than grey-ing it —
    atlas's Save and Edit buttons are two labels for this reason, and a
    picker only needs the one bit.
    """
    st = _pick[3]
    if st is None:
        return
    picked = st["sel"] is not None
    # THE FOLDER YOU ARE STANDING IN IS NOT ALWAYS AN ANSWER. `root_ok`
    # is False for a caller that must not be handed the whole drawer —
    # World, where "send this folder" at home means uploading every app
    # and song on the machine. atlas keeps the default: it is choosing
    # somewhere to SAVE, and home is a perfectly good place to save.
    # A ROOT IS THE DRAWER **OR** THE HOST'S `/`, and it was only the
    # first. That was the same answer for every caller that opened AT
    # its floor, and World does not any more: its floor is the drawer
    # while it opens wherever you are standing, so `..` can now reach
    # `/` — and "send this folder" there means tarring the whole
    # machine.
    #
    # What this must NOT do is refuse everything outside the drawer. A
    # first cut said "strictly inside the floor" and took out
    # `make test-world`, which works in a scratch directory on purpose;
    # somebody who has deliberately `cd`'d somewhere is standing in a
    # folder they chose, and that is a fine thing to send. Only the two
    # directories that mean "everything" are refused.
    floor = (st["floor"] or "/").rstrip("/") or "/"
    here = st["cwd"].rstrip("/") or "/"
    at_root = here == floor or here == "/"
    dir_ok = st["dirs"] and not (at_root and not st["root_ok"])
    live = picked or dir_ok
    st["ok_btn"].node.hidden = not (live and picked)
    st["ok_dir_btn"].node.hidden = not (live and not picked)
    # REMEMBERED, because `hidden` is write-only on a node — rally's
    # rule. Nothing can read back what the dialog is showing, so it says.
    st["ok_live"] = live
    st["ok_label"] = ("" if not live
                      else st["ok_labels"][1 if picked else 0])


def _pick_row_touch(name, is_dir, bg, idx):
    def hit(phase, x, y):
        st = _pick[3]
        if st is None:
            return
        if phase == surfer.TOUCH_DOWN:
            st["down"] = (x, y)
            return
        if phase != surfer.TOUCH_UP:
            return
        # A TAP IS SIX PIXELS, and it must be fewer than surfer's eight:
        # the scrollview steals a gesture after STEAL_PX and hands the
        # row a synthetic UP, so a looser bound opens whatever you were
        # only scrolling past.
        d = st.get("down")
        if d is not None and (x - d[0]) ** 2 + (y - d[1]) ** 2 >= 36:
            return
        if is_dir:
            _pick_ask(("go", name))
        else:
            _pick_ask(("sel", (name, idx)))
    return hit


def pick_open():
    """Is the picker up? For the tests, and for an app that wants to
    stop feeding keys to something behind a modal."""
    return _pick[0] is not None


def pick_path():
    """Where the picker is looking. For the tests."""
    st = _pick[3]
    return None if st is None else st["cwd"]


def pick_ok_live():
    """Is the OK button showing? `hidden` is write-only on a node, so
    this is remembered rather than read back — the answer rally's badges
    and taskbar.layout() give to the same problem."""
    st = _pick[3]
    return bool(st and st.get("ok_live"))


def pick_ok_label():
    """WHICH legend the OK button is showing, or "" when it is hidden.

    Reported rather than read back for `pick_ok_live`'s reason — a
    surfer node is write-only from Python — and it matters more here
    than usual: the two legends are two different ACTS, so a test that
    only asked "is the button live" would pass on a dialog offering to
    send the wrong thing."""
    st = _pick[3]
    return (st or {}).get("ok_label", "")


def pick_sel():
    """The file selected, or None. For the tests."""
    st = _pick[3]
    return None if st is None else st["sel"]


def pick_layout():
    """Where the picker DREW itself: (x, y, w, h, view_x, view_y, row_h).

    surfer nodes cannot be walked from Python, so a test that recomputed
    this arithmetic would only ever agree with itself — taskbar.layout()
    exists for the same reason. It is what lets a test put a finger on
    row 3 rather than on a number it made up.
    """
    if _pick[0] is None:
        return None
    x0, y0 = (W - PICK_W) // 2, (APP_H - PICK_H) // 2
    return (x0, y0, PICK_W, PICK_H,
            x0 + fit(8), y0 + PICK_TITLE_H, PICK_ROW_H)


def pick_rows():
    """What the picker DREW, as (name, is_dir, live). surfer nodes
    cannot be walked from Python, so it reports — taskbar.layout()'s
    answer to the same problem."""
    st = _pick[3]
    if st is None:
        return []
    lead, ds, files = _pick_listing(st)
    out = []
    for n in lead + ds:
        out.append((n, True, True))
    for n in files:
        out.append((n, False, _pick_ok_ext(n, st["exts"])))
    return out


def dismiss_pick():
    """Take it down. Safe when there is nothing up."""
    if _pick[0] is not None:
        _pick[0].destroy()
        _pick[0] = None
    # nodes first, then the image they were drawn from — a surfer Image
    # is not freed when Python drops it. The two ICONS are deliberately
    # NOT freed: they are shared by every picker the session opens, and
    # decoding them per dialog would be the same leak the other way up.
    if _pick[1] is not None:
        _pick[1].destroy()
        _pick[1] = None
    _pick[2] = None
    _pick[3] = None


def pick_tick():
    """Do what a tap asked for, one frame later."""
    want = _pick[2]
    if want is None:
        return
    _pick[2] = None
    st = _pick[3]
    if st is None:
        return
    what, arg = want
    if what == "go":
        if arg == "..":
            st["cwd"] = st["cwd"].rsplit("/", 1)[0] or "/"
        else:
            st["cwd"] = "%s/%s" % (st["cwd"].rstrip("/"), arg)
        _pick_fill()
    elif what == "sel":
        # TAPPING THE PICKED FILE AGAIN UNPICKS IT. Without this there is
        # no way back to "send this folder" once you have touched a file
        # — you would have to leave the folder and come back — which was
        # reported exactly that way.
        st["sel"] = None if st["sel"] == arg[0] else arg[0]
        if st["sel"] is None:
            arg = (None, -1)
        p = _bar().palette()
        for i, bg in enumerate(st["bgs"]):
            bg.set_color(PICK_SEL if i == arg[1]
                         else (p.face if i % 2 else p.bar))
        _pick_sync_ok()
    elif what == "close":
        dismiss_pick()
    elif what == "ok":
        # the FOLDER you are standing in is the answer when nothing is
        # selected and the caller said a folder would do
        name = st["sel"]
        cb = st["on_ok"]
        path = ("%s/%s" % (st["cwd"].rstrip("/"), name)) if name \
            else st["cwd"]
        if name is None and not st["dirs"]:
            return
        dismiss_pick()
        if cb is not None:
            cb(path)


def launcher_tick():
    """Do what a tapped row asked for, and keep the bar in step.

    The row cannot act for itself: it is inside the group that closing
    the launcher destroys, and it is called from inside surfer's touch
    dispatch. Acting there frees the tree the dispatch is still walking. The list can also be dragged
    directly (and wheeled, now that the hal has one), so the bar polls
    rather than owns — the same arrangement the console and the editor
    use, and the reason a bar here reports instead of driving."""
    want = _pending[0]
    if want is not None:
        _pending[0] = None
        if isinstance(want, tuple):
            # a FOLDER row: toggle its cascade, the launcher stays up
            _toggle_sub(want[1])
            return
        close_launcher()
        if isinstance(want, str):
            start(want)
        else:
            want.present()
        return
    if _stale[0]:
        if _popup[0] is None:
            _stale[0] = False
        elif _hl[0] is None:
            # the rescan found the drawer changed under the open list:
            # draw it again from the new scan, same cascade open. Not
            # while a row is lit -- a finger is on it.
            title = _sub[3]
            close_launcher()
            open_launcher(revalidate=False)
            if title and _popup[0] is not None:
                _toggle_sub(title)
            return
    # Both panels poll their own scrollview, for the reason the scrollbar
    # rules give: the list can also be moved by a finger on the text, so
    # the bar has to follow it rather than only drive it.
    for sync in (_bar_sync, _sub_sync):
        st = sync[0]
        if st is None or st[0] is None:
            continue
        bar, sv, content, view = st
        off = sv.scroll_offset()[1]
        if off != sync[1]:
            sync[1] = off
            bar.value = off


def _clear_hl():
    """Put out whatever row is lit. Guarded because the panel can be
    destroyed while a finger is still down on it — surfer blanks a
    destroyed node's wrapper, so touching one is an AttributeError now
    rather than a write into somebody else's pool slot."""
    if _hl[0] is not None:
        try:
            _hl[0].hidden = True
        except AttributeError:
            pass
        _hl[0] = None


def close_launcher():
    _clear_hl()
    _close_sub()
    was = _popup[0] is not None
    if _popup[0] is not None:
        _popup[0].destroy()
        _popup[0] = None
        _bar_sync[0] = None
    if _scrim[0] is not None:
        _scrim[0].destroy()
        _scrim[0] = None
    if _panel_img[0] is not None:
        # nodes first, then the image they were drawn from
        _panel_img[0].destroy()
        _panel_img[0] = None
    if was:
        _bar().set_apps_down(False)


def _tappable(node, target, hl=None):
    """target is a UIScreen (switch to it) or a module name (start it).

    Press lights the row, lift on it starts the app, and dragging puts the
    light out and scrolls instead — which is the only shape that works
    here, because the list is taller than the screen and has to do both.
    surfer's scrollview steals the gesture after 8px along the scroll axis
    and hands the row a synthetic UP when it does, so the distance check
    below is what keeps a scroll from launching whatever it began on."""
    down = [0, 0]

    def light(on):
        if hl is not None:
            hl.hidden = not on
            if on:
                _hl[0] = hl
            elif _hl[0] is hl:
                _hl[0] = None

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
            _clear_hl()
            light(True)
            return
        dx, dy = x - down[0], y - down[1]
        moved = dx * dx + dy * dy >= TAP_SLOP2
        if phase == surfer.TOUCH_UP:
            light(False)
            if not moved:
                # ASK, do not act. This runs inside surfer's dispatch,
                # from a node inside the very group close_launcher()
                # destroys — the task bar's rule, and the one this app
                # was breaking. launcher_tick() does it a frame later,
                # when nothing is walking the tree.
                _pending[0] = target
        elif moved:
            light(False)            # became a scroll: stop pretending
    node.on_touch = touch
