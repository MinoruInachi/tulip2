"""UIScreen — Tulip 5's app model: several apps alive at once, one on screen.

Ported from tulipcc's ui.py, with LVGL replaced by surfer nodes. An app is
a UIScreen: a group to put widgets in, a name, and four optional hooks.

    scr = ui.UIScreen("myapp", frame=step, quit=cleanup)
    scr.add(surfer.label("hello", 10, 10))
    scr.present()

THE ONE RULE that differs from how tulip5 apps used to be written: the
HOST owns the frame loop. An app must build its UI and return — it may
not sit in `while surfer.tick()`, because a loop that never returns is a
loop no other app can run beside. Per-frame work goes in `frame`, which
is called only while the app is on screen.

    activate(scr)    became the visible app
    deactivate(scr)  another app took over; still running, no frames
    quit(scr)        going away for good — release audio, files, sprites
    frame(scr)       once per frame while active; return False to quit

Backgrounded apps are FULLY SUSPENDED: hidden, and frame() stops being
called, so a game's loop sleeps with no code of its own. Anything running
in C carries on — AMY keeps sequencing, so a drum machine still plays
while you read the REPL; only its on-screen playhead pauses.

The chrome: switch and quit at the top right, and an "apps" button at the
bottom right that lists everything running so you can jump straight to
one. It lives above every app's group and is re-fronted on each present().
"""
import sys

import prefs
import surfer

W, H = 1024, 600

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


def release_frame_rate():
    """Give the host its pacing back. The mirror of an app's frame_rate()."""
    surfer.frame_rate(HOST_FPS)

# name -> UIScreen for lookup, plus an explicit start-ordered list.
# MicroPython dicts are NOT insertion-ordered (CPython's are, since 3.7),
# so relying on dict order made "switch" cycle by hash — deterministic,
# but not the order the apps started in.
running = {}
_order = []
_current = [None]


def apps():
    """Every running app, in the order it started. The REPL is first."""
    return list(_order)

# chrome
_bar = [None]           # the group holding the task-bar buttons
_quit_btn = [None]
_popup = [None]         # the launcher, when open
_bar_sync = [None]      # (bar, scrollview, content_h, view_h) while open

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
FONT_SMALL = prefs.get("font_small")
FONT_MID = prefs.get("font_mid")
FONT_BIG = prefs.get("font_big")
FONT_MONO = prefs.get("font_mono")   # the console: a textgrid needs mono

# Button and dropdown labels are drawn inside surfer, which has its own
# default — so the house has to SAY so, or every piece of chrome in the
# system quietly disagrees with the text beside it. Widgets built after
# this call follow (a button bakes its label node when it is made), and
# nothing here is built before it.
surfer.widget_font(FONT_SMALL)

# ---- what can be run ----
#
# Scanned off sys.path, so a .py dropped next to tulip.py shows up with no
# edit here. The catch: MicroPython cannot enumerate FROZEN modules, and on
# device (and web) every shipped app is frozen — invisible to a directory
# scan. So those are named, and only used where the scan can't see them.
# Two lists because the two builds freeze different sets — keep each in
# step with its manifest.
FROZEN_MODULES = ("amy", "amybench", "bench", "fontshow", "forest",   # device
                  "gamma9001", "padtest", "parallax", "pulse", "space",
                  "prefs", "rally", "settings", "solitaire", "synth",
                  "tb303", "voices", "widgets")   # everything importable;
                              # FROZEN_APPS is the subset that is an app
# web (bindings/tulip5/web/manifest.py) is smaller: no c_amy is built for
# the browser, so every app that makes a sound is left out rather than
# listed here and then failing to import. `synth` is the exception and
# ships anyway: with no AMY it allocates and drops every send, which is
# exactly what makes it importable and useful (synth.report()) here.
WEB_MODULES = ("fontshow", "forest", "padtest", "prefs", "pulse",
               "rally", "settings", "solitaire", "space", "synth",
               "widgets")

# on the path but not things to type at a prompt: the environment itself,
# its tests, and the generated data/asset tables that apps import
_NOT_MODULES = ("tulip", "repl", "main", "boot", "setup", "test_surfer",
                "fs", "pysh", "vt", "edit", "tulip_pye", "ui",
                "prefs")   # plumbing
_DATA_TAILS = ("_assets", "_sounds", "_patches", "_font")


