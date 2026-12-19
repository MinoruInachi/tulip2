"""cvscope -- CV in 1, CV in 2 and gate in on one scrolling axis.

Three traces, one voltage axis, running right to left: CV in 1 in
cyan, CV in 2 in amber, gate in in green. The window is 2 to 30
seconds; the readouts above the plot are the live values.

**THE GATE IS DRAWN AS THE VOLTAGE IT IS.** Low sits on 0 V and high
on +5 V, which is what a gate actually is on a patch cable -- so
looping gate out into CV in 2 puts the same signal on two traces and
they land on top of each other. A gate drawn on a lane of its own
would have made that comparison impossible, and it is most of what
this app is for.

Which is also the one thing to know before reading it: **two traces at
the same voltage are one trace**, the last one drawn, because an Image
is write-only from Python and there is no pixel to read back and
blend. The readouts above the plot carry all three numbers whatever
the plot is showing, which is what they are for. With nothing patched
both CV inputs float at about +1.12 V -- not zero -- so out of the box
the two voltage traces sit on top of each other.

**IT SCROLLS BY RING AND OFFSET, AND DAMAGES NOTHING** -- audioview's
shape, and its measurements are what this is sized against. One column
per step is written into an image used as a ring and the scroll is the
layer's own offset: a band shift is ONE DMA that slides what is
already composed and asks the compositor for only the newly exposed
sliver. Calling `damage()` as well is what makes the same drawing cost
a whole-pane repaint every frame -- 31 ms against 3 on the P4 -- so
nothing here damages anything.

**WHAT IT CANNOT SEE, and the app says so rather than lying about it.**
A column is sampled once per frame, so this is a 60 Hz view of an ADC
that scans at 250 Hz (`cv_read_task`, one scan per FreeRTOS tick) and
of a gate that can move far faster than either. Two honest answers
rather than one pretty one:

- **The CV traces are a LINE between samples**, drawn from the previous
  column's value to this one's, so a fast ramp reads as a ramp rather
  than as a row of unconnected dots. What it cannot show is a wiggle
  that happened entirely between two frames.
- **The gate carries its own EDGE COUNT, which is exact.** Its handler
  is an interrupt, so a pulse far narrower than a frame is still
  counted even though no sample ever caught it high. A column whose
  count moved but whose level did not is drawn FULL HEIGHT between the
  two rails, which is the honest picture of "something happened in
  here that this axis cannot resolve".

That counting is opt-in for the reason cvgate's is: an input with no
cable on it floats, and a floating pin with a soft interrupt armed
makes an edge every time it drifts past the threshold. `gate.read()`
configures the pin and stops there; `watch edges` is what subscribes.

**THE AXIS IS +/-5 V AND THE ADC IS NOT.** The jack is safe to +/-10 V
but the ADC RESOLVES less (`_adc_range`), so anything past that
reads back flat whatever the plot does -- which is where a 1V/oct
quantizer's top octaves land. Out-of-range samples are clamped to the
rail AND marked, so a trace pinned at the top is distinguishable from
one that merely got there.
"""
import sys

import surfer

import gate
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BG = surfer.rgb(18, 20, 26)
PLOT_BG = surfer.rgb(12, 14, 20)
GRID = surfer.rgb(44, 48, 60)
ZERO = surfer.rgb(86, 92, 110)
TGRID = surfer.rgb(32, 36, 46)
C_HEAD = surfer.rgb(120, 200, 255)
C_INK = surfer.rgb(228, 230, 236)
C_DIM = surfer.rgb(140, 144, 156)
C_WARN = surfer.rgb(252, 176, 60)

# The three traces, chosen to stay apart from each other and from the
# paper. WHERE TWO COINCIDE, THE LAST ONE DRAWN IS WHAT YOU SEE, and
# nothing can fix that here: an Image is write-only from Python, so
# there is no reading a pixel back to blend it. The order is gate, then
# CV 2, then CV 1 -- the gate is a wide step and belongs behind, and of
# the two voltages the first channel is the one conventionally read as
# primary. The readouts above the plot are the tiebreak, and they are
# why they sit up there in each trace's own colour. Measured on the
# bench with nothing patched: both inputs float at about +1.12 V, so
# the two CV traces coincide exactly, which is how this was found.
C_CV1 = surfer.rgb(90, 210, 255)      # cyan
C_CV2 = surfer.rgb(255, 176, 72)      # amber
C_GATE = surfer.rgb(70, 240, 120)     # green
C_CLIP = surfer.rgb(255, 92, 92)      # a sample that hit the rail

