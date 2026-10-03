#!/usr/bin/env python3
"""Bake the task bar's two square-button icons into one Python module.

    python3 tools/gen_taskbar_icons.py <kenney lib dir> > build/gen/taskbar_assets.py

Two icons, from two places and two PNG flavours:

  TULIP  the APP ICON's own flower, drawn by tools/gen_icon.py's
         tulip() rather than read from a PNG, so the Dock, the .exe and
         the bar's Apps button are one drawing and cannot drift apart.
         It is drawn big and box-filtered down, which antialiases every
         curve for free.
  TERM   Kenney's Generic Items #051, the beige CRT with a blue screen
         (CC0, from surfer's sprite library) — 8-bit palette (type 3).
         A monitor reads as "terminal" at 24px where a glyph would not.

Both come out as PNG bytes the app hands straight to `surfer.image()`,
NOT as an atlas: an atlas buys one decode and one compositor object,
which is worth it for solitaire's 53 cards and is noise for two icons.

Everything is stdlib — there is no PIL on the build machines — so this
carries a small PNG reader (palette and truecolour, 8-bit), a box
downscaler and a writer. It runs at BUILD time; the frame path never
sees any of it.

The downscale premultiplies alpha before averaging and divides it out
after, which is what keeps a dark halo from forming around the tulip's
rounded corners where a transparent pixel's arbitrary RGB would
otherwise be mixed into the visible edge.
"""
import os
import struct
import sys
import zlib

ICON = 24               # what the bar draws; the button around it is bigger
TERM_SRC = "2d/Generic Items/Colored/genericItem_color_051.png"
TULIP_SS = 40            # the tulip is drawn at ICON * this, then boxed down


def _unfilter(raw, w, h, ch):
    """PNG's five per-scanline filters, undone. Same shape as the reader
    in gen_cards.py; kept local so each tool stands alone."""
    stride = w * ch
    out = bytearray()
    prev = bytearray(stride)
    p = 0
    for _y in range(h):
        ft = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if ft:
            for x in range(stride):
                a = line[x - ch] if x >= ch else 0
                b = prev[x]
                c = prev[x - ch] if x >= ch else 0
                if ft == 1:
                    line[x] = (line[x] + a) & 255
                elif ft == 2:
                    line[x] = (line[x] + b) & 255
                elif ft == 3:
                    line[x] = (line[x] + (a + b) // 2) & 255
                elif ft == 4:
                    pp = a + b - c
                    pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[x] = (line[x] + pr) & 255
                else:
                    raise ValueError("bad PNG filter %d" % ft)
        out += line
        prev = line
    return out


def read_png(path):
    """-> (w, h, RGBA bytes). Handles the two colour types these two files
    actually use (3 = palette + optional tRNS, 6 = RGBA) and says so
    rather than guessing when handed anything else."""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s: not a PNG" % path)
    pos, idat, plte, trns = 8, b"", b"", b""
    w = h = bd = ct = 0
    while pos < len(d):
        ln = struct.unpack(">I", d[pos:pos + 4])[0]
        typ = d[pos + 4:pos + 8]
        dat = d[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", dat[:10])
        elif typ == b"IDAT":
            idat += dat
        elif typ == b"PLTE":
            plte = dat
        elif typ == b"tRNS":
            trns = dat
    if bd != 8 or ct not in (3, 6):
        raise ValueError("%s: want 8-bit palette or RGBA, got bd=%d type=%d"
                         % (path, bd, ct))
    ch = 1 if ct == 3 else 4
    px = _unfilter(zlib.decompress(idat), w, h, ch)
    if ct == 6:
        return w, h, bytes(px)
    out = bytearray(w * h * 4)
    for i in range(w * h):
        v = px[i]
        out[i * 4:i * 4 + 3] = plte[v * 3:v * 3 + 3]
        out[i * 4 + 3] = trns[v] if v < len(trns) else 255
    return w, h, bytes(out)


def downscale(src, sw, sh, dw, dh):
    """Box filter, premultiplied. See the module docstring for why."""
    out = bytearray(dw * dh * 4)
    for dy in range(dh):
        y0, y1 = dy * sh // dh, max(dy * sh // dh + 1, (dy + 1) * sh // dh)
        for dx in range(dw):
            x0, x1 = dx * sw // dw, max(dx * sw // dw + 1, (dx + 1) * sw // dw)
            r = g = b = a = n = 0
            for y in range(y0, y1):
                row = y * sw
                for x in range(x0, x1):
                    o = (row + x) * 4
                    av = src[o + 3]
                    r += src[o] * av
                    g += src[o + 1] * av
                    b += src[o + 2] * av
                    a += av
                    n += 1
            o = (dy * dw + dx) * 4
            if a:
                out[o] = min(255, r // a)
                out[o + 1] = min(255, g // a)
                out[o + 2] = min(255, b // a)
            out[o + 3] = a // max(1, n)
    return bytes(out)


def fit(src, sw, sh, size):
    """Downscale to fit a square, centred, keeping aspect. Kenney's items
    are not square (the CRT is 136x129) and a squashed monitor reads as a
    mistake rather than as a style."""
    if sw >= sh:
        dw, dh = size, max(1, sh * size // sw)
    else:
        dw, dh = max(1, sw * size // sh), size
    small = downscale(src, sw, sh, dw, dh)
    out = bytearray(size * size * 4)
    ox, oy = (size - dw) // 2, (size - dh) // 2
    for y in range(dh):
        d = ((oy + y) * size + ox) * 4
        s = y * dw * 4
        out[d:d + dw * 4] = small[s:s + dw * 4]
    return bytes(out)


def write_png(w, h, rgba):
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(t, b):
        c = t + b
        return struct.pack(">I", len(b)) + c + struct.pack(">I", zlib.crc32(c))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def main():
    if len(sys.argv) < 2:
        sys.exit("usage: gen_taskbar_icons.py <kenney lib dir>")
    lib = sys.argv[1]
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    out = {}
    sys.path.insert(0, os.path.join(here, "tools"))
    import gen_icon
    n = ICON * TULIP_SS
    c = gen_icon.Canvas(n)
    gen_icon.tulip(c, n / 1000.0)
    out["TULIP"] = write_png(ICON, ICON, bytes(gen_icon.box_down(c.px, n, ICON)))
    w, h, rgba = read_png(os.path.join(lib, TERM_SRC))
    out["TERM"] = write_png(ICON, ICON, fit(rgba, w, h, ICON))

    print("# generated by tools/gen_taskbar_icons.py — do not edit")
    print("# TULIP: the app icon's flower (tools/gen_icon.py)")
    print("# TERM:  Kenney 'Generic Items' #051, CC0")
    print("#        (assets/kenney-picks/%s)" % TERM_SRC)
    print("ICON = %d" % ICON)
    for name in ("TULIP", "TERM"):
        print("%s = %r" % (name, out[name]))
    sys.stderr.write("taskbar icons: %dx%d, tulip %d B, term %d B\n"
                     % (ICON, ICON, len(out["TULIP"]), len(out["TERM"])))


main()
