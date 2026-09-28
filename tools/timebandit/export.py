"""Export Time Bandit's art and level data as files a Tulip app reads.

    python3 tools/timebandit/export.py disk.stx [outdir]

outdir defaults to the desktop user drawer's timebandit/ folder, so the
game data lands beside the app and never in this repo -- it is a
commercial game, and these files are only ever made from the owner's
own disk. Writes, per palette the exported levels use:

  tiles_pN.png     all 280 16x16 tiles, 20 across, opaque
  sprites_pN.png   all 316 16x16 sprite frames, 20 across, alpha from
                   the game's own masks

  sprites_pN_xS.png  the sprite atlas again at S times (default 3),
  tiles_pN_xS.png    and the tiles, nearest-neighbour: surfer's
                   image_scale is bilinear and would blur the pixel art
  levelN.png       the whole built level at 1x, for a camera sprite to
                   pan across with set_src and scale by S (a 64x62 level
                   at 3x would be an 18 MB image)
  items_pN_xS.png  the tiles again, with the overlay tiles (236 up:
                   arrows, treasure, locks, keys) cut out by their masks
                   at $5fafe so they sit over whatever floor they are on
  tbdata.py        the tables every level shares: actor types ($31588),
                   animations ($31308), script operand lengths ($26f08)

and one data module per level and variant, levelN_vV.py (V 0..15 is
the game's 1A..4D), holding the built cell grid
(level.py), the gates, exits, actors and the level's name and palette.
A tile or frame n sits at ((n % 20) * 16, (n // 20) * 16).
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
import extract            # noqa: E402
import level              # noqa: E402
from pnglite import write_png   # noqa: E402

PER_ROW = 20
N_FRAMES = 316
SPRITE_MASKS = 0x5D5BE
SPRITE_ART = 0x5FD3E
SPRITE_TYPES = 0x31588


def sheet(n, cell, pal):
    """A PNG of n 16x16 cells; cell(i) -> (indices, mask|None)."""
    w, h, px = rgba_sheet(n, cell, pal)
    return write_png(w, h, px)


def upscale(png_rgba, w, h, s):
    """Nearest-neighbour s-times copy of an RGBA byte buffer."""
    out = bytearray(w * s * h * s * 4)
    row = w * s * 4
    for y in range(h):
        src = png_rgba[y * w * 4:(y + 1) * w * 4]
        line = bytearray(row)
        for x in range(w):
            line[x * s * 4:(x + 1) * s * 4] = src[x * 4:x * 4 + 4] * s
        for k in range(s):
            o = (y * s + k) * row
            out[o:o + row] = line
    return bytes(out)


def rgba_sheet(n, cell, pal):
    """(w, h, RGBA bytes) of n cells, 20 across; a set mask bit is
    see-through."""
    rows = (n + PER_ROW - 1) // PER_ROW
    w, h = PER_ROW * 16, rows * 16
    px = bytearray(w * h * 4)
    for i in range(n):
        idx, mask = cell(i)
        ox, oy = (i % PER_ROW) * 16, (i // PER_ROW) * 16
        for y in range(16):
            for x in range(16):
                if mask and (mask[y] >> (15 - x)) & 1:
                    continue
                r, g, b = pal[idx[y][x]]
                o = ((oy + y) * w + ox + x) * 4
                px[o:o + 4] = bytes((r, g, b, 255))
    return w, h, bytes(px)


def level_rgba(img, lv, pal=None):
    pal = pal or img.palette(lv.pal)
    w, h = lv.w * 16, lv.h * 16
    px = bytearray(w * h * 4)
    cache = {}
    for cy in range(lv.h):
        for cx in range(lv.w):
            t = lv.grid[cy][cx] & 0xFF
            if t not in cache:
                cache[t] = img.tile_indices(t)
            idx = cache[t]
            for y in range(16):
                o = ((cy * 16 + y) * w + cx * 16) * 4
                px[o:o + 64] = b"".join(bytes(pal[c]) + b"\xff"
                                        for c in idx[y])
    return w, h, bytes(px)


def cycling(words):
    """The palette entries that colour-cycle: negative words ($2855a)."""
    return [i for i, v in enumerate(words) if v & 0x8000]


def level_mask(img, lv, index):
    """The built level as an A8-in-RGBA mask of the pixels drawn in one
    palette index: white, opaque where the index is, clear elsewhere. The
    app loads it as a tintable mask over the map and retints it every
    tick, which is the colour cycle without baking twelve maps."""
    w, h = lv.w * 16, lv.h * 16
    px = bytearray(w * h * 4)
    cache = {}
    for cy in range(lv.h):
        for cx in range(lv.w):
            t = lv.grid[cy][cx] & 0xFF
            if t not in cache:
                cache[t] = img.tile_indices(t)
            idx = cache[t]
            for y in range(16):
                row = idx[y]
                for x in range(16):
                    if row[x] == index:
                        o = ((cy * 16 + y) * w + cx * 16 + x) * 4
                        px[o:o + 4] = b"\xff\xff\xff\xff"
    return w, h, bytes(px)


OVERLAY_MASKS = 0x5FAFE
OVERLAY_FIRST = 236


def item_cell(img, t):
    idx = img.tile_indices(t)
    if t < OVERLAY_FIRST:
        return idx, None
    mask = [struct.unpack_from(">H", img.m, OVERLAY_MASKS - level.BASE
                               + (t - OVERLAY_FIRST) * 32 + 2 * y)[0]
            for y in range(16)]
    return idx, mask


def sprite_cell(img, f):
    idx = level.planar16(img.m, SPRITE_ART - level.BASE + f * 128, 16)
    mask = [struct.unpack_from(">H", img.m,
                               SPRITE_MASKS - level.BASE + f * 32 + 2 * y)[0]
            for y in range(16)]
    return idx, mask


def sprite_type(img, kind):
    """(first frame, anim table index, ...) -- $31588, 16 bytes a type."""
    return struct.unpack_from(">8H", img.m,
                              SPRITE_TYPES - level.BASE + kind * 16)


POWER_PILL = 234


def palette_states(img, lv):
    """('' , the stored palette) and ('_sK', it with script run K laid
    over) for each palette run the level's scripts contain."""
    setup = level.setup_palette(img, lv)
    if setup is not None:
        # the level paints its own palette on the first tick (OMEGA
        # COMPLEX: palette 12, stored all black, set per variant) -- so
        # that IS the palette, and its runs are variants, not states.
        # Named for the level and the palette, never '': palette 12's
        # bare state belongs to the Excalibur, and the atlases are keyed
        # by palette number and suffix
        tag = "_l%d_%06x" % (lv.n, zlib.crc32(struct.pack(">16H", *setup)) & 0xFFFFFF)
        return [(tag, setup)]
    base = img.palette_words(lv.pal)
    out = [("", base)]
    for k, g in enumerate(level.script_palette_states(img, lv)):
        words = list(base)
        for i, w in g.items():
            if i < 16:
                words[i] = w
        out.append(("_s%d" % k, words))
    if any(POWER_PILL in row for row in lv.grid):
        # a power pellet sets colour 15 to $007 in the VBL until its
        # timer runs out ($285f4): SHADOWLAND's ghosts go blue
        words = list(base)
        words[15] = 0x007
        out.append(("_pw", words))
    return out


