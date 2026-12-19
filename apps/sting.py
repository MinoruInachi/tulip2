"""sting -- the startup sound, on the bench.

    run("sting")             # or the launcher's Dev folder

A design jam for what Tulip 2 plays as it boots. `python/stings.py`
holds the sound -- a rising figure of bell notes from friend's palette
over a pad, through a reverb with a tail -- as a dict of parameters
and a `plan()` that turns one into timed notes; this app is a knob for
every parameter, the presets as buttons, and PLAY.

    space        play it
    s            the whole startup: the screen drawn in time with it
    1..7         a preset
    r            random
    p            print the parameters to the console

The figure plays through AMY's C sequencer -- `synth.soon()` once,
every note at an offset in milliseconds from it -- so a six-note
figure costs six sends and no frame of its own, and it keeps its
timing whatever the frame loop is doing. The reverb, chorus and echo
sit on this app's OWN bus (`Group.fx()`), so turning the tail up here
touches nothing else on the machine.

The knobs are pedals' shape: a name above, the value under, retitled
as it moves. A preset or a random throw sets every knob (setting
`.value` fires no callback, so the readouts are refreshed by hand) and
plays. `print` writes the dict as a line you can paste into
stings.PRESETS once a winner is found; the current parameters also
persist through appdata, so the bench is where you left it.
"""
import random

import surfer

import splash
import stings
import synth
import ui

W, H = ui.W, ui.APP_H
F = ui.fit          # a length from the 1024x546 layout, on this screen

C_BG = surfer.rgb(22, 18, 34)
C_PLATE = surfer.rgb(40, 32, 60)
C_INK = surfer.rgb(236, 230, 246)
C_DIM = surfer.rgb(160, 150, 180)
C_HEAD = surfer.rgb(222, 174, 255)
C_ACCENT = (surfer.rgb(122, 44, 226), surfer.rgb(230, 98, 212),
            surfer.rgb(96, 160, 255), surfer.rgb(120, 200, 120),
            surfer.rgb(255, 196, 96))

KNOB = F(52)
GAP = F(18)
DD_W = F(140)           # a dropdown's width, inside a plate. With GAP the
                        # five plates make exactly two rows at 1024 wide;
                        # a third row puts the readout under the task bar
PAD = F(10)
PLATE_H = KNOB + F(74)

snd = synth.Group("sting")


def _show_ms(x):
    return "%d ms" % x


def _show_pct(x):
    return "%d%%" % round(100 * x)


def _show_curve(x):
    if abs(x) < 0.08:
        return "even"
    return ("rit %.1f" if x > 0 else "accel %.1f") % abs(x)


def _show_f2(x):
    return "%.2f" % x


SHAPE_NAMES = [s[0] for s in stings.SHAPES]
BELL_NAMES = [b[1] for b in stings.BELLS]
PAD_NAMES = [d[1] for d in stings.PADS]

# (plate, [("dropdown", key, names) | (label, key, show)]) -- every knob
# is linear over stings.RANGES[key]; the dropdowns index the tables.
PLATES = (
    ("notes", (("root", "root", stings.note_name),
               ("count", "count", lambda x: "%d" % x),
               ("dropdown", "shape", SHAPE_NAMES))),
    ("time", (("gap", "gap", _show_ms),
              ("curve", "curve", _show_curve),
              ("hold", "hold", _show_ms))),
    ("bell", (("dropdown", "bell", BELL_NAMES),
              ("vel from", "vel0", _show_f2),
              ("vel to", "vel1", _show_f2),
              ("sweep", "pan", _show_pct))),
    ("pad", (("dropdown", "pad", PAD_NAMES),
             ("level", "pad_level", _show_f2),
             ("delay", "pad_delay", _show_ms))),
    ("space", (("level", "level", _show_pct),
               ("reverb", "reverb", _show_f2),
               ("live", "live", _show_f2),
               ("damp", "damp", _show_f2),
               ("chorus", "chorus", _show_f2),
               ("echo", "echo", _show_f2),
               ("time", "echo_ms", _show_ms),
               ("feedback", "echo_fb", _show_f2))),
)


