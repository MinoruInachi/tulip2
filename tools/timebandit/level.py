"""Build a Time Bandit level's cell grid the way the game does.

Reads the RAM image extract.py writes and reproduces what the level
setup ($28b9e onward) leaves in the cell grid at $45aaa -- one word per
cell, low byte the tile, high byte an object id. Verified against a
Hatari RAM dump of THE TIMEGATES (compare() below).

Level table at $2b7a0, one long per level -> a header:

  +$00..+$0c  object lists (spawned elsewhere)
  +$10        the TILE OVERLAY list (the _overlay() interpreter, $294e8)
  +$14        the wall bitmap: 1 bit per cell, rows padded to a byte
  +$18        zones: (type, x0, y0, x1, y1)... until a byte >= $80
  +$1c, +$20  two further data pointers, not yet understood
  +$58, +$59  width, height in cells
  +$5b        palette number (16 words each at $30e12)
  +$7c        the level's name

Zones are 50-byte records at $2b812: wall tile base, floor tile base,
eight floor variants, then four variants per wall CATEGORY. A wall's
category is its 4-neighbour mask (up, right, down, left, high bit
first) through the table at $29132 -- or $29142 when the wall base is
$3a, the bushes, which only care about left and right. Variants are
picked by the game's own LCG (x*125, >>3), so which of four bush
drawings a cell gets depends on the seed and will not match a dump.

Tiles: 16x16, four interleaved bitplanes, 128 bytes, tile n at
$555be + n*128, 280 of them.
"""
import struct

BASE = 0x20000
GRID_W = 64          # the grid is 64 words wide whatever the level is
TILE_BASE = 0x555BE
N_TILES = 280
LEVEL_TABLE = 0x2B7A0
ZONES = 0x2B812
PALETTES = 0x30E12
COMPOSITES = 0x31212
CAT_TABLE = 0x29132
CAT_TABLE_BUSH = 0x29142
BUSH_BASE = 0x3A

# Mirroring a variant ($292ee): tile codes that face a way are swapped.
# The x swap and the y swap both test the ORIGINAL code and the y one is
# written last, so with both flips a code in both tables takes the y
# answer -- the game's own quirk, kept.
SWAP_X = {0xED: 0xEF, 0xEF: 0xED, 0xB8: 0xB9, 0xB9: 0xB8, 0xBA: 0xBB,
          0xBB: 0xBA, 0xA7: 0xA8, 0xA8: 0xA7, 0xA9: 0xAA, 0xAA: 0xA9,
          0x50: 0x51, 0x51: 0x50, 0x52: 0x53, 0x53: 0x52, 0x56: 0x57,
          0x57: 0x56, 0xCB: 0x5B, 0x5B: 0xCB}
SWAP_Y = {0xEE: 0xEC, 0xEC: 0xEE, 0xA1: 0xA3, 0xA3: 0xA1, 0x50: 0x52,
          0x52: 0x50, 0x51: 0x53, 0x53: 0x51, 0xB8: 0xBA, 0xB9: 0xBB,
          0xBA: 0xB8, 0xBB: 0xB9, 0xA7: 0xA9, 0xA8: 0xAA, 0xA9: 0xA7,
          0xAA: 0xA8}
# ...and an object wider or taller than a cell has its anchor moved so
# its footprint lands mirrored ($2923e x, $292aa y)
SHIFT_X = {0xCB: -1, 0x5B: -1, 0x7A: -1, 0x75: -1, 0x73: -1, 0x66: -1,
           0x87: -1, 0x8A: -1, 0x74: 1, 0x76: 1, 0x6B: -4}
SHIFT_Y = {0x66: -1, 0x62: -1, 0x60: -1, 0x84: -1, 0x80: -1, 0x78: -1}


CYCLE = 0x30FBA          # colour-cycle rows, 24 bytes each (row 0 unused)
CYCLE_ROWS = 24          # to $311fa, short of the composites at $31212


def pal_word(v):
    """A palette word as the VBL reads it ($2855a): negative is -n, the
    cycle row n, kept whole; anything else is an ST colour."""
    return v & 0xFFFF if v & 0x8000 else v & 0x777


