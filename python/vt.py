"""A VT100/ANSI terminal on a surfer textgrid.

Tulip's console is a Python object that draws where you tell it. Programs
written for a terminal instead emit a byte stream with escape sequences in
it — "go to row 3 column 1", "erase to end of line", "white on blue". This
module is the piece in between: feed write() that stream and it lands on
the glass.

The editor (pye) is the first consumer; an ssh session is the same problem
with the bytes arriving from a socket instead of a local library, which is
why this parses a stream rather than exposing goto/clear calls.

What it implements is what those two need, not the whole DEC repertoire:

  CUP/HVP    ESC[row;colH        cursor to a cell
  CUU/D/C/B  ESC[nA ESC[nB ...   relative moves
  EL         ESC[nK              erase in line (to end / to start / all)
  ED         ESC[nJ              erase in display
  SGR        ESC[n;n;nm          colour, bold, reverse, reset
  DECSTBM    ESC[top;botr        scroll region  (ESC[r resets)
  DECTCEM    ESC[?25h / ESC[?25l cursor visible
  IND/RI     ESC D / ESC M       scroll within the region
  plus \\r \\n \\b \\t, and private modes are swallowed so pye turning on
  mouse reporting (ESC[?9h) doesn't print as garbage.

Anything else is parsed and dropped rather than printed — an unknown
sequence should leave no litter on screen.

THE SHADOW BUFFER is not optional. surfer's textgrid can be written but
not read, and a scroll region has to move rows the terminal cannot see.
So this keeps its own copy of every cell, and the grid is a projection of
it. That also makes the scroll fast path work: grid_scroll moves the whole
grid in one operation, so a region scroll does that and then repaints just
the rows that were supposed to stay put — two rows for pye, rather than
repainting the fifty-row screen a cell at a time.
"""
import surfer

# xterm's first 8 colours and their bright variants, close enough to the
# palette pye and ncurses programs assume they have.
_BASE = ((0, 0, 0), (205, 49, 49), (13, 188, 121), (229, 229, 16),
         (36, 114, 200), (188, 63, 188), (17, 168, 205), (229, 229, 229))
_BRIGHT = ((102, 102, 102), (241, 76, 76), (35, 209, 139), (245, 245, 67),
           (59, 142, 234), (214, 112, 214), (41, 184, 219), (255, 255, 255))


def _rgb(idx, bright):
    r, g, b = (_BRIGHT if bright else _BASE)[idx & 7]
    return surfer.rgb(r, g, b)