def level_module(img, lv, states):
    out = ["# Generated by tools/timebandit/export.py from the owner's",
           "# own disk. Do not commit.",
           "NAME = %r" % lv.name,
           "W, H = %d, %d" % (lv.w, lv.h),
           "PALETTE = %d" % lv.pal,
           "# the palette's 16 ST words, and the states its scripts switch",
           "# it to (op $11): suffix -> words; '' is the palette as stored",
           "PALETTE_WORDS = %r" % img.palette_words(lv.pal),
           "PAL_STATES = %r" % [(sfx, words) for sfx, words in states],
           "# GRID (W*H tile bytes, row by row) and SCRIPTS are in the",
           "# .bin beside this file: level_bin() -- as text they were",
           "# three quarters of the app"]
    exits = [r for _, _, r in lv.records]
    out.append("# flag k: a cell that runs script k (0 = the journal,")
    out.append("# 1..16 = gate to level k)")
    out.append("FLAGS = %r" % [(x, y, k) for x, y, k in lv.flags])
    out.append("# exit k: (level, p1x, p1y, p2x, p2y)")
    out.append("EXITS = %r" % exits)
    out.append("# the cell that takes exit k directly ($60|k), if any")
    out.append("EXIT_CELLS = %r" % [(x, y) for x, y, _ in lv.records])
    acts, movers = [], []
    for x, y, kind, extra in lv.actors:
        if extra:
            movers.append((x, y, kind, extra))
        else:
            acts.append((x, y, kind, sprite_type(img, kind)[0]))
    out.append("# still actors -- the hub's gates: (x, y, kind, frame)")
    out.append("ACTORS = %r" % acts)
    out.append("# actors that move from the start (kind 6 fireballs):")
    out.append("# (x, y, kind, (wait, dir, step))")
    out.append("MOVERS = %r" % movers)
    out.append("TELEPORTS = %r" % lv.teleports)
    names = []
    for n in range(17):
        try:
            names.append(level.Level(img, n).name)
        except Exception:
            names.append("?")
    out.append("LEVEL_NAMES = %r" % names)
    out.append("START = (5, 5)       # $2085a, player 1's start cell")
    h = lv.hdr
    out.append("VARIANT = %d          # the game's %s" % (lv.variant,
                                                         lv.label()))
    out.append("LABEL = %r" % lv.label())
    out.append("MIRROR_X, MIRROR_Y = %r, %r" % (lv.mx, lv.my))
    out.append("# monster spawn points, keys, locks, treasures, kinds")
    out.append("SPAWNS = %r" % lv.spawns())
    out.append("KEYS = %r" % lv.keys())
    out.append("LOCKS = %r" % lv.locks())
    out.append("TREASURES = %r" % lv.treasures())
    out.append("MONSTERS = %r" % lv.monsters())
    base, tab = img.l(h + 0x1C), img.l(h + 0x20)
    # The table is a fixed 64 words. An unused slot points at the table
    # itself, and live scripts can follow one: GHOST TOWN's 30 and 31
    # are unused and 32..63 are real (its tick script jumps to 56), and
    # the hub's 17 is unused with 33 -- "THERE NO LONGER EXISTS A GATE"
    # -- after it. Stopping at the first unused slot lost all of those.
    # No table at all ($20 = 0, OMEGA COMPLEX): only the tick script.
    offs = [img.w(tab + 2 * k) for k in range(64)] if tab else []
    end = max([o for o in offs if base + o < tab] + [0]) + 0x800
    out.append("SCRIPT_OFFS = %r" % offs)
    out.append("OVERLAYS = %r" % lv.overlays)
    return "\n".join(out) + "\n"


