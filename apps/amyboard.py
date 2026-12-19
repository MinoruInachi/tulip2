"""amyboard — the AMYboard synth panel, on Tulip's screen.

A port of amyboardweb's editor (tulipcc/tulip/amyboardweb): the same
knob table, the same AMY wire messages, the same K257 patch underneath.
The web editor's `amy_parameters.js` is the source of truth for what a
knob does, and KNOBS below is that table transcribed — section, name,
the wire string with `%i` for the CHANNEL and `%v` for the value,
whether it is logarithmic, its range and its log offset. Keeping the
strings rather than rebuilding them as `synth.send()` keywords is
deliberate: they are AMY's own grammar, and a second copy of it here
would be a second thing to keep in step.

**CHANNEL 1 IS AMY SYNTH 1, and that is the whole point.** Everywhere
else in tulip2 an app must NOT name a synth number — they are
machine-wide, 0/1/2/10 answer to a plugged-in MIDI keyboard, and
`synth.py` hands out 17+ so two apps cannot collide (CLAUDE.md, "who
owns which AMY number"). A CONTROL SURFACE is the exception that proves
it: this panel does not own a synth, it addresses whatever is already
listening on that MIDI channel — which is exactly what the numbers
0..15 mean. Allocating one would be a panel wired to a synth nobody
else can hear. `voices.py` is the same kind of app and has always done
this.

Effects are PER BUS, not global (AMY #686): each mix bus has its own
EQ/chorus/reverb/echo, and their wire carries `i%i` so AMY routes the
command to the bus the sending channel is on. So they are stored per
bus here, and the Bus dropdown is what moves a channel between them.

THREE PAGES, because 1024x546 is not 2000x1300. The web editor puts the
six synth sections down the left and middle and the four global effects
in a column on the right; here SYNTH and FX are pages, which is the same
split — one is per-channel, the other is the machine's. Nothing scrolls:
a knob you have to scroll to is a knob you cannot find.

WORLD is the third, and it is the BOARD rather than the panel:
AMYboard World's library, the AMYboard's 128x128 OLED emulated on
screen, three buttons standing in for the encoder, and a downloaded
sketch running with its `loop()` fed off AMY's sequencer tick. It lives
in `amyworld.py` (and `amyoled.py`); everything about how a sketch is
run — and the two shims that make `import amyboard` mean the BOARD and
not this file — is documented there.

`world.frame()` is called on whichever page is up, so a sketch keeps
playing while you turn a knob on SYNTH. `Clear` stops it, because Clear
means "put this board back the way it came up".

DARK, where the web editor is light, and that is not a preference. The
knob art is A8 now — a silhouette the widget's `tint` colours, so one
asset is every colour — and alpha is coverage rather than lightness, so
where a colour image would put a dark rim this puts background. It reads
on a dark panel and would look hollow on a pale one (surfer's CLAUDE.md
has the whole argument). Having paid for tinting, the panel spends it:
each section's knobs wear that section's hue, which is what the web
editor's pastel backgrounds are for.

TAP THE TOP THIRD of a knob for its settings — which MIDI CC drives it,
and the range that CC is scaled over. A tap and a drag are told apart by
the widget (surfer's knob reports a tap that travelled under 6px, with
where in its height it landed), so dragging anywhere on a knob still
turns it, including in the top third. The policy lives here rather than
in surfer: a widget should have no opinion about which part of itself is
special.

A CC mapping is pushed to AMY and AMY applies it — `i<ch>ic<cc>,<log>,
<min>,<max>,<offset>,<change_code>`, with the change_code's %i and %v
left as TEMPLATES for AMY to fill at CC time. So an incoming controller
moves the sound whether this app is on screen or not, and what the panel
does with the message is only to move its own knob to match. It must not
re-send: AMY has already applied it, and echoing would fight the
controller.
"""
import surfer

import math
import sys

import midi
import synth
import ui

W, H = ui.W, ui.APP_H
F = ui.fit          # a length from the 1024x546 layout, on this screen

# ---- the wire table, from amyboardweb's amy_parameters.js ----
# The K257 patch's own convention for which osc is which.
CTL, LFO, OSCA, OSCB = 0, 1, 2, 3

WAVES = ("SINE", "PULSE", "SAW_UP", "SAW_DOWN", "TRIANGLE", "NOISE",
         "PCM", "WAVETABLE", "ALGO")
WAVE_VALUES = (0, 1, 3, 2, 4, 5, 7, 19, 8)

