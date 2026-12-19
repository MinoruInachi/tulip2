"""pedals — the audio input through a pedalboard, with a dry/wet blend.

    run("pedals")            # or the launcher's Music folder

Five pedals of knobs and one slider. The INPUT is amy's own: an
oscillator whose wave is `AUDIO_IN0` passes the left ADC channel
through, `AUDIO_IN1` the right, so the signal path is entirely amy's
and costs this app nothing per frame. Two copies of it run at once:

    dry   IN0 / IN1 on a Group with nothing on its bus
    wet   IN0 / IN1 through a resonant LPF24 (the VCF pedal), on a
          Group whose bus carries the reverb, chorus, echo and EQ

and the DRY/WET slider is the two buses' volumes, crossfaded -- hard
left is the input alone, hard right is the effect chain alone, and the
middle is both at equal level. That is what the slider is FOR: amy's
effects mix their own wet signal back into the bus they sit on, so the
wet bus at full is "the pedalboard's output", input included, and the
dry bus is the way to hear what went in.

The knobs are surfer's, one per parameter, each with its name above
and its value under it, retitled as it moves (a label's text can
change; its colour cannot). What each one maps to:

    VCF     cutoff 40 Hz..12 kHz (log), resonance 0.5..8
    drive   amy's distortion, on the wet BUS ahead of the other effects:
            drive 1..16x (log), mix, the bitcrusher's bits (24 = off)
            and sample-hold rate (1 = off), and two switches, clip and
            fold, since a stage is on or it is not
    reverb  level, liveness, damping, crossover 200 Hz..8 kHz (log)
    chorus  level, depth, LFO 0.05..5 Hz (log), max delay 40..1200 samples
    echo    level, time 20..743 ms, feedback 0..0.95, tone (filter coef)
    EQ      low, mid, high, -15..+15 dB

Every knob starts where the effect is OFF or flat (level 0, EQ 0 dB,
the filter wide open), so the wet path is the input until you turn
something. Levels ride to the bus through `Group.fx()` in one message
per pedal; the VCF rides the wet oscs through `Oscs.send()`.

Where the input comes from is the board's business: the ADC on the
AMYboard shell and the PCM1808 rig, through `TULIP_AMY_AUDIO_IN` in
drivers/amy_hw.h -- or, on a board with no ADC and a computer on the
gadget port, THE COMPUTER'S AUDIO OVER USB: the gadget writes the host's
playback stream into amy's input block, where `AUDIO_IN0/1` read, and
this app asks its direct path into the mix to stand aside meanwhile
(`c_usb.audio_monitor(False)`, restored as it was on the way out; it is
off at boot), or the dry slider would carry the signal twice. A build with neither has no input and this app is
silent -- it says so on screen rather than leaving you turning knobs
on nothing. On the desktop the microphone is the input, opened through
`c_amy.audio_in(True)` from a button -- opening it is what makes the OS
ask, so it is never done unasked -- and closed when the app leaves.
"""
import math

import surfer

import synth
import ui

try:
    import c_amy
except ImportError:
    c_amy = None
try:
    import c_usb
    if not hasattr(c_usb, "audio_monitor"):
        c_usb = None
except ImportError:
    c_usb = None

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
amy = synth.amy

C_BG = surfer.rgb(24, 22, 28)
C_PEDAL = surfer.rgb(38, 36, 46)
C_INK = surfer.rgb(232, 228, 236)
C_DIM = surfer.rgb(150, 146, 160)
C_HEAD = surfer.rgb(255, 196, 96)
C_WARN = surfer.rgb(255, 140, 80)
PEDAL_COLOURS = (surfer.rgb(96, 160, 255), surfer.rgb(120, 200, 120),
                 surfer.rgb(210, 120, 255), surfer.rgb(255, 150, 90),
                 surfer.rgb(240, 210, 80))

KNOB = F(52)             # the knob's size; 7.8 mm on the panel
GAP = F(20)              # between knobs in a pedal
SWITCH_W = F(74)         # a column of checkboxes beside a pedal's knobs
PAD = F(10)

dry = synth.Group("pedals dry")
wet = synth.Group("pedals wet")


def _log(v, lo, hi):
    """a 0..1 knob to a log range"""
    return lo * math.pow(hi / lo, v)


