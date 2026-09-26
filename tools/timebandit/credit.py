"""A third credit under the ST's two, in their hand: "TULIP PORT:" in the
labels' 4x7 capitals (colour 3) and "Brian Whitman" in the names' script
(colour 4, shadowed in 6). Letters the logo already has are CUT from it
-- P R O I : from PROGRAMMING, B i from Bill, a r from Harry, n from
Dunlevy -- and the rest are drawn here in the same strokes. Answers a
112 x ROWS block of palette indices to go under the logo ($259d6's
bitmap, rows 0..97); export.py appends it."""

ROWS = 21
TOP = 1      # the ST's labels are 20 rows apart (PROGRAMMING at 59,
             # GRAPHICS at 79) and the logo is 98 rows, so this label
             # goes at 99, a row into the block
W = 112
LOGO_W = 112


def cut(logo, x0, x1, y0, y1, keep):
    """A rectangle of the logo, only the indices in keep (others 0)."""
    return [[(logo[y * LOGO_W + x] if logo[y * LOGO_W + x] in keep else 0)
             for x in range(x0, x1 + 1)] for y in range(y0, y1 + 1)]


def art(rows, code):
    """ASCII art: '#' label ink, 'Y' script ink, 'c' its shadow."""
    m = {"#": 3, "Y": 4, "c": 6}
    w = max(len(r) for r in rows)
    return [[m.get(ch, 0) for ch in r.ljust(w, ".")] for r in rows]


# label capitals the logo has not got, in PROGRAMMING's 4x7 hand
T_ = art(["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."], 3)
U_ = art(["#..#", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."], 3)
L_ = art(["#...", "#...", "#...", "#...", "#...", "#...", "####"], 3)

# script letters the logo has not got. Rows are the block's rows 4..16
# (capitals) or 6..14 (lower case), baseline 14 like Bill's
W_ = art([
    "YYc........Yc",
    "..Yc.......Yc",
    "..Yc..Yc...Yc",
    "..Yc..Yc...Yc",
    "..Yc..Yc...Yc",
    "..Yc.YcYc..Yc",
    "..Yc.Yc.Yc.Yc",
    "..YcYc...YcYc",
    "..YcYc...YcYc",
    "...YYc....YYc",
    "...Yc......Yc",
], 4)
h_ = art([
    ".Yc.....",
    "YcY.....",
    "Y.Y.....",
    "Y.Y.....",
    "Y.Y.Yc..",
    "Y.YYcY..",
    "Y.Y..Y..",
    "c.Y..Yc.",
    ".Yc...YYc",
], 4)
t_ = art([
    ".Y...",
    ".Y...",
    "YYYc.",
    ".Y...",
    ".Y...",
    ".Y...",
    ".Y...",
    ".cYYc",
], 4)
m_ = art([
    ".Yc.Yc.Yc...",
    "YcYYcYYcY...",
    "Y.Y..Y..Y...",
    "c.Y..Y..Yc..",
    "..Y..Y...YYc",
], 4)


def block(logo):
    g = [[0] * W for _ in range(ROWS)]

    def put(glyph, x, y):
        y += TOP
        for r, row in enumerate(glyph):
            for c, v in enumerate(row):
                if v and 0 <= y + r < ROWS and 0 <= x + c < W:
                    g[y + r][x + c] = v
        return x + len(glyph[0])

    lab = {3}
    ink = {4, 6}
    P = cut(logo, 0, 3, 59, 65, lab)
    R = cut(logo, 5, 8, 59, 65, lab)
    O = cut(logo, 10, 13, 59, 65, lab)
    I = cut(logo, 42, 44, 59, 65, lab)
    COLON = cut(logo, 56, 56, 59, 65, lab)
    x = 0
    for glyph in (T_, U_, L_, I, P):
        x = put(glyph, x, 0) + 1
    x += 3
    for glyph in (P, O, R, T_, COLON):
        x = put(glyph, x, 0) + 1

    B = cut(logo, 19, 30, 63, 75, ink)       # Bill's B, rows 4..16
    i = cut(logo, 31, 35, 68, 73, ink)       # its i, dot at row 9
    a = cut(logo, 22, 28, 88, 92, ink)       # Harry's a, body 9..13
    r = cut(logo, 29, 33, 88, 92, ink)       # and r
    n = cut(logo, 71, 79, 69, 73, ink)       # Dunlevy's n, body 10..14
    x = 12
    x = put(B, x, 4) - 1
    x = put(r, x, 10)
    x = put(i, x, 9) - 1
    x = put(a, x, 10) - 1
    x = put(n, x, 10) + 2
    x = put(W_, x, 4) - 1
    x = put(h_, x, 6) - 1
    x = put(i, x, 9) - 1
    x = put(t_, x, 7) - 1
    x = put(m_, x, 10) - 1
    x = put(a, x, 10) - 1
    x = put(n, x, 10)
    return [v for row in g for v in row], x