def level_bin(img, lv):
    """The grid, W*H tile bytes row by row, then the script bytes."""
    h = lv.hdr
    base, tab = img.l(h + 0x1C), img.l(h + 0x20)
    offs = [img.w(tab + 2 * k) for k in range(64)] if tab else []
    end = max([o for o in offs if base + o < tab] + [0]) + 0x800
    grid = b"".join(bytes(t & 0xFF for t in row) for row in lv.grid)
    return grid + bytes(img.m[base - level.BASE:base - level.BASE + end])


def shared_module(img):
    types = [struct.unpack_from(">8H", img.m,
                                SPRITE_TYPES - level.BASE + k * 16)
             for k in range(135)]
    anims = [list(img.m[0x31308 - level.BASE + k * 32:
                        0x31308 - level.BASE + k * 32 + 32])
             for k in range(20)]
    lens = [struct.unpack_from("b", img.m, 0x26F08 - level.BASE + i)[0]
            for i in range(46)]
    return "\n".join([
        "# Generated by tools/timebandit/export.py. Do not commit.",
        "# actor type k ($31588): first frame, ?, animation, step, flags,",
        "# speed mask hi, lo, ?",
        "TYPES = %r" % types,
        "# 20 animations x (4 dirs x 8 steps) of frame offsets ($31308)",
        "ANIMS = %r" % anims,
        "# script opcode operand lengths ($26f08)",
        "OP_LEN = %r" % lens,
        "# the text fonts (script codes 4, 5, 6; 6 is the default): 20",
        "# bytes a glyph from ' ', 10 rows of (main layer, second layer)",
        "FONTS = %r" % {4: bytes(img.m[0x691BE - level.BASE:0x6965A - level.BASE]),
                        5: bytes(img.m[0x6965A - level.BASE:0x69AF6 - level.BASE]),
                        6: bytes(img.m[0x69AF6 - level.BASE:0x69F92 - level.BASE])},
        "# the font a land's text starts in: the lands screen draws each",
        "# name in it ($255da: font code, at x y, name) and the code stays",
        "# in force on the way in (read off $246cc in Hatari: EXCALIBUR 4,",
        "# GUARDIAN and SENTINEL 6). The hub is not in the table; 5 measured",
        "LAND_FONTS = %r" % land_fonts(img),
        "# the colour-cycle table ($30fba): a palette word of -n shows",
        "# CYCLE[n][phase], phase +1 a game tick, 12 of them ($2855a)",
        "CYCLE = %r" % img.cycle_rows(),
        "# THE TIMEGATES JOURNAL's page (op $28, $25754), drawn on the",
        "# text screen: see journal_table()",
        "JOURNAL = %r" % journal_table(img),
        "HUD = %r" % hud_table(img),
        "# the palette text screens are drawn in ($30df2)",
        "TEXT_PALETTE = %r" % [tuple(((img.w(0x30DF2 + 2 * k) >> sh) & 7) * 255 // 7
                                     for sh in (8, 4, 0)) for k in range(16)],
        ]) + "\n"


