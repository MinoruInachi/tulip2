"""edit('file.py') — the pye editor, on Tulip's screen.

pye (robert-hh's Micropython-Editor, MIT) is written against a terminal:
it writes VT escape sequences and reads keystrokes as characters. Nothing
about it knows what a textgrid is. So this module supplies the two ends —
vt.Terminal for the output, surfer's key queue mapped to VT sequences for
the input — and hands pye an io_device that joins them.

The loop is pye's, and it blocks in rd() waiting for a keystroke, so that
is where Tulip's frame pump lives: every wait tick advances surfer and
paints the cursor. Closing the window returns ^Q, which pye reads as quit,
so the editor never outlives its screen.

Commands are pye's (Ctrl-S save, Ctrl-Q quit, Ctrl-F find, Ctrl-Z undo —
`man` in the editor's own help, or the project README). Two Tulip-specific
notes: Ctrl-C stays the global interrupt rather than pye's copy, and Esc
closes the surfer window rather than reaching the editor, so quit with
Ctrl-Q.
"""
import surfer

import vt

try:
    from tulip_pye import pye_edit
except ImportError:
    pye_edit = None


class _TulipIO:
    """pye's io_device: a VT terminal on the glass, keys from surfer."""

    def __init__(self, term):
        self.term = term
        self.pending = ""            # characters read but not consumed
        # surfer's scrollbar, on top of the terminal grid. The editor
        # tells us where it is (on_view); dragging tells it where to go.
        self.bar = surfer.scrollbar(term.grid.w - 10, 0, term.grid.h)
        surfer.screen().add(self.bar)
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
        while not self.pending:
            self._pump()
        ch = self.pending[0]
        self.pending = self.pending[1:]
        return ch

    def rd_raw(self):
        return self.rd()

    def _pump(self):
        """One frame while waiting for a keystroke. This is what keeps the
        screen alive inside pye's blocking loop."""
        self.term.draw_cursor()
        if not surfer.tick():
            self.pending += "\x11"   # window closed: pye reads ^Q as quit
            return
        for kind, text, shift in surfer.keys():
            self.pending += vt.key_bytes(kind, text, shift)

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


def edit(*names, tab_size=4, undo=50):
    """edit('file.py') to open a file (created on save if new), edit() for
    an empty buffer that asks for a name when you save."""
    if pye_edit is None:
        raise ImportError("tulip-pye is not in this build")
    term = vt.Terminal()
    try:
        # pye takes a tuple of "slots": a str is a filename, anything else
        # iterable is buffer content — so [""] is one empty line.
        io = _TulipIO(term)
        return pye_edit(names or ([""],), tab_size=tab_size, undo=undo,
                        io_device=io)
    finally:
        io.bar.detach()
        term.close()
