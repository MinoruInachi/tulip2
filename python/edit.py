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
every scroll. So the toolbar is ABOVE the grid rather than floating over
it. (Full width costs nothing measurable either way: a 4/5-width grid
line-scrolls in 398us against 439us at full width, and the hal fast path
only asks that the grid be fully on screen.)

There is no scrollbar. It kept a gutter beside the grid for that reason
and still told you nothing you could not see — a whole document you
scroll with a finger is exactly the case CLAUDE.md's scrollbar rules say
does not need one. Dragging the text is how you move, and it moves the
VIEW one line per cell of travel rather than dragging the caret about.

Several editors run at once — File > New, the launcher, or another
`edit()` at the prompt each open their own app and their own task-bar
slot. They are all called "edit", so each puts its FILENAME on the
second line of its slot (`UIScreen.retitle`); that is the only thing
that tells them apart, and it is why the bar grew a subtitle.

Commands are pye's (Ctrl-S save, Ctrl-Q quit, Ctrl-F find, Ctrl-Z undo —
`man` in the editor's own help, or the project README), plus Tulip's own
Ctrl-R, which reads a file in at the caret. Ctrl-V and Ctrl-Y are the
page keys here, nano-style. Two Tulip-specific notes: Ctrl-C stays the
global interrupt rather than pye's copy, and Esc closes the surfer window
rather than reaching the editor, so quit with Ctrl-Q.

Quitting a buffer with unsaved changes from the task bar's red x raises a
WINDOW — Cancel / Quit / Save and Quit — rather than pye's status-line
y/N/f. That question arrives from a finger, and answering it should not
need a keyboard. It works by refusing the quit (UIScreen.quit honours a
False from the hook) and asking again once the dialog has an answer.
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
# BAR_W was the scrollbar's gutter. There is no scrollbar: on a document
# you scroll with a finger it says nothing you cannot already see, and
# the one place a bar earns its keep is a bounded list you cannot eyeball
# (CLAUDE.md's scrollbar rules — gamma9001's 155-row sound chooser). It
# stays 0 rather than going away because the grid's right edge is a thing
# `make test-edit` checks and a named zero says the gutter was a decision.
BAR_W = 0
TOOL_H = 36                     # the toolbar strip along the top
TOOL_BTN_H = 28
# The toolbar is a GRID: every button the same width, on one pitch. Sized
# to the legend it used to be — max(64, 9*len+16) — which put Files at 64
# and Save As at 79 and left them jostling 4px apart, so the row read as
# one long smear rather than seven things you can hit. Uniform and spaced
# is what makes a row of buttons scannable, and 132px is 19.8mm on the
# panel against a fingertip's 8-10.
TOOL_BTN_W = 132
TOOL_GAP = 14
TOOL_X0 = 8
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
#   Open ^O    \x0f  — pye's open-file prompt, in a new buffer
#   Save ^S    \x13  — writes a named buffer straight out, and asks for
#                     a name only when there is not one yet
#   Save As    \x1c  — KEY_WRITE_AS, which always asks
#   Find ^F    \x06
#   Read In ^R \x12  — a file's contents in AT THE CARET, which is the
#                     other half of Open and asks in the same status-line
#                     prompt. It took ^R off Replace, which keeps the ^H
#                     it already had.
#
# Save As has NO shortcut shown because it has not got one: it is a
# command only this row sends. ^W is already KEY_NEXT in pye's keymap,
# so labelling it ^W would name a key that does something else.
KEY_BUTTONS = (("Open ^O", "\x0f"), ("Save ^S", "\x13"),
               ("Save As", "\x1c"), ("Find ^F", "\x06"),
               ("Read In ^R", "\x12"))


