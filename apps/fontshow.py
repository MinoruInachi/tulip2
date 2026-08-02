# Fontshow — every font this Tulip 5 build can draw, one line each.
# `import fontshow` at the REPL; arrows or the on-screen buttons page.
#
# The list comes from surfer.fonts(), which names every face baked into
# the library — the UI faces, the Kenney pixel fonts, the Adobe X11 BDFs.
# tulip5 bakes no fonts of its own, so a face added to surfer's TTF_NAMES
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
TOP = 46
PAD = 12
GAP = 6
NAME_X, META_X, SAMP_X = 0, 104, 272
SAMP_W = W - 2 * PAD - SAMP_X
UI = "helvR08"                # tulip5's small face; the list is set in it
UI_H = 12

# ---- tabs (the specimen list, and the glyph table) ----
TAB_H = 32
TAB_Y = TOP
PAGE_Y = TAB_Y + TAB_H
PAGE_H = H - PAGE_Y
BODY_H = PAGE_H - 2 * PAD

# glyph tab: a font list down the left, the table filling the rest
LIST_W = 168
ROW_H = 22                    # 3.3mm on the panel -- see the note in pick()
GLYPH_X = LIST_W + 2 * PAD
GLYPH_W = W - GLYPH_X - PAD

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
        root.add(surfer.label("Fontshow", 16, 6, C_TEXT, ui.FONT_BIG))

        self.fonts = collect()
        root.add(surfer.label("%d fonts, %d mono"
                              % (len(self.fonts),
                                 sum(1 for f in self.fonts if f[1])),
                              330, 14, C_DIM, UI))

        # The current tab is drawn in the PAGE's colour, settings' rule —
        # its foot is flat and the join disappears.
        tabs = surfer.tabs(0, TAB_Y, W, TAB_H + PAGE_H,
                           ("specimens", "glyphs"), TAB_H, C_PANEL, C_BG)
        root.add(tabs)
        self.tabs = tabs         # so a test can drive the strip
        spec_p, glyph_p = tabs.page(0), tabs.page(1)
        for p in (spec_p, glyph_p):
            p.add(surfer.rect(0, 0, W, PAGE_H, C_PANEL))

        self._build_specimens(spec_p)
        self._build_glyphs(glyph_p)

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
        self.page_lbl = surfer.label("", PAD, PAGE_H - 22, C_DIM, UI)
        page.add(self.page_lbl)
        prev_b = surfer.button(W - 350, PAGE_H - 34, 80, 28, "< prev")
        next_b = surfer.button(W - 260, PAGE_H - 34, 80, 28, "next >")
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
            bar = surfer.rect(0, 0, LIST_W, ROW_H - 1, C_PANEL)
            g.add(bar)
            self.row_bars.append(bar)
            g.add(surfer.label(name, 6, 3, C_MONO if mono else C_TITLE, UI))
            g.on_touch = self._picker(i)
            sv.add(g)
        self.rows = sv

        self.glyph_head = surfer.label("", GLYPH_X, PAD, C_TEXT, UI)
        page.add(self.glyph_head)
        # Clipped, because a proportional face's rows are measured from a
        # sample and still vary -- better a clipped tail than a glyph
        # drawn over the picker.
        self.glyph_box = surfer.group(GLYPH_X, PAD + 18)
        self.glyph_box.set_clip(GLYPH_W, BODY_H - 18)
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
        self.glyph_box = surfer.group(GLYPH_X, PAD + 18)
        self.glyph_box.set_clip(GLYPH_W, BODY_H - 18)
        self.glyph_page.add(self.glyph_box)

        rows = glyph_rows(name, GLYPH_W - 44)
        n = sum(len(t) for _cp, t in rows)
        f = surfer.font(name)
        self.glyph_head.set_text(
            "%s — %d glyphs, %s, line %dpx"
            % (name, n, "mono %dx%d" % (f.cell_w, f.cell_h) if mono
               else "proportional", f.cell_h))

        y = 0
        drawn = 0
        step = max(UI_H, f.cell_h) + 2
        for cp, text in rows:
            if y + step > BODY_H - 18:
                break                       # the tail is clipped, not drawn
            self.glyph_box.add(surfer.label("%04X" % cp, 0, y, C_DIM, UI))
            self.glyph_box.add(surfer.label(text, 44, y, C_TEXT, name))
            y += step
            drawn += 1

        # What it drew, because surfer nodes cannot be walked from Python
        # — the same answer taskbar.layout() gives to the same problem. A
        # test that recomputed this would only ever agree with itself.
        self.view = {"font": name, "mono": mono, "glyphs": n,
                     "rows": len(rows), "drawn": drawn,
                     "first": rows[0][0] if rows else None,
                     "last": rows[-1][0] if rows else None}

    def frame(self):
        if self.want != self.sel:
            self.show_glyphs(self.want)

        for kind, text, _shift in surfer.keys():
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
