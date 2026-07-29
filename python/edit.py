"""edit('file.py') — the pye editor, on Tulip's screen.

pye (robert-hh's Micropython-Editor, MIT) is written against a terminal:
it writes VT escape sequences and reads keystrokes as characters. Nothing
about it knows what a textgrid is. So this module supplies the two ends —
vt.Terminal for the output, surfer's key queue mapped to VT sequences for
the input — and hands pye an io_device that joins them.

The editor is an APP: a UIScreen with a task-bar slot, which you can
switch away from and come back to like anything else. That took inverting
pye's loop — it is a generator now, driven one frame at a time (the long
note on pye_edit explains how and why), so the HOST owns the loop the way
the app model requires.

The screen is a TOOLBAR along the top and the terminal grid under it,
full width down to the task bar. The file tree used to be a permanent
column down the left, which is a fifth of the screen spent on a list you
look at when you open a file and never again; it is a modal now, behind
the Files button, and the width went to the text.

What the grid does NOT tolerate is anything drawn ON TOP of it: a pixel
shift drags whatever overlaps and surf_damage_above then repairs it
every scroll. So the scrollbar keeps its GUTTER to the right of the grid
rather than moving over it, and the toolbar is above rather than
floating. (Full width costs nothing measurable either way: a 4/5-width
grid line-scrolls in 398us against 439us at full width, and the hal fast
path only asks that the grid be fully on screen.)

Several editors run at once — File > New, the launcher, or another
`edit()` at the prompt each open their own app and their own task-bar
slot. They are all called "edit", so each puts its FILENAME on the
second line of its slot (`UIScreen.retitle`); that is the only thing
that tells them apart, and it is why the bar grew a subtitle.

Commands are pye's (Ctrl-S save, Ctrl-Q quit, Ctrl-F find, Ctrl-Z undo —
`man` in the editor's own help, or the project README). Two Tulip-specific
notes: Ctrl-C stays the global interrupt rather than pye's copy, and Esc
closes the surfer window rather than reaching the editor, so quit with
Ctrl-Q.
"""
import os

import surfer

import ui
import vt

try:
    from tulip_pye import pye_edit
except ImportError:
    pye_edit = None

# ---- the shape of the screen ----
BAR_W = 12                      # the scrollbar's GUTTER, right of the grid
TOOL_H = 36                     # the toolbar strip along the top
TOOL_BTN_H = 28
GRID_X = 0
GRID_W = ui.W - BAR_W
GRID_Y = TOOL_H
GRID_H = ui.APP_H - TOOL_H
ICON = 16

# The Files modal, centred, and sized from the ROW rather than the other
# way round. TEN rows, because the number that matters is how big one of
# them is under a finger, not how many fit: at 15 rows they were 20px —
# 3.0 mm on the 169 dpi panel, under half of Apple's 6.9 mm floor, and
# the desktop window is always coarser than the glass so a mouse is no
# evidence either way (the task bar's note has the whole argument). At
# 40px a row is 6.0 mm and carries the house MID face instead of SMALL.
ROW_H = 40
ROWS = 10
ROW_FONT = ui.FONT_MID
TITLE_H, FOOT_H = 30, 50
DLG_W = 560
DLG_H = TITLE_H + ROWS * ROW_H + FOOT_H
DLG_X = (ui.W - DLG_W) // 2
DLG_Y = (ui.APP_H - DLG_H) // 2

C_PANEL = surfer.rgb(30, 30, 38)
C_SEL = surfer.rgb(52, 92, 148)  # the row you have chosen, waiting for OK
C_INK = surfer.rgb(228, 230, 236)
C_DIM = surfer.rgb(130, 134, 146)

# What a tap will OPEN. Everything else is listed — you should be able to
# see that the .png is there — but does nothing, because pye would read it
# as text and you would be looking at a screen of mojibake with an
# "unsaved changes" prompt waiting behind it.
TEXT_EXT = (".py", ".txt", ".json", ".md", ".csv", ".cfg", ".ini", ".toml",
            ".c", ".h", ".sh", ".html", ".css", ".js", ".xml", ".yaml",
            ".yml", ".log", ".tsv")