# (name, wire, log, min, max, default). `wire` takes %i = the channel's
# AMY synth number and %v = the value. A wire with no %i is GLOBAL — the
# effects are the machine's, not the channel's, which is exactly why they
# are on their own page.
KNOBS = {
    "OSC A": (("freq", "i%iv2f%v", True, 50, 2000, 440.0, 0),
              ("wave", "i%iv2w%v", None, 0, 0, 1, 0),        # PULSE
              ("duty", "i%iv2d%v", False, 0.5, 0.99, 0.5, 0),
              ("level", "i%iv2a%v", True, 0.001, 1.0, 1.0, 0.1)),
    "OSC B": (("freq", "i%iv3f%v", True, 50, 2000, 220.0, 0),
              ("wave", "i%iv3w%v", None, 0, 0, 2, 0),        # SAW_DOWN
              ("duty", "i%iv3d%v", False, 0.5, 0.99, 0.5, 0),
              ("level", "i%iv3a%v", True, 0.001, 1.0, 1.0, 0.1)),
    "LFO": (("freq", "i%iv1f%v", True, 0.1, 20, 4.0, 0),
            ("wave", "i%iv1w%v", None, 0, 0, 4, 0),          # TRIANGLE
            ("osc", "i%iv2f,,,,,%vZi%iv3f,,,,,%v", True, 0.0, 4.0, 0.0, 0.001),
            ("pwm", "i%iv2d,,,,,%vZi%iv3d,,,,,%v", False, 0.0, 0.49, 0.0, 0),
            ("filt", "i%iv0F,,,,,%v", False, 0.0, 4.0, 0.0, 0.001)),
    "VCF": (("freq", "i%iv0F%v", True, 20, 8000, 200.0, 0),
            ("resonance", "i%iv0R%v", True, 0.5, 16, 0.7, 0),
            ("kbd", "i%iv0F,%v", False, 0, 1, 1.0, 0),
            ("env", "i%iv0F,,,,%v", False, -10, 10, 5.0, 0)),
    "VCF ENV": (("attack", "i%iv0B%v,1,,,,0", False, 0, 1000, 0.0, 0),
                ("decay", "i%iv0B,1,%v,,,0", True, 0, 2000, 1000.0, 50),
                ("sustain", "i%iv0B,1,,%v,,0", False, 0, 1, 0.2, 0),
                ("release", "i%iv0B,1,,,%v,0", True, 0, 8000, 1000.0, 50)),
    "ADSR": (("attack", "i%iv0A%v,1,,,,0", False, 0, 1000, 0.0, 0),
             ("decay", "i%iv0A,1,%v,,,0", True, 0, 2000, 1000.0, 50),
             ("sustain", "i%iv0A,1,,%v,,0", False, 0, 1, 0.2, 0),
             ("release", "i%iv0A,1,,,%v,0", True, 0, 8000, 100.0, 50)),
    # ...and the four effects, which carry i%i like everything else: AMY
    # routes each to the bus the sending channel is on (AMY #686).
    "EQ": (("low", "i%ix%v", False, -15, 15, 0.0, 0),
           ("mid", "i%ix,%v", False, -15, 15, 0.0, 0),
           ("high", "i%ix,,%v", False, -15, 15, 0.0, 0)),
    "CHORUS": (("level", "i%ik%v", True, 0, 1, 0.0, 0.1),
               ("freq", "i%ik,,%v", True, 0.1, 20, 0.5, 0),
               ("depth", "i%ik,,,%v", False, 0.01, 1, 0.5, 0)),
    "REVERB": (("level", "i%ih%v", True, 0, 1, 0.0, 0.1),
               ("live", "i%ih,%v", False, 0, 1, 0.85, 0),
               ("damp", "i%ih,,%v", False, 0, 1, 0.5, 0)),
    "ECHO": (("level", "i%iM%v", False, 0, 2, 0.0, 0),
             ("delay", "i%iM,%v", False, 0, 5000, 500.0, 0),
             ("feedback", "i%iM,,,%v", False, 0, 1, 0.0, 0)),
}

# Which sections belong to the BUS rather than to the channel. They still
# address a channel on the wire — that is how AMY finds the bus — but two
# channels on one bus share these, so they are remembered per bus.
BUS_SECTIONS = ("EQ", "CHORUS", "REVERB", "ECHO")

# The channel's overall level, which the web editor gives a slider of its
# own rather than a knob — it is the VCA, not a voice parameter. Its log
# curve is shifted (see `OFFSET`), the one knob in the table that is.
# The channel's own level: the per-INSTRUMENT gain, which AMY applies to
# every osc of the synth at render, so one command covers a melodic
# channel and a drum channel alike.
LEVEL_WIRE = "i%iiV%v"
# ...and the bus's master, the FX column's slider. Same curve; the i%i is
# how AMY resolves which bus at execution time.
BUS_WIRE = "i%iV%v"
LEVEL_MIN, LEVEL_MAX, LEVEL_DEF, LEVEL_OFFSET = 0, 9.9, 1.0, 0.1

# The CC mapping, as amy's `midi_cc` keyword goes on the wire (opcode
# "ic"). The change_code rides along with its %i and %v UNRESOLVED: AMY
# keeps the template and substitutes the channel and the scaled value
# when the controller moves, which is how one mapping keeps working when
# a channel is moved to another bus.
CC_WIRE = "i%dic%d,%d,%s,%s,%s,%s"
TAP_TOP = 0.34          # the top third of a knob opens its settings
# ...and so does its NAME. 20px is 3.0mm on the panel — small for a
# finger on its own, which is why it is the second way in and not the
# only one, and why the box is the full width of the cell rather than
# the width of the word. It stops exactly where the knob starts: two
# pixels of overlap would put a dead band on the knob's own rim.
LABEL_HIT_H = F(20)

# where each section lives, and the colour its knobs wear. The hues are
# the web editor's section backgrounds, brought up to something that
# reads as ink on a dark panel.
PAGES = (
    ("SYNTH", (("OSC A", 0, 0), ("VCF", 1, 0),
               ("OSC B", 0, 1), ("VCF ENV", 1, 1),
               ("LFO", 0, 2), ("ADSR", 1, 2))),
    ("FX", (("EQ", 0, 0), ("CHORUS", 1, 0),
            ("REVERB", 0, 1), ("ECHO", 1, 1))),
)
HUE = {
    "OSC A": (236, 130, 130), "OSC B": (236, 130, 130),
    "LFO": (236, 176, 120), "VCF": (120, 172, 240),
    "VCF ENV": (120, 172, 240), "ADSR": (110, 208, 232),
    "EQ": (120, 172, 240), "CHORUS": (140, 214, 210),
    "REVERB": (128, 196, 196), "ECHO": (150, 190, 226),
}

CHANNELS = 16           # MIDI channels 1..16 = AMY synths 1..16
BUSES = 4               # AMY's mix buses, each with its own effects
POLYPHONY = 6           # what the web editor asks K257 for
PATCH = 257             # the AMYboard patch

C_BG = surfer.rgb(18, 19, 24)
C_BAR = surfer.rgb(40, 43, 52)
C_TITLE = surfer.rgb(0, 0, 0)
C_INK = surfer.rgb(232, 234, 240)
C_DIM = surfer.rgb(150, 155, 168)
C_WELL = surfer.rgb(12, 13, 17)

# ---- geometry ----
BAR_H = F(52)
GRP_W, GRP_H = F(500), F(138)
GRP_GAP = F(6)
GRID_X = (W - GRP_W * 2 - GRP_GAP) // 2
GRID_Y = BAR_H + F(6)
TITLE_H = F(20)
KNOB_PX = 64            # the art: surfer bakes 40 and 64, nothing between
KNOB_SLOT = F(64)       # ...and the room it gets, the art centred in it
CELL_W = F(100)


