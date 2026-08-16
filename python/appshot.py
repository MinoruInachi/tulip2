"""appshot -- is this folder an app, and what does it look like running?

Two questions with one answer, because the second is how you find out
the first is TRUE. `ui._declares_app` reads the source and says the
folder *claims* to be an app; only running it says it is one. So
`shoot()` does both at once — it starts the folder, drives a few frames
with the compositor on, and comes back with a PNG of what was on the
glass.

    if appshot.looks_like_app(path):          # cheap, reads main.py
        png, note = appshot.shoot(path)       # expensive, RUNS it

TULIP WORLD is the caller: an upload that is an app gets tagged `app`
on the board and gets that picture in its detail view, so you can see
what you are about to download. The picture is a SEPARATE blob keyed by
the item — it never goes into the folder, and never into the tar, since
a screenshot is something the board knows about the app rather than
something the app ships.

**THE CAPTURE IS `fb_read` -> AN IMAGE -> `write_png`, AND EACH LINK IS
THE ONLY ONE THERE IS.** Worth writing down because the obvious route
does not exist:

- `surfer.screenshot(path)` writes a **PPM**, and only on desktop and
  web. Neither half is any use here: the wire wants a PNG, and the
  board is a thing a P4 uploads to.
- `surfer.write_png` takes an **Image**, never the screen. So the
  framebuffer has to become one.
- and it cannot be encoded in Python instead. A PNG's IDAT is a zlib
  stream, and this MicroPython has `binascii.crc32` and **no zlib
  compressor** — `deflate` is built without `MICROPY_PY_DEFLATE_COMPRESS`,
  so `DeflateIO` has no `write` at all. Stored deflate blocks would
  dodge the compressor and still want an adler32 over every byte, which
  is a Python loop over a quarter of a megabyte.

So: `fb_read` gives RGB888, `image_new` gives an RGB565 image whose
buffer is writable, and the resample between them is the one piece of
per-pixel Python here. **It runs over the DESTINATION**, which is what
makes it affordable: the cost is the thumbnail's pixels, not the
screen's, so shrinking the answer shrinks the work. Measured on the
desktop VM, 1024x546 down to 480x256: **18 ms**. A P4 is tens of times
slower and this happens once, behind a button somebody pressed, on a
frame that is already about to spend a second tarring the folder.

**AND IT NEVER UPSCALES.** A 190-wide phone screen is a 190-wide
picture; blowing it up to the cap would be a soft, bigger file saying
nothing the small one did not. atlas's rule — a size is a ceiling, not
a target.
"""

import sys

import surfer
import ui

# THE THUMBNAIL'S CEILING, in both axes, and it has to be both.
#
# One machine's app area is 1024x546 and another's is 190x678, and a
# single "480 wide" bound turns the second into a 480x1712 monster while
# leaving the first alone. Capped each way and scaled by whichever is
# tighter, the phone comes back 190x320 and the panel 480x256 — and
# neither is upscaled.
#
# 480 is what the detail view can actually show on a 1024 screen (the
# panel is 700 and the picture shares it with the description), with
# enough over that a bigger screen has something to work with.
MAX_W = 480
MAX_H = 320

# HOW LONG TO RUN IT FOR. friend uses 30 because it is hunting a crash
# and a first frame is where those live; this is hunting a PICTURE, and
# what a picture needs is for `build()` to have finished and one or two
# frames of settling on top. Every one of these composes, so they are
# real frames of somebody's time — 8 is about an eighth of a second.
FRAMES = 8


_lo_first = []


def le565():
    """Does an RGB565 image want its low byte FIRST? Asked, never assumed.

    An image's pixels are `uint16_t`, so the byte order is the machine's
    and not the format's — and getting it backwards does not look
    broken, it looks WRONG IN A PLAUSIBLE WAY: the first cut of this
    module wrote the high byte first and produced a perfectly sharp,
    perfectly composed screenshot of the app with **red and blue
    swapped** and green nearly right, which reads as a palette bug
    somewhere in surfer rather than as two bytes in the wrong order
    here.

    So it is PROBED, pixie's rule for exactly this (it probes ARGB8888
    for BGRA the same way): fill one pixel with pure red — 0xF800, all
    of it in the high byte — and see which end of the buffer it came
    out. Every target here is little-endian today, which is precisely
    why an assumption would survive until it did not.

    Once per session; the image is destroyed, since Python dropping it
    frees nothing.
    """
    if not _lo_first:
        img = surfer.image_new(1, 1)
        try:
            img.fill(0xf800, 0, 0, 1, 1)
            img.flush()
            _lo_first.append(memoryview(img)[0] == 0x00)
        finally:
            img.destroy()
    return _lo_first[0]


def _isdir(path):
    import os
    try:
        return bool(os.stat(path)[0] & 0x4000)
    except OSError:
        return False


