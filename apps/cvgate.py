"""cvgate -- a scope target for the CV and gate jacks.

Plays a scale on CV out at 1V/oct and toggles gate out at every note
transition, so a scope on the two answers three questions at once: does
CV out move, does gate out move, and do they line up.

**IT BOOKS THE JACKS, IT DOES NOT WRITE THEM, and that is the whole
app.** Every edge and every voltage is handed to C with the AMY
millisecond it is wanted at (`gate.at`, `tulip.cv_at`), and a table in
drivers/amy_p4.c is drained once per rendered block -- so the cadence
is the render's 1.45 ms rather than this app's frame. The first version
wrote both jacks from `frame()` and the bench measured what that
costs: 500 ms asked came out at **513.5**, because 500 ms is 30.1
frames and a step can only ever land on a whole one (31 x 16.57 =
513.7). The wrong answer, every time, not noise around the right one.

Booking ahead is what makes a Python caller adequate for the job:
`frame()` only has to get an event in before its moment arrives, and
`LOOKAHEAD_MS` is eighteen frames of slack for that. Early is free.

**THE GATE FALLS BEFORE THE CV MOVES, AND THAT IS NOW FREE.** Both are
booked for the SAME millisecond at the top of each step, and the order
falls out of the two chips: a gate is a `gpio_set_level` written where
it is decided (~100 ns), while CV crosses a mailbox and its own I2C
task (208 us). So the gate is always already low when the jack starts
moving, and the CV then has the whole gap to settle before anything
downstream is told to look at it -- which is what a hardware sequencer
does, and what stops an external envelope hearing the slide between
two notes.

**THE PERIOD IT REPORTS IS MEASURED IN C**, off the writes that
actually reached the pin (`gate.out_state()`). It has to be: an app
polling its own gate at frame rate could only ever re-quantise the
period to the frame it just escaped, and would report 513 for a gate
that was on 500 all along.

**IT KEEPS RUNNING WHEN YOU SWITCH AWAY FROM IT**, and that is the
app model's own divide rather than a special case: a music box plays
on while you go and look at something else, and a game stops. This is
a SIGNAL GENERATOR -- the whole reason its edges went into C is that
they do not need an app on screen -- so it belongs on the music box's
side, and the first version was on the wrong one. It stopped itself in
`deactivate`, which meant opening `cvscope` to LOOK at the pattern was
the one action guaranteed to end it.

That takes a machine timer, not a frame. A backgrounded app's `frame()`
is never called, so booking from there runs the table dry one
lookahead later however faithful the bookings are; `task.every` is the
MACHINE's timer -- wall clock, machine scope, runs while you are
hidden -- which is what task.py is for and what `self.ui.after` is
deliberately not. `frame()` is left with the drawing, which is the
only part that needs to be on screen to matter.

Quitting is still silence. `closing` cancels the timer, drops the
bookings and puts both jacks back, because C does not care that the
app that booked them has gone.

Manual mode (stop it) is the other half and is what to reach for first
on a bench: a held level on either jack is what a meter reads, and a
circuit that does nothing at DC has no business being scoped.
"""
import sys

import surfer

import gate
import task
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
C_BG = surfer.rgb(18, 20, 26)
C_HEAD = surfer.rgb(120, 200, 255)
C_INK = surfer.rgb(228, 230, 236)
C_DIM = surfer.rgb(140, 144, 156)
C_WARN = surfer.rgb(252, 176, 60)
C_GATE = surfer.rgb(70, 240, 120)

# One octave of a major scale at 1V/oct, so the staircase runs 0 to
# exactly 1.000 V and the top step is a round number to read off a
# scope. Semitones, not volts, because that is what a scale is.
SCALE = (0, 2, 4, 5, 7, 9, 11, 12)
VOLTS_PER_SEMITONE = 1.0 / 12.0


def _ramp(v):
    """Whole volts from -v up to +v and back, the ends once each, so it
    loops with no step bigger than a volt."""
    return tuple(float(x) for x in list(range(-v, v)) + list(range(v, -v, -1)))


