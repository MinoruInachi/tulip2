# Fontshow — every font this Tulip 2 build can draw, one line each.
# `import fontshow` at the REPL; arrows or the on-screen buttons page.
#
# The list comes from surfer.fonts(), which names every face baked into
# the library — the UI faces, the Kenney pixel fonts, the Adobe X11 BDFs.
# tulip2 bakes no fonts of its own, so a face added to surfer's TTF_NAMES
# shows up here with no edit.
#
# Every number on screen is measured: cell size comes from the Font
# object, row height from the label node, and the sample string steps
# down a ladder until it actually fits the column — which is why
# kpixel64 and helvR08 can share a layout.
#
# The mono/proportional split is load-bearing, not decoration: a textgrid
# sizes its cell from 'M', so surfer now refuses a proportional face
# outright. The console-geometry column tells you what each mono face
# would give you as a terminal at this resolution.
import sys

import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
# a length from the 1024x546 layout, on this screen. The CHROME scales;
# the specimens are faces at their own sizes, which is the whole sheet
F = ui.fit
TOP = F(46)
PAD = F(12)
GAP = F(6)
NAME_X, META_X, SAMP_X = 0, F(104), F(272)
SAMP_W = W - 2 * PAD - SAMP_X
UI = ui.face("helvR08")       # tulip2's small face; the list is set in it
UI_H = F(12)

# ---- tabs (the specimen list, and the glyph table) ----
TAB_H = F(32)
TAB_Y = TOP
PAGE_Y = TAB_Y + TAB_H
PAGE_H = H - PAGE_Y
BODY_H = PAGE_H - 2 * PAD

# glyph tab: a font list down the left, the table filling the rest
LIST_W = F(168)
ROW_H = F(22)                 # 3.3mm on the panel -- see the note in pick()
GLYPH_X = LIST_W + 2 * PAD
GLYPH_W = W - GLYPH_X - PAD

# ---- the emoji tab ----
#
# The emoji sheet was its own APP and is a tab here, because it is the
# same thing fontshow already is: a specimen sheet for what this machine
# can draw. Emoji are a surfer FALLBACK FACE — a codepoint no text face
# carries is found in a colour set instead of becoming '?' — so "which
# pictures are there" and "which faces are there" are two answers to one
# question, and they were two names in the launcher.
#
# TEN columns, and the number comes from the NAME rather than from how
# many pictures fit: `sparkling_heart` is 15 characters and ui12 runs
# about 6px each, so a narrower cell clipped a third of the set to
# `arrow_upper_` — two of which are the same string, which is worse than
# a smaller sheet.
E_COLS = 10
E_CELL_W = F(96)
E_CELL_H = F(62)              # picture + its name under it
# FOUR rows, where the standalone app had five. A page here is PAGE_H
# rather than the whole screen, and the console strip below is not
# optional — it is the OTHER paint path and the only thing that would
# catch a textgrid regression. Forty per page against fifty is the
# cheaper half of that trade.
E_ROWS = 4
E_SHEET_Y = F(68)
E_SHEET_H = E_ROWS * E_CELL_H
E_GRID_COLS = 58
E_GRID_ROWS = 4

# ---- the house purple (same family as gamma9001 / voices) ----
C_BG = surfer.rgb(26, 18, 38)
C_TOP = surfer.rgb(68, 52, 101)
C_PANEL = surfer.rgb(45, 33, 74)
C_TEXT = surfer.rgb(232, 224, 244)
C_DIM = surfer.rgb(202, 191, 228)
C_TITLE = surfer.rgb(255, 177, 77)
C_MONO = surfer.rgb(150, 214, 255)

# Longest first: each font takes the first line that fits its column, so
# a 6 px BDF shows a pangram and kpixel64 shows what it can. ASCII only —
# the baked atlases carry cp 32..127 and a stray dash would print a hole.
SAMPLES = (
    "The quick brown fox jumps over the lazy dog 0123456789 -+!?#@",
    "Sphinx of black quartz, judge my vow 0123456789 -+!?",
    "Handgloves ABC abc 0123 -+!?",
    "Handgloves 123",
    "Abc 123",
)



def collect():
    """[(name, mono)] for every font in surfer's registry."""
    mono = set(surfer.fonts(True))
    return [(n, n in mono) for n in surfer.fonts()]


