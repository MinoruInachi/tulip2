"""gate -- the digital half of the CV jacks: one in, one out.

    import gate
    gate.out(True)                      # gate out high, now
    gate.pulse(10)                      # ...high for 10 ms, a trigger
    gate.at(gate.ticks_ms() + 500, True)  # ...high in half a second, EXACTLY
    gate.read()                         # is a gate present at the input?
    gate.edges()                        # (count, ticks_ms of the last one)

TWO PINS, AND THE HEADER PICKED THEM. The P4X's J1 exposes very little
that nothing else on this machine already holds: of everything free and
safe, only 2, 3 and 48 are on the header at all (the count, and what
holds the rest, is in docs/bench_wiring.md). 2 and 3 are the low-power
GPIOs, and 48 is the one plain digital pin with no second use, so the
pair spends the two that are interchangeable and holds 48 back for
whatever wants a pin next. Neither is a strapping pin, which 36 and 37
-- also on that header -- are: gate in idles HIGH through its 10k with
no cable plugged in, and that is exactly the state a strapping pin
reads as a boot-mode change.

THE DARLINGTON INVERTS, AND ONLY ON THE WAY IN. Both jacks go through
a ULN2003A: gate in is one channel (series diode, 10k pull-up to 3V3
on the output), so a gate PRESENT pulls the pin LOW and a rising gate
is a FALLING edge here. Gate out is a two-channel cascade, so it
inverts twice and comes out the way it went in. That is what the two
flags below say, and they are flags rather than arithmetic because the
circuit is the thing most likely to change on the bench.

NOTHING IS CONFIGURED UNTIL IT IS USED, which is not laziness: an
unconfigured pin is an input, the cascade reads that as off, and gate
out therefore idles LOW from power-on through to the first call. That
was a design goal of the circuit and it is free as long as no import
drives a pin.

**A GATE THAT HAS TO KEEP TIME IS BOOKED, NOT SET, and that is the
whole of `at()`.** `out()` lands whenever the caller ran, and on this
machine the caller is a frame: 16.6 ms on the P4X panel at rest, half
again that under load. A PERIOD CAN THEN ONLY BE A WHOLE NUMBER OF
FRAMES -- measured on the bench with apps/cvgate.py, 500 ms asked came
out at 513.5, because 500 ms is 30.1 frames and the step always landed
on the 31st (31 x 16.57 = 513.7). Not noise around the right answer:
the wrong answer, every time, and worse as the rate goes up.

`at(when_ms, on)` hands the edge to C instead. It goes in a table
drained once per rendered block by amy's block-done hook
(drivers/amy_p4.c), so it lands within 1.45 ms of the millisecond it
names -- and because it names an ABSOLUTE millisecond, a late frame
costs the lookahead and never the cadence. synth.Ticks' own discipline
one layer down: BOOK AHEAD, where being early is free, rather than
setting on time, which nothing in Python can promise.

The pins stay this module's. C is told the number and the polarity
once, through `c_amy.gate_pin()`, so the facts above are written down
in exactly one place and the GPIO is still configured here -- lazily,
and low, which is what keeps the boot-low bargain intact.

GATE IN IS AN ISR IN C NOW, AND A CV INPUT AMY CAN TRIGGER ON. The
soft interrupt this module used to arm scheduled its handler between
bytecodes, so its timestamp was early-ish and a trigger train would
have flooded the scheduler; what decided it was a latency bench that
wanted the physical edge beside a USB MIDI note-on, on one clock.
`_in_pin()` still configures the pin here and then hands C the number
and the polarity (`c_amy.gate_in_pin`), the way `_route()` does for
the output, and C stamps every edge from a GPIO ISR: `in_state()` is
the reading, `edges()` the same count it always was. The soft IRQ is
the fallback on a c_amy that predates it -- never both, since a second
handler on one pin replaces the first.

And the same pin is `CV_IN`, the THIRD CV INPUT amy's own trigger
reads (0 and 1 are the ADC's jacks, 2 is this GPIO as 0 or 5 V), so a
synth plays from the gate with no Python in the path at all:

    voice = snd.Synth(polyphony=1, patch=0)
    voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=0)    # 1V/oct on CV in 1

That is amy's cv_trigger, polled once per rendered block; synth.py
spells the wire. `in_state()` is what a bench reads the edge off.
"""

import time

try:
    from machine import Pin
except ImportError:            # desktop and web have no GPIO
    Pin = None

try:
    import c_amy
except ImportError:            # ...and no amy binding either
    c_amy = None

