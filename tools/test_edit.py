"""Headless test of the editor chain: keys -> pye -> VT -> textgrid -> disk.

Run by `make test-edit`. It drives pye through the same io_device the real
keyboard uses, only with a scripted keystroke source instead of surfer's
queue, so everything downstream — the escape-sequence parser, the scroll
region, the save path — is the code that ships.

Prints OK or FAIL and exits non-zero on failure.
"""
import os
import sys

import surfer

import edit
import vt
from tulip_pye import pye_edit

OUT = "/tmp/tulip2_edit_test"
FILE = OUT + "/test.txt"

fails = []


def check(what, got, want):
    if got != want:
        fails.append("%s: got %r want %r" % (what, got, want))
    print("%-28s %s" % (what, "ok" if got == want else "FAIL"))


def run(script, args):
    """Feed `script` to pye and let it write to disk.

    pye_edit is a GENERATOR now (see its docstring): the host drives it a
    frame at a time instead of it owning the loop. This drives it exactly
    the way the editor app does, so the frame-driven path is the one
    under test rather than a blocking one nothing ships any more."""
    term = vt.Terminal()
    io = edit._TulipIO(term)
    left = list(script)

    slow = [False]

    def collect():
        # Deliver a key every OTHER call, so rd() genuinely runs dry and
        # YIELDS in between. Feeding one every time means the whole
        # session runs inside a single next() and the suspend/resume this
        # test exists to cover never happens.
        slow[0] = not slow[0]
        if slow[0]:
            return
        if not left:
            # NEVER feed a filler ^Q here. This used to, on the theory
            # that it would end a session a wrong assumption had left
            # running — and it does the opposite: a modified buffer
            # answers ^Q with "File changed! Quit (y/N/f)?", and inside
            # that prompt ^Q means CANCEL, so the two spin against each
            # other forever. On a desktop that is a live SDL window
            # flickering a prompt too fast to read and refusing to close.
            # Fail here instead; edit_session has always done this.
            raise SystemExit("script exhausted; the editor never quit")
        io.pending += left.pop(0)

    io._collect = collect
    gen = pye_edit(args, tab_size=4, undo=50, io_device=io)
    try:
        for _ in range(20000):       # bounded: a stuck editor FAILS
            try:
                next(gen)
            except StopIteration:
                break
            io.term.draw_cursor()
            surfer.tick()
        else:
            raise AssertionError("editor never finished")
    finally:
        gen.close()
        term.close()
    return term


surfer.init(1024, 600)
try:
    os.mkdir(OUT)
except OSError:
    pass
os.chdir(OUT)
# Start from a KNOWN directory. Leftovers from a previous run are not
# harmless here: a file that already exists turns a Save As into pye's
# "The file exists! Overwrite (y/N)?" — a prompt the script does not
# answer — so the suite passed or hung depending on whether it had been
# run before. Directories are left alone; `many` is built on demand.
for _n in os.listdir("."):
    try:
        os.remove(_n)
    except OSError:
        pass                     # a directory: keep it

# ---- 1. the terminal itself, on the sequences pye actually emits
t = vt.Terminal()
t.write("\x1b[2;3Hhello")                       # CUP
check("CUP + text", "".join(t.ch[1]).rstrip(), "  hello")
t.write("\x1b[2;5H\x1b[0K")                     # erase to end of line
check("erase to eol", "".join(t.ch[1]).rstrip(), "  he")
t.close()
t = vt.Terminal()                               # fresh: the scroll test
t.write("\x1b[1;4r")                            # scroll region rows 1..4
for i, c in enumerate("ABCD"):
    t.write("\x1b[%d;1H%s" % (i + 1, c))
t.write("\x1b[6;1HKEEP")                        # outside the region
t.write("\x1b[4;1H\n")                          # LF at the region bottom
check("region scrolled", ["".join(t.ch[r]).rstrip() for r in (0, 1, 2)],
      ["B", "C", "D"])
check("row outside held", "".join(t.ch[5]).rstrip(), "KEEP")
t.write("\x1b[1;37;44mX")                       # SGR: white on blue
check("SGR bg applied", t.cbg[t.row][t.col - 1] != t.bg_default, True)
t.close()

# ---- 2. keys map to the sequences pye's KEYMAP expects
check("up arrow", vt.key_bytes(surfer.KEY_UP, "", False), "\x1b[A")
check("home", vt.key_bytes(surfer.KEY_HOME, "", False), "\x1b[H")
check("backspace", vt.key_bytes(surfer.KEY_BACKSPACE, "", False), "\x7f")
check("shift-up (select)", vt.key_bytes(surfer.KEY_UP, "", True), "\x1b[1;2A")
check("plain text", vt.key_bytes(surfer.KEY_TEXT, "k", False), "k")

# ---- 2a. the MODIFIED keys, which is the whole of ctrl+Del and friends
#
# EVERY CHORD IS CHECKED AGAINST pye's OWN KEYMAP rather than against a
# second copy of the sequence written out here. Writing the string twice
# proves the table agrees with the test and nothing else — and the bug
# this exists to catch is precisely a sequence that no KEYMAP entry
# matches, which pye does not report: it fails to match and then reads
# the tail as typed text, so a wrong `\x1b[1;5H` puts `[1;5H` in the
# document. Anything unmapped is dead input with no error anywhere.
import tulip_pye as _pye

for (kind, mods), seq in vt._CHORD.items():
    check("chord %d/%d is in pye's KEYMAP" % (kind, mods),
          seq in _pye.Editor.KEYMAP, True)

check("ctrl-del is DEL_WORD",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_DELETE, "", False, True)],
      _pye.KEY_DEL_WORD)
check("shift-del is DEL_LINE",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_DELETE, "", True, False)],
      _pye.KEY_DEL_LINE)
check("ctrl-left is WORD_LEFT",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_LEFT, "", False, True)],
      _pye.KEY_WORD_LEFT)
check("ctrl-home is FIRST",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_HOME, "", False, True)],
      _pye.KEY_FIRST)
check("shift-tab is BACKTAB",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_TEXT, "\t", True)],
      _pye.KEY_BACKTAB)
