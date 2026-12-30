"""rack — a rack of effects for each app that makes sound.

    rack                     # at the prompt, or the launcher's Music folder

Choose a BUS at the top left: any app that makes sound, the REPL, which is
whatever was played at the prompt, `play("song.mp3")` for one, or the
audio input. It has a volume, and effects to tick. EACH BUS HAS A RACK OF
ITS OWN, and they all run at once: reverb on the REPL and a filter on
gamma9001, and back and forth between them. They stay on when you leave
this app; quitting it plays everything plain again. The live input is the
exception, and is only heard while this is on screen.

A bus with something ticked is a CHAIN: a synth.Tap on the app (or
amy's own AUDIO_IN0/1), two oscillators playing it into a Group, the
filter on the oscillators and everything else on the Group's bus. All of
it is amy's and costs this app nothing per frame. Nothing ticked is no
chain, and the app is mixed as it always was, at its volume here.

DRY/WET is each bus's too. All wet is the effects' output, the sound
itself included, since amy's effects mix into the bus they are on.
Anywhere else a second pair of oscillators plays the sound with nothing
on it, and the two are crossfaded.

THE METER is the bus on screen as it is heard, effects and volume and all.
0 is the most AMY can play; in the red it is being clipped.

THE BEAT TRACKER (drivers/beat_track.h) listens to the bus on screen and
says how fast it is and where the next beat falls. It can be out by a
factor of two, as they all can, and /2 and x2 put that right. Two things
use it. The echo's time can follow it, as the note picked beside its
knobs, on as many buses as you like. And ONE bus can lead the sequencer:
gamma9001, tb303 and the rest then play at its tempo and on its beat, and
ON ITS BAR: the tracker guesses which beat of four is the one, the
sequencer's bar is turned to it once, when the guess is first worth having,
and a pattern started after that comes in on the song's bar wherever it is
(Sequencer.hold). The guess is wrong often enough, by two beats mostly, that
`bar>` is beside the tempo: each press puts the sequencer's one a beat later.
What the tracker makes of the bus on screen is drawn along the bottom: see
BeatView.
An
app that plays from the sequencer has the sequencer's tempo and needs no
listening to; - and + change it. One with a sequencer of its own, parallax
say, keeps to that, and neither of them can lead.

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
per effect; the filter rides the oscillators through `Oscs.send()`.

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

import c_bus
import synth
import task
import ui
import vumeter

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
C_PLATE = surfer.rgb(38, 36, 46)
C_INK = surfer.rgb(232, 228, 236)
C_DIM = surfer.rgb(150, 146, 160)
C_HEAD = surfer.rgb(255, 196, 96)
C_WARN = surfer.rgb(255, 140, 80)
C_ON = surfer.rgb(70, 150, 120)
C_WARN_DIM = surfer.rgb(150, 96, 50)
C_OFF = surfer.rgb(58, 56, 70)
COLOURS = (surfer.rgb(96, 160, 255), surfer.rgb(120, 200, 120),
                 surfer.rgb(210, 120, 255), surfer.rgb(255, 150, 90),
                 surfer.rgb(240, 210, 80))

KNOB = F(52)             # the knob's size; 7.8 mm on the panel
GAP = F(20)              # between knobs in a plate
SWITCH_W = F(74)         # a column of checkboxes beside an effect's knobs
SYNC_W = F(116)          # the note buttons beside the echo's
PAD = F(10)
MENU_W = F(400)
BIG = F(64)              # volume and dry/wet
TOP_H = F(132)           # the bus's own plate, along the top


def _log(v, lo, hi):
    """a 0..1 knob to a log range"""
    return lo * math.pow(hi / lo, v)


def _lin(v, lo, hi):
    return lo + (hi - lo) * v


# a effect's SWITCHES, drawn as a column of checkboxes after its knobs
SWITCHES = {"drive": (("clip", "dr_clip"), ("fold", "dr_fold"))}

# (effect name, [(knob name, key, 0..1 -> value, initial 0..1, printer)])
EFFECTS = (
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


QUIET = 10             # looks, five a second, before it is not just a rest
NOTES = ("1/4", "1/8", "1/16", "1/32")      # a beat is a 1/4
BAR_SURE = 0.12     # the tracker's one, this far ahead of the next best
ECHO_MAX = 1360         # ms the delay line holds: a 1/4 note at 44 BPM

EFFECT_OF = {}           # knob or switch -> its effect
KNOB_OF = {}            # knob -> (0..1 -> value, printer)
for _p, _ks in EFFECTS:
    for _n, _k, _f, _i, _s in _ks:
        EFFECT_OF[_k] = _p
        KNOB_OF[_k] = (_f, _s)
    for _n, _k in SWITCHES.get(_p, ()):
        EFFECT_OF[_k] = _p


class Board:
    """One source's settings, and its chain while it has one."""

    def __init__(self, name):
        self.name = name                # an app's, synth.REPL, or None
        self.on = {}                    # effect -> True
        self.pos = {k: i for _p, ks in EFFECTS for _n, k, _f, i, _s in ks}
        self.sw = {"dr_clip": 1, "dr_fold": 0}
        self.mix = 1.0
        self.volume = 1.0
        self.sync = False               # the echo's time follows the tempo
        self.note = 1                   # ...as one of NOTES
        self.times = 1.0                # /2 and x2: ours, on what is heard
        self.ms = None                  # ...which is this
        self.heard = False              # somebody wants its beat
        self.quiet = 0                  # looks in a row there was no sound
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

    def sequencer(self):
        """The one it plays from, so its tempo is no guess, or None."""
        return None if self.name is None else synth.sequencer_of(self.name)

    def sequenced(self):
        """It plays from the common one, which it cannot lead."""
        return self.sequencer() is synth.common

    def set_volume(self, v):
        """Of the whole bus. The app's own buses have it for when there is
        no chain, and the chain has it at its end, where turning a bus
        down does not change what the drive does to it."""
        self.volume = v
        if self.name is not None:
            synth.app_volume(self.name, v)
        self.set_mix()

    def beat(self):
        """c_amy.beat()'s eight for this sound. Only while listen()ing."""
        return c_amy.beat() if self.name is None else self.tap.beat()

    def bar(self):
        """(one, confidence, sums): beat number n is a bar's first when
        (n - one) % 4 == 0, and has had sums[n % 4]. Only while
        listen()ing."""
        return c_amy.bar() if self.name is None else self.tap.bar()

    def bpm(self):
        """How fast it is, 0 if that is not known. Asked five times a
        second, and believed once it has said the same for two, or for
        five when it is not sure: the tracker's first guesses at a new
        song can be anything."""
        s = self.sequencer()
        if s is not None:
            return s.tempo()
        _n, bpm, conf, _l, _x, _o, level, _t = self.beat()
        self.quiet = 0 if level > 0.0005 else self.quiet + 1
        if bpm and abs(bpm - self.guess) < 0.02 * bpm:
            self.sure += 1
        else:
            self.sure = 0
        self.guess = bpm
        if not bpm or self.quiet >= QUIET:
            self.known = 0
        elif self.sure >= (9 if conf > 0.35 else 25):
            self.known = bpm
        return self.known * self.times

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
        return [p for p, _ in EFFECTS if self.on.get(p)]

    def _pair(self, what):
        """Two oscillators playing the source into a Group of their own."""
        # Ours by name: made from the prompt or a timer it would be the
        # REPL's, and a chain on the REPL would then swallow itself.
        prev = synth.owner("rack")
        try:
            g = synth.Group("rack %s %s" % (self.name or "input", what))
            bus = g.bus()
        finally:
            synth.owner(prev)
        if bus is None:
            # No bus of its own is AMY's shared one, and that may be the
            # very sound we are taking: it would go round and round.
            g.release()
            raise ValueError("too many apps are making sound for another "
                             "set of effects")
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
        for p, _ in EFFECTS:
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
        self.wet.volume(w * self.volume)
        if self.dry is not None:
            self.dry.volume(d * self.volume)

    def apply(self, effect):
        if self.wet is None:
            return
        on, v, fx = self.on.get(effect), self.val, self.wet.fx
        if effect == "filter":
            for i in (0, 1):
                if on:
                    self.oscs.send(i, filter_type=amy.FILTER_LPF24,
                                   filter_freq=v("cutoff"), resonance=v("reso"))
                else:
                    self.oscs.send(i, filter_type=amy.FILTER_NONE)
        elif effect == "drive":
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
        elif effect == "reverb":
            fx(reverb=[v("rv_level"), v("rv_live"), v("rv_damp"), v("rv_xover")]
               if on else [0])
        elif effect == "chorus":
            fx(chorus=[v("ch_level"), v("ch_delay"), v("ch_lfo"), v("ch_depth")]
               if on else [0])
        elif effect == "echo":
            fx(echo=[v("ec_level"), v("ec_time"), ECHO_MAX, v("ec_fb"), v("ec_tone")]
               if on else [0])
        elif effect == "EQ":
            fx(eq=[v("eq_lo"), v("eq_mid"), v("eq_hi")] if on else [0, 0, 0])


