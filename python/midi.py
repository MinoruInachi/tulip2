"""midi — MIDI in, delivered as a callback; MIDI out, as two calls.

    import midi
    midi.add(lambda m: print(m.kind, m.chan, m.a, m.b))
    midi.send(midi.cc_bytes(74, 100, chan=1))     # out of the machine
    midi.inject(midi.cc_bytes(74, 100, chan=1))   # ...as if it came IN

EVERY MESSAGE SAYS WHICH PORT IT CAME IN ON, and a send can name one:

    midi.TRS     the DIN/TRS jack (on a desktop or in a browser: the
                 MIDI port chosen in the Devices menu or on the page)
    midi.USB     USB: the computer on the Tulip's USB port, and a
                 controller plugged into the Tulip's own host port
    midi.LOCAL   made on this machine with midi.inject()
    midi.BLE     Bluetooth MIDI (settings, Devices)

    midi.add(fn, port=midi.USB)             # only what came in over USB
    midi.add(fn, port=(midi.TRS, midi.BLE)) # ...or several
    midi.add(lambda m: print(m.port, m))    # m.port, always there
    midi.add(fn, with_port=True)            # fn(m, port), tulipcc's shape
    midi.send(data, port=midi.TRS)          # out the jack and nowhere else
    midi.to_synth(midi.USB, False)          # USB reaches apps, not AMY

The names and numbers are tulipcc's and amy's (AMY_MIDI_PORT_*); BLE is
tulip2's own, one past amy's three.

A message arrives on somebody else's thread — a FreeRTOS task on the P4,
a CoreMIDI callback on macOS — and MicroPython is not reentrant, so the
driver cannot call Python from there. It writes bytes into a ring
(drivers/midi_q.h) and returns; this module drains that ring once a
frame from tulip.py's tick and calls the subscribers, on the VM's own
thread, where running Python is legal. So the API is a callback and the
mechanism underneath is a poll, and that is not an accident.

A LIST of subscribers, not one slot, because tulip2 runs several apps at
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


# the ports: amy's AMY_MIDI_PORT_UART / _USB / _LOCAL, tulipcc's names for
# them, and one of tulip2's own past the end
TRS = 0
USB = 1
LOCAL = 2
BLE = 3
PORT_NAMES = ("TRS", "USB", "local", "Bluetooth")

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

    def __init__(self, data, port=TRS):
        self.data = data
        self.port = port              # midi.TRS / USB / LOCAL / BLE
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


# Bluetooth MIDI is Python (btmidi.py), so it is not behind amy's output
# the way the jack and USB are: btmidi puts its sender here while a
# computer or phone is connected, and takes it away when it leaves.
_ble_send = None


def send(data, port=None):
    """Put a message on the WIRE. With no `port` it goes out every one
    this machine has: the jack, USB and Bluetooth on a board, the chosen
    MIDI port on a desktop or in a browser. With one, it goes out that
    port only — midi.TRS, midi.USB or midi.BLE — and the answer is False
    when this machine has no such port (USB on a desktop, Bluetooth with
    nothing connected). midi.LOCAL is inject().

    The counterpart of inject() below, and they are separate on purpose:
    one leaves the machine and the other never does. A control surface
    wants both and wants to choose."""
    data = bytes(data)
    if port == LOCAL:
        return inject(data)
    if port == BLE:
        return bool(_ble_send and _ble_send(data))
    if port is None and _ble_send:
        _ble_send(data)
    if _port is None or not hasattr(_port, "midi_out"):
        return False
    if port is None:
        _port.midi_out(data)
        return True
    if _SPLIT or _amy is None:        # a browser: one out, and it is TRS
        if port != TRS:
            return False
        _port.midi_out(data)
        return True
    if port == USB and not _HAS_USB:
        return False
    _amy.midi_out(data, port)
    return True


# Only a board has USB MIDI; a desktop's one port counts as TRS.
try:
    import c_usb as _c_usb
    _HAS_USB = True
except ImportError:
    _HAS_USB = False

# Which ports play AMY. amy keeps this for its own three; the browser
# (where this file is what hands a message to AMY) and Bluetooth (which
# arrives in Python) are kept here.
_synth_on = [True, True, True, True]


def to_synth(port, on=None):
    """Does MIDI in from `port` play AMY? to_synth(midi.USB, False) keeps
    a USB controller for your app alone: its messages still reach every
    subscriber and no longer play notes, change patches or move mapped
    controls. Returns the setting; all ports start on."""
    if on is not None:
        _synth_on[port] = bool(on)
        if port != BLE and not _SPLIT and _amy is not None \
                and hasattr(_amy, "midi_to_synth"):
            _amy.midi_to_synth(port, bool(on))
    return _synth_on[port]


_held = False        # an exclusive app is reading the queue


def hold(on):
    """MIDI in belongs to an exclusive app from here to hold(False): it
    reads the driver's queue itself (drivers/exec_jacks.h). What was
    waiting at either end is dropped, since it was played to somebody
    else. exclusive.py's, and nobody else's."""
    global _held
    take_hook()
    for _ in range(256):             # deeper than any backend's queue
        if _port is None or not hasattr(_port, "midi_in") \
                or not _port.midi_in():
            break
    del _local[:]
    _held = bool(on)


def port_mask():
    """The ports a message can go out of now, a bit each (1 << midi.USB)."""
    if _port is None:
        return 0
    return (1 << TRS) | ((1 << USB) if _HAS_USB else 0) \
        | ((1 << BLE) if _ble_send else 0)


_local = []          # web: what inject() queued, so _take can tag it


def inject(data, port=LOCAL):
    """Feed a message in AS IF IT HAD ARRIVED — the same entry point the
    UART and CoreMIDI paths use, so everything downstream sees it: AMY's
    own note handling first, then poll() and every subscriber.

    That is what makes an on-screen control surface play the machine, and
    it is also how anything here is testable with no controller plugged
    in. It is tagged midi.LOCAL, or whichever `port` you say it came
    from; otherwise nothing distinguishes it from a real one, which is
    the point and also the hazard: a subscriber that sends what it
    receives will do so forever."""
    # ONE path each, and on web that path is the QUEUE. On device and
    # desktop a single call does everything, because amy's receive path
    # also fills the ring the subscribers read. In a browser the synth
    # and the queue are separate objects — so this pushes into the queue
    # only, and poll() hands it to AMY on the way past (see _take).
    # Feeding both here instead would play every injected note TWICE,
    # once now and once when it is drained.
    data = bytes(data)
    if _SPLIT and hasattr(_port, "midi_bytes"):
        _local.append((data, port))
        _port.midi_bytes(data)
        return True
    if _amy is not None and hasattr(_amy, "midi_bytes"):
        if port >= BLE and _held and hasattr(_amy, "midi_queue"):
            _amy.midi_queue(data, port)      # an exclusive app's
            return True
        if port >= BLE and not _synth_on[port]:
            _dispatch(data, port)     # to the apps, round AMY
            return True
        try:
            _amy.midi_bytes(data, port)
        except TypeError:             # a c_amy from before ports
            _amy.midi_bytes(data)
        return True
    return False


_subs = []
_opts = {}           # fn -> (ports it wants or None, called with the port)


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


def add(fn, port=None, with_port=False):
    """Call fn(Message) for every message from now on. Returns fn, so it
    works as a decorator.

    `port` keeps it to one port (midi.USB) or several (a tuple); the
    message carries `m.port` either way. `with_port=True` calls
    fn(message, port) instead, which is tulipcc's shape."""
    if not _subs:
        take_hook()          # nobody was listening; make sure we can hear
    if fn not in _subs:
        _subs.append(fn)
    if port is not None and not isinstance(port, (tuple, list, set)):
        port = (port,)
    _opts[fn] = (port, with_port)
    return fn


