"""emoji — the set, searchable, and proof it draws in both text paths.

Emoji are a surfer FALLBACK FACE (see surfer's CLAUDE.md): a codepoint no
text face carries is found in a colour set instead of becoming '?'. So
there is no emoji API to learn — you put the character in a string and
draw it the way you draw anything:

    surfer.label("build " + surfer.emoji("check"), x, y, c)
    grid.set_row(0, "shipped " + surfer.emoji("rocket"))

`surfer.emoji(name)` returns the CHARACTER, so it concatenates. The
escape works too and always has — MicroPython here has real unicode
strings on all three targets, so "\\U0001F525" is one character with
ord() 128293 — but a name is what you can read six months later.

The app is two halves on purpose, because they are two separate pieces
of C that fail separately: the SHEET is labels (per-glyph blends) and
the CONSOLE strip is a textgrid (the cell composer, where an emoji owns
two cells because it is square and a cell is not).
"""
import surfer

import ui

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(24, 26, 32)
C_TOP = surfer.rgb(40, 44, 54)
C_PANEL = surfer.rgb(52, 57, 70)
C_TEXT = surfer.rgb(232, 234, 240)
C_DIM = surfer.rgb(140, 150, 170)
C_OK = surfer.rgb(120, 220, 150)
C_GRID_BG = surfer.rgb(16, 18, 24)

TOP = 46            # the search bar
# TEN columns, not twelve, and the number comes from the NAME rather than
# from how many pictures fit. `sparkling_heart` is 15 characters and ui12
# runs about 6px each, so a 78px cell clipped a third of the set to
# `arrow_upper_` — two of which are the same string, which is worse than
# a smaller sheet. 96px holds the longest name in the set.
COLS = 10
CELL_W = 96
CELL_H = 62         # picture + its name under it
SHEET_Y = TOP + 30
ROWS = 5
SHEET_H = ROWS * CELL_H

# The console strip sits under the sheet. Its own height comes from the
# face, not from a number here — mono16's cell is 10x19 and a hardcoded
# box would be wrong the moment the house mono font changed.
GRID_COLS = 58
GRID_ROWS = 4


