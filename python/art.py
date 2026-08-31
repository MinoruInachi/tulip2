"""An app's own pictures: the PNGs sitting in its folder beside main.py.

```python
import art

ship = art.node("ship.png", 100, 80)      # a sprite
guy  = art.node("walk.png", 40, 200)      # ...and this one WALKS
dino = art.image_anim("dino.png", 24, 24, fps=12)   # a bare sheet,
                                          # sliced by the caller
```

**ONE CALL, AND THE FILE DECIDES WHICH KIND IT IS.** `node()` reads the
PNG's own `Animation` chunk (python/anim.py — the frames laid out left to
right on one canvas, with the numbers in a standard tEXt chunk) and
returns a `surfer.filmstrip` running at the fps the file names when there
is one, or a plain `surfer.sprite` when there is not. Nothing above has
to ask, which is the whole point: an app that draws a walk cycle and an
app that draws a rock are the same line of code, so Tulip Friend can
write either without knowing which it asked for.

**STOPPING AND STARTING ONE is the node's own transport**: `guy.stop()`
freezes it where it stands and KEEPS the speed, `guy.play()` resumes at
that speed, `guy.play(fps)` sets a new one first, and `guy.playing`
answers whether it is running. `.fps` is the SPEED (0 hands the frame
to you — set `.frame` yourself, an editor's mode) and `.frame` picks a
cel. All of it is surfer's filmstrip API, so it works on anything
`node()` returned that walks — and is a harmless no-op on the sprites
that do not.

**THIS REPLACED `assets.py`**, the generated module of PNG bytes as
Python literals. That file was written for a machine with no obvious
place to put a picture, and an app is a FOLDER now, so the obvious place
exists: the picture goes next to the code as a picture. What it bought:

  * **an update ADDS a file instead of replacing a module.** assets.py
    was rewritten from whatever manifest the model last emitted, so a
    second round that forgot to re-declare `SHIP` deleted art the code
    still drew — `AttributeError: 'assets' has no attribute 'SHIP'` on
    the first frame, and a whole retry loop on the server to prevent it.
    Files do not have that failure mode: nothing touches `ship.png`
    unless something writes `ship.png`.
  * **the art is art.** You can open it, edit it in `pixie`, drop a
    better one in over it, or send the folder to somebody through World.
    A hundred kilobytes of `b'\\x89PNG...'` in a source file is none of
    those things.
  * **it costs nothing at import.** A `.py` full of byte literals is
    parsed and held by the VM whether the app draws it or not.

WHERE IT LOOKS, in order: the folder `ui` last launched, then the working
directory, then `sys.path`. That is `ui.app_folder`'s own order and for
its reason — an app is run from wherever you happen to be standing, so
the answer cannot be the cwd alone, and the folder that is actually
running has to win over a same-named file somewhere else on the path.

**IMAGES ARE CACHED AND NEVER FREED**, `appicon`'s rule and for
`appicon`'s reason: a surfer Image is not released when Python drops it,
only `destroy()` frees the pixels. So two nodes made from one name share
one decode, and an app that rebuilds its screen does not leak a
screenful. An app that really wants the pixels back calls
`art.forget(name)` — which is the only reason that function exists.

**BUT THE CACHE BELIEVES THE DISK, not itself.** It is keyed by the
RESOLVED PATH (a bare name would serve app A's `ship.png` to app B) and
each entry carries the file's (size, mtime); an entry that no longer
matches is decoded fresh. That is what makes an edit visible on the
next app start: save over a PNG from a mac editor, from pixie, or by a
World download, restart the app, and it draws the new picture — it used
to draw the old one until the whole machine was rebooted, because the
cache outlives every app by design and nothing ever asked the disk
again. The SUPERSEDED image is deliberately not destroyed: a node in
some still-running app may be drawing it, and a sprite whose image is
freed draws from freed memory. One stale picture per edit cycle, priced
in KBs and bounded by how often a human saves, against a crash with no
traceback on it.
"""

import os
import sys

import surfer

try:
    import anim