def _lin(v, lo, hi):
    return lo + (hi - lo) * v


# a pedal's SWITCHES, drawn as a column of checkboxes after its knobs
SWITCHES = {"drive": (("clip", "dr_clip"), ("fold", "dr_fold"))}

# (pedal name, [(knob name, key, 0..1 -> value, initial 0..1, printer)])
PEDALS = (
    ("VCF", (("cutoff", "cutoff", lambda v: _log(v, 40.0, 12000.0), 1.0,
              lambda x: "%d Hz" % x if x < 1000 else "%.1f kHz" % (x / 1000.0)),
             ("reso", "reso", lambda v: _lin(v, 0.5, 8.0), 0.0, lambda x: "%.1f" % x))),
    ("drive", (("drive", "dr_drive", lambda v: _log(v, 1.0, 16.0), 0.0, lambda x: "%.1fx" % x),
               ("mix", "dr_mix", lambda v: v, 1.0, lambda x: "%.2f" % x),
               ("bits", "dr_bits", lambda v: int(round(_lin(v, 2.0, 24.0))), 1.0,
                lambda x: "%d bit" % x if x < 24 else "off"),
               ("rate", "dr_rate", lambda v: int(round(_log(v, 1.0, 64.0))), 0.0,
                lambda x: "/%d" % x if x > 1 else "off"))),
    ("reverb", (("level", "rv_level", lambda v: v, 0.0, lambda x: "%.2f" % x),
                ("liveness", "rv_live", lambda v: v, 0.85, lambda x: "%.2f" % x),
                ("damping", "rv_damp", lambda v: v, 0.5, lambda x: "%.2f" % x),
                ("xover", "rv_xover", lambda v: _log(v, 200.0, 8000.0), 0.73,
                 lambda x: "%d Hz" % x if x < 1000 else "%.1f kHz" % (x / 1000.0)))),
    ("chorus", (("level", "ch_level", lambda v: v, 0.0, lambda x: "%.2f" % x),
                ("depth", "ch_depth", lambda v: v, 0.5, lambda x: "%.2f" % x),
                ("lfo", "ch_lfo", lambda v: _log(v, 0.05, 5.0), 0.5, lambda x: "%.2f Hz" % x),
                ("delay", "ch_delay", lambda v: _lin(v, 40.0, 1200.0), 0.24,
                 lambda x: "%d smp" % x))),
    ("echo", (("level", "ec_level", lambda v: v, 0.0, lambda x: "%.2f" % x),
              ("time", "ec_time", lambda v: _lin(v, 20.0, 743.0), 0.32, lambda x: "%d ms" % x),
              ("feedback", "ec_fb", lambda v: _lin(v, 0.0, 0.95), 0.32, lambda x: "%.2f" % x),
              ("tone", "ec_tone", lambda v: _lin(v, 0.0, 0.95), 0.0, lambda x: "%.2f" % x))),
    ("EQ", (("low", "eq_lo", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x),
            ("mid", "eq_mid", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x),
            ("high", "eq_hi", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x))),
)