class Sting(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("sting", PAD, PAD, C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("the startup sound, on the bench",
                                 PAD + F(92), PAD + F(12), C_DIM,
                                 ui.FONT_SMALL))
        self.p = stings.clamp(self.ui.load_data(stings.preset(stings.STARTUP)))
        self.knobs = {}
        self.outs = {}
        self.dds = {}
        self.pending = None          # a preset or throw, applied from frame()
        self.want_splash = False

        # the two voices, on this app's own bus
        self.bell = snd.Synth(polyphony=10, patch=stings.BELLS[self.p["bell"]][0])
        pad = stings.PADS[self.p["pad"]][0]
        self.pad = snd.Synth(polyphony=4, patch=pad if pad is not None else stings.PADS[1][0])
        self.pad_patch = pad

        # play, random, print -- top right
        bx = W - PAD - F(150)
        b = surfer.button(bx, PAD, F(150), F(44), "play")
        b.callback = lambda _v: self.play()
        self.ui.add(b)
        b = surfer.button(bx - F(110), PAD, F(100), F(44), "random")
        b.callback = lambda _v: self.ask(stings.random_params(random))
        self.ui.add(b)
        b = surfer.button(bx - F(210), PAD, F(90), F(44), "print")
        b.callback = lambda _v: self.dump()
        self.ui.add(b)
        # the startup screen over this app, in time with these parameters:
        # splash owns its own synths for that, so the knobs' voices here
        # are untouched and a second press restarts it cleanly
        b = surfer.button(bx - F(310), PAD, F(90), F(44), "splash")
        b.callback = lambda _v: self.ask_splash()
        self.ui.add(b)

        # the presets, a row of buttons
        py = PAD + F(58)
        self.ui.add(surfer.label("presets", PAD, py + F(10), C_DIM,
                                 ui.FONT_SMALL))
        px = PAD + F(70)
        for i, (name, _over) in enumerate(stings.PRESETS):
            b = surfer.button(px, py, F(118), F(40), "%d %s" % (i + 1, name))
            b.callback = self._preset(name)
            self.ui.add(b)
            px += F(128)

        # the plates, laid out from the left and wrapped to a second row
        top = py + F(54)
        x = PAD
        for pi, (name, items) in enumerate(PLATES):
            pw = GAP
            for it in items:
                pw += (DD_W if it[0] == "dropdown" else KNOB) + GAP
            if x + pw > W - PAD:
                x = PAD
                top += PLATE_H + PAD
            self.ui.add(surfer.rect(x, top, pw, PLATE_H, C_PLATE))
            self.ui.add(surfer.rect(x, top, pw, F(4),
                                    C_ACCENT[pi % len(C_ACCENT)]))
            self.ui.add(surfer.label(name, x + F(10), top + F(8), C_HEAD,
                                     ui.FONT_MID))
            kx = x + GAP
            for it in items:
                if it[0] == "dropdown":
                    _d, key, names = it
                    dd = surfer.dropdown(kx, top + F(52), DD_W, names)
                    dd.value = self.p[key]
                    dd.callback = self._picked(key)
                    self.ui.add(dd)
                    self.dds[key] = dd
                    kx += DD_W + GAP
                    continue
                label, key, show = it
                self.ui.add(surfer.label(label, kx, top + F(34), C_DIM,
                                         ui.FONT_SMALL))
                k = surfer.knob(kx, top + F(52), KNOB)
                k.value = self._pos(key)
                k.callback = self._turned(key, show)
                self.ui.add(k)
                out = surfer.label(show(self.p[key]), kx,
                                   top + F(52) + KNOB + F(2),
                                   C_INK, ui.FONT_SMALL)
                self.ui.add(out)
                self.knobs[key] = k
                self.outs[key] = out
                kx += KNOB + GAP
            x += pw + PAD

        ny = top + PLATE_H + PAD + F(4)
        self.note = surfer.label("", PAD, ny, C_INK, ui.FONT_MID)
        self.ui.add(self.note)
        self.ui.add(surfer.label("space plays, s runs the whole startup, 1-7 pick "
                                 "a preset, r is random, p prints the parameters",
                                 PAD, ny + F(28), C_DIM, ui.FONT_SMALL))
        self.apply_fx()
        self.retell()

    # -- knobs <-> parameters ------------------------------------------

    def _pos(self, key):
        lo, hi = stings.RANGES[key]
        return (self.p[key] - lo) / float(hi - lo)

    def _turned(self, key, show):
        lo, hi = stings.RANGES[key]

        def cb(v):
            val = lo + (hi - lo) * v
            self.p[key] = int(round(val)) if key in stings.INTS else val
            self.outs[key].set_text(show(self.p[key]))
            if key in ("level", "reverb", "live", "damp", "chorus", "echo",
                       "echo_ms", "echo_fb"):
                self.apply_fx()
            else:
                self.retell()
        return cb

    def _picked(self, key):
        def cb(i):
            self.p[key] = i
            if key == "bell":
                self.bell.send(patch=stings.BELLS[i][0])
                self.apply_fx()        # a patch load brings its own FX to the bus
            elif key == "pad":
                self._repatch_pad()
            self.retell()
        return cb

    def _preset(self, name):
        return lambda _v: self.ask(stings.preset(name))

    def ask(self, p):
        """A preset or a throw: taken on the next frame, since the knobs
        it rewrites may include the one whose handler is running."""
        self.pending = p

    def ask_splash(self):
        """The startup screen with the current parameters, from frame():
        it adds a group over everything, which a touch handler may not."""
        self.want_splash = True

    def take(self, p):
        self.p = stings.clamp(p)
        for key, k in self.knobs.items():
            k.value = self._pos(key)
        for _plate, items in PLATES:
            for it in items:
                if it[0] != "dropdown":
                    self.outs[it[1]].set_text(it[2](self.p[it[1]]))
        for key, dd in self.dds.items():
            dd.value = self.p[key]
        self.bell.send(patch=stings.BELLS[self.p["bell"]][0])
        self._repatch_pad()
        self.apply_fx()
        self.retell()
        self.play()

    def _repatch_pad(self):
        pad = stings.PADS[self.p["pad"]][0]
        if pad is not None and pad != self.pad_patch:
            self.pad.send(patch=pad)
            self.apply_fx()
        if pad is not None:
            self.pad_patch = pad

    def apply_fx(self):
        snd.volume(self.p["level"])
        for k, v in stings.fx(self.p).items():
            snd.fx(**{k: v})

    def retell(self):
        self.note.set_text(stings.describe(self.p))

    # -- the sound ------------------------------------------------------

    def play(self):
        """The figure, written into the C sequencer from one reading of
        the clock. Anything still ringing from the last press is cut
        first, so pressing play twice is two stings and not a pile."""
        self.bell.all_off()
        self.pad.all_off()
        ev, _end = stings.plan(self.p)
        t = synth.soon()
        for e in ev:
            kw = {"note": e["note"], "vel": e["vel"],
                  "ticks": t + synth.ms_ticks(e["at"])}
            if e["voice"] == "bell":
                if "pan" in e:
                    kw["pan"] = e["pan"]
                self.bell.send(**kw)
            elif self.pad_patch is not None:
                self.pad.send(**kw)
        self.ui.save_data(self.p)

    def dump(self):
        keys = sorted(self.p)
        body = ", ".join("%s=%r" % (k, self.p[k]) for k in keys)
        print('("mine", dict(%s)),' % body)
        self.note.set_text("printed to the console: paste it into stings.PRESETS")

    # -- the hooks ------------------------------------------------------

    def frame(self):
        if self.pending is not None:
            p, self.pending = self.pending, None
            self.take(p)
        if self.want_splash:
            self.want_splash = False
            self.ui.save_data(self.p)
            splash.start(self.p, bg=C_BG)
        for kind, text, _shift, _ctrl in surfer.keys():
            if kind != surfer.KEY_TEXT:
                continue
            if text == " ":
                self.play()
            elif text == "s":
                self.ask_splash()
            elif text == "r":
                self.ask(stings.random_params(random))
            elif text == "p":
                self.dump()
            elif text in "123456789":
                i = int(text) - 1
                if i < len(stings.PRESETS):
                    self.ask(stings.preset(stings.PRESETS[i][0]))
        return True

    def activate(self):
        snd.unmute()

    def deactivate(self):
        snd.mute()

    def closing(self):
        self.ui.save_data(self.p)
        snd.release()


Sting().present()