def modules():
    """Sorted names the user can `import` from here."""
    import os
    names = {}
    if sys.platform == "webassembly":
        for n in WEB_MODULES:
            names[n] = True
    elif sys.platform not in ("linux", "darwin"):
        # device: the apps are frozen, so a scan would show nothing
        for n in FROZEN_MODULES:
            names[n] = True
    for p in sys.path:
        if not p or p == ".frozen":
            continue
        try:
            entries = os.listdir(p)
        except OSError:
            continue                    # not a directory we can read
        for e in entries:
            if e.endswith(".py"):
                n = e[:-3]
            else:
                try:
                    os.stat(p + "/" + e + "/__init__.py")   # a package
                    n = e
                except OSError:
                    continue
            if n.startswith("_") or n in _NOT_MODULES:
                continue
            data = False
            for tail in _DATA_TAILS:     # MP's endswith takes no tuple
                if n.endswith(tail):
                    data = True
            if not data:
                names[n] = True
    return sorted(names.keys())



# Apps the build ships frozen. On device and web a module has no readable
# source, so the launcher cannot look for the marker below and takes this
# list as read — keep it in step with the manifests.
FROZEN_APPS = ("fontshow", "forest", "gamma9001", "padtest", "parallax",
               "pulse", "rally", "settings", "solitaire", "space", "tb303",
               "voices", "widgets")

_is_app_cache = {}


def is_app(name):
    """Does this module follow the UIScreen protocol?

    Decided by reading the source for `ui.UIScreen(` rather than by
    importing it — importing to find out would RUN it, which for a
    half-finished scratch file in the user's directory is exactly the
    thing they did not ask for. A library (amy), a benchmark that just
    prints (bench, amybench) and a scratch file (dog.py) all fail it.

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
            f = open(p + "/" + name + ".py")
        except OSError:
            continue
        try:
            found = "ui.UIScreen(" in f.read()
        except (OSError, MemoryError):
            found = False
        finally:
            f.close()
        break
    _is_app_cache[name] = found
    return found


def available():
    """Apps that exist, follow the protocol, and are not running."""
    return [n for n in modules() if n not in running and is_app(n)]


def start(name):
    """Launch an app by module name, or focus it if already running.

    A module only executes on FIRST import, so an app that has quit has
    to be dropped from sys.modules before it will run again."""
    scr = running.get(name)
    if scr is not None:
        return scr.present()
    sys.modules.pop(name, None)
    __import__(name)
    return _current[0]


def current():
    """The app on screen, or None before anything is presented."""
    return _current[0]


def tick():
    """One frame for the active app. The host calls this; an app that
    returns False from frame() is asking to quit."""
    launcher_tick()
    scr = _current[0]
    if scr is not None and scr.active and scr.frame_cb is not None:
        if scr.frame_cb(scr) is False:
            scr.quit()


def run_standalone():
    """`micropython myapp.py` — be the host ourselves. Under tulip this is
    never called; tulip's own loop drives tick()."""
    while surfer.tick():
        tick()
        if not _order:
            return


class UIScreen:
    def __init__(self, name, activate=None, deactivate=None, quit=None,
                 frame=None, game=False):
        # a second instance of the same app gets its own slot rather than
        # silently replacing the first
        if name in running:
            n = 2
            while "%s %d" % (name, n) in running:
                n += 1
            name = "%s %d" % (name, n)
        self.name = name
        self.group = surfer.group(0, 0)
        self.group.hidden = True
        surfer.screen().add(self.group)
        self.activate_cb = activate
        self.deactivate_cb = deactivate
        self.quit_cb = quit
        self.frame_cb = frame
        self.game = game
        self.active = False
        self.running = True
        running[name] = self
        _order.append(self)

    # ---------------------------------------------------------------- ui
    def add(self, node, x=None, y=None):
        if x is not None:
            node.x_pos = x
        if y is not None:
            node.y_pos = y
        self.group.add(node)
        return node

    # ------------------------------------------------------------ switch
    def present(self):
        """Make this the app on screen."""
        was = _current[0]
        if was is self:
            return self
        if was is not None:
            was.deactivate()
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
            self.activate_cb(self)
        return self

    def deactivate(self):
        """Off screen, still alive. No frames from here until present()."""
        if not self.active:
            return
        self.active = False
        self.group.hidden = True
        if self.deactivate_cb is not None:
            self.deactivate_cb(self)

    def quit(self):
        """Gone for good: hooks run, nodes freed, slot released."""
        if not self.running:
            return
        self.deactivate()
        if self.quit_cb is not None:
            self.quit_cb(self)
        self.running = False
        running.pop(self.name, None)
        if self in _order:
            _order.remove(self)
        self.group.destroy()
        if _current[0] is self:
            _current[0] = None
            if _order:
                _order[0].present()   # the oldest survivor: the REPL
        _build_bar()

    def switch(self):
        """The next app in start order, wrapping."""
        if len(_order) < 2:
            return
        i = _order.index(self) if self in _order else -1
        _order[(i + 1) % len(_order)].present()


