# TB-303 — a Roland TB-303 Bass Line for Tulip 2, panel and all.
#
# The synth is genuinely simple, which is the joke of the machine: ONE
# oscillator (saw or square) through a resonant lowpass, with the filter
# swept by an envelope. Everything people mean by "acid" comes from four
# knobs (cutoff, resonance, env mod, decay), the accent, and the slide.
# So the sound is one AMY osc:
#
#   wave=SAW_DOWN/PULSE  ->  FILTER_LPF24  ->  out
#   filter_freq = {const: CUT OFF, eg1: ENV MOD, vel: ACCENT}
#   bp1 (eg1)   = instant open, decay set by DECAY
#
# The pattern lives in AMY's C sequencer, one tagged periodic event per
# step (plus one note-off), the way gamma9001 does it — so the groove
# keeps running with zero per-frame Python, and keeps running when you
# switch away to the REPL. SLIDE suppresses a step's note-off and gives
# the next note-on a portamento, which is exactly what the hardware does.
#
# The AMY numbers are ALLOCATED through `synth`, never picked: this app
# was first written with a hand-chosen TAG_BASE and lost every event to
# AMY's 256-slot ceiling, which is the exact class of bug that module
# exists to end.
#
# The panel is the real layout: three bands, six sound knobs over a
# silver top, the two big selector knobs in the middle, and the black
# keyboard section with its lamps. The LED and selector-knob widgets in
# surfer were added for this.
#
# With no AMY (web) every allocation still succeeds and every send is
# dropped, so there is one code path here rather than a SND guard per
# function — the panel just runs silent.
import math
import time

import surfer

import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit          # a length from the 1024x546 layout, on this screen

FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG
FONT_MID = ui.FONT_MID

# ---- the paint. A 303 is warm grey-silver with a black key section, red
# lamps and orange-red legends for the step numbers.
SILVER = surfer.rgb(202, 200, 190)
SILVER_D = surfer.rgb(176, 174, 165)
BLACK = surfer.rgb(26, 25, 27)
CASE = surfer.rgb(58, 56, 56)
INK = surfer.rgb(40, 40, 44)
INK_L = surfer.rgb(226, 226, 222)
RED = surfer.rgb(226, 84, 44)
LAMP = surfer.rgb(255, 46, 32)
KEY_W = surfer.rgb(224, 222, 214)
KEY_B = surfer.rgb(40, 39, 42)
BTN_TAN = surfer.rgb(206, 190, 160)
# The two big selectors and the tempo/volume knobs are DARK on the real
# machine, and they have to be here for a reason beyond period accuracy:
# surfer's knob art is A8, so the tint IS the widget's colour, and the
# default is a pale chrome that all but disappears on this panel. A light
# widget on a light background cannot be rescued by its art — the answer
# is a tint with contrast, which is also what Roland did.
KNOB_DK = surfer.rgb(96, 94, 96)

NUM_STEPS = 16
NUM_PATTERNS = 8

TICK = 12                     # AMY runs 48 PPQ, so a 16th is 12 ticks
LOOP = NUM_STEPS * TICK
GATE = TICK // 2              # a 303's gate is about half a step
SLIDE_MS = 60

# A 303 is ONE oscillator and 16 steps, so that is exactly what it asks
# for: a single raw osc (not a Synth — the whole instrument is one voice
# with hand-built envelopes, and a polyphonic allocator would only get in
# the way of the slide) and two sequencer slots per step, a note-on and
# its note-off.
#
# NOT oneshot: unlike gamma9001's drum hits, this osc is a STANDING
# configuration that messages nudge — wave, filter, envelopes — so the
# accumulated state is exactly what unmute() should put back.
#
# There is no mute on deactivate, deliberately: like gamma9001, the box
# keeps playing while you are in the REPL. Only the note played by HAND
# is stopped, because that one would hang.
amy = synth.amy               # constants; every send goes through `snd`
snd = synth.Group("tb303")
voice = snd.Oscs(1)
seq = snd.Seq(NUM_STEPS * 2)

# 13 keys, C..C. The layout is a real keyboard: white keys sit side by
# side, black keys straddle the gaps.
NOTES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B", "C")
SEMIS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12)
IS_BLACK = (0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0, 0)
# computer keyboard, tracker style, so you can play it without a mouse
KEYMAP = {"a": 0, "w": 1, "s": 2, "e": 3, "d": 4, "f": 5, "t": 6,
          "g": 7, "y": 8, "h": 9, "u": 10, "j": 11, "k": 12}