AXES = (5.0, 10.0)         # the axis, volts either way; a button picks
GATE_V = 5.0               # what a gate reads as when it is high

def _adc_range():
    """The volts CV in can tell apart. It is the BOARD's -- the divider
    in front of the converter -- so c_amy says."""
    try:
        import c_amy
        return c_amy.pins()["cv_in"]
    except Exception:
        return (-10.0, 6.3)


ADC_LO, ADC_HI = _adc_range()

SECONDS = (2, 5, 10, 30)   # the window, fastest first

PLOT_X = F(56)
PLOT_Y = F(92)
PLOT_W = max(64, W - PLOT_X - F(16))
PLOT_H = max(80, H - PLOT_Y - F(150))
MID = PLOT_H // 2

# A vertical rule every second.
TICK_MS = 1000

_tulip = sys.modules.get("tulip")


def _now():
    """The MACHINE's wall clock, not amy's.

    This plots external signals against real time, and `tulip.ticks_ms`
    is the clock that keeps running whatever the render is doing and
    accumulates rather than wrapping every twelve days."""
    if _tulip is not None:
        return _tulip.ticks_ms()
    import time
    return time.ticks_ms()


class Cvscope(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, BG))
        root.add(surfer.label("cvscope", F(16), F(10), C_HEAD, ui.FONT_BIG))
        root.add(surfer.label("CV in 1, CV in 2 and gate in on one axis",
                              F(170), F(22), C_DIM, ui.FONT_SMALL))

        self.vmax = AXES[0]
        self.span = 2                  # index into SECONDS
        self.shown = {}
        self.acc = 0.0                 # sub-pixel carry of the timeline
        self.last_ms = _now()
        self.cursor = 0                # where in the ring the newest column is
        self.prev = [MID, MID, MID]    # last y of each trace, for the line
        self.prev_edges = 0
        self.tick_acc = 0.0            # ms until the next vertical rule
        self.clipped = [False, False]
        self.vals = [0.0, 0.0]
        self.gate_on = False

        # -- the readouts, one per trace, in the trace's own colour ----
        self.ui.add(surfer.label("CV in 1", F(16), F(56), C_CV1, ui.FONT_MID))
        self.v1 = surfer.label("", F(110), F(56), C_CV1, ui.FONT_MID)
        self.ui.add(self.v1)
        self.ui.add(surfer.label("CV in 2", F(250), F(56), C_CV2, ui.FONT_MID))
        self.v2 = surfer.label("", F(344), F(56), C_CV2, ui.FONT_MID)
        self.ui.add(self.v2)
        self.ui.add(surfer.label("gate in", F(484), F(56), C_GATE,
                                 ui.FONT_MID))
        self.vg = surfer.label("", F(566), F(56), C_GATE, ui.FONT_MID)
        self.ui.add(self.vg)
        self.span_lbl = surfer.label("", W - F(200), F(56), C_INK, ui.FONT_MID)
        self.ui.add(self.span_lbl)

        # -- the axis, which does NOT scroll --------------------------
        #
        # Outside the layer on purpose: it is the one thing on this
        # screen that must stay where it is while everything under it
        # moves, and a label drawn into the ring would march off the
        # edge with the data it names.
        self.axis_lbls = []
        for v in self._grid():
            n = surfer.label(self._volts(v), F(12), PLOT_Y + self._y(v) - F(8),
                             C_DIM, ui.FONT_SMALL)
            root.add(n)
            self.axis_lbls.append(n)

        # -- the plot -------------------------------------------------
        self.img = surfer.image_new(PLOT_W, PLOT_H, 0)   # 0 = opaque 565
        self._paper()
        self.layer = surfer.layer(self.img, PLOT_X, PLOT_Y, PLOT_W)
        self.layer.fast_scroll(True)
        root.add(self.layer)

        # -- controls -------------------------------------------------
        y = PLOT_Y + PLOT_H + F(20)
        b = surfer.button(F(16), y, F(110), F(44), "slower")
        b.callback = lambda _v: self._span(1)
        self.ui.add(b)
        b = surfer.button(F(136), y, F(110), F(44), "faster")
        b.callback = lambda _v: self._span(-1)
        self.ui.add(b)
        b = surfer.button(F(256), y, F(150), F(44), "watch edges")
        b.callback = lambda _v: self._watch()
        self.ui.add(b)
        b = surfer.button(F(536), y, F(110), F(44), "+/- 5 / 10")
        b.callback = lambda _v: self._axis()
        self.ui.add(b)
        b = surfer.button(F(416), y, F(110), F(44), "clear")
        b.callback = lambda _v: self._clear()
        self.ui.add(b)

        self.note = surfer.label("", F(16), H - F(42), C_WARN, ui.FONT_MID)
        self.ui.add(self.note)

        # Neither jack is assumed: this app is what tells you one of
        # them is missing, so it says which rather than raising into
        # the host's crash handler on the first frame.
        self.cv_ok = True
        try:
            if _tulip is None:
                raise RuntimeError("not running under tulip")
            _tulip.cv_in(0)
        except Exception as e:
            self.cv_ok = False
            self._say("no CV in: %s" % e)
        self.gate_ok = gate.supported()
        if not self.cv_ok and not self.gate_ok:
            self._say("nothing to plot on this build: no CV, no GPIO")
        elif not self.gate_ok:
            self._say("no GPIO on this build, so no gate trace")
        elif self.cv_ok:
            self._say("gate low reads 0 V and high reads +5 V, "
                      "so a loopback lands on the CV trace")
        self._draw_labels()

    # -- the axis -----------------------------------------------------

    def _grid(self):
        """The horizontal lines, top to bottom: five at either scale,
        so changing it re-words the labels and moves nothing."""
        return [self.vmax * f / 2 for f in (2, 1, 0, -1, -2)]

    def _volts(self, v):
        return "%+.1f" % v if v else " 0.0"

    def _axis(self):
        self.vmax = AXES[(AXES.index(self.vmax) + 1) % len(AXES)]
        for n, v in zip(self.axis_lbls, self._grid()):
            n.set_text(self._volts(v))
        self._clear()                  # drawn at the old scale

    def _y(self, volts):
        """Volts to a row of the plot, clamped to the rails.

        The clamp is the DRAWING's, not a measurement: `_sample` is what
        decides a value was out of range, and it does so against the
        ADC's own ceiling rather than against this axis."""
        y = MID - int(volts * (MID - 1) / self.vmax)
        return 0 if y < 0 else (PLOT_H - 1 if y >= PLOT_H else y)

    def _paper(self):
        """Blank paper with the GRATICULE ALREADY ON IT, across the
        whole ring rather than a column at a time.

        The grid is drawn per column as the timeline advances, which is
        right while data is flowing and is wrong for the first ten
        seconds after the app opens: an empty black rectangle is
        indistinguishable from a scope that is not working, and this one
        cannot tell you otherwise because on a quiet patch every trace
        is legitimately flat. Laying the axis down first costs one fill
        per line, once."""
        self.img.fill(PLOT_BG)
        for v in self._grid():
            self.img.fill(ZERO if v == 0 else GRID, 0, self._y(v), PLOT_W, 1)

    # -- the buttons --------------------------------------------------

    def _say(self, msg):
        self.note.set_text(msg)

    def _span(self, d):
        s = max(0, min(len(SECONDS) - 1, self.span + d))
        if s == self.span:
            return
        self.span = s
        # The history on screen was drawn at the OLD scale, so keeping
        # it would be a plot whose left half means a different number of
        # seconds per pixel than its right. Nothing can label that.
        self._clear()

    def _watch(self):
        if not self.gate_ok:
            self._say("no GPIO on this build")
            return
        if gate.watching():
            self._say("already counting edges on GPIO %d" % gate.PIN_IN)
            return
        gate.reset()
        gate.edges()                   # the subscription
        self.prev_edges = 0
        self._say("counting edges on GPIO %d -- a pulse thinner than a "
                  "frame now shows as a full-height column" % gate.PIN_IN)

    def _clear(self):
        self._paper()
        self.cursor = 0
        self.layer.set_offset(0)
        self.layer.damage()            # a wipe IS a whole-pane change
        self.acc = 0.0
        self.tick_acc = 0.0
        self.prev = [MID, MID, MID]
        self.last_ms = _now()

    # -- sampling -----------------------------------------------------

    def _sample(self):
        """Read all three jacks once. Cheap by construction: `cv_in` is
        the poll task's cached float and never touches I2C, and
        `gate.read()` is one GPIO register."""
        if self.cv_ok:
            for ch in (0, 1):
                v = _tulip.cv_in(ch)
                # OUT OF RANGE IS THE ADC'S QUESTION, not the axis's:
                # the plot stops at 5 V or 10, whichever
                # was picked, while the converter has ends of its own
                # and everything past them reads the same number.
                self.clipped[ch] = v >= ADC_HI - 0.01 or v <= ADC_LO + 0.01
                self.vals[ch] = v
        if self.gate_ok:
            self.gate_on = gate.read()

    # -- drawing ------------------------------------------------------

    def _column(self, cur, adv, ticked):
        """One step of the ring: the paper, the grid, then the traces.

        `adv` wide rather than one pixel at a time, because a step that
        moved two pixels has two pixels of new paper to fill and the
        line through it is the same line."""
        img = self.img
        img.fill(PLOT_BG, cur, 0, adv, PLOT_H)
        if ticked:
            img.fill(TGRID, cur, 0, adv, PLOT_H)
        for v in self._grid():
            img.fill(ZERO if v == 0 else GRID, cur, self._y(v), adv, 1)

        # The GATE first, so a CV trace riding on top of it stays
        # readable -- which is exactly what a loopback looks like.
        if self.gate_ok:
            y = self._y(GATE_V if self.gate_on else 0.0)
            self._line(cur, adv, 2, y, C_GATE)
            # An edge the SAMPLES missed: the count is an interrupt's
            # and is exact, so a column that saw movement without a
            # change of level is drawn between both rails rather than
            # pretending the line was flat.
            if gate.watching():
                n = gate.edges()[0]
                if n != self.prev_edges:
                    moved = n - self.prev_edges
                    self.prev_edges = n
                    if moved > 1 or self.prev[2] == y:
                        lo, hi = self._y(GATE_V), self._y(0.0)
                        img.fill(C_GATE, cur, lo, adv, hi - lo + 1)

        if self.cv_ok:
            for ch in (1, 0):          # channel 1 on top; see the palette
                y = self._y(self.vals[ch])
                self._line(cur, adv, ch, y,
                           C_CLIP if self.clipped[ch]
                           else (C_CV1 if ch == 0 else C_CV2))

    def _line(self, cur, adv, slot, y, colour):
        """A segment from the previous column's row to this one's, so a
        moving signal reads as a line and not as a column of dots."""
        y0 = self.prev[slot]
        self.prev[slot] = y
        lo, hi = (y0, y) if y0 <= y else (y, y0)
        self.img.fill(colour, cur, lo, adv, hi - lo + 1)

    def _draw_labels(self):
        def put(node, key, text):
            if self.shown.get(key) != text:
                self.shown[key] = text
                node.set_text(text)
        if self.cv_ok:
            put(self.v1, "v1", "%+.3f V" % self.vals[0])
            put(self.v2, "v2", "%+.3f V" % self.vals[1])
        else:
            put(self.v1, "v1", "--")
            put(self.v2, "v2", "--")
        if self.gate_ok:
            n = gate.edges()[0] if gate.watching() else None
            put(self.vg, "vg", ("high" if self.gate_on else "low")
                + ("" if n is None else "   %d edges" % n))
        else:
            put(self.vg, "vg", "--")
        put(self.span_lbl, "span", "%d s across" % SECONDS[self.span])

    # -- hooks --------------------------------------------------------

    def frame(self):
        now = _now()
        dt = now - self.last_ms
        self.last_ms = now
        # A GAP IS NOT A SLOW FRAME: a backgrounded app's frame() is
        # never called, so coming back shows seconds of wall clock and
        # scrolling all of it would wipe the plot with one blank sweep.
        # audioview's own rule, arrived at the same way.
        if dt < 0 or dt > SECONDS[self.span] * 250:
            dt = 0

        self._sample()

        px_per_ms = PLOT_W / (SECONDS[self.span] * 1000.0)
        self.acc += dt * px_per_ms
        adv = int(self.acc)
        if adv > 0:
            self.acc -= adv
            if adv > PLOT_W // 4:      # a stall, not a scroll
                adv = PLOT_W // 4
            self.tick_acc += dt
            ticked = self.tick_acc >= TICK_MS
            if ticked:
                self.tick_acc -= TICK_MS
            cur = self.cursor
            # The ring wraps, and a step that straddles the seam is two
            # writes rather than one that runs off the end.
            room = PLOT_W - cur
            if adv <= room:
                self._column(cur, adv, ticked)
            else:
                self._column(cur, room, ticked)
                self._column(0, adv - room, False)
            self.cursor = (cur + adv) % PLOT_W
            # NOTHING IS DAMAGED. The offset's band shift moves what is
            # already composed and dirties only the sliver just exposed;
            # damaging as well repaints the whole plot every frame.
            self.layer.set_offset(self.cursor)

        self._draw_labels()
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Cvscope().present()
if __name__ == "__main__":
    ui.run_standalone()