# ------------------------------------------------------------------ chrome
def _front_bar():
    if _bar[0] is not None:
        _bar[0].detach()
        surfer.screen().add(_bar[0])
    if _popup[0] is not None:
        _popup[0].detach()
        surfer.screen().add(_popup[0])


def _build_bar():
    """Made once, then kept in step: quit only means something when the
    app on screen is not the first one (the REPL has nothing to quit to)."""
    if _bar[0] is None:
        g = surfer.group(0, 0)
        surfer.screen().add(g)
        _bar[0] = g
        sw = surfer.button(W - 150, 4, 68, 26, "switch")
        sw.callback = lambda _v: _current[0] and _current[0].switch()
        g.add(sw)
        qb = surfer.button(W - 78, 4, 68, 26, "quit")
        qb.callback = lambda _v: _quit_current()
        g.add(qb)
        _quit_btn[0] = qb
        ab = surfer.button(W - 86, H - 34, 76, 28, "apps")
        ab.callback = lambda _v: toggle_launcher()
        g.add(ab)
    first = _order[0] if _order else None
    _quit_btn[0].hidden = _current[0] is None or _current[0] is first


def _quit_current():
    scr = _current[0]
    first = _order[0] if _order else None
    if scr is not None and scr is not first:
        scr.quit()


# ---------------------------------------------------------------- launcher
PANEL_W = 260
PANEL_H = 330
ROW_H = 26
HEAD_H = 22


def toggle_launcher():
    """The bottom-right popup: what is running, and what you can start.

    Both lists live in one scrollview with a scrollbar, because the
    available list is however many apps the build ships (eleven today,
    more once a user drops .py files in their tulip directory)."""
    if _popup[0] is not None:
        close_launcher()
        return

    rows = []                       # (label, screen or module name, is_head)
    listed = apps()
    if listed:
        rows.append(("running", None, True))
        for scr in listed:
            rows.append((scr.name, scr, False))
    avail = available()
    if avail:
        rows.append(("available", None, True))
        for name in avail:
            rows.append((name, name, False))

    content = sum(HEAD_H if head else ROW_H for _, _, head in rows)
    h = min(PANEL_H, content + 16)
    x0, y0 = W - PANEL_W - 10, H - 44 - h

    g = surfer.group(0, 0)
    g.add(surfer.rect(x0, y0, PANEL_W, h, C_PANEL))
    sv = surfer.scrollview(x0 + 6, y0 + 8, PANEL_W - 26, h - 16)
    g.add(sv)
    bar = surfer.scrollbar(x0 + PANEL_W - 16, y0 + 8, h - 16)
    g.add(bar)
    bar.callback = lambda pos: sv.scroll_to(0, int(pos))
    bar.set_range(content, h - 16, 0)

    y = 0
    for text, target, head in rows:
        if head:
            sv.add(surfer.label(text, 6, y + 4, C_TITLE, FONT_SMALL))
            y += HEAD_H
            continue
        r = surfer.rect(2, y + 1, PANEL_W - 34, ROW_H - 4, C_ROW)
        sv.add(r)
        lb = surfer.label(text[:26], 10, y + 4, C_TEXT, FONT_SMALL)
        sv.add(lb)
        # the label is a SIBLING over the rect, so a tap can land on
        # either one — both need the handler
        for node in (r, lb):
            _tappable(node, target)
        y += ROW_H

    surfer.screen().add(g)
    _popup[0] = g
    _bar_sync[0] = (bar, sv, content, h - 16)
    _front_bar()


def launcher_tick():
    """Keep the popup's scrollbar in step with a flick of the list."""
    if _popup[0] is None or _bar_sync[0] is None:
        return
    bar, sv, content, view = _bar_sync[0]
    bar.set_range(content, view, sv.scroll_offset()[1])


def close_launcher():
    if _popup[0] is not None:
        _popup[0].destroy()
        _popup[0] = None
        _bar_sync[0] = None


def _tappable(node, target):
    """target is a UIScreen (switch to it) or a module name (start it)."""
    down = [0, 0]

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
        elif phase == surfer.TOUCH_UP:
            dx, dy = x - down[0], y - down[1]
            if dx * dx + dy * dy < 36:      # a tap, not a flick of the list
                close_launcher()
                if isinstance(target, str):
                    start(target)
                else:
                    target.present()
    node.on_touch = touch