MODES = ("TRACK WRITE", "TRACK PLAY", "PATTERN PLAY", "PATTERN WRITE")
M_TRK_WRITE, M_TRK_PLAY, M_PAT_PLAY, M_PAT_WRITE = 0, 1, 2, 3

def _empty():
    """One pattern: 16 steps of [note, accent, slide], note None = rest."""
    return [[None, False, False] for _ in range(NUM_STEPS)]


state = {
    "patterns": [_empty() for _ in range(NUM_PATTERNS)],
    "pattern": 0,
    "transpose": 0,
    "phase": 0,                # absolute tick of step 0 -- set by RUN
    "mode": M_PAT_PLAY,
    "cursor": 0,
    "playing": False,
    "bpm": 132.0,
    # the six knobs, 0..1 as they come off the widgets
    "tuning": 0.5, "cutoff": 0.42, "reso": 0.62, "envmod": 0.55,
    "decay": 0.35, "accent": 0.5, "volume": 0.6,
    "wave": 0,                 # 0 = saw, 1 = square
    "function": False,         # the shift lamp
    "pitch_mode": False,       # keys transpose instead of writing
    "_bar": -1,                # last bar seen, for TRACK PLAY chaining
    "_next": 0,                # silent-UI fallback clock
    "_step": 0,
}


def pat():
    return state["patterns"][state["pattern"]]


# --------------------------------------------------------------- sound
def cutoff_hz():
    """100 Hz .. 4 kHz, log — a 303's filter never opens all the way."""
    return 100.0 * (40.0 ** state["cutoff"])


# AMY clamps the filter's FLOOR (MIN_FILTER_LOGFREQ) but not its ceiling, and
# filter_freq combines in the log domain — so ENV MOD and ACCENT each ADD
# octaves on top of the knob. With cutoff, env mod and accent all up that
# reached ~6 MHz, the LPF24 coefficients went unstable and the output
# saturated at full scale (measured: peak 255.98 against 0.5 nominal). So
# the octaves get shared out from what is left below this ceiling, which is
# also how the hardware behaves: with the filter already open there is
# nothing for the envelope to open.
FILTER_CEIL_HZ = 11000.0


def env_octaves():
    """(env mod, accent) octaves that together stay under the ceiling."""
    head = math.log(FILTER_CEIL_HZ / cutoff_hz(), 2)
    eg1 = min(6.5 * state["envmod"], head)
    vel = min(2.5 * state["accent"], max(0.0, head - eg1))
    return eg1, vel


def decay_ms():
    return int(60 + 1800 * state["decay"] ** 2)


def snd_params():
    """Push the six knobs at the one oscillator. Called on every knob
    move: it is one AMY message, not a rebuild of the pattern."""
    voice.send(0,
             wave=amy.SAW_DOWN if state["wave"] == 0 else amy.PULSE,
             duty=0.5,
             filter_type=amy.FILTER_LPF24,
             # Measured: AMY's LPF24 at Q 8 self-oscillates and the patch
             # peaked at 256 (full-scale saturation) with everything
             # cranked. 5.0 is as far as it goes before that, and the gain
             # below compensates for the corner boost on the way up.
             resonance=0.7 + 4.3 * state["reso"] ** 1.5,
             # const = the knob, eg1 = the sweep, vel = how much an accent
             # brightens it (the 303's accent is louder AND brighter)
             filter_freq=dict(zip(("const", "eg1", "vel"),
                                  (cutoff_hz(),) + env_octaves())),
             # amp's const is an overall LINEAR gain, and a resonant
             # lowpass adds a lot of it around the corner — so the gain
             # comes down as RESONANCE goes up, which is the difference
             # between an acid line and a fuzz box.
             amp="%f,0,1,1" % (0.62 / (1.0 + 1.3 * state["reso"])),
             # amp: a gate, not a shape. The DECAY knob is the FILTER's.
             bp0="0,1,3000,0.9,8,0",
             bp1="0,1,%d,0,10,0" % decay_ms(),
             # TUNING is +/- a semitone of detune, as on the hardware
             freq="%f,1,0,0,0,0,1" % (440.0 * 2.0 ** ((state["tuning"] - 0.5) / 6.0)))


