"""Headless test of the VT terminal's parser — the half ssh depends on.

Run by `make test-vt`. Everything here is asserted against the SHADOW
buffer (`term.ch`), which is the truth the grid is a projection of, so a
failure names the cell that is wrong rather than leaving somebody to
squint at a screenshot.

WHAT MAKES THIS WORTH ITS OWN TARGET is that a terminal fails in a way
that still looks like text. A dropped `CSI G` does not draw an error or
a blank — it draws the same words with the gaps closed up, which reads
as a font problem, and that is precisely how the bug that prompted this
file was reported. The literals below are REAL WIRE DATA, captured off
Claude Code through a pty at 102x24, so what is under test is what a
current TUI actually emits rather than what this module's author guessed
it would.

Prints OK or FAIL and exits non-zero on failure.
"""
import sys

import surfer

surfer.init(1024, 600)

import vt

fails = []


def check(what, got, want):
    ok = got == want
    if not ok:
        fails.append("%s:\n    got  %r\n    want %r" % (what, got, want))
    print("%-46s %s" % (what, "ok" if ok else "FAIL"))


def term(cols=40, rows=8):
    """A terminal sized in CELLS rather than pixels, so the assertions
    below can be written as strings of a known width."""
    f = surfer.font("mono16")
    return vt.Terminal(cols * f.cell_w, rows * f.cell_h)


def row(t, r):
    return "".join(t.ch[r]).rstrip()


def rows(t, n=None):
    return [row(t, r) for r in range(n if n is not None else t.rows)]


# ---------------------------------------------------------------- CHA
# The bug this whole file exists for. Claude Code does not write the
# spaces between words: it writes a word and jumps to the next column.
# A captured second of it carried 73 of these against ONE cursor-forward,
# so dropping them closes every gap on the line.
t = term()
t.write("\x1b[2GQuick\x1b[8Gsafety\x1b[15Gcheck:\x1b[22GIs\x1b[25Gthis")
# One blank between each pair, because the columns say so: `check:` is
# written from index 14 and occupies 14..19, and `CSI 22G` lands on
# index 21, leaving exactly index 20 untouched. Dropping the CHAs
# instead gives `Quicksafetycheck:Isthis`, which is the reported bug.
check("CHA places words, gaps intact",
      row(t, 0), " Quick safety check: Is this")

t = term()
t.write("abcdef\x1b[1Gxy")
check("CHA is 1-based and absolute", row(t, 0), "xycdef")

t = term()
t.write("\x1b[999G")
check("CHA past the margin clamps", t.col, t.cols - 1)

t = term()
t.write("abc\x1b[`x")               # HPA, the other spelling
check("HPA is CHA", row(t, 0), "xbc")

# ---------------------------------------------------------------- VPA
t = term()
t.write("\x1b[3dhello")
check("VPA picks the row", (rows(t)[2], t.row), ("hello", 2))

# ------------------------------------------------------- ECH/ICH/DCH
t = term()
t.write("abcdefgh\x1b[3G\x1b[2X")
check("ECH blanks without moving", (row(t, 0), t.col), ("ab  efgh", 2))

t = term()
t.write("abcdef\x1b[3G\x1b[2@")
check("ICH opens a gap", row(t, 0), "ab  cdef")

t = term()
t.write("abcdef\x1b[3G\x1b[2P")
check("DCH closes one", row(t, 0), "abef")

t = term(6, 4)
t.write("abcdef\x1b[1G\x1b[3@")
check("ICH pushes past the margin", row(t, 0), "   abc")

# ------------------------------------------------------------- IL/DL
t = term(10, 5)
t.write("one\r\ntwo\r\nthree")
t.write("\x1b[2;1H\x1b[L")
check("IL opens a line", rows(t, 4), ["one", "", "two", "three"])

t = term(10, 5)
t.write("one\r\ntwo\r\nthree")
t.write("\x1b[2;1H\x1b[M")
check("DL closes one", rows(t, 4), ["one", "three", "", ""])

# IL is confined to the scroll region, which is what keeps a program's
# status line where it put it while a transcript scrolls above.
t = term(10, 6)
t.write("a\r\nb\r\nc\r\nd\r\ne")
t.write("\x1b[1;3r\x1b[5;1H\x1b[L")
check("IL outside the region does nothing", rows(t, 5),
      ["a", "b", "c", "d", "e"])

