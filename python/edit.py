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

The screen is in three parts: a file TREE at the top left, four BUTTONS
under it, and the terminal grid filling the right four fifths down to the
task bar. Measured (see CLAUDE.md): a 4/5-width grid line-scrolls in
398us against 439us at full width — narrower is slightly cheaper, and the
hal fast path still engages because it only asks that the grid be fully
on screen. What it does NOT tolerate is anything drawn ON TOP of it: a
pixel shift drags whatever overlaps and surf_damage_above then repairs
it every scroll. So the scrollbar sits in a gutter to the RIGHT of the
grid rather than over it, and the tree and buttons are beside it.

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
TREE_W = ui.W // 5              # the left column: tree above, buttons below
TREE_H = ui.APP_H // 2
BAR_W = 12                      # the scrollbar's GUTTER, right of the grid
GRID_X = TREE_W
GRID_W = ui.W - TREE_W - BAR_W
ROW_H = 20                      # a tree row
ICON = 16

C_PANEL = surfer.rgb(30, 30, 38)
C_ROW = surfer.rgb(44, 44, 54)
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


# The four buttons, and the keystrokes they stand for. Sending pye its own
# control characters is deliberate: every one of these already works from
# the keyboard, and routing the buttons through the same path means the
# prompts, the overwrite check and the undo history are pye's own rather
# than a second implementation that has to be kept in step.
#   save      ^S then Enter — accept the name it pre-fills
#   save as   ^S alone      — leave the prompt open to type a new one
#   find      ^F
#   replace   ^R
BUTTONS = (("save", "\x13\r"), ("save as", "\x13"),
           ("find", "\x06"), ("replace", "\x12"))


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
        self.bar = surfer.scrollbar(GRID_X + GRID_W + 1, 0, term.grid.h)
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


class _Tree:
    """The file list: the current directory, one tappable row a file.

    A row is a GROUP with the handler on it, never a rect with a label
    stacked over — a hit walks UP from the topmost node, so a handler on
    the background never sees a tap that landed on the text. That mistake
    has now been made in three different files in this repo.

    Opening happens by feeding pye its OWN open-file key and the name,
    for the same reason the buttons do: pye then handles the unsaved
    buffer it may be sitting on, which a direct load would have to
    reimplement and get subtly wrong."""

    def __init__(self, group, io):
        self.io = io
        self.rows = surfer.scrollview(4, 22, TREE_W - 8, TREE_H - 26)
        group.add(surfer.rect(0, 0, TREE_W, TREE_H, C_PANEL))
        self.title = surfer.label("", 8, 5, C_DIM, ui.FONT_SMALL)
        group.add(self.title)
        group.add(self.rows)
        self.built = []
        self.cwd = None
        self.fill()

    def fill(self):
        for n in self.built:
            n.detach()
        del self.built[:]
        cwd = os.getcwd()
        self.cwd = cwd
        self.title.set_text(cwd[-26:])
        try:
            names = sorted(os.listdir(cwd))
        except OSError:
            names = []
        folder, page = icons()
        y = 0
        for name in ([".."] if cwd not in ("/", "") else []) + names:
            try:
                d = _is_dir(name)
            except OSError:
                continue
            row = surfer.group(0, y)
            row.set_clip(TREE_W - 12, ROW_H)
            self.rows.add(row)
            self.built.append(row)
            img = folder if d else page
            if img is not None:
                row.add(surfer.sprite(img, 2, (ROW_H - ICON) // 2))
            live = d or is_text(name)
            row.add(surfer.label(name[:22], ICON + 8, (ROW_H - 12) // 2,
                                 C_INK if live else C_DIM, ui.FONT_SMALL))
            if live:
                self._tap(row, name, d)
            y += ROW_H

    def follow(self):
        """Once a frame: pye chdirs when it opens a file from another
        directory, so the list would otherwise be showing somewhere you
        have left. A string compare a frame is cheaper than any scheme
        for being told about it."""
        if os.getcwd() != self.cwd:
            self.fill()

    def _tap(self, node, name, is_dir):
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
                    self.fill()
                else:
                    # ^O, the name, Enter — pye's own open-file path
                    self.io.pending += "\x0f" + name + "\r"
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
    term = vt.Terminal(GRID_W, ui.APP_H, parent=scr.group)
    term.grid.x_pos = GRID_X
    io = _TulipIO(term, scr.group)

    tree_g = surfer.group(0, 0)
    scr.group.add(tree_g)
    tree = _Tree(tree_g, io)

    # the buttons, 2x2 under the tree
    bw, bh = (TREE_W - 18) // 2, 30
    for i, (label, keys) in enumerate(BUTTONS):
        b = surfer.button(6 + (i % 2) * (bw + 6),
                          TREE_H + 8 + (i // 2) * (bh + 6), bw, bh, label)
        scr.group.add(b)
        b.callback = lambda _v, k=keys: _press(io, k)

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
        tree.follow()
        return True

    def quit(_s):
        # close() throws GeneratorExit in, so pye's own finally blocks run
        gen.close()
        term.close()

    scr.frame_cb = frame
    scr.quit_cb = quit
    scr.present()
    return scr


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
