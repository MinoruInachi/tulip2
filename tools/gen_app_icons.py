#!/usr/bin/env python3
"""Bake one icon per shipped app into a single atlas.

    python3 tools/gen_app_icons.py <kenney lib dir> > build/gen/app_icons.py

ONE ATLAS, not one PNG per app — solitaire's rule, for solitaire's
reason: a sprite is an image plus a `set_src` rectangle, so 21 icons in
one image is one decode, one allocation and one thing the compositor
tracks, where 21 files would be 21 of each. The bar rebuilds on every
app start, quit and page flip, so this is the difference between an icon
being free and being a cost.

The art is Kenney's (CC0), out of surfer's sprite library, and it is
TEMPORARY: these are stand-ins picked for legibility rather than
designed. Two rules decided every pick, and both are about where they
land:

  * they sit on the task bar's LIGHT GREY, so a white silhouette is
    invisible. Kenney's "Mobile Controls" icon set has exactly the right
    vocabulary — a cog for settings, a note for music — and half of it
    is white, which is why almost nothing here comes from it.
  * they are 32 px on a 169 dpi panel, which is 4.8 mm. Anything whose
    meaning lives in a thin line is gone at that size, so the picks are
    silhouettes with one strong colour.

Alpha throughout: the bar is a bevelled skin and an icon on an opaque
square would read as a sticker.

Everything is stdlib (tools/pnglite.py) — there is no PIL on the build
machines. This runs at BUILD time; the frame path never sees it.
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pnglite import read_png, trim, fit, write_png       # noqa: E402

ICON = 32          # see the header: 4.8 mm on the panel
COLS = 8           # atlas columns; a strip 21 wide would be a 672px image

G = "2d/Generic Items/Colored/genericItem_color_%03d.png"


# ssh's icon is DRAWN, because the library has no terminal: its only two
# computers — the beige CRT (#051) and the monitor (#052) — are already
# the REPL button and audioview, and nothing else in 39k sprites says "a
# prompt on another machine". So it is the thing itself: a rounded black
# screen with a green `>_`. Drawn at 4x with hard edges and handed to the
# same trim/fit as the Kenney art, so the box-filter downscale
# antialiases the corners and the strokes for free.
TERM_W, TERM_H, TERM_R = 128, 96, 16   # 4x a 32x24 cell; r is 4px final
TERM_BG = bytes((16, 16, 16, 255))
TERM_FG = bytes((64, 232, 96, 255))    # phosphor green, bright enough
                                       # to carry the icon on the bar's
                                       # light grey once the black is
                                       # only a frame around it


def _seg_dist2(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    t = ((px - x0) * dx + (py - y0) * dy) / float(dx * dx + dy * dy)
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    ex, ey = x0 + t * dx - px, y0 + t * dy - py
    return ex * ex + ey * ey


def draw_terminal():
    w, h, r = TERM_W, TERM_H, TERM_R
    out = bytearray(w * h * 4)
    segs = ((22, 26, 46, 46), (46, 46, 22, 66))    # the two strokes of >
    for y in range(h):
        for x in range(w):
            # rounded-rect test: clamp to the inner rect and measure to
            # the clamp point — zero along the flats, the corner circle
            # in the corners.
            cx = min(max(x, r), w - 1 - r)
            cy = min(max(y, r), h - 1 - r)
            if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
                continue
            ink = 56 <= x < 94 and 60 <= y < 74    # the _
            if not ink:
                for s in segs:
                    if _seg_dist2(x, y, *s) <= 49:  # 7px half-stroke
                        ink = True
                        break
            o = (y * w + x) * 4
            out[o:o + 4] = TERM_FG if ink else TERM_BG
    return w, h, bytes(out)


# friend's icon is DRAWN, and it is the machine's own mark being
# friendly: the app icon's tulip (tools/gen_icon.py) with the centre
# petal recoloured to friend's Workbench blue and given a face — two big
# eyes and a smile — and the two outer petals thrown up, waving. The
# side petals and the outline are READ from gen_icon's constants, so it
# still reads as THE tulip when that one is restyled; only the centre
# changed clothes. Same bargain as the
# terminal above: drawn big (512, a 1000-unit space) with hard edges,
# and the box-filter downscale antialiases every curve for free.
FRIEND_N = 512
import gen_icon                  # beside this file, so on sys.path[0]
FRIEND_INK = gen_icon.INK        # the mark's own outline
FRIEND_BODY = (58, 108, 216)     # Workbench blue (the mark's violet went)
FRIEND_LEFT = gen_icon.LEFT      # the mark's own left petal
FRIEND_RIGHT = gen_icon.RIGHT    # ...and its right


def _bez(p0, p1, p2, p3, n=28):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u*u*u*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t*t*t*p3[0],
                    u*u*u*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t*t*t*p3[1]))
    return out


def _path(*segs):
    """A closed path from ('m', pt) / ('c', c1, c2, pt), in 1000-space."""
    pts, cur = [], (0.0, 0.0)
    for s in segs:
        if s[0] == "m":
            cur = s[1]
            pts.append(cur)
        else:
            pts.extend(_bez(cur, s[1], s[2], s[3])[1:])
            cur = s[3]
    return pts


def _circle(cx, cy, r, n=40):
    return [(cx + r * math.cos(2 * math.pi * i / n),
             cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _grow(pts, f, cx=None, cy=None):
    """Scale a path about its centroid (or a given centre) — how a petal
    gets its outline: fill the grown path in ink, the path in colour."""
    if cx is None:
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
    return [(cx + (x - cx) * f, cy + (y - cy) * f) for x, y in pts]


def _fill(px, n, pts, color):
    """Hard-edged even-odd scanline fill; the downscale antialiases."""
    k = n / 1000.0
    pts = [(x * k, y * k) for x, y in pts]
    ys = [p[1] for p in pts]
    y0, y1 = max(0, int(min(ys))), min(n - 1, int(max(ys)) + 1)
    edges = []
    for i in range(len(pts)):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % len(pts)]
        if ay != by:
            edges.append((ax, ay, bx, by))
    for y in range(y0, y1 + 1):
        yc = y + 0.5
        xs = []
        for ax, ay, bx, by in edges:
            if (ay <= yc < by) or (by <= yc < ay):
                xs.append(ax + (yc - ay) * (bx - ax) / (by - ay))
        xs.sort()
        for j in range(0, len(xs) - 1, 2):
            xa = max(0, int(xs[j] + 0.5))
            xb = min(n, int(xs[j + 1] + 0.5))
            base = y * n * 4
            for x in range(xa, xb):
                o = base + x * 4
                px[o:o + 3] = bytes(color)
                px[o + 3] = 255


def draw_friend():
    n = FRIEND_N
    px = bytearray(n * n * 4)

    # arms first: the body overlaps their shoulders (gen_icon's
    # stem-first rule). Left petal out and up; right thrown higher —
    # the wave.
    left = _path(("m", (470, 740)),
                 ("c", (260, 700), (130, 540), (110, 290)),
                 ("c", (300, 370), (420, 540), (480, 660)))
    _fill(px, n, _grow(left, 1.22), FRIEND_INK)
    _fill(px, n, left, FRIEND_LEFT)
    right = _path(("m", (530, 740)),
                  ("c", (740, 700), (870, 500), (900, 210)),
                  ("c", (705, 320), (580, 520), (520, 660)))
    _fill(px, n, _grow(right, 1.22), FRIEND_INK)
    _fill(px, n, right, FRIEND_RIGHT)

    # the body: the centre teardrop, outline then inset
    body = _path(("m", (500, 120)),
                 ("c", (610, 290), (735, 460), (735, 645)),
                 ("c", (735, 820), (640, 905), (500, 905)),
                 ("c", (360, 905), (265, 820), (265, 645)),
                 ("c", (265, 460), (390, 290), (500, 120)))
    _fill(px, n, body, FRIEND_INK)
    _fill(px, n, _grow(body, 0.88, 500, 600), FRIEND_BODY)

    # the face: two big eyes and a smile
    for ex in (405, 595):
        _fill(px, n, _circle(ex, 560, 92), (255, 255, 255))
        _fill(px, n, _circle(ex, 572, 48), FRIEND_INK)
    sm = [(500 + 105 * math.cos(a), 715 + 105 * math.sin(a))
          for a in [math.radians(t) for t in range(25, 156, 6)]]
    sm += [(500 + 62 * math.cos(a), 700 + 62 * math.sin(a))
           for a in [math.radians(t) for t in range(155, 24, -6)]]
    _fill(px, n, sm, FRIEND_INK)
    return n, n, bytes(px)


def _rrect(x0, y0, x1, y1, r, n=10):
    """A rounded rectangle as a path, in 1000-space."""
    pts = []
    for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                       (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90.0 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


# pattern's icon is DRAWN: there is no piano in the library. A piano
# roll, which is what the app is — a keyboard down the left edge and
# note bars in three colours across a dark grid.
def draw_pattern():
    n = FRIEND_N
    px = bytearray(n * n * 4)
    _fill(px, n, _rrect(60, 140, 940, 860, 70), (40, 40, 48))
    _fill(px, n, _rrect(90, 170, 270, 830, 30), (240, 236, 224))
    for y in (268, 434, 600):                     # the black keys
        _fill(px, n, _rrect(90, y, 200, y + 66, 12), (40, 40, 48))
    for y0, x0, x1, c in ((200, 310, 520, (72, 200, 232)),
                          (340, 560, 900, (255, 140, 40)),
                          (480, 360, 640, (240, 80, 150)),
                          (620, 680, 900, (72, 200, 232)),
                          (740, 310, 470, (255, 140, 40))):
        _fill(px, n, _rrect(x0, y0, x1, y0 + 80, 20), c)
    return n, n, bytes(px)


# rack's icon is DRAWN as well: three units in a rack, a row of knobs and
# a lamp on each.
def draw_rack():
    n = FRIEND_N
    px = bytearray(n * n * 4)
    _fill(px, n, _rrect(90, 110, 910, 890, 60), (40, 40, 50))
    for i, c in enumerate(((220, 50, 40), (60, 140, 230), (90, 180, 90))):
        y = 160 + i * 240
        _fill(px, n, _rrect(150, y, 850, y + 200, 30), c)
        for cx in (270, 440, 610):
            _fill(px, n, _circle(cx, y + 100, 66), (40, 40, 48))
            _fill(px, n, _circle(cx, y + 100, 46), (240, 236, 224))
        _fill(px, n, _circle(760, y + 100, 34), (255, 230, 60))
    return n, n, bytes(px)


# player's is a play sign on a disc
def draw_player():
    n = FRIEND_N
    px = bytearray(n * n * 4)
    _fill(px, n, _circle(500, 500, 430), (40, 40, 50))
    _fill(px, n, _circle(500, 500, 380), (240, 150, 40))
    _fill(px, n, [(390, 270), (760, 500), (390, 730)], (255, 250, 240))
    return n, n, bytes(px)


def draw_xmas():
    n = FRIEND_N
    px = bytearray(n * n * 4)
    _fill(px, n, [(440, 820), (560, 820), (560, 960), (440, 960)], (150, 90, 50))
    for top, bot, half in ((120, 420, 210), (290, 640, 290), (480, 850, 370)):
        _fill(px, n, [(500, top), (500 + half, bot), (500 - half, bot)],
              (30, 140, 80))
        _fill(px, n, [(500, top), (500 + half * 0.55, top + (bot - top) * 0.55),
                      (500 - half * 0.55, top + (bot - top) * 0.55)],
              (236, 242, 255))                      # snow on each tier
    _fill(px, n, _circle(500, 110, 70), (255, 210, 60))   # the star
    for cx, cy in ((430, 560), (590, 500), (520, 760), (380, 780), (640, 770)):
        _fill(px, n, _circle(cx, cy, 34), (220, 50, 50))
    return n, n, bytes(px)


# art values that are drawn rather than read; the loop dispatches on the
# prefix so a pick and a drawing sit in the same list.
def draw_onair():
    """A red screen with a white dot and two waves either side: on air."""
    w, h = 128, 104
    px = bytearray(w * h * 4)
    for y in range(h):
        for x in range(w):
            r2 = (x - w / 2) ** 2 + (y - h / 2) ** 2
            c = (206, 40, 44, 255)
            wave = abs(y - h / 2) < abs(x - w / 2) * 0.9 and (
                25 ** 2 < r2 < 33 ** 2 or 42 ** 2 < r2 < 50 ** 2)
            if r2 < 13 ** 2 or wave:
                c = (255, 255, 255, 255)
            dx = max(16 - x, x - (w - 17), 0)
            dy = max(16 - y, y - (h - 17), 0)
            if dx * dx + dy * dy <= 256:
                px[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes(c)
    return w, h, bytes(px)


def draw_smiley():
    """The acid house smiley: yellow, black, tall eyes."""
    n = 112
    px = bytearray(n * n * 4)
    c = (n - 1) / 2.0
    for y in range(n):
        for x in range(n):
            dx, dy = x - c, y - c
            r2 = dx * dx + dy * dy
            if r2 > 55 ** 2:
                continue
            ink = (r2 > 48 ** 2
                   or ((abs(dx) - 16) / 7.0) ** 2 + ((dy + 14) / 13.0) ** 2 < 1
                   or (dy > 7 and 27 ** 2 < r2 < 36 ** 2))
            px[(y * n + x) * 4:(y * n + x) * 4 + 4] = bytes(
                (18, 14, 6, 255) if ink else (255, 214, 24, 255))
    return n, n, bytes(px)


DRAWN = {"draw:terminal": draw_terminal, "draw:friend": draw_friend,
         "draw:pattern": draw_pattern, "draw:rack": draw_rack,
         "draw:player": draw_player,
         "draw:xmas": draw_xmas, "draw:onair": draw_onair,
         "draw:smiley": draw_smiley}

# app -> (art, why). The WHY is not decoration: the next person to look
# at this will want to know whether a pick was considered or arbitrary,
# and for a stand-in set that is the only thing worth recording.
PICKS = [
    ("Demos",       G % 85,  "a demo disc — the FOLDER, not an app: the "
                             "launcher's groups draw from this atlas too"),
    ("Dev",         G % 2,   "a hammer: the folder where things get built"),
    ("Games",       "2d/Boardgame Pack/Dice/dieRed5.png",
                             "a red die, out of the pack solitaire ships"),
    ("Music",       G % 84,  "headphones"),
    ("amyboard",    G % 75,  "a bare circuit board — the AMY board"),
    ("atlas",       G % 32,  "an open book of maps — an atlas, literally; "
                             "the BLUE book, so it is not fontshow's"),
    ("audioview",   G % 52,  "a monitor: the app is a screen showing sound"),
    ("editor",      G % 24,  "a marker pen"),
    ("fontshow",    G % 33,  "an open book — a specimen sheet"),
    ("forest",      "2d/Background Elements Remastered/bush1.png",
                             "foliage, and the only green thing here"),
    ("friend",      "draw:friend",
                             "drawn: the tulip mark itself, centre petal "
                             "in Workbench blue with big eyes and a "
                             "smile, outer petals up — waving. friend IS "
                             "the machine being friendly, so it wears "
                             "the machine's own face"),
    ("gamma9001",   G % 74,  "a box covered in buttons: a drum machine"),
    ("midicontrol", G % 66,  "a handheld with a control wheel on it"),
    ("files",       G % 145, "a briefcase: where the documents live"),
    ("midimon",     G % 38,  "a clipboard — a log of what arrived"),
    ("padtest",     G % 81,  "a gamepad"),
    ("pattern",     "draw:pattern",
                             "drawn: a piano roll — see draw_pattern"),
    ("player",      "draw:player",
                             "drawn: a play sign — see draw_player"),
    ("rack",        "draw:rack",
                             "drawn: three units — see draw_rack"),
    ("pixie",       G % 27,  "a paintbrush, and the ORANGE one — editor "
                             "carries the marker and paint the palette"),
    ("parallax",    "2d/Space Shooter Remastered/playerShip1_blue.png",
                             "the ship you fly"),
    ("pulse",       G % 105, "a flask: a demo, an experiment"),
    ("settings",    G % 8,   "a spanner, and the ORANGE one: there is no "
                             "cog in this set that is not white, and white "
                             "vanishes on the bar"),
    ("solitaire",   "2d/Boardgame Pack/Cards/cardSpadesA.png",
                             "the ace of spades, out of the game's own deck"),
    ("ssh",         "draw:terminal",
                             "drawn: a black rounded screen with a green "
                             ">_ — see draw_terminal above for why"),
    ("tb303",       G % 68,  "a small blue box with a screen and buttons"),
    ("tweens",      "2d/Animal Pack/Round (outline)/parrot.png",
                             "the parrot that runs the demo's ease races"),
    ("voices",      G % 83,  "a microphone — voices"),
    ("widgets",     G % 86,  "a pointer: the app is every control there is"),
    ("world",       G % 162, "a compass: the world, navigated"),
    ("cvbench",     G % 110, "a stethoscope: listening to both paths"),
    ("cvgate",      G % 76,  "a memory stick, which is mostly pins"),
    ("cvnote",      G % 108, "a flask: an experiment"),
    ("cvscope",     G % 111, "a microscope: looking at the jacks"),
    ("screenshare", "draw:onair", "a red screen, broadcasting: drawn"),
]


# The apps that moved to TULIP WORLD (worldapps/, published by the
# shorepine account through tools/world_publish.py). They are not in the
# atlas -- nothing ships them -- so each gets its icon as a PNG of its
# own (`--png`), which the publish script puts in the folder as icon.png:
# appicon's one path for an app that is not built in.
WORLD_PICKS = [
    ("acid",        "draw:smiley", "the acid house smiley, which the app is about"),
    ("xmas",        "draw:xmas", "a snowy tree with a star: drawn, since "
                             "the picks hold nothing wintry"),
    ("paint",       G % 31,  "a palette"),
    ("pipes",       "2d/Puzzle Pack 2/Pipes/Green/pipeGreen_01.png",
                             "a green pipe elbow, out of the game's own "
                             "pack — green so it reads on the grey bar"),
    ("rally",       G % 147, "a steering wheel"),
    ("space",       "2d/Space Shooter Remastered/ufoBlue.png",
                             "a saucer, so it is not the same ship as parallax"),
    ("tracker",     G % 88,  "a tape reel: a pattern, running"),
    ("amyload",     G % 94,  "a thermometer: the load, rising"),
    ("nodes",       G % 77,  "a card of chips wired together"),
    ("recycle",     G % 134, "a knife: the breakbeat slicer"),
    ("tempo",       G % 87,  "an hourglass"),
    ("textscale",   G % 57,  "a ruler: text measured"),
    ("track",       "2d/Racing Pack/Cars/car_red_1.png",
                             "the red car, out of the pack the track "
                             "demo races"),
]

# A SCREEN'S NAME IS NOT ALWAYS ITS MODULE'S. The launcher entry is
# `editor` (apps/editor.py, two lines, because ui.start() runs an app by
# importing it) while the screen it builds is called `edit` — and the bar
# keys an icon by `UIScreen.app`, which is the latter. Without this the
# editor is the one app in the list with a picture in the launcher and
# none in the bar.
ALIASES = {"edit": "editor"}

# What an app with no icon of its own gets. A FOLDER on purpose: it is
# what a third-party app will be when app folders arrive, so the default
# already says "an app that came from somewhere".
DEFAULT = (G % 36, "a folder — an app with no icon of its own")


def _icon(lib, art):
    """One pick as a 32px RGBA square."""
    if art in DRAWN:
        w, h, rgba = DRAWN[art]()
    else:
        path = os.path.join(lib, art)
        if not os.path.exists(path):
            sys.exit("gen_app_icons: no such art: %s" % path)
        w, h, rgba = read_png(path)
    # TRIM FIRST. Sheet art often sits in a padded box, and fitting
    # that box into the square makes the drawing smaller than its
    # neighbour's — the set then reads as random sizes rather than
    # as a set.
    w, h, rgba = trim(rgba, w, h)
    return fit(rgba, w, h, ICON)


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: gen_app_icons.py <kenney lib dir> "
                 "[--png <app> <out.png>]")
    lib = sys.argv[1]
    if len(sys.argv) == 5 and sys.argv[2] == "--png":
        picks = dict((n, a) for n, a, _w in PICKS + WORLD_PICKS)
        if sys.argv[3] not in picks:
            sys.exit("gen_app_icons: no icon picked for %s" % sys.argv[3])
        with open(sys.argv[4], "wb") as f:
            f.write(write_png(ICON, ICON, _icon(lib, picks[sys.argv[3]])))
        return

    cells = []
    for name, art, _why in PICKS + [("_default", DEFAULT[0], DEFAULT[1])]:
        cells.append((name, _icon(lib, art)))

    rows = (len(cells) + COLS - 1) // COLS
    aw, ah = COLS * ICON, rows * ICON
    atlas = bytearray(aw * ah * 4)
    for i, (_name, px) in enumerate(cells):
        cx, cy = (i % COLS) * ICON, (i // COLS) * ICON
        for y in range(ICON):
            d = ((cy + y) * aw + cx) * 4
            s = y * ICON * 4
            atlas[d:d + ICON * 4] = px[s:s + ICON * 4]
    png = write_png(aw, ah, bytes(atlas))

    print("# generated by tools/gen_app_icons.py — do not edit")
    print("#")
    print("# One 32px icon per shipped app, in ONE atlas: a sprite is an")
    print("# image plus a set_src rectangle, so this is one decode and one")
    print("# compositor object for the lot. python/appicon.py reads it.")
    print("#")
    print("# Art: Kenney (CC0), from assets/kenney-picks. TEMPORARY —")
    print("# stand-ins picked to read at 32px on the bar's light grey.")
    for name, art, why in PICKS:
        print("#   %-12s %s" % (name, why))
        print("#   %-12s   %s" % ("", art))
    print("ICON = %d" % ICON)
    print("COLS = %d" % COLS)
    index = {}
    for i, (name, _px) in enumerate(cells):
        index[name] = i
    for alias, target in ALIASES.items():
        index[alias] = index[target]
    print("INDEX = {")
    for name in sorted(index):
        print("    %r: %d," % (name, index[name]))
    print("}")
    print("ATLAS = %r" % png)
    sys.stderr.write("app icons: %d at %dpx, atlas %dx%d, %d B\n"
                     % (len(cells), ICON, aw, ah, len(png)))


main()