def journal_table(img):
    """What op $28 draws ($25754), as data:
      rules      (col, y) of each '=' rule, and the string ($2572b, $25740)
      none       the "(NO ARTIFACTS)" string ($256e2)
      icons      17 (x, y, frame): a land's gate picture, 16x16 at 4
                 planes, from $6843e ($256f8 screen offsets, $2571a frames)
      art        frame -> 256 palette indices, for the frames used
      artifacts  bit -> 256 indices ($5d0be + bit*128), drawn left to right
                 from artifact_at for each bit set in var 6 ($7e)
      lands      16 (control string, name): font, at x y ($255da); the
                 name follows a 3-cell label, digit+letter of the variant
                 the land was COMPLETED in ($20874), in colour $46, the
                 name in $37
    All pixel data are indices into the text palette."""
    B = level.BASE
    m = img.m

    def z(a):
        e = m.index(b"\0", a - B)
        return bytes(m[a - B:e]), e + 1 + B

    def art16(a):
        return bytes(c for row in level.planar16(m, a - B, 16) for c in row)

    def xy(off):
        return (off % 160) // 8 * 16, off // 160

    rule, _ = z(0x2572B)
    rules = [(img.w(0x25740 + 4 * i), img.w(0x25742 + 4 * i))
             for i in range(5)]
    none, _ = z(0x256E2)
    frames = [img.b(0x2571A + i) for i in range(17)]
    icons = [xy(img.w(0x256F8 + 2 * i)) + (frames[i],) for i in range(17)]
    art = {f: art16(0x6843E + f * 128) for f in set(frames)}
    artifacts = [art16(0x5D0BE + b * 128) for b in range(16)]
    lands, a = [], 0x255DA
    for n in range(16):
        ctrl, a = z(a)
        name, a = z(a)
        lands.append((ctrl, name))
    return {"rule": rule, "rules": rules, "none": none, "icons": icons,
            "art": art, "artifacts": artifacts, "artifact_at": xy(0x12D0),
            "lands": lands, "label_color": 0x46, "name_color": 0x37}


