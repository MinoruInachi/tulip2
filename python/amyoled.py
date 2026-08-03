"""amyoled — the AMYboard's 128x128 OLED, emulated on Tulip's screen.

An AMYboard has a small square OLED over i2c, and a sketch draws on it
with `amyboard.display.text(...)` / `.fill_rect(...)` / `.show()` —
MicroPython `framebuf` calls, because on the board the display object IS
a framebuf. tulipcc's `amyboard.py` has the same class for the web
simulator, where it is a GS4_HMSB framebuf pushed into a canvas.

Tulip has neither: `framebuf` is not in these builds, and a surfer Image
cannot be written per pixel from Python. So this is the same API over
what surfer DOES have — one 128x128 image, drawn into with `fill()`
rectangles, shown by a sprite scaled up whole pixels. Three things fall
out of that and all three are the reason this file is worth reading:

- **A RECTANGLE IS THE PRIMITIVE, so text is drawn as runs.** A glyph is
  eight columns of eight bits; a column becomes at most four `fill()`
  calls (one per run of set bits) instead of eight pixel writes, which
  is what keeps a line of text to ~120 calls rather than ~400.
  `surf_image_fill` is a plain C loop over the rect — no DMA setup, no
  per-op floor — so the cost really is the MicroPython call count.
- **THE FACE IS THE PANEL'S OWN.** The table below is petme128, the 8x8
  font `framebuf.text()` draws with, so a sketch's layout lands on the
  same pixels here as on the glass. An emulation whose letters are a
  different width is a layout you cannot trust.
- **NOTHING CAN BE READ BACK.** A surfer Image is write-only from
  Python, so `pixel(x, y)` with no colour returns None rather than the
  pixel, and `scroll()` goes via a scratch image. A sketch that reads
  the framebuffer back gets None; nothing in AMYboard World's sketches
  does, and the honest failure is better than a shadow buffer costing
  16 KB and a Python write on every fill.

Sixteen grey levels, because that is what an SSD1327 has: `col` is
0..255 as framebuf's is, quantized to the panel's real ramp, and tinted
the pale blue-white a white OLED actually looks like rather than pure
grey.
"""
import binascii

import surfer

WIDTH = HEIGHT = 128
LINEHEIGHT = 12          # amyboard.Display.LINEHEIGHT — what message() uses
CELL = 8                 # the font's cell, in both directions

# petme128, from micropython/extmod/font_petme128_8x8.h (MIT): 96 glyphs,
# space (32) to DEL (127), eight bytes each, one byte per COLUMN with bit
# 0 the TOP row. Base64 rather than 768 escaped bytes because it is a
# constant that will never change and 13 lines beats 48.
#
# Regenerate (from the repo root) with:
#   python3 -c 'import re,base64;d=open("micropython/extmod/font_petme128_8x8.h").read();
#   print(base64.b64encode(bytes(int(v,16) for v in re.findall(r"0x([0-9a-fA-F]{2})",
#   d.split("{",1)[1].rsplit("}",1)[0]))).decode())'
_FONT = binascii.a2b_base64(
    "AAAAAAAAAAAAAABPTwAAAAAHBwAABwcAFH9/FBR/fxQAJC5razoSAABjMxgMZmMAADJ/TU13clAA"
    "AAAEBgMBAAAAHD5jQQAAAABBYz4cAAAIKj4cHD4qCAAICD4+CAgAAACA4GAAAAAACAgICAgIAAAA"
    "AGBgAAAAAEBgMBgMBgIAPn9JRX8+AABARH9/QEAAAGJzUUlPRgAAImNJSX82AAAYGBQWf38QACdn"
    "RUV9OQAAPn9JSXsyAAADA3l9BwMAADZ/SUl/NgAAJm9JSX8+AAAAACQkAAAAAACA5GQAAAAACBw2"
    "Y0FBAAAUFBQUFBQAAEFBYzYcCAAAAgNRWQ8GAAA+f0FNTy4AAHx+Cwt+fAAAf39JSX82AAA+f0FB"
    "YyIAAH9/QWM+HAAAf39JSUFBAAB/fwkJAQEAAD5/QUl7OgAAf38ICH9/AAAAQX9/QQAAACBgQX8/"
    "AQAAf38cNmNBAAB/f0BAQEAAAH9/BgwGf38Af38OHH9/AAA+f0FBfz4AAH9/CQkPBgAAHj8hYX9e"
    "AAB/fxk5b0YAACZvSUl7MgAAAQF/fwEBAAA/f0BAfz8AAB8/YGA/HwAAf38wGDB/fwBjdxwcd2MA"
    "AAcPeHgPBwAAYXFZTUdDAAAAf39BQQAAAAIGDBgwYEAAAEFBf38AAAAIDAYGDAgAwMDAwMDAwMAA"
    "AAEDBgQAAAAgdFRUfHgAAH9/RER8OAAAOHxERGwoAAA4fEREf38AADh8VFRcWAAACH5/CQMCAACY"
    "vKSk/HwAAH9/BAR8eAAAAAB9fQAAAABAwICA/X0AAH9/MDhsRAAAAEF/f0AAAAB8fBgwGHx8AHx8"
    "BAR8eAAAOHxERHw4AAD8/CQkPBgAABg8JCT8/AAAfHwEBAwIAABIXFRUdCAABAQ/f0RkIAAAPHxA"
    "QHw8AAAcPGBgPBwAABx8MBgwfBwARGw4OGxEAACcvKCg/HwAAERkdFxMRAAACAg+d0FBAAAAAP//"
    "AAAAAEFBdz4ICAAAAgMBAwIDAapVqlWqVapV")

