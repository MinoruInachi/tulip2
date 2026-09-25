#!/usr/bin/env python3
"""Draw Tulip 2's app icon and emit a macOS .iconset.

    python3 tools/gen_icon.py build/gen/tulip5.iconset
    iconutil -c icns build/gen/tulip5.iconset -o build/gen/tulip5.icns

The icon is CODE rather than a binary blob in the tree: it is a handful
of bezier petals over the console's purple, so it can be re-cut at any
size, restyled by editing three colours, and diffed like anything else.

Stdlib only (there is no PIL on the build machines), so this carries a
small scanline filler: flatten each cubic to a polyline, then for every
subpixel row find the edge crossings, sort them, and fill the spans.
Coverage is 4x4 supersampled and boxed down, which is what keeps the
petal edges smooth at 32px where the icon actually gets looked at.
"""
import math
import os
import struct
import sys
import zlib

SS = 4                      # supersample factor per axis
BASE = 1024                 # master size; every icon size boxes down from it

# Three hues that hold apart at 32px, with purple carrying two of them:
# a deep indigo tile, a bright violet flower lit from the front, and a
# teal stem — the one cool-but-not-purple thing on the tile, which is
# what stops the flower dissolving into its own background.
BG_TOP = (0x24, 0x15, 0x44)     # indigo, lit from above
BG_BOT = (0x0F, 0x09, 0x1C)
PETAL = (0xA2, 0x4C, 0xF5)      # violet: the outer petals sit back
PETAL_MID = (0xDA, 0xB6, 0xFF)  # ...the front one catches the light
STEM = (0x2A, 0xD4, 0xA6)       # teal
STEM_D = (0x1E, 0xA8, 0x84)


def bez(p0, p1, p2, p3, n=24):
    """Flatten one cubic. n is generous: at 4096 subpixels across, a
    coarse flattening shows up as flats on the petal shoulders."""
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0]
                    + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1]
                    + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def path(*segs):
    """A closed path from ('m', pt) / ('c', c1, c2, pt) / ('l', pt)."""
    pts, cur = [], (0.0, 0.0)
    for seg in segs:
        if seg[0] == "m":
            cur = seg[1]
            pts.append(cur)
        elif seg[0] == "l":
            cur = seg[1]
            pts.append(cur)
        else:
            pts.extend(bez(cur, seg[1], seg[2], seg[3])[1:])
            cur = seg[3]
    return pts


class Canvas:
    def __init__(self, size):
        self.n = size
        self.px = bytearray(size * size * 4)

    def fill_poly(self, pts, color, alpha=255):
        """Scanline fill with 4x4 coverage. Even-odd is enough here — no
        petal crosses itself."""
        n, s = self.n, SS
        ys = [p[1] for p in pts]
        y0 = max(0, int(min(ys) * s))
        y1 = min(n * s - 1, int(max(ys) * s) + 1)
        cov = {}
        edges = []
        for i in range(len(pts)):
            ax, ay = pts[i]
            bx, by = pts[(i + 1) % len(pts)]
            if ay != by:
                edges.append((ax, ay, bx, by))
        for sy in range(y0, y1 + 1):
            yc = (sy + 0.5) / s
            xs = []
            for ax, ay, bx, by in edges:
                if (ay <= yc < by) or (by <= yc < ay):
                    xs.append(ax + (yc - ay) * (bx - ax) / (by - ay))
            if not xs:
                continue
            xs.sort()
            row = sy // s
            acc = cov.setdefault(row, {})
            for k in range(0, len(xs) - 1, 2):
                sx0 = max(0, int(xs[k] * s + 0.5))
                sx1 = min(n * s, int(xs[k + 1] * s + 0.5))
                for sx in range(sx0, sx1):
                    px = sx // s
                    acc[px] = acc.get(px, 0) + 1
        area = s * s
        for row, spans in cov.items():
            base = row * n * 4
            for x, hits in spans.items():
                a = alpha * min(area, hits) // area
                if a == 0:
                    continue
                o = base + x * 4
                ia = 255 - a
                self.px[o] = (color[0] * a + self.px[o] * ia) // 255
                self.px[o + 1] = (color[1] * a + self.px[o + 1] * ia) // 255
                self.px[o + 2] = (color[2] * a + self.px[o + 2] * ia) // 255
                self.px[o + 3] = min(255, self.px[o + 3] + a)

    def rounded_rect(self, x0, y0, x1, y1, r, top, bot):
        """The macOS-shaped tile, with a vertical gradient. Drawn per row
        because the gradient changes down the shape."""
        n = self.n
        for y in range(max(0, int(y0)), min(n, int(y1) + 1)):
            t = (y - y0) / max(1.0, y1 - y0)
            col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
            dy = 0.0
            if y < y0 + r:
                dy = y0 + r - y
            elif y > y1 - r:
                dy = y - (y1 - r)
            dx = r - math.sqrt(max(0.0, r * r - dy * dy)) if dy else 0.0
            xa, xb = int(x0 + dx + 0.5), int(x1 - dx + 0.5)
            for x in range(max(0, xa), min(n, xb)):
                o = (y * n + x) * 4
                self.px[o], self.px[o + 1], self.px[o + 2] = col
                self.px[o + 3] = 255