def sample(font):
    """Longest sample line that fits the column, in this font."""
    for s in SAMPLES:
        lb = surfer.label(s, SAMP_X, 0, C_TEXT, font)
        if lb.w <= SAMP_W:
            return lb
        lb.destroy()
    return surfer.label(SAMPLES[-1], SAMP_X, 0, C_TEXT, font)


def meta(name, mono, line_h):
    if not mono:
        return "prop, %dpx" % line_h
    f = surfer.font(name)
    cw, ch = f.cell_w, f.cell_h
    return "mono %dx%d, %dx%d grid" % (cw, ch, W // cw, H // ch)


def row(name, mono):
    """One specimen line: name, metrics, the face itself. (group, h)."""
    lb = sample(name)
    g = surfer.group(0, 0)
    g.add(surfer.label(name, NAME_X, 0, C_MONO if mono else C_TITLE, UI))
    g.add(surfer.label(meta(name, mono, lb.h), META_X, 0, C_DIM, UI))
    g.add(lb)
    return g, max(UI_H, lb.h)


def glyph_rows(name, avail_w):
    """[(first_cp, "glyphs")] — every codepoint the face carries, chunked
    into lines that fit `avail_w`.

    `Font.codepoints()` is what makes this possible at all: the bake range
    is a build-time decision and the atlas is the only record of it, so
    before that call there was no way to ask a font what it can draw. A
    missing glyph renders as '?', which is indistinguishable from a font
    that really does have '?' there — the reason the whole 128..255 range
    LOOKED supported for so long.

    The row width is MEASURED rather than derived from cell_w, because
    half these faces are proportional and have no cell. One sample row is
    measured and the count scaled from it; a proportional face's rows
    still vary, so the caller clips."""
    cps = surfer.font(name).codepoints()
    if not cps:
        return []
    probe = "".join(chr(c) for c in cps[:32])
    lb = surfer.label(probe, 0, 0, C_TEXT, name)
    w = lb.w
    lb.destroy()
    # A font table reads on a codepoint boundary, so the row length is
    # the wider of 16 and 32 that fits rather than whatever arithmetic
    # gives — that is how every CP437 chart anyone has read is laid out,
    # and the hex column down the left only means anything if the rows
    # step by a round number. Capped at 32 deliberately: 64 fits an 8px
    # face and produces a wide thin ribbon that uses a fifth of the
    # height and steps the hex column by 0x40.
    per = 16
    if w > 0:
        for k in (16, 32):
            if 32 * avail_w / w >= k:
                per = k
    return [(cps[i], "".join(chr(c) for c in cps[i:i + per]))
            for i in range(0, len(cps), per)]


def paginate(rows, body_h):
    """Greedy pack of (group, height) into pages that fit body_h."""
    pages, cur, y = [], [], 0
    for g, h in rows:
        if cur and y + h > body_h:
            pages.append(cur)
            cur, y = [], 0
        g.y_pos = y
        cur.append(g)
        y += h + GAP
    if cur:
        pages.append(cur)
    return pages


class Fontshow(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, TOP, C_TOP))
        root.add(surfer.label("Fontshow", F(16), F(6), C_TEXT, ui.FONT_BIG))

        self.fonts = collect()
        root.add(surfer.label("%d fonts, %d mono"
                              % (len(self.fonts),
                                 sum(1 for f in self.fonts if f[1])),
                              F(330), F(14), C_DIM, UI))

        # The current tab is drawn in the PAGE's colour, settings' rule —
        # its foot is flat and the join disappears.
        tabs = surfer.tabs(0, TAB_Y, W, TAB_H + PAGE_H,
                           ("specimens", "glyphs", "emoji"), TAB_H,
                           C_PANEL, C_BG)
        root.add(tabs)
        self.tabs = tabs         # so a test can drive the strip
        spec_p, glyph_p, emoji_p = tabs.page(0), tabs.page(1), tabs.page(2)
        for p in (spec_p, glyph_p, emoji_p):
            p.add(surfer.rect(0, 0, W, PAGE_H, C_PANEL))

        self._build_specimens(spec_p)
        self._build_glyphs(glyph_p)
        self._build_emoji(emoji_p)

    # ------------------------------------------------------- specimens
    def _build_specimens(self, page):
        pages = paginate([row(n, m) for n, m in self.fonts], BODY_H)
        self.page = 0
        self.groups = []
        for rows in pages:
            pg = surfer.group(PAD, PAD)
            for g in rows:
                pg.add(g)
            pg.hidden = True
            page.add(pg)
            self.groups.append(pg)

        # The pager belongs to THIS page, not to the title bar: a control
        # that only acts on one tab reads as broken while another is up.
        self.page_lbl = surfer.label("", PAD, PAGE_H - F(22), C_DIM, UI)
        page.add(self.page_lbl)
        prev_b = surfer.button(W - F(350), PAGE_H - F(34), F(80), F(28),
                               "< prev")
        next_b = surfer.button(W - F(260), PAGE_H - F(34), F(80), F(28),
                               "next >")
        page.add(prev_b)
        page.add(next_b)
        prev_b.callback = lambda _v: self.show(self.page - 1)
        next_b.callback = lambda _v: self.show(self.page + 1)

        self.groups[0].hidden = False
        self.show(0)

    # ---------------------------------------------------------- glyphs
    def _build_glyphs(self, page):
        """A face picker, and every glyph that face carries.

        A LIST rather than a dropdown, which is the same answer settings
        reached for the same reason: surfer's dropdown panel is
        `nitems * item_h + 2 * PAD` tall with no scrolling, so 45 faces is
        ~900 px against the 546 this screen has. A list scrolls, and it
        can draw each name in ITS OWN FACE, which for a font picker is
        most of the point.
        """
        self.row_bars = []
        sv = surfer.scrollview(PAD, PAD, LIST_W, BODY_H)
        page.add(sv)
        for i, (name, mono) in enumerate(self.fonts):
            # A ROW OF THINGS YOU CAN TAP IS A GROUP WITH THE HANDLER ON
            # IT -- the settings-font-list bug, which is the easiest
            # mistake in this repo to make twice: a handler on the
            # background rect leaves the lettering dead and only the gap
            # between rows clickable.
            g = surfer.group(0, i * ROW_H)
            g.set_clip(LIST_W, ROW_H)
            bar = surfer.rect(0, 0, LIST_W, ROW_H - F(1), C_PANEL)
            g.add(bar)
            self.row_bars.append(bar)
            g.add(surfer.label(name, F(6), F(3), C_MONO if mono else C_TITLE,
                               UI))
            g.on_touch = self._picker(i)
            sv.add(g)
        self.rows = sv

        self.glyph_head = surfer.label("", GLYPH_X, PAD, C_TEXT, UI)
        page.add(self.glyph_head)
        # Clipped, because a proportional face's rows are measured from a
        # sample and still vary -- better a clipped tail than a glyph
        # drawn over the picker.
        self.glyph_box = surfer.group(GLYPH_X, PAD + F(18))
        self.glyph_box.set_clip(GLYPH_W, BODY_H - F(18))
        page.add(self.glyph_box)
        self.glyph_page = page

        self.sel = -1
        self.want = 0            # the tap ASKS; frame() rebuilds
        self.show_glyphs(0)

        try:
            import os
            shot = os.getenv("SURF_SHOT")
        except (ImportError, AttributeError):
            shot = None
        self.base = shot[:-4] if shot and shot.endswith(".ppm") else shot
        self.frames = 0

    def show(self, i):
        i %= len(self.groups)                    # wrap both ways
        self.groups[self.page].hidden = True
        self.groups[i].hidden = False
        self.page = i
        self.page_lbl.set_text("page %d of %d" % (i + 1, len(self.groups)))

    def _picker(self, i):
        """A row's touch handler. It only records the wish: rebuilding the
        table DESTROYS nodes, and this runs inside surfer's own touch
        dispatch -- the task bar's rule, and the launcher broke it once by
        acting here instead of a frame later. A tap is under surfer's 8px
        STEAL_PX too, or a flick down the list would open whatever it
        passed."""
        def hit(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                self._down = (x, y)
            elif phase == surfer.TOUCH_UP and getattr(self, "_down", None):
                dx = abs(x - self._down[0])
                dy = abs(y - self._down[1])
                if dx < 6 and dy < 6:
                    self.want = i
                self._down = None
        return hit

    def show_glyphs(self, i):
        """Rebuild the table for face i. Called from frame(), never from a
        handler: a label BAKES ITS FACE when the node is made, so changing
        font really is destroy-and-rebuild rather than set_text."""
        if i == self.sel:
            return
        # The colour lives in a RECT, never in type: set_color guards on
        # the node type and is a SILENT no-op on a label (rally's rule).
        if 0 <= self.sel < len(self.row_bars):
            self.row_bars[self.sel].set_color(C_PANEL)
        self.row_bars[i].set_color(C_TOP)
        self.sel = i
        name, mono = self.fonts[i]
        self.glyph_box.destroy()
        self.glyph_box = surfer.group(GLYPH_X, PAD + F(18))
        self.glyph_box.set_clip(GLYPH_W, BODY_H - F(18))
        self.glyph_page.add(self.glyph_box)

        rows = glyph_rows(name, GLYPH_W - F(44))
        n = sum(len(t) for _cp, t in rows)
        f = surfer.font(name)
        self.glyph_head.set_text(
            "%s — %d glyphs, %s, line %dpx"
            % (name, n, "mono %dx%d" % (f.cell_w, f.cell_h) if mono
               else "proportional", f.cell_h))

        y = 0
        drawn = 0
        step = max(UI_H, f.cell_h) + F(2)
        for cp, text in rows:
            if y + step > BODY_H - F(18):
                break                       # the tail is clipped, not drawn
            self.glyph_box.add(surfer.label("%04X" % cp, 0, y, C_DIM, UI))
            self.glyph_box.add(surfer.label(text, F(44), y, C_TEXT, name))
            y += step
            drawn += 1

        # What it drew, because surfer nodes cannot be walked from Python
        # — the same answer taskbar.layout() gives to the same problem. A
        # test that recomputed this would only ever agree with itself.
        self.view = {"font": name, "mono": mono, "glyphs": n,
                     "rows": len(rows), "drawn": drawn,
                     "first": rows[0][0] if rows else None,
                     "last": rows[-1][0] if rows else None}

    # ------------------------------------------------------------ emoji
    #
    # Everything the `emoji` app was. Its attributes are all `e_`-prefixed
    # because this class already has a `page`, a `show()` and a `groups`
    # belonging to the specimen pager, and two tabs quietly sharing one
    # `self.page` is a bug you find by watching the wrong list move.
    def _build_emoji(self, page):
        self.e_names = surfer.emoji()        # every name, already sorted
        self.e_shown = list(self.e_names)
        self.e_page = 0
        self.e_picked = None
        # what a tap or a button ASKED for; frame() acts on it. Declared
        # here rather than sprung on frame() by a handler, so the hooks
        # read the same whether or not anything has been touched yet.
        self.e_want_page = None
        self.e_want_pick = None
        self.e_want_close = False

        page.add(surfer.label("the set", PAD, F(14), C_DIM, UI))
        # search: one field, focused whenever this tab is up. A textinput
        # draws text and a caret and nothing else, and the caret is gated
        # on focus — atlas's note, and the reason this is not a tap away.
        page.add(surfer.rect(F(120), F(8), F(240), F(28), C_BG))
        self.e_q = surfer.textinput(F(128), F(13), F(224), C_TEXT,
                                    ui.FONT_SMALL)
        page.add(self.e_q)

        self.e_count = surfer.label("", F(372), F(14), C_DIM, ui.FONT_SMALL)
        page.add(self.e_count)

        prev = surfer.button(W - F(210), F(6), F(44), F(30), "<")
        prev.callback = lambda _v: self.e_turn(-1)
        page.add(prev)
        nxt = surfer.button(W - F(160), F(6), F(44), F(30), ">")
        nxt.callback = lambda _v: self.e_turn(1)
        page.add(nxt)

        # what a tap reports. A label's text cannot be read back, so the
        # app keeps its own copy — taskbar.layout()'s answer.
        self.e_pick_text = ""
        self.e_pick = surfer.label("", PAD, F(42), C_TITLE, ui.FONT_MID)
        page.add(self.e_pick)

        # ---- the sheet: one group per cell, so the TAP has something to
        # land on. A handler on the picture's label would leave the name
        # under it dead and the gap between them live — the settings
        # font-list bug, which is the easiest mistake here to make twice.
        self.e_cells = []
        for i in range(E_COLS * E_ROWS):
            gx = F(16) + (i % E_COLS) * E_CELL_W
            gy = E_SHEET_Y + (i // E_COLS) * E_CELL_H
            g = surfer.group(gx, gy)
            g.set_clip(E_CELL_W - F(6), E_CELL_H - F(6))
            pic = surfer.label("", F(4), F(2), C_TEXT, ui.FONT_BIG)
            nm = surfer.label("", F(2), F(38), C_DIM, ui.FONT_SMALL)
            g.add(pic)
            g.add(nm)
            g.on_touch = self.e_tapper(i)
            page.add(g)
            self.e_cells.append((g, pic, nm))

        # ---- the console strip: the OTHER paint path. The sheet is
        # labels (per-glyph blends) and this is a textgrid (the cell
        # composer, where an emoji owns two cells because it is square
        # and a cell is not). They are separate pieces of C and they fail
        # separately, which is why both are on screen.
        gy = E_SHEET_Y + E_SHEET_H + F(8)
        page.add(surfer.label(
            "a textgrid — an emoji owns two cells, so it can be square",
            PAD, gy, C_DIM, ui.FONT_SMALL))
        self.e_grid = surfer.textgrid(E_GRID_COLS, E_GRID_ROWS, C_TEXT,
                                      C_BG, ui.FONT_MONO)
        self.e_grid.x_pos, self.e_grid.y_pos = PAD, gy + F(20)
        page.add(self.e_grid)

        self._build_specimen_pop()
        self.e_fill()
        self.e_console()
        self.e_last_q = self.e_q.text

    # One emoji at every size the machine has, which is the question the
    # sheet cannot answer: each face falls back to the emoji set NEAREST
    # ITS OWN SIZE, so this is also where you see that choice being made.
    #
    # BUILT ONCE AND SHOWN, never built from inside the tap's handler —
    # midicontrol's rule. A label bakes its face when the node is made
    # and set_text cannot change it, so one node per face is the only
    # arrangement that works anyway.
    #
    # It goes on the ROOT and not on the page: it is a modal over the
    # whole app, and a panel clipped to a tab page would be cut off by
    # the tab it belongs to.
    def _build_specimen_pop(self):
        mono = set(surfer.fonts(True))

        def by_size(names):
            return sorted(names, key=lambda n: surfer.font(n).cell_h)

        self.e_spec_mono = by_size([f for f in surfer.fonts() if f in mono])
        # ...and a SPREAD of the proportional ramp rather than all 33 of
        # them, which would be six nearly identical rows per size
        want = ("helvR08", "ui12", "ui16", "ui23", "ui28", "ui36", "ui48")
        self.e_spec_prop = by_size([f for f in want if surfer.font(f)])

        pw, ph = F(764), F(396)
        px, py = (W - pw) // 2, (H - ph) // 2 - F(10)

        # The scrim is a clipped GROUP with a handler, not a rect: a
        # group draws nothing, so the sheet stays visible behind the
        # panel. ui.alert's shape, and its reason.
        self.e_pop = surfer.group(0, 0)
        self.e_pop.set_clip(W, H)
        self.e_pop.on_touch = self.e_scrim_tap
        self.e_pop.add(surfer.rect(px, py, pw, ph, C_TOP))
        self.e_pop.add(surfer.rect(px, py, pw, F(34), C_PANEL))

        self.e_spec_title = surfer.label("", px + F(12), py + F(7), C_TEXT,
                                         ui.FONT_MID)
        self.e_spec_title_text = ""
        self.e_pop.add(self.e_spec_title)
        close = surfer.button(px + pw - F(44), py + F(4), F(36), F(26), "x")
        close.callback = lambda _v: self.e_close_specimen()
        self.e_pop.add(close)

        cy = py + F(44)
        self.e_pop.add(surfer.label("fixed width — a textgrid cell",
                                    px + F(14), cy, C_DIM, ui.FONT_SMALL))
        self.e_pop.add(surfer.label("proportional — a label",
                                    px + F(400), cy, C_DIM, ui.FONT_SMALL))
        cy += F(20)

        # left: one small grid per mono face, showing the emoji BETWEEN
        # two letters, because "does it fit the cell" is a question about
        # what it sits next to
        self.e_spec_grids = []
        y = cy
        for n in self.e_spec_mono:
            f = surfer.font(n)
            self.e_pop.add(surfer.label("%s %dx%d" % (n, f.cell_w, f.cell_h),
                                        px + F(14), y, C_DIM, UI))
            g = surfer.textgrid(5, 1, C_TEXT, C_BG, n)
            g.x_pos, g.y_pos = px + F(150), y
            self.e_pop.add(g)
            self.e_spec_grids.append(g)
            y += max(f.cell_h, F(12)) + F(5)

        # right: one label per face
        self.e_spec_labels = []
        y = cy
        for n in self.e_spec_prop:
            f = surfer.font(n)
            self.e_pop.add(surfer.label("%s  %dpx line" % (n, f.cell_h),
                                        px + F(400), y + F(2), C_DIM, UI))
            lab = surfer.label("", px + F(510), y, C_TEXT, n)
            self.e_pop.add(lab)
            self.e_spec_labels.append(lab)
            y += f.cell_h + F(6)

        # The ceiling is worth SAYING, because the panel shows it and
        # nothing else explains it: every face takes the largest emoji
        # set that fits its line box, and 16 is the largest there is, so
        # everything above ui16 wears one. A 24 existed and came out on
        # flash pressure — see EMOJI_NAMES in surfer's Makefile.
        self.e_pop.add(surfer.label(
            "emoji are baked at 12 and 16px — a face takes the largest that "
            "fits its line, so everything above ui16 wears a 16",
            px + F(14), py + ph - F(22), C_DIM, UI))

        self.e_pop.hidden = True
        self.e_pop_open = False
        self.ui.add(self.e_pop)

    def e_scrim_tap(self, phase, x, y):
        # anywhere that misses the panel closes it. The panel's own rect
        # is a later sibling, so a tap on it never reaches this.
        if phase == surfer.TOUCH_UP:
            self.e_want_close = True

    def e_close_specimen(self):
        self.e_want_close = True

    def e_show_specimen(self, name):
        ch = surfer.emoji(name)
        self.e_spec_title_text = '%s   surfer.emoji("%s")   U+%04X' % (
            ch, name, ord(ch))
        self.e_spec_title.set_text(self.e_spec_title_text)
        for g in self.e_spec_grids:
            g.set_row(0, "A" + ch + "A")
        for lab in self.e_spec_labels:
            lab.set_text("A" + ch + "A")
        # fronted, so it is over the sheet even though the sheet's cells
        # were added after it on a later fill()
        self.e_pop.detach()
        self.ui.add(self.e_pop)
        self.e_pop.hidden = False
        self.e_pop_open = True

    # A tap ASKS and frame() acts — every handler here would otherwise
    # rebuild labels from inside surfer's own touch dispatch, which is
    # walking the tree it would be changing. The launcher's rule.
    def e_tapper(self, i):
        def hit(phase, x, y):
            if phase == surfer.TOUCH_UP:
                self.e_want_pick = i
        return hit

    def e_turn(self, d):
        self.e_want_page = self.e_page + d

    def e_query(self):
        return self.e_q.text.strip().lower()

    def e_fill(self):
        """Draw the current page of the current filter."""
        per = E_COLS * E_ROWS
        pages = max(1, (len(self.e_shown) + per - 1) // per)
        if self.e_page >= pages:
            self.e_page = pages - 1
        if self.e_page < 0:
            self.e_page = 0
        start = self.e_page * per
        for i, (g, pic, nm) in enumerate(self.e_cells):
            k = start + i
            if k < len(self.e_shown):
                name = self.e_shown[k]
                pic.set_text(surfer.emoji(name))
                nm.set_text(name)
                g.hidden = False
            else:
                g.hidden = True
        self.e_count.set_text("%d of %d   page %d/%d"
                              % (len(self.e_shown), len(self.e_names),
                                 self.e_page + 1, pages))

    def e_console(self):
        """A few lines of ordinary console text with emoji in them."""
        e = surfer.emoji
        self.e_grid.set_row(0, " $ make test")
        self.e_grid.set_row(1, " %s 479 checks, 0 failures  %s"
                            % (e("check"), e("rocket")))
        self.e_grid.set_row(2, " %s 2 warnings   %s cpu 41%%   %s 12:04"
                            % (e("warning"), e("fire"), e("alarm_clock")))
        self.e_grid.set_row(3, " %s%s%s ...and plain text still lines up."
                            % (e("red_circle"), e("yellow_circle"),
                               e("green_circle")))

    def e_frame(self, keys):
        """The emoji tab's share of one frame. `keys` is this frame's
        queue, already drained by the caller — there is one queue and
        both tabs want it, so the drain happens once and the current tab
        decides what it means."""
        # A TEXTINPUT HAS NO KEYBOARD OF ITS OWN. It draws text and a
        # caret and nothing else, so the app has to hand it what
        # surfer.keys() reports — atlas and midicontrol both do exactly
        # this. Without it the field looks perfectly normal, holds focus,
        # shows a caret, and cannot be typed into.
        for kind, text, shift, _ctrl in keys:
            if self.e_pop_open:
                # a key while the specimen is up closes it rather than
                # typing into a box behind a panel — the same reason the
                # scrim swallows taps
                self.e_want_close = True
                continue
            if kind == surfer.KEY_ENTER:
                continue        # the filter is live; nothing to submit
            self.e_q.key((kind, text, shift))

        # the box is then POLLED rather than driving a callback:
        # refiltering per keystroke is what makes it feel like a filter
        # instead of a form
        q = self.e_q.text
        if q != self.e_last_q:
            self.e_last_q = q
            n = self.e_query()
            self.e_shown = ([x for x in self.e_names if n in x] if n
                            else list(self.e_names))
            self.e_page = 0
            self.e_fill()

        p = self.e_want_page
        if p is not None:
            self.e_want_page = None
            self.e_page = p
            self.e_fill()

        i = self.e_want_pick
        if i is not None:
            self.e_want_pick = None
            per = E_COLS * E_ROWS
            k = self.e_page * per + i
            if k < len(self.e_shown):
                name = self.e_shown[k]
                self.e_picked = name
                self.e_pick_text = ('%s  surfer.emoji("%s")   ord %d'
                                    % (surfer.emoji(name), name,
                                       ord(surfer.emoji(name))))
                self.e_pick.set_text(self.e_pick_text)
                self.e_show_specimen(name)

        if self.e_want_close:
            self.e_want_close = False
            self.e_pop.hidden = True
            self.e_pop_open = False

    def frame(self):
        if self.want != self.sel:
            self.show_glyphs(self.want)

        # ONE QUEUE, DRAINED ONCE, AND THE CURRENT TAB DECIDES WHAT IT
        # MEANS. `surfer.keys()` is a queue and not something you can
        # peek at, so two tabs cannot both read it — and they want
        # opposite things from the same key: on the emoji tab a space is
        # a character being typed into the search box, and on the
        # specimen tab it turns the page. `tabs.value` is which one is
        # up, which the widget already knows.
        keys = surfer.keys()
        if self.tabs.value == 2:
            self.e_frame(keys)
            keys = ()
        # ...and the emoji tab keeps its focus for as long as it is the
        # one on screen. A textinput's caret is gated on focus, and a
        # field you can type into with no caret reads as a dead box.
        self.e_q.focus(self.tabs.value == 2)

        for kind, text, _shift, _ctrl in keys:
            if kind in (surfer.KEY_LEFT, surfer.KEY_PGUP, surfer.KEY_UP):
                self.show(self.page - 1)
            elif kind in (surfer.KEY_RIGHT, surfer.KEY_PGDN, surfer.KEY_DOWN,
                          surfer.KEY_ENTER):
                self.show(self.page + 1)
            elif kind == surfer.KEY_TEXT and text == " ":
                self.show(self.page + 1)

        if self.base:
            # headless: hold each page a few frames, screenshot it, advance
            self.frames += 1
            step = self.frames - 4
            if step >= 0 and step % 4 == 0:
                i = step // 4
                if i > 0:
                    surfer.screenshot("%s_fontshow%d.ppm" % (self.base, i))
                if i >= len(self.groups):
                    return False
                self.show(i)
        return True


# Only bring the screen up when we ARE the program. Imported by a host
# (tulip mode: `import fontshow` at the REPL) the screen is already live,
# and surfer.init() on a live scene is the SOFT-RESET path.
if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Fontshow().present()
if __name__ == "__main__":
    ui.run_standalone()          # no host to drive us: be one