class BeatView:
    """What the beat tracker hears, and where it puts the beat and the bar.

    On the left the four beats of a bar, the one first. The one sounding is
    lit, and the height is how hard that beat has been hit lately, which is
    all the tracker has to go on: a second one as tall as the first is a
    guess that could go the other way. How far ahead the one is, is beside.

    On the right the last four bars of sound, swept over from the left like
    a heart monitor, as loud as it was. A line is a beat where the tracker
    had it, and a tall bright one the first of a bar: orange where it was
    sure enough for the sequencer to be put there, dull where it was not.
    Loud hits should be on lines. The marks along the foot are the
    sequencer's own beats and bars, for a bus that plays from one or leads
    it, so the two can be told apart."""

    BOX = F(30)
    BEATS = 16
    TALL = F(46)        # the sound; the sequencer's marks are under it
    H = F(58)

    def __init__(self, scr, x, y, w):
        self.boxes = []
        for i in range(4):
            bx = x + i * (self.BOX + F(4))
            img = surfer.image_new(self.BOX, self.TALL, 0)
            scr.own(img)
            s = surfer.sprite(img, bx, y)
            scr.add(s)
            lab = surfer.label("%d" % (i + 1), 0, y + self.TALL - 1, C_DIM, ui.FONT_SMALL)
            lab.x_pos = bx + (self.BOX - lab.w) // 2
            scr.add(lab)
            self.boxes.append([img, s, None])
        x0 = x
        x += 4 * (self.BOX + F(4)) + F(6)
        scr.add(surfer.label("ahead by", x, y, C_DIM, ui.FONT_SMALL))
        self.ahead = surfer.label("100%", x, y + F(17), C_INK, ui.FONT_MID)
        scr.add(self.ahead)
        x += F(62)
        self.beat_w = (w - (x - x0)) // self.BEATS
        self.w = self.beat_w * self.BEATS
        self.img = surfer.image_new(self.w, self.H, 0)
        scr.own(self.img)
        self.spr = surfer.sprite(self.img, x, y)
        scr.add(self.spr)
        self.clear()

    def clear(self):
        """Another bus, or nothing known any more."""
        self.img.fill(C_PLATE)
        self._publish()
        self.at = None                  # the last column drawn
        self.top = 0.05                 # the loudest lately: the full height
        self.seq = None
        self.said = None
        self.ahead.set_text("")
        self._boxes(None, 0, False)

    def _publish(self):
        self.img.flush()
        self.spr.damage()

    def _boxes(self, sums, lit, sure):
        """sums with the one first. Drawn only where one has changed."""
        most = max(sums) if sums else 0
        for i, box in enumerate(self.boxes):
            tall = int(sums[i] / most * self.TALL) if most > 0 else 0
            now = (tall, sums is not None and i == lit, sure)
            if now == box[2]:
                continue
            box[2] = now
            img = box[0]
            img.fill(C_PLATE)
            c = C_OFF
            if now[1]:
                c = C_HEAD if i == 0 else C_ON
            img.fill(c, 0, self.TALL - max(tall, 2), self.BOX, max(tall, 2))
            img.flush()
            box[1].damage()

    def show(self, level, beat, bar, seq):
        """Every frame: how loud it is, beat()'s and bar()'s answers, and
        the sequencer to compare with or None."""
        n, bpm, _c, _last, nxt, _o, _l, now = beat
        one, conf, sums = bar
        if not bpm:
            if self.at is not None:
                self.clear()
            return
        sure = conf >= BAR_SURE
        # beat number n is at nxt, so this is the time in beats
        t = n - (nxt - now) * bpm / 60000.0
        m = math.floor(t)
        self._boxes([sums[(one + i) % 4] for i in range(4)], (m - one) % 4, sure)
        say = "%d%%" % int(conf * 100 + 0.5)
        if say != self.said:
            self.said = say
            self.ahead.set_text(say)

        self.top = max(level, self.top * 0.9985, 0.01)
        bw, w = self.beat_w, self.w
        to = int(t * bw)
        if self.at is None or not 0 <= to - self.at < 2 * bw:
            # just starting, or the grid has been moved. It creeps back a
            # column now and then, which is waited out.
            if self.at is not None and 0 < self.at - to < bw:
                return
            self.at = to - 1
        if to == self.at:
            return
        img = self.img
        tall = int(level / self.top * self.TALL)
        for c in range(self.at + 1, to + 1):
            x = c % w
            img.fill(C_PLATE, x, 0, 1, self.H)
            if tall:
                img.fill(COLOURS[0], x, self.TALL - tall, 1, tall)
            if c % bw < 2:
                first = (c // bw - one) % 4 == 0
                if first:
                    img.fill(C_HEAD if sure else C_WARN_DIM, x, 0, 1, self.TALL)
                else:
                    img.fill(C_DIM, x, self.TALL // 2, 1, self.TALL // 2)
        self.at = to
        # the gap the sweep runs in
        for i in range(1, 9):
            img.fill(C_BG, (to + i) % w, 0, 1, self.H)
        self._sequencer(seq, to, bpm)
        self._publish()

    def _sequencer(self, seq, to, bpm):
        if seq is None:
            self.seq = None
            return
        ticks = seq.tick() - seq.downbeat_tick()
        k = ticks // 48
        if self.seq is not None and k != self.seq:
            # back to where in the frame it was
            back = (ticks % 48) / 48.0 * bpm / seq.tempo() * self.beat_w
            first = k % 4 == 0
            x = int(to - min(back, self.beat_w)) % self.w
            tall = self.H - self.TALL - 2 if first else 4
            img = self.img
            for i in (0, 1, 2) if first else (0, 1):
                img.fill(C_INK if first else C_DIM, (x - i) % self.w, self.H - tall, 1, tall)
        self.seq = k


class Rack(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.monitor_was = None                # the direct path, as we found it
        self.shown = False
        self.source = None                     # an app's name, or the input
        self.menu = None                       # the dropdown, and what is in it
        self.names = []
        self.said = self.summed = None
        self.boards = {None: Board(None)}      # source -> its settings
        self.ticks = {}                        # effect -> its checkbox
        self.outs = {}                         # key -> the label under the knob

        self.build_bus()

        # the effects: one plate each, knobs in a row
        top = PAD + TOP_H + PAD
        plate_h = KNOB + F(82)
        x = PAD
        self.knobs = {}
        self.switches = {}
        for pi, (name, knobs) in enumerate(EFFECTS):
            sw = SWITCHES.get(name, ())
            pw = (len(knobs) * (KNOB + GAP) + GAP + (SWITCH_W if sw else 0)
                  + (SYNC_W if name == "echo" else 0))
            if x + pw > W - PAD:            # a second row on a narrow screen
                x = PAD
                top += plate_h + PAD
            self.ui.add(surfer.rect(x, top, pw, plate_h, C_PLATE))
            self.ui.add(surfer.rect(x, top, pw, F(4), COLOURS[pi % len(COLOURS)]))
            # the whole top of the plate is the checkbox, as far as a
            # finger is concerned
            head = surfer.group(x, top)
            head.set_clip(pw, F(42))
            head.add(surfer.label(name, F(44), F(12), C_HEAD, ui.FONT_MID))
            head.on_touch = self._headed(name)
            self.ui.add(head)
            cb = surfer.checkbox(x + F(8), top + F(8))
            cb.callback = self._ticked(name)
            self.ui.add(cb)
            self.ticks[name] = cb
            kx = x + GAP
            for kname, key, fn, init, show in knobs:
                self.ui.add(surfer.label(kname, kx, top + F(42), C_DIM, ui.FONT_SMALL))
                k = surfer.knob(kx, top + F(60), KNOB)
                k.value = init
                k.callback = self._turned(key)
                self.ui.add(k)
                out = surfer.label(show(fn(init)), kx, top + F(60) + KNOB + F(2), C_INK, ui.FONT_SMALL)
                self.ui.add(out)
                self.knobs[key] = k
                self.outs[key] = out
                kx += KNOB + GAP
            for si, (sname, skey) in enumerate(sw):
                sy_ = top + F(50) + si * F(40)
                cb = surfer.checkbox(kx, sy_)
                cb.callback = self._switched(skey)
                self.ui.add(cb)
                self.ui.add(surfer.label(sname, kx + F(34), sy_ + F(6), C_INK, ui.FONT_SMALL))
                self.switches[skey] = cb
            if name == "echo":
                self.build_sync(kx, top + F(42))
            x += pw + PAD

        note_y = top + plate_h + PAD
        self.sum = surfer.label("", PAD, note_y + F(4), C_DIM, ui.FONT_MID)
        self.ui.add(self.sum)
        by = note_y + F(32)
        self.beats = (BeatView(self.ui, PAD, by, W - 2 * PAD)
                      if by + BeatView.H + F(2) <= H and W >= 800 else None)
        self.note = surfer.label("", PAD + F(12) + MENU_W + F(20), PAD + F(60), C_WARN, ui.FONT_SMALL)
        self.ui.add(self.note)
        # Where the host has a microphone, turning it on is the host's: the
        # checkbox under the web page's window, the Devices menu on a mac.
        # Off, the input is silence.
        if hasattr(c_amy, "audio_in"):
            self.about = ""
        elif self._usb_input():
            self.about = "the computer's audio, over USB"
        elif not self._board_has_input():
            self.about = "this board has no audio input"
        else:
            self.about = ""
        self.show()
        self.refresh()
        self.ui.every(500, self.refresh)
        # the machine's timer and not the app's: what follows a tempo has
        # to go on following it with this app in the background
        self.clock = task.every(200, self.follow)

    def build_bus(self):
        """The top plate: which bus, how loud, how wet, and its tempo."""
        self.lead = None                # [the source leading the sequencer]
        self.seq_bpm = 0
        self.seq_push = 0.0             # how much off the tempo it is run
        self.seq_far = 0                # looks in a row the beats were apart
        self.seq_met = False
        self.seq_barred = False         # its bar has been put on the song's
        self.seq_sure = 0               # looks in a row the bar was sure
        self.ui.add(surfer.rect(PAD, PAD, W - 2 * PAD, TOP_H, C_PLATE))
        self.ui.add(surfer.rect(PAD, PAD, W - 2 * PAD, F(4), C_HEAD))
        self.build_tempo(PAD + F(82))

        self.mains = {}
        x = W - PAD - F(12) - 2 * (BIG + F(24)) + F(12)
        for name, fn in (("volume", self.on_volume), ("dry/wet", self.on_mix)):
            self.ui.add(surfer.label(name, x + F(4), PAD + F(14), C_DIM, ui.FONT_SMALL))
            k = surfer.knob(x, PAD + F(32), BIG)
            k.callback = fn
            self.ui.add(k)
            out = surfer.label("", x + F(4), PAD + F(32) + BIG + F(4), C_INK, ui.FONT_SMALL)
            self.ui.add(out)
            self.mains[name] = (k, out)
            x += BIG + F(24)
        x = PAD + F(12) + MENU_W + F(20)
        self.vu = vumeter.Meter(self.ui, x, PAD + F(14),
                                W - PAD - F(12) - 2 * (BIG + F(24)) - F(8) - x, C_PLATE, C_DIM)

    def build_tempo(self, y):
        """The row about tempo. Which of the three it is depends on what the
        bus plays from: nothing we know of, so it is listened to, the common
        sequencer, or one of its own."""
        self.rows = {}
        self.row = self.bpm_say = None
        for kind, text, wide in (
                ("free", "use this bus's tempo for the common sequencer:", "000.0 BPM"),
                ("common", "Bus synced to common sequencer:", "000.0 BPM"),
                ("own", "Bus synced to their own sequencer:", "000.0 BPM")):
            g = surfer.group(PAD + F(12), y)
            x = 0
            if kind == "free":
                self.lead_box = surfer.checkbox(0, 0)
                self.lead_box.callback = self.set_lead
                g.add(self.lead_box)
                x = F(38)
            lab = surfer.label(text, x, F(4), C_INK, ui.FONT_MID)
            g.add(lab)
            x += lab.w + F(16)
            out = surfer.label(wide, x, F(-3), C_HEAD, ui.FONT_BIG)
            g.add(out)
            x += out.w + F(12)
            out.set_text("")
            for t, cb in {"free": (("/2", self._timesed(0.5)), ("x2", self._timesed(2.0)),
                                   ("bar>", self._bar_later)),
                          "common": (("-", self._stepped(-1)), ("+", self._stepped(1)))
                          }.get(kind, ()):
                b = surfer.button(x, F(-6), F(52), F(40), t)
                b.callback = cb
                g.add(b)
                x += F(60)
            g.hidden = True
            self.ui.add(g)
            self.rows[kind] = (g, out)

    def build_sync(self, x, y):
        """The notes the echo's time can be, beside its knobs. The one that
        is lit is the one it follows; press it again to let go."""
        self.ui.add(surfer.label("sync to tempo", x, y, C_DIM, ui.FONT_SMALL))
        self.notes = []
        bw, bh = (SYNC_W - F(20)) // 2, F(31)
        for i, text in enumerate(NOTES):
            g = surfer.group(x + (i % 2) * (bw + F(6)), y + F(18) + (i // 2) * (bh + F(4)))
            g.set_clip(bw, bh)
            r = surfer.rect(0, 0, bw, bh, C_OFF)
            g.add(r)
            lab = surfer.label(text, 0, 0, C_INK, ui.FONT_SMALL)
            lab.x_pos = (bw - lab.w) // 2
            lab.y_pos = (bh - lab.h) // 2
            g.add(lab)
            g.on_touch = self._noted(i)
            self.ui.add(g)
            self.notes.append(r)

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
        """Whose rack are on the glass: an app's by its name,
        synth.REPL, or None for the audio input."""
        self.source = name
        if self.beats is not None:
            self.beats.clear()
        if name not in self.boards:
            self.boards[name] = Board(name)
        self._hear()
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
        self._mains()
        for i, r in enumerate(self.notes):
            r.set_color(C_ON if b.sync and b.note == i else C_OFF)
        self.lead_box.value = self.lead == [self.source]
        self._bpm_text()

    # -- the beat tracker -----------------------------------------------

    def _hear(self):
        """Who has to be listened to: the bus on screen, for its readout,
        the buses whose echo follows it, and the one that leads."""
        for name, b in self.boards.items():
            need = b.sync or self.lead == [name]
            try:
                b.listen(need or (self.shown and name == self.source))
            except ValueError:
                b.heard = False         # there was no Tap to be had
                if need:
                    raise               # else it is a readout that is missing

    def set_sync(self, note):
        """The echo's time as NOTES[note] at this bus's tempo, or None."""
        b = self.board
        b.sync, b.ms = note is not None, None
        if note is not None:
            b.note = note
        try:
            self._hear()
        except ValueError as e:
            b.sync = False
            ui.alert(str(e))
        if b.sync:
            b.follow(b.bpm())
        b.apply("echo")                 # back to the knob, or on from it
        self.show()

    def _noted(self, i):
        def hit(phase, x, y):
            if phase == 0:
                b = self.board
                self.set_sync(None if b.sync and b.note == i else i)
        return hit

    def set_lead(self, on):
        """This bus leads the sequencer, or nothing does."""
        if on and self.board.sequencer() is not None:
            on = False                  # it has a tempo, and is not asked
        self.lead = [self.source] if on else None
        self._lost()
        try:
            self._hear()
        except ValueError as e:
            self.lead = None
            ui.alert(str(e))
        synth.common.hold(self.lead is not None)
        self.show()

    def _lost(self):
        """The sequencer starts again at finding the beat."""
        if self.seq_push:
            synth.tempo(synth.tempo())  # no longer pushed
        self.seq_bpm = self.seq_far = self.seq_err = 0
        self.seq_push = 0.0
        self.seq_met = False
        self.seq_barred = False
        self.seq_sure = 0

    def _lap(self, b):
        """A beat of what is heard, in the sequencer's ticks, a beat of
        its own at the most: what its bar can be turned by."""
        return max(12, int(48 * min(1.0, b.times) + 0.5))

    def _bar_later(self, _on):
        """bar>: the sequencer's one a beat later, and the tracker is not
        asked again."""
        if self.lead != [self.source]:
            return
        synth.common.turn(self._lap(self.board))
        self.seq_barred = True

    def _bar(self, b, n, lead_ms, beat):
        """The sequencer's bar onto the one heard, once the tracker is sure
        of it for two seconds. The beat coming, number n, is beat
        (n - one) % 4 of the song's bar; where the sequencer will be in its
        own bar then is turned to match, by whole beats."""
        one, conf, _sums = b.bar()
        self.seq_sure = self.seq_sure + 1 if conf >= BAR_SURE else 0
        if self.seq_sure < 10:
            return
        lap = self._lap(b)
        pos = (synth.seq_tick() + 0.5 + lead_ms / beat * 48.0 - synth.downbeat_tick()) % 192
        want = ((n - one) % 4) * 48.0 * b.times % 192
        k = int((pos - want) % 192 / lap + 0.5) * lap % 192
        if k and synth.seq_tick() < k:
            return                      # too soon after boot to go back
        synth.common.turn(k)
        self.seq_barred = True

    def _timesed(self, by):
        def cb(_on):
            b = self.board
            if b.sequencer() is not None or not 0.25 <= b.times * by <= 4:
                return
            b.times *= by
            b.ms = None
            if self.lead == [self.source]:
                self._lost()
            self.follow()
            self.show()
        return cb

    def _stepped(self, way):
        """The common tempo to the next half BPM. Whatever was leading it
        has let go: this is somebody saying what it should be."""
        def cb(_on):
            half = synth.tempo() * 2
            half = math.floor(half + 0.01) + 1 if way > 0 else math.ceil(half - 0.01) - 1
            if self.lead:
                self.lead = None
                self._lost()
                self._hear()
                synth.common.hold(False)
            synth.tempo(max(40.0, min(240.0, half / 2)))
            self.show()
        return cb

    def follow(self):
        """Five times a second, on screen or not."""
        moved = False
        for b in self.boards.values():
            if not b.heard:
                continue
            bpm = b.bpm()
            if b.sync:
                moved = (b.follow(bpm) and b is self.board) or moved
        if self.lead:
            self._lead(self.boards[self.lead[0]])
        if moved:
            self._echo_time()
        self._bpm_text()

    def _lead(self, b):
        """The sequencer at this board's tempo, exactly, and on its beat.
        When they do not agree yet it runs 4% fast or slow until they do.
        After that it is held there, by so little that nobody hears it: half
        a percent at most, and a hundredth is usual."""
        if b.sequencer() is not None:
            return
        n, heard, _c, _last, nxt, _o, _l, now = b.beat()
        bpm = b.known * b.times
        if not bpm:
            return
        if not self.seq_bpm or abs(bpm - self.seq_bpm) > 0.001 * bpm:
            self.seq_bpm = bpm
        bpm = self.seq_bpm
        push = self.seq_push
        beat = 60000.0 / bpm
        at = (synth.seq_tick() + 0.5 - synth.downbeat_tick()) % 48
        off = (nxt - now) - (48 - at) / 48.0 * beat     # ms we are early
        # at half the tempo heard, every other beat of it is ours, and
        # either will do
        lap = min(beat, beat * b.times)
        off = (off + lap / 2) % lap - lap / 2
        if abs(heard * b.times - bpm) > 0.01 * bpm:
            pass                        # that is another tempo's beat
        elif not self.seq_met:
            if abs(off) < 6 or push * off > 0:          # there, or past it
                self.seq_met, self.seq_err, push = True, 0.0, 0.0
            elif not push:
                push = -0.04 if off > 0 else 0.04
        else:
            # a tick is 10 ms and so is a look at it: go by several
            self.seq_err += 0.15 * (off - self.seq_err)
            self.seq_far = self.seq_far + 1 if abs(off) > 60 else 0
            e = self.seq_err
            push = 0.0 if abs(e) < 2 else max(-0.005, min(0.005, -e / 4000.0))
            if abs(push - self.seq_push) < 0.0003 and push:
                push = self.seq_push
            if self.seq_far >= 10:                      # two seconds of it
                self.seq_far, self.seq_met, push = 0, False, 0.0
            elif not self.seq_barred and abs(e) < 20:
                self._bar(b, n, nxt - now, beat)
        if push != self.seq_push or synth.tempo() != bpm:
            self.seq_push = push
            synth.tempo(bpm, push)

    def _echo_time(self):
        """The knob, pointing at the time it has while the tempo sets it."""
        ms = self.board.val("ec_time")
        self.outs["ec_time"].set_text(KNOB_OF["ec_time"][1](ms))
        if self.board.sync:
            self.knobs["ec_time"].value = max(0.0, min(1.0, (ms - 20.0) / 723.0))

    def _bpm_text(self):
        b = self.board
        q = b.sequencer()
        row = "free" if q is None else "common" if q is synth.common else "own"
        bpm = q.tempo() if q else b.known * b.times
        if bpm:
            say = "%.1f BPM" % bpm
        else:
            say = "listening..." if b.heard and b.quiet < QUIET else "no audio..."
        if row != self.row:
            for kind, (g, _out) in self.rows.items():
                g.hidden = kind != row
            self.row, self.bpm_say = row, None
        if say != self.bpm_say:
            self.bpm_say = say
            self.rows[row][1].set_text(say)

    def tick(self, effect, on):
        """Switch one effect on or off, for the board on the glass."""
        b = self.board
        b.on[effect] = on
        self.ticks[effect].value = on
        try:
            self._listen()
        except ValueError as e:         # nowhere to put it
            b.on[effect] = False
            self.ticks[effect].value = False
            ui.alert(str(e))
            return
        b.apply(effect)
        self.ui.soon(self.refresh)

    def _ticked(self, effect):
        return lambda on: self.tick(effect, bool(on))

    def _headed(self, effect):
        def hit(phase, x, y):
            if phase == 0:
                self.tick(effect, not self.board.on.get(effect))
        return hit

    def _picked(self, i):
        self.choose(self.names[i])

    def refresh(self):
        """The menu: it is made again when an app comes or goes."""
        live = synth.sources()
        names = [None] + live
        for n in [self.source] + (self.lead or []):
            if n not in names:
                names.append(n)                 # it may come back
        if names != self.names:
            if self.menu is not None:
                self.menu.node.destroy()
            self.names = names
            # the one thing on the screen everything else is about, so big
            surfer.widget_font(ui.FONT_BIG)
            self.menu = surfer.dropdown(PAD + F(12), PAD + F(18), MENU_W,
                                        [n or "audio input" for n in names])
            surfer.widget_font(ui.FONT_SMALL)
            self.menu.callback = self._picked
            self.ui.add(self.menu)
        at = names.index(self.source)
        if self.menu.value != at:
            self.menu.value = at
        if self.source is not None and self.source not in live:
            self.board.quiet = QUIET    # it is not there to be heard
            self.board.known = 0
            self._bpm_text()
        say = self.about if self.source is None else ""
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
            self.board.apply(EFFECT_OF[key])
        return cb

    def _turned(self, key):
        def cb(v):
            b = self.board
            b.pos[key] = v
            if key == "ec_time" and b.sync:     # a hand on it has it
                self.set_sync(None)
            self.outs[key].set_text(KNOB_OF[key][1](b.val(key)))
            b.apply(EFFECT_OF[key])
        return cb

    def _mains(self):
        b = self.board
        for name, v, pos in (("volume", b.volume, b.volume / 2.0),
                             ("dry/wet", b.mix, b.mix)):
            k, out = self.mains[name]
            k.value = pos
            out.set_text("%d%%" % round(100 * v))

    def on_volume(self, v):
        # the middle is as it was, with a notch there to find again
        v *= 2.0
        self.board.set_volume(1.0 if abs(v - 1.0) < 0.04 else v)
        self.mains["volume"][1].set_text("%d%%" % round(100 * self.board.volume))

    def on_mix(self, v):
        b = self.board
        b.mix = v
        try:
            b.set_mix()
        except ValueError as e:         # no bus for the dry half
            b.mix = self.mains["dry/wet"][0].value = 1.0
            b.set_mix()
            ui.alert(str(e))
        self.mains["dry/wet"][1].set_text("%d%%" % round(100 * b.mix))

    # -- the hooks ------------------------------------------------------

    def frame(self):
        b = self.board
        left, right = synth.meter(self.source, b.wet, b.dry)
        self.vu.show(left, right)
        if self.beats is not None and b.heard:
            q = b.sequencer()
            if q is None and self.lead == [self.source]:
                q = synth.common
            self.beats.show(max(left, right), b.beat(), b.bar(), q)
        return True

    def activate(self):
        self.shown = True
        self._listen()
        self._hear()
        self.refresh()

    def deactivate(self):
        self.shown = False
        c_bus.meter(0)
        self._listen()
        self._hear()

    def closing(self):
        self.shown = False
        c_bus.meter(0)
        task.cancel(self.clock)
        self._lost()
        self.lead = None
        synth.common.hold(False)
        for b in self.boards.values():
            b.on = {}
            b.sync = b.heard = False
            b.set_volume(1.0)
        self._listen()


# kept on the module so the prompt can reach the running board:
# `sys.modules["rack"].APP.boards`
APP = Rack()
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
