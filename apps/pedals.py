"""pedals — the audio input, or another app, through a pedalboard.

    run("pedals")            # or the launcher's Music folder

Choose whose sound in the menu -- the audio input, any app that makes
sound, or the REPL, which is whatever was played at the prompt,
`play("song.mp3")` for one -- and tick the effects you want on it. EACH
HAS A PEDALBOARD OF ITS OWN, and they all run at once: reverb on the REPL
and a filter on gamma9001, and back and forth between them. They stay on
when you leave this app; quitting it plays everything plain again. The
live input is the exception, and is only heard while this is on screen.

A board with something ticked is a CHAIN: a synth.Tap on the app (or
amy's own AUDIO_IN0/1), two oscillators playing it into a Group, the
filter on the oscillators and everything else on the Group's bus. All of
it is amy's and costs this app nothing per frame. Nothing ticked is no
chain, and the app is mixed as it always was.

The DRY/WET slider is each board's too. Hard right is the pedals'
output, the sound itself included, since amy's effects mix into the bus
they are on. Anywhere else a second pair of oscillators plays the sound
with nothing on it, and the two are crossfaded.

THE BEAT TRACKER (drivers/beat_track.h) listens to a sound and says how
fast it is and where the next beat falls. Two things use it, both off to
begin with. `sync delay` is each board's own: the echo's time follows its
sound's tempo, as a 1/4, 1/8, 1/16 or 1/32 note. `sync sequencer` is the
machine's, since there is one sequencer: gamma9001, tb303 and the rest
play at the tempo of the sound chosen beside it, and on its beat. An app
that plays from the sequencer has the sequencer's tempo and needs no
listening to; and it cannot lead it, so choosing one does nothing.

The knobs are surfer's, one per parameter, each with its name above
and its value under it, retitled as it moves (a label's text can
change; its colour cannot). What each one maps to:

    filter  cutoff 40 Hz..12 kHz (log), resonance 0.5..8, 24 dB low pass
    drive   amy's distortion, on the wet BUS ahead of the other effects:
            drive 1..16x (log), mix, the bitcrusher's bits (24 = off)
            and sample-hold rate (1 = off), and two switches, clip and
            fold, since a stage is on or it is not
    reverb  level, liveness, damping, crossover 200 Hz..8 kHz (log)
    chorus  level, depth, LFO 0.05..5 Hz (log), max delay 40..1200 samples
    echo    level, time 20..743 ms, feedback 0..0.95, tone (filter coef)
    EQ      low, mid, high, -15..+15 dB

Every effect starts switched off, at settings you can hear when it is
switched on. Levels ride to the bus through `Group.fx()` in one message
per pedal; the filter rides the oscillators through `Oscs.send()`.

Where the input comes from is the board's business: the ADC on the
AMYboard shell and the PCM1808 rig, through `TULIP_AMY_AUDIO_IN` in
drivers/amy_hw.h -- or, on a board with no ADC and a computer on the
gadget port, THE COMPUTER'S AUDIO OVER USB: the gadget writes the host's
playback stream into amy's input block, where `AUDIO_IN0/1` read, and
this app asks its direct path into the mix to stand aside meanwhile
(`c_usb.audio_monitor(False)`, restored as it was on the way out; it is
off at boot), or the dry slider would carry the signal twice. A build with neither has no input and this app is
silent -- it says so on screen rather than leaving you turning knobs
on nothing. In a browser or on a mac it is the microphone, once that is
switched on: the checkbox under the page's window, or the Devices menu.
"""
import math

import surfer

import synth
import task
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
amy = synth.amy

C_BG = surfer.rgb(24, 22, 28)
C_PEDAL = surfer.rgb(38, 36, 46)
C_INK = surfer.rgb(232, 228, 236)
C_DIM = surfer.rgb(150, 146, 160)
C_HEAD = surfer.rgb(255, 196, 96)
C_WARN = surfer.rgb(255, 140, 80)
C_BEAT = surfer.rgb(240, 110, 130)
PEDAL_COLOURS = (surfer.rgb(96, 160, 255), surfer.rgb(120, 200, 120),
                 surfer.rgb(210, 120, 255), surfer.rgb(255, 150, 90),
                 surfer.rgb(240, 210, 80))

