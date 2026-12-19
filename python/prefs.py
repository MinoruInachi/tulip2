"""prefs — what the user chose, and where it is kept.

One file in the user's own directory, `tulip_settings.py`, holding plain
assignments:

    FONT_SMALL = "helvR08"
    CONSOLE_BG = 0x1234
    VOLUME = 1.4

It is PYTHON on purpose. tulip already has an editor and a REPL, so a
settings file you can `edit("tulip_settings.py")` and read out loud beats
a format that needs a parser — and beats a binary blob you cannot fix
when a bad value stops the machine booting.

It is executed (not imported) so that fixing it and re-running `load()`
takes effect without the import cache in the way, and so a syntax error
there cannot take the boot down: a broken file is reported and skipped,
leaving the defaults.

    import prefs
    prefs.get("volume")
    prefs.set("volume", 1.5)      # in memory, applied live by the caller
    prefs.save()                  # ...and written for next boot

WHY A SEPARATE MODULE FROM `settings` (the app): the app is a UI and gets
imported when someone opens it. This is read at BOOT, before the console
exists, by tulip.py and ui.py — so it can import nothing of theirs.
"""
import sys

FILE = "tulip_settings.py"

# Keys are lower_snake here and UPPER in the file, which is the usual
# split between a program's variables and a user's config.
DEFAULTS = {
    "font_small": "ui12",
    "font_mid": "ui16",
    "font_big": "ui28",
    "font_mono": "mono16",       # the console and the editor
    "console_bg": None,          # None = tulip.py's own default
    "taskbar_bg": None,          # None = taskbar.py's own default (light grey)
    "volume": 1.0,               # amy.send(volume=...)
    # The startup sting (python/stings.py) and the startup screen that
    # draws the tulip in time with it (python/splash.py). Both on, and
    # settings' Startup category has the two switches.
    "boot_sound": True,
    "boot_screen": True,
    "wifi_ssid": "",
    "wifi_password": "",
    # A Bluetooth LE keyboard over the C6's radio (python/bt.py). OFF
    # by default: a radio nobody asked for is a scan nobody asked for.
    "bt_enabled": False,
    # Bluetooth MIDI (python/btmidi.py): the Tulip shows up as a BLE MIDI
    # device a Mac, iPhone or iPad can connect to. OFF by default.
    "bt_midi": False,
    # Minutes east of UTC, for a machine that keeps UTC and has no tz
    # database — see clock.py. Ignored where the host owns the zone
    # (desktop, web), which is why it can default to 0 without making
    # anybody's clock wrong.
    "tz_offset": 0,
    # The panel backlight, 0..1. Device only — a laptop's screen belongs
    # to the host OS and a browser has no such notion, so panel.py makes
    # it a no-op there rather than making settings.py branch. The DRIVER
    # floors it well above 0: a screen you cannot read is a screen you
    # cannot find this control on.
    "brightness": 1.0,
    # TULIP WORLD's credential and the name it belongs to. They are here
    # rather than in appdata because the PROMPT uses them as much as the
    # app does — the machine's credential, the way the wifi password is.
    #
    # AND THEY HAVE TO BE IN THIS DICT AT ALL: save() writes
    # `sorted(DEFAULTS)` and nothing else, so a key that only ever gets
    # `prefs.set()` lives for the session and is gone at the next boot.
    # worldnet did exactly that and signing in looked like it worked.
    "world_token": "",
    "world_name": "",
    # WHICH AUDIO DEVICE and WHICH MIDI PORT, on the mac desktop — the
    # Devices menu in the menu bar (python/audiodev.py, which is where
    # the sentinels below are explained). By NAME, never by the index
    # amy actually takes: an index is a fact about what was plugged in
    # when it was asked, so a saved 3 means "whatever is third today"
    # and a machine would come back with its synth on the wrong output.
    # "" is the first row of each menu — the system default, or every
    # port — and audio_in is None because OFF is a real state there and
    # not a device.
    "audio_out": "",
    "audio_in": None,
    "midi_in": "",
    "midi_out": "",
    # WHERE EVERY SHIPPED APP FILES in the launcher — None means the
    # built-in table (ui.LAUNCHER_GROUPS), a dict {folder: [names]}
    # (folder "Root" = the root panel) is the user's own arrangement,
    # written by settings' Taskbar tab. A Python literal like the rest
    # of this file: `edit("tulip_settings.py")` shows you the map.
    "launcher_groups": None,
    # WHAT THE USB GADGET PORT OFFERS A COMPUTER -- settings' Devices tab.
    # Read by tulip.py at boot and handed to c_usb.start(), which builds
    # the port's descriptor from them; the build (USB=) is the ceiling.
    # audio_out is the Tulip's sound INTO the computer (its "microphone"),
    # audio_in the computer's sound into the Tulip's mix. The camera is
    # (the camera is not a pref: an app asks for it with tulip.usb_display,
    # for a window of its own screen, and it goes when the app does)
    "usb_cdc": True,
    "usb_midi": True,
    "usb_audio_out": True,
    "usb_audio_in": True,
    "usb_msc": True,      # the SD card offered on the port (shared with `share`)
}

