"""Headless test of emoji — `make test-emoji`.

A screenshot is nearly useless here, which is why this exists. The whole
feature is "a codepoint no text face carries comes back as a picture",
and every way it goes wrong still LOOKS like something:

  - the wrong atlas draws a plausible piece of a letter
  - a wide glyph clipped to one cell is a convincing narrow picture
  - a row that advances one cell per codepoint eats the character after
    an emoji, which reads as a typo in the app rather than a bug in the
    grid
  - and a name that is not in the set drawing SOMETHING would be worst
    of all, because nothing downstream could tell

So this asserts on codepoints and cells, and drives the sheet's taps
through surfer's own touch queue — a handler on the picture's label
instead of the row's group looks identical in a picture and is dead
everywhere the name is.
"""
import sys

import surfer

import ui

H_APP = ui.APP_H

surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    sys.stdout.write("%-54s %s%s\n" % (what, "ok" if ok else "FAIL",
                                       "" if ok else "  " + detail))


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    surfer.tick()
    ui.tick()


# ---- the set itself ------------------------------------------------------
names = surfer.emoji()
check("the set has names", len(names) > 200, str(len(names)))
check("...sorted, so a lookup can bisect", names == sorted(names))

fire = surfer.emoji("fire")
check("a name gives one CHARACTER", fire is not None and len(fire) == 1,
      repr(fire))
check("...which is the codepoint it should be", ord(fire) == 0x1F525,
      hex(ord(fire)))
check("...and concatenates like any other string",
      len("build " + fire) == 7)

# the escape is the same glyph — this is the claim the app's docstring
# makes, and it is only true because these builds have unicode strings
check("the \\U escape is the same character", "\U0001F525" == fire)

check("orange_square is in the set", surfer.emoji("orange_square") is not None)
check("an unknown name is None, not a placeholder",
      surfer.emoji("definitely_not_an_emoji") is None)

# ---- an emoji set is not a FONT ------------------------------------------
fonts = surfer.fonts()
check("emoji sets are not offered as faces",
      not [f for f in fonts if f.startswith("emoji")], str(fonts[:3]))
try:
    surfer.textgrid(10, 2, 0xffff, 0, "emoji16")
    check("a textgrid refuses an emoji set", False, "it was accepted")
except ValueError as e:
    check("a textgrid refuses an emoji set", True)

# ---- it actually reaches the SCREEN, out of the right atlas ----------
#
# The grid is the path that fails silently, and Python cannot read a cell
# back — so this reads the FRAMEBUFFER, which is the only thing that
# proves the picture arrived rather than that a call returned. Two cells
# per emoji is not a convention here: it is the only way a square picture
# fits mono16's 10x19 cell.
# the cell comes from the FACE, never written down — tracker's rule, and
# for its reason: the house mono font is a preference
mf = surfer.font(ui.FONT_MONO)
cw, ch = mf.cell_w, mf.cell_h
g = surfer.textgrid(20, 2, 0xffff, 0, ui.FONT_MONO)
g.x_pos, g.y_pos = 0, 0
surfer.screen().add(g)
g.set_row(0, "A" + surfer.emoji("red_circle") + "B")
surfer.tick()


def ink(x, y):
    """One framebuffer pixel as (r, g, b). fb_read hands back RGB888 —
    it is the PORTABLE screenshot path, so it has already undone the
    framebuffer's own 565 packing."""
    b = surfer.fb_read(x, y, 1, 1)
    return (b[0], b[1], b[2])


# the emoji sits in cells 1..2, so its own colour must appear PAST the
# right edge of cell 1 — that is the whole double-width claim
mid_y = ch // 2
red_in_2 = [x for x in range(2 * cw, 3 * cw)
            if ink(x, mid_y)[0] > 150 and ink(x, mid_y)[1] < 110]
check("the emoji reaches pixels in its SECOND cell", bool(red_in_2),
      "none of %d..%d" % (2 * cw, 3 * cw))

# ...and it is the picture's own red, not the cell's white foreground
check("...in the picture's colour, not the cell's fg",
      bool(red_in_2) and all(ink(x, mid_y)[1] < 110 for x in red_in_2))

# the character after it is not eaten: cell 3 has ink (the 'B')
b_ink = any(sum(ink(x, y)) > 200
            for x in range(3 * cw, 4 * cw) for y in range(ch))
check("...and the next character still lands after it", b_ink)

g.destroy()

# ---- the app -------------------------------------------------------------
# THE SHEET IS A TAB OF `fontshow` NOW, not an app of its own. It always
# was the same question fontshow asks — which pictures this machine can
# draw, and which faces — and two names in the launcher for one specimen
# sheet was the accident.
import fontshow as _fontshow        # noqa: E402  (needs the screen up first)