KNOB = 52              # the knob's size; 7.8 mm on the panel
GAP = 20               # between knobs in a pedal
SWITCH_W = 74          # a column of checkboxes beside a pedal's knobs
PAD = 10
BEAT_H = 90            # the beat tracker's plate

def _log(v, lo, hi):
    """a 0..1 knob to a log range"""
    return lo * math.pow(hi / lo, v)


def _lin(v, lo, hi):
    return lo + (hi - lo) * v


# a pedal's SWITCHES, drawn as a column of checkboxes after its knobs
SWITCHES = {"drive": (("clip", "dr_clip"), ("fold", "dr_fold"))}

# (pedal name, [(knob name, key, 0..1 -> value, initial 0..1, printer)])
PEDALS = (
    ("filter", (("cutoff", "cutoff", lambda v: _log(v, 40.0, 12000.0), 0.55,
              lambda x: "%d Hz" % x if x < 1000 else "%.1f kHz" % (x / 1000.0)),
             ("reso", "reso", lambda v: _lin(v, 0.5, 8.0), 0.2, lambda x: "%.1f" % x))),
    ("drive", (("drive", "dr_drive", lambda v: _log(v, 1.0, 16.0), 0.5, lambda x: "%.1fx" % x),
               ("mix", "dr_mix", lambda v: v, 1.0, lambda x: "%.2f" % x),
               ("bits", "dr_bits", lambda v: int(round(_lin(v, 2.0, 24.0))), 1.0,
                lambda x: "%d bit" % x if x < 24 else "off"),
               ("rate", "dr_rate", lambda v: int(round(_log(v, 1.0, 64.0))), 0.0,
                lambda x: "/%d" % x if x > 1 else "off"))),
    ("reverb", (("level", "rv_level", lambda v: v, 0.5, lambda x: "%.2f" % x),
                ("liveness", "rv_live", lambda v: v, 0.85, lambda x: "%.2f" % x),
                ("damping", "rv_damp", lambda v: v, 0.5, lambda x: "%.2f" % x),
                ("xover", "rv_xover", lambda v: _log(v, 200.0, 8000.0), 0.73,
                 lambda x: "%d Hz" % x if x < 1000 else "%.1f kHz" % (x / 1000.0)))),
    ("chorus", (("level", "ch_level", lambda v: v, 0.6, lambda x: "%.2f" % x),
                ("depth", "ch_depth", lambda v: v, 0.5, lambda x: "%.2f" % x),
                ("lfo", "ch_lfo", lambda v: _log(v, 0.05, 5.0), 0.5, lambda x: "%.2f Hz" % x),
                ("delay", "ch_delay", lambda v: _lin(v, 40.0, 1200.0), 0.24,
                 lambda x: "%d smp" % x))),
    ("echo", (("level", "ec_level", lambda v: v, 0.4, lambda x: "%.2f" % x),
              ("time", "ec_time", lambda v: _lin(v, 20.0, 743.0), 0.32, lambda x: "%d ms" % x),
              ("feedback", "ec_fb", lambda v: _lin(v, 0.0, 0.95), 0.32, lambda x: "%.2f" % x),
              ("tone", "ec_tone", lambda v: _lin(v, 0.0, 0.95), 0.0, lambda x: "%.2f" % x))),
    ("EQ", (("low", "eq_lo", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x),
            ("mid", "eq_mid", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x),
            ("high", "eq_hi", lambda v: _lin(v, -15.0, 15.0), 0.5, lambda x: "%+.1f dB" % x))),
)


NOTES = ("1/4", "1/8", "1/16", "1/32")      # a beat is a 1/4
ECHO_MAX = 1360         # ms the delay line holds: a 1/4 note at 44 BPM