# ...and a plain Tab still indents rather than un-indenting
check("plain tab is TAB",
      _pye.Editor.KEYMAP[vt.key_bytes(surfer.KEY_TEXT, "\t", False)],
      _pye.KEY_TAB)
# An UNBOUND combination degrades ONE MODIFIER AT A TIME. pye binds
# shift+Left and ctrl+Left and not the pair, and dropping both would lose
# the selection the shift plainly asked for.
check("ctrl+shift-left keeps the shift",
      vt.key_bytes(surfer.KEY_LEFT, "", True, True), "\x1b[1;2D")
check("ctrl-backspace falls back to plain",
      vt.key_bytes(surfer.KEY_BACKSPACE, "", False, True), "\x7f")
# The default is what keeps a 3-argument caller working.
check("ctrl defaults off", vt.key_bytes(surfer.KEY_DELETE, "", False),
      "\x1b[3~")

# ---- 2b. syntax highlighting reaches the glass as per-cell colour
import tulip_pye

check("tokenize keyword", [t[2] for t in tulip_pye.tokenize("def f(x):")][0],
      tulip_pye.C_KEYWORD)
check("tokenize comment", [t[2] for t in tulip_pye.tokenize("x = 1  # hi")][-1],
      tulip_pye.C_COMMENT)
t = vt.Terminal()
ed = tulip_pye.Editor(4, 50, edit._TulipIO(t))
ed.wr = t.write                                 # draw straight to the screen
t.write("\x1b[1;1H")
ed.wr_syntax("def f(x):  # go", "def f(x):  # go", 0)
kw = t.cfg[0][0]                                # 'd' of def
plain = t.cfg[0][3]                             # the space after it
cmt = t.cfg[0][11]                              # '#'
check("keyword coloured", kw != plain, True)
check("comment differs", cmt not in (kw, plain), True)
check("colour is exact", kw, surfer.rgb(249, 38, 114))
t.close()

# ...and C, for a .c or .h: its own keywords and comments, a block
# comment carried across lines, and # as the preprocessor, not a comment
tc = tulip_pye.tokenize_c
check("c keyword", tc("int f(int *p) {")[0], (0, 3, tulip_pye.C_KEYWORD))
check("c call", tc("int f(int *p) {")[1], (4, 5, tulip_pye.C_FUNC))
check("c line comment", tc("x = 1; // hi")[-1], (7, 12, tulip_pye.C_COMMENT))
check("c divide is not a comment", tulip_pye.C_COMMENT in
      [r[2] for r in tc("a = b / c;")], False)
check("c block on one line", tc("a /* b */ c")[0], (2, 9, tulip_pye.C_COMMENT))
check("c inside a block", tc(" * words", True), [(0, 8, tulip_pye.C_COMMENT)])
check("c block closes", tc("end */ int x;", True)[:2],
      [(0, 6, tulip_pye.C_COMMENT), (7, 10, tulip_pye.C_KEYWORD)])
check("c preprocessor", tc("#include <x.h>")[0][2], tulip_pye.C_FUNC)
check("python def is not c", tulip_pye.C_KEYWORD in
      [r[2] for r in tc("def f(x):")], False)
src = ["/* a header", "   that runs on", "*/", "int x; /* open", "still", "*/ int y;"]
check("comment state by line",
      [tulip_pye.in_c_comment(src, k) for k in range(6)],
      [False, True, True, False, True, True])
check("is_c", [tulip_pye.is_c(f) for f in ("shader.c", "a.h", "x.py", "", "c")],
      [True, True, False, False, False])
t = vt.Terminal()
ed = tulip_pye.Editor(4, 50, edit._TulipIO(t))
ed.wr = t.write
ed.fname = "shader.c"
ed.content = ["/* note", "int x; */ int y;"]
t.write("\x1b[1;1H")
ed.wr_syntax(ed.content[1], ed.content[1], 0, 1)
check("c: comment carried onto the glass", t.cfg[0][0],
      surfer.rgb(117, 113, 94))
check("c: keyword after the close", t.cfg[0][10], surfer.rgb(249, 38, 114))
t.close()

# ---- 2b2. TULIP: a file that is NOT UTF-8 still opens
#
# It is the one that most needs to. MicroPython's text read() raises
# UnicodeError on a byte that is not part of a legal sequence, and
# get_file caught only OSError -- so one latin-1 character off a desktop
# editor meant the editor would not open the file, which is to say the
# one tool that could fix the byte was the one tool that could not show
# it to you.
_t = vt.Terminal()
_ed = tulip_pye.Editor(4, 50, edit._TulipIO(_t))
with open(OUT + "/latin.py", "wb") as _f:
    _f.write(b'a = 1\nb = "caf\xe9"\nc = 3\n')
_ed.get_file(OUT + "/latin.py")
check("a file with a byte that is not UTF-8 OPENS",
      _ed.content, ["a = 1", 'b = "caf?"', "c = 3"])
check("...and says so BEFORE anything is typed",
      "not UTF-8" in _ed.message and "line 2" in _ed.message, True)
check("...counting them, which is what ^S reports on the way out",
      _ed.mended, 1)
_ed.put_file(OUT + "/latin.py")
check("...and a save really does put the ? on the disk",
      open(OUT + "/latin.py", "rb").read(), b'a = 1\nb = "caf?"\nc = 3\n')

# ...AND A CLEAN FILE ROUND-TRIPS BYTE FOR BYTE. readlines() gives no
# final empty element for a file ending in a newline and split("\n")
# does, while put_file writes "\n" after every line -- so the wrong
# split grows the file by a blank line on every open-and-save, which is
# invisible until somebody diffs a file they only ever opened.
_CLEAN = b'import ui\n\nX = "caf\xc3\xa9 \xe2\x80\xa2"\n'
with open(OUT + "/clean.py", "wb") as _f:
    _f.write(_CLEAN)
_ed.get_file(OUT + "/clean.py")
check("a clean file is not mended", _ed.mended, 0)
_ed.put_file(OUT + "/clean.py")
_ed.put_file(OUT + "/clean.py")
check("...and survives open-and-save byte for byte, twice",
      open(OUT + "/clean.py", "rb").read(), _CLEAN)
