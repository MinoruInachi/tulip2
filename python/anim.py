"""anim — an animated sprite is ONE PNG, and this is the format.

    import anim
    a = anim.info(png_bytes)        # None, or {frames, fw, fh, fps, ...}
    png = anim.tag(png_bytes, {"frames": 5, "fps": 10})

An animation is a **filmstrip**: the frames laid out left to right on one
common canvas, in an ordinary PNG, with the numbers that make it an
animation in a standard `tEXt` chunk:

    playerRed_walk.png     320x48, five 64x48 frames
      tEXt  Animation  frames=5 fps=10 loop=1 anchor=bottom

**It is still a PNG, and that is the whole design.** Every tool opens it,
an asset store serves it as an image, you SEE the frames in a row in any
previewer, and `surfer.image()` decodes it with no new codec anywhere —
stb_image ignores chunks it does not know. surfer's filmstrip node takes
exactly this shape (`surfer.filmstrip(img, fw, fh, x, y)`), so playing
one costs no conversion at either end.

`tEXt` rather than a private chunk because it is standard, human
readable, and preserved by most tools — which is what matters when a
stranger's asset comes back from a store.

## The alignment is BAKED IN, and that is what makes the rest easy

Frames are trimmed to their ink by whoever drew them, so they are
different sizes — measured across Kenney's 177 animations, only 116 have
uniform frames, and `playerRed_walk` runs 39x48, 39x45, 39x45, 49x42,
64x38. Nothing anywhere records how they line up: not the file names,
not Kenney's own spritesheet XML, which carries sheet rects and no trim
offset. So registration is a decision, and it is made ONCE, here, at
bake time, by placing each frame inside the shared cell.

After that the strip is correct for anyone who opens it and no consumer
needs an offset table. The cost is small: a common canvas is a median
1.00x and a mean 1.09x of the trimmed pixels, because most animations
already have uniform frames. Effects are the exception (a 2.67x worst
case on `sonicExplosion`), which is the price of not carrying per-frame
rects everywhere.

**Which anchor is a real choice with no right answer in the data**, so
`anchor_for()` guesses from what the thing IS: a character walks, so its
feet stay planted (`bottom`); an explosion expands from its origin, so
it grows about the middle (`center`). An editor overrides it.

## What is NOT here

Compositing. This module is arithmetic and bytes — where each frame goes
in the cell, and how to read and write the chunk — because the two
callers have completely different pixel machinery: the device composes
with `surfer.image_new`/`blit` and encodes with `surfer.write_png`,
while the server uses `tools/pnglite.py`. Sharing the LAYOUT and letting
each blit for itself is what keeps one rule in one place.

No compression is needed to read or write the chunk, which is why this
runs on the device at all: `tEXt` is uncompressed, and MicroPython here
has `binascii.crc32` and no zlib.
"""
import binascii
import struct

MAGIC = b"\x89PNG\r\n\x1a\n"
KEYWORD = b"Animation"

# Effects grow from the middle; anything that walks keeps its feet down.
# Chosen from the action word the group is named for, which is the only
# thing about the art anybody knows for free.
CENTER_ACTIONS = ("explosion", "explode", "blast", "smoke", "spark",
                  "sparkle", "flame", "burn", "splash", "bubble", "shine")


def anchor_for(action):
    """Which way a frame is registered inside its cell, from what the
    animation IS. A guess, and one an editor is expected to override."""
    return "center" if action in CENTER_ACTIONS else "bottom"