PEDAL_OF = {}           # knob or switch -> its pedal
KNOB_OF = {}            # knob -> (0..1 -> value, printer)
for _p, _ks in PEDALS:
    for _n, _k, _f, _i, _s in _ks:
        PEDAL_OF[_k] = _p
        KNOB_OF[_k] = (_f, _s)
    for _n, _k in SWITCHES.get(_p, ()):
        PEDAL_OF[_k] = _p


class Board:
    """One source's settings, and its chain while it has one."""

    def __init__(self, name):
        self.name = name                # an app's, synth.REPL, or None
        self.on = {}                    # pedal -> True
        self.pos = {k: i for _p, ks in PEDALS for _n, k, _f, i, _s in ks}
        self.sw = {"dr_clip": 1, "dr_fold": 0}
        self.mix = 1.0
        self.sync = False               # the echo's time follows the tempo
        self.note = 1                   # ...as one of NOTES
        self.ms = None                  # ...which is this
        self.heard = False              # somebody wants its beat
        self.guess = self.sure = self.known = 0
        self.tap = self.wet = self.dry = None

    def listen(self, on):
        """Whether the beat tracker may be asked about this one."""
        self.heard = on
        self._tapped(self.wet is not None)

    def _tapped(self, chain):
        """An app needs a Tap for either, and it takes nothing by itself."""
        want = self.name is not None and (chain or self.heard)
        if want and self.tap is None:
            self.tap = synth.Tap(self.name)
        elif not want and self.tap is not None:
            self.tap.release()
            self.tap = None

    def beat(self):
        """c_amy.beat()'s eight for this sound. Only while listen()ing."""
        return c_amy.beat() if self.name is None else self.tap.beat()

    def bpm(self):
        """How fast it is, 0 if that is not known. Asked five times a
        second, and believed once it has said the same for two, or for
        five when it is not sure: the tracker's first guesses at a new
        song can be anything."""
        if self.name is not None and synth.sequenced(self.name):
            return synth.tempo()
        _n, bpm, conf = self.beat()[:3]
        if bpm and abs(bpm - self.guess) < 0.02 * bpm:
            self.sure += 1
        else:
            self.sure = 0
        self.guess = bpm
        if not bpm:
            self.known = 0
        elif self.sure >= (9 if conf > 0.35 else 25):
            self.known = bpm
        return self.known

    def follow(self, bpm):
        """The echo at this tempo. -> True if that moved it. Moving it is a
        click in what is ringing, so not for less than half a hundredth."""
        if not bpm:
            return False
        ms = min(60000.0 / bpm / (1 << self.note), ECHO_MAX)
        if self.ms and abs(ms - self.ms) < 0.005 * self.ms:
            return False
        self.ms = ms
        self.apply("echo")
        return True

    def ticked(self):
        return [p for p, _ in PEDALS if self.on.get(p)]

    def _pair(self, what):
        """Two oscillators playing the source into a Group of their own."""
        g = synth.Group("pedals %s %s" % (self.name or "input", what))
        if g.bus() is None:
            # No bus of its own is AMY's shared one, and that may be the
            # very sound we are taking: it would go round and round.
            g.release()
            raise ValueError("too many apps are making sound for another "
                             "set of pedals")
        o = g.Oscs(2)
        # amp=10 is x10, and the ten is amy's: every bus is scaled by
        # 0.1 x its volume on the way out (MAX_VOLUME is 11), the headroom
        # oscillators need to sum, which a pass-through does not. Ten puts
        # a full-scale input at the machine's full output with the master
        # at 1 -- the same ten the USB gadget's direct path adds. (On the
        # P4 that full output is half of int16: amy's ESP output stage
        # drops a bit after its clipper, for every sound alike.) An app's
        # sound comes out of the tap as loud as it would have gone into
        # the mix, so its amp is 1.
        if self.tap is None:
            how = [dict(wave=amy.AUDIO_IN0, amp=10.0), dict(wave=amy.AUDIO_IN1, amp=10.0)]
        else:
            how = [dict(wave=amy.CUSTOM, preset=self.tap.left, amp=1.0),
                   dict(wave=amy.CUSTOM, preset=self.tap.right, amp=1.0)]
        return g, o, how

    def start(self):
        if self.wet is not None:
            return
        self._tapped(True)
        try:
            self.wet, self.oscs, how = self._pair("wet")
        except Exception:
            self.stop()
            raise
        # the effects first, so the sound arrives into them
        for p, _ in PEDALS:
            self.apply(p)
        self.set_mix()
        for i in (0, 1):
            self.oscs.send(i, vel=1.0, pan=float(i), **how[i])

    def stop(self):
        for g in (self.wet, self.dry):
            if g is not None:
                g.fx(dist_clip=0, dist_fold=0, dist_crush=0, reverb=[0],
                     chorus=[0], echo=[0], eq=[0, 0, 0])
                g.release()
        self.wet = self.dry = None
        self._tapped(False)

    def val(self, key):
        if key == "ec_time" and self.sync and self.ms:
            return self.ms
        return KNOB_OF[key][0](self.pos[key])

    def set_mix(self):
        if self.wet is None:
            return
        v = self.mix
        if v < 1 and self.dry is None:
            self.dry, o, how = self._pair("dry")
            self.dry.volume(0)
            for i in (0, 1):
                o.send(i, vel=1.0, pan=float(i), **how[i])
        # equal-power crossfade, so the middle is not a dip. An app's two
        # halves add up to one instead: they are nearly the same sound
        # twice, and it should be no louder in the middle.
        if self.name is not None:
            d, w = 1 - v, v
        else:
            d = math.cos(v * math.pi / 2)
            w = math.sin(v * math.pi / 2)
        self.wet.volume(w)
        if self.dry is not None:
            self.dry.volume(d)

    def apply(self, pedal):
        if self.wet is None:
            return
        on, v, fx = self.on.get(pedal), self.val, self.wet.fx
        if pedal == "filter":
            for i in (0, 1):
                if on:
                    self.oscs.send(i, filter_type=amy.FILTER_LPF24,
                                   filter_freq=v("cutoff"), resonance=v("reso"))
                else:
                    self.oscs.send(i, filter_type=amy.FILTER_NONE)
        elif pedal == "drive":
            # bus scope: an event naming the bus and no osc configures the
            # bus's own stage, ahead of EQ, chorus, echo and reverb. THE
            # CRUSHER IS OFF UNLESS A KNOB ASKS: enabled at "24 bits, rate
            # 1" it is not transparent -- measured 2026-09-16 on the bench,
            # a 0.3 sine through it came out at 0.054, fifteen dB down --
            # so it is sent as 0 (amy's disable) until bits or rate move.
            if on:
                bits, rate = v("dr_bits"), v("dr_rate")
                fx(dist_clip=self.sw["dr_clip"], dist_fold=self.sw["dr_fold"],
                   dist_drive=v("dr_drive"), dist_mix=v("dr_mix"),
                   dist_crush=[bits, rate] if bits < 24 or rate > 1 else 0)
            else:
                fx(dist_clip=0, dist_fold=0, dist_crush=0)
        elif pedal == "reverb":
            fx(reverb=[v("rv_level"), v("rv_live"), v("rv_damp"), v("rv_xover")]
               if on else [0])
        elif pedal == "chorus":
            fx(chorus=[v("ch_level"), v("ch_delay"), v("ch_lfo"), v("ch_depth")]
               if on else [0])
        elif pedal == "echo":
            fx(echo=[v("ec_level"), v("ec_time"), ECHO_MAX, v("ec_fb"), v("ec_tone")]
               if on else [0])
        elif pedal == "EQ":
            fx(eq=[v("eq_lo"), v("eq_mid"), v("eq_hi")] if on else [0, 0, 0])