class Image:
    def __init__(self, data):
        self.m = data

    def b(self, a):
        return self.m[a - BASE]

    def w(self, a):
        return struct.unpack_from(">H", self.m, a - BASE)[0]

    def l(self, a):
        return struct.unpack_from(">I", self.m, a - BASE)[0]

    def palette_words(self, n):
        return [pal_word(self.w(PALETTES + 32 * n + 2 * k)) for k in range(16)]

    def cycle_rows(self):
        """The colour-cycle table ($30fba): row n is what a palette word
        of -n shows, 12 colours, one step per game tick ($2855a)."""
        return [[self.w(CYCLE + 24 * n + 2 * i) & 0x777 for i in range(12)]
                for n in range(CYCLE_ROWS)]

    def palette(self, n, words=None):
        """16 (r, g, b) for palette n (or these ST words), 3-bit channels
        scaled to 8. A cycling entry (a negative word) takes its row's
        phase-0 colour; the app retints it every tick."""
        rows = self.cycle_rows()
        out = []
        for v in (words or self.palette_words(n)):
            if v & 0x8000:
                v = rows[(0x10000 - v) % CYCLE_ROWS][0]
            out.append(tuple(((v >> s) & 7) * 255 // 7 for s in (8, 4, 0)))
        return out

    def tile_indices(self, n):
        """16 rows of 16 colour indices for tile n."""
        return planar16(self.m, TILE_BASE - BASE + n * 128, 16)


def planar16(m, off, rows):
    """ST low-res: per 16 pixels, four plane words; bit 15 is leftmost."""
    out = []
    for y in range(rows):
        p = struct.unpack_from(">4H", m, off + y * 8)
        out.append([((p[0] >> (15 - x)) & 1) | (((p[1] >> (15 - x)) & 1) << 1)
                    | (((p[2] >> (15 - x)) & 1) << 2)
                    | (((p[3] >> (15 - x)) & 1) << 3) for x in range(16)])
    return out


class Rng:
    """The game's generator ($2921c): x = x*125, answer x>>3, 0 resets."""

    def __init__(self, seed=0x12B9B09F):
        self.x = seed

    def next(self):
        self.x = (self.x * 125) & 0xFFFFFFFF
        if self.x == 0:
            self.x = 0x12B9B09F
            return self.next()
        return self.x >> 3


class Level:
    """Level n as variant v (0..15, the game's "1A".."4D"): bit 0 flips it
    top to bottom, bit 1 left to right, bits 2-3 pick which of the four
    sets of spawn points, keys, locks, treasures and monsters it uses,
    and the overlay list's $ff masks test 1 << v."""

    def __init__(self, img, n, variant=0, rng=None):
        self.img = img
        self.n = n
        self.hdr = img.l(LEVEL_TABLE + 4 * n)
        h = self.hdr
        self.w = img.b(h + 0x58)
        self.h = img.b(h + 0x59)
        self.pal = img.b(h + 0x5B)
        self.variant = variant
        self.my = bool(variant & 1)
        self.mx = bool(variant & 2)
        name = bytes(img.m[h + 0x7C - BASE:h + 0x7C - BASE + 32])
        self.name = name.split(b"\0")[0].decode("latin1")
        self.variant_mask = 1 << variant
        self.rng = rng or Rng()
        self.grid = [[0] * self.w for _ in range(self.h)]
        self.warnings = []      # overlay writes outside the grid (level 8)
        self._zones()
        self._bitmap()
        self._walls()
        self._floors()
        self._overlay()

    def fx(self, x):
        return self.w - 1 - x if self.mx else x

    def fy(self, y):
        return self.h - 1 - y if self.my else y

    def label(self):
        return "%d%s" % ((self.variant >> 2) + 1, "ABCD"[self.variant & 3])

    def picks(self, list_off, mask):
        """A placement list ($28f88): the (x, y) pairs whose mask bit is
        set, mirrored."""
        a = self.img.l(self.hdr + list_off)
        return [(self.fx(self.img.b(a + 2 * i)), self.fy(self.img.b(a + 2 * i + 1)))
                for i in range(32) if mask >> i & 1]

    def group(self):
        return (self.variant & 0xC) >> 2

    def spawns(self):
        return self.picks(0x00, self.img.l(self.hdr + 0x30 + 4 * self.group()))

    def keys(self):
        return self.picks(0x04, self.img.w(self.hdr + 0x40 + 2 * self.group()))

    def locks(self):
        return self.picks(0x08, self.img.w(self.hdr + 0x48 + 2 * self.group()))

    def treasures(self):
        return self.picks(0x0C, self.img.w(self.hdr + 0x50 + 2 * self.group()))

    def monsters(self):
        a = self.hdr + 0x5C + self.group() * 8
        return list(self.img.m[a - BASE:a - BASE + 8])

    # zones: rectangles of the map that share a tile set
    def _zones(self):
        img, a = self.img, self.img.l(self.hdr + 0x18)
        self.zones = []
        while img.b(a) < 0x80:
            t, x0, y0, x1, y1 = (img.b(a + i) for i in range(5))
            x0, x1, y0, y1 = self.fx(x0), self.fx(x1), self.fy(y0), self.fy(y1)
            self.zones.append((t, min(x0, x1), min(y0, y1),
                               max(x0, x1), max(y0, y1)))
            a += 5

    def zone_at(self, x, y):
        for t, x0, y0, x1, y1 in self.zones:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return t
        raise ValueError("no zone at %d,%d" % (x, y))

    def _zone_rec(self, x, y):
        a = ZONES + 50 * self.zone_at(x, y)
        return [self.img.b(a + i) for i in range(50)]

    def _bitmap(self):
        a = self.img.l(self.hdr + 0x14)
        for y in range(self.h):
            for x in range(self.w):
                if x % 8 == 0:
                    bits = self.img.b(a)
                    a += 1
                if bits & (0x80 >> (x % 8)):
                    self.grid[self.fy(y)][self.fx(x)] = 0xFF   # wall

    def _walls(self):
        g, W, H = self.grid, self.w, self.h
        at = lambda x, y: g[y][x] if 0 <= x < W and 0 <= y < H else 0
        for y in range(H):
            for x in range(W):
                if not g[y][x]:
                    continue
                mask = ((at(x, y - 1) != 0) << 3 | (at(x + 1, y) != 0) << 2
                        | (at(x, y + 1) != 0) << 1 | (at(x - 1, y) != 0))
                if y == 0:
                    mask &= 7
                if y == H - 1:
                    mask &= 0xD
                if x == 0:
                    mask &= 0xE
                if x == W - 1:
                    mask &= 0xB
                z = self._zone_rec(x, y)
                table = CAT_TABLE_BUSH if z[0] == BUSH_BASE else CAT_TABLE
                cat = self.img.b(table + mask)
                if cat == 3 and at(x + 1, y + 1):
                    cat = 9
                r = self.rng.next() & 3
                g[y][x] = z[10 + cat * 4 + r] + z[0]

    def _floors(self):
        g = self.grid
        for y in range(self.h):
            for x in range(self.w):
                if g[y][x]:
                    continue
                z = self._zone_rec(x, y)
                g[y][x] = (z[2 + (self.rng.next() & 7)] + z[1]) & 0xFF

    def _composite(self, tile):
        """Extra (tile, dx, dy) cells a tile drags along ($31212)."""
        a = COMPOSITES
        while self.img.w(a):
            if self.img.w(a) == tile:
                p = self.img.l(a + 2)
                out = []
                while self.img.w(p):
                    t = self.img.w(p)
                    off = struct.unpack_from(">h", self.img.m, p + 2 - BASE)[0]
                    # a signed byte distance in a 128-byte row: -2 is the
                    # cell to the LEFT, not 63 cells right one row up
                    dy, rem = divmod(off + GRID_W, GRID_W * 2)
                    out.append((t & 0xFF, (rem - GRID_W) // 2, dy))
                    p += 4
                return out
            a += 6
        return []

    def _overlay(self):
        """The tile overlay list ($294e8). A byte >= $40 sets the current
        code, a byte below it is an x with its y following. Codes:

          $f9 t     literal tile t, no composite expansion
          $fb p     spawn actor p at each cell; p in 6..8 takes 3 more
                    bytes per cell
          $fc       a TELEPORT: each cell is followed by the target x, y
          $fe       a 5-byte record per cell (table at $24da0)
          $fa       one flag byte per cell (ORed into the high byte)
          $ec..$f8  an OVERLAY: drawn over whatever floor is there,
                    through a mask at $5fafe + (code-$ec)*32
          $ff mm    only for level variants whose bit is in mm
          $fd       end
        """
        img, a = self.img, self.img.l(self.hdr + 0x10)
        mask = 0xFFFF
        cur = None
        literal = False
        param = 0
        self.teleports = []     # (x, y, tx, ty)
        self.records = []       # (x, y, (5 bytes))
        self.flags = []         # (x, y, byte)
        self.actors = []        # (x, y, kind, extra)
        self.overlays = []      # (x, y, code) -- floor stays in grid
        take = lambda n: bytes(img.m[a - BASE:a - BASE + n])
        while True:
            c = img.b(a)
            a += 1
            if c == 0xFD:
                return
            if c == 0xFF:
                mask = img.w(a)
                a += 2
                continue
            if not self.variant_mask & mask:
                continue                # the game skips byte by byte
            if c >= 0x40:
                literal = c == 0xF9
                if literal:
                    cur = img.b(a)
                    a += 1
                else:
                    cur = c
                    if c == 0xFB:
                        param = img.b(a)
                        a += 1
                    if self.mx and c in SWAP_X:
                        cur = SWAP_X[c]
                    if self.my and c in SWAP_Y:
                        cur = SWAP_Y[c]
                continue
            x, y = self.fx(c), self.fy(img.b(a))
            a += 1
            if not literal:
                if self.mx:
                    x += SHIFT_X.get(cur, 0)
                if self.my:
                    y += SHIFT_Y.get(cur, 0)
            if not literal and cur == 0xFB:
                extra = ()
                if param in (6, 7, 8):
                    extra = tuple(take(3))
                    a += 3
                self.actors.append((x, y, param, extra))
            elif not literal and cur == 0xFC:
                tx, ty = take(2)
                a += 2
                self.teleports.append((x, y, self.fx(tx), self.fy(ty)))
            elif not literal and cur == 0xFE:
                self.records.append((x, y, tuple(take(5))))
                a += 5
            elif not literal and cur == 0xFA:
                self.flags.append((x, y, img.b(a)))
                a += 1
            elif not literal and cur >= 0xEC:
                self.overlays.append((x, y, cur))
            elif not (x < self.w and y < self.h):
                self.warnings.append(("off grid", cur, x, y))
            else:
                self.grid[y][x] = cur
                if not literal:
                    for t, dx, dy in self._composite(cur):
                        if 0 <= y + dy < self.h and 0 <= x + dx < self.w:
                            self.grid[y + dy][x + dx] = t


OP_LENGTHS = 0x26F08


def _skip_text(m, a):
    while True:
        c = m[a - BASE]
        a += 1
        if c == 0:
            return a
        if c in (2, 7):
            a += 1
        elif c == 3:
            a += 2


def script_palette_states(img, lv):
    """The palettes a level's scripts can switch to. Op $11 writes a word
    of the level's palette ($273d6); they come in runs that set most of
    it at once (the Excalibur's lights), so each run is one state."""
    h = lv.hdr
    base, tab = img.l(h + 0x1C), img.l(h + 0x20)
    starts = [base]
    for k in range(64):
        o = img.w(tab + 2 * k)
        if base + o >= tab:
            break
        starts.append(base + o)
    lens = [struct.unpack_from("b", img.m, OP_LENGTHS - BASE + i)[0]
            for i in range(46)]
    groups = []
    for a in starts:
        cur = {}
        for _ in range(600):
            op = img.b(a)
            if op >= 46 or lens[op] < 0:
                break
            args = [img.b(a + 1 + i) for i in range(lens[op])]
            a += 1 + lens[op]
            if op == 0x03:
                a = _skip_text(img.m, a)
            elif op == 0x0C:
                a = img.m.index(b"\0", a - BASE) + BASE + 1
            if op == 0x11:
                cur[args[0]] = pal_word((args[1] << 8) | args[2])
            elif cur:
                if cur not in groups:
                    groups.append(cur)
                cur = {}
            if op in (0x1B, 0x2B, 0x0B, 0x17):
                break
    return groups


def setup_palette(img, lv):
    """The palette a level's tick script sets up on its first tick, for
    this variant -- or None if it writes none, or does something this
    cannot follow (a call, a goto) before it is done. OMEGA COMPLEX has no
    stored palette at all (12, all black) and paints it here, per variant,
    so the variant's own colours are its BASE palette. Runs the script's
    top from byte 0 the way $2799c does on a level's first tick: vars 3
    and 4 zero, 253..255 the constants 0/1/2, var 1 the variant."""
    base = img.l(lv.hdr + 0x1C)
    lens = [struct.unpack_from("b", img.m, OP_LENGTHS - BASE + i)[0]
            for i in range(46)]
    var = [0] * 256
    var[253], var[254], var[255] = 0, 1, 2
    var[1] = lv.variant
    words = img.palette_words(lv.pal)
    wrote = False

    def s16(v):
        v &= 0xFFFF
        return v - 0x10000 if v & 0x8000 else v

    a = base
    for _ in range(2000):
        op = img.b(a)
        if op >= 46 or lens[op] < 0:
            return None
        n = lens[op]
        args = [img.b(a + 1 + i) for i in range(n)]
        a += 1 + n
        if op == 0x03:
            a = _skip_text(img.m, a)
        elif op == 0x0C:
            a = img.m.index(b"\0", a - BASE) + BASE + 1
        if op == 0x08:                       # if var cond var
            x, y, c = s16(var[args[0]]), s16(var[args[2]]), args[1]
            ok = (x == y, x != y, x < y, x > y, (x & y) != 0)[c] if c < 5 \
                else True
            if not ok:                       # to the matching endif
                depth = 1
                while depth:
                    o = img.b(a)
                    if o >= 46 or lens[o] < 0:
                        return None
                    a += 1 + lens[o]
                    if o == 0x03:
                        a = _skip_text(img.m, a)
                    elif o == 0x0C:
                        a = img.m.index(b"\0", a - BASE) + BASE + 1
                    if o in (0x08, 0x09):
                        depth += 1
                    elif o == 0x0A:
                        depth -= 1
        elif op == 0x0D:
            var[args[0]] = args[1]
        elif op == 0x11:
            if args[0] < 16:
                words[args[0]] = pal_word((args[1] << 8) | args[2])
                wrote = True
        elif op in (0x1B, 0x2B):
            return words if wrote else None
        elif op in (0x15, 0x16, 0x17, 0x09):
            return None
    return None


def compare(level, dump):
    """Cells whose tile differs from a Hatari dump, variants aside."""
    bad = []
    for y in range(level.h):
        for x in range(level.w):
            got = dump[0x45AAA + y * 128 + x * 2 + 1]
            want = level.grid[y][x] & 0xFF
            if got != want:
                bad.append((x, y, want, got))
    return bad


if __name__ == "__main__":
    import sys
    img = Image(open(sys.argv[1], "rb").read())
    lv = Level(img, int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    print(lv.name, lv.w, "x", lv.h, "palette", lv.pal, "zones", lv.zones)
    for row in lv.grid:
        print(" ".join("%3d" % t for t in row))
    print("teleports", lv.teleports)
    print("records", lv.records)
    print("flags", lv.flags)
    print("actors", lv.actors)
    print("overlays", lv.overlays)
    if len(sys.argv) > 3:
        bad = compare(lv, open(sys.argv[3], "rb").read())
        print(len(bad), "cells differ:", bad[:40])