# J1 on the P4X. See the module docstring for why these two and not
# the other free ones, and docs/bench_wiring.md for the jacks. A board
# with jacks of its own says where they are (drivers/board.h, through
# c_amy.pins()) -- the Elecrow's are 47 and 48.
PIN_OUT = 2
PIN_IN = 3
try:
    _p = c_amy.pins()
    PIN_OUT, PIN_IN = _p["gate_out"], _p["gate_in"]
except (AttributeError, KeyError):   # an older c_amy, or no c_amy at all
    pass
# A machine with no gate jacks at all (the Tab5) says -1, and is then a
# machine with no gate: Pin(-1) would be a ValueError at the first call.
if PIN_OUT < 0 or PIN_IN < 0:
    Pin = None

# The ULN2003A, as wired: one channel in (inverting), two out (not).
IN_INVERTS = True
OUT_INVERTS = False

CH = 0                         # gate out's channel in C's table
CV_IN = 2                      # ...and gate IN's channel among amy's CV inputs

_pin_out = None
_pin_in = None
_routed = False                # has C been told where the pin is?
_in_routed = False             # ...and the INPUT, with C's ISR on it?
_watching = False              # ...and is the input's IRQ armed?
_level = False                 # the fallback's idea of the level
_edges = [0, 0]                # in: count, ticks_ms of the most recent one


def supported():
    """Is there a gate on this build at all? False on desktop and web,
    and on a board with no jacks."""
    return Pin is not None


def scheduled():
    """Can an edge be BOOKED for a moment rather than set now?

    False on a build with no GPIO, and on one whose c_amy predates the
    table -- in which case everything still works, on the frame."""
    return Pin is not None and c_amy is not None and hasattr(c_amy, "gate_at")


def ticks_ms():
    """The clock bookings are made against: AMY's millisecond count,
    the one `synth.ticks_ms()` hands out. It advances as audio is
    rendered, which is exactly why it is the right clock here -- the
    table that consumes it is drained by the render."""
    return c_amy.ticks_ms()


def _need():
    if Pin is None:
        raise RuntimeError("no gate jacks on this build")


def _out_pin():
    global _pin_out
    if _pin_out is None:
        _need()
        # Made LOW in the same breath as it becomes an output, so the
        # first call cannot flash the gate on its way to off.
        _pin_out = Pin(PIN_OUT, Pin.OUT, value=1 if OUT_INVERTS else 0)
    return _pin_out


def _route():
    """Configure the pin and, once, hand C its number.

    In that order and never the other way round: C writes a level with
    gpio_set_level and would be writing at an input pin otherwise --
    a silent no-op, which is the worst thing a gate can be."""
    global _routed
    _out_pin()
    if not _routed and scheduled():
        c_amy.gate_pin(CH, PIN_OUT, OUT_INVERTS)
        _routed = True
    return _routed


def _edge(_p):
    """The pin's own handler. TWO STATEMENTS, for the reason above."""
    _edges[0] += 1
    _edges[1] = time.ticks_ms()


def _in_pin():
    """The input pin, configured -- and, where C can, HANDED TO C.

    READING A LINE IS NOT WATCHING IT, and that split is still why the
    soft-IRQ fallback lives in `_watch_in` and not here: a pin with no
    cable on it drifting past the threshold would schedule a Python
    handler per wobble, which is a way to make the machine crawl while
    looking like the app is broken. C's ISR is armed from here anyway,
    and that is not the same bargain: it is a level read and a stamp
    with no scheduler behind it, the pin idles HIGH through its 10k
    rather than floating, and the coef hook amy's cv_trigger reads
    needs the pin number before anything has asked for edges."""
    global _pin_in, _in_routed
    if _pin_in is None:
        _need()
        _pin_in = Pin(PIN_IN, Pin.IN)
        # Then C: the pin is an input before the ISR can read it, the
        # same order _route() keeps for the output. From here the edge
        # count and the CV channel are C's, and a Python IRQ is never
        # armed on the pin.
        if c_amy is not None and hasattr(c_amy, "gate_in_pin"):
            c_amy.gate_in_pin(PIN_IN, IN_INVERTS)
            _in_routed = True
    return _pin_in


def _watch_in():
    """...and the same pin with the edge handler armed, once."""
    global _watching
    p = _in_pin()
    if _in_routed:
        _watching = True           # C's ISR is the subscription
    elif not _watching:
        # A gate ARRIVING is a falling edge where the Darlington
        # inverts, so which edge to watch follows the flag rather than
        # being written down twice.
        p.irq(handler=_edge,
              trigger=Pin.IRQ_FALLING if IN_INVERTS else Pin.IRQ_RISING)
        _watching = True
    return p