def place(sizes, anchor="bottom"):
    """Lay N trimmed frames onto one common cell.

    -> (cell_w, cell_h, [(dx, dy), ...]) — the cell every frame shares
    and where each frame's own pixels go inside it. The FRAME's position
    in the strip is `i * cell_w`, which is the filmstrip node's rule and
    is not repeated here.

    `bottom` centres horizontally and sits the frame on the cell's floor;
    `center` centres both ways; `topleft` is the escape hatch for art
    that was authored on a fixed canvas already.
    """
    if not sizes:
        return 0, 0, []
    cw = max(w for w, _h in sizes)
    ch = max(h for _w, h in sizes)
    out = []
    for w, h in sizes:
        if anchor == "topleft":
            out.append((0, 0))
        elif anchor == "center":
            out.append(((cw - w) // 2, (ch - h) // 2))
        else:
            out.append(((cw - w) // 2, ch - h))
    return cw, ch, out


def _chunks(data):
    """Walk a PNG's chunks: yields (type, start, end) over the whole
    record, so a caller can splice by slicing."""
    i = len(MAGIC)
    n = len(data)
    while i + 8 <= n:
        ln = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        end = i + 12 + ln
        if end > n:
            return
        yield typ, i, end
        if typ == b"IEND":
            return
        i = end


def _text_of(data):
    for typ, s, e in _chunks(data):
        if typ != b"tEXt":
            continue
        body = data[s + 8:e - 4]
        z = body.find(b"\x00")
        if z >= 0 and body[:z] == KEYWORD:
            return body[z + 1:]
    return None


def parse(text):
    """`frames=5 fps=10 loop=1 anchor=bottom` -> a dict, ints where they
    look like ints. Unknown keys are KEPT: a file written by a newer
    tool must survive a round trip through an older one."""
    out = {}
    for part in text.split():
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        try:
            out[k] = int(v)
        except ValueError:
            try:
                out[k] = float(v)
            except ValueError:
                out[k] = v
    return out


def unparse(meta):
    """...and back. Sorted, so the same metadata makes the same bytes and
    a file does not churn in version control for no reason."""
    return " ".join("%s=%s" % (k, meta[k]) for k in sorted(meta)
                    if meta[k] is not None)


def size_of(data):
    """(w, h) from the IHDR, without decoding a single pixel."""
    if not data[:8] == MAGIC:
        return None
    for typ, s, _e in _chunks(data):
        if typ == b"IHDR":
            return struct.unpack(">II", data[s + 8:s + 16])
    return None


def info(data):
    """What kind of picture is this? -> None for an ordinary sprite, or
    a dict for an animation.

    CHEAP ON PURPOSE — the IHDR and one chunk walk, no pixels — because
    the callers are a file listing and a search result page, which ask
    it about everything they can see.
    """
    if data[:8] != MAGIC:
        return None
    text = _text_of(data)
    if text is None:
        return None
    try:
        meta = parse(text.decode("latin-1"))
    except Exception:                                 # noqa: BLE001
        return None
    n = int(meta.get("frames") or 0)
    if n < 1:
        return None
    wh = size_of(data)
    if not wh:
        return None
    w, h = wh
    meta["frames"] = n
    # The frame size is DERIVED, never stored: a strip whose declared
    # frame width disagreed with its own pixels would draw garbage, and
    # there is no way for a consumer to tell which of the two was right.
    meta["fw"] = w // n
    meta["fh"] = h
    meta["w"] = w
    meta["h"] = h
    meta.setdefault("fps", 10)
    meta.setdefault("loop", 1)
    meta.setdefault("anchor", "bottom")
    return meta


def tag(data, meta):
    """Return `data` carrying this Animation chunk, replacing any it had.

    Inserted straight after IHDR, which is legal for tEXt and keeps it
    near the front where a partial read finds it. REPLACING rather than
    appending matters: an editor that saves twice would otherwise leave
    two chunks and the reader would take whichever came first, which is
    the stale one."""
    if data[:8] != MAGIC:
        raise ValueError("not a PNG")
    body = KEYWORD + b"\x00" + unparse(meta).encode("latin-1")
    chunk = (struct.pack(">I", len(body)) + b"tEXt" + body
             + struct.pack(">I", binascii.crc32(b"tEXt" + body) & 0xffffffff))
    out = bytearray(MAGIC)
    put = False
    for typ, s, e in _chunks(data):
        if typ == b"tEXt":
            b = data[s + 8:e - 4]
            z = b.find(b"\x00")
            if z >= 0 and b[:z] == KEYWORD:
                continue                    # drop the old one
        out += data[s:e]
        if typ == b"IHDR" and not put:
            out += chunk
            put = True
    return bytes(out)


def untag(data):
    """The picture with no Animation chunk — a plain sprite again."""
    out = bytearray(MAGIC)
    for typ, s, e in _chunks(data):
        if typ == b"tEXt":
            b = data[s + 8:e - 4]
            z = b.find(b"\x00")
            if z >= 0 and b[:z] == KEYWORD:
                continue
        out += data[s:e]
    return bytes(out)
