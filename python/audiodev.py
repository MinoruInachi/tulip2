"""Which audio device and which MIDI port — the policy half of the mac
Devices menu (drivers/mac_menu.m draws it, and decides nothing).

    audiodev.install()      # build the menu, once, after surfer.init()
    audiodev.apply_saved()  # at boot: what was chosen last time
    audiodev.poll()         # in the host tick: what was just clicked
    audiodev.state()        # what all of that came to

A DEVICE IS REMEMBERED BY NAME, NEVER BY NUMBER, and that is the whole
reason this file exists rather than four lines in tulip.py. What amy
takes is an INDEX into an enumeration, and that enumeration is a fact
about what is plugged in at the moment it is asked: unplug one interface
and every device after it moves up a number. A saved 3 is not a
promise about anything — it is "whatever is third today" — so a machine
that came back tomorrow with its synth on the wrong output would be
behaving exactly as written. The name is what somebody chose.

WHAT IS MISSING IS NOT FORGOTTEN. A saved name that nothing answers to
falls back to the system default for this session and STAYS IN THE
PREFS, so plugging the interface back in and restarting puts the machine
where it was. Clearing it would mean an interface left at the office
costs you the setting.

THE FOUR KEYS, and the sentinels are not all the same because the
questions are not:

    audio_out   ""    the system default        else a device name
    audio_in    None  OFF -- nothing is open    "" the default, else a name
    midi_in     ""    every port                else a port name
    midi_out    ""    every port                else a port name

Audio input is the odd one because OFF is a real state and not a device:
opening a capture device is what raises the microphone permission dialog
(and on a bundled .app, what needs NSMicrophoneUsageDescription in the
Info.plist), so a machine nobody has asked stays shut. None says so;
"" is "on, and I have no opinion about which".

EVERY TARGET BUT THE MAC DESKTOP NO-OPS, and does it by asking rather
than by branching on a platform name: `c_macmenu` exists only where the
menu does, and `c_amy.audio_devices` only where the audio device is
something that can be chosen. The device's codec is soldered on and a
browser's output belongs to the page.
"""

import prefs

# Mirrors drivers/mac_menu.h. Four small integers against a whole
# enumeration binding, for a fact that never changes.
AUDIO_OUT = 0
AUDIO_IN = 1
MIDI_IN = 2
MIDI_OUT = 3
SETTINGS = 4       # the app menu's Settings…, not a list (mac_menu.h)

_KEY = {AUDIO_OUT: "audio_out", AUDIO_IN: "audio_in",
        MIDI_IN: "midi_in", MIDI_OUT: "midi_out"}

_WHAT = {AUDIO_OUT: "audio out", AUDIO_IN: "audio in",
         MIDI_IN: "MIDI in", MIDI_OUT: "MIDI out"}

# What the first row of each menu means, said in words, for the line the
# console prints when something is chosen.
_ANY = {AUDIO_OUT: "the system default", AUDIO_IN: "off",
        MIDI_IN: "every port", MIDI_OUT: "every port"}


def _amy():
    """c_amy, or None where there is no choosable device.

    hasattr rather than a platform test: the P4 build has a c_amy too
    and its codec is soldered on, so what separates them is whether the
    binding is there — which is the same question, asked of the thing
    that actually answers it."""
    try:
        import c_amy
    except ImportError:
        return None
    return c_amy if hasattr(c_amy, "audio_devices") else None


# LATCHED, and the latch is the entire point: a SUCCESSFUL import is
# remembered in sys.modules and costs a dict hit ever after, but a
# FAILED one is remembered NOWHERE — it re-walks sys.path on every
# call, which on a board is a filesystem probe per entry, and then
# raises. `poll()` is called from the host tick, so on every target
# WITHOUT this module (the device, web, linux) that was a failed import
# sixty times a second.
#
# What that cost, measured on the P4: the machine crawled, the REPL
# dropped characters as you typed, and app timers fired in bursts
# because each frame advanced them by a huge dt. It was INVISIBLE on
# the mac, where the import succeeds on the first frame and is a dict
# hit for the rest of the session — the "worked on the laptop" split
# this repo keeps paying for. appicon's rule, arrived at the hard way:
# cache the MISS too.
_MENU = []          # [] = not asked yet; [None] = not here; [module] = here


def _menu():
    if not _MENU:
        try:
            import c_macmenu
            _MENU.append(c_macmenu)
        except ImportError:
            _MENU.append(None)
    return _MENU[0]