_t.close()

# ---- 2c. TULIP: indent behaviour, driven through the editor itself
_last = []                       # the Editor edit_session last drove


def edit_session(script, start):
    """Run pye over `start` (a list of lines) and return the buffer."""
    t2 = vt.Terminal()
    io2 = edit._TulipIO(t2)
    left = list(script)

    slow = [False]

    def collect():
        slow[0] = not slow[0]
        if slow[0]:
            return               # make rd() yield between keys, as above
        if not left:
            # Never feed a filler key here: a modified buffer answers ^Q
            # with "quit without saving?", and a script that keeps saying
            # ^Q spins until the OOM killer arrives. Fail loudly instead.
            raise SystemExit("script exhausted; the editor never quit")
        io2.pending += left.pop(0)

    io2._collect = collect
    ed = tulip_pye.Editor(tulip_pye.Editor.tab_width, 50, io2)
    del _last[:]
    _last.append(ed)             # so a check can ask the editor itself
    ed.content = list(start)
    ed.total_lines = len(ed.content)
    ed.redraw(True)                     # sets Editor.height/width/scrbuf
    gen = ed.edit_loop()                # a generator now — see pye_edit
    try:
        for _ in range(20000):          # bounded: a stuck editor FAILS
            try:
                next(gen)
            except StopIteration:
                break
            surfer.tick()
        else:
            raise SystemExit("the editor never quit")
    finally:
        gen.close()
        t2.close()
    return ed.content, ed.col


check("tab_width default", tulip_pye.Editor.tab_width, 4)
# tab indents by tab_width
# ^Q, then answer the "File changed! Quit (y/N/f)?" prompt. The backspace
# is needed: line_edit pre-fills "N" and a typed character APPENDS to it,
# so "y" alone reads as "Ny" and the editor stays put.
QUIT = ["\x11", "\x7f", "y", "\r"]
out, _ = edit_session(["\t", "x"] + QUIT, [""])
check("tab indents 4", out[0], "    x")
# backspace over a full indent removes it in one press. Two rights first:
# the cursor opens at column 0, and each right is itself an indent jump.
out, col = edit_session(["\x1b[C", "\x1b[C", "\x7f"] + QUIT, ["        x"])
check("backspace eats indent", out[0], "    x")
# ... but still deletes one ordinary character
out, _ = edit_session(["\x1b[F", "\x7f"] + QUIT, ["abcd"])
check("backspace eats 1 char", out[0], "abc")
# arrows step across an indent
_, col = edit_session(["\x1b[C"] + QUIT, ["        x"])
check("right skips indent", col, 4)
# enter after a colon opens a block
out, _ = edit_session(["\x1b[F", "\r", "p"] + QUIT, ["def f():"])
check("enter after : indents", out[1], "    p")
# ... and a colon inside a comment does not
out, _ = edit_session(["\x1b[F", "\r", "p"] + QUIT, ["x = 1  # note:"])
check("comment colon ignored", out[1], "p")

# ---- 3. a whole editing session: type, save, quit
try:
    os.remove(FILE)
except OSError:
    pass
run(list("line one") + ["\r"] + list("line two") +
    ["\x13"] + list("test.txt") + ["\r"] +      # ^S, name it
    ["\x11"], ([""],))                          # ^Q
check("new file written", open(FILE).read(), "line one\nline two\n")

# ---- 4. reopen it, edit, save over (Enter accepts the offered name).
# Type at the cursor's landing spot — the start of line 1 — so the result
# doesn't depend on any assumption about pye's navigation.
run(list("X") + ["\x13", "\x11"], ("test.txt",))   # ^S needs no Enter now
check("edited in place", open(FILE).read(), "Xline one\nline two\n")

# ---- 4b. TULIP: ^R reads a file IN at the caret
#
# The other half of ^O: Open puts a file in its own buffer, this puts one
# inside the buffer you are in, at the column you are on. It asks in the
# status line the way Open does, so the script is the same shape.
open(OUT + "/snip.txt", "w").write("AAA\nBBB\n")
run(["\x12"] + list("snip.txt") + ["\r"] +      # ^R, the name, Enter
    ["\x13", "\x11"], ("test.txt",))             # ^S, ^Q
check("^R reads a file in at the caret", open(FILE).read(),
      "AAA\nBBBXline one\nline two\n")

# ...and it is a splice, not a paste over: the tail of the caret's line
# rides along on the last line read in, which is what makes it usable
# mid-line rather than only on a blank one.
out, col = edit_session(["\x1b[C", "\x1b[C", "\x12"] + list("snip.txt") +
                        ["\r"] + QUIT, ["abcd"])
check("...splicing the line it landed in", out, ["abAAA", "BBBcd"])
check("...with the caret after what it read", col, 3)

# a name that is not there says so and changes nothing
out, _ = edit_session(["\x12"] + list("nope.txt") + ["\r"] + QUIT, ["abcd"])
check("^R on a missing file leaves the buffer alone", out, ["abcd"])

# ---- 4b2. TULIP: ^S on a NAMED buffer writes it, no prompt.
#
# Stock pye always opens "Save File:" pre-filled with the name you are
# already editing, so the commonest act in an editor was ^S then Enter to
# confirm something you had said by opening the file. Save As is the case
# where the name IS the question, and it is its own key now.
open(FILE, "w").write("one\ntwo\n")
run(list("Z") + ["\x13", "\x11"], ("test.txt",))     # ^S then straight ^Q
check("^S saves a named buffer outright", open(FILE).read(), "Zone\ntwo\n")

# ...and Save As still asks, which is what the toolbar button sends. The
# Delete clears the pre-filled name in one press (line_edit's del_all);
# without it a typed name APPENDS to the one already there, the same trap
# the QUIT sequence above documents.
run(list("Q") + ["\x1c", "\x1b[3~"] + list("other.txt") + ["\r", "\x11"],
    ("test.txt",))
check("Save As asks for a name", open(OUT + "/other.txt").read(),
      "QZone\ntwo\n")
check("...leaving the original alone", open(FILE).read(), "Zone\ntwo\n")