except ImportError:              # a build without it: stills still work
    anim = None

_imgs = {}                       # path -> (Image, info-or-None, (size, mtime))
_dirs = [None]                   # the folder ui last launched, if any


def here(folder):
    """`ui._launch` says which folder app is starting. Nothing else
    should call this — see the header on why sys.path is not enough."""
    _dirs[0] = folder


def _folder(name):
    """Where `name` actually is, or None."""
    here = []
    if _dirs[0]:
        here.append(_dirs[0])
    try:
        here.append(os.getcwd())
    except OSError:
        pass
    for base in here + sys.path:
        if not base or base.startswith("."):
            continue
        p = "%s/%s" % (base, name)
        try:
            os.stat(p)
            return p
        except OSError:
            continue
    return None


def load(name):
    """The raw bytes of one of the app's pictures. Raises OSError."""
    p = _folder(name)
    if p is None:
        raise OSError("no %s in this app's folder" % name)
    f = open(p, "rb")
    try:
        return f.read()
    finally:
        f.close()


def _sig(p):
    """(size, mtime) — what says a file on disk is still the file we
    decoded. mtime alone is not enough on FAT, whose clock ticks in
    two-second steps; the pair is cheap and catches an edit either
    way."""
    try:
        st = os.stat(p)
        return (st[6], st[8])
    except OSError:
        return None


def _decoded(name):
    p = _folder(name)
    if p is None:
        raise OSError("no %s in this app's folder" % name)
    sig = _sig(p)
    got = _imgs.get(p)
    if got is not None and got[3] == sig:
        return got
    # A MISS, or the file CHANGED UNDERNEATH US — edited in pixie, saved
    # over from a mac editor, replaced by a World download. Decode
    # fresh, and deliberately do NOT destroy the stale Image: a node in
    # some still-running app may be drawing it, and a sprite whose image
    # is freed draws from freed memory (exit status 0, no traceback).
    # One superseded picture per edit cycle is a leak priced in KBs and
    # bounded by how often a human saves; the alternative is a crash
    # with no name on it.
    f = open(p, "rb")
    try:
        data = f.read()
    finally:
        f.close()
    info = None
    boxes = ()
    if anim is not None:
        try:
            info = anim.info(data)
        except Exception:
            info = None          # a picture that is simply not animated
        try:
            boxes = tuple(anim.hitboxes(data))
        except Exception:
            boxes = ()
    got = (surfer.image(data), info, boxes, sig)
    _imgs[p] = got
    return got


def image(name):
    """The `surfer.Image` for one of the app's pictures, decoded once."""
    return _decoded(name)[0]


def frames(name):
    """How many frames it has: 1 for an ordinary picture."""
    return (_decoded(name)[1] or {}).get("frames", 1)


def node(name, x=0, y=0):
    """A node ready to `add()` — and it PLAYS if the file is animated.

    The caller does not choose and cannot get it wrong: an animation
    comes back as a `surfer.filmstrip` at the file's own fps, anything
    else as a `surfer.sprite`. The frame size is DERIVED from the image
    and the frame count rather than read out of the file — anim.py's
    rule, because a stored width that disagreed with the actual pixels
    would draw garbage with no way to tell which of the two was right.
    """
    img, info, boxes, _sig = _decoded(name)
    n = (info or {}).get("frames", 1)
    if n > 1 and img.w:
        fw = img.w // n
        sp = surfer.filmstrip(img, fw, img.h, x, y)
        sp.fps = (info or {}).get("fps", 10) or 10
    else:
        sp = surfer.sprite(img, x, y)
    # THE FILE DECIDES ITS COLLISION SHAPE, the same way it decides
    # whether it plays: boxes drawn in an editor ride the PNG's own
    # Hitboxes chunk and land on the node here, already riding the
    # sprite's transforms. An app that wants different ones calls
    # sp.hitboxes.clear() and adds its own.
    for b in boxes:
        sp.hitboxes.add(b[0], b[1], b[2], b[3])
    return sp


_meshes = {}                     # path -> (Mesh, (size, mtime))