def lists():
    """([audio out], [audio in], [midi in], [midi out]) — the names, in
    the order amy indexes them. Empty everywhere there is no choice."""
    c = _amy()
    if c is None:
        return ([], [], [], [])
    out, cap = c.audio_devices()
    m_in, m_out = c.midi_ports()
    return (out, cap, m_in, m_out)


def _index_of(names, want):
    """Where `want` is in `names`, or None.

    FIRST MATCH WINS and duplicates are real: this desk has two audio
    endpoints both called 'LG UltraFine Display Audio'. There is nothing
    in the name to tell them apart, so the answer is the first — stable
    across runs, which is the property that matters, rather than right,
    which is not available."""
    for i, n in enumerate(names):
        if n == want:
            return i
    return None


def _resolve(kind, names, complain=False):
    """The index to hand amy for what the prefs remember. -1 is the
    first row of that menu (the default, or every port, or off)."""
    want = prefs.get(_KEY[kind])
    if want is None or want == "":
        return -1
    i = _index_of(names, want)
    if i is None:
        if complain:
            # Once, at boot, and only when something was actually
            # chosen: a machine that says nothing about a missing
            # interface leaves you wondering why the synth is coming out
            # of the laptop speakers.
            print("%s: no '%s' here, using %s" % (_WHAT[kind], want, _ANY[kind]))
        return -1
    return i


def _push(c):
    """Hand the resolved state to amy — audio in ONE device rebuild.

    Picking an input device is a capture id AND switching input on, and
    a rebuild per part would be two audible gaps for one menu click."""
    out, cap, m_in, m_out = lists()
    on = prefs.get("audio_in") is not None
    c.audio_device(_resolve(AUDIO_OUT, out), _resolve(AUDIO_IN, cap), on)
    c.midi_port(_resolve(MIDI_IN, m_in), _resolve(MIDI_OUT, m_out))


def apply_saved():
    """At boot, after c_amy.start(). Complains once about anything it
    cannot find and leaves the pref alone."""
    c = _amy()
    if c is None:
        return
    out, cap, m_in, m_out = lists()
    on = prefs.get("audio_in") is not None
    c.audio_device(_resolve(AUDIO_OUT, out, True),
                   _resolve(AUDIO_IN, cap, on),
                   on)
    c.midi_port(_resolve(MIDI_IN, m_in, True), _resolve(MIDI_OUT, m_out, True))


def choose(kind, index):
    """Act on one row of one menu: remember it by name, apply it, say so.

    `index` is -1 for the first row. An index past the end of the list
    is treated as that first row rather than raised on — the menu was
    drawn from a list that may have changed under it between the pull
    down and the click, and a device going away mid-gesture is not a
    bug in anybody's code."""
    c = _amy()
    if c is None:
        return
    names = lists()[kind]
    if index is None or index < 0 or index >= len(names):
        # OFF for audio in, since that menu's first row is not a device
        prefs.set(_KEY[kind], None if kind == AUDIO_IN else "")
        said = _ANY[kind]
    else:
        prefs.set(_KEY[kind], names[index])
        said = names[index]
    _push(c)
    prefs.save()
    # There is no Save button on a menu, so the choice has to land now
    # AND be seen to. The console is where a machine says what it did.
    print("%s: %s" % (_WHAT[kind], said))


def install():
    """Build the menu. After surfer.init() — there is no mac menu bar
    to insert into until SDL has brought the video subsystem up."""
    m = _menu()
    return bool(m and m.install())


def poll():
    """One line of the host tick. A menu click set a latch from inside
    SDL's event pump — inside surfer.tick(), inside this very frame —
    and this is where it is safe to act on: the launcher's ask-then-act
    rule, reached from the host's chrome rather than from a finger."""
    m = _menu()
    if m is None:
        return
    got = m.taken()
    if got is None:
        return
    if got[0] == SETTINGS:
        # the app menu's Settings… (Cmd-,), not a device list
        import ui
        ui.open_settings()
        return
    choose(got[0], got[1])


def state():
    """What the four came to: {'audio out': (name, index), ...}.

    Reported rather than re-derived, for taskbar.layout()'s reason — the
    menu is AppKit's and cannot be read back, so this is the only way a
    test or a prompt can ask what the machine actually settled on."""
    names = lists()
    out = {}
    for kind in (AUDIO_OUT, AUDIO_IN, MIDI_IN, MIDI_OUT):
        want = prefs.get(_KEY[kind])
        out[_WHAT[kind]] = (want, _resolve(kind, names[kind]))
    return out
