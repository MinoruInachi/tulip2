# Every widget surfer's MicroPython API exposes, on one screen, each with
# a live readout of what it reports. It is a specimen sheet and a manual
# test at once: if a widget stops reporting, the number under it stops
# moving. Run from repl mode: import widgets
import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

BG = surfer.rgb(16, 18, 24)
CARD = surfer.rgb(28, 32, 42)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(140, 148, 166)
VAL = surfer.rgb(120, 200, 255)
ACC = surfer.rgb(90, 230, 130)

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG


def main():
    scr = ui.UIScreen("widgets")
    root = scr
    root.add(surfer.rect(0, 0, W, H, BG))

    root.add(surfer.label("surfer widgets", 24, 12, INK, FONT_BIG))
    root.add(surfer.label("tap, drag and toggle - each readout is what the "
                          "widget's callback reported",
                          24, 44, DIM, FONT_SMALL))

    def card(x, y, w, h, title):
        """A titled panel. Returns nothing - callers place by absolute
        coords, which keeps the layout readable as one table."""
        root.add(surfer.rect(x, y, w, h, CARD))
        root.add(surfer.label(title, x + 12, y + 8, ACC, FONT_MID))

    def readout(x, y, text):
        lbl = surfer.label(text, x, y, VAL, FONT_SMALL)
        root.add(lbl)
        return lbl

    # ---------------------------------------------------------- button
    # surfer.button(x, y, w, h, label) — fires on release, callback gets
    # True (there is no value to report), and .label is settable.
    card(24, 66, 300, 172, "button")
    presses = [0]
    b_out = readout(44, 206, "presses: 0")

    def bumped(_v):
        presses[0] += 1
        b_out.set_text("presses: %d" % presses[0])
    b1 = surfer.button(44, 104, 124, 40, "press me")
    b1.callback = bumped
    root.add(b1)

    def reset(_v):
        presses[0] = 0
        b_out.set_text("presses: 0")
    b2 = surfer.button(180, 104, 124, 40, "reset")
    b2.callback = reset
    root.add(b2)

    # the label is live: this one renames itself as you press it
    b3 = surfer.button(44, 154, 260, 44, "relabel me")
    names = ["relabel me", "again", "once more", "back to start"]
    which = [0]                # MicroPython functions take no attributes

    def relabel(_v):
        which[0] = (which[0] + 1) % len(names)
        b3.label = names[which[0]]
    b3.callback = relabel
    root.add(b3)

    # -------------------------------------------------------- checkbox
    # surfer.checkbox(x, y) — 28px, callback gets a bool.
    card(340, 66, 220, 172, "checkbox")
    boxes = []
    c_out = readout(360, 206, "state: 0 0 0")

    def toggled(_v):
        c_out.set_text("state: " + " ".join("1" if c.value else "0"
                                            for c in boxes))
    for i, name in enumerate(("filter", "reverb", "chorus")):
        cb = surfer.checkbox(360, 104 + i * 32)
        cb.callback = toggled
        root.add(cb)
        root.add(surfer.label(name, 398, 111 + i * 32, INK, FONT_SMALL))
        boxes.append(cb)
    boxes[1].value = True                 # set_value does NOT fire the cb
    toggled(None)                         # ...so publish it ourselves

    # -------------------------------------------------------- dropdown
    # surfer.dropdown(x, y, w, items) — callback gets the index. The
    # popup and its scrim attach to the SCREEN root, not to this app's
    # group, so they float above everything while open.
    card(576, 66, 300, 172, "dropdown")
    waves = ["sine", "square", "saw", "triangle", "noise", "pulse"]
    d_out = readout(596, 206, "selected: 0  sine")

    def picked(idx):
        d_out.set_text("selected: %d  %s" % (idx, waves[idx]))
    dd = surfer.dropdown(596, 108, 260, waves)
    dd.callback = picked
    root.add(dd)
    root.add(surfer.label("popup attaches to the screen root",
                          596, 160, DIM, FONT_SMALL))

    # ------------------------------------------------------------ knob
    # surfer.knob(x, y, size) — value is a float 0..1; the third arg only
    # picks a style, anything under 52 gets the 40px art.
    card(24, 246, 300, 190, "knob")
    k_out = readout(44, 404, "big 0.50   small 0.50")

    def knob_moved(_v):
        k_out.set_text("big %.2f   small %.2f" % (kb.value, ks.value))
    kb = surfer.knob(56, 290, 64)
    kb.callback = knob_moved
    root.add(kb)
    root.add(surfer.label("64px", 64, 360, DIM, FONT_SMALL))
    ks = surfer.knob(180, 302, 40)
    ks.callback = knob_moved
    root.add(ks)
    root.add(surfer.label("40px", 186, 360, DIM, FONT_SMALL))
    kb.value = 0.5
    ks.value = 0.5

    # ---------------------------------------------------------- slider
    # surfer.slider(x, y, w, h) — the SHAPE says everything: w > h is a
    # horizontal one, and a cross-axis narrower than the full fader cap
    # (30px) is the COMPACT one, a thin bar with a small handle riding
    # across it. Value is a float 0..1 either way. The two on the right
    # are 24px across against the mixer fader's 48.
    card(340, 246, 220, 190, "slider")
    s_out = readout(360, 404, "0.75  0.25  0.50  0.90")

    def slider_moved(_v):
        s_out.set_text("%.2f  %.2f  %.2f  %.2f"
                       % (s1.value, s2.value, s3.value, s4.value))
    s1 = surfer.slider(366, 286, 48, 108)
    s1.callback = slider_moved
    root.add(s1)
    s2 = surfer.slider(426, 286, 48, 108)
    s2.callback = slider_moved
    root.add(s2)
    s3 = surfer.slider(500, 286, 24, 108)
    s3.callback = slider_moved
    root.add(s3)
    s4 = surfer.slider(534, 286, 24, 108)
    s4.callback = slider_moved
    root.add(s4)
    s1.value = 0.75
    s2.value = 0.25
    s3.value = 0.50
    s4.value = 0.90
    root.add(surfer.label("48px", 372, 420, DIM, FONT_SMALL))
    root.add(surfer.label("24px", 502, 420, DIM, FONT_SMALL))

    # -------------------------------------- scrollview + scrollbar (v)
    # The canonical pair: the scrollview owns the content, the bar owns
    # nothing and is told the range in whatever unit suits the caller —
    # pixels here. Both directions are wired, because the content can
    # also be dragged directly.
    card(576, 246, 300, 190, "scrollview + scrollbar")
    sv = surfer.scrollview(596, 286, 232, 116)
    root.add(sv)
    ROWH = 22
    rows = 18
    for i in range(rows):
        sv.add(surfer.rect(0, i * ROWH, 216, ROWH - 2,
                           surfer.rgb(38, 44, 58) if i % 2 else
                           surfer.rgb(46, 52, 68)))
        sv.add(surfer.label("row %d" % i, 10, i * ROWH + 5, INK, FONT_SMALL))
    vbar = surfer.scrollbar(838, 286, 116)
    root.add(vbar)
    total = rows * ROWH
    vbar.set_range(total, 116, 0)
    vbar.callback = lambda pos: sv.scroll_to(0, int(pos))
    v_out = readout(596, 408, "offset: 0 px")

    # ------------------------------------------- scrollbar (horizontal)
    # Same widget, vertical=False. Here the unit is "columns of a strip",
    # to make the point that the bar never learns what it scrolls.
    card(24, 444, 400, 110, "scrollbar (horizontal)")
    strip = surfer.scrollview(48, 478, 352, 34)   # clips, so it can pan
    root.add(strip)
    COLS = 40
    for i in range(COLS):
        strip.add(surfer.rect(i * 30, 0, 26, 30,
                              surfer.rgb(40 + i * 4 % 140, 60, 120)))
        strip.add(surfer.label("%d" % i, i * 30 + 6, 8, INK, FONT_SMALL))
    h_out = readout(48, 538, "column 0 of 40")
    hbar = surfer.scrollbar(48, 520, 352, False)
    root.add(hbar)
    hbar.set_range(COLS * 30, 352, 0)

    hbar.callback = lambda pos: strip.scroll_to(int(pos), 0)

    # ------------------------------------------------------- textinput
    # surfer.textinput(x, y, w, color, font) draws the TEXT only - no box,
    # no border, no keyboard - so a field is a rect with one of these on
    # top. Taps place the caret; keys arrive through .key(), one event at
    # a time, and it says whether it took them.
    card(436, 444, 240, 110, "textinput")
    root.add(surfer.rect(452, 480, 208, 26, surfer.rgb(18, 20, 26)))
    field = surfer.textinput(457, 485, 198, INK, FONT_MID)
    field.text = "type here"
    root.add(field)
    t_out = readout(452, 516, "9 chars, caret 9")
    root.add(surfer.label("tap to place the caret", 452, 536, DIM, FONT_SMALL))

    # ----------------------------------------------------------- label
    # Not interactive, but part of the widget set: text is a node, drawn
    # from a named built-in face.
    card(688, 444, 188, 110, "label")
    root.add(surfer.label("small", 704, 476, INK, FONT_SMALL))
    root.add(surfer.label("body", 704, 496, INK, FONT_MID))
    root.add(surfer.label("title", 704, 520, INK, FONT_BIG))

    # --------------------------------------------------------------- led
    # surfer.led(x, y, color) is the only widget with no callback: a lamp
    # is an output. .value takes True/False or a brightness, and .color is
    # settable because the art is A8 — a retint, not new pixels.
    card(884, 246, 124, 190, "led")
    ramp = []
    for i in range(5):
        l = surfer.led(900, 286 + i * 22, surfer.rgb(255, 46, 32))
        root.add(l)
        l.value = i / 4.0
        ramp.append(l)
    root.add(surfer.label("level", 926, 290, DIM, FONT_SMALL))
    root.add(surfer.label("0..1", 926, 334, DIM, FONT_SMALL))
    for i, c in enumerate(((255, 46, 32), (255, 176, 30), (70, 240, 120),
                           (90, 170, 255))):
        l = surfer.led(900 + i * 26, 400, surfer.rgb(*c))
        root.add(l)
        l.value = True
    blink = surfer.led(900, 424, surfer.rgb(255, 46, 32))
    root.add(blink)
    root.add(surfer.label("blink", 926, 428, DIM, FONT_SMALL))

    # ---------------------------------------------------------- selector
    # A knob with detents: .value is an INDEX. Drag snaps as it goes, and
    # a TAP advances one position — how you nudge a mode switch by finger.
    card(884, 444, 124, 100, "selector")
    sel = surfer.selector(896, 470, 4)
    root.add(sel)
    sel_out = readout(892, 528, "position 0 of 4")
    sel.callback = lambda i: sel_out.set_text("position %d of 4" % i)

    # ------------------------------------------------------------- tabs
    # The only widget that is a CONTAINER: a strip of buttons with a page
    # behind each, and surfer does the hiding. `t.page(i)` is a group to
    # fill — nothing here ever touches `hidden`, which is the point of it
    # being a widget (settings is the app that asked for it).
    card(884, 66, 124, 172, "tabs")
    # the CARD's colour goes to the widget, so the current tab joins the
    # panel under it the way a tab should
    tabs = surfer.tabs(896, 96, 100, 120, ("A", "B"), 30, CARD, BG)
    root.add(tabs)
    for i, (name, col) in enumerate((("one", surfer.rgb(90, 230, 130)),
                                     ("two", surfer.rgb(255, 176, 30)))):
        pg = tabs.page(i)
        pg.add(surfer.rect(0, 8, 100, 40, col))
        pg.add(surfer.label(name, 8, 56, INK, FONT_SMALL))
    tab_out = readout(892, 220, "page A")
    tabs.callback = lambda i: tab_out.set_text("page %s" % "AB"[i])

    # a scrollview can also be dragged DIRECTLY, so each bar polls its
    # view once a frame to stay in step — the same loop the console and
    # the editor run, and the reason the bar reports rather than owns
    last = [-1, -1, 0]

    def _step(_s):
        # the lamp fades rather than flashes: a level, not a bool
        last[2] = (last[2] + 1) % 60
        blink.value = abs(30 - last[2]) / 30.0
        # keys reach an app only while it is the one on screen (tulip
        # feeds the REPL otherwise), so reading the queue here is safe
        for k in surfer.keys():
            if field.key(k):
                t_out.set_text("%d chars, caret %d"
                               % (len(field.text), field.caret))
        off = sv.scroll_offset()[1]
        if off != last[0]:
            last[0] = off
            vbar.value = off
            v_out.set_text("offset: %d px" % off)
        hoff = strip.scroll_offset()[0]
        if hoff != last[1]:
            last[1] = hoff
            hbar.value = hoff
            h_out.set_text("column %d of %d" % (hoff // 30, COLS))
        return True

    scr.frame_cb = _step
    scr.activate_cb = lambda _s: field.focus(True)
    scr.deactivate_cb = lambda _s: field.focus(False)
    scr.present()
    if __name__ == "__main__":
        ui.run_standalone()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
main()
