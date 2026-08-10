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


# art values that are drawn rather than read; the loop dispatches on the
# prefix so a pick and a drawing sit in the same list.
DRAWN = {"draw:terminal": draw_terminal}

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
    ("friend",      G % 65,  "a phone: a conversation, not a program"),
    ("gamma9001",   G % 74,  "a box covered in buttons: a drum machine"),
    ("midicontrol", G % 66,  "a handheld with a control wheel on it"),
    ("files",       G % 145, "a briefcase: where the documents live"),
    ("midimon",     G % 38,  "a clipboard — a log of what arrived"),
    ("padtest",     G % 81,  "a gamepad"),
    ("paint",       G % 31,  "a palette"),
    ("pixie",       G % 27,  "a paintbrush, and the ORANGE one — editor "
                             "carries the marker and paint the palette"),
    ("parallax",    "2d/Space Shooter Remastered/playerShip1_blue.png",
                             "the ship you fly"),
    ("pulse",       G % 105, "a flask: a demo, an experiment"),
    ("rally",       G % 147, "a steering wheel"),
    ("settings",    G % 8,   "a spanner, and the ORANGE one: there is no "
                             "cog in this set that is not white, and white "
                             "vanishes on the bar"),
    ("solitaire",   "2d/Boardgame Pack/Cards/cardSpadesA.png",
                             "the ace of spades, out of the game's own deck"),
    ("space",       "2d/Space Shooter Remastered/ufoBlue.png",
                             "a saucer, so it is not the same ship as parallax"),
    ("ssh",         "draw:terminal",
                             "drawn: a black rounded screen with a green "
                             ">_ — see draw_terminal above for why"),
    ("tb303",       G % 68,  "a small blue box with a screen and buttons"),
    ("tracker",     G % 88,  "a tape reel: a pattern, running"),
    ("voices",      G % 83,  "a microphone — voices"),
    ("widgets",     G % 86,  "a pointer: the app is every control there is"),
    ("world",       G % 162, "a compass: the world, navigated"),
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


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: gen_app_icons.py <kenney lib dir>")
    lib = sys.argv[1]

    cells = []
    for name, art, _why in PICKS + [("_default", DEFAULT[0], DEFAULT[1])]:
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
        cells.append((name, fit(rgba, w, h, ICON)))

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
    print("# Art: Kenney (CC0), from surfer/assets/kenney/lib. TEMPORARY —")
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