class _TulipIO:
    """pye's io_device: a VT terminal on the glass, keys from surfer."""

    def __init__(self, term, parent=None):
        self.term = term
        self.pending = ""            # characters read but not consumed
        self.editor = None
        self.views = 0               # redraws seen; see on_view
        self.pad = ui.PadCursor()    # a d-pad moves the caret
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
            # A keystroke ends a drag's hold on the view (see _text_drag):
            # the page stays exactly where the finger left it until you go
            # back to the keyboard, and from then on the caret leads again.
            if self.editor is not None:
                self.editor.pin_top = False

    def frame(self):
        """One host frame while the editor is on screen: paint the cursor
        and take whatever was typed. The tick itself belongs to the host
        now, so this does NOT call surfer.tick()."""
        self.term.draw_cursor()
        # The d-pad is polled HERE, once a frame, and never from
        # _collect. surfer.keys() is a queue and draining it twice is
        # harmless, but PadCursor is level-triggered and counts frames —
        # and _collect runs again from inside rd() every time pye asks
        # for a key and finds none, so polling it there made the repeat
        # rate a function of how often the editor happened to look.
        for kind, text, shift in self.pad.poll():
            self.pending += vt.key_bytes(kind, text, shift)
            if self.editor is not None:
                self.editor.pin_top = False
        self._collect()

    # ---- position
    def on_view(self, editor, top, total, height):
        """Called by tulip-pye after every redraw.

        There is no scrollbar to feed any more, but this stays: it is how
        the io device learns WHICH Editor is live (pye makes one per open
        buffer and switches between them), and `views` is a heartbeat —
        it ticks only when pye is back in its main loop, which is what
        lets the quit dialog tell a finished save prompt from a cancelled
        one."""
        self.editor = editor
        self.views += 1

    def _text_drag(self, phase, x, y):
        """Drag on the text: pull the DOCUMENT along with the finger.

        One cell of travel is one line — drag up 50px with a 12px line and
        the page moves 4 lines, which is the same 1:1 contract a
        scrollview gives and what every other full-window scroll in the
        system does. That means moving the VIEW: this used to set
        `cur_line` and let pye's redraw follow it, which is a different
        thing entirely once the caret keeps a margin (see pye's
        display_window) — the window then trails the finger by that margin
        and the text slides at its own rate rather than under your skin.

        So it pins `top_line` for the duration, and letting go puts the
        caret WHERE THE FINGER WAS — the character nearest the lift, not
        the end of the line. The finger pointed at a place, and a place
        is a row and a column; landing at the end of the line instead
        means every touch is followed by arrowing back. Past the end of
        a short line there is nothing to point at, so it clamps there.
        The pin outlasts the drag and is dropped by the next keystroke
        (_collect), so the page stays where you put it.

        A TAP is the same gesture with no travel, so this is also how you
        put the caret somewhere by touching it — down and up in the same
        cell moves the view by zero lines and places the caret."""
        ed = self.editor
        if ed is None:
            return
        cell_h = max(1, self.term.cell_h)
        if phase == surfer.TOUCH_DOWN:
            self._drag_from = (y, ed.top_line)
            ed.pin_top = True
        elif phase == surfer.TOUCH_MOVE and self._drag_from is not None:
            y0, top0 = self._drag_from
            # Truncate toward ZERO, not floor. Python's // rounds down,
            # so 50px of a 12px line is 4 lines dragging one way and 5
            # the other (-50 // 12 == -5) — a scroll that is a line
            # faster upwards than downwards, which is exactly the sort of
            # asymmetry a finger feels and cannot name.
            dy = y - y0
            step = abs(dy) // cell_h
            ed.top_line = top0 - (step if dy > 0 else -step)
            # pye redraws from its key loop, which is suspended in rd()
            # while a drag is happening, so the repaint has to be asked
            # for here or the screen only catches up on the next key.
            ed.display_window()
        elif phase == surfer.TOUCH_UP and self._drag_from is not None:
            self._drag_from = None
            row = max(0, min((y - GRID_Y) // cell_h, self.term.rows - 1))
            line = max(0, min(ed.top_line + row, ed.total_lines - 1))
            ed.cur_line = line
            # the column under the finger, in DOCUMENT terms: the screen
            # is scrolled sideways by ed.margin when a line runs off the
            # right, so the cell you touched is margin + cells across.
            col = (x - GRID_X) // max(1, self.term.cell_w) + ed.margin
            ed.col = max(0, min(col, len(ed.content[line])))
            ed.display_window()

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

    OK opens the file in a NEW EDITOR — its own app, its own task-bar
    slot, beside the one you opened the dialog from. Going to find a
    second file is not usually a wish to stop looking at the first, and
    the machine can hold both: that is what the bar's second line, the
    filename under each `edit`, was built for. (The toolbar's Open ^O is
    still pye's own key and still swaps the buffer inside THIS editor —
    it is pye's command, and its slot list is how pye works.)"""

    def __init__(self, parent, io, on_open):
        self.io = io
        self.on_open = on_open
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
        # Close FIRST, then open: on_open builds a whole new screen and
        # presents it, and the dialog it was called from should be gone
        # rather than left standing over the editor you have just left.
        name = self.sel[0] if self.sel is not None else None
        self.close()
        if name:
            self.on_open(name)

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


CONF_W, CONF_H = 520, 168
CONF_X = (ui.W - CONF_W) // 2
CONF_Y = (ui.APP_H - CONF_H) // 2


class _Confirm:
    """"You have unsaved changes" — a WINDOW, not a status-line question.

    pye asks `File changed! Quit (y/N/f)?` on its own ^Q, and that is
    right for a keyboard: your hands are already there. The task bar's
    red x is not a keystroke. It is a finger, on a machine that may have
    no keyboard plugged in at all, and answering a question it raised
    should not send you looking for one.

    Cancel / Quit / Save and Quit, left to right in the order they do
    progressively more — the harmless one first, where a thumb already
    heading for the x lands, and the one that writes to the disk last
    where reaching for it is deliberate.

    It is modal on the same terms the Files dialog is: a clipped GROUP
    with a handler, so a tap that misses cannot reach the document, and
    the text stays visible behind rather than under a sheet of colour."""

    def __init__(self, parent, on_quit, on_save_quit):
        self.up = False
        self.g = surfer.group(0, 0)
        self.g.hidden = True
        parent.add(self.g)

        scrim = surfer.group(0, 0)
        scrim.set_clip(ui.W, ui.APP_H)
        scrim.on_touch = lambda _p, _x, _y: None
        self.g.add(scrim)

        self.g.add(surfer.rect(CONF_X - 2, CONF_Y - 2, CONF_W + 4,
                               CONF_H + 4, C_DIM))
        self.g.add(surfer.rect(CONF_X, CONF_Y, CONF_W, CONF_H, C_PANEL))
        self.title = surfer.label("", CONF_X + 24, CONF_Y + 30, C_INK,
                                  ui.FONT_MID)
        self.g.add(self.title)
        self.g.add(surfer.label("Unsaved changes will be lost.",
                                CONF_X + 24, CONF_Y + 60, C_DIM,
                                ui.FONT_SMALL))

        bw, bh, gap = 150, 40, 12
        bx = CONF_X + (CONF_W - (3 * bw + 2 * gap)) // 2
        by = CONF_Y + CONF_H - bh - 22
        self.buttons = []
        for label, act in (("Cancel", None), ("Quit", on_quit),
                           ("Save and Quit", on_save_quit)):
            b = surfer.button(bx, by, bw, bh, label)
            b.callback = lambda _v, f=act: self._chose(f)
            self.g.add(b)
            self.buttons.append((label, bx, by, bw, bh))
            bx += bw + gap

    def open(self, name):
        if self.up:                  # already asking: don't ask twice
            return
        self.title.set_text("Save %s before quitting?" % name)
        self.g.hidden = False
        self.up = True

    def close(self):
        self.g.hidden = True
        self.up = False

    def _chose(self, f):
        self.close()
        if f is not None:
            f()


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


class Edit(ui.App):
    """The editor as an app: the host drives pye's generator one frame at
    a time, and it quits when that generator finishes or when the task
    bar's x takes it away.

    `edit()` below is what you call; this is what it builds. Several are
    alive at once -- the bar names them edit, edit 2, edit 3 -- so
    nothing here may be a module-level singleton."""

    def __init__(self, names, tab_size=4, undo=50):
        # build() runs inside App.__init__, so what it needs is set first
        self.names, self.tab_size, self.undo = names, tab_size, undo
        ui.App.__init__(self)

    def build(self):
        names, tab_size, undo = self.names, self.tab_size, self.undo
        scr = self.ui
        term = vt.Terminal(GRID_W, GRID_H, parent=scr.group)
        term.grid.x_pos = GRID_X
        term.grid.y_pos = GRID_Y
        io = _TulipIO(term, scr.group)

        # ---- the toolbar. Files and New are ours; the rest are keystrokes.
        files = _Files(scr.group, io,
                       lambda name: edit(name, tab_size=tab_size, undo=undo))
        row = [("Files", lambda: files.open()),
               ("New", lambda: edit(tab_size=tab_size, undo=undo))]
        row += [(label, (lambda k=keys: _press(io, k)))
                for label, keys in KEY_BUTTONS]
        x = TOOL_X0
        ty = (TOOL_H - TOOL_BTN_H) // 2
        tools = []
        for label, act in row:
            b = surfer.button(x, ty, TOOL_BTN_W, TOOL_BTN_H, label)
            scr.group.add(b)
            b.callback = lambda _v, f=act: f()
            tools.append((label, x, ty, TOOL_BTN_W, TOOL_BTN_H))
            x += TOOL_BTN_W + TOOL_GAP

        # ---- quitting a dirty buffer, and the quit that can say no.
        #
        # `armed` is a save that has been asked for and not yet come back.
        # The signal it waits on is io.views: pye redraws from its MAIN loop
        # and not from inside line_edit, so the counter moving means the save
        # prompt has been answered — and then the buffer is either clean (it
        # wrote: take the app) or still dirty (the prompt was CANCELLED). The
        # cancel case is the whole reason this watches a heartbeat rather
        # than just waiting for the buffer to go clean: a cancelled Save and
        # Quit must not lie in wait and quit the next time you save by hand.
        state = {"force": False, "armed": False, "views": 0, "go": False}

        def dirty():
            ed = io.editor
            return ed is not None and ed.hash != ed.hash_buffer()

        def do_quit():
            # NOT scr.quit() from here. This runs inside surfer's touch
            # dispatch, from a button that lives in the very group quit()
            # destroys — the same "do not destroy the node whose handler is
            # running" rule the task bar's Apps toggle is built around. Ask
            # the next frame to do it instead; that call comes from ui.tick,
            # with no live handler underneath it.
            state["force"] = True
            state["go"] = True

        def save_then_quit():
            # a button is a keystroke, the same bargain the toolbar makes:
            # pye's own write path, so the Save As prompt for an unnamed
            # buffer and the overwrite check for a named one are its rather
            # than a second copy here that has to be kept in step. ^S ALONE:
            # it writes a named buffer outright now, and the Enter this used
            # to send to accept the pre-filled name lands in the document as
            # a newline instead — saving the file and re-dirtying it in the
            # same breath, so the quit never came.
            _press(io, "\x13")
            state["armed"] = True
            state["views"] = io.views

        confirm = _Confirm(scr.group, do_quit, save_then_quit)

        # ...and the dialogs go ABOVE the toolbar they were opened from, or a
        # scrim is under the buttons and a tap on Files while it is open runs
        # straight through the modal.
        for dlg in (files.g, confirm.g):
            dlg.detach()
            scr.group.add(dlg)

        # What this editor put on screen, for anything that has to find it
        # again: `make test-edit` taps these, and they are reachable from the
        # REPL too. surfer's nodes cannot be walked from Python, so a screen
        # that wants to be driven has to say what it drew — the same answer
        # taskbar.layout() gives.
        scr.files = files
        scr.tools = tools
        scr.confirm = confirm
        scr.term = term              # the grid a drag test has to aim at
        scr.io = io

        # pye takes a tuple of "slots": a str is a filename, anything else
        # iterable is buffer content — so [""] is one empty line.
        gen = pye_edit(names or ([""],), tab_size=tab_size, undo=undo,
                       io_device=io)

        self.gen = gen
        self.io = io
        self.term = term
        self.files = files
        self.confirm = confirm
        self.state = state
        self.dirty = dirty
        # ^Q quits the app (ui._take_quit_key) -- but not while one of
        # pye's own prompts is open, where ^Q is the only Cancel there is.
        scr.holds_quit_key = lambda: getattr(io.editor, "prompting", False)

    def frame(self):
        io, state = self.io, self.state
        if state["go"]:
            return False             # the dialog said Quit
        io.frame()
        try:
            next(self.gen)
        except StopIteration:
            return False             # pye quit: take the app with it
        if self.files.up:
            self.files.follow()
        if state["armed"] and io.views > state["views"]:
            state["armed"] = False
            if not self.dirty():
                state["force"] = True
                return False         # saved: the host quits us
        # the name on the task bar's second line. Compared here and only
        # written when it moves: retitle() REBUILDS the strip.
        ed = io.editor
        self.ui.retitle(_basename(getattr(ed, "fname", "")) if ed else "")
        return True

    def closing(self):
        if not self.state["force"] and self.dirty():
            # Refuse, and ask. UIScreen.quit honours a False here by
            # leaving the app alone entirely -- nothing is torn down, so
            # the dialog has a live editor behind it to go back to.
            self.confirm.open(_basename(getattr(self.io.editor, "fname", "")))
            return False
        # close() throws GeneratorExit in, so pye's own finally blocks run
        self.gen.close()
        self.term.close()


def reload(path):
    """Tell any editor showing `path` to re-read it from disk.

    -> [(app name, "reloaded" | "unsaved" )], so a caller can SAY what
    happened. friend calls this after writing an app: without it you edit
    a file, ask friend to change it, and the editor is still showing the
    version from before — with a save button that would put it back.

    **A DIRTY BUFFER IS NEVER CLOBBERED.** Somebody's unsaved typing is
    worth more than staying in step with the file, so a buffer with
    changes is reported and left exactly as it was; the caller tells them
    to save or discard. That is the same judgement the quit dialog makes.

    Nothing here reaches into pye's drawing. `get_file` is pye's own
    loader, `hash_buffer` is its own idea of clean, and clearing
    `scrbuf`/`shown_top` is how this fork already forces a full repaint
    (see display_window) — NOT `redraw()`, which resets the cursor
    somewhere else entirely.
    """
    import ui
    out = []
    for scr in ui.apps():
        if getattr(scr, "app", None) != "edit":
            continue
        app = getattr(scr, "owner", None)
        ed = getattr(getattr(app, "io", None), "editor", None)
        fname = getattr(ed, "fname", "") if ed is not None else ""
        if not fname or not _same_file(fname, path):
            continue
        if ed.hash != ed.hash_buffer():
            out.append((scr.name, "unsaved"))
            continue
        try:
            ed.get_file(fname)
        except OSError:
            continue                 # gone from under us; leave the buffer
        ed.hash = ed.hash_buffer()
        ed.total_lines = len(ed.content)
        ed.scrbuf = [(False, "\x00")] * len(ed.scrbuf)
        ed.shown_top = None          # a full repaint, not a scroll
        out.append((scr.name, "reloaded"))
    return out


def _same_file(a, b):
    """Do these two names mean the same file?

    Comparing absolute strings is not enough and the failure is not
    exotic: on macOS `/tmp` is a symlink to `/private/tmp`, so a caller
    saying /tmp/x/main.py and an editor whose cwd resolved to
    /private/tmp/x never match and the reload silently does nothing.

    So ask the FILESYSTEM when it can answer. os.stat's inode and device
    identify a file through any number of symlinks; FAT — which is what
    the device's user partition is — reports 0 for both, so they are only
    trusted when nonzero, and the string compare stays the fallback.
    """
    if _abspath(a) == _abspath(b):
        return True
    try:
        sa, sb = os.stat(a), os.stat(b)
    except OSError:
        return False
    return len(sa) > 2 and bool(sa[1]) and (sa[1], sa[2]) == (sb[1], sb[2])


def _abspath(p):
    """os.path.abspath, which MicroPython does not have."""
    if p.startswith("/"):
        return p
    try:
        cwd = os.getcwd()
    except OSError:
        return p
    return (cwd.rstrip("/") + "/" + p) if cwd != "/" else "/" + p


def edit(*names, tab_size=4, undo=50):
    """edit('file.py') to open a file (created on save if new), edit() for
    an empty buffer that asks for a name when you save.

    Returns the UIScreen, which is what every caller here has always been
    handed; the app itself is `scr.owner`."""
    if pye_edit is None:
        raise ImportError("tulip-pye is not in this build")
    app = Edit(names, tab_size=tab_size, undo=undo)
    app.present()
    return app.ui


def _basename(path):
    """The bar has room for a name, not a path. An unnamed buffer says so
    rather than showing an empty line, which reads as a bug."""
    if not path:
        return "(new)"
    cut = path.rfind("/")
    return path[cut + 1:] if cut >= 0 else path


def _press(io, keys):
    """A button is a keystroke, and that is the whole implementation.

    It used to have a special case here — Save sent ^S+Enter to accept
    the name pye pre-filled, and had to withhold the Enter for a buffer
    with no name yet, or it would answer an empty prompt and save
    nothing. pye's ^S writes a named buffer outright now, so the Enter
    and the special case both went with it."""
    io.pending += keys
