"""camera -- the machine's camera, for an app.

    import camera
    if camera.available():
        camera.start()
        img = surfer.image_new(640, 360, 0)        # RGB565, any size
        ...
        def frame(self):                          # every frame
            if camera.read(img):                  # a new picture landed
                img.flush()
                spr.damage()
        ...
        camera.stop()                             # the sensor off again

Today that is the M5Stack Tab5's front camera, an SC2356 at 1280x720
and 30 fps (drivers/tab5_cam.c); every other machine answers
available() False and read() None, so an app can be written once and
say "no camera" where there is none. photo() is the full-size frame as
a JPEG, for keeping.

read(img) copies the NEWEST frame into an RGB565 surfer Image, scaled
to fill it, and returns its frame number -- or None at once when no new
frame has finished since the last read, so it belongs in frame() and
never holds the loop up. A frame is handed out once. A smaller image is
a cheaper read: the scaling is done as it copies, reading only the
pixels it keeps. Writing an image is invisible twice over (the NES
app's rule): flush() so the panel's blitter sees the pixels, damage()
the sprite so the compositor repaints it -- both the caller's.

Exposure and white balance run on their own once the camera starts
(about a second to settle); auto(False) holds them where they are, and
state() says where that is. A RAW sensor has no automatic anything of
its own -- the loop is the driver's, on the frames themselves.

The camera draws power and a task's worth of time while it runs, so an
app stops it when it goes to the background and starts it again when it
comes back.
"""

try:
    import c_panel
except ImportError:          # desktop, web: no panel driver, no camera
    c_panel = None

WIDTH, HEIGHT = 1280, 720

_have = []                   # the answer, once asked: read() asks every frame


def available():
    """Whether this machine has a camera. Asks without powering it."""
    if not _have:
        ok = False
        if c_panel is not None and hasattr(c_panel, "camera"):
            try:
                ok = c_panel.camera(state=True) is not None
            except OSError:
                pass
        _have.append(ok)
    return _have[0]


def start():
    """Power the camera and start capturing. Raises OSError, naming the
    step and what the driver said, when it will not come up."""
    if available():
        c_panel.camera(start=True)


def stop():
    """Stop capturing and power the camera off."""
    if available():
        c_panel.camera(False)


def read(img, wait=False):
    """The newest frame into `img` (an RGB565 Image), scaled to fill it.
    -> its frame number, or None when there is no new frame (or no
    camera). wait=True waits up to a second for one instead."""
    if not available():
        return None
    return c_panel.camera(img, wait=wait)


def photo(quality=90):
    """The next frame at the camera's full size (WIDTH x HEIGHT), as the
    bytes of a JPEG -- write them to a .jpg. Encoded by the P4's
    hardware encoder in tens of milliseconds, a few hundred KB; the
    preview carries on meanwhile. None where there is no camera."""
    if not available():
        return None
    return c_panel.camera(jpeg=quality)


def auto(on=True):
    """Exposure and white balance follow the scene (the default), or
    stay where they are."""
    if available():
        c_panel.camera(auto=on)


def state():
    """Where exposure and white balance are, as a dict, or None:
    lines (exposure, of 1244 a frame), gain (1.0 up), r_gain and b_gain
    (the white-balance multipliers), luma (the mean, 0..255) and auto."""
    if not available():
        return None
    s = c_panel.camera(state=True)
    return {"lines": s[0], "gain": s[1] / 128, "r_gain": s[2] / 1000,
            "b_gain": s[3] / 1000, "luma": s[4], "auto": s[5]}
