"""midicontrol — sixteen faders and sixteen knobs that send MIDI CC.

Thirty-two controls, each with its own controller number, its own MIDI
channel and its own colour, assigned by tapping the little readout above
or below it. Everything is kept in `data/midicontrol.py` and comes back
next boot (see appdata.py).

Two ways out for a message, and the checkbox chooses whether it takes
both. `midi.send` puts it on the WIRE — the UART on the P4, CoreMIDI on
the mac. "send to apps" adds `midi.inject`, which feeds the same bytes
in through amy's receive path, so every `midi.add` subscriber and AMY
itself see it exactly as if a controller on the desk had sent it. That
is what makes this a control surface for the machine it is running on
rather than only for whatever is plugged into it.

It does NOT mute on deactivate, and needs no hook to say so: a
backgrounded app's frame() never runs and its widgets get no touches, so
a control surface nobody is touching is already silent. Nothing is
sustaining that would have to be stopped — unlike voices, whose held
note would ring on.
"""
import surfer

import appdata
import midi
import ui

W, H = ui.W, ui.APP_H

N = 16                              # columns; 16 faders and 16 knobs
MARGIN = 16
PITCH = (W - 2 * MARGIN) // N       # 62 px of screen per column

# The LCD face. A DESIGNED bitmap terminal font rather than the house
# mono, and that is a layout decision rather than a taste one: the column
# pitch is fixed by 16 columns in 1024 px, so the readout has 48 px to
# say "CC127" in and the face has to fit the column — the column cannot
# grow to fit the face. mono16's cell is 10 px wide and five of them do
# not leave a bezel; bigblue12's is 8. (The tracker computes its layout
# FROM the house font because it can: a tracker's column widths are its
# own business. Here they are not.)
LCD_FONT = "bigblue12"
LCD = 48                            # the square readout, in px
LCD_CHARS = 5                       # "CC127" / "CH 16"

# vertical plan for one column, all of it inside APP_H
Y_SLIDER_LCD = 56
Y_SLIDER = 112
SLIDER_H = 270
Y_KNOB = 392
KNOB = 40
Y_KNOB_LCD = 440
Y_COLNUM = 496

# A fader is 56 of the column's 62, and that is a TOUCH number, not a
# drawing one: the widget clips its group to the size it is asked for, so
# the declared width IS the grab area. It was 24 (the compact slider's
# own width) and that measured 3.6 mm on the 169 dpi panel — half of
# Apple's 6.9 mm floor — with 38 px of dead gutter either side doing
# nothing. Reported from the bench as "often hard to grab", which is what
# a target that size feels like under a thumb even though it looked
# perfectly aimable in the SDL window at 110 dpi. The task bar's trap,
# again, and the compact slider's own note said so in millimetres.
#
# 56 px is 8.4 mm and leaves a 6 px gutter. Widening it also puts the
# FULL fader art back (surfer picks the compact art only below the
# full cap's 30 px), and that is the better half of the fix: the
# complaint was "I am not sure what the touch area is", and a thin bar in
# a wide invisible target cannot answer that. A fader you can see the
# width of tells you where to put your thumb. The 48 px track sits
# centred in the 56 — the widget keeps the art's own width and stretches
# only along its length — so what you see is a fader and what you hit is
# a little wider still.
SLIDER_W = 56

BG = surfer.rgb(14, 16, 21)
CARD = surfer.rgb(24, 28, 36)
INK = surfer.rgb(228, 232, 240)
DIM = surfer.rgb(126, 134, 152)
ACC = surfer.rgb(90, 230, 130)
LCD_BG = surfer.rgb(10, 26, 18)
LCD_INK = surfer.rgb(116, 236, 168)
PANEL_BG = surfer.rgb(34, 39, 50)
PANEL_EDGE = surfer.rgb(70, 78, 96)

# the edit window
PW, PH = 560, 410
PX, PY = (W - PW) // 2, (H - PH) // 2


