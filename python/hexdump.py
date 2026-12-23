"""hexdump("x.bin") at the prompt: what is in a file, byte by byte.

`hexdump -C`'s layout, on a textgrid: the offset, the bytes in hex, and
the same bytes as text, a `.` for anything that is not printable ASCII.
The last line is the length, as it is there. Two differences: repeated
lines are all shown rather than folded into a `*`, because the scroll
position has to mean an offset, and a screen too narrow for sixteen
bytes a row shows eight, or four.

    up / down           a row
    PgUp / PgDn         a screenful
    Home / End          the first byte, the last
    a finger, a wheel   drag it
    q, Esc              close it (^Q works too)

READ ONLY, and the file is never held in memory: the rows on screen are
read when they are drawn, so its size does not matter. It is not in the
launcher, since there is nothing to show without a file.
"""
import binascii

import surfer

import ui

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(14, 16, 22)
C_HEAD = surfer.rgb(32, 38, 54)
C_INK = surfer.rgb(226, 231, 242)
C_DIM = surfer.rgb(126, 136, 160)
C_TEXT = surfer.rgb(140, 226, 168)

# a byte as one character of the right-hand column
_TEXT = "".join(chr(b) if 32 <= b < 127 else "." for b in range(256))


def _hex_w(per):
    """Columns the hex takes: two digits and a space each, and a second
    space between the halves."""
    return per * 3


def _row_w(per):
    return 8 + 2 + _hex_w(per) + 2 + per + 2


def row(at, data, per):
    """(offset, hex, text) for one row, as `hexdump -C` spells it."""
    half = per // 2
    a, b = data[:half], data[half:]
    h = binascii.hexlify(a, " ").decode()
    if b:
        h += "  " + binascii.hexlify(b, " ").decode()
    return "%08x" % at, h, "|" + "".join([_TEXT[c] for c in data]) + "|"


class Hexdump(ui.App):
    def __init__(self, path):
        # build() runs inside App.__init__, so what it needs is set first.
        # A file that will not open raises here, before there is a screen.
        self.path = path
        self.f = open(path, "rb")
        try:
            self.size = self.f.seek(0, 2)
            ui.App.__init__(self, multi=True)
        except BaseException:
            self.f.close()
            raise

    def build(self):
        face = surfer.font(ui.FONT_MONO)
        self.ch = face.cell_h
        cols = W // face.cell_w
        self.cols = cols
        self.per = 4
        for n in (16, 8):
            if _row_w(n) <= cols:
                self.per = n
                break
        self.vis = H // self.ch - 1          # rows under the header
        # the last row is the length, which holds no bytes
        self.rows = (self.size + self.per - 1) // self.per + 1
        self.top = 0
        self.lines = [""] * self.vis         # what is drawn: a grid
        self.head_text = ""                  # cannot be read back

        x = (W - cols * face.cell_w) // 2
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.rect(0, 0, W, self.ch, C_HEAD))
        # The header is a grid of its own, so that scrolling the rows is
        # one grid_scroll with nothing to put back afterwards.
        self.head = surfer.textgrid(cols, 1, C_INK, C_HEAD, ui.FONT_MONO)
        self.head.x_pos = x
        self.ui.add(self.head)
        self.grid = surfer.textgrid(cols, self.vis, C_INK, C_BG, ui.FONT_MONO)
        self.grid.x_pos = x
        self.grid.y_pos = self.ch
        self.grid.on_touch = self.touch
        self.ui.add(self.grid)
        self.pads = ui.PadCursor()
        self.drag = None                     # (finger y, top) at the touch
        self.push = 0                        # wheel travel not yet a row
        self.draw(range(self.vis))
        self.ui.retitle(self.path.rstrip("/").split("/")[-1])

    # ---- drawing
    def draw(self, which):
        g, per = self.grid, self.per
        for i in which:
            at = (self.top + i) * per
            g.set_cells(0, i, " " * self.cols, C_INK, C_BG)
            self.lines[i] = ""
            if self.top + i >= self.rows:
                continue
            if self.top + i == self.rows - 1:
                self.lines[i] = "%08x" % self.size
                g.set_cells(0, i, self.lines[i], C_DIM, C_BG)
                continue
            self.f.seek(at)
            off, h, text = row(at, self.f.read(per), per)
            g.set_cells(0, i, off, C_DIM, C_BG)
            g.set_cells(10, i, h, C_INK, C_BG)
            g.set_cells(12 + _hex_w(per), i, text, C_TEXT, C_BG)
            self.lines[i] = off + "  " + h + " " * (
                _hex_w(per) + 2 - len(h)) + text
        self.draw_head()

    def draw_head(self):
        end = min(self.size, (self.top + self.vis) * self.per)
        pos = "%d bytes  %3d%%" % (self.size, end * 100 // self.size
                                   if self.size else 100)
        room = self.cols - len(pos) - 3
        name = self.path
        if len(name) > room:                 # the end of a path is the name
            name = ".." + name[-max(0, room - 2):]
        self.head_text = " %s%s%s " % (
            name, " " * max(1, self.cols - 2 - len(name) - len(pos)), pos)
        self.head.set_cells(0, 0, self.head_text[:self.cols], C_INK, C_HEAD)

    def go(self, top):
        """Put row `top` at the top, as near as the file allows."""
        top = max(0, min(top, self.rows - self.vis))
        d = top - self.top
        if d == 0:
            return
        self.top = top
        if abs(d) >= self.vis:
            return self.draw(range(self.vis))
        # a short move shifts what is there and draws only what it exposed
        self.grid.grid_scroll(d)
        if d > 0:
            self.lines = self.lines[d:] + [""] * d
            self.draw(range(self.vis - d, self.vis))
        else:
            self.lines = [""] * -d + self.lines[:d]
            self.draw(range(-d))

    # ---- input
    def touch(self, phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            self.drag = (y, self.top)
        elif phase == surfer.TOUCH_MOVE and self.drag:
            # int(), not //: a drag must go as far one way as the other
            self.go(self.drag[1] + int((self.drag[0] - y) / self.ch))
        elif phase == surfer.TOUCH_UP:
            self.drag = None

    def frame(self):
        page = self.vis - 1                  # one row stays, to read on from
        for kind, text, _shift, _ctrl in surfer.keys() + self.pads.poll():
            if kind == surfer.KEY_UP:
                self.go(self.top - 1)
            elif kind == surfer.KEY_DOWN:
                self.go(self.top + 1)
            elif kind == surfer.KEY_PGUP:
                self.go(self.top - page)
            elif kind == surfer.KEY_PGDN:
                self.go(self.top + page)
            elif kind == surfer.KEY_HOME:
                self.go(0)
            elif kind == surfer.KEY_END:
                self.go(self.rows)
            elif kind == surfer.KEY_ESC or (kind == surfer.KEY_TEXT
                                            and text == "q"):
                return False
        for _x, _y, _dx, dy in surfer.wheel():
            self.push -= dy
        n = int(self.push / self.ch)
        if n:
            self.push -= n * self.ch
            self.go(self.top + n)
        return True

    def closing(self):
        self.f.close()


def hexdump(path):
    """Open `path` in the viewer. Raises OSError if it cannot be read."""
    import os
    if os.stat(path)[0] & 0x4000:
        raise OSError("%s is a folder" % path)
    Hexdump(path).present()
