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

**THE CAPTURE IS `surfer.fb_image()` THEN `write_png()`, AND BOTH ARE
C.** It is worth recording what it was, because the shape of the wrong
version is the useful part: surfer had no way to hand the framebuffer
back as an Image, so the only route to a PNG was `fb_read` -> RGB888
bytes -> **a per-pixel Python loop** repacking them to RGB565 ->
`image_new` -> `write_png`. That worked and it cost **42 ms** for one
1024x546 screen on a laptop, which on a P4 is seconds.

There was never anything to convert. The framebuffer is RGB565 and so
is an Image; it is a memcpy per row. `surfer.fb_image` is that, added
for this and general on its own account — every port has it, it
composes with `image_scale` for a thumbnail and with the buffer
protocol for the bytes, and it is what makes `write_png(fb_image())` a
PNG screenshot on a machine whose only previous answer was a
desktop-and-web PPM. **Capture 0 ms, encode 19, 22 KB out.**

Two doors that are still shut, so nobody re-tries them:
`surfer.screenshot(path)` writes a PPM and only where the port
implements one, and a PNG cannot be encoded in Python here at all — the
IDAT is a zlib stream and this build has `binascii.crc32` and **no zlib
compressor** (`deflate` is built without `MICROPY_PY_DEFLATE_COMPRESS`,
so `DeflateIO` has no `write`; stored blocks would dodge the compressor
and still want an adler32 over every byte).