def _hsv(h, s, v):
    """One colour off the wheel, as a packed surfer colour.

    Defaults are spread by column so the panel arrives looking like
    sixteen channels rather than one grey wall — and both controls in a
    column share a hue, so a column reads as a unit. They are bright on
    purpose: the art is A8 and the tint is a ceiling, so nothing can be
    lighter than the colour you pick and a dark one gives a dark knob."""
    i = int(h * 6) % 6
    f = h * 6 - int(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    r, g, b = ((v, t, p), (q, v, p), (p, v, t),
               (p, q, v), (t, p, v), (v, p, q))[i]
    return surfer.rgb(int(r * 255), int(g * 255), int(b * 255))


def _bank(base_cc):
    return [{"cc": base_cc + i, "chan": 1, "color": _hsv(i / N, 0.5, 1.0)}
            for i in range(N)]


def _defaults():
    """Faders on CC 1..16, knobs on CC 17..32, everything on channel 1 —
    no standard to honour, just a layout you can predict from the screen
    without opening anything."""
    return {"v": 1, "to_apps": False,
            "sliders": _bank(1), "knobs": _bank(17),
            "slider_v": [0.0] * N, "knob_v": [0.5] * N}


def _merge(saved):
    """Saved data over the defaults, key by key, so a file written by an
    older version still opens and a hand-edited one missing half its keys
    does not take the app down with it."""
    d = _defaults()
    if not isinstance(saved, dict):
        return d
    for k in ("to_apps",):
        if k in saved:
            d[k] = bool(saved[k])
    for bank in ("sliders", "knobs"):
        rows = saved.get(bank)
        if not isinstance(rows, list):
            continue
        for i in range(min(N, len(rows))):
            r = rows[i]
            if not isinstance(r, dict):
                continue
            for key, lo, hi in (("cc", 0, 127), ("chan", 1, 16)):
                if key in r:
                    try:
                        d[bank][i][key] = max(lo, min(hi, int(r[key])))
                    except (TypeError, ValueError):
                        pass
            if "color" in r:
                try:
                    d[bank][i]["color"] = int(r["color"])
                except (TypeError, ValueError):
                    pass
    for vals in ("slider_v", "knob_v"):
        rows = saved.get(vals)
        if not isinstance(rows, list):
            continue
        for i in range(min(N, len(rows))):
            try:
                d[vals][i] = max(0.0, min(1.0, float(rows[i])))
            except (TypeError, ValueError):
                pass
    return d


def main():
    state = _merge(appdata.load("midicontrol"))
    # surfer nodes cannot be walked from Python, so anything a test wants
    # to know has to be reported. `view` is this app's answer, the same
    # one taskbar.layout() and rally's _view give.
    view = {"sent": [], "controls": [], "edit": None}

    scr = ui.UIScreen("midicontrol",
                      deactivate=lambda _s: save(),
                      quit=lambda _s: save())
    scr.add(surfer.rect(0, 0, W, H, BG))

    font = LCD_FONT if LCD_FONT in surfer.fonts(True) else ui.FONT_MONO
    cell = surfer.font(font).cell_w

    # ------------------------------------------------------------ header
    scr.add(surfer.label("midi control", 20, 8, INK, ui.FONT_BIG))

    send_box = surfer.checkbox(560, 14)
    send_box.value = state["to_apps"]
    scr.add(send_box)
    scr.add(surfer.label("send to apps", 596, 18, INK, ui.FONT_MID))
    scr.add(surfer.label("...as if a controller had sent it",
                         596, 38, DIM, ui.FONT_SMALL))
    status = surfer.label("", 800, 18, ACC, ui.FONT_MID)
    scr.add(status)

    def toggled(on):
        state["to_apps"] = bool(on)
        save()
    send_box.callback = toggled

    # ------------------------------------------------------------ strips
    controls = []

    def lcd(x, y, cfg, target):
        """The little readout: a bezel, a screen, two lines of terminal
        type and a stripe of the control's own colour.

        The COLOUR IS A RECT, never the type. `set_color` guards on the
        node type and is a silent no-op on a label, so lettering built
        once can never change colour — the same trap rally documents. So
        the text stays LCD green forever and the stripe along the foot is
        what says which control this is.

        A group with a clip and the handler ON THE GROUP, not on the
        background rect: a hit walks up from the topmost node, so a
        handler under the labels would leave the two lines of text dead
        and only the gaps between them tappable."""
        g = surfer.group(x, y)
        g.set_clip(LCD, LCD)
        g.add(surfer.rect(0, 0, LCD, LCD, CARD))
        g.add(surfer.rect(3, 3, LCD - 6, LCD - 6, LCD_BG))
        tx = (LCD - LCD_CHARS * cell) // 2
        l1 = surfer.label("", tx, 9, LCD_INK, font)
        l2 = surfer.label("", tx, 24, LCD_INK, font)
        g.add(l1)
        g.add(l2)
        stripe = surfer.rect(6, LCD - 10, LCD - 12, 4, cfg["color"])
        g.add(stripe)

        down = [0, 0]

        def touch(phase, tx_, ty_):
            if phase == 0:
                down[0], down[1] = tx_, ty_
            elif phase == 2:
                dx, dy = tx_ - down[0], ty_ - down[1]
                if dx * dx + dy * dy <= 100:   # a tap, not a stray drag
                    open_edit(target)
        g.on_touch = touch
        scr.add(g)
        return {"l1": l1, "l2": l2, "stripe": stripe}

    def refresh(c):
        """Put the config on the glass: the readout's two lines, its
        colour stripe, and the widget's own tint."""
        cfg = c["cfg"]
        c["lcd"]["l1"].set_text("CC%3d" % cfg["cc"])
        c["lcd"]["l2"].set_text("CH%3d" % cfg["chan"])
        c["lcd"]["stripe"].set_color(cfg["color"])
        c["w"].color = cfg["color"]

    def emit(c, v01):
        """One CC, if it moved. A widget reports a float and MIDI carries
        seven bits, so most of what a drag reports is the same number
        twice — dedupe or a slow fader floods the port with a value it
        already sent."""
        val = int(v01 * 127 + 0.5)
        if val == c["last"]:
            return
        c["last"] = val
        data = midi.cc_bytes(c["cfg"]["cc"], val, c["cfg"]["chan"])
        midi.send(data)
        if state["to_apps"]:
            midi.inject(data)
        state[c["store"]][c["i"]] = v01
        status.set_text("cc%d ch%d = %d" % (c["cfg"]["cc"], c["cfg"]["chan"],
                                            val))
        view["sent"].append((c["cfg"]["cc"], c["cfg"]["chan"], val))
        if len(view["sent"]) > 32:
            del view["sent"][0]

    def strip(i):
        x = MARGIN + i * PITCH
        for kind, bank, store in (("slider", "sliders", "slider_v"),
                                  ("knob", "knobs", "knob_v")):
            cfg = state[bank][i]
            if kind == "slider":
                w = surfer.slider(x + (PITCH - SLIDER_W) // 2, Y_SLIDER,
                                  SLIDER_W, SLIDER_H)
                ly = Y_SLIDER_LCD
            else:
                w = surfer.knob(x + (PITCH - KNOB) // 2, Y_KNOB, KNOB)
                ly = Y_KNOB_LCD
            scr.add(w)
            c = {"kind": kind, "i": i, "cfg": cfg, "w": w, "store": store,
                 "last": -1}
            c["lcd"] = lcd(x + (PITCH - LCD) // 2, ly, cfg, c)
            w.value = state[store][i]
            w.callback = lambda v, c=c: emit(c, v)
            refresh(c)
            controls.append(c)
            view["controls"].append(c)
        scr.add(surfer.label("%d" % (i + 1), x + PITCH // 2 - cell // 2,
                             Y_COLNUM, DIM, font))

    for i in range(N):
        strip(i)

    # ------------------------------------------------------- edit window
    # Built ONCE, hidden, and shown by a tap — never built from inside the
    # tap's own handler. Building would be legal here (the panel is not
    # the node being touched), but rebuilding a fixed dialog per tap is
    # node-pool churn for nothing, and `hidden` is write-only on a node,
    # so what is up has to be remembered anyway.
    edit = {"open": False, "c": None, "cc": 0, "chan": 1, "color": 0}
    view["edit"] = edit

    scrim = surfer.group(0, 0)
    scrim.set_clip(W, H)
    scrim.on_touch = lambda _p, _x, _y: close_edit(False)
    scrim.hidden = True
    scr.add(scrim)

    panel = surfer.group(PX, PY)
    panel.hidden = True
    panel.add(surfer.rect(0, 0, PW, PH, PANEL_EDGE))
    panel.add(surfer.rect(2, 2, PW - 4, PH - 4, PANEL_BG))
    e_title = surfer.label("", 24, 18, INK, ui.FONT_BIG)
    panel.add(e_title)
    panel.add(surfer.label("what this control sends, and what colour it is",
                           24, 56, DIM, ui.FONT_SMALL))

    panel.add(surfer.label("controller", 24, 96, INK, ui.FONT_MID))
    cc_slider = surfer.slider(24, 124, 250, 24)
    panel.add(cc_slider)
    cc_minus = surfer.button(24, 160, 56, 40, "-")
    cc_plus = surfer.button(88, 160, 56, 40, "+")
    panel.add(cc_minus)
    panel.add(cc_plus)
    cc_read = surfer.label("", 160, 168, LCD_INK, font)
    panel.add(cc_read)

    panel.add(surfer.label("channel", 24, 220, INK, ui.FONT_MID))
    ch_minus = surfer.button(24, 248, 56, 40, "-")
    ch_plus = surfer.button(88, 248, 56, 40, "+")
    panel.add(ch_minus)
    panel.add(ch_plus)
    ch_read = surfer.label("", 160, 256, LCD_INK, font)
    panel.add(ch_read)

    panel.add(surfer.label("colour", 330, 96, INK, ui.FONT_MID))
    picker = surfer.colorpicker(330, 124, 150)
    panel.add(picker)
    swatch = surfer.rect(330, 292, 190, 26, INK)
    panel.add(swatch)

    b_cancel = surfer.button(300, 348, 110, 44, "cancel")
    b_save = surfer.button(430, 348, 110, 44, "save")
    panel.add(b_cancel)
    panel.add(b_save)
    scr.add(panel)

    def show_edit():
        edit["cc"] = max(0, min(127, edit["cc"]))
        edit["chan"] = max(1, min(16, edit["chan"]))
        cc_read.set_text("CC%3d" % edit["cc"])
        ch_read.set_text("CH%3d" % edit["chan"])
        cc_slider.value = edit["cc"] / 127.0
        swatch.set_color(edit["color"])

    def open_edit(c):
        edit["open"] = True
        edit["c"] = c
        edit["cc"] = c["cfg"]["cc"]
        edit["chan"] = c["cfg"]["chan"]
        edit["color"] = c["cfg"]["color"]
        picker.value = edit["color"]
        e_title.set_text("%s %d" % (c["kind"], c["i"] + 1))
        show_edit()
        scrim.hidden = False
        panel.hidden = False

    def close_edit(keep):
        if not edit["open"]:
            return
        if keep and edit["c"] is not None:
            c = edit["c"]
            c["cfg"]["cc"] = edit["cc"]
            c["cfg"]["chan"] = edit["chan"]
            c["cfg"]["color"] = edit["color"]
            c["last"] = -1          # a new CC number: say it again
            refresh(c)
            save()
        edit["open"] = False
        edit["c"] = None
        scrim.hidden = True
        panel.hidden = True

    def bump(field, by, lo, hi):
        edit[field] = max(lo, min(hi, edit[field] + by))
        show_edit()

    cc_minus.callback = lambda _v: bump("cc", -1, 0, 127)
    cc_plus.callback = lambda _v: bump("cc", 1, 0, 127)
    ch_minus.callback = lambda _v: bump("chan", -1, 1, 16)
    ch_plus.callback = lambda _v: bump("chan", 1, 1, 16)
    b_cancel.callback = lambda _v: close_edit(False)
    b_save.callback = lambda _v: close_edit(True)

    def cc_dragged(v):
        edit["cc"] = int(v * 127 + 0.5)
        cc_read.set_text("CC%3d" % edit["cc"])
    cc_slider.callback = cc_dragged

    def picked(color):
        edit["color"] = color
        swatch.set_color(color)
    picker.callback = picked

    # ---------------------------------------------------------- plumbing
    def save():
        return appdata.save("midicontrol", state)

    def frame(_scr):
        """^Q closes the window rather than quitting the app, which is
        why holds_quit_key is set below — the same bargain the editor
        makes for pye's prompts. The key comes back through the queue
        when the host declines to take it, so this is where it lands."""
        for k in surfer.keys():
            if (edit["open"] and k[0] == surfer.KEY_TEXT
                    and k[1] == ui.QUIT_KEY):
                close_edit(False)
    scr.frame_cb = frame
    scr.holds_quit_key = lambda: edit["open"]

    scr.view = view
    scr.present()
    return scr


if __name__ == "__main__":
    surfer.init(W, ui.H)
    main()
    ui.run_standalone()
else:
    main()