def snd_step(st):
    """(Re)write one step's two sequencer events. A rest deletes them.

    SLIDE is the interesting one: it suppresses this step's note-off so
    the oscillator never retriggers, and hands the NEXT note-on a
    portamento — which is how a 303 slides, and why a slide into a rest
    still has to release."""
    s = pat()[st]
    if s[0] is None:
        seq.clear(st * 2)
        seq.clear(st * 2 + 1)
        return
    prev = pat()[(st - 1) % NUM_STEPS]
    sliding_in = prev[2] and prev[0] is not None
    nxt = pat()[(st + 1) % NUM_STEPS]
    hold = s[2] and nxt[0] is not None      # slide into a real note: no off
    note = s[0] + state["transpose"]
    ph = state["phase"]        # step 0 is on the machine's shared downbeat
    seq.set(st * 2, tick=ph + st * TICK, period=LOOP,
            synth=voice.number, osc=0, note=note,
            vel=1.0 if s[1] else 0.55,
            portamento=SLIDE_MS if sliding_in else 0)
    if hold:
        seq.clear(st * 2 + 1)
    else:
        seq.set(st * 2 + 1, tick=ph + st * TICK + GATE, period=LOOP,
                synth=voice.number, osc=0, vel=0)


def snd_pattern():
    for st in range(NUM_STEPS):
        snd_step(st)


def snd_transport(on):
    """RUN/STOP owns OUR EVENTS, not the machine's clock.

    sequencer_run=0 would stop every other app's pattern too — the whole
    point of leaving a drum machine and a bass line running together is
    that they stay in step, and one of them being switched off should not
    take the other with it. Muting the Seq deletes our slots and
    remembers them; unmuting writes them back exactly as they were, so
    edits made while stopped are already there when you start."""
    if on:
        # Step 0 goes on the machine's SHARED DOWNBEAT: alone that is
        # "the bar starts now", beside music already playing it adopts
        # that music's anchor, so the line comes in on the shared bar.
        state["phase"] = synth.downbeat()
        seq.unmute()
        snd_pattern()
        synth.send(sequencer_run=1)   # idempotent: the clock always runs
    else:
        seq.mute()
        snd_release()


def snd_play(note):
    """One live note, for playing the keyboard by hand. It merges into the
    osc's remembered state, which is why snd_release() below matters: a
    held note left in that state would come back with the app."""
    voice.send(0, note=note + state["transpose"], vel=0.9)


def snd_release():
    # Guarded because QUIT RUNS closing AND THEN deactivate: closing has
    # already handed the oscillator back by the time deactivate asks for
    # a note-off, and sending to a released Alloc raises rather than
    # being ignored (synth.py's _check, which is what catches a real
    # use-after-release). That ordering is deliberate in ui.quit() -- a
    # refused quit must not leave the app hidden -- so the contract is
    # that deactivate stays safe to run after closing. Without this,
    # quitting tb303 raised `ValueError: oscs was released` and the task
    # bar's red x printed a traceback.
    if voice.live:
        voice.send(0, vel=0)


def snd_silence():
    """Quit: hand back the oscillator, the slots and the transport. off()
    is vel=0 AND WAVE_OFF, because this osc runs through a resonant filter
    that can hum on after the note ends."""
    snd.release()
    synth.send(sequencer_run=1)   # the global transport stays running


# ------------------------------------------------------------------ ui
def tappable(node, fn):
    """Call fn() on a tap — a release near the press. The keyboard is
    drawn from RECTS rather than button widgets: a 303's keys are piano
    shaped, white columns with black ones straddling the joins, and no
    amount of 9-patch chrome gets there."""
    down = [0, 0]

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
        elif phase == surfer.TOUCH_UP:
            dx, dy = x - down[0], y - down[1]
            if dx * dx + dy * dy < 64:
                fn()
    node.on_touch = touch


