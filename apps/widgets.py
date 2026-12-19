# Every widget surfer's MicroPython API exposes, on FIVE TABS, each with
# a live readout of what it reports. It is a specimen sheet and a manual
# test at once: if a widget stops reporting, the number under it stops
# moving. Run from repl mode: import widgets
#
# It was one screen, and one screen was full — twelve cards tiled edge to
# edge with the colorpicker left out entirely because there was nowhere
# to put it. A sheet that cannot show a widget is not a sheet, so this
# uses the tabs widget it is also demonstrating: five pages, each laid
# out for what is on it rather than for what fits.
import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BG = surfer.rgb(16, 18, 24)
CARD = surfer.rgb(28, 32, 42)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(140, 148, 166)
VAL = surfer.rgb(120, 200, 255)
ACC = surfer.rgb(90, 230, 130)

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

# the tab strip and the page under it
TAB_X, TAB_Y = F(12), F(52)
TAB_W, TAB_H = W - 2 * TAB_X, F(38)
PAGE_W, PAGE_H = TAB_W, H - TAB_Y - TAB_H - F(8)
TABS = ("Buttons & Tabs", "Knobs & Sliders", "Scrollers", "Text", "Other")


class Widgets(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, BG))

        root.add(surfer.label("surfer widgets", F(20), F(8), INK, FONT_BIG))
        root.add(surfer.label("tap, drag and toggle - each readout is what the "
                              "widget's callback reported",
                              F(230), F(22), DIM, FONT_SMALL))

        # The page background is what the current tab is drawn in, so the tab
        # joins its page instead of sitting near it.
        tabs = surfer.tabs(TAB_X, TAB_Y, TAB_W, TAB_H + PAGE_H, TABS, TAB_H,
                           BG, surfer.rgb(24, 27, 35))
        root.add(tabs)
        pages = [tabs.page(i) for i in range(len(TABS))]

        def card(page, x, y, w, h, title):
            """A titled panel on one page. Coordinates are the PAGE's, which
            is what makes a tab worth having: every page starts at 0, 0 and
            none of them has to know what the others chose."""
            page.add(surfer.rect(x, y, w, h, CARD))
            page.add(surfer.label(title, x + F(12), y + F(8), ACC, FONT_MID))

        def readout(page, x, y, text):
            lbl = surfer.label(text, x, y, VAL, FONT_SMALL)
            page.add(lbl)
            return lbl

        # ================================================= 1. buttons & tabs
        p = pages[0]

        # ---------------------------------------------------------- button
        # surfer.button(x, y, w, h, label) — fires on release, callback gets
        # True (there is no value to report), and .label is settable.
        card(p, F(12), F(12), F(320), F(190), "button")
        presses = [0]
        b_out = readout(p, F(32), F(168), "presses: 0")

        def bumped(_v):
            presses[0] += 1
            b_out.set_text("presses: %d" % presses[0])
        b1 = surfer.button(F(32), F(52), F(132), F(44), "press me")
        b1.callback = bumped
        p.add(b1)

        def reset(_v):
            presses[0] = 0
            b_out.set_text("presses: 0")
        b2 = surfer.button(F(176), F(52), F(132), F(44), "reset")
        b2.callback = reset
        p.add(b2)

        # the label is live: this one renames itself as you press it
        b3 = surfer.button(F(32), F(108), F(276), F(48), "relabel me")
        names = ["relabel me", "again", "once more", "back to start"]
        which = [0]                # MicroPython functions take no attributes

        def relabel(_v):
            which[0] = (which[0] + 1) % len(names)
            b3.label = names[which[0]]
        b3.callback = relabel
        p.add(b3)

        # -------------------------------------------------------- checkbox
        # surfer.checkbox(x, y) — 28px, callback gets a bool.
        card(p, F(348), F(12), F(260), F(190), "checkbox")
        boxes = []
        c_out = readout(p, F(368), F(168), "state: 0 0 0")

        def toggled(_v):
            c_out.set_text("state: " + " ".join("1" if c.value else "0"
                                                for c in boxes))
        for i, name in enumerate(("filter", "reverb", "chorus")):
            cy = F(52) + i * F(36)
            cb = surfer.checkbox(F(368), cy)
            cb.callback = toggled
            p.add(cb)
            # the box is fixed art, so its name sits beside the BOX and
            # on its middle, wherever the face's size moved the line
            lb = surfer.label(name, F(368) + 40, cy, INK, FONT_SMALL)
            lb.y_pos = cy + 15 - lb.h // 2
            p.add(lb)
            boxes.append(cb)
        boxes[1].value = True                 # set_value does NOT fire the cb
        toggled(None)                         # ...so publish it ourselves

        # ------------------------------------------------------------- tabs
        # The only widget that is a CONTAINER: a strip of buttons with a page
        # behind each, and surfer does the hiding. `t.page(i)` is a group to
        # fill — nothing here ever touches `hidden`, which is the point of it
        # being a widget (settings is the app that asked for it).
        #
        # These are tabs INSIDE a tab, which is not a stunt: it is the check
        # that the strip's handler belongs to the strip and not to the page,
        # or the outer page would change every time you tapped an inner one.
        card(p, F(624), F(12), F(344), F(190), "tabs")
        p.add(surfer.label("the current tab is drawn in its PAGE's colour",
                           F(644), F(40), DIM, FONT_SMALL))
        inner = surfer.tabs(F(644), F(62), F(300), F(100),
                            ("one", "two", "three"), F(30),
                            CARD, surfer.rgb(20, 23, 30))
        p.add(inner)
        for i, col in enumerate((surfer.rgb(90, 230, 130), surfer.rgb(255, 176, 30),
                                 surfer.rgb(120, 200, 255))):
            pg = inner.page(i)
            pg.add(surfer.rect(F(8), F(8), F(284), F(46), col))
            pg.add(surfer.label("page %d" % (i + 1), F(12), F(12), BG,
                                FONT_SMALL))
        tab_out = readout(p, F(644), F(168), "page 1")
        inner.callback = lambda i: tab_out.set_text("page %d" % (i + 1))

        p.add(surfer.label("a tab's page is a group: fill it and forget it. "
                           "h is the WHOLE height, strip included.",
                           F(12), F(214), DIM, FONT_SMALL))

        # =============================================== 2. knobs & sliders
        p = pages[1]

        # ------------------------------------------------------------ knob
        # surfer.knob(x, y, size) — value is a float 0..1; the size only
        # picks a style, anything under 52 gets the 40px art. `.color` is a
        # TINT over A8 art, so a panel can be any colour it likes for free.
        card(p, F(12), F(12), F(300), F(250), "knob")
        k_out = readout(p, F(32), F(226),
                        "big 0.50   small 0.50   tinted 0.30")

        def knob_moved(_v):
            k_out.set_text("big %.2f   small %.2f   tinted %.2f"
                           % (kb.value, ks.value, kt.value))
        kb = surfer.knob(F(40), F(56), 64)
        kb.callback = knob_moved
        p.add(kb)
        p.add(surfer.label("64px", F(48), F(126), DIM, FONT_SMALL))
        ks = surfer.knob(F(140), F(68), 40)
        ks.callback = knob_moved
        p.add(ks)
        p.add(surfer.label("40px", F(146), F(126), DIM, FONT_SMALL))
        kt = surfer.knob(F(212), F(56), 64)
        kt.color = surfer.rgb(255, 140, 60)
        kt.callback = knob_moved
        p.add(kt)
        p.add(surfer.label(".color", F(224), F(126), DIM, FONT_SMALL))
        kb.value = 0.5
        ks.value = 0.5
        kt.value = 0.3

        # ------------------------------------------------- vertical sliders
        # surfer.slider(x, y, w, h) — the SHAPE says everything: w > h is a
        # horizontal one, and a cross-axis narrower than the full fader cap
        # (30px) is the COMPACT one, a thin bar with a small handle riding
        # across it. Value is a float 0..1 either way.
        card(p, F(328), F(12), F(300), F(250), "slider (vertical)")
        s_out = readout(p, F(348), F(226), "0.75  0.25  0.50  0.90")
        verts = []

        def slider_moved(_v):
            s_out.set_text("  ".join("%.2f" % s.value for s in verts))
        green, pink = surfer.rgb(90, 230, 130), surfer.rgb(255, 96, 140)
        for i, (x, w, col) in enumerate(((F(352), F(48), None),
                                         (F(412), F(48), green),
                                         (F(484), F(24), None),
                                         (F(520), F(24), pink))):
            s = surfer.slider(x, F(56), w, F(140))
            if col:
                s.color = col
            s.callback = slider_moved
            p.add(s)
            verts.append(s)
        for v, val in zip(verts, (0.75, 0.25, 0.50, 0.90)):
            v.value = val
        p.add(surfer.label("48px: the full fader", F(352), F(202), DIM,
                           FONT_SMALL))
        p.add(surfer.label("24px: compact", F(484), F(202), DIM, FONT_SMALL))
        slider_moved(None)

        # ----------------------------------------------- horizontal sliders
        # The same widget lying down — WIDER THAN TALL is the whole of the
        # decision, and the art is a separate bake rather than the vertical
        # one rotated at runtime (surfer bakes; it does not rasterise).
        card(p, F(644), F(12), F(324), F(250), "slider (horizontal)")
        h_out = readout(p, F(664), F(226), "0.30  0.60  0.85")
        horis = []

        def hslider_moved(_v):
            h_out.set_text("  ".join("%.2f" % s.value for s in horis))
        # 24 is the FLOOR for a horizontal compact one, not a taste: the
        # widget refuses a cross-axis shorter than its cap, and the compact
        # cap lying down is 24 tall. 22 raised "slider create failed".
        blue, amber = surfer.rgb(120, 200, 255), surfer.rgb(255, 176, 30)
        for i, (y, h, col) in enumerate(((F(56), F(44), None),
                                         (F(112), F(44), blue),
                                         (F(168), F(24), amber))):
            s = surfer.slider(F(664), y, F(280), h)
            if col:
                s.color = col
            s.callback = hslider_moved
            p.add(s)
            horis.append(s)
        for s, val in zip(horis, (0.30, 0.60, 0.85)):
            s.value = val
        p.add(surfer.label("44px tall: the full cap", F(664), F(100), DIM,
                           FONT_SMALL))
        p.add(surfer.label("24px: compact, same widget", F(664), F(196), DIM,
                           FONT_SMALL))
        hslider_moved(None)

        p.add(surfer.label("every one of these is A8 art with a TINT, so a "
                           "colour costs no second asset",
                           F(12), F(274), DIM, FONT_SMALL))

        # ===================================================== 3. scrollers
        p = pages[2]

        # -------------------------------------- scrollview + scrollbar (v)
        # The canonical pair: the scrollview owns the content, the bar owns
        # nothing and is told the range in whatever unit suits the caller —
        # pixels here. Both directions are wired, because the content can
        # also be dragged directly.
        card(p, F(12), F(12), F(460), F(300),
             "scrollview + scrollbar (vertical)")
        sv = surfer.scrollview(F(32), F(52), F(380), F(220))
        p.add(sv)
        ROWH = F(22)
        rows = 30
        for i in range(rows):
            sv.add(surfer.rect(0, i * ROWH, F(364), ROWH - F(2),
                               surfer.rgb(38, 44, 58) if i % 2 else
                               surfer.rgb(46, 52, 68)))
            sv.add(surfer.label("row %d" % i, F(10), i * ROWH + F(5), INK,
                                FONT_SMALL))
        vbar = surfer.scrollbar(F(424), F(52), F(220))
        p.add(vbar)
        vbar.set_range(rows * ROWH, F(220), 0)
        vbar.callback = lambda pos: sv.scroll_to(0, int(pos))
        v_out = readout(p, F(32), F(280), "offset: 0 px")

        # ------------------------------------------- scrollbar (horizontal)
        # Same widget, wider than tall. Here the unit is "columns of a
        # strip", to make the point that the bar never learns what it
        # scrolls — it reports a position in the range it was given.
        card(p, F(488), F(12), F(480), F(300), "scrollbar (horizontal)")
        strip = surfer.scrollview(F(508), F(52), F(440),
                                  F(120))   # clips, so it can pan
        p.add(strip)
        COLS = 40
        CW = F(30)                  # a column's pitch
        for i in range(COLS):
            strip.add(surfer.rect(i * CW, 0, F(26), F(116),
                                  surfer.rgb(40 + i * 4 % 140, 60, 120)))
            strip.add(surfer.label("%d" % i, i * CW + F(6), F(50), INK,
                                   FONT_SMALL))
        hbar = surfer.scrollbar(F(508), F(184), F(440), False)
        p.add(hbar)
        hbar.set_range(COLS * CW, F(440), 0)
        hbar.callback = lambda pos: strip.scroll_to(int(pos), 0)
        h_bar_out = readout(p, F(508), F(214), "column 0 of 40")
        p.add(surfer.label("a bar is OPT-IN and costs a repaint per moved "
                           "thumb - see CLAUDE.md, Scrollbars",
                           F(508), F(240), DIM,
                           FONT_SMALL))

        # ========================================================== 4. text
        p = pages[3]

        # ------------------------------------------------------- textinput
        # surfer.textinput(x, y, w, color, font) draws the TEXT only - no box,
        # no border, no keyboard - so a field is a rect with one of these on
        # top. Taps place the caret; keys arrive through .key(), one event at
        # a time, and it says whether it took them.
        card(p, F(12), F(12), F(470), F(200), "textinput")
        p.add(surfer.rect(F(32), F(56), F(430), F(34), surfer.rgb(18, 20, 26)))
        field = surfer.textinput(F(38), F(62), F(418), INK, FONT_MID)
        field.text = "type here"
        p.add(field)
        t_out = readout(p, F(32), F(100), "9 chars, caret 9")
        p.add(surfer.label("tap to place the caret; the app hands it keys",
                           F(32), F(124), DIM, FONT_SMALL))

        # ...and the same widget with a MASK, which is how a password field
        # is spelled: the buffer is untouched, only the drawing changes.
        p.add(surfer.rect(F(32), F(150), F(430), F(34), surfer.rgb(18, 20,
                                                                   26)))
        secret = surfer.textinput(F(38), F(156), F(418), INK, FONT_MID)
        secret.text = "hunter2"
        secret.mask = "*"
        p.add(secret)
        p.add(surfer.label(".mask = '*'", F(340), F(128), DIM, FONT_SMALL))

        # ----------------------------------------------------------- label
        # Not interactive, but part of the widget set: text is a node, drawn
        # from a named built-in face. The house four are a PREFERENCE
        # (ui.FONT_*), so this page says which is which rather than naming a
        # face that may have been changed in settings.
        card(p, F(498), F(12), F(470), F(200), "label")
        p.add(surfer.label("small - ui.FONT_SMALL", F(518), F(52), INK,
                           FONT_SMALL))
        p.add(surfer.label("body - ui.FONT_MID", F(518), F(78), INK, FONT_MID))
        p.add(surfer.label("title - ui.FONT_BIG", F(518), F(110), INK,
                           FONT_BIG))
        p.add(surfer.label("a label knows its own width once built (n.w), "
                           "which is how", F(518), F(152), DIM, FONT_SMALL))
        p.add(surfer.label("everything here is centred - never by counting "
                           "characters", F(518), F(172), DIM, FONT_SMALL))

        # ========================================================= 5. other
        p = pages[4]

        # -------------------------------------------------------- dropdown
        # surfer.dropdown(x, y, w, items) — callback gets the index. The
        # popup and its scrim attach to the SCREEN root, not to this app's
        # group, so they float above everything while open — including above
        # the tab page they were opened from.
        card(p, F(12), F(12), F(300), F(190), "dropdown")
        waves = ["sine", "square", "saw", "triangle", "noise", "pulse"]
        d_out = readout(p, F(32), F(160), "selected: 0  sine")

        def picked(idx):
            d_out.set_text("selected: %d  %s" % (idx, waves[idx]))
        dd = surfer.dropdown(F(32), F(56), F(260), waves)
        dd.callback = picked
        p.add(dd)
        p.add(surfer.label("popup attaches to the screen root", F(32), F(108),
                           DIM,
                           FONT_SMALL))

        # --------------------------------------------------------------- led
        # surfer.led(x, y, color) is the only widget with no callback: a lamp
        # is an output. .value takes True/False or a brightness, and .color is
        # settable because the art is A8 — a retint, not new pixels.
        card(p, F(328), F(12), F(300), F(190), "led")
        for i in range(5):
            l = surfer.led(F(348), F(52) + i * F(22), surfer.rgb(255, 46, 32))
            p.add(l)
            l.value = i / 4.0
        p.add(surfer.label("a LEVEL, not a bool", F(376), F(56), DIM,
                           FONT_SMALL))
        p.add(surfer.label("so a blink can fade", F(376), F(100), DIM,
                           FONT_SMALL))
        for i, c in enumerate(((255, 46, 32), (255, 176, 30), (70, 240, 120),
                               (90, 170, 255))):
            l = surfer.led(F(348) + i * F(26), F(166), surfer.rgb(*c))
            p.add(l)
            l.value = True
        blink = surfer.led(F(500), F(166), surfer.rgb(255, 46, 32))
        p.add(blink)
        p.add(surfer.label("blink", F(526), F(170), DIM, FONT_SMALL))

        # ---------------------------------------------------------- selector
        # A knob with detents: .value is an INDEX. Drag snaps as it goes, and
        # a TAP advances one position — how you nudge a mode switch by finger.
        # The tint matters more here than anywhere: the art is a PALE chrome
        # by default, which vanishes on a light panel (tb303 found that).
        card(p, F(644), F(12), F(324), F(190), "selector")
        sel = surfer.selector(F(664), F(52), 4)
        p.add(sel)
        sel2 = surfer.selector(F(740), F(52), 4)
        sel2.color = surfer.rgb(96, 94, 96)
        p.add(sel2)
        p.add(surfer.label("default", F(668), F(122), DIM, FONT_SMALL))
        p.add(surfer.label(".color", F(748), F(122), DIM, FONT_SMALL))
        sel_out = readout(p, F(664), F(160), "position 0 of 4")
        sel.callback = lambda i: sel_out.set_text("position %d of 4" % i)
        sel2.callback = lambda i: sel_out.set_text("position %d of 4" % i)

        # ------------------------------------------------------ colorpicker
        # The one widget whose art CANNOT be baked: the square's colours
        # depend on the hue the strip beside it is on, so it is drawn into an
        # image when the hue moves. .value is a packed surfer colour, in and
        # out — the same number surfer.rgb() returns.
        card(p, F(12), F(214), F(460), F(210), "colorpicker")
        cp = surfer.colorpicker(F(32), F(254), F(150))
        p.add(cp)
        swatch = surfer.rect(F(240), F(254), F(210), F(120),
                             surfer.rgb(120, 200, 255))
        p.add(swatch)
        cp_out = readout(p, F(240), F(384), "0x...")

        def coloured(c):
            swatch.set_color(c)
            cp_out.set_text("0x%04x" % c)
        cp.callback = coloured
        cp.value = surfer.rgb(120, 200, 255)
        cp_out.set_text("0x%04x" % surfer.rgb(120, 200, 255))

        # ------------------------------------------------------------ radio
        # One of N, and the checkbox's sibling: a checkbox answers yes/no
        # about itself, a radio answers "which one" for a group. Both axes,
        # because a settings panel wants a column and a strip wants a row.
        card(p, F(498), F(214), F(470), F(210), "radio")
        rv = surfer.radio(F(518), F(254), ("Automatically", "When scrolling",
                                     "Always"))
        p.add(rv)
        rh = surfer.radio(F(518), F(356), ("AMY out", "Audio in"), False)
        p.add(rh)
        r_out = readout(p, F(518), F(392), "column 0   row 0")

        def r_show(_i=None):
            r_out.set_text("column %d   row %d" % (rv.value, rh.value))
        rv.callback = r_show
        rh.callback = r_show
        p.add(surfer.label("vertical is the default; False lays it out in a "
                           "row", F(750), F(258), DIM, FONT_SMALL))

        p.add(surfer.label("that is every widget the surfer module exposes.",
                           F(498), F(440), DIM, FONT_SMALL))
        p.add(surfer.label("if one stops reporting, the number under it "
                           "stops moving - which is", F(498), F(460), DIM,
                           FONT_SMALL))
        p.add(surfer.label("what makes this a manual test and not a poster.",
                           F(498), F(480), DIM, FONT_SMALL))

        # a scrollview can also be dragged DIRECTLY, so each bar polls its
        # view once a frame to stay in step — the same loop the console and
        # the editor run, and the reason the bar reports rather than owns

        # what the frame loop needs to keep hold of: the widgets it
        # polls, and the readouts it writes into
        self.field = field
        self.blink = blink
        self.t_out = t_out
        self.sv, self.vbar, self.v_out = sv, vbar, v_out
        self.strip, self.hbar, self.h_bar_out = strip, hbar, h_bar_out
        self.cols, self.cw = COLS, CW
        self.tick = 0
        self.voff = self.hoff = -1
        # surfer nodes cannot be walked from Python, so the app says what
        # it drew — the same answer taskbar.layout() gives.
        self.ui.view = {"tabs": tabs, "names": TABS, "pages": pages}

    def activate(self):
        self.field.focus(True)

    def deactivate(self):
        self.field.focus(False)

    def frame(self):
        # the lamp fades rather than flashes: a level, not a bool
        self.tick = (self.tick + 1) % 60
        self.blink.value = abs(30 - self.tick) / 30.0
        # keys reach an app only while it is the one on screen (tulip
        # feeds the REPL otherwise), so reading the queue here is safe
        for k in surfer.keys():
            if self.field.key(k):
                self.t_out.set_text("%d chars, caret %d"
                               % (len(self.field.text), self.field.caret))
        off = self.sv.scroll_offset()[1]
        if off != self.voff:
            self.voff = off
            self.vbar.value = off
            self.v_out.set_text("offset: %d px" % off)
        hoff = self.strip.scroll_offset()[0]
        if hoff != self.hoff:
            self.hoff = hoff
            self.hbar.value = hoff
            self.h_bar_out.set_text("column %d of %d" % (hoff // self.cw,
                                                     self.cols))
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Widgets().present()
if __name__ == "__main__":
    ui.run_standalone()