def _panel(section, cols):
    """A section's own background, a shade of its hue over the panel."""
    r, g, b = HUE[section]
    return surfer.rgb(r // 5 + 14, g // 5 + 14, b // 5 + 18)


def curve(log, lo, hi, v, offset=0.0):
    """A knob's 0..1 to the value it stands for.

    The log law is amyboardweb's, kept exactly: shift by `offset`, walk
    the octaves between the shifted ends, shift back. It is the reason
    `freq` feels right at both 50 and 2000 Hz on one turn of a knob."""
    if not log:
        return lo + (hi - lo) * v
    a, b = lo + offset, hi + offset
    if a <= 0 or b <= 0:
        return lo + (hi - lo) * v
    return a * ((b / a) ** v) - offset


def uncurve(log, lo, hi, value, offset=0.0):
    """...and back, for placing a knob at its patch default."""
    if not log:
        return 0.0 if hi == lo else (value - lo) / (hi - lo)
    a, b = lo + offset, hi + offset
    if a <= 0 or b <= 0 or b == a:
        return 0.0
    # math at module level: importing a BUILT-IN inside a function costs
    # 54 ms on the P4X (see midimon's stamp()), and this runs once per
    # knob — 34 of them every time the channel changes.
    return max(0.0, min(1.0, math.log((value + offset) / a) / math.log(b / a)))


def fmt(v):
    """The readout, the way the web editor's number boxes format: big
    values whole (440, 1000), small ones to two places (0.50, 1.00). Not
    "1" for 1.0 — a column of knobs reads as a column when the decimal
    points line up."""
    if abs(v) >= 100:
        return "%d" % int(round(v))
    return "%.2f" % v


# The Juno-6 bank: AMY's patches 0..127, names from amy's patches.h via
# build/gen/voices_patches.py (the same table `voices` reads). DX7 is
# 128..255 and the PCM/drum banks are 256+; both are for later.
JUNO_LO, JUNO_HI = 0, 127


def juno_names():
    """(number, name) for the Juno-6 bank, or [] on a build without the
    generated table — a missing name list should cost the preset button,
    not the app."""
    try:
        from voices_patches import PATCHES
    except ImportError:
        return []
    out = []
    for i in range(JUNO_LO, min(JUNO_HI + 1, len(PATCHES))):
        nm = PATCHES[i]
        # "Juno A11 Brass Set 1" -> "A11 Brass Set 1": the bank is the
        # dialog's title, so repeating it on all 128 rows is noise
        if nm.startswith("Juno "):
            nm = nm[5:]
        out.append((i, nm))
    return out


class _KnobCC:
    """One knob's MIDI settings: which CC drives it, over what range.

    The range is shown and not editable, because it is not the panel's to
    change — min/max/log/offset come from the knob table, which is
    amyboardweb's, and they are what makes a 0..127 controller land
    sensibly on a 50..2000 Hz sweep. Showing them is the point: you need
    to know what a CC will do before you assign one.

    LEARN is the useful half. Typing a CC number is possible (the two
    arrows) but nobody knows their controller's numbers; turning the knob
    you want and having it claim the next CC that moves is how this is
    actually used."""

    W_, H_ = F(460), F(208)

    def __init__(self, parent, assign, clear):
        self.assign = assign
        self.clear = clear
        self.up = False
        self.knob = None            # (section, name) while open
        self.learning = False
        x = (W - self.W_) // 2
        y = (H - self.H_) // 2
        self.g = surfer.group(0, 0)
        self.g.hidden = True
        parent.add(self.g)
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)
        scrim.on_touch = lambda _p, _x, _y: None
        self.g.add(scrim)
        self.g.add(surfer.rect(x - 2, y - 2, self.W_ + 4, self.H_ + 4, C_DIM))
        self.g.add(surfer.rect(x, y, self.W_, self.H_, C_BAR))
        self.title = surfer.label("", x + F(16), y + F(12), C_INK,
                                  ui.FONT_MID)
        self.g.add(self.title)
        self.range = surfer.label("", x + F(16), y + F(42), C_DIM,
                                  ui.FONT_SMALL)
        self.g.add(self.range)

        self.g.add(surfer.label("MIDI CC", x + F(16), y + F(78), C_DIM,
                                ui.FONT_SMALL))
        self.g.add(surfer.rect(x + F(84), y + F(72), F(70), F(26), C_WELL))
        self.ccl = surfer.label("", x + F(100), y + F(77), C_INK,
                                ui.FONT_MID)
        self.g.add(self.ccl)
        dn = surfer.button(x + F(164), y + F(71), F(36), F(28), "-")
        up = surfer.button(x + F(204), y + F(71), F(36), F(28), "+")
        self.g.add(dn)
        self.g.add(up)
        dn.callback = lambda _v: self.nudge(-1)
        up.callback = lambda _v: self.nudge(1)
        self.learn_b = surfer.button(x + F(252), y + F(71), F(90), F(28),
                                     "Learn")
        self.g.add(self.learn_b)
        self.learn_b.callback = lambda _v: self.learn()
        none_b = surfer.button(x + F(350), y + F(71), F(90), F(28), "None")
        self.g.add(none_b)
        none_b.callback = lambda _v: self.set_cc(None)

        self.chl = surfer.label("", x + F(84), y + F(104), C_DIM,
                                ui.FONT_SMALL)
        self.g.add(self.chl)
        self.hint = surfer.label("", x + F(16), y + F(132), C_DIM,
                                 ui.FONT_SMALL)
        self.g.add(self.hint)
        close = surfer.button(x + self.W_ - F(104), y + self.H_ - F(44),
                              F(90), F(32), "Close")
        self.g.add(close)
        close.callback = lambda _v: self.close()

    def open(self, section, name, cc, log, lo, hi, off, chan=None):
        self.knob = (section, name)
        self.cc = cc
        # WHICH CHANNEL the controller speaks on. Not the same question as
        # which channel the panel is editing: a mapping lives on the
        # channel its CC arrives on (amy keys them by channel), while the
        # parameter it drives belongs to the channel this panel is
        # showing. They are usually equal and the bug only appears when
        # they are not — a controller on channel 3 driving channel 1
        # learned its CC and then did nothing at all.
        self.cc_chan = chan
        # ASCII only: the proportional UI faces bake 32..126 plus the
        # ellipsis, so a middle dot or an em-dash comes out as "?" (see
        # surfer's CLAUDE.md on what A8/charset the ramp actually has).
        self.title.set_text("%s / %s" % (section, name))
        self.range.set_text("%s  %s .. %s%s" % (
            "log" if log else "linear", fmt(lo), fmt(hi),
            "" if not off else "   offset %s" % fmt(off)))
        self.show_cc()
        self.learning = False
        self.learn_b.label = "Learn"
        self.hint.set_text("tap Learn, then move the control you want")
        self.g.hidden = False
        self.up = True

    def show_cc(self):
        self.ccl.set_text("--" if self.cc is None else str(self.cc))
        self.chl.set_text("" if self.cc is None or self.cc_chan is None
                          else "from ch %d" % self.cc_chan)

    def nudge(self, d):
        base = 0 if self.cc is None else self.cc
        # typed by hand: assume the controller is on the channel being
        # edited, which is the ordinary case and the only guess available
        self.set_cc(max(0, min(127, base + d)), self.cc_chan)

    def learn(self):
        self.learning = not self.learning
        self.learn_b.label = "Learn..." if self.learning else "Learn"
        self.hint.set_text("move a control now" if self.learning
                           else "tap Learn, then move the control you want")

    def set_cc(self, cc, chan=None):
        """Assign (or clear) the CC and push the mapping to AMY."""
        self.cc = cc
        self.cc_chan = chan
        self.show_cc()
        self.learning = False
        self.learn_b.label = "Learn"
        if self.knob is None:
            return
        if cc is None:
            self.clear(self.knob)
        else:
            self.assign(self.knob, cc, chan)

    def heard(self, cc, chan):
        """A CC moved while Learn was armed, ON THIS CHANNEL.

        The caller does the channel test, because only it knows which
        channel the panel is editing. A CC from another channel must not
        be learned at all: the mapping and the parameter it drives live on
        the same channel in amy, so learning ch 4 for a knob on ch 1 makes
        a mapping that can never fire — which is exactly how this failed
        the first time. Silence is not an acceptable answer either, so the
        wrong-channel case gets its own message."""
        if self.up and self.learning:
            self.set_cc(cc, chan)
            self.hint.set_text("CC %d assigned" % cc)
            return True
        return False

    def wrong_channel(self, cc, got, want):
        """A CC arrived while Learn was armed, but from another channel."""
        if self.up and self.learning:
            self.hint.set_text("CC %d came in on channel %d, not %d"
                               % (cc, got, want))

    def close(self):
        self.g.hidden = True
        self.up = False
        self.learning = False
        self.knob = None