class Pedals(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("pedals", PAD, PAD, C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("choose whose sound, and tick the effects you want on it",
                                 PAD + 130, PAD + 12, C_DIM, ui.FONT_SMALL))
        self.monitor_was = None                # the direct path, as we found it
        self.shown = False
        self.source = None                     # an app's name, or the input
        self.menu = None                       # the dropdown, and what is in it
        self.names = []
        self.said = self.summed = None
        self.boards = {None: Board(None)}      # source -> its settings
        self.ticks = {}                        # pedal -> its checkbox
        self.outs = {}                         # key -> the label under the knob

        # the dry/wet slider, horizontal, the width of the board
        sy = PAD + 50
        self.ui.add(surfer.label("dry", PAD, sy + 2, C_INK, ui.FONT_MID))
        self.ui.add(surfer.label("wet", W - PAD - 34, sy + 2, C_INK, ui.FONT_MID))
        self.mix = surfer.slider(PAD + 44, sy, W - 2 * PAD - 88, 24)
        self.mix.callback = self.on_mix
        self.ui.add(self.mix)
        self.mix_out = surfer.label("", W // 2 - 60, sy + 28, C_DIM, ui.FONT_SMALL)
        self.ui.add(self.mix_out)

        # the pedals: one plate each, knobs in a row, laid out from the
        # widest so the row of five fits the width whatever the font
        top = sy + 60
        plate_h = KNOB + 82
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
            self.ui.add(surfer.rect(x, top, pw, 4, PEDAL_COLOURS[pi % len(PEDAL_COLOURS)]))
            # the whole top of the plate is the checkbox, as far as a
            # finger is concerned
            head = surfer.group(x, top)
            head.set_clip(pw, 42)
            head.add(surfer.label(name, 44, 12, C_HEAD, ui.FONT_MID))
            head.on_touch = self._headed(name)
            self.ui.add(head)
            cb = surfer.checkbox(x + 8, top + 8)
            cb.callback = self._ticked(name)
            self.ui.add(cb)
            self.ticks[name] = cb
            kx = x + GAP
            for kname, key, fn, init, show in knobs:
                self.ui.add(surfer.label(kname, kx, top + 42, C_DIM, ui.FONT_SMALL))
                k = surfer.knob(kx, top + 60, KNOB)
                k.value = init
                k.callback = self._turned(key)
                self.ui.add(k)
                out = surfer.label(show(fn(init)), kx, top + 60 + KNOB + 2, C_INK, ui.FONT_SMALL)
                self.ui.add(out)
                self.knobs[key] = k
                self.outs[key] = out
                kx += KNOB + GAP
            for si, (sname, skey) in enumerate(sw):
                sy_ = top + 50 + si * 40
                cb = surfer.checkbox(kx, sy_)
                cb.callback = self._switched(skey)
                self.ui.add(cb)
                self.ui.add(surfer.label(sname, kx + 34, sy_ + 6, C_INK, ui.FONT_SMALL))
                self.switches[skey] = cb
            x += pw + PAD

        note_y = top + plate_h + PAD
        self.build_beat(note_y)
        self.sum = surfer.label("", PAD, note_y + BEAT_H + 6, C_INK, ui.FONT_MID)
        self.ui.add(self.sum)
        self.note = surfer.label("", PAD, note_y + BEAT_H + 28, C_WARN, ui.FONT_MID)
        self.ui.add(self.note)
        # Where the host has a microphone, turning it on is the host's: the
        # checkbox under the web page's window, the Devices menu on a mac.
        # Off, the input is silence.
        if hasattr(c_amy, "audio_in"):
            self.about = ""
        elif self._usb_input():
            self.about = "the audio input here is the computer's audio, over USB"
        elif not self._board_has_input():
            self.about = "this board has no audio input; choose an app instead"
        else:
            self.about = ""
        self.show()
        self.refresh()
        self.ui.every(500, self.refresh)
        # the machine's timer and not the app's: what follows a tempo has
        # to go on following it with this app in the background
        self.clock = task.every(200, self.follow)

    def build_beat(self, y):
        """The beat tracker's plate: the delay on the left, the sequencer
        on the right, and what is heard under each."""
        self.seq_sync = False
        self.seq_from = None            # whose beat it is
        self.seq_menu = None
        self.seq_bpm = 0
        self.seq_push = 0.0             # how much off the tempo it is run
        self.seq_far = 0                # looks in a row the beats were apart
        self.seq_met = False
        self.beat_y = y
        w, half = W - 2 * PAD, W // 2
        self.ui.add(surfer.rect(PAD, y, w, BEAT_H, C_PEDAL))
        self.ui.add(surfer.rect(PAD, y, w, 4, C_BEAT))
        self.ui.add(surfer.label("beat tracker", PAD + 10, y + 10, C_HEAD, ui.FONT_MID))
        cy = y + 38
        self.sync_box = surfer.checkbox(PAD + 8, cy)
        self.sync_box.callback = self.set_sync
        self.ui.add(self.sync_box)
        lab = surfer.label("sync delay time to tempo", PAD + 44, cy + 7, C_INK, ui.FONT_SMALL)
        self.ui.add(lab)
        self.notes = surfer.radio(PAD + 44 + lab.w + 16, cy + 3, list(NOTES), False)
        self.notes.callback = self.set_note
        self.ui.add(self.notes)
        self.sync_out = surfer.label("", PAD + 44, cy + 32, C_DIM, ui.FONT_SMALL)
        self.ui.add(self.sync_out)
        self.seq_box = surfer.checkbox(half + 8, cy)
        self.seq_box.callback = self.set_seq
        self.ui.add(self.seq_box)
        lab = surfer.label("sync sequencer to the tempo of", half + 44, cy + 7,
                           C_INK, ui.FONT_SMALL)
        self.ui.add(lab)
        self.seq_menu_x = half + 44 + lab.w + 12
        self.seq_out = surfer.label("", half + 44, cy + 32, C_DIM, ui.FONT_SMALL)
        self.ui.add(self.seq_out)
        self.sync_say = self.seq_say = ""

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

    def choose(self, name):
        """Whose pedals are on the glass: an app's by its name,
        synth.REPL, or None for the audio input."""
        self.source = name
        if name not in self.boards:
            self.boards[name] = Board(name)
        self.show()
        self._listen()
        self.ui.soon(self.refresh)      # not from the menu's own handler

    @property
    def board(self):
        return self.boards[self.source]

    def show(self):
        """The widgets, as this board has them. Setting one from here does
        not call its callback."""
        b = self.board
        for key, k in self.knobs.items():
            k.value = b.pos[key]
            self.outs[key].set_text(KNOB_OF[key][1](b.val(key)))
        self._echo_time()
        for key, cb in self.switches.items():
            cb.value = bool(b.sw[key])
        for p, cb in self.ticks.items():
            cb.value = bool(b.on.get(p))
        self.mix.value = b.mix
        self._mix_text()
        self.sync_box.value = b.sync
        self.notes.value = b.note
        self._beat_text()

    # -- the beat tracker -----------------------------------------------

    def _hear(self):
        """Who has to be listened to: the boards whose delay is synced, and
        the sound the sequencer follows."""
        if self.seq_from not in self.boards:
            self.boards[self.seq_from] = Board(self.seq_from)
        for name, b in self.boards.items():
            b.listen(b.sync or (self.seq_sync and name == self.seq_from))

    def set_sync(self, on):
        b = self.board
        b.sync, b.ms = bool(on), None
        self.sync_box.value = b.sync
        try:
            self._hear()
        except ValueError as e:
            b.sync = self.sync_box.value = False
            ui.alert(str(e))
        b.apply("echo")                 # back to the knob, or on from it
        self.show()

    def set_note(self, i):
        b = self.board
        b.note, b.ms = i, None
        self.follow()
        self.show()

    def set_seq(self, on):
        self.seq_sync = bool(on)
        self.seq_box.value = self.seq_sync
        if self.seq_push:
            synth.tempo(synth.tempo())  # no longer pushed
        self.seq_bpm = self.seq_far = 0
        self.seq_push = 0.0
        self.seq_met = False
        try:
            self._hear()
        except ValueError as e:
            self.seq_sync = self.seq_box.value = False
            ui.alert(str(e))
        self._beat_text()

    def _seq_picked(self, i):
        self.seq_from = self.names[i]
        self.set_seq(self.seq_sync)

    def follow(self):
        """Five times a second, on screen or not."""
        moved = False
        for b in self.boards.values():
            if not b.heard:
                continue
            bpm = b.bpm()
            if b.sync:
                moved = (b.follow(bpm) and b is self.board) or moved
        if self.seq_sync:
            self._lead(self.boards[self.seq_from])
        if moved:
            self._echo_time()
        self._beat_text()

    def _lead(self, b):
        """The sequencer at this board's tempo, exactly, and on its beat.
        When the two are apart it runs a little fast or slow until they
        meet, and then at the tempo again: 4% to begin with, and 1% after,
        which nobody hears. A steady push and not a servo, because amy
        starts its tick again at every change of tempo -- a stream of them
        is a slow clock -- and because a song's beat is never quite sure."""
        if b.name is not None and synth.sequenced(b.name):
            return
        _n, heard, _c, _last, nxt, _o, _l, now = b.beat()
        bpm = b.known
        if not bpm:
            return
        if not self.seq_bpm or abs(bpm - self.seq_bpm) > 0.001 * bpm:
            self.seq_bpm = bpm
        bpm = self.seq_bpm
        push = self.seq_push
        beat = 60000.0 / bpm
        at = (synth.seq_tick() + 0.5 - synth.downbeat_tick()) % 48
        off = (nxt - now) - (48 - at) / 48.0 * beat     # ms we are early
        off = (off + beat / 2) % beat - beat / 2
        if push:
            if (off < 5 if push < 0 else off > -5) or abs(off) > beat * 0.48:  # there, or past it
                push = 0.0
                self.seq_far = 0
                self.seq_met = True
        elif abs(heard - bpm) > 0.01 * bpm:
            self.seq_far = 0            # that is another tempo's beat
        elif abs(off) > 20:
            self.seq_far += 1
            if self.seq_far >= 5:                       # a second of it
                push = (0.01 if self.seq_met else 0.04) * (-1 if off > 0 else 1)
        else:
            self.seq_far = 0
            self.seq_met = True
        if push != self.seq_push or synth.tempo() != bpm:
            self.seq_push = push
            synth.tempo(bpm, push)

    def _echo_time(self):
        """The knob, pointing at the time it has while the tempo sets it."""
        ms = self.board.val("ec_time")
        self.outs["ec_time"].set_text(KNOB_OF["ec_time"][1](ms))
        if self.board.sync:
            self.knobs["ec_time"].value = max(0.0, min(1.0, (ms - 20.0) / 723.0))

    def _beat_text(self):
        b = self.board
        if not b.sync:
            say = ""
        elif not b.ms:
            say = "listening..."
        else:
            say = "%.1f BPM: a %s note is %d ms" % (
                60000.0 / b.ms / (1 << b.note), NOTES[b.note], b.ms)
            if not b.on.get("echo"):
                say += " (echo is off)"
        if say != self.sync_say:
            self.sync_say = say
            self.sync_out.set_text(say)
        n = self.seq_from
        if not self.seq_sync:
            say = ""
        elif n is not None and synth.sequenced(n):
            say = "%s plays from the sequencer already" % n
        elif not self.seq_bpm:
            say = "listening..."
        else:
            say = "%.1f BPM" % self.seq_bpm
        if say != self.seq_say:
            self.seq_say = say
            self.seq_out.set_text(say)

    def tick(self, pedal, on):
        """Switch one effect on or off, for the board on the glass."""
        b = self.board
        b.on[pedal] = on
        self.ticks[pedal].value = on
        try:
            self._listen()
        except ValueError as e:         # nowhere to put it
            b.on[pedal] = False
            self.ticks[pedal].value = False
            ui.alert(str(e))
            return
        b.apply(pedal)
        self.ui.soon(self.refresh)

    def _ticked(self, pedal):
        return lambda on: self.tick(pedal, bool(on))

    def _headed(self, pedal):
        def hit(phase, x, y):
            if phase == 0:
                self.tick(pedal, not self.board.on.get(pedal))
        return hit

    def _picked(self, i):
        self.choose(self.names[i])

    def refresh(self):
        """The menu: it is made again when an app comes or goes."""
        live = synth.sources()
        names = [None] + live
        for n in (self.source, self.seq_from):
            if n not in names:
                names.append(n)                 # it may come back
        if names != self.names:
            if self.menu is not None:
                self.menu.node.destroy()
            self.names = names
            self.menu = surfer.dropdown(W - PAD - 220, PAD, 220,
                                        [n or "audio input" for n in names])
            self.menu.callback = self._picked
            self.ui.add(self.menu)
            if self.seq_menu is not None:
                self.seq_menu.node.destroy()
            x = self.seq_menu_x
            self.seq_menu = surfer.dropdown(x, self.beat_y + 40, min(190, W - PAD - 8 - x),
                                            [n or "audio input" for n in names])
            self.seq_menu.callback = self._seq_picked
            self.ui.add(self.seq_menu)
        at = names.index(self.seq_from)
        if self.seq_menu.value != at:
            self.seq_menu.value = at
        at = names.index(self.source)
        if self.menu.value != at:
            self.menu.value = at
        if self.source is None:
            say = self.about
        elif self.source not in live:
            say = "%s is not making any sound now" % self.source
        else:
            say = ""
        if say != self.said:
            self.said = say
            self.note.set_text(say)
        on = "     ".join("%s: %s" % (n or "audio input", ", ".join(b.ticked()))
                          for n, b in self.boards.items() if b.ticked())
        if on != self.summed:
            self.summed = on
            self.sum.set_text(on)

    def _listen(self):
        """Which boards have a chain: an app's while anything on it is
        ticked, the input's while this app is on screen and it is chosen
        or has something ticked. The USB gadget's direct path into the mix
        stands aside while the input is ours, and comes back as it was."""
        ours = False
        for name, b in self.boards.items():
            want = bool(b.ticked())
            if name is None:
                want = ours = self.shown and (want or self.source is None)
            if want:
                b.start()
            else:
                b.stop()
        if c_usb is None:
            return
        if ours and self.monitor_was is None:
            self.monitor_was = c_usb.audio_monitor()[0]
            c_usb.audio_monitor(False)
        elif not ours and self.monitor_was is not None:
            c_usb.audio_monitor(self.monitor_was)
            self.monitor_was = None

    def _switched(self, key):
        def cb(on):
            self.board.sw[key] = 1 if on else 0
            self.board.apply(PEDAL_OF[key])
        return cb

    def _turned(self, key):
        def cb(v):
            b = self.board
            b.pos[key] = v
            if key == "ec_time" and b.sync:     # a hand on it has it
                self.set_sync(False)
            self.outs[key].set_text(KNOB_OF[key][1](b.val(key)))
            b.apply(PEDAL_OF[key])
        return cb

    def _mix_text(self):
        v = self.board.mix
        self.mix_out.set_text("dry %3d%%   wet %3d%%" % (round(100 * (1 - v)), round(100 * v)))

    def on_mix(self, v):
        b = self.board
        b.mix = v
        try:
            b.set_mix()
        except ValueError as e:         # no bus for the dry half
            b.mix = self.mix.value = 1.0
            b.set_mix()
            ui.alert(str(e))
        self._mix_text()

    # -- the hooks ------------------------------------------------------

    def frame(self):
        return True

    def activate(self):
        self.shown = True
        self._listen()
        self.refresh()

    def deactivate(self):
        self.shown = False
        self._listen()

    def closing(self):
        self.shown = False
        task.cancel(self.clock)
        if self.seq_push:
            synth.tempo(synth.tempo())
        for b in self.boards.values():
            b.on = {}
            b.sync = b.heard = False
        self._listen()


# kept on the module so the prompt can reach the running board:
# `sys.modules["pedals"].APP.boards`
APP = Pedals()
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