# an unnamed buffer has no name to write to, so ^S has to ask anyway
run(list("hi") + ["\x13"] + list("named.txt") + ["\r", "\x11"], ([""],))
check("^S on a new buffer asks for a name",
      open(OUT + "/named.txt").read(), "hi\n")

# ---- 4c. TULIP: ^V is PASTE and ^Y is REDO — stock pye's bindings,
# put back when ^C became copy, because copy/cut without paste is half
# a feature. Paging is the PgUp/PgDn KEYS alone, driven here through
# their escape sequences the way a keyboard actually sends them.
check("^V is paste", tulip_pye.Editor.KEYMAP["\x16"],
      tulip_pye.KEY_PASTE)
check("^Y is redo", tulip_pye.Editor.KEYMAP["\x19"],
      tulip_pye.KEY_REDO)
LONG = ["line %d" % i for i in range(400)]
edit_session(["\x1b[6~"] + QUIT, LONG)        # PgDn from the top
paged = _last[0]
check("...PgDn moves a page down", paged.cur_line,
      tulip_pye.Editor.height)
edit_session(["\x1b[6~", "\x1b[6~", "\x1b[5~"] + QUIT, LONG)
check("...and PgUp comes back up", _last[0].cur_line,
      tulip_pye.Editor.height)
# ...and the round trip that made this worth doing: ^C copies the
# line, ^V pastes it back — through the KEYMAP, the same route the
# re-injected interrupt takes.
edit_session(["\x03", "\x16"] + QUIT, ["abc", "xyz"])
check("^C then ^V duplicates the line",
      _last[0].content[:3], ["abc", "abc", "xyz"])

