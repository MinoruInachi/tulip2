"""panel — the screen's own knobs. Today that means brightness.

    panel.brightness()        -> 0.0 .. 1.0
    panel.brightness(0.4)     -> set it; returns what was actually set
    panel.supported()         -> is there anything to set here?

DEVICE ONLY, and it says so rather than pretending. The backlight is a
pin on the board (`drivers/port_p4.c`, GPIO 4 here — jumpered off the
stock 26, because 26/27 are the FS-USB PHY the keyboard needs), driven
by LEDC. A laptop's screen belongs to the host's OS and a browser has no
such concept, so on both of those every call succeeds and does nothing —
the same bargain `wifi.py` and `synth.py` make, and it is what lets
settings.py have one code path instead of `if DEVICE:` around a slider.

**IT NEVER GOES FULLY DARK.** The C side floors the duty, because a
screen you cannot read is a screen you cannot find the brightness
control on — this is the one setting that can lock you out of undoing
it. The floor is in the driver rather than here so that the REPL cannot
route around it either.

The value is remembered in `prefs` and re-applied at boot, which is the
only reason this module exists rather than callers poking `c_panel`: a
brightness you have to set again every power cycle is not a setting.
"""
try:
    import c_panel
except ImportError:
    c_panel = None

import prefs

DEFAULT = 1.0


def supported():
    """Is there a backlight this machine can dim?"""
    return c_panel is not None


def pwm():
    """True if it really dims. False means LEDC refused at boot and the
    pin is on/off — worth surfacing, because 'the slider does nothing'
    and 'there is no slider' are different bugs."""
    if c_panel is None:
        return False
    try:
        return bool(c_panel.pwm())
    except Exception:          # noqa: BLE001 — an older build without it
        return True


def floor():
    """The dimmest level that still LIGHTS, from the driver.

    Published rather than hardcoded here because it is a fact about the
    panel: measured 0.20 on the bench P4X, where 0.1 is fully dark. A UI
    maps its travel onto [floor, 1] so the bottom of the slider is not a
    dead zone. 0.0 where there is nothing to dim, which makes the same
    mapping arithmetic harmless off-device.
    """
    if c_panel is None:
        return 0.0
    try:
        return float(c_panel.floor())
    except Exception:          # noqa: BLE001 — an older build without it
        return 0.0


def from_slider(v):
    """Slider travel 0..1 -> a level in [floor, 1]."""
    lo = floor()
    return lo + float(v) * (1.0 - lo)


def to_slider(level):
    """...and back, for putting the handle where the saved level is."""
    lo = floor()
    if lo >= 1.0:
        return 1.0
    v = (float(level) - lo) / (1.0 - lo)
    return 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)


def brightness(level=None):
    """Read it, or set it. -> what is actually in effect."""
    if c_panel is None:
        return DEFAULT if level is None else float(level)
    if level is None:
        return float(c_panel.brightness())
    return float(c_panel.brightness(float(level)))


def save(level):
    """Set it AND remember it. Separate from brightness() on purpose: a
    slider being dragged should move the screen on every frame and touch
    the filesystem once, at the end."""
    got = brightness(level)
    prefs.set("brightness", got)
    return got


def restore():
    """Apply the saved level. Called from tulip.py's boot, after prefs
    are loaded and after surfer.init() has brought the panel up — before
    that there is no backlight to talk to."""
    if c_panel is None:
        return DEFAULT
    try:
        return brightness(prefs.get("brightness"))
    except Exception as e:     # noqa: BLE001 — never fail a boot for this
        print("panel: could not restore brightness (%s)" % e)
        return DEFAULT
