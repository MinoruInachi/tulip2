#!/usr/bin/env python3
"""Draw Tulip 2's app icon and emit a macOS .iconset.

    python3 tools/gen_icon.py build/gen/tulip2.iconset
    iconutil -c icns build/gen/tulip2.iconset -o build/gen/tulip2.icns

The icon is CODE rather than a binary blob in the tree: it is three
bezier petals with a thick black outline, so it can be re-cut at any
size, restyled by editing three colours, and diffed like anything else.

It is tulipcc's own mark redrawn -- the same bud, three petals and a
heavy outline on a transparent ground, no tile and no stem -- in
purples where tulipcc's wore pink, red and yellow. The outline is what
makes the shape read at 16 px, and the three petals hold apart because
they are three DIFFERENT purples (lilac, violet, orchid) rather than one
purple shaded; a single hue in three tones collapses to a blob at Dock
size, which is what the first tulip2 icon did.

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

# tulipcc's petals are lilac, red and yellow, left to right; these are
# the same three slots moved into the purples. They must stay apart in
# VALUE as well as hue -- at 16 px the outline is a pixel wide and the
# only thing telling the petals apart is their lightness.
INK = (0x0A, 0x08, 0x10)        # the outline, near-black
LEFT = (0xDE, 0xAE, 0xFF)       # lilac
CENTRE = (0x7A, 0x2C, 0xE2)     # violet, the deep front petal
RIGHT = (0xE6, 0x62, 0xD4)      # orchid
PAPER = (0xF5, 0xEF, 0xFF)      # iOS only: a full-bleed ground, since
                                # that catalog refuses transparency
OUTLINE = 46                    # stroke width, 1000-unit space (tulipcc's
                                # is ~5% of the icon)
MARGIN = 0.90                   # the bud scaled about the centre, so the
                                # tips' outline clears the edge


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


def _area(pts):
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    return abs(a) / 2


def outset(pts, d):
    """The polygon grown outward by d: every vertex moves along the mean
    of its two edge normals, mitred at a corner (the petal tips) and
    capped so a very sharp tip does not spike. Filling this in INK and
    the original in colour over it is what a stroked outline is here --
    one polygon each rather than a quad and a disc per segment, so the
    coverage never double-blends along the edge. Which side is OUT is
    settled by trying both and keeping the one that grew: cheaper to
    read than a winding-order argument in y-down coordinates, and it
    cannot be wrong. A closed path ends on the vertex it started from,
    and that zero-length edge has no normal: the duplicate is dropped
    first, or the tip's mitre swings sideways into a horn."""
    pts = [p for i, p in enumerate(pts)
           if i == 0 or (abs(p[0] - pts[i - 1][0]) > 1e-9
                         or abs(p[1] - pts[i - 1][1]) > 1e-9)]
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-9 \
            and abs(pts[0][1] - pts[-1][1]) < 1e-9:
        pts = pts[:-1]
    n = len(pts)

    def grow(sign):
        out = []
        for i in range(n):
            px, py = pts[i - 1]
            cx, cy = pts[i]
            nx, ny = pts[(i + 1) % n]
            ax, ay = cx - px, cy - py
            bx, by = nx - cx, ny - cy
            la = math.hypot(ax, ay) or 1.0
            lb = math.hypot(bx, by) or 1.0
            n1 = (sign * ay / la, -sign * ax / la)
            n2 = (sign * by / lb, -sign * bx / lb)
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            lm = math.hypot(mx, my)
            if lm < 1e-6:
                out.append((cx + n1[0] * d, cy + n1[1] * d))
                continue
            mx, my = mx / lm, my / lm
            # mitre: the offset along the bisector is d / cos(half angle)
            cos_half = mx * n1[0] + my * n1[1]
            scale = min(1.0 / max(cos_half, 1e-3), 2.5)
            out.append((cx + mx * d * scale, cy + my * d * scale))
        return out

    a, b = grow(1.0), grow(-1.0)
    return a if _area(a) > _area(b) else b


def petal(c, k, pts, color):
    """One petal: its outline first, then its colour over the inner half
    of it. Drawn in order left, right, centre, so the centre petal's
    outline falls across the two behind it -- which is where tulipcc's
    icon gets its black seams between the petals."""
    def P(ps):
        return [((500 + (x - 500) * MARGIN) * k,
                 (500 + (y - 500) * MARGIN) * k) for x, y in ps]
    c.fill_poly(P(outset(pts, OUTLINE)), INK)
    c.fill_poly(P(pts), color)


def tulip(c, k):
    """The bud, in a 1000-unit space scaled by k: two side petals
    sweeping up to points at the corners and a teardrop in front. The
    side petals' inner edges run well inside the centre petal, where
    they are covered, so only their outer edge and tip are drawn by
    hand. Mirrored about x = 500, so the right petal is the left one
    reflected."""
    left = path(("m", (118, 128)),
                ("c", (56, 330), (70, 660), (300, 860)),
                ("c", (370, 900), (450, 912), (500, 880)),
                ("c", (500, 700), (490, 560), (500, 420)),
                ("c", (380, 330), (230, 250), (118, 128)))
    right = [(1000 - x, y) for x, y in left]
    centre = path(("m", (500, 72)),
                  ("c", (566, 250), (728, 470), (728, 640)),
                  ("c", (728, 798), (626, 912), (500, 912)),
                  ("c", (374, 912), (272, 798), (272, 640)),
                  ("c", (272, 470), (434, 250), (500, 72)))
    petal(c, k, left, LEFT)
    petal(c, k, right, RIGHT)
    petal(c, k, centre, CENTRE)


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
    # same flower on a pale FULL-BLEED ground -- every pixel opaque --
    # where the mac and Windows icons stand on nothing.
    if len(sys.argv) > 2 and sys.argv[1] == "--ios":
        c = Canvas(BASE)
        k = BASE / 1000.0
        c.rounded_rect(0, 0, BASE, BASE, 0, PAPER, PAPER)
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

    outdir = sys.argv[1] if len(sys.argv) > 1 else "build/gen/tulip2.iconset"
    os.makedirs(outdir, exist_ok=True)
    c = Canvas(BASE)
    k = BASE / 1000.0
    # No tile: like tulipcc's icon the flower stands on nothing, and its
    # own outline is the edge the Dock sees. The bud fills the canvas
    # near enough to the margin macOS gives a tile that it sits at the
    # same visual weight as its neighbours.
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