def tulip(c, k):
    """The flower, in a 1000-unit space scaled by k."""
    def P(*pts):
        return [(x * k, y * k) for x, y in pts]

    # stem and leaves first: the flower sits in front of them
    c.fill_poly(path(("m", (486 * k, 560 * k)),
                     ("c", (470 * k, 700 * k), (476 * k, 780 * k), (486 * k, 880 * k)),
                     ("l", (524 * k, 880 * k)),
                     ("c", (520 * k, 780 * k), (516 * k, 690 * k), (524 * k, 560 * k))),
                STEM)
    c.fill_poly(path(("m", (500 * k, 700 * k)),
                     ("c", (380 * k, 640 * k), (250 * k, 690 * k), (196 * k, 800 * k)),
                     ("c", (330 * k, 812 * k), (440 * k, 790 * k), (500 * k, 700 * k))),
                STEM_D)
    c.fill_poly(path(("m", (508 * k, 736 * k)),
                     ("c", (620 * k, 680 * k), (740 * k, 726 * k), (800 * k, 830 * k)),
                     ("c", (668 * k, 846 * k), (566 * k, 820 * k), (508 * k, 736 * k))),
                STEM_D)

    # three petals: the outer two are darker, so the flower reads as a cup
    # rather than a blob when the icon is 32 pixels wide
    c.fill_poly(path(("m", (500 * k, 596 * k)),
                     ("c", (372 * k, 556 * k), (286 * k, 452 * k), (292 * k, 292 * k)),
                     ("c", (392 * k, 356 * k), (474 * k, 452 * k), (500 * k, 596 * k))),
                PETAL)
    c.fill_poly(path(("m", (500 * k, 596 * k)),
                     ("c", (628 * k, 556 * k), (714 * k, 452 * k), (708 * k, 292 * k)),
                     ("c", (608 * k, 356 * k), (526 * k, 452 * k), (500 * k, 596 * k))),
                PETAL)
    c.fill_poly(path(("m", (500 * k, 604 * k)),
                     ("c", (410 * k, 548 * k), (392 * k, 404 * k), (500 * k, 248 * k)),
                     ("c", (608 * k, 404 * k), (590 * k, 548 * k), (500 * k, 604 * k))),
                PETAL_MID)


def write_png(path_out, n, px):
    raw = bytearray()
    for y in range(n):
        raw.append(0)
        raw += px[y * n * 4:(y + 1) * n * 4]

    def chunk(typ, body):
        c = typ + body
        return struct.pack(">I", len(body)) + c + struct.pack(">I", zlib.crc32(c))
    with open(path_out, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
                + chunk(b"IEND", b""))


