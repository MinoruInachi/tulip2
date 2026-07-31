"""midi — MIDI in, delivered as a callback; MIDI out, as two calls.

    import midi
    midi.add(lambda m: print(m.kind, m.chan, m.a, m.b))
    midi.send(midi.cc_bytes(74, 100, chan=1))     # out of the machine
    midi.inject(midi.cc_bytes(74, 100, chan=1))   # ...as if it came IN

A message arrives on somebody else's thread — a FreeRTOS task on the P4,
a CoreMIDI callback on macOS — and MicroPython is not reentrant, so the
driver cannot call Python from there. It writes bytes into a ring
(drivers/midi_q.h) and returns; this module drains that ring once a
frame from tulip.py's tick and calls the subscribers, on the VM's own
thread, where running Python is legal. So the API is a callback and the
mechanism underneath is a poll, and that is not an accident.

A LIST of subscribers, not one slot, because tulip5 runs several apps at
once and a MIDI controller belongs to all of them: amyboard wants CC to
move its knobs while voices wants notes to play. An app adds on activate
and removes on quit — or just leaves itself registered, which is fine as
long as it does not hold a dead screen.

**AMY sees this MIDI too, and first.** amy's own handler runs on the
message before the hook does — MIDI channel n plays AMY synth n, which
is why a keyboard makes sound with no app running at all. This is a TAP,
not an interception: nothing here can stop a note. An app that wants to
own an input has to be the thing that made the sound in the first place.
"""

# TWO BACKENDS, because on web they are genuinely two different things.
#
# midi.py needs a thing with PORTS (take a message, put one on the wire)
# and a thing that MAKES SOUND (hear a message as if it had arrived). On
# the P4 and the desktop those are the same object: c_amy owns the UART
# or CoreMIDI, and amy's own receive path feeds the ring, so one module
# answers both. In a browser they split — the ports are the Web MIDI API
# (c_midi, drivers/midi_web.c) and the synth is miniaudio (c_amy,
# drivers/amy_web.c) — and nothing connects them but this file.
#
# Getting that wrong is not subtle: with a single backend picked by
# import order, web found c_amy first, called c_amy.midi_in(), and every
# frame died with AttributeError inside the host's tick.
try:
    import c_amy as _amy              # the synth, where there is one
except ImportError:
    _amy = None
try:
    import c_midi as _port            # the browser's ports
    _port.start()                     # ask for access now; ports arrive later
except ImportError:
    _port = _amy                      # everywhere else, one module is both

# ON WEB, NOTHING HAS PLAYED THE MESSAGE YET. On the P4 and the desktop the bytes reach
# us THROUGH AMY — its own receive path handles the note and then fills
# the ring we read — so by the time Python sees a message it has already
# sounded. In a browser the ports are the Web MIDI API and the synth is
# miniaudio: two separate objects that meet nowhere but here, so a
# note-on drained from the queue has been seen by nobody.
#
# The symptom is a strange one and it was reported exactly this way: the
# MIDI monitor lists every note you play, and voices and amyboard sit
# there silent while their own on-screen keyboards work fine. Every layer
# is working; the wire between two of them was never run.
_SPLIT = _amy is not None and _port is not None and _amy is not _port


# status nibbles, as they come off the wire
NOTE_OFF = 0x80
NOTE_ON = 0x90
POLY_TOUCH = 0xA0
CC = 0xB0
PROGRAM = 0xC0
TOUCH = 0xD0
BEND = 0xE0
SYSTEM = 0xF0


class Message:
    """One channel message. `kind` is the status nibble (midi.CC), `chan`
    is 1-BASED like every MIDI display and like AMY's synth numbers —
    channel 1 is synth 1, which is the whole convention amyboard and
    voices are built on. `a` and `b` are the two data bytes; `b` is None
    for the two-byte messages (program change, channel pressure)."""

    def __init__(self, data):
        self.data = data
        st = data[0]
        self.kind = st & 0xF0
        self.chan = (st & 0x0F) + 1
        self.a = data[1] if len(data) > 1 else 0
        self.b = data[2] if len(data) > 2 else None

    # the two that everything asks about, spelled so a caller does not
    # have to remember which byte is which
    @property
    def cc(self):
        """(controller, value) for a CC, else None."""
        return (self.a, self.b) if self.kind == CC else None

    @property
    def note(self):
        """(note, velocity) for a note on/off, else None. A note-on with
        velocity 0 IS a note-off and is reported as one — half of all
        keyboards send it that way and a caller that forgets gets stuck
        notes."""
        if self.kind == NOTE_ON:
            return (self.a, self.b) if self.b else (self.a, 0)
        if self.kind == NOTE_OFF:
            return (self.a, 0)
        return None

    def __repr__(self):
        names = {NOTE_OFF: "note_off", NOTE_ON: "note_on", CC: "cc",
                 PROGRAM: "program", BEND: "bend", TOUCH: "touch",
                 POLY_TOUCH: "poly_touch"}
        return "<midi %s ch%d %d %s>" % (
            names.get(self.kind, hex(self.kind)), self.chan, self.a,
            "" if self.b is None else self.b)


