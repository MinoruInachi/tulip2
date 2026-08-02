"""Headless test of fontshow's GLYPH TAB — `make test-fontshow-glyphs`.

A screenshot cannot show this: the whole failure mode the tab exists to
expose is a glyph that renders as '?', which looks exactly like a font
that has '?' there. So this asserts on what the app REPORTS it drew
(`fs.view`, the answer taskbar.layout() gives to the same problem —
surfer nodes cannot be walked from Python) against what
`Font.codepoints()` independently says the face carries.

It also covers the two things the tab gets wrong if nobody checks:
picking a face has to REBUILD the table, because a label bakes its face
when the node is made and set_text() cannot change it; and a row's
handler must tell a tap from a scroll, since surfer's scrollview steals a
gesture after 8px and a flick would otherwise open whatever it passed.
"""
import sys, surfer, ui
surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()
import fontshow

fs = [s for s in ui.apps() if s.name == "fontshow"][0].owner
fails = []
def check(what, ok, detail=""):
    if not ok: fails.append("%s %s" % (what, detail))
    print("%-52s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))

check("the glyph tab built", isinstance(fs.view, dict), str(fs.view))
first = fs.view["font"]
check("...and picked a face by default", bool(first), first)

names = [n for n, _m in fs.fonts]
for want in ("bigblue12", "ui16"):
    i = names.index(want)
    fs.want = i
    fs.frame()                                   # the tap ASKS; frame acts
    v = fs.view
    cps = surfer.font(want).codepoints()
    check("picking %s redraws the table" % want, v["font"] == want, str(v))
    check("...glyph count matches codepoints()", v["glyphs"] == len(cps),
          "%d vs %d" % (v["glyphs"], len(cps)))
    check("...starts at the first codepoint", v["first"] == cps[0],
          str(v["first"]))
    check("...and drew rows", v["drawn"] > 0, str(v["drawn"]))

# the point of the whole exercise: a mono face carries CP437 now
cps = surfer.font("bigblue12").codepoints()
for nm, cp in (("box ─ U+2500", 0x2500), ("block █ U+2588", 0x2588),
               ("shade ░ U+2591", 0x2591), ("eacute U+00E9", 0x00E9)):
    check("bigblue12 has %s" % nm, cp in cps)
ui16 = surfer.font("ui16").codepoints()
check("ui16 has Latin-1 but NOT box drawing",
      0x00E9 in ui16 and 0x2500 not in ui16)

# a tap that TRAVELS is a scroll, not a pick (surfer steals at 8px)
fs.want = fs.sel
h = fs._picker(3)
h(surfer.TOUCH_DOWN, 10, 10); h(surfer.TOUCH_UP, 10, 40)
check("a drag down the list does not pick", fs.want == fs.sel,
      "%d vs %d" % (fs.want, fs.sel))
h(surfer.TOUCH_DOWN, 10, 10); h(surfer.TOUCH_UP, 11, 12)
check("...but a tap does", fs.want == 3, str(fs.want))

print()
if fails:
    print("FAIL (%d)" % len(fails))
    for f in fails: print("  " + f)
    sys.exit(1)
print("FONTSHOW GLYPH TAB OK")
