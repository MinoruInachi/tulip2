#!/usr/bin/env python3
"""Bake Kenney's playing cards into ONE atlas PNG for solitaire.

    python3 tools/gen_cards.py <kenney Cards dir> > build/gen/card_assets.py

The source is Kenney's Boardgame Pack (CC0): 52 faces plus backs, each a
140x190 8-bit palette PNG. Solitaire wants them much smaller and it wants
them as a single image — a sprite per card pointing into one atlas with
set_src, rather than 53 images, because that is one allocation, one
decode, and one thing the compositor has to know about.

Everything here is stdlib. There is no PIL on the build machines, so this
carries its own PNG reader (palette + tRNS only, which is all Kenney
ships), a box downscaler, and a PNG writer. It runs at BUILD time; the
frame path never sees any of it.

The downscale premultiplies alpha before averaging and divides it out
after. Skipping that is the classic way to get a dark halo around the
rounded corners, where a transparent pixel's RGB (which is arbitrary)
gets mixed into the visible edge.
"""
import os
import struct
import sys
import zlib

CARD_W, CARD_H = 84, 114        # the size solitaire actually draws
SUITS = ("Clubs", "Diamonds", "Hearts", "Spades")
RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
BACK = "cardBack_red2.png"      # the classic red diamond back
COLS, ROWS = len(RANKS), len(SUITS) + 1     # +1 row for the back


def read_png(path):
    """8-bit palette PNG (colortype 3) with optional tRNS -> (w, h, RGBA
    bytes). That is every file in the pack; anything else is a bug in the
    caller's file list, so say so rather than guessing."""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s: not a PNG" % path)
    w = h = None
    plte = trns = b""
    idat = []
    i = 8
    while i < len(d):
        (ln,) = struct.unpack(">I", d[i:i + 4])
        typ = d[i + 4:i + 8]
        body = d[i + 8:i + 8 + ln]
        if typ == b"IHDR":
            w, h, depth, ctype = struct.unpack(">IIBB", body[:10])
            if depth != 8 or ctype != 3:
                raise ValueError("%s: want 8-bit palette, got depth %d type %d"
                                 % (path, depth, ctype))
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat.append(body)
        i += 12 + ln

    raw = zlib.decompress(b"".join(idat))
    # un-filter: one byte per pixel, so bpp == 1 and the "left" neighbour
    # is simply the previous byte
    out = bytearray(w * h)
    prev = bytearray(w)
    pos = 0
    for y in range(h):
        f = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + w])
        pos += w
        if f == 1:
            for x in range(1, w):
                line[x] = (line[x] + line[x - 1]) & 0xFF
        elif f == 2:
            for x in range(w):
                line[x] = (line[x] + prev[x]) & 0xFF
        elif f == 3:
            for x in range(w):
                a = line[x - 1] if x else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 0xFF
        elif f == 4:
            for x in range(w):
                a = line[x - 1] if x else 0
                c = prev[x - 1] if x else 0
                b = prev[x]
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[x] = (line[x] + pred) & 0xFF
        elif f != 0:
            raise ValueError("%s: filter %d" % (path, f))
        out[y * w:(y + 1) * w] = line
        prev = line

    # palette -> RGBA
    pal = []
    for n in range(len(plte) // 3):
        a = trns[n] if n < len(trns) else 255
        pal.append(bytes((plte[n * 3], plte[n * 3 + 1], plte[n * 3 + 2], a)))
    rgba = bytearray(w * h * 4)
    for n, idx in enumerate(out):
        rgba[n * 4:n * 4 + 4] = pal[idx]
    return w, h, rgba


def downscale(src, sw, sh, dw, dh):
    """Box filter, premultiplied so transparent pixels cannot bleed their
    arbitrary RGB into the rounded corners."""
    dst = bytearray(dw * dh * 4)
    for dy in range(dh):
        y0, y1 = dy * sh // dh, max(dy * sh // dh + 1, (dy + 1) * sh // dh)
        for dx in range(dw):
            x0, x1 = dx * sw // dw, max(dx * sw // dw + 1, (dx + 1) * sw // dw)
            r = g = b = a = n = 0
            for y in range(y0, y1):
                row = y * sw * 4
                for x in range(x0, x1):
                    o = row + x * 4
                    pa = src[o + 3]
                    r += src[o] * pa
                    g += src[o + 1] * pa
                    b += src[o + 2] * pa
                    a += pa
                    n += 1
            o = (dy * dw + dx) * 4
            if a:
                dst[o] = min(255, r // a)
                dst[o + 1] = min(255, g // a)
                dst[o + 2] = min(255, b // a)
                dst[o + 3] = a // n
    return dst


def write_png(w, h, rgba):
    raw = bytearray()
    for y in range(h):
        raw.append(0)                       # filter 0: the atlas is flat
        raw += rgba[y * w * 4:(y + 1) * w * 4]

    def chunk(typ, body):
        c = typ + body
        return struct.pack(">I", len(body)) + c + struct.pack(">I",
                                                              zlib.crc32(c))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main():
    src_dir = sys.argv[1]
    aw, ah = COLS * CARD_W, ROWS * CARD_H
    atlas = bytearray(aw * ah * 4)

    def place(col, row, path):
        sw, sh, px = read_png(path)
        small = downscale(px, sw, sh, CARD_W, CARD_H)
        ox, oy = col * CARD_W, row * CARD_H
        for y in range(CARD_H):
            d = ((oy + y) * aw + ox) * 4
            s = y * CARD_W * 4
            atlas[d:d + CARD_W * 4] = small[s:s + CARD_W * 4]

    for si, suit in enumerate(SUITS):
        for ri, rank in enumerate(RANKS):
            place(ri, si, os.path.join(src_dir, "card%s%s.png" % (suit, rank)))
    place(0, len(SUITS), os.path.join(src_dir, BACK))

    png = write_png(aw, ah, atlas)
    sys.stdout.write(
        "# generated by tools/gen_cards.py — do not edit\n"
        "# Kenney 'Boardgame Pack' playing cards, CC0\n"
        "# (surfer/assets/kenney/lib/2d/Boardgame Pack/Cards)\n"
        "#\n"
        "# ONE atlas: %d ranks across, %d suits down, then the back on the\n"
        "# last row. A card is a sprite whose src rect picks its cell, so\n"
        "# the whole deck is a single image and a single decode.\n"
        "CARD_W, CARD_H = %d, %d\n"
        "COLS, ROWS = %d, %d\n"
        "SUITS = %r\n"
        "RANKS = %r\n"
        "ATLAS = %r\n" % (COLS, len(SUITS), CARD_W, CARD_H, COLS, ROWS,
                          SUITS, RANKS, png))
    sys.stderr.write("cards: %dx%d atlas, %d KB png\n" % (aw, ah, len(png) // 1024))


if __name__ == "__main__":
    main()