def _rgb256(n):
    """xterm's 256-colour cube: 16 named, a 6x6x6 cube, then 24 greys.
    Programs reach for this constantly over ssh, and the editor's syntax
    palette needs colours the 8 ANSI slots simply don't have."""
    if n < 8:
        return _rgb(n, False)
    if n < 16:
        return _rgb(n - 8, True)
    if n < 232:
        n -= 16
        lv = (0, 95, 135, 175, 215, 255)
        return surfer.rgb(lv[(n // 36) % 6], lv[(n // 6) % 6], lv[n % 6])
    g = 8 + (n - 232) * 10
    return surfer.rgb(g, g, g)


# A modern TUI's vocabulary, mapped to what an older face can draw. Each
# entry is (wanted, preferred lookalikes in order, ASCII last resort) and
# applies ONLY when the terminal's face has not got the wanted glyph —
# the mono bake carries most of these now (fontbake's SURF_RANGE_TERM),
# so on mono16 this table is two entries deep, but a terminal on
# bigblue12 or an oldschool ROM face degrades to CP437 shapes instead of
# a row of '?'. Everything here is WIDTH ONE on the remote's arithmetic
# (default text presentation), which is also why U+23FA and U+2714 are
# substituted rather than left to the emoji fallback: the emoji is two
# cells and the program that sent it counted one.
_TUI_SUBST = (
    (0x256D, (0x250C,), "+"),    # rounded box corners -> square
    (0x256E, (0x2510,), "+"),
    (0x256F, (0x2518,), "+"),
    (0x2570, (0x2514,), "+"),
    (0x2501, (0x2500,), "-"),    # heavy box lines -> light
    (0x2503, (0x2502,), "|"),
    (0x250F, (0x250C,), "+"),
    (0x2513, (0x2510,), "+"),
    (0x2517, (0x2514,), "+"),
    (0x251B, (0x2518,), "+"),
    (0x23BF, (0x2514,), "+"),    # the tool-result corner
    (0x23FA, (0x2022,), "*"),    # the record dot -> bullet
    (0x25CF, (0x2022,), "*"),
    (0x2605, (0x2022,), "*"),
    (0x25B6, (0x25BA,), ">"),    # play triangles -> CP437 pointers
    (0x25B8, (0x25BA,), ">"),
    (0x25C0, (0x25C4,), "<"),
    (0x25AA, (0x25A0,), "*"),
    (0x2713, (0x221A,), "v"),    # check -> root sign, the CP437 tick
    (0x2714, (0x221A,), "v"),
    (0x2717, (), "x"),
    (0x2718, (), "x"),
    (0x2722, (), "*"),           # the spinner asterisks
    (0x2733, (), "*"),
    (0x2736, (), "*"),
    (0x273B, (), "*"),
    (0x273D, (), "*"),
    (0x2039, (), "<"),
    (0x203A, (), ">"),
    (0x276E, (0xAB,), "<"),
    (0x276F, (0xBB,), ">"),
    (0x2013, (), "-"),           # prose: dashes, curly quotes, ellipsis
    (0x2014, (), "-"),
    (0x2018, (), "'"),
    (0x2019, (), "'"),
    (0x201C, (), '"'),
    (0x201D, (), '"'),
    (0x2026, (), "."),
    (0x23F5, (0x25BA,), ">"),    # the medium right triangle, on status rows
    # THE QUADRANT BLOCKS, which is what a logo is drawn out of. CP437
    # carries the halves (U+2580/2584/258C/2590) and the shades, and it
    # has no quadrants at all — so a face baked to CP437 draws Claude
    # Code's own banner as a row of '?', which is exactly how it was
    # reported. Each falls back to the half-block covering the same edge,
    # or to a full block where three quadrants are lit: the logo comes
    # out blocky rather than right, which is the most a face without the
    # glyphs can do. A face that HAS them (surfer's mono, once the bake
    # carries U+2596..259F) skips this table entirely and draws the real
    # shape.
    (0x2596, (0x2584,), "#"),    # lower left
    (0x2597, (0x2584,), "#"),    # lower right
    (0x2598, (0x2580,), "#"),    # upper left
    (0x2599, (0x2588,), "#"),    # all but upper right
    (0x259A, (0x2592,), "#"),    # the two diagonals -> medium shade
    (0x259B, (0x2588,), "#"),    # all but lower right
    (0x259C, (0x2588,), "#"),    # all but lower left
    (0x259D, (0x2580,), "#"),    # upper right
    (0x259E, (0x2592,), "#"),
    (0x259F, (0x2588,), "#"),    # all but upper left
    # A NO-BREAK SPACE IS A SPACE, and a face that has not got one draws
    # '?' in the middle of a sentence. It is width one either way, so the
    # substitution costs no column arithmetic.
    (0x00A0, (), " "),
    (0x00D7, (), "x"),
    (0x21B3, (), ">"),           # the connectors a tool result hangs off
    (0x21B5, (), "<"),
    (0x23CE, (), "<"),
    (0x2937, (), ">"),
    (0x2BA1, (), ">"),
    (0x2B07, (0x2193,), "v"),
    (0x26A0, (), "!"),           # the warning triangle, one cell wide
)

# ...AND THE RULE UNDER THE TABLE, because the table is a hand-kept list
# and a hand-kept list always lags. The entries above exist for the cases
# where a SPECIFIC lookalike beats the generic one — a rounded corner
# wants a square corner, a check wants the root sign — but the first
# version of this file listed five of the spinner asterisks and Claude
# Code cycles through eleven, so the other six came out as '?' and the
# report was "still some ? marks". Measured against the shipped mono
# bake: the table alone left 25 of a current TUI's characters undrawable.
#
# So anything the face has not got and the table does not name falls
# through to its BLOCK's default. What that buys is that a program
# nobody has run yet, drawing a glyph nobody has listed, degrades to
# something readable instead of to a mark indistinguishable from the
# question marks in its own prose.
#
# `""` means DROP IT — a zero-width character occupies no column on the
# remote's wcwidth either, so substituting a space would shift the rest
# of the line right by one and undo the whole point of the exercise.
_RANGE_SUBST = (
    (0x2000, 0x200A, " "),       # every width of space
    (0x200B, 0x200F, ""),        # ...and the zero-width ones: DROP
    (0x2010, 0x2015, "-"),       # dashes
    (0x2016, 0x2017, "|"),
    (0x2018, 0x201B, "'"),
    (0x201C, 0x201F, '"'),
    # THE DAGGER GAP. U+2020/2021 sat between the closing quotes and the
    # hyphenation point and matched nothing, so a footnote mark was a
    # '?' — found by vt.unknown() on a real session, which is the whole
    # reason that function exists.
    (0x2020, 0x2021, "+"),
    (0x2022, 0x2026, "."),       # bullets, leaders, the ellipsis
    (0x2027, 0x2027, "."),
    (0x2032, 0x2037, "'"),       # primes
    (0x202A, 0x202E, ""),        # bidi marks: zero width
    (0x202F, 0x202F, " "),       # NARROW NO-BREAK SPACE, which is what a
                                 # TUI puts before a parenthetical and is
                                 # a SPACE, not a joiner — it sat in the
                                 # gap between two ranges and came out as
                                 # the '?' in `Beboppin'? (3s`
    (0x2030, 0x205E, "-"),
    (0x205F, 0x205F, " "),       # medium mathematical space: also a space
    (0x2060, 0x2064, ""),        # word joiner and friends: zero width
    (0x2190, 0x21FF, ">"),       # arrows the CP437 four do not cover
    (0x2200, 0x22FF, "-"),       # maths: minus, times, the operators
    (0x2300, 0x23FF, "*"),       # misc technical
    (0x2500, 0x257F, "+"),       # box drawing
    (0x2580, 0x259F, "#"),       # block elements
    (0x25A0, 0x25FF, "*"),       # geometric shapes
    (0x2600, 0x26FF, "*"),       # misc symbols
    (0x2700, 0x27BF, "*"),       # dingbats — the spinner family lives here
    (0x27C0, 0x27FF, ">"),
    # BRAILLE, which is a spinner and not a writing system here: half the
    # CLI world animates with ⠋⠙⠹⠸, and Claude Code puts one in its
    # window TITLE. It fell in the gap between the dingbats and the
    # supplemental arrows and would have been a '?' the first time any
    # program drew one on the screen rather than into the title bar.
    (0x2800, 0x28FF, "*"),
    (0x2900, 0x29FF, ">"),       # supplemental arrows + misc maths
    (0x2A00, 0x2AFF, "-"),
    (0x2B00, 0x2BFF, "*"),
    (0x3000, 0x3000, " "),       # the ideographic space
    (0xFE00, 0xFE0F, ""),        # variation selectors: zero width
    (0xFEFF, 0xFEFF, ""),
)


def _range_subst(cp):
    """The block default for a codepoint no table entry names, or None
    to leave it alone and let surfer draw its '?'."""
    for lo, hi, rep in _RANGE_SUBST:
        if lo <= cp <= hi:
            return rep
    return None


# EVERY CODEPOINT THAT REACHED THE GLASS AS '?', so the next report of
# one is a question somebody can ANSWER instead of guess at.
#
# This exists because the guessing is genuinely hard from the outside: a
# '?' on screen is indistinguishable from a question mark in the
# program's own prose, so a screenshot cannot tell you which character
# failed, and reproducing it needs the remote's exact bytes AND the
# reader's exact font. Two rounds of "still ? marks" went by with the
# character never identified. `vt.unknown()` at the prompt names it.
_unknown = {}


def unknown():
    """Every codepoint this session could not draw: `['0x2591', ...]`.

    Run it after seeing a '?' on screen and it names the character. One
    entry per codepoint, not per sighting -- the substitution is memoised
    on first contact, so a count here would always read 1 and would be a
    lie dressed as data.

    Machine-wide and per SESSION rather than per Terminal, because the
    terminal that drew the '?' has usually been destroyed by the time
    anybody thinks to ask.

    Sorted by CODEPOINT and formatted after, not by the hex string --
    '0x1f00' sorts before '0x416' as text, which puts a list meant to be
    read in codepoint order in the wrong one."""
    return [hex(cp) for cp in sorted(_unknown)]


def wide_set(face):
    """Every character the EMOJI FALLBACK will answer for in this face.

    Those draw as square pictures owning TWO cells (set_row's rule), so
    any caller keeping its own columns — `set_cells` deliberately does
    not advance for them — has to count two and blank the cell the
    picture covers. Wide iff the FACE itself has not got the codepoint,
    because the face wins over the fallback in surfer's lookup; taking
    the whole emoji set as wide is right for a face that carries none of
    it and wrong in general.

    Shared rather than copied: the terminal, the console and files.py
    are three callers of one rule, and this repo has already paid for
    two independent copies of it."""
    try:
        carried = set(face.codepoints())
    except (AttributeError, TypeError, ValueError):
        return {}
    try:
        names = surfer.emoji()
    except (AttributeError, TypeError):
        return {}
    wide = {}
    for name in names:
        c = surfer.emoji(name)
        if c and len(c) == 1 and ord(c) not in carried:
            wide[c] = True
    return wide


def _termglyphs(face):
    """What THIS face needs help with: (subst, wide, threshold).

    `subst` maps a character the face has not got to a lookalike it has.
    `wide` is every character the emoji FALLBACK will answer for — those
    draw as square pictures owning TWO cells (set_row's rule), so the
    terminal must advance two columns and blank the covered cell. Wide
    iff the face itself does not carry it, because the face wins over
    the fallback in surfer's lookup — files.py takes the whole emoji set
    as wide, which is right for its face and wrong in general.
    `threshold` is the lowest character either set contains, the gate
    that keeps all of this off the editor's hot path: a run whose max()
    is below it cannot contain anything special."""
    try:
        carried = set(face.codepoints())
    except (AttributeError, TypeError, ValueError):
        return {}, {}, None
    subst = {}
    for want, alts, last in _TUI_SUBST:
        if want in carried:
            continue
        rep = last
        for a in alts:
            if a in carried:
                rep = chr(a)
                break
        subst[chr(want)] = rep
    wide = wide_set(face)
    for ch in tuple(wide):
        if ch in subst:           # a lookalike beats the two-cell picture:
            del wide[ch]          # the remote counted this one column
    # THE THRESHOLD IS U+00A0 AND NOT THE LOWEST TABLE ENTRY, which is
    # the bug that let `×` and the thin spaces through. It used to be the
    # minimum over what the table happened to name, so a face carrying
    # every listed character got a HIGH threshold — and anything below
    # it never reached the special path at all, however undrawable it
    # was. Nothing under U+00A0 can ever need help (ASCII is carried by
    # every face here by construction, and the C1 range does not print),
    # and everything above it is now decided per character by the range
    # rule, so this is both the correct gate and a fixed one. The
    # editor's ASCII hot path still pays exactly one comparison per run.
    # A CHARACTER rather than an int, because the gate is `max(s) >= hi`
    # and max() over a string gives a string.
    return subst, wide, "\xa0"


class Terminal:
    """A terminal screen. Owns its own textgrid node, on top of whatever
    is already on screen; close() takes it away again."""

    def __init__(self, w=1024, h=600, font=None, parent=None):
        # the house mono face by default (ui.py), so the editor changes
        # with the rest of the system rather than pinning its own
        if font is None:
            import ui
            font = ui.FONT_MONO
        cell = surfer.font(font)
        # kept, not recomputed: a caller placing a caret from a touch has
        # to go from pixels back to a cell, and grid.w // cols is only
        # the same number when the grid divides exactly
        self.cell_w, self.cell_h = cell.cell_w, cell.cell_h
        self.cols = max(1, w // cell.cell_w)
        self.rows = max(1, h // cell.cell_h)
        self.fg_default = surfer.rgb(229, 229, 229)
        self.bg_default = surfer.rgb(0, 0, 0)
        self.grid = surfer.textgrid(self.cols, self.rows,
                                    self.fg_default, self.bg_default, font)
        (parent or surfer.screen()).add(self.grid)
        # the shadow: what each cell holds, since the grid can't be read
        self.ch = [[" "] * self.cols for _ in range(self.rows)]
        self.cfg = [[self.fg_default] * self.cols for _ in range(self.rows)]
        self.cbg = [[self.bg_default] * self.cols for _ in range(self.rows)]
        self.row = 0
        self.col = 0
        self.fg = self.fg_default
        self.bg = self.bg_default
        self.bold = False
        self.reverse = False
        self.top = 0                      # scroll region, inclusive rows
        self.bot = self.rows - 1
        self.cursor_on = True
        self._esc = ""                    # partial escape sequence
        self._args = {}                   # CSI body -> parsed params
        self._cursor_at = None            # where draw_cursor last painted
        self._saved = None                # DECSC / DECRC, and ANSI CSI s/u
        self._alt = None                  # the screen ?1049 switched away from
        # WHAT THE TERMINAL SAYS BACK. A few sequences are QUESTIONS —
        # `CSI c` asks what kind of terminal this is, `CSI 6n` asks where
        # the cursor is — and a program that asks one may wait for the
        # answer before drawing anything. There is nothing here to write
        # to, since a Terminal owns a grid and not a socket, so the owner
        # supplies the way back: ssh.py points it at the channel, the
        # editor leaves it None and the questions are dropped as before.
        self.reply = None
        # what this face cannot draw and what the emoji fallback makes
        # WIDE — see _termglyphs. _hi gates the whole feature per run.
        self._subst, self._wide, self._hi = _termglyphs(cell)
        try:                              # what the face actually has,
            self._carried = set(cell.codepoints())   # for _degrade
        except (AttributeError, TypeError, ValueError):
            self._carried = set()
            self._hi = None               # no coverage to reason from
        self.clear()

    # ------------------------------------------------------------ screen
    def close(self):
        self.grid.destroy()

    def _set(self, r, c, ch, fg, bg):
        if self.ch[r][c] == ch and self.cfg[r][c] == fg and self.cbg[r][c] == bg:
            return                        # already right: no damage
        self.ch[r][c] = ch
        self.cfg[r][c] = fg
        self.cbg[r][c] = bg
        self.grid.set_cell(c, r, ch, fg, bg)

    def _repaint_row(self, r):
        """Push a shadow row back onto the grid, cell by cell (the only
        way to carry per-cell colour)."""
        ch, cfg, cbg = self.ch[r], self.cfg[r], self.cbg[r]
        for c in range(self.cols):
            self.grid.set_cell(c, r, ch[c], cfg[c], cbg[c])

    def _blank_row(self, r):
        for c in range(self.cols):
            self.ch[r][c] = " "
            self.cfg[r][c] = self.fg_default
            self.cbg[r][c] = self.bg_default

    def clear(self):
        for r in range(self.rows):
            self._blank_row(r)
            self.grid.set_row(r, " " * self.cols)

    def _erase(self, r, c0, c1):
        """Blank a span, hoisted the way _put_run is.

        Worth its own loop because erase-to-end-of-line is the BIGGER
        half of drawing a line of code: pye writes the text and then
        clears the rest of the row, and a 40-character line in a
        102-column window leaves 62 cells to erase. Most are already
        blank, so the compare carries them — but it was three list
        lookups and a method call each to find that out."""
        c1 = min(c1, self.cols)
        k = c1 - c0
        if k > 0:
            self._span(r, c0, " " * k, k, self.fg_default, self.bg_default)

    def _put(self, ch):
        if self.col >= self.cols:         # wrap like a terminal does
            self.col = 0
            self._index()
        fg, bg = (self.bg, self.fg) if self.reverse else (self.fg, self.bg)
        self._set(self.row, self.col, ch, fg, bg)
        self.col += 1

    def _put_run(self, s):
        """A RUN of printable characters, in one pass.

        The hot path for anything that draws text, and the editor is the
        program that made it matter: repainting a page is 22 rows of ~100
        characters, and going through write()'s branch chain and then
        _put and then _set for each one cost more than everything else in
        the editor put together. Same result, with everything constant
        hoisted out of the loop — the row's three shadow lists, the
        colours, the bound set_cell — and one comparison instead of a
        call per character.

        The gate up front is what keeps the special path off the hot
        one: max() is a single C pass, and a run whose highest character
        sits below the threshold — all of a page of code — cannot
        contain a substitution or a wide glyph, so the cost of both to
        the editor is one comparison per run."""
        hi = self._hi
        if hi is not None and s and max(s) >= hi:
            self._put_special(s)
        else:
            self._put_plain(s)

    def _put_special(self, s):
        """A run that tripped the gate: substitute what the face cannot
        draw, and give a two-cell emoji its second cell. Everything
        between the special characters still goes through _put_run's
        own loop in the biggest pieces there are — a box-drawing line
        lands here whole (the box set sits above the threshold) and
        comes out as one plain run, so tripping the gate costs the scan
        and nothing more."""
        wide = self._wide
        sub = self._subst
        out = []
        for ch in s:
            if ch in wide:
                if out:
                    self._put_plain("".join(out))
                    out = []
                self._put_wide(ch)
                continue
            rep = sub.get(ch)
            if rep is None:
                rep = self._degrade(ch)
            if rep:                       # "" is a zero-width character,
                out.append(rep)           # which costs no cell at all
        if out:
            self._put_plain("".join(out))

    def _degrade(self, ch):
        """What to draw for a character the table has not already
        answered for, MEMOISED into the same table.

        The answer is `ch` itself whenever the face carries it, which is
        the common case and the reason this is worth caching: after the
        first sighting a run of box-drawing costs one dict hit per
        character, exactly as it did when the table was the whole
        story."""
        cp = ord(ch)
        if cp in self._carried:
            rep = ch
        else:
            rep = _range_subst(cp)
            beaten = rep is None or (rep and ord(rep) not in self._carried)
            if beaten:
                rep = ch              # nothing sensible, or the stand-in
                _unknown[cp] = True   # is missing too: this draws as '?'
        self._subst[ch] = rep
        return rep

    def _put_plain(self, s):
        """The margin-splitting loop both paths land in, one cell per
        character. The wrap is handled by splitting the run at the right
        margin rather than testing every character for it; a terminal
        program clips to the width, so the second lap is rare."""
        while s:
            if self.col >= self.cols:
                self.col = 0
                self._index()
            n = self.cols - self.col
            if len(s) > n:
                head, s = s[:n], s[n:]
            else:
                head, s = s, ""
            fg, bg = (self.bg, self.fg) if self.reverse else (self.fg, self.bg)
            r, c = self.row, self.col
            k = len(head)
            self._span(r, c, head, k, fg, bg)
            self.col = c + k

    def _put_wide(self, ch):
        """One character the emoji fallback will draw across TWO cells.

        The advance is counted here because the grid does not do it —
        set_cell is set_cells' sibling and keeps the caller's columns —
        and the covered cell is blanked for set_row's reason: the paint
        loop never draws a cell owned by the wide glyph to its left, so
        anything left in it appears from nowhere the moment the glyph
        becomes something narrow. Advancing two also keeps this end's
        columns in step with the REMOTE's, whose wcwidth counted two for
        the same character — the whole point of the exercise."""
        if self.cols < 2:                 # a one-column grid has no room
            self._put_plain("?")
            return
        if self.col >= self.cols - 1:     # needs two cells: wrap early
            self.col = 0
            self._index()
        fg, bg = (self.bg, self.fg) if self.reverse else (self.fg, self.bg)
        self._set(self.row, self.col, ch, fg, bg)
        self._set(self.row, self.col + 1, " ", fg, bg)
        self.col += 2

    def _span(self, r, c, s, k, fg, bg):
        """`k` cells of `s` at (c, r), all in one colour.

        CELL BY CELL, deliberately, and this is the measured answer
        rather than the obvious one. surfer grew `grid.set_cells()` to
        write a run in a single call, and in isolation it is 4.2x faster
        — 2244 cells went 19 ms to 4.5 on the P4X. Using it here made the
        editor SLOWER at every run length tried:

            BATCH_MIN   page(syntax)  page(plain)  one line
            off (this)      97.1 ms      38.7 ms     9.0
            24             108.0         54.7        8.6
            12             115.5         61.2        8.7
            1              122.3         60.9        8.7

        The binding calls were never the bottleneck. THE SHADOW IS: a
        batched write still has to record what it wrote, and doing that
        by slice costs three list allocations per span (`list(s)`,
        `[fg]*k`, `[bg]*k`), whose churn outweighs everything the C loop
        saves. The per-cell path also gets to skip a cell that already
        holds what it is being given, which a batched write cannot.

        Making this faster means not keeping a per-cell Python shadow at
        all — rows as strings with run-length colour — which is a rewrite
        of this module, not a tweak. `set_cells` stays in surfer; it is a
        good primitive for a caller with no shadow to maintain."""
        rch, rfg, rbg = self.ch[r], self.cfg[r], self.cbg[r]
        set_cell = self.grid.set_cell
        for ch in s:
            if rch[c] != ch or rfg[c] != fg or rbg[c] != bg:
                rch[c] = ch
                rfg[c] = fg
                rbg[c] = bg
                set_cell(c, r, ch, fg, bg)
            c += 1

    def _index(self):
        """Line feed: down one, scrolling the region when at its bottom."""
        if self.row == self.bot:
            self._scroll(1)
        elif self.row < self.rows - 1:
            self.row += 1

    def _reverse_index(self):
        if self.row == self.top:
            self._scroll(-1)
        elif self.row > 0:
            self.row -= 1

    def _scroll(self, n):
        """Move the scroll region by n rows (+ up, - down)."""
        # shadow first: it is the truth the repaint below reads from
        if n > 0:
            for r in range(self.top, self.bot):
                self.ch[r], self.cfg[r], self.cbg[r] = \
                    self.ch[r + 1], self.cfg[r + 1], self.cbg[r + 1]
            self.ch[self.bot] = [" "] * self.cols
            self.cfg[self.bot] = [self.fg_default] * self.cols
            self.cbg[self.bot] = [self.bg_default] * self.cols
        else:
            for r in range(self.bot, self.top, -1):
                self.ch[r], self.cfg[r], self.cbg[r] = \
                    self.ch[r - 1], self.cfg[r - 1], self.cbg[r - 1]
            self.ch[self.top] = [" "] * self.cols
            self.cfg[self.top] = [self.fg_default] * self.cols
            self.cbg[self.top] = [self.bg_default] * self.cols
        # grid_scroll moves the WHOLE grid in one op — much cheaper than
        # repainting the region, so use it and then put back the rows
        # outside the region, which were not supposed to move.
        self.grid.grid_scroll(n)
        for r in range(self.rows):
            if r < self.top or r > self.bot:
                self._repaint_row(r)
        self._repaint_row(self.bot if n > 0 else self.top)

    # -------------------------------------------------- editing in place
    # ICH/DCH/ECH and IL/DL are how a full-screen program changes ONE row
    # or opens ONE gap rather than repainting the screen — a transcript
    # that grows a line, a list that loses one. Without them the sequence
    # is dropped and the text that follows lands on top of what was there,
    # so the damage is not a missing effect but a corrupted screen.
    #
    # All of them work the SHADOW first and repaint from it, which is the
    # module's rule everywhere: the grid cannot be read, so the shadow is
    # the only thing that knows what a shifted cell used to hold.
    def _erase_chars(self, n):
        """ECH: blank n cells from the cursor, WITHOUT moving it."""
        self._erase(self.row, self.col, min(self.cols, self.col + n))

    def _shift_row(self, n, insert):
        """ICH/DCH: open or close a gap of n cells at the cursor.

        The tail moves and the row keeps its width — cells pushed past
        the right margin are lost, and the far end is filled with blanks
        in the CURRENT colours, which is what a program filling a line
        expects to inherit."""
        r, c = self.row, self.col
        if c >= self.cols:
            return
        n = min(max(1, n), self.cols - c)
        fg, bg = (self.bg, self.fg) if self.reverse else (self.fg, self.bg)
        for rows, blank in ((self.ch, " "), (self.cfg, fg), (self.cbg, bg)):
            row = rows[r]
            if insert:
                row[c:] = ([blank] * n + row[c:])[:self.cols - c]
            else:
                row[c:] = row[c + n:] + [blank] * n
        self._repaint_row(r)

    def _shift_lines(self, n, insert):
        """IL/DL: open or close a gap of n rows at the cursor row.

        Confined to the scroll region, and a no-op outside it — that is
        the DEC rule, and it is what stops a program's status line being
        pushed off the bottom by a transcript scrolling above it."""
        r = self.row
        if r < self.top or r > self.bot:
            return
        n = min(max(1, n), self.bot - r + 1)
        for rows, blank in ((self.ch, " "),
                            (self.cfg, self.fg_default),
                            (self.cbg, self.bg_default)):
            seg = rows[r:self.bot + 1]
            new = [[blank] * self.cols for _ in range(n)]
            rows[r:self.bot + 1] = (new + seg[:-n]) if insert else (seg[n:] + new)
        for rr in range(r, self.bot + 1):
            self._repaint_row(rr)

    # ------------------------------------------------------------ cursor
    def _save_cursor(self):
        """DECSC / CSI s. The colours ride with it, which is the point —
        a program saves its place mid-render and expects to carry on in
        the same ink."""
        self._saved = (self.row, self.col, self.fg, self.bg,
                       self.bold, self.reverse)

    def _restore_cursor(self):
        if self._saved is None:
            self.row = self.col = 0
            return
        (self.row, self.col, self.fg, self.bg,
         self.bold, self.reverse) = self._saved
        self.row = min(self.row, self.rows - 1)
        self.col = min(self.col, self.cols - 1)

    def _alt_screen(self, on):
        """?1049: a full-screen program's own screen, and the shell's back
        afterwards.

        WITHOUT THIS A TUI NEVER GOES AWAY. The program paints over
        whatever was on the glass and, on exit, the terminal is left
        holding its last frame — the shell prompt that was underneath is
        gone for good. Keeping one saved copy is the whole implementation;
        a second `h` while already switched is ignored rather than saving
        the alternate over the original, or quitting would restore the
        program instead of the shell."""
        if on:
            if self._alt is not None:
                return
            self._alt = ([r[:] for r in self.ch],
                         [r[:] for r in self.cfg],
                         [r[:] for r in self.cbg],
                         self.row, self.col)
            self.clear()
            self.row = self.col = 0
        else:
            if self._alt is None:
                return
            ch, cfg, cbg, row, col = self._alt
            self._alt = None
            self.ch, self.cfg, self.cbg = ch, cfg, cbg
            self.row = min(row, self.rows - 1)
            self.col = min(col, self.cols - 1)
            for r in range(self.rows):
                self._repaint_row(r)

    def _answer(self, s):
        """Send a reply to a query, if the owner gave us somewhere to
        send it. Never an error when it did not: the editor has no
        socket, and a dropped answer is what the old code did to every
        query anyway."""
        if self.reply is not None:
            try:
                self.reply(s)
            except Exception as e:         # a dead channel must not take
                print("vt: reply failed:", e)   # the terminal down with it

    # ------------------------------------------------------------ stream
    def write(self, s):
        """Feed the terminal a chunk of the byte stream.

        Still a stream parser — a sequence may be split across two calls,
        and an ssh session will do exactly that — but it no longer walks
        one character at a time when it does not have to. Two fast paths
        carry almost all of the traffic: a run of printable characters
        goes to _put_run whole, and a CSI sequence wholly inside this
        chunk is found by scanning for its terminator rather than
        appending a character at a time and asking _complete() after each
        one. The per-character accumulator is still there underneath, for
        the sequence that really is split."""
        self._undraw_cursor()
        i, n = 0, len(s)
        while i < n:
            if self._esc:
                self._esc += s[i]
                i += 1
                if self._complete(self._esc):
                    self._run(self._esc)
                    self._esc = ""
                elif len(self._esc) > self._esc_max():
                    self._esc = ""             # runaway: give up, drop it
                continue
            ch = s[i]
            if ch >= " ":
                j = i + 1
                while j < n and s[j] >= " ":
                    j += 1
                self._put_run(s[i:j])
                i = j
                continue
            if ch == "\x1b":
                # CSI wholly inside this chunk: run it in one go. Anything
                # else (a two-character escape, an OSC, a split sequence)
                # falls through to the accumulator above.
                if i + 1 < n and s[i + 1] == "[":
                    j = i + 2
                    while j < n and not ("@" <= s[j] <= "~"):
                        j += 1
                    if j < n:
                        self._run(s[i:j + 1])
                        i = j + 1
                        continue
                self._esc = ch
            elif ch == "\r":
                self.col = 0
            elif ch == "\n":
                self.col = 0
                self._index()
            elif ch == "\b":
                if self.col > 0:
                    self.col -= 1
            elif ch == "\t":
                self.col = min(self.cols - 1, (self.col + 8) & ~7)
            i += 1

    def _esc_max(self):
        """How long this escape may get before it is called runaway.

        A CSI is a handful of digits and semicolons, so 32 is generous.
        AN OSC IS NOT: `ESC ] 0 ; <title> BEL` carries a PATH, and this
        machine's own working directory is 96 characters. The single
        32-char cap dropped the sequence partway and then printed the
        rest of the title — the path, the BEL — as ordinary text, so
        setting the window title littered the screen. They are different
        shapes and want different limits."""
        return 512 if self._esc[1:2] in ("]", "P", "_", "^") else 32

    @staticmethod
    def _complete(seq):
        """Is this escape sequence finished? CSI runs until a letter."""
        if len(seq) < 2:
            return False
        if seq[1] == "[":
            return len(seq) > 2 and ("@" <= seq[-1] <= "~")
        if seq[1] in "]P_^":               # OSC/DCS/APC/PM: BEL or ESC\
            return seq.endswith("\x07") or seq.endswith("\x1b\\")
        return True                        # two-character escape

    def _run(self, seq):
        if seq[1] != "[":
            if seq[1] == "M":
                self._reverse_index()
            elif seq[1] == "D":
                self._index()
            elif seq[1] == "E":
                self.col = 0
                self._index()
            elif seq[1] == "7":            # DECSC, and Claude Code opens
                self._save_cursor()        # its session with one
            elif seq[1] == "8":            # DECRC
                self._restore_cursor()
            return                         # other two-char escapes: ignore
        body, final = seq[2:-1], seq[-1]
        if body.startswith("?"):           # DEC private modes
            mode = body[1:]
            if mode == "25":
                self.cursor_on = final == "h"
            elif mode in ("1049", "47", "1047"):
                self._alt_screen(final == "h")
            return                         # ?1000 mouse reporting etc: ignore
        # Parsed parameters, CACHED by body. A syntax-coloured repaint
        # emits the same dozen SGR sequences hundreds of times a page —
        # Monokai has eight colours and pye re-states one per token — and
        # the split-and-listcomp was being paid for every one of them.
        # The list is never mutated below, so handing out the same one is
        # safe; the cache is bounded because what a terminal program emits
        # is drawn from a small fixed set, and it is cleared if that ever
        # stops being true.
        args = self._args.get(body)
        if args is None:
            args = [int(p) if p.isdigit() else 0 for p in body.split(";")]
            if len(self._args) > 256:
                self._args.clear()
            self._args[body] = args
        n = args[0] if args else 0

        if final in "Hf":
            self.row = min(self.rows - 1, max(0, (args[0] if args else 1) - 1))
            self.col = min(self.cols - 1,
                           max(0, (args[1] if len(args) > 1 else 1) - 1))
        elif final == "A":
            self.row = max(0, self.row - max(1, n))
        elif final == "B":
            self.row = min(self.rows - 1, self.row + max(1, n))
        elif final == "C":
            self.col = min(self.cols - 1, self.col + max(1, n))
        elif final == "D":
            self.col = max(0, self.col - max(1, n))
        # CHA/HPA — GO TO AN ABSOLUTE COLUMN, and this is the one whose
        # absence was visible in every screenshot. A modern TUI renderer
        # does not write the spaces between words; it writes a word and
        # then JUMPS to where the next one starts, so a captured second
        # of Claude Code carries 73 of these against one CUF. Dropping
        # them silently is not a lost effect — every gap closes up and
        # the line comes out as `Tackleyourtoughestwork`, which is
        # exactly how it was reported.
        elif final in "G`":
            self.col = min(self.cols - 1, max(0, max(1, n) - 1))
        elif final == "d":                 # VPA: absolute row
            self.row = min(self.rows - 1, max(0, max(1, n) - 1))
        elif final == "E":                 # CNL: n rows down, column 0
            self.col = 0
            self.row = min(self.rows - 1, self.row + max(1, n))
        elif final == "F":                 # CPL: n rows up, column 0
            self.col = 0
            self.row = max(0, self.row - max(1, n))
        elif final == "X":                 # ECH
            self._erase_chars(max(1, n))
        elif final == "@":                 # ICH
            self._shift_row(max(1, n), True)
        elif final == "P":                 # DCH
            self._shift_row(max(1, n), False)
        elif final == "L":                 # IL
            self._shift_lines(max(1, n), True)
        elif final == "M":                 # DL
            self._shift_lines(max(1, n), False)
        elif final in "ST":                # SU / SD
            for _ in range(min(max(1, n), self.rows)):
                self._scroll(1 if final == "S" else -1)
        elif final == "s":                 # ANSI.SYS save/restore, the
            self._save_cursor()            # other spelling of ESC 7/8
        elif final == "u":
            self._restore_cursor()
        elif final == "c":                 # DA: "what are you?"
            self._answer("\x1b[?1;2c")     # a VT100 with AVO, which is
        elif final == "n":                 # what this actually is
            if n == 6:                     # DSR: where is the cursor?
                self._answer("\x1b[%d;%dR" % (self.row + 1, self.col + 1))
            elif n == 5:
                self._answer("\x1b[0n")
        elif final == "K":
            if n == 0:
                self._erase(self.row, self.col, self.cols)
            elif n == 1:
                self._erase(self.row, 0, self.col + 1)
            else:
                self._erase(self.row, 0, self.cols)
        elif final == "J":
            if n == 0:
                self._erase(self.row, self.col, self.cols)
                for r in range(self.row + 1, self.rows):
                    self._erase(r, 0, self.cols)
            elif n == 1:
                for r in range(0, self.row):
                    self._erase(r, 0, self.cols)
                self._erase(self.row, 0, self.col + 1)
            else:
                self.clear()
                self.row = self.col = 0
        elif final == "r":
            self.top = max(0, (args[0] if args else 1) - 1)
            self.bot = min(self.rows - 1,
                           (args[1] - 1) if len(args) > 1 and args[1]
                           else self.rows - 1)
            if self.bot <= self.top:
                self.top, self.bot = 0, self.rows - 1
            self.row = self.col = 0
        elif final == "m":
            self._sgr(args or [0])

    def _sgr(self, args):
        i = 0
        while i < len(args):
            a = args[i]
            # extended colour: 38/48 ;5;n (256) or ;2;r;g;b (24-bit)
            if a in (38, 48) and i + 1 < len(args):
                fg = a == 38
                if args[i + 1] == 5 and i + 2 < len(args):
                    c = _rgb256(args[i + 2])
                    i += 3
                elif args[i + 1] == 2 and i + 4 < len(args):
                    c = surfer.rgb(args[i + 2], args[i + 3], args[i + 4])
                    i += 5
                else:
                    i += 2
                    continue
                if fg:
                    self.fg = c
                else:
                    self.bg = c
                continue
            i += 1
            if a == 0:
                self.fg, self.bg = self.fg_default, self.bg_default
                self.bold = self.reverse = False
            elif a == 1:
                self.bold = True
            elif a == 7:
                self.reverse = True
            elif a == 22:
                self.bold = False
            elif a == 27:
                self.reverse = False
            elif 30 <= a <= 37:
                self.fg = _rgb(a - 30, self.bold)
            elif a == 39:
                self.fg = self.fg_default
            elif 40 <= a <= 47:
                self.bg = _rgb(a - 40, False)
            elif a == 49:
                self.bg = self.bg_default
            elif 90 <= a <= 97:
                self.fg = _rgb(a - 90, True)
            elif 100 <= a <= 107:
                self.bg = _rgb(a - 100, True)

    # ------------------------------------------------------------ cursor
    # The grid has no cursor of its own, so it is painted as an inverted
    # cell and lifted again before the next write — otherwise it would be
    # baked into the shadow and smear across the screen.
    def _undraw_cursor(self):
        if self._cursor_at is not None:
            r, c = self._cursor_at
            self.grid.set_cell(c, r, self.ch[r][c], self.cfg[r][c],
                               self.cbg[r][c])
            self._cursor_at = None

    def draw_cursor(self):
        """Call once per frame, after the program has written."""
        self._undraw_cursor()
        if not self.cursor_on:
            return
        r, c = self.row, min(self.col, self.cols - 1)
        self.grid.set_cell(c, r, self.ch[r][c], self.cbg[r][c], self.cfg[r][c])
        self._cursor_at = (r, c)


class Utf8:
    """A UTF-8 decoder that SURVIVES A PACKET BOUNDARY.

    `data.decode("utf-8", "replace")` per read is correct exactly while
    every read ends on a character boundary, and a socket promises no
    such thing. A box-drawing character is three bytes and a screenful
    of a TUI is thousands of them, so an ssh read splitting one is not a
    corner case — it is a matter of time. When it happens `replace`
    turns the two halves into two U+FFFD, which is a wrong glyph AND a
    wrong column count, and every column after it on that line is out by
    one until the next absolute move.

    So the tail of an incomplete sequence is HELD BACK and prepended to
    the next chunk. One of these per stream — stdout and stderr are
    separate streams and must not share a tail.

    Truncation is decided from the LEAD byte's own length field rather
    than by trying to decode and catching, because MicroPython's decoder
    raises without saying how much it consumed, which leaves a caller
    with no way to know where to cut."""

    def __init__(self):
        self.tail = b""

    def feed(self, data):
        buf = self.tail + data if self.tail else data
        n = len(buf)
        cut = n
        # Walk back over at most three continuation bytes looking for the
        # lead byte of a sequence that has not all arrived yet. Nothing
        # further back can be incomplete: the longest sequence is four.
        i = n - 1
        while i >= 0 and i > n - 5:
            b = buf[i]
            if b < 0x80:                  # ASCII: whatever precedes is whole
                break
            if b >= 0xC0:                 # a lead byte, so this is its run
                need = 2 if b < 0xE0 else (3 if b < 0xF0 else 4)
                if n - i < need:
                    cut = i
                break
            i -= 1                        # 0x80..0xBF: a continuation byte
        self.tail = buf[cut:]
        if not cut:
            return ""
        return bytes(buf[:cut]).decode("utf-8", "replace")


# ---------------------------------------------------------------- keys
# surfer key events -> what a terminal program expects to read. These are
# the sequences pye's KEYMAP matches, and the ones an ssh server sends.
_KEYSEQ = {
    surfer.KEY_UP: "\x1b[A",
    surfer.KEY_DOWN: "\x1b[B",
    surfer.KEY_RIGHT: "\x1b[C",
    surfer.KEY_LEFT: "\x1b[D",
    surfer.KEY_HOME: "\x1b[H",
    surfer.KEY_END: "\x1b[F",
    surfer.KEY_PGUP: "\x1b[5~",
    surfer.KEY_PGDN: "\x1b[6~",
    surfer.KEY_DELETE: "\x1b[3~",
    surfer.KEY_BACKSPACE: "\x7f",
    surfer.KEY_ENTER: "\r",
}


# A MODIFIED KEY IS A DIFFERENT SEQUENCE, NOT A FLAG ON THE WIRE, so a
# terminal spells the chord out: xterm sends `CSI 1;<m> X` for the letter
# forms (arrows, Home, End) and `CSI <n>;<m> ~` for the numbered ones
# (Delete, PgUp, PgDn), where the modifier digit is 1 + a bitmask —
# 2 shift, 5 ctrl, 6 both. These are the two shapes, keyed by whether the
# plain sequence ends in `~`.
#
# ONLY EMIT A CHORD THE CONSUMER ACTUALLY BINDS. A program that does not
# know the modified form does NOT fall back to the plain one: pye matches
# its KEYMAP by exact string, so an unmapped `\x1b[1;5H` fails to match
# and then leaves its tail to be read as typed text. Hence a table of
# what pye maps rather than a general modifier encoder — the general
# encoder was tried first and typed `[1;5H` into the document.
_MOD_SHIFT = 1
_MOD_CTRL = 2

# (kind, mods) -> the sequence, for every modified key tulip-pye binds.
# Cross-check against tulip_pye.Editor.KEYMAP before adding one; the
# comment is the pye name so the two can be read side by side.
_CHORD = {
    (surfer.KEY_LEFT,  _MOD_SHIFT): "\x1b[1;2D",   # selection
    (surfer.KEY_RIGHT, _MOD_SHIFT): "\x1b[1;2C",
    (surfer.KEY_UP,    _MOD_SHIFT): "\x1b[1;2A",
    (surfer.KEY_DOWN,  _MOD_SHIFT): "\x1b[1;2B",
    (surfer.KEY_LEFT,  _MOD_CTRL):  "\x1b[1;5D",   # KEY_WORD_LEFT
    (surfer.KEY_RIGHT, _MOD_CTRL):  "\x1b[1;5C",   # KEY_WORD_RIGHT
    (surfer.KEY_UP,    _MOD_CTRL):  "\x1b[1;5A",   # KEY_SCRLUP
    (surfer.KEY_DOWN,  _MOD_CTRL):  "\x1b[1;5B",   # KEY_SCRLDN
    (surfer.KEY_HOME,  _MOD_CTRL):  "\x1b[1;5H",   # KEY_FIRST
    (surfer.KEY_END,   _MOD_CTRL):  "\x1b[1;5F",   # KEY_LAST
    (surfer.KEY_PGUP,  _MOD_CTRL):  "\x1b[5;5~",   # KEY_PREV
    (surfer.KEY_PGDN,  _MOD_CTRL):  "\x1b[6;5~",   # KEY_NEXT
    (surfer.KEY_DELETE, _MOD_SHIFT): "\x1b[3;2~",  # KEY_DEL_LINE
    (surfer.KEY_DELETE, _MOD_CTRL):  "\x1b[3;5~",  # KEY_DEL_WORD
}


def key_bytes(kind, text, shift, ctrl=False):
    """One surfer key event as the characters a terminal would deliver.

    `ctrl` DEFAULTS TO FALSE so a caller that has not been widened still
    works — surfer.keys() grew a fourth element, and this is called from
    the pad cursor as well as from the key queue.

    ctrl+LETTER does not arrive here as a flag: a driver has already
    turned it into its control character, so it comes through the
    KEY_TEXT branch as `\\x13` and pye reads it straight out of KEYMAP.
    The flag is only ever set on keys that have no such character, which
    is exactly the set _CHORD covers.
    """
    if kind == surfer.KEY_TEXT:
        # Shift+Tab is the one chord in the text branch, because Tab is
        # delivered as the character a terminal sends rather than as a
        # key of its own. CSI Z is the standard back-tab.
        if shift and text == "\t":
            return "\x1b[Z"                # pye's KEY_BACKTAB
        return text
    mods = (_MOD_SHIFT if shift else 0) | (_MOD_CTRL if ctrl else 0)
    if mods:
        # AN UNBOUND COMBINATION DEGRADES ONE MODIFIER AT A TIME rather
        # than falling straight to the bare key. ctrl+shift+Left is the
        # case that matters: pye binds shift+Left (extend the selection)
        # and ctrl+Left (word left) and not the pair, and dropping BOTH
        # loses the selection the shift plainly asked for. Shift is the
        # one kept, because it is the modifier that says what to do with
        # the movement rather than how far to move.
        #
        # Falling all the way through is still right at the end of it:
        # the person meant the key, and a keyboard that goes dead
        # because a hand is resting on ctrl is worse than one that
        # ignores the hand.
        for m in (mods, mods & _MOD_SHIFT):
            seq = _CHORD.get((kind, m))
            if seq is not None:
                return seq
    return _KEYSEQ.get(kind, "")
