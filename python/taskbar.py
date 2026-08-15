"""taskbar — the strip along the bottom that is ALWAYS there.

    [Apps][ REPL ][ gamma9001 x][ tb303 x]...          [wifi 14:32]

This replaces the floating `switch` / `quit` / `apps` chrome, which sat
ON TOP of whatever app was running. That is the thing that hurt: a
button overlapping an animating app is a rectangle the app damages every
frame and the chrome has to be repaired over the top of
(`surf_damage_above` — the same cost the scrollbar notes in CLAUDE.md
warn about, for the same reason). A RESERVED strip has nothing above it
and nothing below it, so it composes once and then costs nothing until
something in it actually changes.

The trade is the one Windows 95 made: the screen is `ui.APP_H` tall now,
not `ui.H`. An app that draws to H puts its bottom rows behind the bar.

Layout, left to right:

- **Apps** opens the launcher popup (`ui.toggle_launcher`) — what is
  running and what can be started, the same list as before.
- **REPL** is always slot 0 and is always there. It is app #0, the one
  that means "nothing is running", so it has no close box.
- up to `SLOTS` more buttons, one per running app, in start order. Tap
  the button to switch to it; tap the red x to quit it. Overflow past
  `SLOTS` is reachable from the Apps popup — the bar just runs out of
  room, as it does on the machine this is copied from.
- a control area on the right: the wifi state and the clock, in one
  sunken tray that is itself the button — it opens settings.

Style is Win95: a 2px bevel, light on the top/left and dark on the
bottom/right for a RAISED button, reversed for a SUNKEN one. The app
currently on screen is the sunken one, which is how the bar shows you
where you are without needing a second colour.

Every colour comes from ONE number, `prefs.taskbar_bg` (default light
grey). The button face is a darker shade of it and the two bevel
colours are a lighter and a darker shade again, so a user who picks a
dark bar gets a coherent dark bar rather than grey buttons on it. The
label colour flips with the bar's luminance for the same reason.
"""
import math
import time

import prefs
import surfer
import appicon
import ui

# The bar's own face, which has to grow with it: ui12 in a 108px strip is
# a caption on a billboard. The clock keeps FONT_MID at 1x because it is
# the one thing here you read from across the room, and goes BIG with the
# rest.
FACE = ui.FONT_MID if ui.BAR_SCALE > 1 else ui.FONT_SMALL
CLOCK_FACE = ui.FONT_BIG if ui.BAR_SCALE > 1 else ui.FONT_MID

# EVERY DRAWN NUMBER BELOW IS IN 1x UNITS AND MULTIPLIED BY THIS, so the
# mm reasoning in each comment stays readable at the size it was worked
# out for. 1 on the 7", 2 on the 8.8" — where the same pixel count buys
# fewer millimetres and the bar is transient enough to afford the room.
# Scaling the numbers rather than the finished strip is what keeps the
# hit boxes honest: a 1.5x bar has 1.5x targets, not a 1x bar stretched.
#
# _px() and not `n * _S`, because the scale is FRACTIONAL — 1.5 buys the
# room a finger needs without spending a fifth of a 480-row screen on
# chrome — and every one of these numbers ends up in a surfer call that
# wants an int. Rounding once, here, also means two things sized from
# the same constant cannot end up a pixel apart.
_S = ui.BAR_SCALE


def _px(n):
    return int(n * _S + 0.5)


# 6, not 7. The quit target grew from 18px to 40 (see CLOSE_HIT) and it
# comes out of the label's room, which at 7 slots x 104 left 48px and
# truncated `gamma9001` to `gamma.`. A name you cannot read is a button
# you cannot pick, so the bar trades its seventh slot for wider ones:
# 6 x 120 leaves 66px, which is `gamma90.` and `solitaire` whole.
# Overflow was always the launcher's job, and the launcher is now the
# better way in anyway.
SLOTS = 6                  # app buttons per PAGE; >> reaches the rest
# ...and the machine's own ceiling. Two pages of slots is what the bar
# can show without the buttons becoming unreadable, so twelve is what an
# app can be. ui.py refuses the thirteenth and says so; see ui.MAX_APPS.
_page = [0]                # which page of slots is on screen
_followed = [None]         # the app the page was last moved for
PAGE_W = _px(52)                # the >> button: 7.8 mm on the panel

# Drawn heights. The HIT boxes are the full height of the bar (see
# _button): a button that draws 40 tall in a 54 bar is still 8.1 mm to a
# finger, and the 14px it does not draw into is margin nobody has to aim
# around.
BTN_H = _px(40)
# One line of the chrome face, for the optional second line on a slot
# (UIScreen.subtitle). 40 tall takes two 14s with 12 left over, which is
# why the subtitle is affordable at all — it needs no more bar.
LINE_H = _px(14)
PAD = _px(4)                  # gap between buttons, and bar edge to button
# The most a slot gets; build() shrinks it to fit. It was 120, which is
# what six of them plus the tray leave — and 120 minus the icon, the
# close box and two margins is 31px of label, or `trac.` where the whole
# name used to fit. So the width is now taken from HOW MANY APPS THERE
# ARE rather than from how many the bar could hold: three apps get 156
# each and their names whole, six still get ~122 and lean on the icon,
# which is the case an icon is FOR. Windows 95 resized its task buttons
# for exactly this reason.
SLOT_W = _px(156)
CLOSE_W = _px(18)              # the red x AS DRAWN (was a 12px glyph:
                           # 1.8 mm of visible mark to aim at)
