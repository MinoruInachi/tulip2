"""The mac Devices menu's other half — python/audiodev.py.

WHAT THIS CAN AND CANNOT SEE. The menu is AppKit's: its rows are drawn
by macOS, and nothing in a headless run can pull one down. So the seam
is `c_macmenu.pick()`, which puts a choice in the very latch a real
click sets — everything from there down is exercised for real, and the
only thing taken on trust is that AppKit calls the action method it was
given.

What is worth testing here is not "does a device get selected". It is
the three things that fail QUIETLY:

  - a device remembered by NUMBER would come back tomorrow pointing at
    a different box, and look completely correct while doing it
  - a saved device that is not here today must not be FORGOTTEN, or an
    interface left at the office costs you the setting
  - picking an input is two changes (which device, and that input is on
    at all) and a rebuild per part is an audible gap for one click

It runs in its own drawer (TULIP_HOME) because it writes prefs, and the
real ones are somebody's actual settings — make test-gamma-export was
autosaving over a real song for a while before that was noticed.
"""

import sys

import surfer
# A WINDOW, because the menu is the point. install() has nothing to join
# until SDL has brought the video subsystem up, so a run without this
# tests the policy half and reports the menu half as "not a mac build" —
# which is exactly the shape of a test that passes on a broken feature.
surfer.init(320, 200)

import fs
fs.setup()

import prefs
import audiodev

fails = []


def check(what, got, want):
    if got != want:
        fails.append("%s: got %r, wanted %r" % (what, got, want))
        sys.stdout.write("FAIL %s: got %r, wanted %r\n" % (what, got, want))
    else:
        sys.stdout.write("ok   %s\n" % what)


def has_c_amy():
    try:
        import c_amy
        return hasattr(c_amy, "audio_devices")
    except ImportError:
        return False


# ---------------------------------------------------------------- names

# _index_of is the whole of "remembered by name". Driven directly rather
# than through a real device list, because the case that matters — two
# devices sharing a name, which this desk really has — is not something
# a test can arrange by plugging things in.
NAMES = ["LG UltraFine Display Audio", "LG UltraFine Display Audio",
         "uDAC-3 Async", "Model 16"]
check("a name resolves to its index", audiodev._index_of(NAMES, "Model 16"), 3)
check("a duplicate name takes the first",
      audiodev._index_of(NAMES, "LG UltraFine Display Audio"), 0)
check("a name that is not there resolves to nothing",
      audiodev._index_of(NAMES, "Scarlett 2i2"), None)
check("an empty list resolves to nothing",
      audiodev._index_of([], "Model 16"), None)


# ------------------------------------------------------------- resolving

prefs.set("audio_out", "")
check("the empty name is the first row", audiodev._resolve(audiodev.AUDIO_OUT, NAMES), -1)

prefs.set("audio_out", "uDAC-3 Async")
check("a saved name resolves against the list",
      audiodev._resolve(audiodev.AUDIO_OUT, NAMES), 2)

# THE ONE THAT MATTERS. An interface that is not on the desk today falls
# back for this session and the PREF IS UNTOUCHED, so plugging it back
# in and restarting puts the machine where it was.
prefs.set("audio_out", "Scarlett 2i2")
check("a missing device falls back to the default",
      audiodev._resolve(audiodev.AUDIO_OUT, NAMES), -1)
check("...and is still remembered", prefs.get("audio_out"), "Scarlett 2i2")

# And it comes back the moment the thing is plugged in again — the whole
# point of storing the name.
check("...and resolves again once it is back",
      audiodev._resolve(audiodev.AUDIO_OUT, NAMES + ["Scarlett 2i2"]), 4)

prefs.set("audio_out", "")


# ------------------------------------------------------- choosing, live

if not has_c_amy():
    sys.stdout.write("skip live half: no choosable audio device on this build\n")