# ---------------------------------------------------------- SU and SD
t = term(10, 4)
t.write("a\r\nb\r\nc")
t.write("\x1b[2S")
check("SU scrolls the region", rows(t, 3), ["c", "", ""])

# ------------------------------------------------- cursor save/restore
t = term()
t.write("\x1b[3;5H\x1b7\x1b[1;1Habc\x1b8Z")
check("DECSC/DECRC put the cursor back", (row(t, 0), row(t, 2)),
      ("abc", "    Z"))

t = term()
t.write("\x1b[2;3H\x1b[s\x1b[8;1H\x1b[uQ")
check("CSI s/u is the same pair", row(t, 1), "  Q")

# ----------------------------------------------------------- alt screen
# Without this a full-screen program never goes away: it paints over the
# shell and, on exit, the terminal is left holding its last frame.
t = term(10, 4)
t.write("shell prompt here\r\n")
t.write("\x1b[?1049h")
check("alt screen starts blank", rows(t, 2), ["", ""])
t.write("TUI")
t.write("\x1b[?1049l")
check("leaving it restores the shell", row(t, 0), "shell prom")

# ------------------------------------------------------------- queries
# A program may WAIT on these before it draws anything.
t = term()
said = []
t.reply = said.append
t.write("\x1b[c")
check("DA is answered", said, ["\x1b[?1;2c"])
said.clear()
t.write("\x1b[4;7H\x1b[6n")
check("DSR reports 1-based row;col", said, ["\x1b[4;7R"])

t = term()
t.write("\x1b[c")                   # no reply channel: must not raise
check("a query with nowhere to answer is dropped", row(t, 0), "")

# -------------------------------------------------------------- OSC
# `ESC ] 0 ; <title> BEL` carries a PATH. The old flat 32-character
# runaway cap dropped it partway and printed the rest — the path and the
# BEL — as ordinary text, so setting the window title littered the screen.
t = term()
t.write("\x1b]0;/Users/bwhitman/outside/tulip2/some/deep/path\x07ok")
check("a long OSC leaves no litter", row(t, 0), "ok")

t = term()
t.write("\x1b]0;title\x1b\\ok")
check("OSC terminated by ST", row(t, 0), "ok")

# A genuine runaway still has to be given up on, or one lost terminator
# swallows the rest of the session. What is asserted is the RECOVERY —
# the abandoned bytes land on screen as text, which is unavoidable and
# not the point; what matters is that the parser is listening again.
t = term()
t.write("\x1b]0;" + "x" * 600 + "\x07")
check("a runaway OSC is abandoned", t._esc, "")
t.write("\x1b[2J\x1b[1;1Hdone")
check("...and the terminal still parses", row(t, 0), "done")

# ------------------------------------------------------ split sequences
# The whole reason this is a stream parser: ssh splits wherever it likes.
t = term()
for piece in ("\x1b", "[", "2", "G", "hi", "\x1b[6", "Gthere"):
    t.write(piece)
check("a sequence split across writes", row(t, 0), " hi  there")

# ----------------------------------------------------------- UTF-8
# A box-drawing character is three bytes and a TUI is thousands of them,
# so an ssh read landing mid-character is a matter of time. Decoding per
# packet turns the two halves into two replacement marks — a wrong glyph
# AND a column count that is out by one for the rest of the line.
d = vt.Utf8()
line = "─┐ ok".encode("utf-8")
out = "".join(d.feed(line[i:i + 1]) for i in range(len(line)))
check("UTF-8 one byte at a time", out, "─┐ ok")
check("nothing held back at the end", d.tail, b"")

d = vt.Utf8()
check("a lone lead byte emits nothing", d.feed(b"\xe2"), "")
check("...and the rest completes it", d.feed(b"\x94\x80"), "─")

d = vt.Utf8()
check("ASCII is never held", d.feed(b"plain"), "plain")

d = vt.Utf8()
four = "\U0001F525".encode("utf-8")
check("a 4-byte lead is held whole", d.feed(four[:3]), "")
check("...and completes", d.feed(four[3:]), "\U0001F525")