def is_text(name):
    dot = name.rfind(".")
    if dot < 0:
        return False
    ext = name[dot:]
    for e in TEXT_EXT:           # MicroPython's endswith takes no tuple
        if ext == e:
            return True
    return False


# The toolbar, left to right. A keystroke entry is sent to pye as its own
# control character, which is deliberate: every one of these already works
# from the keyboard, and routing the button through the same path means
# the prompts, the overwrite check and the undo history are pye's own
# rather than a second implementation that has to be kept in step.
#
#   Open ^O   \x0f  — pye's open-file prompt
#   Save ^S   \x13 then Enter, accepting the name it pre-fills
#   Save As   \x13 alone, leaving the prompt open to type a new one
#   Find ^F   \x06
#
# Save As has NO shortcut shown because it has not got one: pye's only
# write key is ^S, and Save As is that key with the Enter withheld.
# ^W is already KEY_NEXT in pye's keymap, so labelling it ^W would name
# a key that does something else. Replace is still ^R from the keyboard;
# it lost its button to keep this row to one line of things you reach
# for while writing.
KEY_BUTTONS = (("Open ^O", "\x0f"), ("Save ^S", "\x13\r"),
               ("Save As", "\x13"), ("Find ^F", "\x06"))


class _TulipIO:
    """pye's io_device: a VT terminal on the glass, keys from surfer."""

    def __init__(self, term, parent=None):
        self.term = term
        self.pending = ""            # characters read but not consumed
        # The scrollbar goes in the GUTTER to the right of the grid, not
        # over it. A textgrid line-scroll shifts pixels in the hal, which
        # drags anything painted on top and makes surf_damage_above
        # repair it every single scroll — the case CLAUDE.md's scrollbar
        # rules call out by name.
        self.bar = surfer.scrollbar(GRID_X + GRID_W + 1, GRID_Y,
                                    term.grid.h)
        (parent or surfer.screen()).add(self.bar)
        self.bar.callback = self._bar_moved
        self.editor = None
        # Drag the TEXT to scroll, the way the console does. The terminal
        # grid has no scrollback of its own here, so this maps the drag
        # onto the document instead: one cell of travel is one line.
        term.grid.on_touch = self._text_drag
        self._drag_from = None

    # ---- output
    def wr(self, s):
        self.term.write(s)

    # ---- input
    def rd(self):
        """A GENERATOR: it yields once per frame until a key turns up.

        This is the bottom of pye's read path, and yielding here is what
        suspends the whole nest above it (see pye_edit's note) so the
        HOST can run the frame. It used to call surfer.tick() itself,
        which is what made the editor a loop no other app could run
        beside — and on web a loop that stopped the tab painting."""
        while not self.pending:
            self._collect()
            if not self.pending:
                yield
        ch = self.pending[0]
        self.pending = self.pending[1:]
        return ch

    def rd_raw(self):
        return (yield from self.rd())

    def _collect(self):
        """Drain surfer's key queue into pye's. Called on the way into a
        wait, so a key that arrived during the last frame is picked up
        without spending another one."""
        for kind, text, shift in surfer.keys():
            self.pending += vt.key_bytes(kind, text, shift)

    def frame(self):
        """One host frame while the editor is on screen: paint the cursor
        and take whatever was typed. The tick itself belongs to the host
        now, so this does NOT call surfer.tick()."""
        self.term.draw_cursor()
        self._collect()

    # ---- position, both ways
    def on_view(self, editor, top, total, height):
        """Called by tulip-pye after every redraw."""
        self.editor = editor
        self.bar.set_range(total, height, top)

    def _goto_line(self, line):
        """Move the document view to `line` and repaint NOW.

        pye redraws from its key loop, which is blocked in rd() while a
        drag is happening — so without the explicit display_window() the
        screen only caught up on the next keystroke, which is why letting
        go of the bar appeared to do nothing."""
        ed = self.editor
        if ed is None:
            return
        ed.cur_line = max(0, min(ed.total_lines - 1, int(line)))
        ed.display_window()

    def _bar_moved(self, pos):
        """Dragged: put the cursor on that line and let pye's own redraw
        move the window to it — top_line follows cur_line, so setting the
        cursor is the honest way to scroll."""
        self._goto_line(pos)

    def _text_drag(self, phase, x, y):
        """Drag on the text: pull the document with the finger."""
        if self.editor is None:
            return
        cell_h = self.term.grid.h // self.term.rows
        if phase == surfer.TOUCH_DOWN:
            self._drag_from = (y, self.editor.cur_line)
        elif phase == surfer.TOUCH_MOVE and self._drag_from is not None:
            y0, line0 = self._drag_from
            self._goto_line(line0 - (y - y0) // max(1, cell_h))
        elif phase == surfer.TOUCH_UP:
            self._drag_from = None

    # ---- terminal facts
    def get_screen_size(self):
        # pye's own probe writes ESC[999;999H ESC[6n and parses the reply;
        # we know the answer, so skip the round trip (and the DSR support
        # it would need).
        return [self.term.rows, self.term.cols]

    def deinit_tty(self):
        pass


class _Files:
    """The Files dialog: the current directory in the middle of the screen,
    with OK and Cancel.

    It is MODAL rather than the column it used to be, and the modality is
    real: a full-screen rect under the panel swallows every tap that
    misses it. Without that, a tap beside the dialog reaches the terminal
    grid behind and drags the document out from under the list you are
    reading.

    A row is a GROUP with the handler on it, never a rect with a label
    stacked over — a hit walks UP from the topmost node, so a handler on
    the background never sees a tap that landed on the text. That mistake
    has now been made in three different files in this repo.

    A tap SELECTS; OK opens. That split is the whole reason the dialog
    exists rather than the old open-on-tap column: a list you can look
    through without committing on the first touch. Directories are the
    exception and open on the tap, because "select a directory and press
    OK to go into it" is a second meaning for OK and the wrong one.

    Opening feeds pye its OWN open-file key and the name, for the same
    reason the toolbar does: pye then handles the unsaved buffer it may
    be sitting on, which a direct load would have to reimplement and get
    subtly wrong."""

    def __init__(self, parent, io):
        self.io = io
        self.sel = None              # (name, row rect) awaiting OK
        # `hidden` is write-only on a surfer node, so whether the dialog
        # is up has to be REMEMBERED rather than read back off the tree —
        # rally's ui_state["panel"] answers the same question the same
        # way.
        self.up = False
        self.g = surfer.group(0, 0)
        self.g.hidden = True
        parent.add(self.g)

        # The scrim: modal, and the reason a tap outside cannot reach the
        # document. A clipped GROUP with a handler, not a rect — the task
        # bar's launcher scrim is the same thing for the same reason. A
        # group draws NOTHING, so the editor stays visible behind the
        # dialog; a rect would be a sheet of colour over the text you
        # opened this to go and look at.
        scrim = surfer.group(0, 0)
        scrim.set_clip(ui.W, ui.APP_H)
        scrim.on_touch = lambda _p, _x, _y: None
        self.g.add(scrim)

        self.g.add(surfer.rect(DLG_X - 2, DLG_Y - 2, DLG_W + 4, DLG_H + 4,
                               C_DIM))
        self.g.add(surfer.rect(DLG_X, DLG_Y, DLG_W, DLG_H, C_PANEL))
        self.title = surfer.label("", DLG_X + 10, DLG_Y + 7, C_DIM,
                                  ROW_FONT)
        self.g.add(self.title)
        self.rows = surfer.scrollview(DLG_X + 8, DLG_Y + TITLE_H,
                                      DLG_W - 16, ROWS * ROW_H)
        self.g.add(self.rows)

        by = DLG_Y + DLG_H - FOOT_H + 7
        ok = surfer.button(DLG_X + DLG_W - 250, by, 110, 36, "OK")
        cancel = surfer.button(DLG_X + DLG_W - 130, by, 110, 36, "Cancel")
        self.g.add(ok)
        self.g.add(cancel)
        ok.callback = lambda _v: self.accept()
        cancel.callback = lambda _v: self.close()

        self.built = []
        self.listing = []            # names in the order they were drawn
        self.cwd = None

    # ---- open / close
    def open(self):
        self.sel = None
        self.fill()
        self.g.hidden = False
        self.up = True

    def close(self, _v=None):
        self.g.hidden = True
        self.up = False
        self.sel = None

    def accept(self, _v=None):
        if self.sel is not None:
            # ^O, the name, Enter — pye's own open-file path
            self.io.pending += "\x0f" + self.sel[0] + "\r"
        self.close()

    # ---- the list
    def fill(self):
        for n in self.built:
            n.detach()
        del self.built[:]
        cwd = os.getcwd()
        self.cwd = cwd
        self.title.set_text(cwd[-46:])
        try:
            names = sorted(os.listdir(cwd))
        except OSError:
            names = []
        # FOLDERS FIRST, then files, each alphabetical. Where you are
        # going is a different question from what you are opening, and a
        # directory interleaved with fifty .py files is a door you have
        # to hunt for. `..` leads, because it is the one every listing
        # has and the one you want most often.
        dirs, plain = [], []
        for name in names:
            try:
                (dirs if _is_dir(name) else plain).append(name)
            except OSError:
                continue
        up = [".."] if cwd not in ("/", "") else []
        self.listing = up + dirs + plain

        folder, page = icons()
        y = 0
        for name in self.listing:
            d = name == ".." or name in dirs
            row = surfer.group(0, y)
            row.set_clip(DLG_W - 20, ROW_H)
            self.rows.add(row)
            self.built.append(row)
            # the selection bar is a rect INSIDE the row and behind the
            # rest of it, so highlighting is set_color rather than a node
            # made and destroyed on every tap
            back = surfer.rect(0, 0, DLG_W - 20, ROW_H, C_PANEL)
            row.add(back)
            img = folder if d else page
            if img is not None:
                row.add(surfer.sprite(img, 6, (ROW_H - ICON) // 2))
            live = d or is_text(name)
            row.add(surfer.label(name, ICON + 14, (ROW_H - 16) // 2,
                                 C_INK if live else C_DIM, ROW_FONT))
            if live:
                self._tap(row, back, name, d)
            y += ROW_H
        # Back to the TOP. Without this the offset survives the refill,
        # so stepping from a long directory into a short one shows an
        # empty panel — the rows are all above the window, and the only
        # clue is a scrollview that will not go down.
        self.rows.scroll_to(0, 0)

    def follow(self):
        """Once a frame while it is open: pye chdirs when it opens a file
        from another directory, so the list would otherwise be showing
        somewhere you have left. A string compare a frame is cheaper than
        any scheme for being told about it."""
        if os.getcwd() != self.cwd:
            self.fill()
            self.sel = None

    def _select(self, name, back):
        if self.sel is not None:
            self.sel[1].set_color(C_PANEL)
        back.set_color(C_SEL)
        self.sel = (name, back)

    def _tap(self, node, back, name, is_dir):
        down = [0, 0]

        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                down[0], down[1] = x, y
            elif phase == surfer.TOUCH_UP:
                dx, dy = x - down[0], y - down[1]
                if dx * dx + dy * dy >= 64:
                    return           # a flick of the list, not a tap
                if is_dir:
                    try:
                        os.chdir(name)
                    except OSError:
                        return
                    self.sel = None
                    self.fill()
                else:
                    self._select(name, back)
        node.on_touch = touch


def _is_dir(name):
    """os.stat's mode, S_ISDIR by hand — MicroPython has no stat module
    on every build."""
    if name == "..":
        return True
    return (os.stat(name)[0] & 0x4000) != 0


_icons = [None]


def icons():
    """(folder, page), decoded once. A build that has not run the
    generator gets a list with no pictures rather than no list."""
    if _icons[0] is None:
        try:
            import editor_assets
            _icons[0] = (surfer.image(editor_assets.FOLDER),
                         surfer.image(editor_assets.PAGE))
        except Exception as e:
            print("edit: no tree icons (%s)" % e)
            _icons[0] = (None, None)
    return _icons[0]


def edit(*names, tab_size=4, undo=50):
    """edit('file.py') to open a file (created on save if new), edit() for
    an empty buffer that asks for a name when you save.

    Returns the UIScreen. The editor runs as an app from here on: the
    host drives its generator one frame at a time, and it quits when that
    generator finishes or when the task bar's x takes it away."""
    if pye_edit is None:
        raise ImportError("tulip-pye is not in this build")
    scr = ui.UIScreen("edit")
    term = vt.Terminal(GRID_W, GRID_H, parent=scr.group)
    term.grid.x_pos = GRID_X
    term.grid.y_pos = GRID_Y
    io = _TulipIO(term, scr.group)

    # ---- the toolbar. Files and New are ours; the rest are keystrokes.
    files = _Files(scr.group, io)
    row = [("Files", lambda: files.open()),
           ("New", lambda: edit(tab_size=tab_size, undo=undo))]
    row += [(label, (lambda k=keys: _press(io, k)))
            for label, keys in KEY_BUTTONS]
    x = 6
    ty = (TOOL_H - TOOL_BTN_H) // 2
    tools = []
    for label, act in row:
        # sized to the legend rather than to a grid: "Files" and
        # "Save As" are different words and a uniform width either
        # truncates one or wastes room on the other. 9px a character is
        # the house face's own ballpark and the button pads from there.
        bw = max(64, 9 * len(label) + 16)
        b = surfer.button(x, ty, bw, TOOL_BTN_H, label)
        scr.group.add(b)
        b.callback = lambda _v, f=act: f()
        tools.append((label, x, ty, bw, TOOL_BTN_H))
        x += bw + 4

    # ...and the dialog goes ABOVE the toolbar it was opened from, or its
    # scrim is under the buttons and a tap on Files while it is open runs
    # straight through the modal.
    files.g.detach()
    scr.group.add(files.g)

    # What this editor put on screen, for anything that has to find it
    # again: `make test-edit` taps these, and they are reachable from the
    # REPL too. surfer's nodes cannot be walked from Python, so a screen
    # that wants to be driven has to say what it drew — the same answer
    # taskbar.layout() gives.
    scr.files = files
    scr.tools = tools

    # pye takes a tuple of "slots": a str is a filename, anything else
    # iterable is buffer content — so [""] is one empty line.
    gen = pye_edit(names or ([""],), tab_size=tab_size, undo=undo,
                   io_device=io)

    def frame(_s):
        io.frame()
        try:
            next(gen)
        except StopIteration:
            return False             # pye quit: take the app with it
        if files.up:
            files.follow()
        # the name on the task bar's second line. Compared here and only
        # written when it moves: retitle() REBUILDS the strip.
        ed = io.editor
        scr.retitle(_basename(getattr(ed, "fname", "")) if ed else "")
        return True

    def quit(_s):
        # close() throws GeneratorExit in, so pye's own finally blocks run
        gen.close()
        term.close()

    scr.frame_cb = frame
    scr.quit_cb = quit
    scr.present()
    return scr


def _basename(path):
    """The bar has room for a name, not a path. An unnamed buffer says so
    rather than showing an empty line, which reads as a bug."""
    if not path:
        return "(new)"
    cut = path.rfind("/")
    return path[cut + 1:] if cut >= 0 else path


def _press(io, keys):
    """A button is a keystroke. `save` accepts the name pye pre-fills,
    which is wrong for a buffer that has not got one — there the Enter
    would answer an empty prompt and save nothing, so drop it and let the
    prompt stand."""
    if keys == "\x13\r":
        ed = io.editor
        if ed is None or not getattr(ed, "fname", ""):
            keys = "\x13"
    io.pending += keys