_v = dict(DEFAULTS)
_loaded = [False]


def get(key, fallback=None):
    return _v.get(key, DEFAULTS.get(key, fallback))


def set(key, value):
    """In memory only. The caller applies it live; save() makes it last."""
    _v[key] = value


def all():
    return dict(_v)


def path():
    """Where the file lives — ABSOLUTE, anchored at `fs.root()`.

    It used to return the bare name, on the reasoning that `fs.setup()`
    has chdir'd into the user directory by the time anything calls this.
    That is true at BOOT and stops being true the moment anything moves
    the working directory, which is an ordinary thing to do — `cd("x")`
    at the prompt is one line of pysh.

    What that cost, reported from a real machine: sign in to TULIP
    WORLD, press save, and the token is written to
    `<root>/data/tulip_settings.py` because the cwd was `data/`. The
    next boot reads `<root>/tulip_settings.py`, which still holds the
    OLD token — so the app says "signed in as bwhitman" (that line is a
    pref, and it was saved too) while every request 401s. Nothing
    anywhere reports a problem: `save()` catches its own errors, and a
    write to the wrong directory is not an error at all.

    ANCHORING IT IS THE FIX, and it is the same rule `appdata` already
    follows for the same reason (appdata.dir()'s own note: anchored at
    the ROOT, not the cwd, so a test that chdirs somewhere disposable
    still finds the real drawer). `fs` is imported HERE rather than at
    module scope because this module is read at boot before the console
    exists and holds itself to importing nothing; the fallback keeps a
    build with no `fs` on the path working exactly as it did.
    """
    try:
        import fs
        return fs.root() + FILE
    except Exception:
        return FILE


def load():
    """Read the file if it is there. A bad one is reported and skipped:
    settings are not worth failing a boot over, and the REPL that would
    let you fix it is the thing that would not come up."""
    _loaded[0] = True
    try:
        f = open(path())
    except OSError:
        return False
    try:
        src = f.read()
    finally:
        f.close()
    ns = {}
    try:
        exec(src, ns)
    except Exception as e:
        print("settings: %s is broken (%s); using defaults" % (path(), e))
        return False
    for k in DEFAULTS:
        up = k.upper()
        if up in ns:
            _v[k] = ns[up]
    return True


def loaded():
    return _loaded[0]


def save():
    """Write the whole set back. Rewritten wholesale rather than patched,
    so the file always matches what is running and a stale key cannot
    linger."""
    lines = ["# Tulip 2 settings - plain Python, read at boot by prefs.py.",
             "# Edit it by hand or from the settings app; a broken file is",
             "# reported and ignored, so you cannot lock yourself out.",
             ""]
    for k in sorted(DEFAULTS):
        v = _v.get(k, DEFAULTS[k])
        lines.append("%s = %r" % (k.upper(), v))
    try:
        f = open(path(), "w")
    except OSError as e:
        print("settings: cannot write %s (%s)" % (path(), e))
        return False
    try:
        f.write("\n".join(lines) + "\n")
    finally:
        f.close()
    return True


def wifi_supported():
    """WiFi is a device thing. The desktop and the browser have their own
    networking and none of this applies, so the app hides the section
    rather than offering a control that cannot do anything."""
    return sys.platform not in ("linux", "darwin", "webassembly", "win32")
