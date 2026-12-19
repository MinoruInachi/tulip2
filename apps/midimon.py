"""midimon — what is arriving on MIDI in, raw and in English.

    import midimon

One line per message: when it arrived, the bytes as hex, what kind it is,
which channel, and what it means. The bytes are there because a monitor
that only shows its own interpretation is no use for the case you reach
for a monitor in — something arriving that you did not expect. The
English is there because counting nibbles is not why you have a screen.

A TEXTGRID with scrollback, which is the console's own mechanism: drag
the text to look back, and a new message snaps to the bottom the way a
terminal does. Enabling scrollback installs the grid's touch handler, so
the drag is surfer's and this app writes no scrolling code at all — and
must not set `on_touch` on the grid, which would take that away.

The subscription is the point of the app, so it is taken at build and
dropped in `quit`: `midi.add` is host-wide and a dead screen still being
handed controller messages is a traceback per knob move.

PAUSE stops the scroll, not the capture. A monitor you cannot freeze is a
monitor you cannot read while something is moving, and freezing by
unsubscribing would lose exactly the messages you were trying to see —
they keep landing in the log and the view stays where you left it.
"""
import time

import surfer

import midi
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BAR_H = F(40)
C_BG = surfer.rgb(16, 17, 22)
C_BAR = surfer.rgb(40, 43, 52)
C_INK = surfer.rgb(226, 229, 236)
C_DIM = surfer.rgb(126, 132, 146)
C_GRID_BG = surfer.rgb(12, 13, 17)

# One colour per kind, so a stream of notes reads as a shape rather than
# as text you have to parse. Anything unnamed gets the default ink.
KIND_COLOR = {
    midi.NOTE_ON: surfer.rgb(120, 220, 140),
    midi.NOTE_OFF: surfer.rgb(96, 150, 110),
    midi.CC: surfer.rgb(120, 180, 250),
    midi.PROGRAM: surfer.rgb(238, 190, 90),
    midi.BEND: surfer.rgb(210, 140, 240),
    midi.TOUCH: surfer.rgb(240, 150, 130),
    midi.POLY_TOUCH: surfer.rgb(240, 150, 130),
}
KIND_NAME = {
    midi.NOTE_ON: "note on", midi.NOTE_OFF: "note off", midi.CC: "cc",
    midi.PROGRAM: "program", midi.BEND: "bend", midi.TOUCH: "touch",
    midi.POLY_TOUCH: "poly touch",
}

NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

# The handful of controllers worth naming. Not a full table on purpose:
# the number is what you are looking for, and 128 mostly-unused names
# would push the value off the line.
CC_NAME = {
    0: "bank", 1: "mod wheel", 7: "volume", 10: "pan", 11: "expression",
    64: "sustain", 65: "portamento", 71: "resonance", 74: "cutoff",
    91: "reverb", 93: "chorus", 120: "all sound off", 121: "reset all",
    123: "all notes off",
}