# ---- 4d. TULIP: the scrolling MARGIN.
#
# Stock pye moves the window only once the caret has left it, so the page
# sits still until you reach the last row and then jumps a whole screen.
# A fifth of the window is kept in hand at each edge instead, so the text
# starts moving while you can still see what you are moving into.
H = tulip_pye.Editor.height
PAD = max(1, H // 5)
edit_session(["\x1b[B"] * (H - PAD - 1) + QUIT, LONG)
check("the window holds while the caret is inside the margin",
      _last[0].top_line, 0)
edit_session(["\x1b[B"] * (H - PAD) + QUIT, LONG)
check("...and starts scrolling 1/5 short of the bottom",
      _last[0].top_line, 1)
# going back up, the same margin at the top edge
edit_session(["\x1b[B"] * (H + 20) + ["\x1b[A"] * 20 + QUIT, LONG)
top_after = _last[0]
check("...leaving the caret a margin above it too",
      top_after.cur_line - top_after.top_line >= PAD, True)
# a document shorter than the window never scrolls at all
edit_session(["\x1b[B"] * 3 + QUIT, ["a", "b", "c", "d"])
check("a short document does not scroll", _last[0].top_line, 0)

# ---- 4e. TULIP: the incremental scroll draws the SAME SCREEN as a full
# repaint would.
#
# display_window scrolls the terminal when the window has moved a little
# instead of repainting every row, which is what makes a held arrow key
# usable (measured 6.13 ms a line before, 0.6 after — `make bench-edit`).
# The whole risk in that is drift: a screen assembled from shifts and
# patches that no longer matches the document. So scroll a long way, a
# line at a time, then render the same view from scratch and compare the
# terminal's shadow cell for cell.
t5 = vt.Terminal(edit.GRID_W, edit.GRID_H)
io5 = edit._TulipIO(t5)
ed5 = tulip_pye.Editor(4, 50, io5)
ed5.content = ["def f%d(x):  # line %d" % (i, i) if i % 3 else
               "    return x + %d" % i for i in range(400)]
ed5.total_lines = len(ed5.content)
ed5.redraw(True)


def agrees():
    """Is the screen what a full repaint of THIS state would draw?

    Compared with the window left exactly where it is — clearing scrbuf
    and shown_top only, never redraw(), which leaves `self.row` behind
    and lands the next display_window somewhere else entirely. Redrawing
    is a no-op on the shadow if the incremental path was right, because
    _set skips a cell that already holds what it is being given."""
    before = [list(r) for r in t5.ch]
    tulip_pye.Editor.scrbuf = [(False, "\x00")] * tulip_pye.Editor.height
    tulip_pye.Editor.shown_top = None
    ed5.display_window()
    return [list(r) for r in t5.ch] == before


ed5.cur_line = 0
ed5.display_window()
for _ in range(120):                    # 120 single-line steps down
    ed5.cur_line += 1
    ed5.display_window()
check("scrolling down a line at a time draws the right screen",
      agrees(), True)
for _ in range(60):                     # ...and back up again
    ed5.cur_line -= 1
    ed5.display_window()
check("...and so does scrolling back up", agrees(), True)

# a page moves further than the window is tall, so there is nothing to
# reuse and it has to fall back to the full repaint rather than shifting
# a screen's worth one row at a time
ed5.cur_line += tulip_pye.Editor.height * 3
ed5.display_window()
check("...and a jump lands right too", agrees(), True)

# the drag path sets top_line directly and pins it, which reaches the
# same scroll: it must be just as correct
ed5.pin_top = True
for _ in range(30):
    ed5.top_line += 1
    ed5.display_window()
check("...as does a dragged view", agrees(), True)
ed5.pin_top = False
t5.close()

# ...and TWO editors alternating, which is tulip2's case and not pye's.
# Upstream is one editor with several slots sharing one terminal; here
# every edit() is its own app with its own vt.Terminal and its own grid,
# and switching between them does not redraw(). Editor.scrbuf being
# shared only costs the incoming one some repaints it did not need — its
# grid still holds its own pixels — but a shared "what is on screen"
# scroll position would measure the delta against the OTHER editor and
# grid_scroll a screen that was already correct.
tA, tB = vt.Terminal(edit.GRID_W, edit.GRID_H), vt.Terminal(edit.GRID_W,
                                                            edit.GRID_H)
edA = tulip_pye.Editor(4, 50, edit._TulipIO(tA))
edB = tulip_pye.Editor(4, 50, edit._TulipIO(tB))
for e_, tag in ((edA, "A"), (edB, "B")):
    e_.content = ["%s line %d" % (tag, i) for i in range(300)]
    e_.total_lines = len(e_.content)
edA.redraw(True)
edA.cur_line = 0
edA.display_window()
edB.redraw(True)                    # B takes the screen; A is untouched
edB.cur_line = 140
edB.display_window()
for _ in range(5):                  # B scrolls a few lines
    edB.cur_line += 1
    edB.display_window()
for _ in range(5):                  # ...then A does, from where it was
    edA.cur_line += 1
    edA.display_window()
beforeA = [list(r) for r in tA.ch]
tulip_pye.Editor.scrbuf = [(False, "\x00")] * tulip_pye.Editor.height
edA.shown_top = None
edA.display_window()
check("two editors do not scroll each other's screen",
      [list(r) for r in tA.ch], beforeA)
tA.close()
tB.close()

# ---- 3b. EVERY call into the generator path must be `yield from`
#
# The one that got away was `slot[index].line_edit(...)` in pye_edit --
# not `self.line_edit(`, so the grep that found the others missed it, and
# a plain call returns the GENERATOR instead of the answer. It showed up
# as a file named "<generator object 'line_edit' at ...>" in the status
# bar. A scenario test only catches the paths it happens to walk; this
# reads the source and catches all of them.
GEN_CALLS = (".line_edit(", ".get_input()", ".handle_edit_keys(",
             ".edit_loop()", "._line_edit(")
bad = []
try:
    src = open(edit.__file__.rsplit("/", 1)[0] + "/tulip_pye.py").read()
except OSError:
    src = ""                     # frozen build: nothing to read, skip
for i, line in enumerate(src.split("\n")):
    code = line.split("#")[0]
    if code.lstrip().startswith("def "):
        continue
    for call in GEN_CALLS:
        if call in code and "yield from" not in code:
            bad.append("%d: %s" % (i + 1, line.strip()))
check("every generator call is yield from", bad, [])

# ---- 3c. opening a file the way the tree does: ^O, the name, Enter
opened = []
t3 = vt.Terminal()
io3 = edit._TulipIO(t3)
_orig_view = io3.on_view


def _watch(ed, top, total, height):
    opened.append(ed.fname)
    _orig_view(ed, top, total, height)


io3.on_view = _watch
script3 = ["\x0f"] + list("test.txt") + ["\r"] + ["\x11"] * 12
slow3 = [False]


def collect3():
    slow3[0] = not slow3[0]
    if slow3[0] or not script3:
        return
    io3.pending += script3.pop(0)


io3._collect = collect3
g3 = pye_edit(([""],), tab_size=4, undo=50, io_device=io3)
try:
    for _ in range(20000):
        try:
            next(g3)
        except StopIteration:
            break
        surfer.tick()
finally:
    g3.close()
    t3.close()
check("^O opens the named file", "test.txt" in opened, True)
check("...and not a generator object",
      [f for f in opened if "generator" in str(f)], [])


# ---- 4. the editor as an APP
#
# The whole point of making pye frame-driven: it is a UIScreen now, so it
# can be switched away from and come back, and the task bar's x can take
# it. None of that is possible while a loop owns the machine.
import ui

ui.W, ui.H            # touch it so a missing ui fails here, not later
repl = ui.UIScreen("repl")
repl.present()

# The ctrl flag has to SURVIVE THE HOST, which is where it would be lost:
# _take_hotkeys drains the whole machine's queue and re-pushes what it
# does not want, so a re-push that dropped a field would leave the key
# working and its modifier silently gone in every app at once — no error,
# and ctrl+Delete dead everywhere while looking perfectly fine.
surfer.keys()                                     # start from empty
surfer._key(surfer.KEY_DELETE, "", False, True)
ui._take_hotkeys()
check("ctrl survives the hotkey scan",
      [(k[0], k[2], k[3]) for k in surfer.keys()],
      [(surfer.KEY_DELETE, False, True)])
scr = edit.edit(FILE)


def frames(n):
    for _ in range(n):
        surfer.tick()
        ui.tick()


frames(6)
check("editor runs as an app", ui.current() is scr, True)
check("...with a task-bar slot", "edit" in ui.running, True)

repl.present()
frames(6)
check("switching away leaves it alive", "edit" in ui.running, True)
check("...and the REPL is on screen", ui.current() is repl, True)

scr.present()
frames(6)
check("switching back works", ui.current() is scr, True)

# a directory listing that says which files can be opened
check("a .py is offered", edit.is_text("demo.py"), True)
check("a .txt is offered", edit.is_text("notes.txt"), True)
check("a .json is offered", edit.is_text("a.json"), True)
check("a .png is NOT", edit.is_text("image.png"), False)
check("no extension is NOT", edit.is_text("Makefile"), False)

# ---- 5. the toolbar, the Files dialog, and the name on the bar
#
# The sidebar is gone: the tree was a permanent fifth of the screen for a
# list you look at when you open a file and never again. It is a modal
# behind the Files button now, and the width went to the text.
def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    frames(1)


def tool(name):
    """The middle of a toolbar button, from what edit() says it drew."""
    for label, x, y, w, h in scr.tools:
        if label.split(" ")[0] == name:
            return x + w // 2, y + h // 2
    raise KeyError(name)


check("the grid starts at the left edge", edit.GRID_X, 0)
check("...under the toolbar", edit.GRID_Y, edit.TOOL_H)
# full width bar the scrollbar's gutter, which may NOT move over the grid:
# a line-scroll shifts pixels in the hal and drags anything on top of them
check("...and is full width but the gutter",
      edit.GRID_X + edit.GRID_W + edit.BAR_W, ui.W)
check("...down to the task bar", edit.GRID_Y + edit.GRID_H, ui.APP_H)

check("the file it opened is on the bar", scr.subtitle, "test.txt")

# ---- 5a. the toolbar is a GRID: one width, one pitch, on the screen.
# It used to size each button to its own legend, which put Files at 64px
# and Save As at 79 four pixels apart and read as one smear.
_w = set(t[3] for t in scr.tools)
_pitch = set(scr.tools[i + 1][1] - scr.tools[i][1]
             for i in range(len(scr.tools) - 1))
check("every toolbar button is the same width", len(_w), 1)
check("...on one pitch", len(_pitch), 1)
check("...with a gap between them", _pitch.pop() - _w.pop() > 8, True)
check("...and the row fits the screen",
      scr.tools[-1][1] + scr.tools[-1][3] <= ui.W, True)
check("...ending above the grid",
      scr.tools[0][2] + scr.tools[0][4] <= edit.GRID_Y, True)
check("Read In is on it", "Read In ^R" in [t[0] for t in scr.tools], True)

# ---- the Files dialog is ui.pick now ------------------------------------
#
# Its mechanics — a tap on the row's icon/name/gap, the flick guard, the
# scroll reset on refill, folders-before-files, `..` — all moved to the
# shared picker and are covered once, in make test-pick, instead of four
# times badly. What is left here is the part that is genuinely the
# EDITOR's: which files it offers, and that OK opens a NEW editor beside
# the one you were in — unless the one you were in is a pristine empty
# buffer, which opens the pick in place (tested at the New section).
check("Files starts closed", ui.pick_open(), False)
tap(*tool("Files"))
check("Files opens the picker", ui.pick_open(), True)
check("...with nothing chosen yet", ui.pick_sel(), None)

rows = ui.pick_rows()
live = [r[0] for r in rows if not r[1] and r[2]]
dead = [r[0] for r in rows if not r[1] and not r[2]]
check("...offering the text files", "test.txt" in live, True)
check("...and listing the rest, inert", "shot.ppm" in dead or not dead, True)

# THE EDITOR IS THE ONE PICKER NOT FLOORED AT HOME: on a desktop most of
# what you would open is outside the user's drawer.
check("...able to climb out of the user's drawer",
      ".." in [r[0] for r in rows], True)


def pick_row(name):
    _x, _y, _w, _h, vx, vy, rh = ui.pick_layout()
    i = [r[0] for r in ui.pick_rows()].index(name)
    return vx + 60, vy + i * rh + rh // 2


tap(*pick_row("test.txt"))
check("a tap CHOOSES rather than opens", ui.pick_sel(), "test.txt")
check("...and the picker is still up", ui.pick_open(), True)

_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
tap(_x + _w - 84, _y + _h - 31)                                    # OK
check("OK closes it", ui.pick_open(), False)
frames(4)
# ...into a NEW editor, beside the one it was opened from. Going to find
# a second file is not a wish to stop looking at the first, and the bar's
# second line exists so two `edit`s can be told apart.
opened_by_ok = ui.current()
check("...opening the file in a new editor", opened_by_ok is not scr, True)
check("...which is the one on screen", opened_by_ok.subtitle, "test.txt")
check("...leaving the first alone", scr.subtitle, "test.txt")
check("...and both on the bar", len([n for n in ui.running if
                                     n.startswith("edit")]), 2)
opened_by_ok.quit()
frames(3)
scr.present()
frames(2)

tap(*tool("Files"))
tap(*pick_row("test.txt"))
_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
tap(_x + 69, _y + _h - 31)                                         # Cancel
check("Cancel closes it", ui.pick_open(), False)
frames(2)
check("...and opened nothing", ui.current() is scr, True)
os.chdir(OUT)
frames(1)

# The row height is the shared picker's business now, and the reasoning
# went with it: what matters is how big ONE row is under a finger. 40px
# is 6.0 mm on the 169 dpi panel; 20 was 3.0, under half of Apple's
# floor, and a mouse in the desktop window is no evidence either way.
check("a picker row is a finger wide", ui.PICK_ROW_H >= 40, True)
check("...and the dialog still fits the screen",
      (ui.APP_H - ui.PICK_H) // 2 >= 0, True)

# New: another editor, another slot. They are all called "edit", which is
# exactly why each carries its filename on the bar's second line.
tap(*tool("New"))
frames(4)
check("New opens a second editor", "edit 2" in ui.running, True)
second = ui.running["edit 2"]
check("...which is the one on screen", ui.current() is second, True)
check("...and says it has no file yet", second.subtitle, "(new)")
check("...while the first still holds its own", scr.subtitle, "test.txt")

# the bar has to survive a subtitle: build() catches its own exceptions
# and prints, so a broken second line would be SILENT rather than loud
import taskbar
taskbar.build()
slots = [e[0] for e in taskbar.layout()]
check("both editors have a slot on the bar",
      ("edit" in slots and "edit 2" in slots), True)

# A PRISTINE empty editor opens the pick IN PLACE. The new-window rule
# exists because going for a second file is not a wish to stop looking
# at the first — and a File > New that has never held a file or a
# keystroke is nothing to keep looking at, so a third window beside it
# would be a blank slot on the bar that nobody asked for.
tap(*tool("Files"))
tap(*pick_row("test.txt"))
_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
tap(_x + _w - 84, _y + _h - 31)                                    # OK
frames(4)
check("a pristine editor opens the pick in place",
      ui.current() is second, True)
check("...taking the file's name on the bar", second.subtitle, "test.txt")
check("...and standing no third editor up", "edit 3" in ui.running, False)
check("...with the file really in the buffer",
      second.io.editor.fname.endswith("test.txt"), True)

second.quit()
frames(2)

scr.quit()
frames(3)
check("the task bar's x quits it", "edit" in ui.running, False)
check("...and does not take the REPL with it", ui.current() is repl, True)


# ---- 6. dragging the TEXT moves the view, one line per cell of travel
#
# The requirement in one line: drag 50px over a 12px line and the page
# moves 4 lines, the same contract every other full-window scroll in the
# system honours. That is why it moves top_line rather than the caret —
# with a scrolling margin in play, dragging the caret makes the window
# trail the finger by that margin and slide at its own rate.
BIG = OUT + "/big.txt"
f = open(BIG, "w")
for i in range(400):
    f.write("line %d\n" % i)
f.close()

d = edit.edit(BIG)
frames(6)
ed = d.io.editor
cell = d.term.grid.h // d.term.rows
check("a long file opens at the top", ed.top_line, 0)


def drag(y0, y1):
    surfer._touch(500, y0, surfer.TOUCH_DOWN)
    frames(1)
    surfer._touch(500, y1, surfer.TOUCH_MOVE)
    frames(1)
    surfer._touch(500, y1, surfer.TOUCH_UP)
    frames(1)


start = edit.GRID_Y + 20 * cell
drag(start, start - 4 * cell)           # 4 cells UP: 4 lines further in
check("dragging up moves the view down by the cells travelled",
      ed.top_line, 4)
drag(start, start + 2 * cell)           # ...and back, the same rate
check("...and dragging down comes back the same distance",
      ed.top_line, 2)

# lifting off puts the caret WHERE THE FINGER WAS — the character
# nearest the lift, not the end of the line. Landing at the end instead
# means every touch is followed by arrowing back to where you meant.
cw = d.term.cell_w
lift = edit.GRID_Y + 7 * cell + cell // 2


def touch_at(px, py):
    surfer._touch(px, py, surfer.TOUCH_DOWN)
    frames(1)
    surfer._touch(px, py, surfer.TOUCH_UP)
    frames(1)


# a TAP is the same gesture with no travel, so this is also how you put
# the caret somewhere by touching it
touch_at(edit.GRID_X + 3 * cw + 2, edit.GRID_Y + 4 * cell + 2)
check("a tap places the caret", ed.cur_line, ed.top_line + 4)
check("...on the character tapped", ed.col, 3)

# past the end of the line there is nothing to point at, so it clamps.
# NOTE: read the line, never assign to ed.content — writing to the buffer
# from a test dirties it, and every quit after that raises the
# unsaved-changes dialog instead of quitting.
touch_at(edit.GRID_X + 60 * cw, edit.GRID_Y + 2 * cell + 2)
check("...clamping past the end of a short line",
      ed.col, len(ed.content[ed.top_line + 2]))

drag(lift, lift)
check("a lift places the caret on the line it left from",
      ed.cur_line, ed.top_line + 7)
check("...at the column under the finger",
      ed.col, min(500 // cw, len(ed.content[ed.cur_line])))
# and the view stays exactly where the drag left it: the pin outlasts the
# gesture and is dropped by the next keystroke, so the page does not jump
# back under the caret's margin the moment you let go
was_top = ed.top_line
frames(3)
check("...leaving the view where the finger put it", ed.top_line, was_top)

d.confirm.close()
d.quit()
frames(3)
check("the drag editor quits clean", "edit" in ui.running, False)


# ---- 7. quitting a DIRTY buffer asks in a window, not the status line
#
# The x is a finger, on a machine that may have no keyboard attached, so
# the answer must be reachable with a finger too. It works by REFUSING
# the quit — UIScreen.quit honours a False from the hook — which is what
# makes Cancel possible at all: nothing has been torn down yet.
def conf_button(scr_, name):
    for label, x, y, w, h in scr_.confirm.buttons:
        if label == name:
            return x + w // 2, y + h // 2
    raise KeyError(name)


def dirty_editor():
    e = edit.edit(FILE)
    frames(6)
    surfer._key(surfer.KEY_TEXT, "z", False)
    frames(4)
    return e


before = open(FILE).read()
e = dirty_editor()
check("typing marks the buffer dirty",
      e.io.editor.hash != e.io.editor.hash_buffer(), True)
e.quit()
frames(2)
check("the x refuses to quit a dirty buffer", "edit" in ui.running, True)
check("...and asks in a window", e.confirm.up, True)
check("...offering three ways out",
      [b[0] for b in e.confirm.buttons],
      ["Cancel", "Quit", "Save and Quit"])

tap(*conf_button(e, "Cancel"))
frames(2)
check("Cancel closes the question", e.confirm.up, False)
check("...and keeps the editor", "edit" in ui.running, True)
check("...having written nothing", open(FILE).read(), before)

e.quit()
frames(2)
tap(*conf_button(e, "Quit"))
frames(4)
check("Quit takes the app", "edit" in ui.running, False)
check("...and still writes nothing", open(FILE).read(), before)

e = dirty_editor()
e.quit()
frames(2)
tap(*conf_button(e, "Save and Quit"))
frames(20)                              # the save runs through pye's ^S
check("Save and Quit writes the file", open(FILE).read() != before, True)
check("...and then takes the app", "edit" in ui.running, False)
check("...landing back on the REPL", ui.current() is repl, True)


# ---- 8. a gamepad's d-pad walks the caret
#
# What a d-pad is for, on a machine you may be sitting at with a
# controller and no keyboard. It arrives as the same (kind, text, shift)
# tuples the keyboard delivers, so pye cannot tell them apart — which is
# why this can be checked by looking at where the caret ended up.
d = edit.edit(BIG)
frames(6)
ed = d.io.editor
start_line, start_col = ed.cur_line, ed.col
pad0 = surfer.pad(0)
pad0.set_dpad(surfer.DPAD_DOWN)
frames(2)
check("the d-pad steps the caret down", ed.cur_line, start_line + 1)
check("...one step, not one per frame", ed.cur_line, start_line + 1)

# holding it repeats, on a keyboard's shape: a pause, then a stream
for _ in range(ui.DPAD_DELAY + 3 * ui.DPAD_RATE + 2):
    frames(1)
check("...and a held direction repeats", ed.cur_line > start_line + 2, True)

pad0.set_dpad(0)
frames(2)
settled = ed.cur_line
frames(6)
check("...stopping when it is let go", ed.cur_line, settled)

pad0.set_dpad(surfer.DPAD_RIGHT)
frames(2)
check("...and right moves the column", ed.col > start_col, True)
pad0.set_dpad(0)
frames(2)

# a second pad works too: any of the four slots drives it, so it does not
# matter which address a Qw/ST Pad is strapped to
was = ed.cur_line
surfer.pad(2).set_dpad(surfer.DPAD_UP)
frames(2)
check("...from any pad slot", ed.cur_line, was - 1)
surfer.pad(2).set_dpad(0)
frames(2)

# ...and the keyboard must NOT arrive twice. surfer routes held keys into
# pad slot 0 so a keyboard can play a game (arrows AND wasd -> d-pad), so
# a PadCursor reading pad(0) sees every arrow a second time as its own
# reflection. On the P4X one press of Down measured `events: 2`: one real
# key, one ghost. And 's' is DPAD_DOWN, so typing walked the caret.
check("a held arrow is recognised as the keyboard's",
      ui.dirs_from_held(((surfer.KEY_DOWN, ""),)), [False, True, False, False])
check("...and so is wasd, which surfer maps too",
      ui.dirs_from_held(((surfer.KEY_TEXT, "s"),)),
      [False, True, False, False])
check("...case folded, the way surfer folds it",
      ui.dirs_from_held(((surfer.KEY_TEXT, "D"),)),
      [False, False, False, True])
check("...while ordinary typing asserts nothing",
      ui.dirs_from_held(((surfer.KEY_TEXT, "k"), (surfer.KEY_TEXT, "1"))),
      [False, False, False, False])

# the ghost is suppressed at the source: a pad direction that the
# keyboard is currently holding produces no event
class _FakePad:
    def __init__(self):
        self.up = self.down = self.left = self.right = False


pc = ui.PadCursor()
fake = _FakePad()
pc.pads = [fake]
_saved = ui.keyboard_dirs

fake.down = True
ui.keyboard_dirs = lambda: [False, True, False, False]   # Down held
check("a pad direction the keyboard is holding is ignored", pc.poll(), [])

# THE RACE, and the reason the ghost is latched rather than tested per
# frame: the pad is written inside surfer.tick() and keys_held() is read
# later in the same frame, so on the frame the key is RELEASED the pad
# still reads the tick's stale true while the keyboard already reads
# false. Testing per frame let exactly one ghost through per press —
# `events: 2` on the P4X, which is how this was found the second time.
ui.keyboard_dirs = lambda: [False, False, False, False]  # key released...
check("...and the stale frame after the key is released is still ignored",
      pc.poll(), [])
fake.down = False                                        # ...pad catches up
check("...clearing when the pad itself lets go", pc.poll(), [])

# a REAL joystick, which never had a key event to go with it, still fires
fake.down = True
check("a real pad direction still fires",
      [e[0] for e in pc.poll()], [surfer.KEY_DOWN])
fake.down = False
pc.poll()
ui.keyboard_dirs = _saved

d.confirm.close()
d.quit()
frames(3)
check("the pad editor quits clean", "edit" in ui.running, False)


# ---- 9. ^Q quits the app on screen, exactly like the red x
#
# Every app should have a way out from the keyboard. It is taken from the
# key queue in ui.tick, because the queue belongs to whoever is on
# screen — each app drains surfer.keys() for itself, so the host's tick
# is the only place that sees them all.
def press_quit():
    surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
    frames(2)


# a CLEAN buffer goes straight away
q = edit.edit(BIG)
frames(6)
press_quit()
check("^Q quits a clean editor", "edit" in ui.running, False)
check("...landing back on the REPL", ui.current() is repl, True)

# ...and a dirty one raises the same window the red x does, not pye's
# own status-line y/N/f
q = edit.edit(FILE)
frames(6)
surfer._key(surfer.KEY_TEXT, "q", False)
frames(4)
press_quit()
check("^Q on a dirty editor asks first", "edit" in ui.running, True)
check("...in the window, not the status line", q.confirm.up, True)
tap(*conf_button(q, "Quit"))
frames(4)
check("...and quits when answered", "edit" in ui.running, False)

# the REPL is app #0 — the thing there is nothing to quit to, which is
# why the task bar gives it no close box either
check("the REPL is still on screen", ui.current() is repl, True)
press_quit()
check("^Q does not quit the REPL", repl.running, True)

# other keys are put back in ORDER, since taking ^Q out means draining
# the whole queue
got = []
for ch in "abc":
    surfer._key(surfer.KEY_TEXT, ch, False)
surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
for ch in "de":
    surfer._key(surfer.KEY_TEXT, ch, False)
ui._take_hotkeys()
check("the other keys survive, in order",
      "".join(k[1] for k in surfer.keys()), "abcde")

# an app can hold on to ^Q while it needs it — the editor does while one
# of pye's prompts is open, where ^Q is the only Cancel there is
held_scr = ui.UIScreen("holder")
held_scr.present()
frames(2)
held_scr.holds_quit_key = lambda: True
surfer._key(surfer.KEY_TEXT, ui.QUIT_KEY, False)
check("an app can hold the quit key", ui._take_hotkeys()[0], False)
check("...and still receives it itself",
      [k[1] for k in surfer.keys()], [ui.QUIT_KEY])
held_scr.holds_quit_key = lambda: False

# ---- 10. ^Tab cycles the app on screen, wrapping, the REPL included.
#
# Tab is not a letter, so the drivers cannot make a control character out
# of the chord the way they do ctrl+letter, and there is no standard code
# for it — hence 0x1e, which nothing else here uses.
def press_switch():
    surfer._key(surfer.KEY_TEXT, ui.SWITCH_KEY, False)
    frames(2)


extra = ui.UIScreen("spare")     # so there is a real ring to walk
frames(2)
order = list(ui.apps())
check("three apps to cycle", len(order) >= 3, True)
start = ui.current()
seen = [start.name]
for _ in range(len(order) - 1):
    press_switch()
    seen.append(ui.current().name)
check("^Tab visits every app once",
      sorted(seen), sorted(a.name for a in order))
press_switch()
check("...and wraps back to where it started", ui.current() is start, True)
check("...taking nothing with it", len(ui.apps()), len(order))

# it is never held back — switching leaves the app alive and exactly
# where it was, so there is nothing to protect
held_scr.holds_quit_key = lambda: True
here = ui.current()
press_switch()
check("...even while an app holds the quit key",
      ui.current() is not here, True)
held_scr.holds_quit_key = lambda: False

extra.quit()
held_scr.quit()
frames(2)


print("FAIL" if fails else "OK")
for f in fails:
    print(" ", f)
sys.exit(1 if fails else 0)