# ------------------------------------------------- the face's own gaps
# What a face cannot draw must become a lookalike rather than '?'. Which
# entries apply depends on the bake, so this asserts the RULE — nothing
# in the table survives as its original codepoint unless the face really
# carries it — rather than a list that would go stale on the next bake.
t = term()
f = surfer.font("mono16")
carried = set(f.codepoints())
missing = [chr(cp) for cp, _, _ in vt._TUI_SUBST if cp not in carried]
t.write("".join(missing))
drawn = row(t, 0)
check("nothing the face lacks is drawn as itself",
      [c for c in drawn if ord(c) not in carried], [])
check("...and every one of them drew something", len(drawn), len(missing))

# The quadrant blocks are what the Claude Code logo is built from, and
# CP437 has none of them — so on a CP437 face they must degrade, and on
# a face that carries them they must be left alone.
t = term()
t.write("\u2598\u259b\u259c\u259d")
check("quadrant blocks are never '?'", "?" in row(t, 0), False)

# ------------------------------------------- ...and the RULE under the table
# The table is hand-kept and a hand-kept list always lags: the first cut
# named five of the spinner asterisks and Claude Code cycles through
# eleven, so the other six came back as '?' and the report was "still
# some ? marks". This checks the RANGE rule catches what no entry names.
# Written THROUGH the terminal, because the degradation is lazy and
# reading the table alone measures the wrong thing.
TUI = ("\u2026\u2014\u2013\u2018\u2019\u201c\u201d\xb7\u2022"
       "\u2193\u2191\u2192\u2190"
       "\u273b\u273d\u2733\u2736\u2722\u2743\u2734\u2735\u2737\u2738\u2739"
       "\u23bf\u23fa\u23f5\u25cf\u25cb\u25b6\u25c0\u2713\u2714\u2717\u2718"
       "\u276f\u276e\xab\xbb\u26a0\u2588\u2580\u2584\u258c\u2590"
       "\u2596\u2597\u2598\u2599\u259a\u259b\u259c\u259d\u259e\u259f"
       "\u250c\u2510\u2514\u2518\u2500\u2502\u256d\u256e\u256f\u2570"
       "\u2501\u2503\u2015\u2212\xd7"
       "\u2605\u2606\u25aa\u25ab\u25a0\u25a1\u2261\u2318\u21b5\u23ce"
       "\u21b3\u2937\u2ba1\u2b07\u21e2")
undrawable = []
for ch in TUI:
    tt = term()
    tt.write(ch)
    if ord(tt.ch[0][0]) not in carried:
        undrawable.append("U+%04X" % ord(ch))
    tt.close()
check("no TUI character reaches the glass undrawable", undrawable, [])

# ...ON EVERY MONO FACE, not just the house one. The goal is that a TUI
# reads on ANY fixed-width face the build ships, and mono16 is the least
# interesting of the twelve because it is the one that carries the most
# — the CP437 ROM faces are where a substitution actually has to work.
# This was mono16-only until a throwaway harness forgot to pass `font=`
# to Terminal and appeared to find eleven broken faces; the finding was
# spurious, the GAP IN COVERAGE WAS REAL.
bad_face = []
for face in surfer.fonts(True):
    ff = surfer.font(face)
    car = set(ff.codepoints())
    for ch in TUI:
        tt = vt.Terminal(24 * ff.cell_w, 3 * ff.cell_h, font=face)
        tt.write(ch)
        got = tt.ch[0][0]
        tt.close()
        if ord(got) not in car:
            bad_face.append("%s U+%04X" % (face, ord(ch)))
            break
check("...on every mono face the build ships", bad_face, [])

# BRAILLE IS A SPINNER, not a writing system, in this context: half the
# CLI world animates with ⠋⠙⠹⠸ and Claude Code puts one in its window
# title. It sat in the gap between the dingbats and the supplemental
# arrows, so it would have been a '?' the first time a program drew one
# on the SCREEN rather than into the title bar.
t = term()
t.write("⠋⠙⠹⠸⠼⠴⠦⠧")
check("braille spinners degrade", [c for c in row(t, 0)
                                   if ord(c) not in carried], [])