# The panel's sixteen levels, built on FIRST USE and not at import: a
# surfer call before `surfer.init()` is the store fault documented in
# CLAUDE.md ("nothing may call surfer BEFORE init"), and a module-level
# `surfer.rgb` is exactly the shape that bug had.
_RAMP = []


def _ramp():
    if not _RAMP:
        for i in range(16):
            v = i * 17
            # a white OLED is not grey — it is a cold blue-white, and at
            # 3x on a dark panel the difference is the whole look of it
            _RAMP.append(surfer.rgb(v * 216 // 255, v * 238 // 255, v))
    return _RAMP


class Display:
    """The AMYboard `Display`, drawing into a surfer image.

    Same names and same argument order as tulipcc's, so a sketch cannot
    tell which one it has. `show()` is where the change reaches the
    glass: everything before it writes into the image, and the sprite is
    told once that its pixels moved."""

    WIDTH = WIDTH
    HEIGHT = HEIGHT
    LINEHEIGHT = LINEHEIGHT

    def __init__(self, parent, x, y, scale=3):
        self.img = surfer.image_new(WIDTH, HEIGHT)
        self.sprite = surfer.sprite(self.img, x, y)
        # WHOLE pixels. A fractional scale resamples 8px letters into
        # something with grey edges, which is the one thing a pixel
        # display must not look like.
        self.sprite.scale = float(int(scale))
        parent.add(self.sprite)
        self._scratch = None       # made on the first scroll(), if ever
        # Resolved once, and tolerated missing: see show() for what it is
        # for. A surfer checkout older than the flush lands here as None
        # rather than an AttributeError on the first frame.
        self._flush = getattr(self.img, "flush", None)
        self.fill(0)
        self.show()

    # ---- what a caller of framebuf would ask ------------------------
    @property
    def buffer(self):
        """None: there is no bytearray behind this one. A sketch poking
        at raw bytes is on the board, not here."""
        return None

    @property
    def available(self):
        return True

    def _c(self, col):
        try:
            v = int(col)
        except (TypeError, ValueError):
            v = 255
        if v < 0:
            v = 0
        elif v > 255:
            v = 255
        return _ramp()[v >> 4]

    # ---- drawing primitives -----------------------------------------
    def fill(self, col):
        self.img.fill(self._c(col))

    def fill_rect(self, x, y, w, h, col):
        if w > 0 and h > 0:
            self.img.fill(self._c(col), int(x), int(y), int(w), int(h))

    def pixel(self, x, y, col=None):
        """Write a pixel — or, with no colour, answer None.

        framebuf's `pixel(x, y)` READS, and this cannot: a surfer Image
        has no way back out to Python. Returning None rather than
        raising keeps a sketch that only ever writes working, which is
        all of them."""
        if col is None:
            return None
        self.img.fill(self._c(col), int(x), int(y), 1, 1)

    def hline(self, x, y, w, col):
        self.fill_rect(x, y, w, 1, col)

    def vline(self, x, y, h, col):
        self.fill_rect(x, y, 1, h, col)

    def rect(self, x, y, w, h, col):
        x, y, w, h = int(x), int(y), int(w), int(h)
        if w <= 0 or h <= 0:
            return
        c = self._c(col)
        self.img.fill(c, x, y, w, 1)
        self.img.fill(c, x, y + h - 1, w, 1)
        self.img.fill(c, x, y, 1, h)
        self.img.fill(c, x + w - 1, y, 1, h)

    def line(self, x1, y1, x2, y2, col):
        """Bresenham, emitting RUNS along the major axis.

        Not `img.line()`, which is anti-aliased: a soft-edged diagonal on
        a 128px panel blown up 3x reads as a smear, and framebuf's line —
        the one a sketch was written against — is hard-edged."""
        x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
        c = self._c(col)
        img = self.img
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        sx = 1 if x2 >= x1 else -1
        sy = 1 if y2 >= y1 else -1
        if dx >= dy:
            err, x, y, start = dx >> 1, x1, y1, x1
            for i in range(dx + 1):
                err -= dy
                step = err < 0
                if step:
                    err += dx
                if step or i == dx:
                    lo = start if sx > 0 else x
                    img.fill(c, lo, y, abs(x - start) + 1, 1)
                    y += sy
                    start = x + sx
                x += sx
        else:
            err, x, y, start = dy >> 1, x1, y1, y1
            for i in range(dy + 1):
                err -= dx
                step = err < 0
                if step:
                    err += dy
                if step or i == dy:
                    lo = start if sy > 0 else y
                    img.fill(c, x, lo, 1, abs(y - start) + 1)
                    x += sx
                    start = y + sy
                y += sy

    def text(self, string, x, y, col=255):
        """One 8x8 glyph per character, a `fill()` per run of set bits.

        Columns rather than rows because that is how the table is laid
        out — byte j of a glyph is its column j, bit 0 the top — so a
        vertical run is a scan of one byte and needs no transpose."""
        c = self._c(col)
        x, y = int(x), int(y)
        img = self.img
        for ch in str(string):
            if x >= WIDTH:
                break
            o = (ord(ch) - 32) * CELL
            if 0 <= o < len(_FONT) and x > -CELL:
                for j in range(CELL):
                    bits = _FONT[o + j]
                    if not bits:
                        continue
                    cx = x + j
                    if cx < 0 or cx >= WIDTH:
                        continue
                    row = 0
                    while bits:
                        if bits & 1:
                            n = 0
                            while bits & 1:
                                n += 1
                                bits >>= 1
                            img.fill(c, cx, y + row, 1, n)
                            row += n
                        else:
                            bits >>= 1
                            row += 1
            x += CELL

    def scroll(self, dx, dy):
        """Shift the picture, through a scratch copy.

        An image cannot be blitted onto ITSELF (the read and the write
        would overlap), so the whole thing goes out and comes back
        offset. Made on the first call and kept: most sketches never
        scroll, and the ones that do, do it every frame."""
        dx, dy = int(dx), int(dy)
        if not dx and not dy:
            return
        if self._scratch is None:
            self._scratch = surfer.image_new(WIDTH, HEIGHT)
        self._scratch.fill(_ramp()[0])
        self._scratch.blit(self.img, 0, 0)
        self.img.fill(_ramp()[0])
        self.img.blit(self._scratch, dx, dy)

    # ---- the layer above -------------------------------------------
    def clear(self):
        self.fill(0)
        self.show()

    def message(self, message, row=0, inverse=False):
        top_y = LINEHEIGHT * row
        bw = (255, 0) if inverse else (0, 255)
        self.fill_rect(0, top_y, WIDTH, LINEHEIGHT, bw[0])
        self.text(message, 0, top_y, bw[1])
        self.show()

    def show(self, full=False):
        """PUBLISH, then damage. Both halves, and the first one is the
        one that is invisible until it is on hardware.

        Everything above writes with the CPU, and on the P4 those writes
        sit in cache while the PPA — the thing that will composite this
        image — reads physical memory. `flush()` is the writeback, a
        no-op where the blitter is the CPU (SDL, web), and surfer
        deliberately does NOT call it from `fill`/`blit`: those come in
        runs, and one flush after the last beats one per call. A `text()`
        is a hundred fills, so this is exactly the caller that shape was
        designed for.

        Getting it wrong looks PERFECT on a laptop and tears on the
        panel, which is why it is here and not left to whoever notices.

        `full` is the hardware driver's "do not diff against the shadow"
        flag and there is no shadow here, so it is accepted and
        ignored."""
        if self._flush is not None:
            self._flush()
        self.sprite.damage()

    refresh = show

    # ---- teardown ---------------------------------------------------
    def destroy(self):
        """SPRITE FIRST, THEN THE IMAGE. A sprite is an image plus a
        rectangle, so one left in the tree after its pixels are freed
        draws from freed memory — atlas's rule, and it ends the process
        with no traceback anywhere."""
        for s in (self.sprite,):
            if s is not None:
                try:
                    s.destroy()
                except Exception:      # noqa: BLE001 — already gone is fine
                    pass
        self.sprite = None
        for img in (self.img, self._scratch):
            if img is not None:
                try:
                    img.destroy()
                except Exception:      # noqa: BLE001
                    pass
        self.img = self._scratch = None