# What the CV jack plays, in volts. The octave is what a 1V/oct rack
# wants to hear; the ramps are for checking the jack itself, the second
# over everything the DAC can make. Looped back, a Tulip's own CV in
# reads a narrower window than that, so the ends look flat there.
RANGES = (("1 octave", tuple(n * VOLTS_PER_SEMITONE for n in SCALE)),
          ("+/-5 V", _ramp(5)),
          ("+/-10 V", _ramp(10)))

# Milliseconds a whole step lasts, slowest first.
RATES = (1000, 500, 250, 125, 60)

# The gate's low time inside a step. A FRACTION at the fast end, or a
# 60 ms step could not hold an 80 ms gap; generous at the slow end
# because the DAC mailbox is drained by its own task and the gap is
# what makes "the CV had settled" a claim rather than a hope.
GAP_MS = 80

# How far ahead to book. Eighteen frames at rest and eleven under the
# worst frame this machine has measured (31 ms), which is the whole
# budget a booking asks of Python: get there before the moment does.
LOOKAHEAD_MS = 300

# ...and how often the machine timer tops the table up. A third of the
# lookahead, so two topping-ups can be missed entirely before a single
# edge is. It is polled from the host tick like everything else, so the
# floor is a frame -- what the timer buys is not a finer cadence, it is
# running AT ALL while this app is off screen.
BOOK_MS = 100

_tulip = sys.modules.get("tulip")


def _ahead(a, b):
    """`a - b` as a signed 32-bit difference.

    AMY's millisecond clock wraps every 49.7 days, so a plain compare
    strands every pending step at the rollover. C uses AMY_TIME_GEQ for
    exactly this; the arithmetic has to match on both sides of the
    table or a booking made here is unreachable there."""
    d = (a - b) & 0xFFFFFFFF
    return d - 0x100000000 if d & 0x80000000 else d