class Tb303(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, CASE))

        def lab(s, x, y, c=INK, f=FONT_SMALL):
            n = surfer.label(s, x, y, c, f)
            root.add(n)
            return n

        def clab(s, cx, y, c=INK, f=FONT_SMALL):
            """Centred label — MEASURED, not estimated. A label node carries
            the width of its own text once it is built, so this is exact at
            any face. Guessing px-per-glyph was fine right up until the house
            font changed under it and every legend drifted into its
            neighbour."""
            n = lab(s, 0, int(y), c, f)
            n.x_pos = int(cx - n.w // 2)
            return n

        # tulip's own chrome owns the top right, so the machine starts below it
        TOP = F(36)
        # the fixed-size art (a knob's frames, a selector's, a lamp) sits
        # centred in its slot when the slot grows; 0 on a 1024 screen
        K40 = (F(40) - 40) // 2
        K64 = (F(64) - 64) // 2
        KSEL = (F(56) - 56) // 2
        KLED = (F(16) - 16) // 2
        # a nudge where the bigger face outgrew a gap the 1024 panel
        # already ran tight; 0 on a 1024 screen
        def X(n):
            return n if ui.FIT > 1.0 else 0

        # ============================================== band 1: the sound
        root.add(surfer.rect(F(10), TOP, W - F(20), F(104), SILVER))
        lab("Roland", F(24), TOP + F(32), INK, FONT_BIG)
        lab("Bass Line", F(796), TOP + F(58), INK, FONT_BIG)
        root.add(surfer.rect(F(132), TOP, 1, F(104), SILVER_D))
        root.add(surfer.rect(F(728), TOP, 1, F(104), SILVER_D))

        for i, s in enumerate(("MIX IN", "WAVEFORM", "SYNC IN")):
            clab(s, F(156 + i * 66), TOP + F(8))
        for i, s in enumerate(("CV", "GATE", "PHONE", "OUT", "DC 9V")):
            clab(s, F(758 + i * 46), TOP + F(8))
            root.add(surfer.rect(F(752 + i * 46), TOP + F(22), F(12), F(12),
                                 surfer.rgb(70, 70, 74)))

        # WAVEFORM is a two-position switch on the hardware; here it is the
        # new detented selector, which is exactly the thing it is for
        wave_sel = surfer.selector(F(194) + KSEL, TOP + F(30) + KSEL, 2)
        wave_sel.color = KNOB_DK
        root.add(wave_sel)
        lab("saw", F(168), TOP + F(84))
        lab("sqr", F(246), TOP + F(84))

        # "CUT OFF FREQ" is wider than the knob pitch in any face big enough
        # to read comfortably, so it wraps — the one legend that has to
        KNOBS = (("TUNING", "tuning"), ("CUT OFF|FREQ", "cutoff"),
                 ("RESONANCE", "reso"), ("ENV MOD", "envmod"),
                 ("DECAY", "decay"), ("ACCENT", "accent"))
        knob_w = {}
        for i, (name, key) in enumerate(KNOBS):
            x = F(322 + i * 72)
            for k, part in enumerate(name.split("|")):
                clab(part, x + F(20), TOP + F(2 + k * 12))
            root.add(surfer.rect(x + F(19), TOP + F(22), 2, F(6), SILVER_D))
            k = surfer.knob(x + K40, TOP + F(32) + K40, 40)
            root.add(k)
            k.value = state[key]
            knob_w[key] = k

        # ============================================= band 2: the transport
        B2 = TOP + F(110)
        root.add(surfer.rect(F(10), B2, W - F(20), F(108), SILVER))

        def arc_labels(cx, cy, n, texts, r=F(40)):
            """Position legends around a selector the way they are silkscreened
            on the panel: one per detent, over the sweep the knob actually
            travels (-135 to +135 degrees)."""
            for i, t in enumerate(texts):
                a = math.radians(-135.0 + 270.0 * i / max(1, n - 1))
                clab(t, cx + math.sin(a) * r, cy - math.cos(a) * r - F(4))

        clab("TEMPO", F(124), B2 + F(6), INK, FONT_MID)
        tempo_k = surfer.knob(F(92) + K64, B2 + F(26) + K64, 64)
        tempo_k.color = KNOB_DK
        root.add(tempo_k)
        tempo_k.value = (state["bpm"] - 40.0) / 160.0
        lab("SLOW", F(62), B2 + F(88))
        lab("FAST", F(148), B2 + F(88))

        root.add(surfer.rect(F(226), B2 + F(4), F(50), F(16), INK))
        lab("TRACK", F(230), B2 + F(5), INK_L)
        clab("PATT. GROUP", F(352), B2 + F(5), INK, FONT_MID)
        group_sel = surfer.selector(F(272) + KSEL, B2 + F(28) + KSEL,
                                    NUM_PATTERNS)
        group_sel.color = KNOB_DK
        root.add(group_sel)
        arc_labels(F(300), B2 + F(56), NUM_PATTERNS,
                   [str(i + 1) for i in range(NUM_PATTERNS)], F(42))

        clab("MODE", F(500), B2 + F(5), INK, FONT_MID)
        mode_sel = surfer.selector(F(472) + KSEL, B2 + F(28) + KSEL, 4)
        mode_sel.color = KNOB_DK
        root.add(mode_sel)
        mode_sel.value = state["mode"]
        arc_labels(F(500), B2 + F(56), 4,
                   ("TRK W", "TRK P", "PAT P", "PAT W"), F(44))

        lab("TB-303", F(690), B2 + F(26), INK, FONT_BIG)
        root.add(surfer.rect(F(690), B2 + F(56), F(172), 1, INK))
        lab("Computer Controlled", F(690), B2 + F(60), INK, FONT_MID)

        clab("VOLUME", F(954), B2 + F(5), INK, FONT_MID)
        vol_k = surfer.knob(F(922) + K64, B2 + F(26) + K64, 64)
        vol_k.color = KNOB_DK
        root.add(vol_k)
        vol_k.value = state["volume"]
        lab("OFF", F(900), B2 + F(88))
        lab("MAX", F(976), B2 + F(88))

        # ========================================== band 3: the key section
        B3 = B2 + F(114)
        # 254, not 282. The panel used to run to y=542 of the 546 an app
        # gets, which left the two lines under it nowhere to go: the readout
        # sat at 548, entirely behind the task bar, and the help line was cut
        # through the middle by it. The numbers below are MEASURED — a MID
        # label is 22px tall and a SMALL one 17 — rather than eyeballed,
        # which is how they ended up off the bottom in the first place.
        root.add(surfer.rect(F(10), B3, W - F(20), F(254), SILVER_D))
        root.add(surfer.rect(F(18), B3 + F(6), W - F(36), F(268), BLACK))

        def tan_button(x, y, w, h, text=""):
            b = surfer.button(x, y, w, h, text)
            root.add(b)
            return b

        def lamp(x, y, color=LAMP):
            l = surfer.led(x + KLED, y + KLED, color)
            root.add(l)
            return l

        # ---- left column
        lab("D.C.  BAR RESET", F(30), B3 + F(14) - X(3), INK_L)
        lab("PATTERN CLEAR", F(30), B3 + F(28) - X(3), INK_L)
        clear_b = tan_button(F(30), B3 + F(42), F(106), F(26), "CLEAR")
        lab("RUN", F(34), B3 + F(78), INK_L)
        run_led = lamp(F(60), B3 + F(72))
        lab("BATTERY", F(80), B3 + F(78), INK_L)
        run_b = tan_button(F(30), B3 + F(94), F(106), F(42), "RUN/STOP")
        lab("FUNCTION", F(30), B3 + F(148), INK_L)
        func_b = tan_button(F(30), B3 + F(162), F(46), F(26), "FN")
        func_led = lamp(F(86), B3 + F(164))
        lab("PITCH MODE", F(30), B3 + F(198) - X(6), INK_L)
        pitch_b = tan_button(F(30), B3 + F(212), F(46), F(26), "PM")
        pitch_led = lamp(F(86), B3 + F(214))

        # ---- the keyboard: white columns, black keys on the joins
        KX, KY = F(152), B3 + F(52)
        WW, WH = F(54), F(150)    # white key column
        BW, BH = F(34), F(88)     # black key
        white_x, x = [], KX
        for i in range(13):
            if IS_BLACK[i]:
                white_x.append(0)
            else:
                white_x.append(x)
                x += WW
        keys, key_leds = [], []
        for i in range(13):       # whites first: the blacks draw on top
            if not IS_BLACK[i]:
                wx = white_x[i]
                r = surfer.rect(wx + 1, KY, WW - 2, WH, KEY_W)
                root.add(r)
                keys.append(r)
                key_leds.append(lamp(wx + WW // 2 - F(8), KY + BH + F(14)))
            else:
                keys.append(None)
                key_leds.append(None)
        for i in range(13):
            if IS_BLACK[i]:
                bx = white_x[i + 1] - BW // 2
                r = surfer.rect(bx, KY, BW, BH, KEY_B)
                root.add(r)
                keys[i] = r
                key_leds[i] = lamp(bx + BW // 2 - F(8), KY - F(20))
            clab(NOTES[i], (white_x[i] + WW // 2) if not IS_BLACK[i]
                           else white_x[i + 1], KY - F(38), INK_L)

        # the step numbers, in the 303's orange-red, under the white keys
        for i, wx in enumerate([w for w in white_x if w]):
            clab("%d" % (i + 1), wx + WW // 2, KY + WH + F(6), RED, FONT_MID)
        lab("PATTERN", F(104), KY + WH + F(4), RED)
        lab("SELECTOR", F(104), KY + WH + F(18), INK_L)

        # ---- right column
        RX = F(620)
        clab("TIME MODE", RX + F(96), B3 + F(14), INK_L, FONT_MID)
        time_led = lamp(RX + F(88), B3 + F(32))
        for i, t in enumerate(("16th", "8th", "trip")):
            clab(t, RX + F(40 + i * 56), B3 + F(56), INK_L)
            root.add(surfer.rect(RX + F(26 + i * 56), B3 + F(70), F(28), 2,
                                 INK_L))
        lab("TRANSPOSE", RX + F(6), B3 + F(92), INK_L)
        root.add(surfer.rect(RX + F(2), B3 + F(106), F(92), 1, INK_L))
        lab("DOWN", RX + F(4), B3 + F(110), INK_L)
        lab("UP", RX + F(58), B3 + F(110), INK_L)
        lab("ACCENT", RX + F(96), B3 + F(110), RED)
        lab("SLIDE", RX + F(150) + X(6), B3 + F(110), RED)
        down_led = lamp(RX + F(14), B3 + F(128))
        up_led = lamp(RX + F(62), B3 + F(128))
        acc_led = lamp(RX + F(110), B3 + F(128))
        sld_led = lamp(RX + F(158), B3 + F(128))
        down_b = tan_button(RX + F(4), B3 + F(148), F(40), F(40), "DN")
        up_b = tan_button(RX + F(52), B3 + F(148), F(40), F(40), "UP")
        acc_b = tan_button(RX + F(100), B3 + F(148), F(40), F(40), "AC")
        sld_b = tan_button(RX + F(148), B3 + F(148), F(40), F(40), "SL")
        lab("STEP", RX + F(4), B3 + F(194) - X(3), INK_L)
        lab("A", RX + F(114), B3 + F(194) - X(3), RED)
        lab("B", RX + F(162), B3 + F(194) - X(3), RED)
        for i, t in enumerate(("9", "0", "100", "200")):
            clab(t, RX + F(24 + i * 48), B3 + F(208) - X(3), INK_L)
        step_b = tan_button(RX + F(4), B3 + F(222), F(40), F(26), "9")
        tie_b = tan_button(RX + F(52), B3 + F(222), F(40), F(26), "0")
        secA_b = tan_button(RX + F(100), B3 + F(222), F(40), F(26), "A")
        secB_b = tan_button(RX + F(148), B3 + F(222), F(40), F(26), "B")

        NX = RX + F(216)
        root.add(surfer.rect(NX - F(10), B3 + F(14), F(100), F(234),
                             surfer.rgb(18, 18, 20)))
        clab("D.S.", NX + F(40), B3 + F(20), INK_L)
        clab("BACK", NX + F(40), B3 + F(36), INK_L, FONT_MID)
        back_b = tan_button(NX, B3 + F(54), F(80), F(34), "<")
        clab("WRITE/NEXT", NX + F(40), B3 + F(158), INK_L, FONT_MID)
        next_b = tan_button(NX, B3 + F(176), F(80), F(44), ">")
        clab("TAP", NX + F(40), B3 + F(226), INK_L)

        # ---- the one thing a 303 has not got: a readout. So it lives OUTSIDE
        # the panel, in tulip's furniture rather than Roland's.
        # ONE ROW for both, because there is only one row left. The readout
        # is the house MID face and 516px wide at its longest ("PATT 8
        # PATTERN WRITE STEP 16 C#4 AC SL 240 BPM T+12 STOP"), so the hint
        # starts clear of that rather than under it. Both bottoms land at
        # 544 of 546.
        disp = lab("", F(16), H - F(24), INK_L, FONT_MID)
        help_l = lab("", F(548), H - F(22), surfer.rgb(146, 146, 154))

        # the keys are rects, so the playhead can light the KEY itself and not
        # just its lamp — which is what you actually watch while it runs
        KEY_LIT = surfer.rgb(255, 206, 120)

        # ------------------------------------------------------- behaviour
        def show():
            p = state
            st = p["cursor"]
            s = pat()[st]
            note = "---" if s[0] is None else (NOTES[(s[0] - 36) % 12] +
                                              "%d" % ((s[0] - 12) // 12))
            disp.set_text(
                "PATT %d   %s   STEP %2d  %s%s%s   %.0f BPM   T%+d   %s"
                % (p["pattern"] + 1, MODES[p["mode"]], st + 1, note,
                   " AC" if s[1] else "   ", " SL" if s[2] else "   ",
                   p["bpm"], p["transpose"],
                   "RUN" if p["playing"] else "STOP"))
            if not p["playing"]:      # stopped: the lamp shows the CURSOR's note
                light_key(key_of(s[0]) if s[0] is not None else -1)
            acc_led.value = s[1]
            sld_led.value = s[2]
            func_led.value = p["function"]
            pitch_led.value = p["pitch_mode"]
            time_led.value = p["mode"] in (M_PAT_WRITE, M_TRK_WRITE)
            help_l.set_text(
                "keys a..k play/write   FN+CLEAR wipes all 8   PM: keys transpose"
                if p["mode"] in (M_PAT_WRITE, M_TRK_WRITE) else
                "keys a..k play live   PM: keys transpose the running pattern")

        def light_key(which):
            """Light exactly one key (or none): lamp on, key face amber."""
            for i in range(13):
                on = i == which
                key_leds[i].value = on
                keys[i].set_color(KEY_LIT if on
                                  else (KEY_B if IS_BLACK[i] else KEY_W))

        def key_of(note):
            """Which of the 13 keys shows this note. The top C is the same
            pitch class as the bottom one, so prefer it above the octave."""
            semi = (note - 36) % 12
            if semi == 0 and note >= 48:
                return 12
            return semi

        def writing():
            return state["mode"] in (M_PAT_WRITE, M_TRK_WRITE)

        def advance(by=1):
            state["cursor"] = (state["cursor"] + by) % NUM_STEPS
            show()

        def key_hit(i):
            """A key: writes at the cursor in write mode, plays in play mode.
            PITCH MODE turns the keyboard into a transpose control instead —
            the most fun thing to do to a running acid line."""
            note = 36 + SEMIS[i]
            if state["pitch_mode"]:
                state["transpose"] = SEMIS[i] - 12 if SEMIS[i] > 6 else SEMIS[i]
                snd_pattern()
                snd_play(note)
                show()
                return
            if writing():
                st = state["cursor"]
                pat()[st][0] = note
                snd_step(st)
                snd_step((st - 1) % NUM_STEPS)   # its slide may now hold
                snd_play(note)
                advance()
            else:
                snd_play(note)

        def rest():
            st = state["cursor"]
            pat()[st] = [None, False, False]
            snd_step(st)
            snd_step((st - 1) % NUM_STEPS)
            advance()

        def tie():
            """Hold the previous note through this step: the same note again
            with slide on the one before, which is how a 303 ties."""
            st = state["cursor"]
            prev = pat()[(st - 1) % NUM_STEPS]
            if prev[0] is not None:
                pat()[st][0] = prev[0]
                prev[2] = True
                snd_step((st - 1) % NUM_STEPS)
                snd_step(st)
            advance()

        def flag(idx):
            """ACCENT / SLIDE toggle at the cursor. Both change how NEIGHBOURS
            sound (a slide reaches into the next step), so re-send around it."""
            st = state["cursor"]
            pat()[st][idx] = not pat()[st][idx]
            for d in (-1, 0, 1):
                snd_step((st + d) % NUM_STEPS)
            show()

        def transport(on):
            state["playing"] = on
            run_led.value = on
            if on:
                state["_bar"] = -1
                state["_next"] = time.ticks_ms()
                state["_step"] = 0
            snd_transport(on)
            show()

        def clear():
            if state["function"]:
                for i in range(NUM_PATTERNS):
                    state["patterns"][i] = _empty()
                state["function"] = False
            else:
                state["patterns"][state["pattern"]] = _empty()
            snd_pattern()
            show()

        def pick_pattern(idx):
            state["pattern"] = idx
            snd_pattern()
            show()

        def set_mode(idx):
            state["mode"] = idx
            if idx == M_TRK_WRITE:
                state["mode"] = idx      # honest: track write is not modelled
            show()

        clear_b.callback = lambda _v: clear()
        run_b.callback = lambda _v: transport(not state["playing"])
        func_b.callback = lambda _v: (state.__setitem__("function",
                                                        not state["function"]),
                                      show())
        pitch_b.callback = lambda _v: (state.__setitem__("pitch_mode",
                                                         not state["pitch_mode"]),
                                       show())
        for i in range(13):
            tappable(keys[i], lambda n=i: key_hit(n))
        step_b.callback = lambda _v: rest()
        tie_b.callback = lambda _v: tie()
        acc_b.callback = lambda _v: flag(1)
        sld_b.callback = lambda _v: flag(2)
        secA_b.callback = lambda _v: (state.__setitem__("cursor", 0), show())
        secB_b.callback = lambda _v: (state.__setitem__("cursor", 8), show())
        back_b.callback = lambda _v: advance(-8 if state["function"] else -1)
        next_b.callback = lambda _v: advance(8 if state["function"] else 1)

        def transpose(d):
            state["transpose"] = max(-12, min(12, state["transpose"] + d))
            down_led.value = state["transpose"] < 0
            up_led.value = state["transpose"] > 0
            snd_pattern()
            show()
        down_b.callback = lambda _v: transpose(-1)
        up_b.callback = lambda _v: transpose(1)

        def knob_moved(key, v):
            state[key] = v
            snd_params()
        for key, k in knob_w.items():
            k.callback = lambda v, kk=key: knob_moved(kk, v)

        def set_tempo(v):
            # the knob is the one place the machine's tempo gets changed
            state["bpm"] = 40.0 + 160.0 * v
            synth.tempo(state["bpm"])
            show()
        tempo_k.callback = set_tempo

        def set_volume(v):
            # tb303's own level in the mix -- its bus, so cranking the
            # 303 leaves the drum machine next door alone
            state["volume"] = v
            snd.volume(v * 2.0)
        vol_k.callback = set_volume

        def set_wave(idx):
            state["wave"] = idx
            snd_params()
        wave_sel.callback = set_wave
        group_sel.callback = pick_pattern
        mode_sel.callback = set_mode

        # a starter riff, so the machine makes an acid line the moment you
        # press RUN rather than sitting there being an empty grid
        RIFF = ((0, 36, 1, 0), (2, 36, 0, 0), (3, 48, 0, 1), (4, 43, 0, 0),
                (6, 36, 1, 0), (7, 39, 0, 0), (8, 36, 0, 1), (10, 46, 1, 0),
                (11, 36, 0, 0), (12, 41, 0, 0), (14, 36, 1, 1), (15, 48, 0, 0))
        for st, n, ac, sl in RIFF:
            state["patterns"][0][st] = [n, bool(ac), bool(sl)]

        # --------------------------------------------------------- frames
        def step_frame():
            # the keyboard, for people who would rather not aim a mouse
            for kind, txt, _shift, _ctrl in surfer.keys():
                if kind != surfer.KEY_TEXT:
                    continue
                if txt == " ":
                    transport(not state["playing"])
                elif txt in KEYMAP:
                    key_hit(KEYMAP[txt])
                elif txt == "\x08" or txt == "z":
                    rest()
            if not state["playing"]:
                return True
            if synth.live():
                t = synth.seq_tick() - state["phase"]
                if t < 0:              # inside the downbeat's lead
                    t = 0
                st = (t % LOOP) // TICK
                bar = t // LOOP
            else:                                # silent fallback clock
                now = time.ticks_ms()
                if time.ticks_diff(now, state["_next"]) < 0:
                    return True
                state["_next"] = now + int(15000.0 / state["bpm"])
                state["_step"] = (state["_step"] + 1) % NUM_STEPS
                st = state["_step"]
                bar = 0
            # the playhead lights the note that is sounding
            s = pat()[st]
            light_key(key_of(s[0]) if s[0] is not None else -1)
            # TRACK PLAY chains the group: one pattern per bar, which is the
            # part of "track" worth having without a track editor
            if state["mode"] == M_TRK_PLAY and bar != state["_bar"]:
                if state["_bar"] >= 0:
                    nxt = (state["pattern"] + 1) % NUM_PATTERNS
                    state["pattern"] = nxt
                    group_sel.value = nxt
                    snd_pattern()
                    show()
                state["_bar"] = bar
            return True

        def wake():
            # NOTHING to restart: the pattern is in C and never stopped.
            # Re-asserting tempo or sequencer_run here would be worse than
            # useless — both are MACHINE-wide, so switching to this app would
            # yank a drum machine playing alongside it out of sync. It goes
            # the other way instead: ADOPT whatever tempo the machine is on,
            # so the knob and the readout tell the truth.
            state["bpm"] = synth.tempo()
            tempo_k.value = max(0.0, min(1.0, (state["bpm"] - 40.0) / 160.0))
            show()

        self.wake = wake
        self.step_frame = step_frame
        snd_params()
        show()

    # --------------------------------------------------------- frames
    def frame(self):
        return self.step_frame()

    def activate(self):
        self.wake()

    def deactivate(self):
        # backgrounded: the groove keeps running (it lives in C, and two
        # music boxes left running together stay in step). Only the note
        # played by HAND is stopped -- that one has no sequencer coming
        # along to retrigger it, so it would drone until you came back.
        snd_release()

    def closing(self):
        snd_silence()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Tb303().present()
if __name__ == "__main__":
    ui.run_standalone()