def note_name(n):
    """60 -> C4, the convention every DAW prints."""
    return "%s%d" % (NOTES[n % 12], n // 12 - 1)


def describe(m):
    """What the message means, in words."""
    if m.kind == midi.CC:
        cc, val = m.cc
        nm = CC_NAME.get(cc)
        return "ctrl %d%s = %d" % (cc, " (%s)" % nm if nm else "", val)
    if m.kind == midi.NOTE_ON and m.b:
        return "%s (%d) vel %d" % (note_name(m.a), m.a, m.b)
    if m.kind in (midi.NOTE_OFF, midi.NOTE_ON):
        # a note-on with velocity 0 IS a note-off; midi.py already reports
        # it that way, and saying so here is what stops the reader
        # wondering why their keyboard sends no note-offs
        return "%s (%d)%s" % (note_name(m.a), m.a,
                              " [vel 0]" if m.kind == midi.NOTE_ON else "")
    if m.kind == midi.POLY_TOUCH:
        return "%s (%d) pressure %d" % (note_name(m.a), m.a, m.b or 0)
    if m.kind == midi.TOUCH:
        return "pressure %d" % m.a
    if m.kind == midi.PROGRAM:
        return "program %d" % m.a
    if m.kind == midi.BEND:
        # 14-bit, centre 8192, and shown as a signed offset because that
        # is what a wheel does
        return "%+d" % (((m.b or 0) << 7 | m.a) - 8192)
    return ""


def hexes(data):
    return " ".join("%02X" % b for b in data)


class Log:
    """An append-only text area on a textgrid, with history.

    Columns are fixed and written as separate coloured runs — one
    `set_cells` call each, which is what that call is for: no shadow to
    keep in step, so the whole loop is in C."""

    # (start, width). Sized to what actually arrives: a channel message
    # is one to three bytes, so 12 columns holds four with a space to
    # spare and the description starts where the eye can find it. The
    # ring caps a message at 8 bytes and drops sysex, so nothing longer
    # gets here to be truncated.
    #      time       bytes      kind       ch     what
    COLS = ((0, 9), (10, 12), (23, 11), (35, 4), (40, None))

    def __init__(self, grid, cols, rows):
        self.grid = grid
        self.cols = cols
        self.rows = rows
        self.row = 0
        self.paused = False

    def line(self, fields, colour):
        """`fields` is one string per column."""
        if self.row >= self.rows:
            self.grid.grid_scroll(1)
            self.row = self.rows - 1
        r = self.row
        self.grid.set_row(r, " " * self.cols)      # clear the row first
        for (x, w), text in zip(self.COLS, fields):
            if not text:
                continue
            room = (self.cols - x) if w is None else w
            self.grid.set_cells(x, r, text[:room],
                               colour if x == self.COLS[2][0] else C_INK,
                               C_GRID_BG)
        self.row += 1

    def clear(self):
        for r in range(self.rows):
            self.grid.set_row(r, " " * self.cols)
        self.row = 0


class Midimon(ui.App):
    def build(self):
        scr = self.ui
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        scr.add(surfer.rect(0, 0, W, BAR_H, C_BAR))

        cell = surfer.font(ui.FONT_MONO)
        cols = W // cell.cell_w
        rows = (H - BAR_H - cell.cell_h) // cell.cell_h  # one row for titles
        grid = surfer.textgrid(cols, rows, C_INK, C_GRID_BG, ui.FONT_MONO)
        grid.y_pos = BAR_H + cell.cell_h
        scr.add(grid)
        # Ten screens of history, then less if the heap says no — the same
        # ladder and the same reason as tulip's console.
        for mult in (10, 4, 2):
            if grid.scrollback(mult):
                break

        titles = surfer.textgrid(cols, 1, C_DIM, C_BG, ui.FONT_MONO)
        titles.y_pos = BAR_H
        scr.add(titles)
        head = [" "] * cols
        for (x, _w), t in zip(Log.COLS,
                              ("time", "bytes", "kind", "ch", "what")):
            for i, ch in enumerate(t):
                if x + i < cols:
                    head[x + i] = ch
        titles.set_row(0, "".join(head))

        self.log = Log(grid, cols, rows)
        self.grid = grid
        self.rows = rows
        self.n = 0
        self.t0 = None

        self.count = surfer.label("0 messages", F(12), F(12), C_INK,
                                  ui.FONT_SMALL)
        scr.add(self.count)

        self.pause_b = surfer.button(W - F(210), F(5), F(96), F(30),
                                     "Pause")
        clear_b = surfer.button(W - F(106), F(5), F(96), F(30), "Clear")
        scr.add(self.pause_b)
        scr.add(clear_b)
        self.pause_b.callback = self.on_pause
        clear_b.callback = self.on_clear

        midi.add(self.heard)

    def on_pause(self, _v=None):
        self.log.paused = not self.log.paused
        self.pause_b.label = "Resume" if self.log.paused else "Pause"

    def on_clear(self, _v=None):
        self.log.clear()
        self.n = 0
        self.count.set_text("0 messages")

    def stamp(self):
        """Seconds since the first message, which is the number you
        actually want — wall-clock time tells you nothing about whether
        two messages arrived together.

        `time` is imported at MODULE level and that is not a style
        preference: an `import` of a BUILT-IN C module inside a hot
        function costs 54 ms on the P4X, because a builtin with a const
        globals dict is never stored in sys.modules and every import
        re-resolves and rebuilds it. This runs once per MIDI message;
        with the import inside, a pitch-bend sweep needed five seconds
        of CPU per second of input and starved I2S."""
        now = time.ticks_ms()
        if self.t0 is None:
            self.t0 = now
        return "%8.3f" % (time.ticks_diff(now, self.t0) / 1000.0)

    def heard(self, m):
        self.n += 1
        self.count.set_text("%d message%s"
                            % (self.n, "" if self.n == 1 else "s"))
        if self.log.paused:
            return
        self.log.line((self.stamp(), hexes(m.data),
                       KIND_NAME.get(m.kind, "0x%02X" % m.kind),
                       "%d" % m.chan, describe(m)),
                      KIND_COLOR.get(m.kind, C_INK))

    def closing(self):
        # give the subscription back: it closes over this screen's grid
        midi.remove(self.heard)


app = Midimon().present()
# what it drew, for anything driving it (surfer nodes cannot be walked
# from Python — the same answer taskbar.layout() gives)
scr = app.ui
scr.log = app.log
scr.grid = app.grid
scr.heard = app.heard
scr.rows = app.rows
scr.app_obj = app

if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
    ui.run_standalone()