class Pedals(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("pedals", PAD, PAD, C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("the audio input, through a pedalboard",
                                 PAD + F(130), PAD + F(12), C_DIM, ui.FONT_SMALL))
        self.monitor_was = False               # what activate found the direct path at
        self.vals = {}                         # key -> mapped value
        self.outs = {}                         # key -> the label under the knob

        # THE INPUT, twice: two oscs each (left and right), one block dry,
        # one wet with the filter on it. vel is the pass-through gain.
        self.dry = dry.Oscs(2)
        self.wet = wet.Oscs(2)
        # amp=10 is x10, and the ten is amy's: every bus is scaled by
        # 0.1 x its volume on the way out (MAX_VOLUME is 11), the headroom
        # oscillators need to sum, which a pass-through does not. Ten puts
        # a full-scale input at the machine's full output with the master
        # at 1 -- the same ten the USB gadget's direct path adds, and the
        # two measure the same on the bench -- so the dry slider hears
        # the input at the level it came in. (On the P4 that full output
        # is half of int16: amy's ESP output stage drops a bit after its
        # clipper, for every sound on the machine alike.)
        for blk in (self.dry, self.wet):
            blk.send(0, wave=amy.AUDIO_IN0, vel=1.0, amp=10.0, pan=0.0)
            blk.send(1, wave=amy.AUDIO_IN1, vel=1.0, amp=10.0, pan=1.0)

        # the dry/wet slider, horizontal, the width of the board
        sy = PAD + F(50)
        self.ui.add(surfer.label("dry", PAD, sy + F(2), C_INK, ui.FONT_MID))
        self.ui.add(surfer.label("wet", W - PAD - F(34), sy + F(2), C_INK, ui.FONT_MID))
        self.mix = surfer.slider(PAD + F(44), sy, W - 2 * PAD - F(88), F(24))
        self.mix.callback = self.on_mix
        self.ui.add(self.mix)
        self.mix_out = surfer.label("", W // 2 - F(60), sy + F(28), C_DIM, ui.FONT_SMALL)
        self.ui.add(self.mix_out)

        # the pedals: one plate each, knobs in a row, laid out from the
        # widest so the row of five fits the width whatever the font
        top = sy + F(60)
        plate_h = KNOB + F(74)
        x = PAD
        self.knobs = {}
        self.switches = {}
        for pi, (name, knobs) in enumerate(PEDALS):
            sw = SWITCHES.get(name, ())
            pw = len(knobs) * (KNOB + GAP) + GAP + (SWITCH_W if sw else 0)
            if x + pw > W - PAD:            # a second row on a narrow screen
                x = PAD
                top += plate_h + PAD
            self.ui.add(surfer.rect(x, top, pw, plate_h, C_PEDAL))
            self.ui.add(surfer.rect(x, top, pw, F(4), PEDAL_COLOURS[pi % len(PEDAL_COLOURS)]))
            self.ui.add(surfer.label(name, x + F(10), top + F(8), C_HEAD, ui.FONT_MID))
            kx = x + GAP
            for kname, key, fn, init, show in knobs:
                self.ui.add(surfer.label(kname, kx, top + F(34), C_DIM, ui.FONT_SMALL))
                k = surfer.knob(kx, top + F(52), KNOB)
                k.value = init
                k.callback = self._turned(key, fn, show)
                self.ui.add(k)
                out = surfer.label(show(fn(init)), kx, top + F(52) + KNOB + F(2), C_INK, ui.FONT_SMALL)
                self.ui.add(out)
                self.knobs[key] = k
                self.outs[key] = out
                self.vals[key] = fn(init)
                kx += KNOB + GAP
            for si, (sname, skey) in enumerate(sw):
                sy_ = top + F(44) + si * F(40)
                cb = surfer.checkbox(kx, sy_)
                cb.callback = self._switched(skey)
                self.ui.add(cb)
                self.ui.add(surfer.label(sname, kx + F(34), sy_ + F(6), C_INK, ui.FONT_SMALL))
                self.switches[skey] = cb
                self.vals[skey] = 0
            x += pw + PAD

        note_y = top + plate_h + PAD
        self.note = surfer.label("", PAD, note_y, C_WARN, ui.FONT_MID)
        self.ui.add(self.note)
        # A desktop's input is the MICROPHONE, and opening it is what
        # makes the OS ask -- so it is a button, not something the app
        # does on its own the moment it appears.
        self.host_mic = c_amy is not None and hasattr(c_amy, "audio_in")
        self.mic_on = False
        if self.host_mic:
            self.mic_btn = surfer.button(W - PAD - F(150), note_y - F(4), F(150), F(40), "mic: off")
            self.mic_btn.callback = self.toggle_mic
            self.ui.add(self.mic_btn)
            self.note.set_text("the input here is the microphone")
        elif self._usb_input():
            self.note.set_text("the input here is the computer's audio, "
                               "over USB")
        elif not self._board_has_input():
            self.note.set_text("this build has no audio input "
                               "(TULIP_AMY_AUDIO_IN is 0): the pedals "
                               "are here, the signal is not")
        self.mix.value = 0.5
        self.on_mix(0.5)
        self.apply_all()

    # -- the wiring ---------------------------------------------------

    def _usb_input(self):
        """True where the USB gadget is feeding the host's playback into
        amy's input block -- a board with no ADC and a computer on the
        gadget port. While this app is up it asks the gadget's direct
        path into the mix to stand aside, or the dry slider would be
        doubled: the signal once through the gadget and once through
        the dry oscs."""
        try:
            return bool(c_usb is not None and c_usb.audio_monitor()[1])
        except Exception:      # noqa: BLE001
            return False

    def _board_has_input(self):
        try:
            return bool(c_amy.limits().get("audio_in", 1))
        except Exception:      # noqa: BLE001 — an old driver has no such key
            return True

    def _switched(self, key):
        def cb(on):
            self.vals[key] = 1 if on else 0
            self.apply(key)
        return cb

    def _turned(self, key, fn, show):
        def cb(v):
            self.vals[key] = fn(v)
            self.outs[key].set_text(show(self.vals[key]))
            self.apply(key)
        return cb

    def on_mix(self, v):
        # equal-power crossfade, so the middle is not a dip
        d = math.cos(v * math.pi / 2)
        w = math.sin(v * math.pi / 2)
        dry.volume(d)
        wet.volume(w)
        self.mix_out.set_text("dry %3d%%   wet %3d%%" % (round(100 * (1 - v)), round(100 * v)))

    def apply(self, key):
        v = self.vals
        if key in ("cutoff", "reso"):
            for i in range(2):
                self.wet.send(i, filter_type=amy.FILTER_LPF24,
                              filter_freq=v["cutoff"], resonance=v["reso"])
        elif key.startswith("dr_"):
            # bus scope: an event naming the bus and no osc configures the
            # bus's own stage, ahead of EQ, chorus, echo and reverb. THE
            # CRUSHER IS OFF UNLESS A KNOB ASKS: enabled at "24 bits, rate
            # 1" it is not transparent -- measured 2026-09-16 on the bench,
            # a 0.3 sine through it came out at 0.054, fifteen dB down --
            # so it is sent as 0 (amy's disable) until bits or rate move.
            crush = ([v["dr_bits"], v["dr_rate"]]
                     if v["dr_bits"] < 24 or v["dr_rate"] > 1 else 0)
            wet.fx(dist_clip=v["dr_clip"], dist_fold=v["dr_fold"],
                   dist_drive=v["dr_drive"], dist_mix=v["dr_mix"],
                   dist_crush=crush)
        elif key.startswith("rv_"):
            wet.fx(reverb=[v["rv_level"], v["rv_live"], v["rv_damp"], v["rv_xover"]])
        elif key.startswith("ch_"):
            wet.fx(chorus=[v["ch_level"], v["ch_delay"], v["ch_lfo"], v["ch_depth"]])
        elif key.startswith("ec_"):
            wet.fx(echo=[v["ec_level"], v["ec_time"], 743, v["ec_fb"], v["ec_tone"]])
        elif key.startswith("eq_"):
            wet.fx(eq=[v["eq_lo"], v["eq_mid"], v["eq_hi"]])

    def apply_all(self):
        for key in ("cutoff", "dr_drive", "rv_level", "ch_level", "ec_level", "eq_lo"):
            self.apply(key)

    # -- the hooks ------------------------------------------------------

    def frame(self):
        return True

    def toggle_mic(self):
        self.set_mic(not self.mic_on)

    def set_mic(self, on):
        if not self.host_mic:
            return
        try:
            c_amy.audio_in(on)
            self.mic_on = on
            self.mic_btn.label = "mic: on" if on else "mic: off"
        except Exception as e:          # noqa: BLE001 — no mic is a sentence, not a crash
            self.note.set_text("no microphone here: %s" % e)

    def activate(self):
        dry.unmute()
        wet.unmute()
        if c_usb is not None:
            # the input is ours while we are up: the gadget's direct path
            # (off at boot; somebody may have switched it on) stands aside
            # and comes back as it was found
            self.monitor_was = c_usb.audio_monitor()[0]
            c_usb.audio_monitor(False)

    def _hand_back(self):
        if c_usb is not None:
            c_usb.audio_monitor(self.monitor_was)

    def deactivate(self):
        dry.mute()
        wet.mute()
        self.set_mic(False)             # nobody listens to a mic they cannot see
        self._hand_back()

    def closing(self):
        self.set_mic(False)
        self._hand_back()
        dry.release()
        wet.release()


# kept on the module so the prompt can reach the running board:
# `sys.modules["pedals"].APP.vals`, its knobs, its apply()
APP = Pedals()
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