def watching():
    """Is the edge handler armed? One way -- unarming would mean
    dropping the IRQ, and there is nothing to gain from a switch that
    can leave a half-configured pin behind."""
    return _watching


def out(on=None):
    """Set gate out now, or read back what the jack is showing.

    NOW, not soon: this is the call with no moment to name -- a level
    held by hand at a meter, and the drop an app owes on its way off
    screen, which must not depend on amy still rendering. Anything
    that has to keep time wants `at()`.

    The READ is the level, never the pin: the pin carries the
    circuit's polarity and the answer should not."""
    global _level
    if on is None:
        return out_state()[0] if _routed else _level
    _level = bool(on)
    if _route():
        c_amy.gate_now(CH, _level)     # C owns the pin, so C owns the level
    else:
        lvl = 1 if _level else 0
        if OUT_INVERTS:
            lvl = 1 - lvl
        _out_pin().value(lvl)
    return None


def at(when_ms, on):
    """Book a gate edge for an AMY millisecond -- `ticks_ms()`'s clock.

    Returns False if the table is full, which is a booking LOST and not
    one delayed; `c_amy.cv_stats()['booked_dropped']` counts them, so a
    pattern that quietly shed an edge says so. Book ahead: an event in
    the past fires on the next block, which is correct and is not what
    the lookahead is for."""
    if not _route():
        raise RuntimeError("no scheduled gate on this build")
    return c_amy.gate_at(CH, when_ms & 0xFFFFFFFF, bool(on))


def clear():
    """Drop every booking, on BOTH jacks -- the table is shared.

    What the jacks are showing now stays there: this cancels the
    future and does not answer for the present, which is why a caller
    stopping a sequence follows it with `out(False)`."""
    if scheduled():
        c_amy.cv_gate_clear()


def out_state():
    """(level, rises, first_ms, last_ms, per_min, per_max) -- what the
    JACK did, in AMY milliseconds, straight off the writes C made.

    Measuring here rather than in the caller is the point: an app
    polling its own gate at frame rate can only ever re-quantise the
    period to the frame it was trying to escape. The mean is
    `(last - first) / (rises - 1)`, left to the caller because a float
    is the only honest shape for it."""
    if not scheduled():
        return (_level, 0, 0, 0, 0, 0)
    return c_amy.gate_state(CH)


def out_reset():
    """Forget what gate out measured. The pin does not move."""
    if scheduled():
        c_amy.gate_reset(CH)


def pulse(ms=10):
    """Gate out high for `ms`, then low -- a trigger.

    BOOKED where the build can: both edges go in the block-drained
    table, so the WIDTH is the width asked for rather than however
    many frames happened to pass. The fallback is task.py's machine
    timer -- the machine's, not the app's, so a trigger survives the
    app that asked going off screen (a gate half-open because somebody
    switched windows is a stuck note on whatever is patched to it)."""
    if scheduled():
        t = ticks_ms()
        at(t, True)
        at(t + max(1, int(ms)), False)
        return None
    import task
    out(True)
    return task.after(ms, out, False)


def read():
    """Is a gate present at the input, right now?

    Configures the pin and stops there -- see `_in_pin`. `edges()` is
    the call that subscribes, because counting edges is what a
    subscription is for."""
    v = bool(_in_pin().value())
    return (not v) if IN_INVERTS else v


def edges():
    """(count, ticks_ms of the most recent one) since boot.

    A clock input is a count that moves; the timestamp is what turns
    two of them into a tempo. Both are read straight out of the
    handler's slot, so neither costs an I/O."""
    _watch_in()                # subscribing is what edges() is FOR
    if _in_routed:
        st = c_amy.gate_in_state()
        # rises, and the last one in time.ticks_ms's own units: on the
        # esp32 that clock IS esp_timer / 1000, which is what C stamped
        return (st[2], st[4] // 1000)
    return (_edges[0], _edges[1])


def in_state():
    """(level, edges, rises, last_edge_us, last_rise_us) -- what gate in
    did, stamped from C's ISR in esp_timer microseconds: the clock
    `c_amy.midi_noteon()` and `c_amy.note_out_state()` stamp with, so
    a bench subtracts them directly. Subscribes, like edges(). On a
    build with no C ISR the count and the rise are the soft handler's
    and the level is read off the pin."""
    _watch_in()
    if _in_routed:
        return c_amy.gate_in_state()
    return (read(), _edges[0], _edges[0], _edges[1] * 1000, _edges[1] * 1000)


def reset():
    """Forget the INPUT's edge count. Nothing about the pins changes."""
    _edges[0] = 0
    _edges[1] = 0
    if _in_routed:
        c_amy.gate_in_reset()