app = [s for s in ui.apps() if s.name == "fontshow"][0].owner
# ...and the emoji tab is the one under test. Set rather than tapped
# because the STRIP is test-fontshow's business; what this file is for
# is what the page does once it is up.
app.tabs.value = 2
app.frame()
check("the app built", len(app.e_names) == len(names), str(len(app.e_names)))

# TYPED, through surfer's own key queue — not by setting .text.
#
# This is the check that was missing and it cost a bug report. A
# textinput has no keyboard of its own; the app must drain surfer.keys()
# and feed it. Assigning .text drives the filter perfectly while the
# field is completely dead to a human, so a test that assigns is a test
# that passes on a broken app.
def type_in(s):
    for ch in s:
        surfer._key(surfer.KEY_TEXT, ch, False)
    surfer.tick()
    ui.tick()
    app.frame()


type_in("square")
check("the box takes TYPED keys", app.e_q.text == "square", repr(app.e_q.text))
check("...and the filter follows them", 0 < len(app.e_shown) < len(names),
      str(len(app.e_shown)))
check("...to names that contain it",
      all("square" in n for n in app.e_shown))

for _ in range(len("square")):
    surfer._key(surfer.KEY_BACKSPACE, "", False)
surfer.tick()
ui.tick()
app.frame()
check("clearing the box restores the set",
      app.e_q.text == "" and len(app.e_shown) == len(names),
      "%r %d" % (app.e_q.text, len(app.e_shown)))

# paging is clamped at both ends rather than running off
app.e_want_page = -5
app.frame()
check("paging back past the first page stops there", app.e_page == 0)
app.e_want_page = 9999
app.frame()
last = app.e_page
app.e_want_page = last + 1
app.frame()
check("...and forward past the last", app.e_page == last, str(app.e_page))

app.e_want_page = 0
app.frame()

# A REAL TAP, through the dispatch. The first cell is at (16, SHEET_Y)
# and the group is CELL_W-6 x CELL_H-6, so a point well inside it is a
# hit on the group and not on either label.
want = app.e_shown[0]
tap(16 + 30, _fontshow.PAGE_Y + _fontshow.E_SHEET_Y + 20)
check("a tap on a sheet cell picks that emoji", app.e_picked == want,
      "%r wanted %r" % (app.e_picked, want))
check("...and the readout says how to write it",
      'surfer.emoji("%s")' % want in app.e_pick_text, app.e_pick_text)

# ---- the specimen popup -------------------------------------------------
#
# A tap also opens it, so everything below has to close it first — which
# is itself the check that a tap anywhere off the panel dismisses it.
check("a tap opens the specimen", app.e_pop_open)
check("...titled with the codepoint",
      ("U+%04X" % ord(surfer.emoji(want))) in app.e_spec_title_text,
      app.e_spec_title_text)
check("...showing every fixed-width face",
      set(app.e_spec_mono) == set(surfer.fonts(True)),
      "%d of %d" % (len(app.e_spec_mono), len(surfer.fonts(True))))
check("...smallest cell first, and it is an 8px one",
      surfer.font(app.e_spec_mono[0]).cell_h == 8,
      "%s is %dpx" % (app.e_spec_mono[0], surfer.font(app.e_spec_mono[0]).cell_h))
check("...up to the largest face the build has",
      surfer.font(app.e_spec_prop[-1]).cell_h ==
      max(surfer.font(f).cell_h for f in surfer.fonts()),
      app.e_spec_prop[-1])
check("...one specimen node per face",
      len(app.e_spec_grids) == len(app.e_spec_mono) and
      len(app.e_spec_labels) == len(app.e_spec_prop))

# a key closes it rather than typing into the box behind it
before = app.e_q.text
surfer._key(surfer.KEY_TEXT, "z", False)
surfer.tick()
ui.tick()
app.frame()
check("a key closes the specimen", not app.e_pop_open)
check("...without typing into the box behind it", app.e_q.text == before,
      repr(app.e_q.text))

# ...and a tap anywhere off the panel closes it too
app.e_want_pick = 0
app.frame()
check("re-opened", app.e_pop_open)
tap(4, H_APP - 4)
check("a tap off the panel closes it", not app.e_pop_open)

# the tap must land anywhere in the cell, including on the NAME under the
# picture — a handler on the picture alone leaves that half dead
app.e_picked = None
tap(16 + 30, _fontshow.PAGE_Y + _fontshow.E_SHEET_Y + 45)
check("a tap works on the name under the picture", app.e_picked == want,
      repr(app.e_picked))
app.e_want_close = True
app.frame()

print("")
if fails:
    print("EMOJI FAILED:")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("EMOJI OK")
