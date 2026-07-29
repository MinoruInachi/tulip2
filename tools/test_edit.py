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
        # ^Q when the script runs dry, so a wrong assumption fails the
        # test instead of hanging it
        io.pending += left.pop(0) if left else "\x11"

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
run(list("X") + ["\x13", "\r", "\x11"], ("test.txt",))
check("edited in place", open(FILE).read(), "Xline one\nline two\n")

# ---- 3b. EVERY call into the generator path must be `yield from`
#
# The one that got away was `slot[index].line_edit(...)` in pye_edit --
# not `self.line_edit(`, so the grep that found the others missed it, and
# a plain call returns the GENERATOR instead of the answer. It showed up
# as a file named "<generator object 'line_edit' at ...>" in the status
# bar. A scenario test only catches the paths it happens to walk; this
# reads the source and catches all of them.
GEN_CALLS = (".line_edit(", ".get_input()", ".handle_edit_keys(",
             ".edit_loop()")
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


def _isdir(name):
    return name == ".." or (os.stat(scr.files.cwd + "/" + name)[0]
                            & 0x4000) != 0


def row_at(i):
    """The middle of listing row `i`, in SCREEN coordinates — so it has
    to take the scroll offset off. Without that this helper silently taps
    whatever row happens to be displayed at row i's unscrolled position,
    which is a test that passes by hitting the wrong thing."""
    return (edit.DLG_Y + edit.TITLE_H + i * edit.ROW_H + edit.ROW_H // 2
            - scr.files.rows.scroll_offset()[1])


check("the grid starts at the left edge", edit.GRID_X, 0)
check("...under the toolbar", edit.GRID_Y, edit.TOOL_H)
# full width bar the scrollbar's gutter, which may NOT move over the grid:
# a line-scroll shifts pixels in the hal and drags anything on top of them
check("...and is full width but the gutter",
      edit.GRID_X + edit.GRID_W + edit.BAR_W, ui.W)
check("...down to the task bar", edit.GRID_Y + edit.GRID_H, ui.APP_H)

check("the file it opened is on the bar", scr.subtitle, "test.txt")

check("Files starts closed", scr.files.up, False)
tap(*tool("Files"))
check("Files opens the dialog", scr.files.up, True)
check("...with nothing chosen yet", scr.files.sel, None)

# Folders first, then files: where you are going is a different question
# from what you are opening. The dialog reports the order it drew, so the
# test taps a ROW rather than recomputing the sort and hoping it agrees.
check("`..` leads the listing", scr.files.listing[0], "..")
check("...folders before files",
      sorted(scr.files.listing[1:], key=lambda n: not _isdir(n))
      == scr.files.listing[1:], True)

row_y = row_at(scr.files.listing.index("test.txt"))
tap(edit.DLG_X + 100, row_y)
check("a tap CHOOSES rather than opens",
      (scr.files.sel or ("", ))[0], "test.txt")
check("...and the dialog is still up", scr.files.up, True)

tap(edit.DLG_X + edit.DLG_W - 155, edit.DLG_Y + edit.DLG_H - 25)   # OK
check("OK closes it", scr.files.up, False)
frames(4)
check("...and opened the file", scr.subtitle, "test.txt")

tap(*tool("Files"))
tap(edit.DLG_X + 100, row_y)
tap(edit.DLG_X + edit.DLG_W - 75, edit.DLG_Y + edit.DLG_H - 25)    # Cancel
check("Cancel closes it", scr.files.up, False)
check("...and forgets the choice", scr.files.sel, None)

# A refill goes back to the TOP. Scrolled down in a long directory and
# then stepping into a short one, the offset used to survive: every row
# was above the window and the panel looked EMPTY, with a scrollview that
# would not go down as the only clue. Needs a directory longer than the
# window to reproduce at all — a scrollview clamps, so in a two-file
# folder there is nowhere to scroll from.
#
# All SUBDIRECTORIES, so that once the list is scrolled the row under the
# finger is still a folder — which is the reported move: scrolled down in
# a long folder, tap another one, land somewhere short.
MANY = OUT + "/many"
DEEP = edit.ROWS + 8
for path in [MANY] + ["%s/d%02d" % (MANY, i) for i in range(DEEP)]:
    try:
        os.mkdir(path)
    except OSError:
        pass

tap(*tool("Files"))
tap(edit.DLG_X + 100, row_at(scr.files.listing.index("many")))
check("a folder opens on the tap",
      scr.files.cwd.endswith("/many"), True)
check("...into a list longer than the window",
      len(scr.files.listing) > edit.ROWS, True)
scr.files.rows.scroll_to(0, 4 * edit.ROW_H)
frames(1)
check("the list can be scrolled",
      scr.files.rows.scroll_offset()[1] > 0, True)
# row 6 is on screen while row 0 is not: tap a folder you can SEE
target = scr.files.listing[6]
tap(edit.DLG_X + 100, row_at(6))
check("...a folder tapped while scrolled is the one under the finger",
      scr.files.cwd.endswith("/" + target), True)
check("...and a shorter folder refills from the TOP",
      scr.files.rows.scroll_offset()[1], 0)
check("...clearing the choice with it", scr.files.sel, None)
os.chdir(OUT)
scr.files.close()
frames(1)

# ten rows, not fifteen: what matters is how big ONE is under a finger.
# 40px is 6.0 mm on the 169 dpi panel; 20 was 3.0, under half of Apple's
# floor, and a mouse in the desktop window is no evidence either way.
check("the list is ten rows", edit.ROWS, 10)
check("...and a row is a finger wide", edit.ROW_H >= 40, True)
check("...inside the dialog it sized",
      edit.TITLE_H + edit.ROWS * edit.ROW_H + edit.FOOT_H, edit.DLG_H)
check("...which still fits the screen", edit.DLG_Y >= 0, True)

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

second.quit()
frames(2)

scr.quit()
frames(3)
check("the task bar's x quits it", "edit" in ui.running, False)
check("...and does not take the REPL with it", ui.current() is repl, True)


print("FAIL" if fails else "OK")
for f in fails:
    print(" ", f)
sys.exit(1 if fails else 0)