else:
    import c_amy
    outs, ins, m_in, m_out = audiodev.lists()

    if not outs:
        sys.stdout.write("skip live half: no audio devices on this machine\n")
    else:
        # A CHOICE IS STORED AS A NAME. The index is what amy is handed
        # and is deliberately not what is written down.
        audiodev.choose(audiodev.AUDIO_OUT, len(outs) - 1)
        check("choosing writes the name", prefs.get("audio_out"), outs[-1])
        check("...and amy is holding its index",
              c_amy.audio_device()[0], len(outs) - 1)

        # ...and it survives the file, which is the actual promise.
        prefs.save()
        prefs._v["audio_out"] = "wiped"
        prefs.load()
        check("the name survives a save and reload",
              prefs.get("audio_out"), outs[-1])

        # The first row puts it back.
        audiodev.choose(audiodev.AUDIO_OUT, -1)
        check("the first row means the system default",
              prefs.get("audio_out"), "")
        check("...and amy is back on -1", c_amy.audio_device()[0], -1)

        # A DEVICE THAT WENT AWAY BETWEEN THE MENU BEING DRAWN AND THE
        # CLICK. Nothing here may raise: the list a menu was built from
        # is a snapshot, and unplugging something mid-gesture is not a
        # bug in anybody's code.
        audiodev.choose(audiodev.AUDIO_OUT, len(outs) + 40)
        check("an index past the end falls back rather than raising",
              prefs.get("audio_out"), "")

    if not ins:
        sys.stdout.write("skip input half: no capture devices on this machine\n")
    else:
        # OFF IS A STATE, NOT A DEVICE. Choosing one has to turn input on
        # as well as name it, and the first row has to turn it off again.
        audiodev.choose(audiodev.AUDIO_IN, 0)
        check("choosing an input names it", prefs.get("audio_in"), ins[0])
        check("...and switches input on", c_amy.audio_device()[2], True)
        check("...at that device", c_amy.audio_device()[1], 0)

        audiodev.choose(audiodev.AUDIO_IN, -1)
        check("the input menu's first row is OFF", prefs.get("audio_in"), None)
        check("...and input really is off", c_amy.audio_device()[2], False)

    # MIDI is empty on a machine with nothing plugged in, and on any
    # machine whose CoreMIDI client never came up. The rows still have to
    # behave: -1 is every port and is what amy defaults to.
    audiodev.choose(audiodev.MIDI_OUT, -1)
    check("MIDI out's first row is every port", prefs.get("midi_out"), "")
    check("...which amy reports as -1", c_amy.midi_port()[1], -1)
    if m_out:
        audiodev.choose(audiodev.MIDI_OUT, 0)
        check("choosing a MIDI port names it", prefs.get("midi_out"), m_out[0])
        check("...and amy is holding it", c_amy.midi_port()[1], 0)
        audiodev.choose(audiodev.MIDI_OUT, -1)
    else:
        sys.stdout.write("skip MIDI port half: no CoreMIDI ports here\n")


# ------------------------------------------------------------- the latch

# THE MENU'S OWN PATH, which is the half that would otherwise be taken on
# trust: a click sets a latch inside SDL's event pump, and poll() is what
# turns that into a change one frame later.
try:
    import c_macmenu
except ImportError:
    c_macmenu = None

if c_macmenu is None:
    sys.stdout.write("skip latch: not a mac build\n")
else:
    check("nothing pending reads as nothing", c_macmenu.taken(), None)
    c_macmenu.pick(audiodev.AUDIO_OUT, -1)
    check("a pick is pending", c_macmenu.taken(), (audiodev.AUDIO_OUT, -1))
    check("...and asking clears it", c_macmenu.taken(), None)

    if has_c_amy() and audiodev.lists()[0]:
        outs = audiodev.lists()[0]
        # The whole way through: a click, then the host's tick.
        c_macmenu.pick(audiodev.AUDIO_OUT, len(outs) - 1)
        audiodev.poll()
        check("poll() applies what was clicked", prefs.get("audio_out"), outs[-1])
        import c_amy
        check("...all the way to amy", c_amy.audio_device()[0], len(outs) - 1)

        # A poll with nothing latched must not undo it.
        audiodev.poll()
        check("an empty poll changes nothing", prefs.get("audio_out"), outs[-1])
        audiodev.choose(audiodev.AUDIO_OUT, -1)

    # ---------------------------------------------------------- the menu

    if not audiodev.install():
        sys.stdout.write("skip menu rows: no menu bar (no window)\n")
    else:
        def titles(kind):
            return [t for t, _c, _e in c_macmenu.rows(kind)]

        def checked(kind):
            return [t for t, c, _e in c_macmenu.rows(kind) if c]

        # WHAT WAS ACTUALLY DRAWN, read back off the real NSMenu — the
        # menu cannot be walked from Python, so a test that recomputed
        # the rows would only ever agree with itself.
        for kind in (audiodev.AUDIO_OUT, audiodev.AUDIO_IN,
                     audiodev.MIDI_IN, audiodev.MIDI_OUT):
            rows = titles(kind)
            check("menu %d opens on its first row" % kind,
                  rows[0] in ("System default", "Off", "All ports"), True)
            # EXACTLY ONE checkmark. Two would mean the menu is
            # remembering a selection as well as reading one, which is
            # the drift this design exists to prevent.
            check("menu %d has one checkmark" % kind, len(checked(kind)), 1)

        names = audiodev.lists()
        if names[audiodev.AUDIO_OUT]:
            devs = names[audiodev.AUDIO_OUT]
            check("every output device has a row",
                  [t for t in titles(audiodev.AUDIO_OUT) if t in devs], devs)

            # THE CHECKMARK FOLLOWS THE MACHINE. It is read from amy on
            # every open rather than remembered here, so choosing a
            # device is all it takes to move it.
            audiodev.choose(audiodev.AUDIO_OUT, len(devs) - 1)
            check("the checkmark moved to what was chosen",
                  checked(audiodev.AUDIO_OUT), [devs[-1]])
            audiodev.choose(audiodev.AUDIO_OUT, -1)
            check("...and back to the first row",
                  checked(audiodev.AUDIO_OUT), ["System default"])

        # An empty list SAYS SO rather than opening onto a single row,
        # which reads as broken. MIDI is empty until something is
        # plugged in, so this is the common case and not the edge.
        if not names[audiodev.MIDI_OUT]:
            check("an empty menu says it is empty",
                  "(none found)" in titles(audiodev.MIDI_OUT), True)


sys.stdout.write("\n")
if fails:
    sys.stdout.write("%d FAILED\n" % len(fails))
    for f in fails:
        sys.stdout.write("  %s\n" % f)
    raise SystemExit(1)
sys.stdout.write("devices: all good\n")