# ...AND WHAT IS STILL UNDRAWABLE IS REPORTABLE. A '?' on screen is
# indistinguishable from a question mark in the program's own prose, so
# a screenshot cannot say which character failed and the reader's font
# is half the answer. Two rounds of "still ? marks" went by with the
# character never identified; vt.unknown() names it.
vt._unknown.clear()
t = term()
t.write("plain ascii is never unknown")
check("nothing ordinary is reported", vt.unknown(), [])
t.write("Жἀ")               # Cyrillic Zhe, Greek extended
check("...but a character with no home is", vt.unknown(),
      ["0x416", "0x1f00"])
vt._unknown.clear()

# ------------------------------------------ what actually reached the GLASS
# EVERY CHECK ABOVE READS THE SHADOW, AND THE SHADOW CANNOT SEE THIS.
# `t.ch[r][c]` is what vt.py DECIDED to draw; whether surfer could draw
# it is a different question, and the two disagreed for months. A face
# whose baked glyph table is not sorted by codepoint fails
# `surf_font_glyph`'s binary search, so `font.codepoints()` lists a
# glyph that then renders as '?' — the face LIES, vt.py believes it, and
# no amount of shadow-reading notices. Reported as em dashes and curly
# quotes coming out as '?' over ssh; found by comparing pixels.
#
# So this reads the framebuffer and compares each cell against a known
# '?' drawn in cell 0. It is the only check here that would have caught
# it, and it guards the sortedness invariant from the consumer's side.
def cell_ink(col, cw, ch):
    out = []
    for y in range(ch):
        for x in range(cw):
            r, g, b = surfer.fb_read(col * cw + x, y, 1, 1)[:3]
            out.append(1 if (r + g + b) > 180 else 0)
    return tuple(out)


PIXEL_TEST = "—–…‘’“”♪♫†•·✓▘⚠→×"
fell_through = []
for face in surfer.fonts(True):
    ff = surfer.font(face)
    cw, chh = ff.cell_w, ff.cell_h
    tt = vt.Terminal((len(PIXEL_TEST) + 2) * cw, 3 * chh, font=face)
    tt.write("?" + PIXEL_TEST)
    surfer.tick()
    q = cell_ink(0, cw, chh)
    for i, c in enumerate(PIXEL_TEST):
        if cell_ink(i + 1, cw, chh) == q:
            fell_through.append("%s U+%04X" % (face, ord(c)))
    tt.close()
check("nothing falls through to '?' ON THE GLASS", fell_through, [])

# A ZERO-WIDTH CHARACTER COSTS NO CELL. Substituting a space would push
# the rest of the line right by one and undo the column agreement this
# whole module exists to keep \u2014 the remote's wcwidth counted zero.
t = term()
t.write("a\u200b\ufeff\u2060b")
check("zero-width characters are dropped, not spaced", row(t, 0), "ab")

t = term()
t.write("a\u2009b\u202fc")
check("...but a thin space really is a space", row(t, 0), "a b c")

# The gate has to sit at U+00A0 rather than at the lowest table entry:
# with every entry carried by this face the threshold rose above `\xd7`
# and the thin spaces, so they never reached the special path at all.
# That is exactly what let them through after the table was widened.
check("the gate is U+00A0, not the table's minimum", term()._hi, "\xa0")

# ------------------------------------------------------ a real capture
# Straight off the wire: Claude Code's own trust prompt at 102 columns.
# It exercises CHA, SGR-256, bold, and the box rule all at once.
t = term(102, 6)
t.write("\x1b[38;5;220m\x1b[1mAccessing\x1b[12Gworkspace:\x1b[22m\x1b[39m\r\n")
t.write("\x1b[2GQuick\x1b[8Gsafety\x1b[15Gcheck:\x1b[22GIs\x1b[25Gthis"
        "\x1b[30Ga\x1b[32Gproject\x1b[40Gyou\x1b[44Gcreated")
check("the captured banner reads as words",
      row(t, 0), "Accessing  workspace:")
check("...and so does the prompt", row(t, 1),
      " Quick safety check: Is this a project you created")

print()
if fails:
    print("FAILED:")
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("OK")