def remove(fn):
    """Stop calling fn. Safe if it was never added."""
    try:
        _subs.remove(fn)
    except ValueError:
        pass
    _opts.pop(fn, None)


def subscribers():
    return list(_subs)


def _take():
    """(message, port) off the driver, or None — and on web, the thing that
    hands it to AMY (see _SPLIT at the top). That is what makes a
    plugged-in keyboard play the machine with no app running, the way it
    does on every other target."""
    if _port is None or not hasattr(_port, "midi_in"):
        return None
    if _SPLIT or _amy is None:
        data = _port.midi_in()
        if not data:
            return None
        data = bytes(data)
        port = TRS
        if _local and _local[0][0] == data:
            port = _local.pop(0)[1]
        if _SPLIT and _synth_on[port]:
            _amy.midi_bytes(data)
        return data, port
    try:
        got = _port.midi_in(True)
    except TypeError:                 # a c_amy from before ports
        got = _port.midi_in()
        got = (got, TRS) if got else None
    return got or None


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
        got = _take()
        if not got:
            return
        _dispatch(got[0], got[1])


def _dispatch(data, port):
    if not _subs:
        return
    if len(data) < 2 and (data[0] & 0xF0) != SYSTEM:
        return                        # a runt: nothing to report
    m = Message(data, port)
    for fn in list(_subs):
        want, with_port = _opts.get(fn, (None, False))
        if want is not None and port not in want:
            continue
        try:
            if with_port:
                fn(m, port)
            else:
                fn(m)
        except Exception as e:
            remove(fn)
            print("midi: callback removed after %r" % (e,))
            import sys
            sys.print_exception(e)


def _drain():
    for _ in range(128):              # the ring's depth: never spin
        if not _take():
            return


def ports():
    """(inputs, outputs, error) where the backend can say — the browser
    can, and a UI wants to show "asking" (counts of -1) differently from
    "none found". Returns None where there is nothing to ask."""
    if _port is not None and hasattr(_port, "ports"):
        return _port.ports()
    return None