def hud_table(img):
    """The right-hand panel ($2a896, $2a6ca, $2a716, $26792), as data.
    RANKS is $252cc, 16 bytes each: a 9-letter name, the rating it
    starts at ($a), cubits/10 a kill ($c, player +$7a) and the drift a
    tick at that rank ($e, signed). POINTS the " (20)" strings ($252a8,
    6 bytes each, by that multiplier). The lingering measure ($2a810):
    DIST_W by the Manhattan distance of a remembered cell, AGE its
    divisor by age (index 31 is the newest). STEPS is the word list
    $2a76e walks from $2525c -- it runs PAST its nine thresholds into
    the next tables for a small measure, and the ST's answer is whatever
    it finds there, so the words are exported as memory, not as a
    list someone tidied. KEY is the key icon ($5d03e): 16x16, 4-plane."""
    B = level.BASE
    m = img.m
    ranks = []
    for k in range(10):
        a = 0x252CC + 16 * k
        name = bytes(m[a - B:a - B + 9]).rstrip(b" \0")
        ranks.append((name, img.w(a + 10), img.w(a + 12),
                      img.w(a + 14) - (0x10000 if img.w(a + 14) & 0x8000
                                       else 0)))
    points = [bytes(m[0x252A8 - B + 6 * k:0x252A8 - B + 6 * k + 5]).rstrip(b"\0")
              for k in range(6)]
    steps = [img.w(0x2525C + 2 * k) for k in range(64)]
    key = bytes(c for row in level.planar16(m, 0x5D03E - B, 16) for c in row)
    # the logo and credits ($259d6): 98 rows of 7 16-pixel blocks from
    # $6c4b2, 4 planes interleaved a word each, copied to the top of the
    # panel (screen block 12, y 0 -- where player 2's panel would be)
    logo = bytearray()
    for r in range(98):
        for b in range(7):
            o = 0x6C4B2 - B + r * 56 + b * 8
            pl = [m[o + 2 * k] << 8 | m[o + 2 * k + 1] for k in range(4)]
            for bit in range(15, -1, -1):
                logo.append(sum(((pl[k] >> bit) & 1) << k for k in range(4)))
    # ...and the port's own credit under the ST's two (credit.py), in
    # their hand and their colours
    import credit
    extra, _ = credit.block(logo)
    logo += bytes(extra)
    return {"logo": bytes(logo), "logo_w": 112, "logo_h": 98 + credit.ROWS,
            "ranks": ranks, "points": points, "steps": steps,
            "age": list(m[0x25270 - B:0x25290 - B]),
            "dist_w": [img.w(0x25290 + 2 * k) for k in range(12)],
            "key": key, "font": 4, "text": 0x46, "name": 0x37,
            "label": 0x21, "start_rating": 0x1C2, "start_rank": 5}


def land_fonts(img):
    out, a = {0: 5}, 0x255DA
    for n in range(1, 17):
        m = img.m
        font = m[a - level.BASE]
        a = m.index(b"\0", a - level.BASE) + level.BASE + 1   # code, at x y
        a = m.index(b"\0", a - level.BASE) + level.BASE + 1   # the name
        out[n] = font
    return out


# TB_MAPS=1 also writes each level's map and colour-cycle masks as PNGs,
# and the 1x atlases -- the game builds the maps itself and loads only the
# scaled atlases, so these are for looking at
MAPS = os.environ.get("TB_MAPS") == "1"