def box_down(px, n, m):
    """n x n RGBA down to m x m, averaging premultiplied so the rounded
    corners do not pick up a dark fringe."""
    out = bytearray(m * m * 4)
    step = n // m
    for y in range(m):
        for x in range(m):
            r = g = b = a = 0
            for sy in range(y * step, (y + 1) * step):
                base = sy * n * 4
                for sx in range(x * step, (x + 1) * step):
                    o = base + sx * 4
                    pa = px[o + 3]
                    r += px[o] * pa
                    g += px[o + 1] * pa
                    b += px[o + 2] * pa
                    a += pa
            o = (y * m + x) * 4
            if a:
                out[o] = r // a
                out[o + 1] = g // a
                out[o + 2] = b // a
                out[o + 3] = a // (step * step)
    return out


def main():
    # --ios <out.png>: one 1024 PNG for the iOS asset catalog. iOS
    # rounds its own corners and REFUSES transparency (App Store
    # validation: "can't contain transparency"), so this variant is the
    # same art drawn FULL BLEED — the gradient to every edge, square
    # corners, every pixel opaque — where the mac tile keeps the Dock's
    # margin and rounding.
    if len(sys.argv) > 2 and sys.argv[1] == "--ios":
        c = Canvas(BASE)
        k = BASE / 1000.0
        c.rounded_rect(0, 0, BASE, BASE, 0, BG_TOP, BG_BOT)
        tulip(c, k)
        write_png(sys.argv[2], BASE, c.px)
        print("ios icon: %s" % sys.argv[2], file=sys.stderr)
        return

    # --ico <out.ico>: the Windows .exe's icon (windows/tulip2.rc). An ICO
    # may carry PNG entries whole, which every Windows since Vista reads,
    # so each size is the same PNG the mac iconset gets, in a directory.
    if len(sys.argv) > 2 and sys.argv[1] == "--ico":
        c = Canvas(BASE)
        k = BASE / 1000.0
        c.rounded_rect(100 * k, 100 * k, 900 * k, 900 * k, 180 * k,
                       BG_TOP, BG_BOT)
        tulip(c, k)
        sizes = (16, 24, 32, 48, 64, 128, 256)
        pngs = []
        tmp = sys.argv[2] + ".tmp.png"
        for size in sizes:
            write_png(tmp, size, box_down(c.px, BASE, size))
            with open(tmp, "rb") as f:
                pngs.append(f.read())
        os.remove(tmp)
        head = struct.pack("<HHH", 0, 1, len(sizes))
        off = 6 + 16 * len(sizes)
        dirs, body = b"", b""
        for size, png in zip(sizes, pngs):
            dim = 0 if size >= 256 else size     # 0 means 256 in an ICO
            dirs += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32,
                                len(png), off + len(body))
            body += png
        with open(sys.argv[2], "wb") as f:
            f.write(head + dirs + body)
        print("ico: %s" % sys.argv[2], file=sys.stderr)
        return

    outdir = sys.argv[1] if len(sys.argv) > 1 else "build/gen/tulip5.iconset"
    os.makedirs(outdir, exist_ok=True)
    c = Canvas(BASE)
    k = BASE / 1000.0
    # macOS leaves a margin round the tile; matching it keeps the icon the
    # same visual weight as everything else in the Dock
    c.rounded_rect(100 * k, 100 * k, 900 * k, 900 * k, 180 * k, BG_TOP, BG_BOT)
    tulip(c, k)
    write_png(os.path.join(outdir, "icon_512x512@2x.png"), BASE, c.px)
    for size in (512, 256, 128, 64, 32, 16):
        small = box_down(c.px, BASE, size)
        write_png(os.path.join(outdir, "icon_%dx%d.png" % (size, size)),
                  size, small)
        if size >= 32:
            write_png(os.path.join(outdir, "icon_%dx%d@2x.png"
                                   % (size // 2, size // 2)), size, small)
    print("icon: %s" % outdir, file=sys.stderr)


if __name__ == "__main__":
    main()
