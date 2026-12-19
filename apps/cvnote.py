"""cvnote -- the scale again, but AMY is the one driving the jacks.

`cvgate` books every edge from Python into a table in drivers/amy_p4.c.
This app books NOTHING. It hands a synth to amy with

    note_output = '<CV_GATE>,<pitch out>,<gate out>'

(shorepine/amy#1172) and then just plays notes at it through the C
sequencer. amy turns each note-on into 1V/oct on one control output and
a gate on another, from its own render thread, and nothing in Python is
in the path at all -- not the frame, not a lookahead, not a booking.

**THE TWO APPS EXIST TOGETHER ON PURPOSE.** Run them one after the
other on the same scope and the difference is the whole argument: both
should be exact, and this one gets there without tulip2 owning a
scheduler. What `cvgate` still has that this does not is the manual
mode -- a held level on either jack -- which is what to reach for when
a circuit is the suspect rather than the timing.

**IT IS AN ECHO, WHICH IS WHY YOU CAN HEAR IT.** A note output does not
divert a synth's notes away from its oscillators; the synth plays as it
always did and the note ALSO goes out. So this one is a real Juno patch
that you can hear on the audio jack while it drives the rack -- and
`internal sound` is the group's own BUS VOLUME rather than anything to
do with the note output, because muting the sound and stopping the CV
are different questions and should not share a button.

**NOTHING HERE KNOWS WHICH PIN THE GATE IS ON.** amy is told a control
output NUMBER; `drivers/amy_p4.c`'s `cv_output_hook` is the only thing
that knows 0 and 1 are the GP8413's jacks and 2 is the ULN2003A on
GPIO 2. python/gate.py still owns configuring that pin, lazily and low,
which is why this app touches `gate.out(False)` once at build and never
again: that call is what tells C the pin number and keeps the gate low
from power-on until somebody asks for it.

**THE TIMING IS THE C SEQUENCER'S**, so the pattern keeps playing when
you switch away from this app -- a music box, not a game. Quit stops it.
"""
import sys

import surfer

import amy
import gate
import synth
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
C_BG = surfer.rgb(18, 20, 26)
C_HEAD = surfer.rgb(120, 200, 255)
C_INK = surfer.rgb(228, 230, 236)
C_DIM = surfer.rgb(140, 144, 156)
C_WARN = surfer.rgb(252, 176, 60)
C_GATE = surfer.rgb(70, 240, 120)

# One octave of a major scale, in semitones above the root.
SCALE = (0, 2, 4, 5, 7, 9, 11, 12)

# The control outputs, as drivers/amy_p4.c publishes them. Numbers, not
# pins: what 2 is wired to is the driver's business and this app's whole
# point is that it does not need to know.
CV_PITCH = 0
CV_GATE_OUT = 2

# amy's own defaults, restated here only so the readout can say what
# voltage to expect on a meter: note = volts * 12 + 24.
SEMIS_PER_VOLT = 12.0
NOTE_AT_0V = 24.0

PPQ = 48                         # amy's sequencer resolution
STEPS = (24, 12, 6)              # ticks a step: 8th, 16th, 32nd
STEP_NAMES = ("1/8", "1/16", "1/32")
GATES = (0.25, 0.5, 0.9)         # of a step
GATE_NAMES = ("short", "half", "legato")

ROOTS = (24, 36, 48, 60)         # C1..C4; 0 V, 1 V, 2 V, 3 V at the jack

_tulip = sys.modules.get("tulip")