def looks_like_app(path):
    """Does this FOLDER hold a Tulip app? Read, never run.

    A folder with a `main.py` whose code declares a UIScreen — the
    launcher's own test (`ui.is_app`), asked about a path instead of a
    module name, through the one predicate they share. Reading rather
    than importing is the whole point: a half-finished scratch folder
    somebody is about to upload is exactly the thing that must not be
    executed to find out what it is.

    It is the CHEAP half of the answer and it is allowed to be wrong in
    the optimistic direction — `shoot()` is what settles it, and an app
    that does not run is reported as one that does not run rather than
    quietly reclassified as a not-app. What somebody uploaded IS an app;
    it is a broken one.
    """
    if not _isdir(path):
        return False
    try:
        f = open(path.rstrip("/") + "/main.py", "rb")
    except OSError:
        return False
    try:
        src, _bad, _line = ui.utf8_text(f.read())
        return ui._declares_app(src)
    except Exception:      # noqa: BLE001 — unreadable is not an app
        return False
    finally:
        f.close()


def capture(x=0, y=0, w=None, h=None, max_w=MAX_W, max_h=MAX_H):
    """A region of the framebuffer as PNG bytes, scaled to fit.

    Defaults to the whole APP AREA — `ui.APP_H`, not `ui.H`, because the
    rows under it are the task bar and a screenshot of somebody's app
    that includes the machine's own chrome is a screenshot of the wrong
    thing.

    **THE IMAGE IS DESTROYED BEFORE THIS RETURNS.** A surfer Image is
    not freed when Python drops it (only `destroy()` frees the pixels),
    so a capture per upload would leak a screenful at a time — atlas's
    lesson, and the sprites-before-images ordering does not apply here
    because nothing ever put this one in the tree.
    """
    w = ui.W if w is None else w
    h = ui.APP_H if h is None else h
    if w <= 0 or h <= 0:
        return None
    # NEVER BIGGER THAN LIFE: 1.0 is in the min, so a small screen comes
    # back at its own size rather than blown up to the cap.
    k = min(1.0, float(max_w) / w, float(max_h) / h)
    dw = max(1, int(w * k))
    dh = max(1, int(h * k))

    raw = surfer.fb_read(x, y, w, h)
    img = surfer.image_new(dw, dh)          # RGB565, which is the fb's own
    try:
        mv = memoryview(img)
        stride = img.stride
        row = bytearray(dw * 2)
        srow = w * 3
        # Which end each half of the pixel goes in — decided ONCE, out
        # here, rather than branched per pixel. See le565().
        lo, hi = (0, 1) if le565() else (1, 0)
        for j in range(dh):
            base = (j * h // dh) * srow
            o = 0
            for i in range(dw):
                p = base + (i * w // dw) * 3
                v = (((raw[p] & 0xf8) << 8) | ((raw[p + 1] & 0xfc) << 3)
                     | (raw[p + 2] >> 3))
                row[o + hi] = v >> 8
                row[o + lo] = v & 0xff
                o += 2
            off = j * stride
            mv[off:off + len(row)] = row
        # The CPU wrote those bytes and on the P4 they sit in cache while
        # the encoder reads memory. c_nes's rule, and the failure is the
        # same shape: perfect on a laptop, torn on the panel.
        img.flush()
        return surfer.write_png(img)
    finally:
        img.destroy()


def shoot(path, frames=FRAMES):
    """Run the folder at `path` briefly and photograph it.

    Returns `(png_or_None, note)`. The note is for a human — it is what
    the upload panel puts on screen — so it says what happened rather
    than only whether it worked.

    **THE FOLDER IS PUT ON `sys.path` AND LAUNCHED BY NAME**, because
    `ui._launch` takes a name and there is no other way in. That is the
    same thing running it from the launcher does, so it leaves the
    machine in a state it could have reached anyway; what it does mean
    is that a folder in the working directory with the same name WINS
    (`app_folder` checks the cwd first). In practice the picker starts
    in the user's drawer, which is the cwd, so the two are the same
    folder — and if they are not, the one that runs is the one `run()`
    would have run, which is the honest answer to "does this work on
    this machine".

    A CRASH IS NOT AN ERROR HERE. The upload is what was asked for; the
    picture was a bonus. So everything is caught, the note says the app
    did not run, and the caller sends the folder anyway — with the `app`
    tag intact, because a broken app is still an app and hiding that
    from the board would hide it from whoever could fix it.
    """
    path = path.rstrip("/")
    name = path.split("/")[-1]
    parent = path[:-(len(name) + 1)] or "/"
    if parent not in sys.path:
        sys.path.insert(0, parent)

    got = []

    def grab(_scr):
        got.append(capture())

    try:
        ui.smoke(name, frames=frames, compose=True, watch=grab)
    except ui.TooManyApps:
        return None, "no picture - too many apps are running to start it"
    except Exception as e:              # noqa: BLE001
        return None, "no picture - it did not run (%s: %s)" % (
            type(e).__name__, e)
    if not got or got[0] is None:
        return None, "no picture - nothing was drawn"
    return got[0], "ran it and took a picture"
