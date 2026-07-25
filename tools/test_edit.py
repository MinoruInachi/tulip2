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

OUT = "/tmp/tulip5_edit_test"
FILE = OUT + "/test.txt"

fails = []


def check(what, got, want):
    if got != want:
        fails.append("%s: got %r want %r" % (what, got, want))
    print("%-28s %s" % (what, "ok" if got == want else "FAIL"))


def run(script, args):
    """Feed `script` to pye and let it write to disk."""
    term = vt.Terminal()
    io = edit._TulipIO(term)
    left = list(script)

    def pump():
        io.term.draw_cursor()
        surfer.tick()
        # ^Q when the script runs dry, so a wrong assumption fails the
        # test instead of hanging it
        io.pending += left.pop(0) if left else "\x11"

    io._pump = pump
    try:
        pye_edit(args, tab_size=4, undo=50, io_device=io)
    finally:
        term.close()
    return term


surfer.init(1024, 600)
try:
    os.mkdir(OUT)
except OSError:
    pass
os.chdir(OUT)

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

# ---- 2c. TULIP: indent behaviour, driven through the editor itself
def edit_session(script, start):
    """Run pye over `start` (a list of lines) and return the buffer."""
    t2 = vt.Terminal()
    io2 = edit._TulipIO(t2)
    left = list(script)

    def pump():
        surfer.tick()
        if not left:
            # Never feed a filler key here: a modified buffer answers ^Q
            # with "quit without saving?", and a script that keeps saying
            # ^Q spins until the OOM killer arrives. Fail loudly instead.
            raise SystemExit("script exhausted; the editor never quit")
        io2.pending += left.pop(0)

    io2._pump = pump
    ed = tulip_pye.Editor(tulip_pye.Editor.tab_width, 50, io2)
    ed.content = list(start)
    ed.total_lines = len(ed.content)
    ed.redraw(True)                     # sets Editor.height/width/scrbuf
    try:
        ed.edit_loop()
    finally:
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
run(list("X") + ["\x13", "\r", "\x11"], ("test.txt",))
check("edited in place", open(FILE).read(), "Xline one\nline two\n")

print("FAIL" if fails else "OK")
for f in fails:
    print(" ", f)
sys.exit(1 if fails else 0)
