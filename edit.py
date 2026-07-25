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
        return pye_edit(names or ([""],), tab_size=tab_size, undo=undo,
                        io_device=_TulipIO(term))
    finally:
        term.close()