class Cvnote(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("cvnote", F(16), F(10), C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("a scale to CV out and gate out, driven "
                                 "by AMY's own note_output", F(165), F(22),
                                 C_DIM, ui.FONT_SMALL))

        self.root = 2                    # index into ROOTS
        self.step = 1                    # index into STEPS
        self.glen = 1                    # index into GATES
        self.running = False
        self.internal = True
        self.shown = {}
        self.err = None

        self.snd = synth.Group("cvnote")
        self.voice = None
        self.seq = None

        # -- what it is doing, in amy's own terms --------------------
        self.ui.add(surfer.label("note_output", F(16), F(74), C_INK,
                                 ui.FONT_MID))
        self.cfg_lbl = surfer.label("", F(16), F(104), C_HEAD, ui.FONT_MID)
        self.ui.add(self.cfg_lbl)
        self.map_lbl = surfer.label("", F(16), F(134), C_DIM, ui.FONT_SMALL)
        self.ui.add(self.map_lbl)

        self.ui.add(surfer.label("root", F(470), F(74), C_INK, ui.FONT_MID))
        self.root_lbl = surfer.label("", F(470), F(104), C_HEAD, ui.FONT_BIG)
        self.ui.add(self.root_lbl)
        self.volts_lbl = surfer.label("", F(470), F(150), C_DIM, ui.FONT_MID)
        self.ui.add(self.volts_lbl)

        self.ui.add(surfer.label("step", F(760), F(74), C_INK, ui.FONT_MID))
        self.step_lbl = surfer.label("", F(760), F(104), C_HEAD, ui.FONT_MID)
        self.ui.add(self.step_lbl)
        self.gate_lbl = surfer.label("", F(760), F(134), C_DIM, ui.FONT_MID)
        self.ui.add(self.gate_lbl)

        # -- controls -------------------------------------------------
        y = F(208)
        b = surfer.button(F(16), y, F(150), F(44), "run / stop")
        b.callback = lambda _v: self._toggle()
        self.ui.add(b)
        b = surfer.button(F(180), y, F(130), F(44), "octave -")
        b.callback = lambda _v: self._octave(-1)
        self.ui.add(b)
        b = surfer.button(F(324), y, F(130), F(44), "octave +")
        b.callback = lambda _v: self._octave(1)
        self.ui.add(b)
        b = surfer.button(F(468), y, F(130), F(44), "slower")
        b.callback = lambda _v: self._rate(1)
        self.ui.add(b)
        b = surfer.button(F(612), y, F(130), F(44), "faster")
        b.callback = lambda _v: self._rate(-1)
        self.ui.add(b)
        b = surfer.button(F(756), y, F(150), F(44), "gate length")
        b.callback = lambda _v: self._gatelen()
        self.ui.add(b)

        y = F(272)
        b = surfer.button(F(16), y, F(210), F(44), "internal sound")
        b.callback = lambda _v: self._internal()
        self.ui.add(b)
        b = surfer.button(F(240), y, F(130), F(44), "tempo -")
        b.callback = lambda _v: self._tempo(-6)
        self.ui.add(b)
        b = surfer.button(F(384), y, F(130), F(44), "tempo +")
        b.callback = lambda _v: self._tempo(6)
        self.ui.add(b)
        self.bpm_lbl = surfer.label("", F(530), y + F(12), C_INK, ui.FONT_MID)
        self.ui.add(self.bpm_lbl)

        self.ui.add(surfer.label("amy drives the jacks from its render "
                                 "thread -- nothing in Python is in the "
                                 "path", F(16), F(340), C_DIM, ui.FONT_SMALL))
        self.note = surfer.label("", F(16), H - F(42), C_WARN, ui.FONT_MID)
        self.ui.add(self.note)

        self._setup()
        self._draw()

    # -- the synth ----------------------------------------------------

    def _setup(self):
        """Allocate the synth and tell amy where its notes go.

        A REAL PATCH, deliberately: the note output is an echo, so this
        both sounds and drives, and hearing it is the quickest check
        that the pattern is running at all when the rack is silent."""
        if not hasattr(amy, "NOTE_OUTPUT_CV_GATE"):
            self.err = ("this build's AMY has no note_output -- "
                        "the submodule needs shorepine/amy#1172")
            self._say(self.err)
            return
        try:
            # Configuring the gate pin is still gate.py's: this one call
            # makes GPIO 2 an output, low, and reports the number to C.
            # Without it the driver's gate channel stays -1 and every
            # gate amy sends is dropped -- silently, which is why it is
            # here and not left to chance.
            if gate.supported():
                gate.out(False)
            self.voice = self.snd.Synth(polyphony=1, patch=0)
            self.voice.send(note_output="%d,%d,%d"
                            % (amy.NOTE_OUTPUT_CV_GATE, CV_PITCH, CV_GATE_OUT))
            self.seq = self.snd.Seq(2 * len(SCALE))
            self._say("stopped. run / stop starts the scale.")
        except Exception as e:
            self.err = "could not set up: %s" % e
            self._say(self.err)

    def _config_str(self):
        return "%d,%d,%d" % (amy.NOTE_OUTPUT_CV_GATE, CV_PITCH, CV_GATE_OUT)

    def _volts(self, note):
        return (note - NOTE_AT_0V) / SEMIS_PER_VOLT

    # -- the pattern --------------------------------------------------

    def _write(self):
        """The whole scale into the C sequencer, two slots a step.

        A note-on and its note-off are separate events at separate
        ticks, which is what gives the gate a LENGTH -- amy raises the
        gate on the one and drops it on the other, so the gate width is
        the thing this app is really setting."""
        if self.seq is None:
            return
        tick = STEPS[self.step]
        span = tick * len(SCALE)
        hold = max(1, int(tick * GATES[self.glen]))
        base = synth.downbeat()
        for i, semi in enumerate(SCALE):
            note = ROOTS[self.root] + semi
            self.seq.set(2 * i, tick=base + i * tick, period=span,
                         synth=self.voice.number, note=note, vel=1.0)
            self.seq.set(2 * i + 1, tick=base + i * tick + hold, period=span,
                         synth=self.voice.number, note=note, vel=0)
        # A NOTE SOUNDING WHEN THE PATTERN IS REWRITTEN LOSES ITS
        # NOTE-OFF WITH THE SLOT THAT HELD IT, and a gate whose note-off
        # never arrives stays up: the next note-on finds a note already
        # held and raises no edge, so the pattern plays on silently with
        # the jack stuck high. Reported from a real modular after a tap
        # on `gate length`, which is a rewrite like any other. So every
        # rewrite ends with an all-notes-off, which amy now passes
        # through to the note output (shorepine/amy#1172).
        self._panic()

    # -- the buttons --------------------------------------------------

    def _say(self, msg):
        self.note.set_text(msg)

    def _panic(self):
        """All notes off: velocity 0 with no note, which is amy's own
        spelling for it and the one shape that reaches a note output."""
        if self.voice is not None:
            try:
                self.voice.send(vel=0)
            except Exception:
                pass

    def _toggle(self):
        if self.err is not None or self.seq is None:
            return
        self.running = not self.running
        if self.running:
            self._write()
            self.seq.unmute()
            self._say("running -- %s notes, gate %s"
                      % (STEP_NAMES[self.step], GATE_NAMES[self.glen]))
        else:
            # Mute rather than clear: the events are remembered, so
            # starting again is one call, and amy's own note-offs have
            # already put the gate down.
            # Mute rather than clear: the events are remembered, so
            # starting again is one call. But muting WIPES the tags, so
            # a note sounding right now never gets the note-off that was
            # scheduled in one of them -- hence the panic, or the gate
            # stays up for ever and the app never plays again.
            self.seq.mute()
            self._panic()
            self._say("stopped. the gate is down and CV is holding.")

    def _restate(self, msg):
        if self.running:
            self._write()
        self._say(msg)

    def _octave(self, d):
        self.root = max(0, min(len(ROOTS) - 1, self.root + d))
        self._restate("root %d, so the scale runs %+.2f to %+.2f V"
                      % (ROOTS[self.root],
                         self._volts(ROOTS[self.root]),
                         self._volts(ROOTS[self.root] + SCALE[-1])))

    def _rate(self, d):
        self.step = max(0, min(len(STEPS) - 1, self.step + d))
        self._restate("%s notes" % STEP_NAMES[self.step])

    def _gatelen(self):
        self.glen = (self.glen + 1) % len(GATES)
        self._restate("gate %s (%d%% of a step)"
                      % (GATE_NAMES[self.glen], int(GATES[self.glen] * 100)))

    def _internal(self):
        """The GROUP'S BUS VOLUME, not the note output.

        Silencing what AMY plays and stopping what the jacks do are
        different questions, and a button that did both would make the
        echo impossible to demonstrate."""
        self.internal = not self.internal
        self.snd.volume(1.0 if self.internal else 0.0)
        self._say("internal sound %s -- the jacks are unaffected"
                  % ("on" if self.internal else "off"))

    def _tempo(self, d):
        bpm = max(40, min(220, int(synth.tempo()) + d))
        synth.tempo(bpm)
        self._say("tempo %d bpm" % bpm)

    # -- drawing ------------------------------------------------------

    def _put(self, node, key, text):
        if self.shown.get(key) != text:
            self.shown[key] = text
            node.set_text(text)

    def _draw(self):
        if self.err is None:
            self._put(self.cfg_lbl, "cfg", "'%s'" % self._config_str())
            self._put(self.map_lbl, "map",
                      "synth %s   pitch -> control out %d   gate -> control "
                      "out %d (GPIO %d)"
                      % (self.voice.number if self.voice else "-",
                         CV_PITCH, CV_GATE_OUT, gate.PIN_OUT))
        root = ROOTS[self.root]
        self._put(self.root_lbl, "root", "note %d" % root)
        self._put(self.volts_lbl, "volts", "%+.2f to %+.2f V"
                  % (self._volts(root), self._volts(root + SCALE[-1])))
        self._put(self.step_lbl, "step", "%s notes" % STEP_NAMES[self.step])
        self._put(self.gate_lbl, "glen", "gate %s" % GATE_NAMES[self.glen])
        self._put(self.bpm_lbl, "bpm", "%d bpm" % int(synth.tempo()))

    # -- hooks --------------------------------------------------------

    def frame(self):
        self._draw()
        return True

    def closing(self):
        # Quit means silence, on both sides. The note output is amy's
        # and outlives this app's Python; releasing the synth takes the
        # instrument away, and the gate is put down by hand because a
        # gate left high is a stuck note on whatever is patched to it.
        try:
            if self.seq is not None:
                self.seq.mute()
            self._panic()
            self.snd.release()
        except Exception:
            pass
        try:
            if gate.supported():
                gate.out(False)
        except Exception:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Cvnote().present()
if __name__ == "__main__":
    ui.run_standalone()