class _Presets:
    """The Juno-6 bank, in a modal list.

    Modal on the same terms the editor's Files dialog is: a clipped GROUP
    with a handler swallows a tap that misses, so it cannot reach a knob
    behind and move it while you are reading. A group draws nothing, so
    the panel stays visible around the dialog.

    And a ROW is a group with the handler on it, not a rect with a label
    on top — a hit walks UP from the topmost node, so a handler on the
    background never sees a tap that landed on the text. That mistake has
    been made in three files in this repo already."""

    ROW_H = F(34)
    ROWS = 11
    W_ = F(420)

    def __init__(self, parent, on_pick):
        self.on_pick = on_pick
        self.up = False
        h = F(34) + self.ROWS * self.ROW_H + F(46)
        x = (W - self.W_) // 2
        y = (H - h) // 2
        self.g = surfer.group(0, 0)
        self.g.hidden = True
        parent.add(self.g)
        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)
        scrim.on_touch = lambda _p, _x, _y: None
        self.g.add(scrim)
        self.g.add(surfer.rect(x - 2, y - 2, self.W_ + 4, h + 4, C_DIM))
        self.g.add(surfer.rect(x, y, self.W_, h, C_BAR))
        self.g.add(surfer.label("Juno-6 presets", x + F(12), y + F(9), C_INK,
                                ui.FONT_MID))
        self.rows = surfer.scrollview(x + F(8), y + F(34), self.W_ - F(16),
                                      self.ROWS * self.ROW_H)
        self.g.add(self.rows)
        b = surfer.button(x + self.W_ - F(96), y + h - F(38), F(84), F(30),
                          "Cancel")
        self.g.add(b)
        b.callback = lambda _v: self.close()
        self.built = False

    def fill(self):
        yy = 0
        for num, nm in juno_names():
            row = surfer.group(0, yy)
            row.set_clip(self.W_ - F(20), self.ROW_H)
            self.rows.add(row)
            row.add(surfer.rect(0, 0, self.W_ - F(20), self.ROW_H - 2,
                                C_WELL))
            row.add(surfer.label("%3d" % num, F(8), F(9), C_DIM,
                                 ui.FONT_SMALL))
            row.add(surfer.label(nm, F(46), F(9), C_INK, ui.FONT_SMALL))
            self._tap(row, num)
            yy += self.ROW_H
        self.built = True

    def _tap(self, node, num):
        down = [0, 0]

        def touch(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                down[0], down[1] = x, y
            elif phase == surfer.TOUCH_UP:
                dx, dy = x - down[0], y - down[1]
                if dx * dx + dy * dy >= 64:
                    return              # a flick of the list, not a tap
                self.close()
                self.on_pick(num)
        node.on_touch = touch

    def open(self):
        if not self.built:
            self.fill()                 # 128 rows, built once and kept
        self.g.hidden = False
        self.up = True

    def close(self):
        self.g.hidden = True
        self.up = False


class Amyboard(ui.App):
    def build(self):

        # `chan` is 0-based for the dropdown; the WIRE gets chan + 1, because
        # "Channel 1" is MIDI channel 1 is AMY synth 1. See the note at the
        # top: a control surface addresses a synth it does not own.
        self.chan, self.page = 0, 0
        self.active, self.bus = True, 0
        # knob 0..1 per (channel, section, name); the effects are global and
        # share channel -1, which is what makes switching channels leave them
        # alone.
        vals = {}

        def chan_num(ch=None):
            """The AMY synth this channel is: 1-based, like MIDI."""
            return (self.chan if ch is None else ch) + 1

        def key(ch, section, name):
            # an effect belongs to the BUS, so two channels sharing a bus
            # share its reverb — which is what AMY does with it
            if section in BUS_SECTIONS:
                return ("bus", self.bus, section, name)
            return (ch, section, name)

        def _is_global(section):
            return section in BUS_SECTIONS

        # ---- sending
        def send_knob(section, name, wire, log, lo, hi, v, off):
            """One knob's value, as the wire the web editor would have sent."""
            value = curve(log, lo, hi, v, off)
            msg = wire.replace("%v", fmt_wire(value))
            if "%i" in msg:
                if not self.active:
                    return value
                msg = msg.replace("%i", str(chan_num()))
            # A wire message is self-terminating; the LFO's pair already
            # carries its own Z between the two halves.
            synth.wire(msg if msg.endswith("Z") else msg + "Z")
            return value

        def fmt_wire(v):
            return "%d" % int(v) if v == int(v) else "%.4f" % v

        # ---- the screen
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.rect(0, 0, W, BAR_H, C_BAR))

        pages = []          # [(name, group node)]
        readouts = {}       # (ch, section, name) -> label
        knobs = {}          # (section, name) -> widget

        def build_page(pidx):
            name, groups = PAGES[pidx]
            g = surfer.group(0, 0)
            g.set_clip(W, H)
            self.ui.add(g)
            for section, col, row in groups:
                gx = GRID_X + col * (GRP_W + GRP_GAP)
                gy = GRID_Y + row * (GRP_H + GRP_GAP)
                g.add(surfer.rect(gx, gy, GRP_W, GRP_H, _panel(section, 0)))
                g.add(surfer.rect(gx + F(4), gy + F(4), GRP_W - F(8), TITLE_H,
                                  C_TITLE))
                t = surfer.label(section, 0, gy + F(7), C_INK, ui.FONT_SMALL)
                # centred by MEASURING: a label knows its own width once
                # built, and estimating px-per-glyph drifts the moment the
                # house font changes (CLAUDE.md, Fonts).
                t.x_pos = gx + (GRP_W - t.w) // 2
                g.add(t)
                build_cells(g, section, gx, gy)
            g.hidden = pidx != 0
            pages.append((name, g))

        def build_cells(g, section, gx, gy):
            items = KNOBS[section]
            span = len(items) * CELL_W
            x0 = gx + (GRP_W - span) // 2
            hue = surfer.rgb(*HUE[section])
            for i, (nm, wire, log, lo, hi, dflt, off) in enumerate(items):
                cx = x0 + i * CELL_W
                # THE NAME IS A BUTTON TOO — for the knob's settings, the
                # same thing the top third of the knob opens. A label cannot
                # carry a handler (a hit walks UP from the topmost node, and
                # a bare label has nobody above it that cares), so it goes in
                # a clipped GROUP and the group carries it: the rule the
                # settings font list and midicontrol's readout both learned.
                #
                # The whole cell width, and taller than the type, because
                # what you can hit should be bigger than what you can see —
                # the name is 8px of glyph in a 62px cell and aiming at it is
                # not the point of it being tappable.
                lg = surfer.group(cx, gy + TITLE_H + F(4))
                lg.set_clip(CELL_W, LABEL_HIT_H)
                g.add(lg)
                lab = surfer.label(nm, 0, F(4), C_DIM, ui.FONT_SMALL)
                lab.x_pos = (CELL_W - lab.w) // 2
                lg.add(lab)
                ky = gy + TITLE_H + F(24)
                if log is None:
                    build_wave(g, section, nm, wire, cx, ky, dflt)
                    continue
                k = surfer.knob(cx + (CELL_W - KNOB_PX) // 2,
                                ky + (KNOB_SLOT - KNOB_PX) // 2, KNOB_PX)
                k.color = hue
                g.add(k)
                knobs[(section, nm)] = k

                # A TAP on the top third opens the knob's settings; anywhere
                # else, and any drag, is the knob doing its normal job.
                def tapped(frac, s2=section, n2=nm, l2=log, a=lo, b=hi, o=off):
                    if frac <= TAP_TOP:
                        open_cc(s2, n2, l2, a, b, o)
                k.on_tap = tapped

                # ...and the name under the title opens the same window. A
                # tap, not a drag: the bound is the one every tappable group
                # here uses, so a finger that wanders is not a tap.
                def name_tap(node, s2=section, n2=nm, l2=log, a=lo, b=hi, o=off):
                    down = [0, 0]

                    def touch(phase, tx, ty):
                        if phase == surfer.TOUCH_DOWN:
                            down[0], down[1] = tx, ty
                        elif phase == surfer.TOUCH_UP:
                            dx, dy = tx - down[0], ty - down[1]
                            if dx * dx + dy * dy <= 100:
                                open_cc(s2, n2, l2, a, b, o)
                    node.on_touch = touch
                name_tap(lg)
                v0 = uncurve(log, lo, hi, dflt, off)
                k.value = v0
                vals[key(self.chan, section, nm)] = v0
                # the readout, in a well the way the web editor's number
                # boxes are — read-only until the type-a-number popups land
                ry = ky + KNOB_SLOT + F(4)
                g.add(surfer.rect(cx + F(12), ry, CELL_W - F(24), F(18),
                                  C_WELL))
                out = surfer.label(fmt(dflt), 0, ry + F(3), C_INK,
                                   ui.FONT_SMALL)
                out.x_pos = cx + CELL_W // 2 - out.w // 2
                g.add(out)
                readouts[(section, nm)] = (out, cx)

                def moved(v, s=section, n=nm, w=wire, lg=log, a=lo, b=hi, o=off):
                    val = send_knob(s, n, w, lg, a, b, v, o)
                    vals[key(self.chan, s, n)] = v
                    show(s, n, val)
                k.callback = moved

        def build_wave(g, section, nm, wire, cx, ky, dflt):
            """The wave chooser. A dropdown rather than the web editor's
            up/down spinner: nine waves is a long way to walk one press at a
            time, and the name has to be READABLE — a selector knob reports
            an index and draws no text at all."""
            d = surfer.dropdown(cx + F(6), ky + F(14), CELL_W - F(12),
                                list(WAVES))
            g.add(d)
            try:
                idx = list(WAVE_VALUES).index(dflt)
            except ValueError:
                idx = 0
            d.value = idx
            vals[key(self.chan, section, nm)] = idx
            knobs[(section, nm)] = d

            def chose(i, s=section, n=nm, w=wire):
                vals[key(self.chan, s, n)] = int(i)
                wv = WAVE_VALUES[int(i)] if 0 <= int(i) < len(WAVE_VALUES) else 0
                msg = w.replace("%v", str(wv))
                if "%i" in msg:
                    if not self.active:
                        return
                    msg = msg.replace("%i", str(chan_num()))
                synth.wire(msg + "Z")
            d.callback = chose

        def show(section, name, value):
            ent = readouts.get((section, name))
            if ent is None:
                return
            out, cx = ent
            out.set_text(fmt(value))
            out.x_pos = cx + CELL_W // 2 - out.w // 2

        for i in range(len(PAGES)):
            build_page(i)

        # ---- ...and the third page, World: AMYboard World's library,
        # the board's OLED emulated, and a downloaded sketch running on
        # it. A PAGE rather than a modal because that is what it is —
        # the panel's other two are the channel and the bus, and this is
        # the board — and because the bar above it (channel, level,
        # Clear) still means something while a sketch plays.
        #
        # It CATCHES, the task bar's rule: the World page needs the
        # network and a screenful of widgets, and a panel that will not
        # open because its third tab could not is a worse trade than a
        # third tab that says so.
        world_g = surfer.group(0, 0)
        world_g.set_clip(W, H)
        world_g.hidden = True
        self.ui.add(world_g)
        self.world = None
        try:
            import amyworld
            self.world = amyworld.World(world_g, BAR_H)
        except Exception as e:                 # noqa: BLE001
            world_g.add(surfer.label("World is not available here: %s: %s"
                                     % (type(e).__name__, e),
                                     GRID_X, GRID_Y, C_DIM, ui.FONT_MID))
            print("amyboard: the World page did not build")
            sys.print_exception(e)
        self.world_page = len(pages)
        pages.append(("World", world_g))

        # ---- the bar
        x = F(8)
        chan_dd = surfer.dropdown(x, F(12), F(110),
                                  ["Channel %d" % (i + 1) for i in range(CHANNELS)])
        self.ui.add(chan_dd)
        x += F(118)
        kc = (F(28) - 28) // 2      # the fixed box, centred in its slot
        act = surfer.checkbox(x + kc, F(13) + kc)
        self.ui.add(act)
        act.value = True
        self.ui.add(surfer.label("Active", x + F(32), F(19), C_INK,
                                 ui.FONT_SMALL))
        x += F(92)
        preset_b = surfer.button(x, F(12), F(104), F(28), "Load Preset")
        self.ui.add(preset_b)
        x += F(112)
        clear_b = surfer.button(x, F(12), F(60), F(28), "Clear")
        self.ui.add(clear_b)
        x += F(68)
        self.ui.add(surfer.label("Level", x, F(19), C_DIM, ui.FONT_SMALL))
        # 40, not 32: the track art is 36 tall and the fader cap lying down
        # is 30, so anything shorter squeezes the 9-patch and clips the cap.
        # The bar grew to 52 to hold it.
        lvl = surfer.slider(x + F(40), F(6), F(150), F(40))
        self.ui.add(lvl)
        lvl.color = surfer.rgb(210, 214, 226)
        x += F(200)
        self.ui.add(surfer.label("Bus", x, F(19), C_DIM, ui.FONT_SMALL))
        bus_dd = surfer.dropdown(x + F(30), F(12), F(62),
                                 [str(i) for i in range(BUSES)])
        self.ui.add(bus_dd)

        # The bus's master level, on the FX page where the web editor puts
        # it — the FX column's header. It is the bus's mixdown gain, not the
        # channel's, which is why it does not live in the channel strip.
        fx_page = pages[1][1]
        fxy = GRID_Y + 2 * (GRP_H + GRP_GAP) + F(10)
        fx_page.add(surfer.label("FX", GRID_X + F(8), fxy + F(8), C_INK,
                                 ui.FONT_MID))
        fx_page.add(surfer.label("Level", GRID_X + F(44), fxy + F(10), C_DIM,
                                 ui.FONT_SMALL))
        fxl = surfer.slider(GRID_X + F(92), fxy, F(220), F(40))
        fx_page.add(fxl)
        fxl.color = surfer.rgb(210, 214, 226)
        fx_out = surfer.label("", GRID_X + F(324), fxy + F(10), C_INK,
                              ui.FONT_SMALL)
        fx_page.add(fx_out)

        def set_bus_level(v):
            val = curve(True, LEVEL_MIN, LEVEL_MAX, v, LEVEL_OFFSET)
            bus_level[self.bus] = v
            fx_out.set_text(fmt(val))
            if self.active:
                synth.wire(BUS_WIRE.replace("%i", str(chan_num()))
                           .replace("%v", fmt_wire(val)) + "Z")
        bus_level = {}
        fxl.value = uncurve(True, LEVEL_MIN, LEVEL_MAX, LEVEL_DEF, LEVEL_OFFSET)
        fx_out.set_text(fmt(LEVEL_DEF))
        fxl.callback = set_bus_level

        # page buttons, right-aligned. Sized off `pages` and not off
        # PAGES: World is built beside them rather than out of the knob
        # table, so the count that matters is how many there ARE.
        page_bs = []
        px = W - F(8) - len(pages) * F(76)
        for i, (nm, _g) in enumerate(pages):
            b = surfer.button(px + i * F(76), F(12), F(70), F(28), nm)
            self.ui.add(b)
            page_bs.append(b)

            def go(_v, idx=i):
                set_page(idx)
            b.callback = go

        def set_page(idx):
            self.page = idx
            for i, (_nm, g) in enumerate(pages):
                g.hidden = i != idx

        # ---- the channel strip's own controls
        def set_level(v):
            val = curve(True, LEVEL_MIN, LEVEL_MAX, v, LEVEL_OFFSET)
            if self.active:
                synth.wire(LEVEL_WIRE.replace("%i", str(chan_num()))
                           .replace("%v", fmt_wire(val)) + "Z")
        lvl.value = uncurve(True, LEVEL_MIN, LEVEL_MAX, LEVEL_DEF, LEVEL_OFFSET)
        lvl.callback = set_level

        def set_active(v):
            self.active = bool(v)
            if self.active:
                resend()
            else:
                synth.wire("i%dn0l0Z" % chan_num())   # all notes off
        act.callback = set_active

        def choose_chan(i):
            self.chan = int(i)
            restore()
        chan_dd.callback = choose_chan

        def choose_bus(i):
            """Move this channel to another bus. The effects follow, because
            they belong to the bus — so the panel has to show that bus's."""
            self.bus = int(i)
            synth.wire("i%dz%dZ" % (chan_num(), self.bus))
            restore_bus()
            globals_send()
        bus_dd.callback = choose_bus

        def restore_bus():
            """The effect knobs, for whichever bus this channel is on."""
            for section in BUS_SECTIONS:
                for nm, wire, log, lo, hi, dflt, off in KNOBS[section]:
                    w = knobs.get((section, nm))
                    if w is None or log is None:
                        continue
                    v = vals.get(key(self.chan, section, nm),
                                 uncurve(log, lo, hi, dflt, off))
                    vals[key(self.chan, section, nm)] = v
                    w.value = v
                    show(section, nm, curve(log, lo, hi, v, off))
            v = bus_level.get(self.bus,
                              uncurve(True, LEVEL_MIN, LEVEL_MAX, LEVEL_DEF,
                                      LEVEL_OFFSET))
            fxl.value = v
            fx_out.set_text(fmt(curve(True, LEVEL_MIN, LEVEL_MAX, v, LEVEL_OFFSET)))

        def restore():
            """Put every knob where THIS channel left it, without sending:
            the channel already holds those values, and a resend on every
            switch would be a burst of wire for nothing."""
            for section, items in KNOBS.items():
                if _is_global(section):
                    continue
                for nm, wire, log, lo, hi, dflt, off in items:
                    w = knobs.get((section, nm))
                    if w is None:
                        continue
                    if log is None:
                        try:
                            i = list(WAVE_VALUES).index(dflt)
                        except ValueError:
                            i = 0
                        w.value = vals.get(key(self.chan, section, nm), i)
                        continue
                    v = vals.get(key(self.chan, section, nm),
                                 uncurve(log, lo, hi, dflt, off))
                    vals[key(self.chan, section, nm)] = v
                    w.value = v
                    show(section, nm, curve(log, lo, hi, v, off))

        def resend():
            """Every per-channel knob, in one batch. The wire is built here
            and handed to synth.wire together, because the cost is per CALL
            and not per message."""
            if not self.active:
                return
            n = str(chan_num())
            out = []
            for section, items in KNOBS.items():
                if _is_global(section):
                    continue
                for nm, wire, log, lo, hi, dflt, off in items:
                    if log is None:
                        # a wave: the stored value is the CHOICE, not a 0..1
                        i = vals.get(key(self.chan, section, nm), 0)
                        wv = WAVE_VALUES[i] if 0 <= i < len(WAVE_VALUES) else 0
                        msg = wire.replace("%v", str(wv))
                    else:
                        v = vals.get(key(self.chan, section, nm),
                                     uncurve(log, lo, hi, dflt, off))
                        msg = wire.replace("%v", fmt_wire(curve(log, lo, hi, v, off)))
                    msg = msg.replace("%i", n)
                    out.append(msg if msg.endswith("Z") else msg + "Z")
            synth.wire(*out)

        def clear(_v=None):
            """Back to the patch's own defaults, and say so on the wire.

            It also STOPS whatever the World page is running. Clear means
            "put this board back the way it came up", and a sketch left
            playing over freshly defaulted knobs is neither of the two
            states the button offers."""
            if self.world is not None:
                self.world.stop()
            for section, items in KNOBS.items():
                for nm, wire, log, lo, hi, dflt, off in items:
                    if log is None:
                        try:
                            i = list(WAVE_VALUES).index(dflt)
                        except ValueError:
                            i = 0
                        vals[key(self.chan, section, nm)] = i
                        w = knobs.get((section, nm))
                        if w is not None:
                            w.value = i
                        continue
                    v = uncurve(log, lo, hi, dflt, off)
                    vals[key(self.chan, section, nm)] = v
                    w = knobs.get((section, nm))
                    if w is not None:
                        w.value = v
                    show(section, nm, dflt)
            resend()
            globals_send()
        clear_b.callback = clear

        def globals_send():
            """The bus's effects. Addressed to the CHANNEL — that is how AMY
            finds which bus — so this is a channel send like any other."""
            n = str(chan_num())
            out = []
            for section, items in KNOBS.items():
                if not _is_global(section):
                    continue
                for nm, wire, log, lo, hi, dflt, off in items:
                    v = vals.get(key(self.chan, section, nm),
                                 uncurve(log, lo, hi, dflt, off))
                    msg = wire.replace("%v", fmt_wire(curve(log, lo, hi, v, off)))
                    out.append(msg.replace("%i", n) + "Z")
            synth.wire(*out)

        # (section, name) -> CC number, per CHANNEL: a controller mapping
        # belongs to the synth it drives, not to the panel.
        ccs = {}

        def cc_key(section, name):
            return (self.chan, section, name)

        def knob_spec(section, name):
            for nm, wire, log, lo, hi, dflt, off in KNOBS[section]:
                if nm == name:
                    return wire, log, lo, hi, off
            return None

        def send_cc_map(which, cc, chan=None):
            """Tell AMY that this CC drives this knob.

            The change_code goes on the wire with %i and %v STILL IN IT — AMY
            keeps the template and substitutes the channel and the scaled
            value when the controller moves. That is what makes the mapping
            survive a channel being moved to another bus, and it is why the
            min/max/log/offset have to travel with it: AMY does the scaling,
            so it needs the same curve this panel would have used."""
            spec = knob_spec(*which)
            if spec is None:
                return
            wire, log, lo, hi, off = spec
            if chan is None:
                chan = chan_num()
            ccs[cc_key(*which)] = (chan, cc)
            # The mapping is registered on the CONTROLLER's channel, because
            # that is where amy looks for it (midi_cc_mapping_root_by_chan).
            # The template names the PANEL's channel outright rather than
            # leaving %i for amy to fill: %i would resolve to the channel the
            # CC arrived on, which is the controller's, and a knob on channel
            # 1 driven from a controller on channel 3 would edit channel 3.
            synth.wire(CC_WIRE % (chan, cc, 1 if log else 0,
                                  fmt_wire(lo), fmt_wire(hi), fmt_wire(off),
                                  wire.replace("%i", str(chan_num()))) + "Z")

        def clear_cc_map(which):
            """Forget the mapping. AMY has no 'unmap' on this opcode, so the
            honest thing is to stop claiming one here and leave AMY's alone —
            assigning the CC elsewhere replaces it."""
            ccs.pop(cc_key(*which), None)

        knobcc = _KnobCC(self.ui.group, send_cc_map, clear_cc_map)

        def open_cc(section, name, log, lo, hi, off):
            got = ccs.get(cc_key(section, name))
            knobcc.open(section, name, got[1] if got else None, log, lo, hi, off,
                        got[0] if got else None)

        def on_midi(m):
            """A controller moved. AMY has ALREADY applied it — the mapping
            lives there — so this only moves the knob to match. Re-sending
            would fight the controller."""
            pair = m.cc
            if pair is None:
                return
            cc, val = pair
            if m.chan != chan_num():
                # Another channel's controller. Not ours to learn and not
                # ours to follow — in amy a mapping and the parameter it
                # drives share a channel, so a cross-channel mapping could
                # never fire. Tell Learn, which would otherwise just sit
                # there looking armed.
                knobcc.wrong_channel(cc, m.chan, chan_num())
                return
            if knobcc.heard(cc, m.chan):   # Learn was armed: claim it
                return
            # Matched on (channel, cc) — the pair the mapping was made with,
            # so a mapping keeps belonging to the channel it was made on even
            # after the panel is switched to another.
            for section, items in KNOBS.items():
                for nm, wire, log, lo, hi, dflt, off in items:
                    if log is None or ccs.get(cc_key(section, nm)) != (m.chan, cc):
                        continue
                    v = val / 127.0
                    vals[cc_key(section, nm)] = v
                    w = knobs.get((section, nm))
                    if w is not None:
                        w.value = v
                    show(section, nm, curve(log, lo, hi, v, off))

        midi.add(on_midi)

        def load_patch(num):
            """Put a patch on this channel. `K` picks the patch and the same
            message carries the voice count, which is what the web editor
            sends when you make a channel active."""
            synth.wire("K%di%div%dZ" % (num, chan_num(), POLYPHONY))

        preset = _Presets(self.ui.group, lambda num: choose_preset(num))

        def choose_preset(num):
            """Load a Juno preset onto this channel.

            NO resend() afterwards, and that was the bug: resend replays the
            panel's own knob values — which are K257's defaults — straight
            over the preset that was just loaded, so the sound never changed.
            The web editor does the opposite and reads the knob values BACK
            out of AMY's live synth state once the patch has settled.

            Until that readback exists the knobs keep showing K257's numbers
            while the sound is the preset's. They are not lying about what
            they will DO — turning one still sends that value — but they are
            not describing what you are hearing."""
            load_patch(num)

        preset_b.callback = lambda _v: preset.open()

        # ---- come up on channel 1, patch 257, exactly as asked
        load_patch(PATCH)
        resend()
        globals_send()

        # what the panel drew, for anything that has to drive it: surfer's
        # nodes cannot be walked from Python, so a screen that wants to be
        # tested says what it built — the same answer taskbar.layout() and
        # the editor's scr.tools give.
        self.knobs = knobs
        self.knobcc = knobcc
        self.ccs = ccs
        self.on_midi = on_midi
        self.preset = preset
        self.vals = vals
        self.pages = pages

    def frame(self):
        """The knob pages have nothing to do per frame; the World page
        has a sketch to run.

        `world.frame()` is called whichever page is up, and that is the
        point: a sketch is running on this board, so going back to the
        SYNTH page to turn a knob must not stop it. Only the KEYS are
        page-gated — the search box has no business collecting what was
        typed at a panel of knobs. The queue is drained either way, or
        a page flip would deliver a burst of stale keystrokes into it."""
        keys = surfer.keys()
        if self.world is not None:
            if self.page == self.world_page:
                self.world.keys(keys)
            self.world.frame()
        return True

    # No audio teardown for the PANEL, deliberately: it does not OWN a
    # synth, it adjusts one that was already there, and quitting a
    # control surface should leave the sound exactly as you set it. A
    # SKETCH is the other way round — it is code we started, so quitting
    # stops it and silences what it was holding. The MIDI subscription
    # goes too: it closes over this screen's widgets, and a dead screen
    # taking controller messages is a traceback per knob move.
    def closing(self):
        midi.remove(self.on_midi)
        if self.world is not None:
            self.world.close()
            self.world = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Amyboard().present()
if __name__ == "__main__":
    ui.run_standalone()
