#!/usr/bin/env python3
"""Bake Kenney's Puzzle Pack 2 pipes into ONE atlas for the pipes app.

    python3 tools/gen_pipes.py "<kenney lib>/2d/Puzzle Pack 2" \
        > build/gen/pipes_assets.py

The source pieces (CC0) are trimmed to their ink and their registration
is recorded nowhere — the same trap anim.py documents for every Kenney
set — so the first job here is putting each piece back on a common
square cell. The pack's own geometry gives the answer: the bore is 102
px, a coupling overhangs its tile by ~30, and the straights, tees and
cross are all consistent with a 160 px nominal tile inside a 220 px
"supercell" (tile + both overhangs). A piece's opening set then fixes
its anchor exactly: an opening reaches its supercell edge, an axis with
no opening is centred.

Grey is the pack's Pipe Dream set proper — every shape in an EMPTY and
a water-FILLED state, which is the whole game. The four start stubs are
composed here (the pack has no one-ended piece): the green filled
straight cut at the cell's middle and capped with its own coupling
band, then flipped/transposed for the other three directions. Green so
the source reads as its own kind of thing on a board of grey.

Stdlib only, tools/pnglite.py the codec — gen_cards.py's rules. The
downscale premultiplies alpha before averaging (skipping that is the
classic dark halo around every curve).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pnglite

SUPER = 220                 # source supercell: 160 tile + 2 x 30 overhang
TILE = 160
CELL = 64                   # the cell the game lays its board out with
OUT = SUPER * CELL // TILE  # 88: what one atlas cell bakes to
PAD = (OUT - CELL) // 2     # coupling overhang each side, baked

N, E, S, W = 1, 2, 4, 8

# mask -> (empty file number, filled file number), grey set. Verified by
# edge-run analysis of the trimmed PNGs (an opening is a ~102 px bore
# run; a 24 px run is a neighbouring coupling's corner).
SHAPES = (
    (N | E, 13, 15),
    (E | S, 1, 7),
    (S | W, 2, 8),
    (N | W, 14, 16),
    (N | S, 3, 9),
    (E | W, 4, 10),
    (N | E | S | W, 6, 12),
)


def load(root, color, num):
    return pnglite.read_png(os.path.join(
        root, "Pipes", color, "pipe%s_%02d.png" % (color, num)))


def supercell(w, h, px, conns):
    """The trimmed piece back on its 220px cell, anchored by its
    openings: an opening reaches the edge, a bare axis is centred."""
    x_off = 0 if conns & W else (SUPER - w if conns & E else (SUPER - w) // 2)
    y_off = 0 if conns & N else (SUPER - h if conns & S else (SUPER - h) // 2)
    buf = bytearray(SUPER * SUPER * 4)
    for y in range(h):
        dy = y + y_off
        if not 0 <= dy < SUPER:
            continue
        cw = min(w, SUPER - x_off)
        buf[(dy * SUPER + x_off) * 4:(dy * SUPER + x_off + cw) * 4] = \
            px[(y * w) * 4:(y * w + cw) * 4]
    return buf


CAP_TOP, CAP_D = 48, 26     # where the composed stub's end cap sits
CAP_OVER = 14               # how far the plate sticks out past the bore
# near-black with a grey highlight: the greens vanished into the pipe's
# own body, and a plug should look like NOT-pipe. Not pure black — the
# board is dark too, and the stripe is what separates plate from ground.
CAP_BODY = (24, 26, 30, 255)
CAP_HI = (118, 128, 136, 255)


def stub_south(root):
    """A source stub emitting S: the green FILLED straight kept from
    mid-cell down, closed with a DRAWN end plate. The first cut re-used
    the straight's own coupling band as the cap, and a cap that looks
    exactly like the open end's coupling says nothing about which way
    the water will pour — so the plate is solid, wider than the bore,
    and unlike anything on an open end."""
    w, h, px = load(root, "Green", 9)   # filled NS straight, 102x219
    x_off = (SUPER - w) // 2
    buf = bytearray(SUPER * SUPER * 4)
    for y in range(CAP_TOP + CAP_D, h):
        buf[(y * SUPER + x_off) * 4:(y * SUPER + x_off + w) * 4] = \
            px[y * w * 4:(y + 1) * w * 4]
    x0, x1 = x_off - CAP_OVER, x_off + w + CAP_OVER
    for y in range(CAP_D):
        dy = CAP_TOP + y
        trim = max(0, 4 - y) + max(0, y - (CAP_D - 5))  # cut corners
        c = CAP_HI if 5 <= y < 11 else CAP_BODY         # one highlight
        for x in range(x0 + trim, x1 - trim):
            buf[(dy * SUPER + x) * 4:(dy * SUPER + x) * 4 + 4] = bytes(c)
    return buf


def transpose(buf):
    out = bytearray(len(buf))
    for y in range(SUPER):
        r = y * SUPER
        for x in range(SUPER):
            out[(x * SUPER + y) * 4:(x * SUPER + y) * 4 + 4] = \
                buf[(r + x) * 4:(r + x) * 4 + 4]
    return out


def flip_v(buf):
    out = bytearray(len(buf))
    row = SUPER * 4
    for y in range(SUPER):
        out[y * row:(y + 1) * row] = \
            buf[(SUPER - 1 - y) * row:(SUPER - y) * row]
    return out


def flip_h(buf):
    out = bytearray(len(buf))
    for y in range(SUPER):
        r = y * SUPER
        for x in range(SUPER):
            out[(r + x) * 4:(r + x) * 4 + 4] = \
                buf[(r + SUPER - 1 - x) * 4:(r + SUPER - x) * 4 + 4]
    return out


def shrink(buf, sw, sh, dw, dh):
    """Premultiplied box downscale by bin accumulation — handles the
    non-integer 2.5x without resampling artifacts that matter at 88px."""
    acc = [0] * (dw * dh * 4)
    cnt = [0] * (dw * dh)
    for y in range(sh):
        dy = y * dh // sh
        drow = dy * dw
        srow = y * sw
        for x in range(sw):
            i = (srow + x) * 4
            a = buf[i + 3]
            j = drow + x * dw // sw
            if a:
                acc[j * 4] += buf[i] * a
                acc[j * 4 + 1] += buf[i + 1] * a
                acc[j * 4 + 2] += buf[i + 2] * a
                acc[j * 4 + 3] += a
            cnt[j] += 1
    out = bytearray(dw * dh * 4)
    for j in range(dw * dh):
        asum = acc[j * 4 + 3]
        if asum:
            out[j * 4] = acc[j * 4] // asum
            out[j * 4 + 1] = acc[j * 4 + 1] // asum
            out[j * 4 + 2] = acc[j * 4 + 2] // asum
            out[j * 4 + 3] = min(255, asum // cnt[j])
    return out


def main():
    root = sys.argv[1]
    acols, arows = 7, 3
    aw, ah = acols * OUT, arows * OUT
    atlas = bytearray(aw * ah * 4)

    def place(col, row, cell88):
        ox, oy = col * OUT, row * OUT
        for y in range(OUT):
            d = ((oy + y) * aw + ox) * 4
            atlas[d:d + OUT * 4] = cell88[y * OUT * 4:(y + 1) * OUT * 4]

    shape_col = {}
    for col, (mask, empty_n, fill_n) in enumerate(SHAPES):
        shape_col[mask] = col
        for row, num in ((0, empty_n), (1, fill_n)):
            w, h, px = load(root, "Grey", num)
            place(col, row, shrink(supercell(w, h, px, mask),
                                   SUPER, SUPER, OUT, OUT))

    # start stubs: S composed, the rest are its symmetries
    stub_s = stub_south(root)
    stubs = {N: flip_v(stub_s), E: transpose(stub_s), S: stub_s}
    stubs[W] = flip_h(stubs[E])
    start_col = {}
    for col, d in enumerate((N, E, S, W)):
        start_col[d] = col
        place(col, 2, shrink(stubs[d], SUPER, SUPER, OUT, OUT))

    # two particles in row 2's spare cells: the blue water head and the
    # yellow burst a razed piece goes up in
    parts = {}
    for col, folder, name, size in (
            (4, "Particles blue", "particleBlue_1.png", 26),
            (5, "Particles yellow", "particleYellow_1.png", 40)):
        pw, ph, ppx = pnglite.read_png(os.path.join(root, folder, name))
        dw = size if pw >= ph else pw * size // ph
        dh = size if ph > pw else ph * size // pw
        small = shrink(ppx, pw, ph, dw, dh)
        ox, oy = col * OUT, 2 * OUT
        for y in range(dh):
            d = ((oy + y) * aw + ox) * 4
            atlas[d:d + dw * 4] = small[y * dw * 4:(y + 1) * dw * 4]
        parts[col] = (ox, oy, dw, dh)

    png = pnglite.write_png(aw, ah, bytes(atlas))
    sys.stdout.write(
        "# generated by tools/gen_pipes.py — do not edit\n"
        "# Kenney 'Puzzle Pack 2' pipes, CC0\n"
        "# (surfer/assets/kenney/lib/2d/Puzzle Pack 2/Pipes)\n"
        "#\n"
        "# ONE atlas, %dpx cells: row 0 the seven shapes EMPTY, row 1 the\n"
        "# same shapes FILLED, row 2 the four green start stubs (by emit\n"
        "# direction) and the water-head particle. A piece is a sprite\n"
        "# whose src rect picks its cell; the nominal %dpx tile sits\n"
        "# centred with %dpx of coupling overhang baked on every side.\n"
        "CELL = %d\n"
        "PAD = %d\n"
        "SPR = %d\n"
        "SHAPE_COL = %r\n"
        "ROW_EMPTY, ROW_FILL, ROW_START = 0, 1, 2\n"
        "START_COL = %r\n"
        "PART = %r\n"
        "PART2 = %r\n"
        "ATLAS = %r\n" % (OUT, CELL, PAD, CELL, PAD, OUT,
                          shape_col, start_col, parts[4], parts[5], png))
    sys.stderr.write("pipes: %dx%d atlas, %d KB png\n"
                     % (aw, ah, len(png) // 1024))


if __name__ == "__main__":
    main()