class Cvgate(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("cvgate", F(16), F(10), C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("a scale or a ramp on CV out, a gate on "
                                 "every step -- both booked in C",
                                 F(150), F(22), C_DIM, ui.FONT_SMALL))

        self.channel = 0                 # CV out 1
        self.rate = 1                    # index into RATES
        self.range = 0                   # index into RANGES
        self.running = False
        self.t0 = 0                      # amy ms of step 0
        self.booked = 0                  # steps handed to C so far
        self.idx = 0                     # ...and the one sounding NOW
        self.volts = 0.0
        self.gate_on = False
        self.lost = 0                    # bookings the table refused
        self.booker = None               # the MACHINE timer that books
        self.shown = {}                  # what each label last drew

        # -- the two jacks, each with its own readout ------------------
        self.ui.add(surfer.label("CV out 1", F(16), F(74), C_INK, ui.FONT_MID))
        self.cv_lbl = surfer.label("", F(16), F(104), C_HEAD, ui.FONT_BIG)
        self.ui.add(self.cv_lbl)
        self.note_lbl = surfer.label("", F(16), F(150), C_DIM, ui.FONT_MID)
        self.ui.add(self.note_lbl)

        self.ui.add(surfer.label("gate out", F(330), F(74), C_INK,
                                 ui.FONT_MID))
        self.led = surfer.led(F(334), F(112), C_GATE)
        # the art does not grow, so its MIDDLE is what scales
        hh = self.led.node.h // 2
        self.led.node.y_pos = F(112 + hh) - hh
        self.ui.add(self.led)
        self.gate_lbl = surfer.label("", F(366), F(104), C_HEAD, ui.FONT_BIG)
        self.ui.add(self.gate_lbl)
        self.pin_lbl = surfer.label("GPIO %d out, GPIO %d in"
                                    % (gate.PIN_OUT, gate.PIN_IN),
                                    F(330), F(150), C_DIM, ui.FONT_MID)
        self.ui.add(self.pin_lbl)

        # -- gate IN, and it is OFF until asked for -------------------
        #
        # Arming it configures GPIO 3 and subscribes a soft interrupt,
        # and an input pin with nothing on the other end FLOATS. On a
        # bench with the jack unwired that is not a quiet no-op: it is
        # an edge every time the pin drifts past the threshold, each
        # one scheduling a Python handler, which is a way to make the
        # machine crawl while looking like the app is broken. So it
        # stays unconfigured until somebody with a cable says so.
        self.ui.add(surfer.label("gate in", F(330), F(190), C_INK,
                                 ui.FONT_MID))
        self.in_lbl = surfer.label("not watching", F(410), F(190), C_DIM, ui.FONT_MID)
        self.ui.add(self.in_lbl)
        self.watching = False

        # -- what the JACK did, which is the experiment ---------------
        self.ui.add(surfer.label("gate period", F(640), F(74), C_INK,
                                 ui.FONT_MID))
        self.per_lbl = surfer.label("", F(640), F(104), C_HEAD, ui.FONT_MID)
        self.ui.add(self.per_lbl)
        self.jit_lbl = surfer.label("", F(640), F(132), C_DIM, ui.FONT_MID)
        self.ui.add(self.jit_lbl)
        self.ui.add(surfer.label("asked, then measured on the pin -- "
                                 "in C, not here", F(640), F(158), C_DIM,
                                 ui.FONT_SMALL))

        # -- controls -------------------------------------------------
        y = F(220)
        b = surfer.button(F(16), y, F(150), F(44), "run / stop")
        b.callback = lambda _v: self._toggle()
        self.ui.add(b)
        b = surfer.button(F(180), y, F(110), F(44), "slower")
        b.callback = lambda _v: self._rate(-1)
        self.ui.add(b)
        b = surfer.button(F(300), y, F(110), F(44), "faster")
        b.callback = lambda _v: self._rate(1)
        self.ui.add(b)
        b = surfer.button(F(424), y, F(170), F(44), "watch gate in")
        b.callback = lambda _v: self._watch()
        self.ui.add(b)
        b = surfer.button(F(608), y, F(110), F(44), "CV range")
        b.callback = lambda _v: self._range()
        self.ui.add(b)

        self.ui.add(surfer.label("stopped, these are yours -- a held level "
                                 "is what a meter reads",
                                 F(16), F(290), C_DIM, ui.FONT_SMALL))
        y = F(316)
        b = surfer.button(F(16), y, F(150), F(44), "gate high")
        b.callback = lambda _v: self._hold(True)
        self.ui.add(b)
        b = surfer.button(F(180), y, F(150), F(44), "gate low")
        b.callback = lambda _v: self._hold(False)
        self.ui.add(b)
        b = surfer.button(F(344), y, F(110), F(44), "CV -1 V")
        b.callback = lambda _v: self._nudge(-1.0)
        self.ui.add(b)
        b = surfer.button(F(468), y, F(110), F(44), "CV +1 V")
        b.callback = lambda _v: self._nudge(1.0)
        self.ui.add(b)
        b = surfer.button(F(592), y, F(110), F(44), "CV 0 V")
        b.callback = lambda _v: self._set_cv(0.0)
        self.ui.add(b)

        self.note = surfer.label("", F(16), H - F(42), C_WARN, ui.FONT_MID)
        self.ui.add(self.note)

        # Neither jack is assumed: this app is what tells you one of
        # them is missing, so it says which rather than raising into
        # the host's crash handler on the first frame.
        self.cv_ok = True
        try:
            self._set_cv(0.0)
        except Exception as e:
            self.cv_ok = False
            self._say("no CV out: %s" % e)
        self.gate_ok = gate.supported()
        # Booking is what the run button needs. Both jacks share ONE
        # table, so half a scheduler is no use: a C-timed gate beside a
        # frame-timed CV would walk apart, which is worse than either.
        self.sched = (gate.scheduled() and self.cv_ok
                      and _tulip is not None and hasattr(_tulip, "cv_at"))
        if not self.gate_ok and not self.cv_ok:
            self._say("neither jack on this build: no CV, no GPIO")
        elif not self.gate_ok:
            self._say("no GPIO on this build, so no gate")
        elif not self.sched:
            self._say("this build cannot book the jacks -- manual only")
        elif self.cv_ok:
            self._say("stopped. run / stop starts the scale.")
        self._draw()

    # -- the jacks, by hand -------------------------------------------

    def _set_cv(self, volts):
        self.volts = volts
        if _tulip is not None:
            _tulip.cv_out(volts, self.channel)

    def _set_gate(self, on):
        self.gate_on = bool(on)
        if self.gate_ok:
            gate.out(self.gate_on)

    # -- the buttons --------------------------------------------------

    def _say(self, msg):
        self.note.set_text(msg)

    def _gap(self):
        """The gate's low time. Half a step at the fast end, where a
        fixed 80 ms is longer than the step itself."""
        return min(GAP_MS, RATES[self.rate] // 2)

    def _toggle(self):
        if self.running:
            self._stop("stopped. the buttons below are live now.")
            return
        if not self.sched:
            self._say("cannot book the jacks on this build -- manual only")
            return
        gate.clear()
        gate.out_reset()
        # Start one lookahead out, so step 0 is booked with the same
        # slack every other step gets rather than landing on whatever
        # block this frame happens to be inside.
        self.t0 = (gate.ticks_ms() + LOOKAHEAD_MS) & 0xFFFFFFFF
        self.booked = 0
        self.lost = 0
        self.running = True
        self._book_ahead()
        # THE MACHINE'S TIMER, not the screen's: `self.ui.after` freezes
        # with the app and this must not. See the module docstring.
        self.booker = task.every(BOOK_MS, self._book_ahead)
        self._say("running at %d ms a step, booked %d ms ahead"
                  % (RATES[self.rate], LOOKAHEAD_MS))

    def _stop(self, msg=None):
        """The future first, then the present -- `clear()` cancels the
        bookings and answers for nothing already at the jack, so the
        gate has to be dropped by hand after it. The other order leaves
        a booked rise to put it straight back up."""
        self.running = False
        task.cancel(self.booker)
        self.booker = None
        gate.clear()
        self._set_gate(False)
        if msg:
            self._say(msg)

    def _rate(self, d):
        r = max(0, min(len(RATES) - 1, self.rate + d))
        if r == self.rate:
            return
        self.rate = r
        if self.running:
            # A restart rather than a re-book: every step already in
            # the table names an absolute time on the OLD period, and
            # the measurement in C is of one period at a time.
            self._stop()
            self._toggle()
        else:
            self._say("%d ms a step when it runs" % RATES[self.rate])

    def _steps(self):
        return RANGES[self.range][1]

    def _range(self):
        self.range = (self.range + 1) % len(RANGES)
        if self.running:
            # a restart for _rate's reason: booked steps are the old range's
            self._stop()
            self._toggle()
        self.idx = 0
        self._say("CV out plays %s%s" % (RANGES[self.range][0],
            ", one volt a step" if self.range else ""))

    def _watch(self):
        """Arm gate in -- `gate.edges()` is what subscribes, and the
        module tracks whether it has, so this app does not keep a
        second opinion about a pin it does not own."""
        if not self.gate_ok:
            self._say("no GPIO on this build")
            return
        if gate.watching():
            self._say("already watching -- patch gate out to gate in")
            return
        gate.reset()
        gate.edges()               # the subscription
        self.watching = True
        self._say("watching gate in on GPIO %d" % gate.PIN_IN)

    def _hold(self, on):
        if self.running:
            self._say("stop it first -- the sequence owns the gate")
            return
        self._set_gate(on)
        self._say("gate held %s" % ("high" if on else "low"))

    def _nudge(self, dv):
        if self.running:
            self._say("stop it first -- the sequence owns CV out")
            return
        # The jack takes +/-10 V; the ADC only resolves to about +6.3,
        # which matters when this is looped back into CV in.
        self._set_cv(max(-10.0, min(10.0, self.volts + dv)))
        self._say("CV out %d held at %+.2f V" % (self.channel + 1, self.volts))

    # -- the sequence, as bookings ------------------------------------

    def _book(self, n):
        """Book step `n`: the gate down and the voltage at its top, the
        gate up a gap later.

        Both of the first two go in for the SAME millisecond and the
        order is the chips' -- see the module docstring. A gate told to
        fall when it is already low is not an edge and C does not count
        it, so step 0 costs nothing extra."""
        t = (self.t0 + n * RATES[self.rate]) & 0xFFFFFFFF
        volts = self._steps()[n % len(self._steps())]
        ok = gate.at(t, False)
        ok = _tulip.cv_at(t, volts, self.channel) and ok
        ok = gate.at((t + self._gap()) & 0xFFFFFFFF, True) and ok
        if not ok:
            self.lost += 1
            if self.lost == 1:
                self._say("a booking was refused -- the table is full")

    def _book_ahead(self):
        """Every step that starts inside the lookahead, and no more.

        A booking is ABSOLUTE, so this can run whenever the machine
        timer gets to it: early costs nothing and the only failure is
        being late, which LOOKAHEAD_MS is sized against. The while loop
        is bounded by the horizon rather than by a count, so a tick
        that was stalled for 200 ms catches the table up in one pass
        instead of dropping the steps it slept through."""
        if not self.running:
            # It is a MACHINE timer: it outlives this app's frame, its
            # activate and — if `closing` were ever to miss it — this
            # app. Saying so here is the belt to cancel()'s braces.
            return False
        horizon = gate.ticks_ms() + LOOKAHEAD_MS
        while _ahead(self.t0 + self.booked * RATES[self.rate], horizon) <= 0:
            self._book(self.booked)
            self.booked += 1

    # -- drawing ------------------------------------------------------

    def _put(self, node, key, text):
        """A label is write-only, so what it holds is kept beside it --
        and comparing first is what keeps a steady screen from damaging
        the same pixels sixty times a second."""
        if self.shown.get(key) != text:
            self.shown[key] = text
            node.set_text(text)

    def _playing(self):
        """Which step is SOUNDING, derived from the clock rather than
        from what has been booked -- the table is up to a lookahead
        ahead of the jacks, so `booked` is the wrong number to show."""
        d = _ahead(gate.ticks_ms(), self.t0)
        if d < 0:
            return 0
        return (d // RATES[self.rate]) % len(self._steps())

    def _draw(self):
        st = gate.out_state()
        if self.running:
            self.idx = self._playing()
            self.volts = self._steps()[self.idx]
            self.gate_on = st[0]
        self._put(self.cv_lbl, "cv", "%+.3f V" % self.volts)
        self._put(self.note_lbl, "note", "step %d/%d   %s"
                  % (self.idx + 1, len(self._steps()),
                     RANGES[self.range][0]))
        self._put(self.gate_lbl, "gate", "high" if self.gate_on else "low")
        if self.shown.get("led") != self.gate_on:
            self.shown["led"] = self.gate_on
            self.led.value = self.gate_on
        if self.watching:
            n, _last = gate.edges()
            self._put(self.in_lbl, "in", "%s, %d edges"
                      % ("high" if gate.read() else "low", n))

        self._put(self.per_lbl, "per", "%d ms asked" % RATES[self.rate])
        _lvl, rises, first, last, lo, hi = st
        if rises > 1:
            # The MEAN over the whole run, from the first rise and the
            # last: a running average hides a drift of one part in a
            # thousand and this is the number that has to prove there
            # is none. min..max beside it is the block's quantisation.
            mean = _ahead(last, first) / (rises - 1)
            self._put(self.jit_lbl, "jit", "%.2f measured, %d..%d"
                      % (mean, lo, hi))
        else:
            self._put(self.jit_lbl, "jit", "%d rises so far" % rises)

    # -- hooks --------------------------------------------------------

    def frame(self):
        # DRAWING ONLY. The booking is on a machine timer, because this
        # app's frame stops being called the moment you switch away and
        # the pattern must not stop with it -- which, before that split,
        # made opening cvscope to LOOK at the pattern the one action
        # guaranteed to end it.
        self._draw()
        return True

    # No activate/deactivate hooks, and their absence is the design: a
    # signal generator has nothing to take back on the way in and
    # nothing to hand over on the way out. What runs it is the machine's
    # timer and a table in C, neither of which cares what is on screen.

    def closing(self):
        # UNCONDITIONAL, because what has to be taken back is the
        # MACHINE timer and a table in C, and neither of them is going
        # to notice that the app which booked them has gone. Quit means
        # silence here exactly as it does for a music box.
        self._stop()
        try:
            self._set_cv(0.0)
        except Exception:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Cvgate().present()
if __name__ == "__main__":
    ui.run_standalone()