**A SHOT IS THE WHOLE SCREEN AT ITS OWN SIZE** — see MAX_W below for why
the thumbnail ceiling came off. It never upscales either: a 402-wide
phone's screen is a 402-wide picture, since blowing one up is a softer,
bigger file saying nothing the small one did not.
"""

import os
import sys

import surfer
import ui

# NO CEILING: a screenshot is the WHOLE SCREEN, at the size the machine
# actually drew it.
#
# It was capped at 480x320 on the theory that a board wants a thumbnail,
# and that was the wrong trade in both directions. The board has the
# room — a full 1024x546 screen is **22 KB** of PNG, against 5-18 KB for
# the capped one, on a service whose upload limit is 25 MB — and the
# detail view that shows it can only ever scale DOWN, which is free and
# sharp, whereas a capped capture can never be shown any bigger than it
# was taken. Somebody looking at an app before downloading it wants to
# read the screen, not squint at a stamp of it.
#
# `capture(max_w=, max_h=)` still takes a ceiling for a caller that
# wants one; nothing here passes one. Both are scaled by whichever bound
# is tighter and NEITHER EVER UPSCALES, which is what keeps a 402-wide
# phone's screenshot a 402-wide picture.
MAX_W = None
MAX_H = None

# HOW LONG TO RUN IT FOR. friend uses 30 because it is hunting a crash
# and a first frame is where those live; this is hunting a PICTURE, and
# what a picture needs is for `build()` to have finished and one or two
# frames of settling on top. Every one of these composes, so they are
# real frames of somebody's time — 8 is about an eighth of a second.
FRAMES = 8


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
    """A region of the framebuffer as PNG bytes.

    Defaults to the whole APP AREA — `ui.APP_H`, not `ui.H`, because the
    rows under it are the task bar and a screenshot of somebody's app
    that includes the machine's own chrome is a screenshot of the wrong
    thing.

    **IT IS TWO C CALLS NOW, AND IT USED TO BE A PER-PIXEL PYTHON
    LOOP.** `surfer.fb_image` did not exist: the only way to a PNG was
    `fb_read` -> RGB888 bytes -> repack every pixel to RGB565 in Python
    -> `image_new` -> `write_png`, which measured **42 ms** for one
    1024x546 screen on a laptop and would have been seconds of it on a
    P4. The framebuffer is RGB565 and so is an Image, so there was
    never anything to convert — it is a memcpy per row, and surfer does
    it in **0 ms**. Encoding the PNG is 19. The endian probe that loop
    needed went with it, because a memcpy cannot get the byte order
    wrong.

    `max_w`/`max_h` are a CEILING and default to none: a shot is the
    whole screen at the size the machine drew it, and the panel that
    shows it scales DOWN, which is free and sharp. A caller that wants
    a thumbnail passes one and gets `surfer.image_scale`, which on the
    device is the PPA rather than the CPU.

    **THE IMAGE IS DESTROYED BEFORE THIS RETURNS.** A surfer Image is
    not freed when Python drops it (only `destroy()` frees the pixels),
    so a capture per upload would leak a screenful at a time — atlas's
    lesson. Nothing ever put these in the tree, so the
    sprites-before-images ordering does not apply.
    """
    w = ui.W if w is None else w
    h = ui.APP_H if h is None else h
    if w <= 0 or h <= 0:
        return None
    img = surfer.fb_image(x, y, w, h)
    small = None
    try:
        # NEVER BIGGER THAN LIFE: 1.0 is in the min, so a small screen
        # comes back at its own size rather than blown up to a cap.
        k = 1.0
        if max_w:
            k = min(k, float(max_w) / w)
        if max_h:
            k = min(k, float(max_h) / h)
        if k < 1.0:
            small = surfer.image_new(max(1, int(w * k)), max(1, int(h * k)))
            surfer.image_scale(small, img)
            return surfer.write_png(small)
        return surfer.write_png(img)
    finally:
        img.destroy()
        if small is not None:
            small.destroy()


def looks_like_tx(path):
    """Is this FILE an exclusive app (a .tx, docs/exec_design.md)? By its
    name and its first four bytes, never by running it."""
    if not ui.is_tx(path):
        return False
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"TTX1"
    except OSError:
        return False


def shoot_tx(path):
    """`shoot()` for an exclusive app: (png_or_None, note), and the same
    bargain -- nothing raises, because the upload is what was asked for
    and the picture is a bonus. It takes the whole machine for a second
    or two (exclusive.photograph) and is only legal from an app's
    frame(), like shoot()."""
    try:
        import exclusive
        if not exclusive.supported():
            return None, "no picture - this Tulip cannot run exclusive apps"
        host = sys.modules.get("tulip")
        png = exclusive.photograph(path, getattr(host, "_exclusive_polls",
                                                 None))
    except Exception as e:              # noqa: BLE001
        return None, "no picture - it did not run (%s)" % e
    if png is None:
        return None, "no picture - it did not draw anything"
    return png, "ran it and took a picture"


def _same_folder(a, b):
    """Are these two paths the same main.py? By IDENTITY where the
    filesystem gives one (edit.reload's lesson: on macOS /tmp is a
    symlink and two spellings of one folder compare unequal as
    strings), by string where it does not (FAT has no inodes)."""
    try:
        sa = os.stat(a + "/main.py")
        sb = os.stat(b + "/main.py")
    except OSError:
        return False
    if sa[1] and sb[1]:
        return sa[1] == sb[1] and sa[2] == sb[2]
    return a.rstrip("/") == b.rstrip("/")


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
    folder.

    **AND WHEN THEY ARE NOT, THERE IS NO PICTURE.** This used to run
    whichever one won and photograph that, on the argument that it was
    what `run()` would have run — and that put a screenshot on the
    board of an app the board did not have. face_ball went up from a
    copy without its help screen while the author's live folder at the
    top of the drawer had one; the tar was the copy, the shot was the
    live one, and whoever downloaded it went looking for a screen that
    was never in the file. A picture of the wrong folder is worse than
    none, so the folder that would run is resolved FIRST and compared
    to the one being sent, and a mismatch is a note instead of a shot.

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
    runs = ui.app_folder(name)
    if runs is None:
        return None, "no picture - %s has no main.py to run" % name
    if not _same_folder(runs, path):
        return None, ("no picture - another %s is in the way (%s)"
                      % (name, runs))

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