def main():
    stx = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser(
        "~/.local/share/tulipcc2/timebandit")
    os.makedirs(outdir, exist_ok=True)
    img = level.Image(extract.image(open(stx, "rb").read()))
    scale = int(os.environ.get("TB_SCALE", "3"))
    # the hub; every variant of each land ported
    levels = [(0, [0]), (13, range(16)), (10, range(16)), (12, range(16)),
              (7, range(16)), (1, range(16)), (2, range(16)), (3, range(16)), (4, range(16)), (5, range(16)),
              (6, range(16)), (8, range(16)), (9, range(16)), (11, range(16)), (14, range(16)), (15, range(16)), (16, range(16)),
              (17, [0])]    # THE END: the sunset after the journal's letter
    open(os.path.join(outdir, "tbdata.py"), "w").write(shared_module(img))
    # every tile's 256 palette indices: what the game builds a level's
    # map and its colour-cycle masks from
    with open(os.path.join(outdir, "tiles.bin"), "wb") as f:
        for t in range(256):
            f.write(bytes(c for row in img.tile_indices(t) for c in row))
    # every sprite frame's palette indices, 255 where its mask is clear:
    # THE END recolours its sprites as its palette steps, the one level
    # whose script walks through more palettes than it is worth baking
    with open(os.path.join(outdir, "sprites.bin"), "wb") as f:
        for i in range(N_FRAMES):
            idx, mask = sprite_cell(img, i)
            f.write(bytes(255 if (mask[y] >> (15 - x)) & 1 else idx[y][x]
                          for y in range(16) for x in range(16)))
    if not MAPS:
        # what earlier exports wrote and the game no longer loads
        for f in os.listdir(outdir):
            if (f.startswith("level") and f.endswith(".png")) or (
                    f.startswith(("tiles_p", "sprites_p")) and
                    f.endswith(".png") and "_x" not in f):
                os.unlink(os.path.join(outdir, f))
    pals = set()
    for n, variants in levels:
        for v in variants:
            lv = level.Level(img, n, variant=v)
            states = palette_states(img, lv)
            name = "level%d_v%d" % (n, v)
            for sfx, words in states:
                pals.add((lv.pal, sfx, tuple(words)))
                if not MAPS:
                    continue         # the game builds these ($28e78 draw)
                w, h, px = level_rgba(img, lv, img.palette(0, words))
                open(os.path.join(outdir, name + sfx + ".png"), "wb").write(
                    write_png(w, h, px))
                for i in cycling(words):
                    mw, mh, mpx = level_mask(img, lv, i)
                    open(os.path.join(outdir, "%s%s_c%d.png" % (name, sfx, i)),
                         "wb").write(write_png(mw, mh, mpx))
            with open(os.path.join(outdir, name + ".py"), "w") as f:
                f.write(level_module(img, lv, states))
            with open(os.path.join(outdir, name + ".bin"), "wb") as f:
                f.write(level_bin(img, lv))
        print("level %d  %s  %dx%d  palette %d  %d variant(s)"
              % (n, lv.name, lv.w, lv.h, lv.pal, len(variants)))
    for p, sfx, words in sorted(pals):
        pal = img.palette(0, list(words))
        p = "%d%s" % (p, sfx)
        tiles = sheet(level.N_TILES, lambda i: (img.tile_indices(i), None),
                      pal)
        sprites = sheet(N_FRAMES, lambda i: sprite_cell(img, i), pal)
        if MAPS:                     # 1x: for looking at, not for the game
            open(os.path.join(outdir, "tiles_p%s.png" % p), "wb").write(tiles)
            open(os.path.join(outdir, "sprites_p%s.png" % p),
                 "wb").write(sprites)
        w, h, px = rgba_sheet(N_FRAMES, lambda i: sprite_cell(img, i), pal)
        open(os.path.join(outdir, "sprites_p%s_x%d.png" % (p, scale)),
             "wb").write(write_png(w * scale, h * scale,
                                   upscale(px, w, h, scale)))
        w, h, px = rgba_sheet(level.N_TILES,
                              lambda i: (img.tile_indices(i), None), pal)
        open(os.path.join(outdir, "tiles_p%s_x%d.png" % (p, scale)),
             "wb").write(write_png(w * scale, h * scale,
                                   upscale(px, w, h, scale)))
        w, h, px = rgba_sheet(level.N_TILES, lambda i: item_cell(img, i),
                              pal)
        open(os.path.join(outdir, "items_p%s_x%d.png" % (p, scale)),
             "wb").write(write_png(w * scale, h * scale,
                                   upscale(px, w, h, scale)))
        print("palette %s: tiles %d bytes, sprites %d bytes"
              % (p, len(tiles), len(sprites)))
    print("wrote", outdir)


if __name__ == "__main__":
    main()