class Emoji(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, TOP, C_TOP))
        root.add(surfer.label("emoji", 16, 10, C_TEXT, ui.FONT_BIG))

        self.names = surfer.emoji()          # every name, already sorted
        self.shown = list(self.names)
        self.page = 0
        self.picked = None
        # what a tap or a button ASKED for; frame() acts on it. Declared
        # here rather than sprung on frame() by a handler, so the hooks
        # read the same whether or not anything has been touched yet.
        self.want_page = None
        self.want_pick = None
        self.want_close = False

        # search: one field, focused for the life of the app. A textinput
        # draws text and a caret and nothing else, and the caret is gated
        # on focus — atlas's note, and the reason this is not a tap away.
        root.add(surfer.rect(120, 9, 240, 28, C_PANEL))
        self.q = surfer.textinput(128, 14, 224, C_TEXT, ui.FONT_SMALL)
        root.add(self.q)
        self.q.focus(True)

        self.count = surfer.label("", 372, 15, C_DIM, ui.FONT_SMALL)
        root.add(self.count)

        prev = surfer.button(W - 210, 8, 44, 30, "<")
        prev.callback = lambda _v: self.turn(-1)
        root.add(prev)
        nxt = surfer.button(W - 160, 8, 44, 30, ">")
        nxt.callback = lambda _v: self.turn(1)
        root.add(nxt)

        # what a tap reports. A label's text cannot be read back, so the
        # app keeps its own copy — taskbar.layout()'s answer, and what
        # make test-emoji asserts against.
        self.pick_text = ""
        self.pick = surfer.label("", 16, TOP + 6, C_OK, ui.FONT_MID)
        root.add(self.pick)

        # ---- the sheet: one group per cell, so the TAP has something to
        # land on. A handler on the picture's label would leave the name
        # under it dead and the gap between them live — the settings
        # font-list bug, which is the easiest mistake here to make twice.
        self.cells = []
        for i in range(COLS * ROWS):
            gx = 16 + (i % COLS) * CELL_W
            gy = SHEET_Y + (i // COLS) * CELL_H
            g = surfer.group(gx, gy)
            g.set_clip(CELL_W - 6, CELL_H - 6)
            pic = surfer.label("", 4, 2, C_TEXT, ui.FONT_BIG)
            nm = surfer.label("", 2, 38, C_DIM, ui.FONT_SMALL)
            g.add(pic)
            g.add(nm)
            g.on_touch = self.tapper(i)
            root.add(g)
            self.cells.append((g, pic, nm))

        # ---- the console strip: the OTHER paint path ----
        gy = SHEET_Y + SHEET_H + 10
        root.add(surfer.label(
            "a textgrid — an emoji owns two cells, so it can be square",
            16, gy, C_DIM, ui.FONT_SMALL))
        self.grid = surfer.textgrid(GRID_COLS, GRID_ROWS, C_TEXT, C_GRID_BG,
                                    ui.FONT_MONO)
        self.grid.x_pos, self.grid.y_pos = 16, gy + 22
        root.add(self.grid)

        self.build_specimen(root)
        self.fill()
        self.console()
        self.last_q = self.q.text

    # ------------------------------------------------------------ specimen
    #
    # One emoji at every size the machine has, which is the question the
    # sheet cannot answer: each face falls back to the emoji set NEAREST
    # ITS OWN SIZE, so this is also where you see that choice being made.
    # A picture that is 16px beside 28px text is the registry picking
    # emoji16 for ui23 and there being no emoji32 baked.
    #
    # BUILT ONCE AND SHOWN, never built from inside the tap's handler —
    # midicontrol's rule. A label bakes its face when the node is made
    # and set_text cannot change it, so one node per face is the only
    # arrangement that works anyway; showing it is then set_text on
    # nineteen nodes rather than nineteen allocations per tap.
    def build_specimen(self, root):
        mono = set(surfer.fonts(True))

        def by_size(names):
            return sorted(names, key=lambda n: surfer.font(n).cell_h)

        # every fixed-width face, smallest cell to largest: 6x8 to 16x32
        self.spec_mono = by_size([f for f in surfer.fonts() if f in mono])
        # ...and a SPREAD of the proportional ramp rather than all 33 of
        # them, which would be six nearly identical rows per size
        want = ("helvR08", "ui12", "ui16", "ui23", "ui28", "ui36", "ui48")
        self.spec_prop = by_size([f for f in want if surfer.font(f)])

        pw, ph = 764, 396
        px, py = (W - pw) // 2, (H - ph) // 2 - 10

        # The scrim is a clipped GROUP with a handler, not a rect: a
        # group draws nothing, so the sheet stays visible behind the
        # panel. ui.alert's shape, and its reason.
        self.pop = surfer.group(0, 0)
        self.pop.set_clip(W, H)
        self.pop.on_touch = self.scrim_tap
        self.pop.add(surfer.rect(px, py, pw, ph, C_TOP))
        self.pop.add(surfer.rect(px, py, pw, 34, C_PANEL))

        self.spec_title = surfer.label("", px + 12, py + 7, C_TEXT, ui.FONT_MID)
        self.spec_title_text = ""
        self.pop.add(self.spec_title)
        close = surfer.button(px + pw - 44, py + 4, 36, 26, "x")
        close.callback = lambda _v: self.close_specimen()
        self.pop.add(close)

        cy = py + 44
        self.pop.add(surfer.label("fixed width — a textgrid cell",
                                  px + 14, cy, C_DIM, ui.FONT_SMALL))
        self.pop.add(surfer.label("proportional — a label",
                                  px + 400, cy, C_DIM, ui.FONT_SMALL))
        cy += 20

        # left: one small grid per mono face, showing the emoji BETWEEN
        # two letters, because "does it fit the cell" is a question about
        # what it sits next to
        self.spec_grids = []
        y = cy
        for n in self.spec_mono:
            f = surfer.font(n)
            self.pop.add(surfer.label("%s %dx%d" % (n, f.cell_w, f.cell_h),
                                      px + 14, y, C_DIM, "helvR08"))
            g = surfer.textgrid(5, 1, C_TEXT, C_GRID_BG, n)
            g.x_pos, g.y_pos = px + 150, y
            self.pop.add(g)
            self.spec_grids.append(g)
            y += max(f.cell_h, 12) + 5

        # right: one label per face
        self.spec_labels = []
        y = cy
        for n in self.spec_prop:
            f = surfer.font(n)
            self.pop.add(surfer.label("%s  %dpx line" % (n, f.cell_h),
                                      px + 400, y + 2, C_DIM, "helvR08"))
            lab = surfer.label("", px + 510, y, C_TEXT, n)
            self.pop.add(lab)
            self.spec_labels.append(lab)
            y += f.cell_h + 6

        # The ceiling is worth SAYING, because the panel shows it and
        # nothing else explains it: every face takes the largest emoji
        # set that fits its line box, and 16 is the largest there is, so
        # everything above ui16 wears one. A smaller picture beside big
        # text reads fine; one that overflowed its box would be clipped
        # and look broken. A 24 existed and came out on flash pressure —
        # see EMOJI_NAMES in surfer's Makefile.
        self.pop.add(surfer.label(
            "emoji are baked at 12 and 16px — a face takes the largest that "
            "fits its line, so everything above ui16 wears a 16",
            px + 14, py + ph - 22, C_DIM, "helvR08"))

        self.pop.hidden = True
        self.pop_open = False
        root.add(self.pop)

    def scrim_tap(self, phase, x, y):
        # anywhere that misses the panel closes it. The panel's own rect
        # is a later sibling, so a tap on it never reaches this.
        if phase == surfer.TOUCH_UP:
            self.want_close = True

    def close_specimen(self):
        self.want_close = True

    def show_specimen(self, name):
        ch = surfer.emoji(name)
        self.spec_title_text = '%s   surfer.emoji("%s")   U+%04X' % (
            ch, name, ord(ch))
        self.spec_title.set_text(self.spec_title_text)
        for g in self.spec_grids:
            g.set_row(0, "A" + ch + "A")
        for lab in self.spec_labels:
            lab.set_text("A" + ch + "A")
        # fronted, so it is over the sheet even though the sheet's cells
        # were added after it on a later fill()
        self.pop.detach()
        self.ui.add(self.pop)
        self.pop.hidden = False
        self.pop_open = True

    # A tap ASKS and frame() acts — every handler here would otherwise
    # rebuild labels from inside surfer's own touch dispatch, which is
    # walking the tree it would be changing. The launcher's rule.
    def tapper(self, i):
        def hit(phase, x, y):
            if phase == surfer.TOUCH_UP:
                self.want_pick = i
        return hit

    def turn(self, d):
        self.want_page = self.page + d

    def query(self):
        return self.q.text.strip().lower()

    def fill(self):
        """Draw the current page of the current filter."""
        per = COLS * ROWS
        pages = max(1, (len(self.shown) + per - 1) // per)
        if self.page >= pages:
            self.page = pages - 1
        if self.page < 0:
            self.page = 0
        start = self.page * per
        for i, (g, pic, nm) in enumerate(self.cells):
            k = start + i
            if k < len(self.shown):
                name = self.shown[k]
                pic.set_text(surfer.emoji(name))
                # the names are long and the cell is 78px; the label
                # ellipsizes rather than running into its neighbour
                nm.set_text(name)
                g.hidden = False
            else:
                g.hidden = True
        self.count.set_text("%d of %d   page %d/%d"
                            % (len(self.shown), len(self.names),
                               self.page + 1, pages))

    def console(self):
        """A few lines of ordinary console text with emoji in them."""
        e = surfer.emoji
        self.grid.set_row(0, " $ make test")
        self.grid.set_row(1, " %s 479 checks, 0 failures  %s"
                          % (e("check"), e("rocket")))
        self.grid.set_row(2, " %s 2 warnings   %s cpu 41%%   %s 12:04"
                          % (e("warning"), e("fire"), e("alarm_clock")))
        self.grid.set_row(3, " %s%s%s ...and plain text still lines up."
                          % (e("red_circle"), e("yellow_circle"),
                             e("green_circle")))

    def frame(self):
        # A TEXTINPUT HAS NO KEYBOARD OF ITS OWN. It draws text and a
        # caret and nothing else, so the app has to hand it what
        # surfer.keys() reports — atlas and midicontrol both do exactly
        # this. Without it the field looks perfectly normal, holds focus,
        # shows a caret, and cannot be typed into, which is how it
        # shipped for about an hour.
        #
        # ^Q and ^Tab never arrive here: ui.tick() takes the hotkeys out
        # of the queue before the app's frame runs.
        for kind, text, shift in surfer.keys():
            if self.pop_open:
                # a key while the specimen is up closes it rather than
                # typing into a box behind a panel — the same reason the
                # scrim swallows taps
                self.want_close = True
                continue
            if kind == surfer.KEY_ENTER:
                continue        # the filter is live; there is nothing to submit
            self.q.key((kind, text, shift))

        # the box is then POLLED rather than driving a callback:
        # refiltering per keystroke is what makes it feel like a filter
        # instead of a form
        q = self.q.text
        if q != self.last_q:
            self.last_q = q
            n = self.query()
            self.shown = [x for x in self.names if n in x] if n else list(self.names)
            self.page = 0
            self.fill()

        p = self.want_page
        if p is not None:
            self.want_page = None
            self.page = p
            self.fill()

        i = self.want_pick
        if i is not None:
            self.want_pick = None
            per = COLS * ROWS
            k = self.page * per + i
            if k < len(self.shown):
                name = self.shown[k]
                self.picked = name
                self.pick_text = ('%s  surfer.emoji("%s")   ord %d'
                                  % (surfer.emoji(name), name,
                                     ord(surfer.emoji(name))))
                self.pick.set_text(self.pick_text)
                self.show_specimen(name)

        if self.want_close:
            self.want_close = False
            self.pop.hidden = True
            self.pop_open = False
        return True


if __name__ == "__main__":
    surfer.init(W, ui.H)

Emoji().present()