# ...and what it answers to. 18x18 was 2.7 x 2.7 mm, about a seventh of a
# fingertip, and quitting the wrong app is the most expensive mis-tap on
# the bar. The hit box is the full height of the strip and reaches to the
# button's right edge, with a little slack on the left.
#
# It does NOT reach into the next button. The x is a child of its own
# button, so a hit finds it before the switch underneath — extend it past
# the edge and tapping the left of app N+1 would quit app N, which is
# exactly the mistake this is meant to stop making.
CLOSE_HIT = _px(40)
ICON = _px(22)                # the wifi glyph
# The tray is MEASURED, not guessed: the glyph, the clock label at
# whatever face the house is on, and one bezel either side. It was a flat
# 132 chosen when there were two icons in it, and a fixed number here is
# a number that goes wrong the moment the clock's font changes — which is
# a PREFERENCE. ctrl_w() below asks the label how wide it is.
ICON_PAD = _px(8)
_ctrl_w = [0]

# The two square buttons at the left: Apps (the tulip mark) and REPL (a
# terminal). SQ is what is DRAWN; the hittable group around it is the
# full height of the bar and SQ + 2*SQ_PAD wide, because a finger is not
# a mouse pointer and the two things you reach for most should not need
# aiming. That extra margin is why the bar is 40 rather than the 34 it
# was when everything on it was a text button.
SQ = _px(40)                  # drawn (was 32: 4.8 mm, too small to aim at)
SQ_PAD = _px(8)                # dead space around it, still tappable -> 56 wide
# NOT scaled: this is the BAKED art's own size (it matches ICON in
# tools/gen_taskbar_icons.py), and a constant that describes a file on
# disk cannot be multiplied to make the file bigger. Scaling it would
# only have moved the centring — `d = (SQ - SQ_ICON) // 2` — and drawn a
# 24px logo 12px up and left of where it belongs. The SPRITE is scaled
# instead, which is what surfer's Q16 sprite scale is for; a logo baked
# at 24 and shown at 48 is soft, and re-running the generator at 2x is
# the fix if this bar survives the experiment.
SQ_ICON = 24
EDGE = 1                   # left edge of the first button's hit group

# ---- autohide (ui.BAR_HIDE_MS, the 8.8" only) ------------------------
#
# The strip slides DOWN off the bottom and comes back on a two-finger
# swipe up from the bottom edge. Four decisions, three of them forced:
#
# - TWO FINGERS, because one belongs to the app. The bar is overlaid on
#   this panel, so the bottom band is the app's own screen and a
#   one-finger swipe there is a scroll, a drag, or pixie painting. Two
#   is rare enough to be unambiguous and is the gesture every phone has
#   trained people to make at that edge anyway.
# - POLLED FROM `surfer.touches()`, NOT a handler. A handler would have
#   to live on a node, and a node over the bottom of the screen is
#   exactly the floating chrome the bar exists to not be. touches() is
#   a poll — reading it consumes nothing — so the app underneath still
#   gets every contact it would have got. The cost of that is the one
#   thing this cannot fix: the app SEES the swipe too. Two fingers
#   makes that mostly harmless; pixie's pinch is the case where it is
#   not, and the honest answer there is that this is an experiment.
# - THE HANDLER TAKES THE CONTACT LIST rather than calling touches()
#   itself, pixie's rule and for pixie's reason: `surfer.touches()`
#   asks the HAL what is on the glass, so a test that pushes synthetic
#   fingers through the dispatch would find it still reporting the
#   mouse. `bar_gesture()` is a pure function of what it is handed.
# - IT NEVER HIDES WHILE THE LAUNCHER IS OPEN, and any tap on the bar
#   re-arms the timer. A menu that walks away mid-decision is worse
#   than one that overstays.
_SLIDE_MS = 180            # the slide itself; long enough to read as
                           # motion, short enough not to be in the way
# BOTH OF THESE WERE TOO MEAN AND IT WAS REPORTED AS "takes a few
# tries". 40/60 at 1x meant a swipe had to begin inside the bottom 80 px
# and travel 120 — a QUARTER of this screen's height — with both fingers
# doing both. The travel is the part a hand gets wrong: you flick, you
# do not stroke.
_SWIPE_BAND = _px(90)      # how near the bottom a finger must START
_SWIPE_MIN = _px(45)       # ...and how far up ONE of them must travel
_slide = [0.0]             # 0.0 fully shown .. 1.0 fully hidden
_want = [0.0]              # where it is heading
_hide_at = [0]             # ticks_ms deadline, 0 = disarmed
_last_ms = [0]
_anchor = {}               # contact id -> the LOWEST y it has been at
_armed = [False]           # two fingers were down in the band together
_fired = [False]           # one show per gesture, not one per frame

# Win95's own face colour, which is where "default light grey" comes from.
DEFAULT_BG = (192, 192, 192)
C_CLOSE = surfer.rgb(196, 32, 32)

_bar = [None]              # the group holding the whole strip
_clock = [None]            # [label node, "HH:MM" last drawn, next poll ticks]
# What the last build() laid down, in order: one entry per button, as
# (name, x, y, w, h, sunken, closeable). surfer's nodes cannot be walked
# from Python — there is no children() — so a bar that can be tested has
# to say what it drew. make test-taskbar reads exactly this.
_layout = []
_top = [0]                 # the bar's y, so _layout can report absolute
_plate = [None, None]      # the bar's own rect + its highlight, for recolour
_pal = [None]              # the derived palette, rebuilt when the pref moves
_icons = [None]            # (x, wifi atlas) images, drawn once
_wifi = [None, None]       # [the sprite node, the state it is showing]
_app_icons = [None]        # (tulip, terminal) images, decoded once
# the Apps button, which is pressed and released on its own as the
# launcher opens and closes: [private skin, icon node, icon x, icon y]
_apps = [None, None, 0, 0]
_skins = {}                # (w, sunken, face) -> the button skin, baked


