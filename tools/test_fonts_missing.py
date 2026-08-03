"""A saved font that no longer exists must not brick the boot —
`make test-fonts-missing`.

THE BUG THIS IS FOR was found on the bench, not here, and that is the
point of writing it down. A P4X had `FONT_MONO = 'mono16g'` in its
settings from before the font cull removed that face. The file parsed
perfectly, so prefs.py's "a broken file is reported and ignored" never
fired; boot got as far as `surfer.font(ui.FONT_MONO)` in tulip.py's
console setup and raised `ValueError: no such font` — three lines BEFORE
the console it was configuring existed. So the traceback went out of the
serial port and the panel stayed black.

Nothing was wrong with the firmware. The machine had remembered a name.

Two things are asserted, and the second is the one that would be easy to
get wrong: a bad face falls back, and the MONO slot falls back to a
MONO face. A textgrid sizes its cell from 'M' and surfer refuses to
build one from a proportional face, so "fall back to ui12" would trade
this crash for the next one.
"""
import sys

import surfer

import prefs
import ui

surfer.init(ui.W, ui.H)

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-56s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


have = surfer.fonts()
mono = surfer.fonts(True)
check("this build has fonts at all", len(have) > 4 and len(mono) > 0,
      "%d / %d" % (len(have), len(mono)))
check("...and the name off the bench really is gone",
      "mono16g" not in have)

# exactly what the board had
ui.FONT_SMALL, ui.FONT_MID = "ui12", "ui16"
ui.FONT_BIG, ui.FONT_MONO = "ui28", "mono16g"
notes = ui.check_fonts()
check("a saved font that is gone is replaced", ui.FONT_MONO in mono,
      ui.FONT_MONO)
check("...with the DEFAULT where the default exists",
      ui.FONT_MONO == prefs.DEFAULTS["font_mono"], ui.FONT_MONO)
check("...and it says so, on the one stream that exists that early",
      any("mono16g" in n for n in notes), str(notes))
check("...leaving the faces that were fine alone",
      (ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG) == ("ui12", "ui16", "ui28"),
      str((ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG)))

# THE MONO SLOT MUST NOT TAKE A PROPORTIONAL FACE. surfer refuses to
# build a textgrid from one, so this is the difference between a fix and
# a different crash one line later.
ui.FONT_MONO = "nosuchfont"
ui.check_fonts()
check("the mono slot lands on a MONOSPACE face", ui.FONT_MONO in mono,
      ui.FONT_MONO)
g = surfer.textgrid(10, 2, surfer.rgb(255, 255, 255), 0, ui.FONT_MONO)
check("...and a textgrid can actually be built from it", g is not None)

# the proportional slots, and a face that is fine stays put
ui.FONT_SMALL = "nosuchfont"
ui.check_fonts()
check("a proportional slot falls back too", ui.FONT_SMALL in have,
      ui.FONT_SMALL)
ui.FONT_BIG = "ui28"
ui.check_fonts()
check("a good face is never touched", ui.FONT_BIG == "ui28", ui.FONT_BIG)

# ...and the whole point: the call that used to raise now does not
try:
    cell = surfer.font(ui.FONT_MONO)
    ok = cell.cell_w > 0 and cell.cell_h > 0
except Exception as e:                                  # noqa: BLE001
    ok = False
    print("  raised:", e)
check("surfer.font() on the repaired name succeeds", ok)

print()
print("FAIL" if fails else "MISSING-FONT FALLBACK OK")
sys.exit(1 if fails else 0)
