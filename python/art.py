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
"""

import os
import sys

import surfer

try:
    import anim
except ImportError:              # a build without it: stills still work
    anim = None

_imgs = {}                       # name -> (Image, info-or-None)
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


def _decoded(name):
    if name in _imgs:
        return _imgs[name]
    data = load(name)
    info = None
    if anim is not None:
        try:
            info = anim.info(data)
        except Exception:
            info = None          # a picture that is simply not animated
    _imgs[name] = (surfer.image(data), info)
    return _imgs[name]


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
    img, info = _decoded(name)
    n = (info or {}).get("frames", 1)
    if n > 1 and img.w:
        fw = img.w // n
        sp = surfer.filmstrip(img, fw, img.h, x, y)
        sp.fps = (info or {}).get("fps", 10) or 10
        return sp
    return surfer.sprite(img, x, y)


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
    names = [name] if name else list(_imgs)
    for n in names:
        got = _imgs.pop(n, None)
        if got is not None:
            try:
                got[0].destroy()
            except Exception:
                pass