# ------------------------------------------------------------------ palette
def _unpack(c):
    """RGB565 back to 0..255 components. The pref is a packed colour so it
    can share the settings app's colorpicker (and match console_bg's
    format); shading has to happen in components."""
    return (((c >> 11) & 0x1f) * 255 // 31,
            ((c >> 5) & 0x3f) * 255 // 63,
            (c & 0x1f) * 255 // 31)


def _shade(rgb, f):
    return surfer.rgb(min(255, int(rgb[0] * f)),
                      min(255, int(rgb[1] * f)),
                      min(255, int(rgb[2] * f)))


class _Palette:
    """Everything the bar draws with, derived from the one pref."""

    def __init__(self, packed):
        rgb = _unpack(packed) if packed is not None else DEFAULT_BG
        self.packed = packed
        self.bar = _shade(rgb, 1.0)
        self.face = _shade(rgb, 0.80)      # buttons: a darker bar
        self.light = _shade(rgb, 1.30)     # bevel highlight
        self.dark = _shade(rgb, 0.42)      # bevel shadow
        # ITU-R BT.601 luma: a dark bar needs light text on it, and the
        # user is allowed to pick a dark bar.
        lum = (rgb[0] * 299 + rgb[1] * 587 + rgb[2] * 114) // 1000
        if lum > 128:
            self.text = surfer.rgb(16, 16, 16)
            self.dim = _shade(rgb, 0.35)
        else:
            self.text = surfer.rgb(240, 240, 240)
            self.dim = _shade(rgb, 2.2)


def palette():
    if _pal[0] is None:
        _pal[0] = _Palette(prefs.get("taskbar_bg"))
    return _pal[0]


def set_color(packed):
    """Live recolour from the settings app.

    This runs on EVERY colour-picker callback — dozens a second while a
    finger is down — so it must not build nodes. It repaints the baked
    skins IN PLACE and damages the strip: the sprites already point at
    those images, so they redraw in the new colours with nothing
    allocated and nothing destroyed. `node.damage()` is surfer's own name
    for this case ("content changed but the node didn't move").

    Rebuilding instead is what made a drag kill the bar with
    `memory allocation failed`: surfer's node registry was append-only
    and `destroy()` never unpinned, so a bar rebuilt per picker event
    leaked ~4.4 KB a time until the heap was gone. That is fixed in
    surfer now, but not churning nodes is the right shape here anyway.

    The one thing a repaint cannot do is the LABELS: surfer has no
    colour setter for a label (rally hit this too), and the text flips
    between dark and light when the bar crosses mid luminance. That
    crossing is the only case that still rebuilds, and it happens at
    most once per drag."""
    old, new = _pal[0], _Palette(packed)
    _pal[0] = new
    if _bar[0] is None:
        build()
        return
    if old is None or old.text != new.text:
        _destroy()
        _repaint_skins()
        build()
        return
    _repaint_skins()
    if _plate[0] is not None:
        _plate[0].set_color(new.bar)
        _plate[1].set_color(new.light)
    for img in icons()[1:]:          # both wifi states — the x stays red
        img.tint = new.dim
    _bar[0].damage()


# --------------------------------------------------------------------- skins
#
# A button's face and its bevel are ONE baked image, not five rects. Both
# reasons matter here:
#
# - surfer's node pool is 4096 for the whole machine, and the bar is
#   permanent — five rects a button times nine buttons is 45 nodes held
#   for the life of the session, against nine sprites.
# - the compositor's own rule (CLAUDE.md): bake at final size and avoid
#   many small ops. One blit beats five fills for the same pixels.
#
# There are only four widths and two states, so a handful of images cover
# every bar the machine can draw. They are allocated ONCE and repainted
# thereafter — see set_color for why re-baking is not an option.
def _paint_skin(img, w, h, sunken, plate):
    """A Win95 button edge: 2px, light on one diagonal and dark on the
    other. Drawn bottom/right FIRST so the top/left colour owns the two
    shared corner pixels, which is what keeps the corners from looking
    chewed."""
    p = palette()
    img.fill(p.bar if plate else p.face)
    tl = p.dark if sunken else p.light
    br = p.light if sunken else p.dark
    img.poly([(0, h - 2), (w, h - 2), (w, h), (0, h)], br)
    img.poly([(w - 2, 0), (w, 0), (w, h), (w - 2, h)], br)
    img.poly([(0, 0), (w, 0), (w, 2), (0, 2)], tl)
    img.poly([(0, 0), (2, 0), (2, h), (0, h)], tl)


def _repaint_skins():
    for (w, h, sunken, plate), img in _skins.items():
        _paint_skin(img, w, h, sunken, plate)
    # the Apps button keeps its own skin outside the cache (see _square),
    # so a recolour has to come and find it
    if _apps[0] is not None:
        _paint_skin(_apps[0], SQ, SQ, ui.launcher_open(), False)


def _skin(w, sunken, plate=False, h=BTN_H):
    key = (w, h, sunken, plate)
    img = _skins.get(key)
    if img is None:
        img = surfer.image_new(w, h)
        _skins[key] = img
        _paint_skin(img, w, h, sunken, plate)
    return img


def apps_x():
    """Where the tulip button's PLATE starts — the group around it is
    fatter than the square it draws, and what the eye lines up with is the
    square. The launcher stands its panel on this, so the menu and the
    button it came out of share an edge."""
    return EDGE + SQ_PAD


def panel_skin(w, h, foot=True):
    """The launcher's backing plate, in the bar's own colours — a RAISED
    Win95 panel, the same bevel as a button because that is what a popped
    menu looked like on that machine.

    `foot=False` leaves the BOTTOM edge unbevelled, for a panel standing
    ON the bar: the two faces are the same colour, so with no dark line
    between them the menu and the strip read as one plate rather than as
    a window hovering over one. What is left at the joint is the bar's
    own light top edge, which runs the full width and is above the panel
    in z-order (ui._front_bar) — so the menu stands on the strip's raised
    lip rather than covering it, which is what makes it look attached.

    Not cached with the buttons: its size follows how many apps are
    installed, so caching it would hold an image per distinct list length
    for the life of the session. One panel, made when the list opens and
    destroyed with it."""
    img = surfer.image_new(w, h)
    p = palette()
    img.fill(p.bar)
    if foot:
        img.poly([(0, h - 2), (w, h - 2), (w, h), (0, h)], p.dark)
    img.poly([(w - 2, 0), (w, 0), (w, h), (w - 2, h)], p.dark)
    img.poly([(0, 0), (w, 0), (w, 2), (0, 2)], p.light)
    img.poly([(0, 0), (2, 0), (2, h), (0, h)], p.light)
    return img


# -------------------------------------------------------------------- icons
#
# Drawn, not shipped — the same approach rally takes with its card faces,
# and for the same reasons: nothing to freeze, nothing to generate, and
# they re-cut at any size. A8 so the tint carries the colour, since the
# red x is red on whatever face the user's palette produced.
def _x_image(size):
    img = surfer.image_new(size, size, surfer.A8)
    w = max(2, size // 7)
    a, b = size * 0.22, size * 0.78
    img.line(a, a, b, b, (0xffff, 255), w)
    img.line(a, b, b, a, (0xffff, 255), w)
    img.tint = C_CLOSE
    return img


def _wifi_image(size):
    """BOTH wifi states in one image, side by side: connected on the
    left, off on the right. Three arcs over a dot, or the outline of the
    same shape with nothing in it — which is what a laptop shows when its
    radio is off, and the reason the two share a silhouette: a glyph that
    changes outline with its state reads as a different icon rather than
    as the same icon saying something.

    ONE image and not two because a sprite's picture is fixed at birth —
    `set_src` picks a CELL, it does not swap images — so an icon that
    changes with the radio has to be an atlas, exactly like solitaire's
    deck. The arcs are polylines: there is no arc primitive, and nine
    points each is plenty at this size."""
    img = surfer.image_new(size * 2, size, surfer.A8)
    w = max(2, size // 9)
    dot = max(1.5, size * 0.09)
    for cell, on in ((0, True), (1, False)):
        cx, cy = cell * size + size / 2.0, size * 0.80
        for r in ((size * 0.24, size * 0.46, size * 0.68) if on
                  else (size * 0.68,)):
            pts = []
            for k in range(9):
                # y grows DOWN, so pi..2pi is the upper half
                a = math.pi * (1.20 + 0.60 * k / 8.0)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
            img.lines(pts, (0xffff, 255), w)
        img.circle(cx, cy, dot, (0xffff, 255),
                   *(() if on else (max(1, w // 2),)))
    return img


def icons():
    """Baked once and SHARED — one image behind every close box, the way
    solitaire's whole deck is one atlas. (wifi is itself an atlas: both
    of its states, picked with set_src.)"""
    if _icons[0] is None:
        _icons[0] = (_x_image(CLOSE_W), _wifi_image(ICON))
    return _icons[0]


def ctrl_w():
    """How wide the tray needs to be, measured once.

    A label node carries the width of its own text as soon as it is
    built, so this asks one rather than counting characters — the rule
    every panel here follows, and the reason a font change cannot leave
    the clock hanging out of its box. "00:00" is as wide as the clock
    ever gets: the digits in these faces are tabular."""
    if not _ctrl_w[0]:
        try:
            probe = surfer.label("00:00", 0, 0, 0, CLOCK_FACE)
            w = probe.w
            probe.destroy()
        except Exception:
            w = 48                      # a face that will not measure
        _ctrl_w[0] = ICON_PAD + ICON + ICON_PAD + w + ICON_PAD
    return _ctrl_w[0]


def app_icons():
    """The two square buttons' art: the tulip mark and a terminal.

    These are the only pictures in the bar that are BAKED rather than
    drawn — a logo is a logo and a CRT has more shape in it than poly
    calls are worth. tools/gen_taskbar_icons.py makes the module; a build
    that has not run it still gets a working bar with lettering on those
    two buttons instead, which is much better than no bar."""
    if _app_icons[0] is None:
        try:
            import taskbar_assets
            _app_icons[0] = (surfer.image(taskbar_assets.TULIP),
                             surfer.image(taskbar_assets.TERM))
        except Exception as e:
            print("taskbar: no button icons (%s)" % e)
            _app_icons[0] = (None, None)
    return _app_icons[0]


# --------------------------------------------------------------------- clock
def _now():
    """(text, seconds into the minute). The seconds are what lets tick()
    ask again just after the minute rolls rather than on a timer — see
    there for why asking at all is expensive."""
    try:
        import clock
        t = clock.local()
        return "%02d:%02d" % (t[3], t[4]), t[5]
    except Exception:
        # no RTC yet (a freshly booted board), or no time module at all
        return "--:--", 0


# --------------------------------------------------------------------- build
def _destroy():
    if _bar[0] is not None:
        _bar[0].destroy()
    _bar[0] = None
    if _apps[0] is not None:
        # nodes first, then the image they were drawn from
        _apps[0].destroy()
    _apps[0] = _apps[1] = None
    _clock[0] = None
    _plate[0] = _plate[1] = None
    del _layout[:]


def layout():
    """What the bar last drew: (name, x, y, w, h, sunken, closeable) per
    button, left to right. For the tests, and for anyone debugging a bar
    that came out the wrong shape."""
    return list(_layout)


def _tappable(node, on_tap, dismiss=True):
    """Tap, not drag. A group is the hittable thing here, never a rect
    with labels stacked over it: a hit walks UP from the topmost node, so
    a handler on a background rect never sees a tap that landed on the
    label above it (CLAUDE.md, learned twice).

    `dismiss` closes the Apps popup first. Anything on the bar is a place
    you have decided to go INSTEAD of picking from that list, so leaving
    it hanging over the app you just switched to is wrong. The Apps
    button itself opts out — it toggles, and closing first would make it
    reopen every time."""
    down = [0, 0]

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
            poke()          # you are using it; do not walk away
        elif phase == surfer.TOUCH_UP:
            dx, dy = x - down[0], y - down[1]
            if dx * dx + dy * dy < 64:
                if dismiss:
                    ui.close_launcher()
                on_tap()
    node.on_touch = touch


def _square(into, x, img, name, on_tap, sunken=False, dismiss=True,
            own_skin=False):
    """A square icon button with a fat invisible margin.

    The GROUP is SQ + 2*SQ_PAD wide and the FULL HEIGHT of the bar, with
    the visible square drawn inset in it — so the thing you can hit is
    bigger than the thing you can see, which is what a finger needs and
    what a mouse does not mind. Returns the next free x.

    `own_skin` gives this one button a PRIVATE skin image instead of the
    shared cache, so it can be pressed and released on its own. Apps
    needs that: it is inset while the launcher is open, and the shared
    (SQ, raised) skin is the same image the REPL button is drawn from."""
    w = SQ + SQ_PAD * 2
    y = (ui.BAR_H - SQ) // 2
    g = surfer.group(x, 0)
    g.set_clip(w, ui.BAR_H)
    into.add(g)
    if own_skin:
        skin = surfer.image_new(SQ, SQ)
        _paint_skin(skin, SQ, SQ, sunken, False)
        _apps[0] = skin
    else:
        skin = _skin(SQ, sunken, h=SQ)
    g.add(surfer.sprite(skin, SQ_PAD, y))
    off = 1 if sunken else 0
    d = (SQ - _px(SQ_ICON)) // 2
    if img is not None:
        node = surfer.sprite(img, SQ_PAD + d + off, y + d + off)
        if _S != 1:
            node.scale = _S      # baked at SQ_ICON; shown at SQ_ICON * _S
    else:
        # no generated art: say which button it is rather than draw a
        # blank square you have to guess at
        node = surfer.label(name[:2], SQ_PAD + 7 + off, y + 9 + off,
                            palette().text, FACE)
        d = 7            # the label's own resting offset, for set_apps_down
    g.add(node)
    if own_skin:
        _apps[1], _apps[2], _apps[3] = node, SQ_PAD + d, y + d
    _tappable(g, on_tap, dismiss)
    _layout.append((name, x + SQ_PAD, y + _top[0], SQ, SQ, sunken, False))
    return x + w


def set_apps_down(on):
    """Press or release the tulip button. Called when the launcher opens
    and closes — an open menu with its button still standing proud reads
    as a menu that is about to close by itself.

    A REPAINT, not a rebuild: the skin is this button's own image, so the
    sprite pointing at it just redraws. Rebuilding the bar here would
    also mean destroying the very node whose touch handler is running."""
    skin, node, ix, iy = _apps
    if skin is None:
        return
    _paint_skin(skin, SQ, SQ, on, False)
    if node is not None:
        # the legend moves with the button, which is most of what sells
        # a bevel as a physical thing
        node.x_pos = ix + (1 if on else 0)
        node.y_pos = iy + (1 if on else 0)
    # layout() says what the bar DREW, so it has to hear about this too —
    # a repaint that skipped it would leave the report quietly lying
    if _layout and _layout[0][0] == "Apps":
        e = _layout[0]
        _layout[0] = (e[0], e[1], e[2], e[3], e[4], on, e[6])
    if _bar[0] is not None:
        _bar[0].damage()


def _elide(lb, text, room):
    """Measured, not estimated: a label carries the width of its own text
    once built, and the house face can change under us."""
    if lb.w > room:
        n = max(1, len(text) * room // max(1, lb.w) - 1)
        lb.set_text(text[:n] + ".")


def _button(into, x, y, w, text, on_tap, sunken=False, close=None,
            dismiss=True, sub="", center=False, app=None):
    """One taskbar button: a clipped GROUP with the baked skin and a label
    in it, the handler on the GROUP. `close` adds a red x at the right
    with its own handler — a hit walks UP from the topmost node, so the x
    is found first and anywhere else on the button falls through to the
    switch.

    `sub` is a second line under the name, in the dim colour — what the
    app is showing rather than what it is called. The editor is why:
    three of them are all called "edit". It is drawn only when there is
    one, so a button with no subtitle is the single centred line it has
    always been rather than the same line shoved upwards.

    `app` is the MODULE name, which is what an icon is keyed by — not
    `text`, which the bar de-duplicates to `edit 2` and would find no
    icon for. It is what UIScreen.app records, the same distinction
    appdata makes and for the same reason."""
    p = palette()
    h = BTN_H
    # The GROUP is the full height of the strip and the skin is drawn
    # INSET in it, the same trick the square buttons use: what you can hit
    # is taller than what you can see. y is where the button DRAWS, and
    # _layout still reports that, because the drawn rect is what a reader
    # of the bar is checking.
    g = surfer.group(x, 0)
    g.set_clip(w, ui.BAR_H)
    into.add(g)
    g.add(surfer.sprite(_skin(w, sunken), 0, y))
    _layout.append((text, x, y + _top[0], w, h, sunken, close is not None))

    # a pressed button's legend moves with it, which is most of what sells
    # the bevel as a physical thing
    off = 1 if sunken else 0
    # THE ICON COSTS THE NAME SOME ROOM, and that is the trade this is:
    # a 120px slot has 66px of label, and 32 of them going to a picture
    # leaves `gamma9001` elided to about half. Worth it, because the
    # icon is what you actually recognise the button by — the name was
    # already too short to read whole, which is what icons are FOR.
    ind = _px(7)
    ico = appicon.node(app, 0, 0) if app else None
    if ico is not None:
        # appicon.SIZE is the BAKED size, not a layout choice — same rule
        # as SQ_ICON above, so the sprite scales and the arithmetic uses
        # what lands on the glass.
        isz = _px(appicon.SIZE)
        if _S != 1:
            ico.scale = _S
        ico.x_pos = _px(5) + off
        ico.y_pos = y + (h - isz) // 2 + off
        g.add(ico)
        ind = _px(5) + isz + _px(5)
    room = w - ind - _px(7) - (CLOSE_HIT if close else 0)
    ty = y + (5 if not sub else 2)
    lb = surfer.label(text, ind + off, ty + off, p.text, FACE)
    g.add(lb)
    _elide(lb, text, room)
    if center:
        # A glyph rather than a name: no close box, no subtitle, nothing
        # to line up with — so it goes in the middle, measured. (A name
        # stays left, because it is elided from the right and a centred
        # ellipsis reads as a mistake.)
        lb.x_pos = (w - lb.w) // 2 + off
        lb.y_pos = y + (h - LINE_H) // 2 + off
    if sub:
        # LINE_H under the name, in dim: the two lines are a name and a
        # caption, not two names, and the bevel has to stay readable as
        # one button rather than two stacked ones.
        sb = surfer.label(sub, ind + off, ty + LINE_H + off, p.dim,
                          FACE)
        g.add(sb)
        _elide(sb, sub, room)
    _tappable(g, on_tap, dismiss)

    if close is not None:
        xi = icons()[0]
        # full strip height, right up to the button's own edge, and no
        # further -- see CLOSE_HIT for why the right edge is the limit
        cg = surfer.group(w - CLOSE_HIT, 0)
        cg.set_clip(CLOSE_HIT, ui.BAR_H)
        g.add(cg)
        cg.add(surfer.sprite(xi, (CLOSE_HIT - xi.w) // 2 + off,
                             (ui.BAR_H - xi.h) // 2 + off))
        _tappable(cg, close)
    return g


def build():
    """Rebuild the strip. Called whenever the set of running apps or the
    app on screen changes — ui.present() and ui.quit() both do.

    Nothing in here is allowed to take down the caller. surfer's node
    pool is finite and shared with every running app, so the bar is the
    LAST thing built and the first thing that should give way: an app
    that cannot get its chrome is still an app you can use and quit,
    whereas an exception out of present() is a machine you cannot switch
    away from."""
    _destroy()
    try:
        _build()
    except Exception as e:
        print("taskbar: %s" % e)
    # A rebuild makes a NEW group at the strip's home position, so a bar
    # that was hidden would pop back on screen every time an app started
    # or a slot was retitled. Put it where the animation says it is.
    _apply_slide()
    poke()


def _build():
    p = palette()
    top = ui.H - ui.BAR_H
    _top[0] = top

    # The group sits AT the strip and is clipped to it, which is what
    # makes it hittable as itself: a tap that misses every button walks
    # up to this handler and dismisses the popup. Clipping matters —
    # a full-screen group here would be the frontmost thing on the
    # machine and would swallow every tap meant for an app.
    g = surfer.group(0, top)
    g.set_clip(ui.W, ui.BAR_H)
    g.on_touch = lambda _phase, _x, _y: ui.close_launcher()
    surfer.screen().add(g)
    _bar[0] = g

    # the bar itself: a raised plate, so it reads as sitting in front of
    # the screen rather than being a strip painted on it
    # kept, because set_color recolours them in place — surfer's node.add
    # returns None, so they have to be held before adding
    _plate[0] = surfer.rect(0, 0, ui.W, ui.BAR_H, p.bar)
    _plate[1] = surfer.rect(0, 0, ui.W, 2, p.light)
    g.add(_plate[0])
    g.add(_plate[1])

    y = (ui.BAR_H - BTN_H) // 2
    x = EDGE
    tulip_img, term_img = app_icons()

    # Apps does not dismiss on the way in: it TOGGLES, and closing first
    # would make it reopen on every tap.
    x = _square(g, x, tulip_img, "Apps", ui.toggle_launcher, dismiss=False,
                sunken=ui.launcher_open(), own_skin=True)

    # REPL is app #0 and always present: the thing switch wraps to, and
    # the only one with nothing to quit to. Hence no close box.
    order = ui.apps()
    repl = order[0] if order else None
    cur = ui.current()
    x = _square(g, x, term_img, "REPL",
                (lambda s=repl: s.present()) if repl else (lambda: None),
                sunken=(cur is not None and cur is repl))
    x += PAD

    # PAGES. Six slots is what the bar can show without the buttons
    # becoming unreadable, and ui.MAX_APPS is two of those — so the bar
    # never needs a third page, and the >> is a toggle rather than a
    # scrollbar.
    slots = order[1:]
    pages = (len(slots) + SLOTS - 1) // SLOTS
    if _page[0] >= pages:
        _page[0] = max(0, pages - 1)    # apps quit under us
    # THE PAGE FOLLOWS THE APP ON SCREEN, which is what makes ^Tab work
    # with no hook of its own: switching to an app on the other page
    # would otherwise leave the bar showing six buttons, none of them
    # sunken, and no clue where you are. Computed here rather than
    # pushed from present(), so every route in — the chord, the
    # launcher, an app presenting itself — gets it for free.
    #
    # ...but only when the app has actually CHANGED, or a manual >> is
    # undone by its own rebuild: flip the page, build, and the current
    # app drags it straight back. Browsing the other page has to outlast
    # the redraw that shows it.
    if cur is not None and cur in slots and cur is not _followed[0]:
        _page[0] = slots.index(cur) // SLOTS
    _followed[0] = cur
    paged = pages > 1

    room = ui.W - ctrl_w() - PAD * 2 - x - ((PAGE_W + PAD) if paged else 0) \
        - _glass_w()
    # Divided by the apps there ARE, not by the slots there could be —
    # but capped at SLOTS, so both pages of a full bar agree on a width
    # and switching pages does not resize every button under your finger.
    per = max(1, min(SLOTS, len(slots)))
    sw = min(SLOT_W, room // per - PAD)
    for scr in slots[_page[0] * SLOTS:(_page[0] + 1) * SLOTS]:
        _button(g, x, y, sw, scr.name,
                lambda s=scr: s.present(),
                sunken=(cur is scr),
                close=lambda s=scr: s.quit(),
                sub=getattr(scr, "subtitle", ""),
                app=getattr(scr, "app", None))
        x += sw + PAD

    if paged:
        # ">>" on page one, "<<" on page two — the button says where it
        # GOES, not where you are. It disappears when the app count drops
        # back to one page's worth, because a control that can only do
        # nothing is worse than no control.
        _button(g, x, y, PAGE_W, ">>" if _page[0] == 0 else "<<",
                _flip_page, center=True)
        x += PAGE_W + PAD

    _glass(g)
    _controls(g)


def _glass_w():
    """Room the glass-input squares take, 0 on machines that have none.

    Gated on `surfer.screen_keyboard()` answering at all: where the
    platform has no screen keyboard (the desktop, the P4, a browser) the
    keyboard toggle can only do nothing and the virtual pad has real
    keys to lose to, so neither button exists and every existing layout
    is untouched."""
    if surfer.screen_keyboard() is None:
        return 0
    if _host_bar():
        return 0        # the host draws them itself, outside the machine
    return (SQ + SQ_PAD * 2) * 2


def _host_bar():
    """Does the HOST draw its own key bar (drivers/ios_bar.m)? Then the
    keyboard and pad toggles live there — at the device's own
    resolution, beside the keys a soft keyboard lacks — and drawing a
    second pair in here would be two switches for one lamp."""
    try:
        import c_ios         # noqa: F401 — its existence IS the answer
        return True
    except ImportError:
        return False


def _kb_tap():
    shown = surfer.screen_keyboard()
    if shown is not None:
        surfer.screen_keyboard(not shown)


def _pad_tap():
    import vpad
    vpad.toggle()
    build()          # the button's sunken state has to follow the pad


def _glass(g):
    """The two glass-input squares, left of the tray: summon or dismiss
    the platform's screen keyboard, and toggle the on-glass gamepad
    (vpad.py). iOS today; anything whose input is the glass tomorrow.

    Text legends rather than baked icons — the generator fallback the
    Apps and REPL squares already have, promoted to the whole design
    for two buttons whose words are shorter than their pictures."""
    if not _glass_w():
        return
    import vpad
    x = ui.W - ctrl_w() - PAD - _glass_w()
    x = _square(g, x, None, "kb", _kb_tap,
                sunken=bool(surfer.screen_keyboard()))
    _square(g, x, None, "pd", _pad_tap, sunken=vpad.on())


def _flip_page():
    """The >> / <<. It does NOT switch apps: looking at the other page is
    a different act from going there, and a bar that moved you would make
    the second page impossible to browse.

    It WRAPS over however many pages there are rather than toggling 0/1.
    ui.MAX_APPS makes two the most the bar can ever have, so the toggle
    was correct — and a page nobody can reach is the exact failure this
    button exists to prevent, so it should not depend on that."""
    n = len(ui.apps()) - 1
    pages = max(1, (n + SLOTS - 1) // SLOTS)
    _page[0] = (_page[0] + 1) % pages
    build()


def page():
    """Which page of slots the bar is showing. For the tests."""
    return _page[0]


def _controls(g):
    """The right-hand end: the wifi state and the clock, in one sunken
    Win95 tray — and THE WHOLE TRAY IS THE BUTTON.

    It used to be two 22 px icons you had to hit, one of which was a gear
    that only opened settings. A gear is a picture of the word "settings"
    and the tray already had a place to put your finger: the plate is
    132 x 40, which is 19.8 x 6.0 mm on the panel against a gear's 3.3.
    So the gear is gone, the clock got the room, and anywhere in the box
    opens settings.

    The wifi glyph stays because it SAYS something the clock does not —
    whether this machine is on a network — and it says it in the shape
    every laptop uses, hollow for off."""
    p = palette()
    cw = ctrl_w()
    x0 = ui.W - cw - PAD
    y = (ui.BAR_H - BTN_H) // 2

    # one clipped GROUP over the whole tray, with the handler on it: a
    # hit walks up from the topmost node, so the sprite and the label
    # inside find this on the way and every pixel of the box is live.
    tray = surfer.group(x0, y)
    tray.set_clip(cw, BTN_H)
    g.add(tray)
    tray.add(surfer.sprite(_skin(cw, True, plate=True), 0, 0))
    _tappable(tray, _settings_tap)

    on = wifi_on()
    img = icons()[1]
    # tint lives on the IMAGE, not the sprite node — one instance, so
    # re-tinting per build is how it follows the palette
    img.tint = p.dim
    sp = surfer.sprite(img, ICON_PAD, (BTN_H - ICON) // 2)
    sp.set_src(0 if on else ICON, 0, ICON, ICON)
    tray.add(sp)
    _wifi[0], _wifi[1] = sp, on

    # The clock in the house MID face rather than SMALL. It is the one
    # thing in the bar you read from across the room, and the tray had
    # 60 px of gear in it doing nothing for legibility.
    text, sec = _now()
    lb = surfer.label(text, ICON_PAD * 2 + ICON, (BTN_H - _px(22)) // 2,
                      p.text, CLOCK_FACE)
    tray.add(lb)
    _clock[0] = [lb, text, _next_poll(sec)]


def wifi_on():
    """Is this machine on a network, as far as the bar is concerned?

    A desktop and a browser are: they have the host's own networking and
    nothing to connect, which is exactly what wifi.supported() being
    false means here. On the device it is the radio's own answer. Never
    raises — a bar that cannot draw is worse than a bar that is wrong."""
    try:
        import wifi
        return (not wifi.supported()) or wifi.connected()
    except Exception:
        return True


def _settings_tap():
    ui.start("settings")


def _next_poll(sec):
    """Ticks at which the displayed minute can next have changed: just
    after the current one rolls over. Floored at a second so a clock with
    no RTC (sec always 0) cannot spin."""
    return time.ticks_add(time.ticks_ms(), max(1000, (60 - sec) * 1000))


def tick():
    """Once a frame from ui.tick(). Only the clock changes on its own, and
    only once a minute.

    The obvious shape — build the string every frame and compare — is the
    one this had, and it cost 9.0 ms A FRAME on the P4: `time.localtime()`
    is ~2 ms there and the rest goes on the allocation behind it. That is
    27% of a 30 fps budget spent asking what minute it is, and it is what
    took parallax from 35.1 fps to 24.6 (measured; BENCH.md). The string
    compare really is cheap — the call producing the string is not, and
    that is the assumption that was wrong.

    So ask the OS at most ONCE A MINUTE, scheduled off the seconds field
    of the last answer, and ride ticks_ms in between: the label still
    changes within a frame of the true minute boundary, and every other
    frame costs one ticks_diff."""
    # The radio, on the clock's own lazy cadence — it is polled where the
    # minute is, so a state that changes costs one sprite swap and not a
    # rebuild of the strip.
    if _wifi[0] is not None:
        on = wifi_on()
        if on != _wifi[1]:
            _wifi[1] = on
            _wifi[0].set_src(0 if on else ICON, 0, ICON, ICON)

    c = _clock[0]
    if c is None:
        return
    if time.ticks_diff(c[2], time.ticks_ms()) > 0:
        return
    text, sec = _now()
    c[2] = _next_poll(sec)
    if text != c[1]:
        c[1] = text
        c[0].set_text(text)


def _apply_slide():
    """Put the strip where the animation says. One node moves — the group
    — and every button rides it, which is the whole reason the bar is a
    group with its own origin rather than nodes at absolute y."""
    if _bar[0] is None:
        return
    s = _slide[0]
    e = s * s * (3.0 - 2.0 * s)      # smoothstep: linear looks mechanical
    _bar[0].y_pos = _top[0] + int(e * ui.BAR_H + 0.5)


def hidden():
    """True when the strip is all the way off the bottom."""
    return _slide[0] >= 1.0


def show(arm=True):
    """Bring the bar back, and start its clock ticking again."""
    if not ui.BAR_HIDE_MS:
        return
    _want[0] = 0.0
    if arm:
        _hide_at[0] = time.ticks_add(time.ticks_ms(), ui.BAR_HIDE_MS)


def hide():
    if not ui.BAR_HIDE_MS:
        return
    _want[0] = 1.0
    _hide_at[0] = 0


def poke():
    """Somebody touched the bar: it should not walk away mid-decision."""
    if ui.BAR_HIDE_MS and _want[0] == 0.0:
        _hide_at[0] = time.ticks_add(time.ticks_ms(), ui.BAR_HIDE_MS)


def bar_gesture(contacts):
    """Two fingers up from the bottom edge — True on the frame it lands.

    Pure in its argument (see the note by _SWIPE_BAND): `contacts` is
    what surfer.touches() reports, ((id, x, y), ...).

    ARMING AND FIRING ARE SEPARATE, which is what makes it catchable.
    The first version asked each finger to start low AND travel far, so
    a flick where one finger led and the other trailed did nothing at
    all, and there was no way to tell that from a gesture the machine
    had simply missed. Now two fingers anywhere in the bottom band ARM
    it, and after that any one of them travelling up far enough fires.

    The anchor is each contact's LOWEST point rather than where it was
    first seen: a finger that settles downward by a few pixels before it
    pushes up was otherwise spending its travel budget on the settle."""
    live = {}
    for c in contacts:
        cid, y = c[0], c[2]
        a = _anchor.get(cid)
        live[cid] = y if a is None or y > a else a
    _anchor.clear()
    _anchor.update(live)

    if not live:                      # every finger up: start again
        _armed[0] = False
        _fired[0] = False
        return False

    if not _armed[0]:
        low = 0
        for cid in live:
            if live[cid] >= ui.H - _SWIPE_BAND:
                low += 1
        if low >= 2:
            _armed[0] = True

    if _armed[0] and not _fired[0]:
        for c in contacts:
            if c[2] <= _anchor[c[0]] - _SWIPE_MIN:
                _fired[0] = True
                return True
    return False


def autohide_tick():
    """The slide, the deadline and the gesture, once a frame.

    Costs nothing at all on a panel that reserves its strip: the first
    line returns before it reads a clock."""
    if not ui.BAR_HIDE_MS:
        return
    if bar_gesture(surfer.touches()):
        show()

    now = time.ticks_ms()
    dt = time.ticks_diff(now, _last_ms[0])
    _last_ms[0] = now
    # A stalled frame must not teleport the bar — the screen timers'
    # clamp, for the same reason.
    if dt < 0 or dt > 250:
        dt = 16

    if _hide_at[0] and time.ticks_diff(now, _hide_at[0]) >= 0:
        # ...but not out from under an open menu.
        if ui.launcher_open():
            poke()
        else:
            hide()

    if _slide[0] != _want[0]:
        step = float(dt) / _SLIDE_MS
        if _want[0] > _slide[0]:
            _slide[0] = min(_want[0], _slide[0] + step)
        else:
            _slide[0] = max(_want[0], _slide[0] - step)
        _apply_slide()


def refresh_clock():
    """Read the time again NOW rather than at the next minute boundary.

    tick() asks the OS once a minute (see there — asking cost 9.0 ms a
    frame on the P4), which is right until something changes the ANSWER
    rather than the time: setting the zone, or an NTP sync landing. Both
    are rare and both want the bar to agree with them immediately."""
    if _clock[0] is not None:
        _clock[0][2] = time.ticks_ms()
        tick()


def front():
    """Back on top. The bar is above every app group, so anything that
    re-adds a group to the screen has to re-add this after it."""
    if _bar[0] is not None:
        _bar[0].detach()
        surfer.screen().add(_bar[0])