def mesh(name):
    """The `surfer.Mesh` for one of the app's 3D models (`coin.glb`),
    loaded once and cached.

    There is NO texture argument, and that is the file's doing rather
    than a limitation: atlas and friend save models with the kit's
    colormap EMBEDDED in the .glb's binary chunk, so one file is the
    whole model and `surfer.mesh(bytes)` needs nothing else. (A model
    somebody exported with an external texture still loads; its faces
    wear their base colours.)

    Cached like the images and by the images' rules — keyed by the
    RESOLVED path, sig-checked so a file replaced on disk decodes
    fresh, superseded handles deliberately not destroyed (an app may
    still be rendering with one, and `render` on a destroyed mesh
    raises). `forget(name)` is the way back.

    Drawing one is a render into an Image on the app's own frame — and
    over a scene the target must be ARGB, cleared TRANSPARENT through
    the buffer, or the model arrives inside a solid square (fill always
    writes full alpha, even on ARGB — pixie's lesson, that bytes are
    the only way to write "transparent here"):

        self.m = art.mesh("coin.glb")
        self.img = surfer.image_new(96, 96, 1, True)   # 1 = ARGB
        self.clear = bytes(len(memoryview(self.img)))
        self.spr = surfer.sprite(self.img, x, y)
        # ...and per frame:
        memoryview(self.img)[:] = self.clear
        self.m.render(self.img, tilt, spin, 0, 44.0)
        self.img.flush()
        self.spr.damage()

    An opaque RGB565 target filled with the app's own background (the
    lowpoly demo, atlas's tiles) is the cheaper form and right exactly
    when the square cannot be seen.
    """
    p = _folder(name)
    if p is None:
        raise OSError("no %s in this app's folder" % name)
    sig = _sig(p)
    got = _meshes.get(p)
    if got is not None and got[1] == sig:
        return got[0]
    f = open(p, "rb")
    try:
        data = f.read()
    finally:
        f.close()
    m = surfer.mesh(data)
    _meshes[p] = (m, sig)
    return m


def image_anim(name, fw, fh=None, fps=10, x=0, y=0):
    """A sprite SHEET played from code, for a file that does not say.

    `node()` is the right call when the PNG carries its own Animation
    chunk; this is the one for a sheet from somewhere else — Piskel and
    its relatives export the frames in a bare PNG with no metadata
    anywhere — where the CALLER knows the frame size and the file does
    not. The frame height defaults to the image's, one row; give both
    and a grid sheet (Piskel's columns x rows export) plays too, because
    surfer's filmstrip walks a grid row-major on its own. That is more
    than the Animation chunk can even say, which only knows one row —
    so this is not just the tag minus the tagging.

    Returns a PLAYING `surfer.filmstrip`. The frame count is derived
    from the image and the frame size, anim.py's rule: a declared count
    that disagreed with the pixels would draw garbage with no way to
    tell which of the two was right."""
    img = image(name)
    sp = surfer.filmstrip(img, fw, fh or img.h, x, y)
    sp.fps = fps or 0
    return sp


def forget(name=None):
    """Drop the cache, freeing the pixels. Every node made from it is
    drawing from that memory, so detach them FIRST — sprites before
    images, the rule atlas learned by exiting with status 0 and no
    traceback anywhere."""
    if name is None:
        keys = list(_imgs)
    else:
        # The cache is keyed by resolved PATH; accept the bare name too,
        # including for a file that has since been deleted and so cannot
        # resolve any more.
        p = _folder(name)
        keys = [k for k in _imgs
                if k == p or k == name or k.endswith("/" + name)]
    for k in keys:
        got = _imgs.pop(k, None)
        if got is not None:
            try:
                got[0].destroy()
            except Exception:
                pass
    if name is None:
        mkeys = list(_meshes)
    else:
        p = _folder(name)
        mkeys = [k for k in _meshes
                 if k == p or k == name or k.endswith("/" + name)]
    for k in mkeys:
        got = _meshes.pop(k, None)
        if got is not None:
            try:
                got[0].destroy()
            except Exception:
                pass