def cc_bytes(controller, value, chan=1):
    """The three bytes of a control change. `chan` is 1-BASED, like
    Message.chan and like everything else here, so the round trip through
    send()/inject() and back out of poll() reports the number you passed."""
    return bytes((CC | ((chan - 1) & 0x0F), controller & 0x7F, value & 0x7F))


def send(data):
    """Put a message on the WIRE — the UART on the P4, CoreMIDI on the
    mac, WebMIDI in a browser, whichever this build has. A no-op on a
    build with no AMY, since AMY owns the port.

    The counterpart of inject() below, and they are separate on purpose:
    one leaves the machine and the other never does. A control surface
    wants both and wants to choose."""
    if _port is None or not hasattr(_port, "midi_out"):
        return False
    _port.midi_out(bytes(data))
    return True


def inject(data):
    """Feed a message in AS IF IT HAD ARRIVED — the same entry point the
    UART and CoreMIDI paths use, so everything downstream sees it: AMY's
    own note handling first, then poll() and every subscriber.

    That is what makes an on-screen control surface play the machine, and
    it is also how anything here is testable with no controller plugged
    in. Nothing distinguishes an injected message from a real one, which
    is the point and also the hazard: a subscriber that sends what it
    receives will do so forever."""
    # ONE path each, and on web that path is the QUEUE. On device and
    # desktop a single call does everything, because amy's receive path
    # also fills the ring the subscribers read. In a browser the synth
    # and the queue are separate objects — so this pushes into the queue
    # only, and poll() hands it to AMY on the way past (see _take).
    # Feeding both here instead would play every injected note TWICE,
    # once now and once when it is drained.
    if _SPLIT and hasattr(_port, "midi_bytes"):
        _port.midi_bytes(bytes(data))
        return True
    if _amy is not None and hasattr(_amy, "midi_bytes"):
        _amy.midi_bytes(bytes(data))
        return True
    return False


_subs = []


def take_hook():
    """Claim amy's external-MIDI hook. Idempotent, and safe to call often.

    amy has ONE hook slot and several things want it: its own default-synth
    setup installs a Juno CC handler, and `amy_default_config()` sets the
    slot to NULL — so anything that re-applies a default config drops
    whoever was holding it. Taking it at boot is therefore not enough. On
    the P4 it was measured NULL by the time the prompt appeared, with
    tulip.py's `synth.reset()` between amy's start and the first look.

    So this is called on first subscribe rather than once at startup, and
    the C side CHAINS: whatever it finds is called through, so amy's own
    handler keeps working and we are a tap on top of it."""
    # Only AMY has a hook to take; the browser backend has no such
    # thing to lose, so this is a no-op there rather than a branch.
    if _amy is not None and hasattr(_amy, "midi_hook"):
        _amy.midi_hook()


def add(fn):
    """Call fn(Message) for every message from now on. Returns fn, so it
    works as a decorator."""
    if not _subs:
        take_hook()          # nobody was listening; make sure we can hear
    if fn not in _subs:
        _subs.append(fn)
    return fn


def remove(fn):
    """Stop calling fn. Safe if it was never added."""
    try:
        _subs.remove(fn)
    except ValueError:
        pass


def subscribers():
    return list(_subs)


def _take():
    """One message off the driver, or None — and on web, the thing that
    hands it to AMY (see _SPLIT at the top). That is what makes a
    plugged-in keyboard play the machine with no app running, the way it
    does on every other target."""
    if _port is None or not hasattr(_port, "midi_in"):
        return None
    data = _port.midi_in()
    if not data:
        return None
    if _SPLIT:
        _amy.midi_bytes(bytes(data))
    return data


def poll():
    """Drain the driver's ring and dispatch. tulip.py calls this once a
    frame; nothing else needs to.

    A subscriber that RAISES is dropped, and that is deliberate: this
    runs inside the host's tick, and a callback throwing sixty times a
    second would bury the console and take the frame with it. The
    traceback still prints, once, so the bug is visible."""
    if _port is None or not _subs:
        # ...but still drain, or a ring nobody is reading fills up and
        # then drops the messages an app WOULD have wanted when it
        # registered a moment later. It is also what plays a keyboard on
        # web when no app has subscribed: _take() is the thing that feeds
        # AMY there, so a drain is not a discard.
        _drain()
        return
    while True:
        data = _take()
        if not data:
            return
        if len(data) < 2 and (data[0] & 0xF0) != SYSTEM:
            continue                  # a runt: nothing to report
        m = Message(data)
        for fn in list(_subs):
            try:
                fn(m)
            except Exception as e:
                remove(fn)
                print("midi: callback removed after %r" % (e,))
                import sys
                sys.print_exception(e)


def _drain():
    for _ in range(32):               # the ring's depth: never spin
        if not _take():
            return


def ports():
    """(inputs, outputs, error) where the backend can say — the browser
    can, and a UI wants to show "asking" (counts of -1) differently from
    "none found". Returns None where there is nothing to ask."""
    if _port is not None and hasattr(_port, "ports"):
        return _port.ports()
    return None
