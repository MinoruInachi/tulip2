"""midicontrol — ten faders and ten knobs that send MIDI CC.

Twenty controls, each with its own controller number, its own MIDI
channel, its own colour and an optional NAME, assigned by tapping the
little readout above or below it. Everything is kept in
`data/midicontrol.py` and comes back next boot (see appdata.py).

It was sixteen of each, which fits and reads as clutter: 62 px a column
leaves a readout with room for "CC127" and nothing else, so what a
control is FOR could not be written anywhere. Ten gives 99 px, which is
enough for the CC and the channel on ONE line and a name under it — and
a name is the thing you actually look for on a control surface, since
"cutoff" is what you meant and "CC 74" is only how you said it.

Two ways out for a message, and each has its own checkbox. `midi.send`
puts it on the WIRE — the UART on the P4, CoreMIDI on the mac, Web MIDI
in a tab — and is ON by default, because a control surface that reaches
nothing is not one. "to Tulip apps" adds `midi.inject`, which feeds the
same bytes in through amy's receive path so every `midi.add` subscriber
and AMY itself see them exactly as if a controller on the desk had sent
them; that is OFF by default, since a machine that plays itself when you
did not ask is a surprise. Turning both off is allowed and is a mute.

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
F = ui.fit          # a length from the 1024x546 layout, on this screen

# ---- ONE APP, TWO SHAPES ---------------------------------------------
#
# `ui.WIDE` is a SCREEN SHAPE, not a screen: much wider than it is tall,
# which today is the 8.8" bar panel at 1920x480 and tomorrow is whatever
# else is. Testing that rather than a resolution is what keeps this from
# becoming a list of known panels.
#
# On a normal Tulip — desktop, web, iOS, the 1024x600 device — nothing
# below changes at all. On a bar panel the app becomes the thing that
# shape is actually good for: SIXTEEN faders, each the full height of
# the glass, and nothing else on screen. The knobs, the readouts, the
# title and the two checkboxes all go, because 480 rows spent on a
# header is a third of the fader travel — and travel is the whole point
# of a fader.
#
# The knob BANK is still in `state` and still saved; it is only not
# BUILT. That keeps the file format one thing across both shapes, so a
# surface set up on a laptop still opens on the panel with its CCs
# intact.
WIDE = ui.WIDE

N = 16 if WIDE else 10              # columns
MARGIN = 12 if WIDE else F(16)
PITCH = (W - 2 * MARGIN) // N       # 99 px of screen per column (118 wide)

# The LCD face. A DESIGNED bitmap terminal font rather than the house
# mono, which is a layout decision rather than a taste one: the column
# pitch is fixed by the number of columns in 1024 px, and the face has to
# fit the column — the column cannot grow to fit the face. mono16's cell
# is 10 px wide; bigblue12's is 8, and "CC127 CH16" is ten of them, 80 px
# in a 92 px readout.
#
# The NAME under it is the SAME face, and the cap is therefore whatever
# fits: ten characters. A second, narrower face for the name line would
# buy five more characters and cost the readout looking like one thing —
# two typefaces 12 px apart read as two panels, not two lines.
LCD_FONT = "bigblue12"
# a bigger screen takes a bigger LCD face, chosen in build() by MEASURING
# which fits ten cells across the readout; the first that does wins
LCD_BIGGER = ("toshiba9x16", "robotron8x16")
LCD_W = F(92)
LCD_H = F(48)
NAME_MAX = 10                       # characters, and it is a WIDTH

# vertical plan for one column, all of it inside APP_H
Y_SLIDER_LCD = F(56)
Y_SLIDER = F(112)
SLIDER_H = F(258)
# The readout sits ABOVE the row it names, both times: label, faders,
# label, knobs. A readout under its own control and above the next one is
# ambiguous the moment there are two rows — it has to touch the thing it
# is talking about on one side and nothing on the other.
Y_KNOB_LCD = F(378)
Y_KNOB = F(434)
# The knob got the room the sixteenth column gave back: 40 px is 6.0 mm
# on the 169 dpi panel, under Apple's 6.9 floor, and it is the same
# mistake the faders were reported for. 56 is 8.4 mm and matches them.
KNOB = F(56)                        # the slot; the art is 64 either way
Y_COLNUM = F(504)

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
SLIDER_W = F(56)

if WIDE:
    # THE WHOLE HEIGHT, and the numbers fall out of that: no header to
    # sit under and no readout to leave room for, so the fader starts at
    # the top edge and ends at the bottom one. 472 of 480 rows of travel
    # against the 258 it gets on the 7", which is the point of doing
    # this at all.
    #
    # The width is the column's, less a gutter: 118 px of pitch is a
    # 96 px fader and 22 px of air, or 13 mm of grabbable width against
    # the 8.4 mm the 7" manages. Nobody will report this one as hard to
    # grab.
    # The readout stays — it is the only way into the edit window, and a
    # fader with no way to say which CC it is is a fader you have to
    # remember. It keeps its own 92x48: that is already at the touch
    # floor vertically (48 px is 6.8 mm here) and widening it would grow
    # the axis that is not the problem.
    #
    # Everything under it is fader. 418 px of travel against the 258 the
    # 7" gets, and the readout sits ABOVE the thing it names, which is
    # the rule the two-row layout already follows.
    Y_SLIDER_LCD = 4
    Y_SLIDER = Y_SLIDER_LCD + LCD_H + 6
    SLIDER_H = H - Y_SLIDER - 4
    SLIDER_W = min(96, PITCH - 22)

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
PW, PH = F(560), F(452)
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
    return [{"cc": base_cc + i, "chan": 1, "color": _hsv(i / N, 0.5, 1.0),
             "label": ""}
            for i in range(N)]


def _defaults():
    """Faders on CC 1..10, knobs on CC 11..20, everything on channel 1 and
    nothing named — no standard to honour, just a layout you can predict
    from the screen without opening anything."""
    return {"v": 1, "to_midi": True, "to_apps": False,
            "sliders": _bank(1), "knobs": _bank(N + 1),
            "slider_v": [0.0] * N, "knob_v": [0.5] * N}


def _merge(saved):
    """Saved data over the defaults, key by key, so a file written by an
    older version still opens and a hand-edited one missing half its keys
    does not take the app down with it."""
    d = _defaults()
    if not isinstance(saved, dict):
        return d
    for k in ("to_midi", "to_apps"):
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
            # A name is truncated rather than refused: this file is meant
            # to be hand-editable, and a long one should cost you the
            # tail of a word, not the whole control.
            if "label" in r:
                try:
                    d[bank][i]["label"] = str(r["label"])[:NAME_MAX]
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


class Midicontrol(ui.App):
    def build(self):
        # `state` STAYS A DICT and that is not an oversight: it is the
        # document appdata writes out as a Python literal, so its shape is
        # the file format. `edit` is different — it is this window's live
        # state and nothing else reads it, so it goes on self.
        # surfer nodes cannot be walked from Python, so anything a test wants
        # to know has to be reported. `view` is this app's answer, the same
        # one taskbar.layout() and rally's _view give.
        state = self.state = _merge(appdata.load("midicontrol"))
        view = self.view = {"sent": [], "controls": [], "edit": None}
        scr = self.ui
        scr.add(surfer.rect(0, 0, W, H, BG))

        font = LCD_FONT if LCD_FONT in surfer.fonts(True) else ui.FONT_MONO
        if ui.FIT > 1.0:
            monos = surfer.fonts(True)
            for f in LCD_BIGGER:
                if f in monos and 10 * surfer.font(f).cell_w <= LCD_W - 12:
                    font = f
                    break
        cell = surfer.font(font).cell_w

        # ------------------------------------------------------------ header
        # ...and on a bar panel there is no header. `status` is the one
        # thing below that outlives it, so it becomes None and emit()
        # checks — a dummy label would be a node held for the session to
        # be written into and never read.
        status = None
        if not WIDE:
            scr.add(surfer.label("midi control", F(20), F(8), INK,
                                 ui.FONT_BIG))

            # A checkbox EACH, because they are two independent
            # destinations and not two settings of one. The wire is on by
            # default and the machine itself is off, which is the
            # asymmetry the app is for: a control surface exists to reach
            # something else, and playing the Tulip you are holding is
            # the special case you ask for.
            kc = (F(28) - 28) // 2       # the fixed box, centred in its slot
            wire_box = surfer.checkbox(F(470) + kc, F(14) + kc)
            wire_box.value = state["to_midi"]
            scr.add(wire_box)
            scr.add(surfer.label("to MIDI out", F(506), F(18), INK,
                                  ui.FONT_MID))

            apps_box = surfer.checkbox(F(660) + kc, F(14) + kc)
            apps_box.value = state["to_apps"]
            scr.add(apps_box)
            scr.add(surfer.label("to Tulip apps", F(696), F(18), INK,
                                  ui.FONT_MID))

            status = surfer.label("", F(850), F(18), ACC, ui.FONT_MID)
            scr.add(status)

            def toggled(key):
                def fn(on):
                    state[key] = bool(on)
                    self.save()
                return fn
            wire_box.callback = toggled("to_midi")
            apps_box.callback = toggled("to_apps")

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
            g.set_clip(LCD_W, LCD_H)
            g.add(surfer.rect(0, 0, LCD_W, LCD_H, CARD))
            g.add(surfer.rect(F(3), F(3), LCD_W - F(6), LCD_H - F(6),
                              LCD_BG))
            l1 = surfer.label("", (LCD_W - 10 * cell) // 2, F(8), LCD_INK,
                              font)
            l2 = surfer.label("", F(4), F(24), LCD_INK, font)
            g.add(l1)
            g.add(l2)
            stripe = surfer.rect(F(6), LCD_H - F(10), LCD_W - F(12), F(4),
                                 cfg["color"])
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
            """Put the config on the glass: the numbers, the name under them,
            the colour stripe, and the widget's own tint."""
            cfg = c["cfg"]
            c["lcd"]["l1"].set_text("CC%3d CH%2d" % (cfg["cc"], cfg["chan"]))
            name = c["lcd"]["l2"]
            name.set_text(cfg["label"][:NAME_MAX])
            # Centred by MEASURING, not by counting characters: a label node
            # carries the width of its own text once built, and this one's
            # text changes under it. An estimate would drift the moment the
            # name font changed.
            name.x_pos = max(F(2), (LCD_W - name.w) // 2)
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
            if state["to_midi"]:
                midi.send(data)
            if state["to_apps"]:
                midi.inject(data)
            state[c["store"]][c["i"]] = v01
            if status is not None:
                status.set_text("cc%d ch%d = %d" % (c["cfg"]["cc"],
                                                    c["cfg"]["chan"], val))
            view["sent"].append((c["cfg"]["cc"], c["cfg"]["chan"], val))
            if len(view["sent"]) > 32:
                del view["sent"][0]

        KINDS = ((("slider", "sliders", "slider_v"),) if WIDE else
                 (("slider", "sliders", "slider_v"),
                  ("knob", "knobs", "knob_v")))

        def strip(i):
            x = MARGIN + i * PITCH
            for kind, bank, store in KINDS:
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
                c["lcd"] = lcd(x + (PITCH - LCD_W) // 2, ly, cfg, c)
                w.value = state[store][i]
                w.callback = lambda v, c=c: emit(c, v)
                refresh(c)
                # Redrawing this control's readout is the app's own function,
                # and a caller outside it (the screenshot tool, a test) has no
                # other way to make a config change show: refresh() is a
                # closure over the build. So each control carries its own.
                c["refresh"] = lambda c=c: refresh(c)
                controls.append(c)
                view["controls"].append(c)
            if not WIDE:
                scr.add(surfer.label("%d" % (i + 1),
                                     x + PITCH // 2 - cell // 2,
                                     Y_COLNUM, DIM, font))

        for i in range(N):
            strip(i)

        # ------------------------------------------------------- edit window
        # Built ONCE, hidden, and shown by a tap — never built from inside the
        # tap's own handler. Building would be legal here (the panel is not
        # the node being touched), but rebuilding a fixed dialog per tap is
        # node-pool churn for nothing, and `hidden` is write-only on a node,
        # so what is up has to be remembered anyway.
        edit = self.edit = {"open": False, "c": None, "cc": 0, "chan": 1, "color": 0,
                "label": ""}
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
        e_title = surfer.label("", F(24), F(18), INK, ui.FONT_BIG)
        panel.add(e_title)
        panel.add(surfer.label("what this control sends, and what colour it is",
                               F(24), F(56), DIM, ui.FONT_SMALL))

        panel.add(surfer.label("controller", F(24), F(96), INK, ui.FONT_MID))
        cc_slider = surfer.slider(F(24), F(124), F(250), F(24))
        panel.add(cc_slider)
        cc_minus = surfer.button(F(24), F(160), F(56), F(40), "-")
        cc_plus = surfer.button(F(88), F(160), F(56), F(40), "+")
        panel.add(cc_minus)
        panel.add(cc_plus)
        cc_read = surfer.label("", F(160), F(168), LCD_INK, font)
        panel.add(cc_read)

        panel.add(surfer.label("channel", F(24), F(220), INK, ui.FONT_MID))
        ch_minus = surfer.button(F(24), F(248), F(56), F(40), "-")
        ch_plus = surfer.button(F(88), F(248), F(56), F(40), "+")
        panel.add(ch_minus)
        panel.add(ch_plus)
        ch_read = surfer.label("", F(160), F(256), LCD_INK, font)
        panel.add(ch_read)

        panel.add(surfer.label("colour", F(330), F(96), INK, ui.FONT_MID))
        picker = surfer.colorpicker(F(330), F(124), F(150))
        panel.add(picker)
        swatch = surfer.rect(F(330), F(292), F(190), F(26), INK)
        panel.add(swatch)

        # The NAME. surfer.textinput draws the text and nothing else — no
        # box, no border, no keyboard — so a field is a rect with one on top,
        # and the keys come from the app's own frame() while the window is
        # up (see frame() below). It is focused on open, because a dialog you
        # have to tap a second time before you can type is a dialog that has
        # asked you the same question twice.
        panel.add(surfer.label("name", F(24), F(316), INK, ui.FONT_MID))
        panel.add(surfer.label("shows under the numbers; up to %d characters"
                               % NAME_MAX, F(90), F(322), DIM, ui.FONT_SMALL))
        panel.add(surfer.rect(F(24), F(346), PW - F(48), F(34), LCD_BG))
        name_in = surfer.textinput(F(32), F(352), PW - F(64), LCD_INK,
                                   ui.FONT_MID)
        panel.add(name_in)

        b_cancel = surfer.button(F(300), F(392), F(110), F(44), "cancel")
        b_save = surfer.button(F(430), F(392), F(110), F(44), "save")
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
            edit["label"] = c["cfg"]["label"]
            name_in.text = edit["label"]
            name_in.focus(True)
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
                c["cfg"]["label"] = _name()
                c["last"] = -1          # a new CC number: say it again
                refresh(c)
                self.save()
            edit["open"] = False
            edit["c"] = None
            name_in.focus(False)
            scrim.hidden = True
            panel.hidden = True

        def _name():
            """What is in the field, clamped to what a readout can show.

            The cap is enforced HERE and after every keystroke rather than by
            refusing the key: surfer's textinput has no maximum length, and a
            field that silently stops accepting characters reads as a broken
            keyboard. Typing past the end and seeing the tail vanish is at
            least an answer."""
            return name_in.text[:NAME_MAX]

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

        self.name_in = name_in
        self._name = _name
        self.close_edit = close_edit
        self.ui.holds_quit_key = lambda: self.edit["open"]
        self.ui.view = view

    def save(self):
        return appdata.save("midicontrol", self.state)

    def deactivate(self):
        self.save()

    def closing(self):
        self.save()

    def frame(self):
        """^Q closes the window rather than quitting the app, which is
        why holds_quit_key is set in build() — the same bargain the
        editor makes for pye's prompts. The key comes back through the
        queue when the host declines to take it, so this is where it
        lands.

        Everything else goes to the NAME FIELD while the window is up,
        and only while it is up: a textinput has no keyboard of its own,
        so an app that does not hand it keys has given the user a box
        they cannot type in. ^Q is tested FIRST, or quitting the window
        would type a control character into the name."""
        for k in surfer.keys():
            if not self.edit["open"]:
                continue
            if k[0] == surfer.KEY_TEXT and k[1] == ui.QUIT_KEY:
                self.close_edit(False)
            elif k[0] == surfer.KEY_ENTER:
                self.close_edit(True)
            elif self.name_in.key(k):
                if len(self.name_in.text) > NAME_MAX:
                    self.name_in.text = self._name()
        return True


if __name__ == "__main__":
    surfer.init(W, ui.H)
Midicontrol().present()
if __name__ == "__main__":
    ui.run_standalone()
