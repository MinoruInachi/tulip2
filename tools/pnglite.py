"""A PNG reader, box downscaler and writer, in the standard library.

There is no PIL on the build machines, so every generator in this repo
that touches a picture carries this code. `gen_cards.py`,
`gen_taskbar_icons.py` and `gen_editor_icons.py` each have their own copy
— which was fine at two and is silly at four, so anything NEW imports
this instead. The three are left alone deliberately: they work, and
rewriting a working generator to save a file is churn.

What it adds over those copies is BIT DEPTH. They read 8-bit palette and
8-bit RGBA, which is what the handful of files they name happen to be;
`gen_app_icons.py` picks art out of 40k Kenney sprites and some of them
are 4-bit palette, 16-bit RGBA, or greyscale. A generator that dies on
"got bd=4" the first time somebody chooses a different icon is a
generator nobody will use.

The downscale premultiplies alpha before averaging and divides it out
after. Without that, a transparent pixel's arbitrary RGB gets mixed into
the visible edge and a dark halo forms around anything with a soft
outline — which on an icon meant for a light task bar is the whole
picture ruined.

Everything here runs at BUILD time. The frame path never sees it.
"""

import struct
import zlib

__all__ = ["read_png", "decode_png", "downscale", "trim", "fit",
           "write_png"]

_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _unfilter(raw, w, h, ch, bd):
    """PNG's five per-scanline filters, undone.

    Filtering is per BYTE and the step back is the pixel width in bytes,
    which for a sub-8-bit image is 1 — the spec's `bpp = max(1, ...)`.
    Getting that wrong shows up only on 1/2/4-bit files, as a picture
    that is recognisably right at the left edge and smeared after it.
    """
    stride = (w * ch * bd + 7) // 8
    step = max(1, ch * bd // 8)
    out = bytearray()
    prev = bytearray(stride)
    p = 0
    for _y in range(h):
        ft = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if ft:
            for x in range(stride):
                a = line[x - step] if x >= step else 0
                b = prev[x]
                c = prev[x - step] if x >= step else 0
                if ft == 1:
                    line[x] = (line[x] + a) & 255
                elif ft == 2:
                    line[x] = (line[x] + b) & 255
                elif ft == 3:
                    line[x] = (line[x] + (a + b) // 2) & 255
                elif ft == 4:
                    pp = a + b - c
                    pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                    pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                    line[x] = (line[x] + pr) & 255
                else:
                    raise ValueError("bad PNG filter %d" % ft)
        out += line
        prev = line
    return out


def _samples(px, w, h, ch, bd):
    """Rows of 8-bit samples, whatever the file's bit depth.

    A sub-8-bit row is packed and padded to a byte at the END OF THE ROW,
    not per pixel, which is why this walks bit offsets rather than
    dividing. 16-bit takes the high byte: these are icons, and the low
    byte of a 16-bit sample is below anything a 40px downscale can show.
    """
    stride = (w * ch * bd + 7) // 8
    out = []
    for y in range(h):
        row = px[y * stride:(y + 1) * stride]
        vals = []
        if bd == 8:
            vals = list(row)
        elif bd == 16:
            vals = list(row[0::2])
        else:
            per = 8 // bd
            mask = (1 << bd) - 1
            for i in range(w * ch):
                byte = row[i // per]
                shift = 8 - bd * (i % per + 1)
                vals.append((byte >> shift) & mask)
        out.append(vals)
    return out


def read_png(path):
    """-> (w, h, RGBA bytes) from a file. See decode_png for the details."""
    with open(path, "rb") as f:
        return decode_png(f.read(), path)


def decode_png(d, path="<bytes>"):
    """-> (w, h, RGBA bytes). Every colour type, depths 1/2/4/8/16.

    Takes the BYTES rather than a name, because the server bakes art it
    fetched over HTTP and never has a file to point at.

    Interlaced files are refused rather than guessed at: Adam7 is a
    different unfilter entirely, and nothing in these asset packs uses
    it. A clear error beats a scrambled icon nobody can explain.
    """
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("%s: not a PNG" % path)
    pos, idat, plte, trns = 8, b"", b"", b""
    w = h = bd = ct = il = 0
    while pos + 8 <= len(d):
        ln = struct.unpack(">I", d[pos:pos + 4])[0]
        typ = d[pos + 4:pos + 8]
        dat = d[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _cm, _fm, il = struct.unpack(">IIBBBBB", dat[:13])
        elif typ == b"IDAT":
            idat += dat
        elif typ == b"PLTE":
            plte = dat
        elif typ == b"tRNS":
            trns = dat
    if il:
        raise ValueError("%s: interlaced PNGs are not supported" % path)
    if ct not in _CHANNELS:
        raise ValueError("%s: unknown colour type %d" % (path, ct))
    ch = _CHANNELS[ct]
    rows = _samples(_unfilter(zlib.decompress(idat), w, h, ch, bd),
                    w, h, ch, bd)
    # a sub-8-bit GREY sample is a fraction of its own range, not of 255
    scale = 255 // ((1 << bd) - 1) if (bd < 8 and ct != 3) else 1
    out = bytearray(w * h * 4)
    for y in range(h):
        vals = rows[y]
        for x in range(w):
            o = (y * w + x) * 4
            if ct == 3:
                v = vals[x]
                out[o:o + 3] = plte[v * 3:v * 3 + 3]
                out[o + 3] = trns[v] if v < len(trns) else 255
            elif ct == 6:
                out[o:o + 4] = bytes(vals[x * 4:x * 4 + 4])
            elif ct == 2:
                out[o:o + 3] = bytes(vals[x * 3:x * 3 + 3])
                out[o + 3] = 255
            elif ct == 4:
                g = vals[x * 2] * scale
                out[o] = out[o + 1] = out[o + 2] = g
                out[o + 3] = vals[x * 2 + 1] * scale
            else:
                g = vals[x] * scale
                out[o] = out[o + 1] = out[o + 2] = g
                out[o + 3] = 255
    return w, h, bytes(out)


def downscale(src, sw, sh, dw, dh):
    """Box filter, premultiplied — see the module docstring."""
    out = bytearray(dw * dh * 4)
    for dy in range(dh):
        y0, y1 = dy * sh // dh, max(dy * sh // dh + 1, (dy + 1) * sh // dh)
        for dx in range(dw):
            x0, x1 = dx * sw // dw, max(dx * sw // dw + 1, (dx + 1) * sw // dw)
            r = g = b = a = n = 0
            for y in range(y0, y1):
                row = y * sw
                for x in range(x0, x1):
                    o = (row + x) * 4
                    av = src[o + 3]
                    r += src[o] * av
                    g += src[o + 1] * av
                    b += src[o + 2] * av
                    a += av
                    n += 1
            o = (dy * dw + dx) * 4
            if a:
                out[o] = min(255, r // a)
                out[o + 1] = min(255, g // a)
                out[o + 2] = min(255, b // a)
            out[o + 3] = a // max(1, n)
    return bytes(out)


def trim(src, w, h):
    """-> (w, h, rgba) with fully transparent edges removed.

    Art from a sprite sheet often sits in a padded box, and fitting THAT
    into a square makes the drawing itself smaller than the icon next to
    it — the sizes then look random rather than considered. Cropping to
    the ink first is what makes a mixed set read as one set.
    """
    x0, y0, x1, y1 = w, h, -1, -1
    for y in range(h):
        row = y * w
        for x in range(w):
            if src[(row + x) * 4 + 3]:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0:
        return w, h, src               # entirely transparent: leave it
    nw, nh = x1 - x0 + 1, y1 - y0 + 1
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        s = ((y0 + y) * w + x0) * 4
        out[y * nw * 4:(y + 1) * nw * 4] = src[s:s + nw * 4]
    return nw, nh, bytes(out)


def fit(src, sw, sh, size, pad=0):
    """Downscale into a square, centred, keeping aspect.

    Kenney's items are not square (the CRT is 136x129) and a squashed
    monitor reads as a mistake rather than as a style. `pad` leaves a
    margin inside the square, which a busy icon wants and a simple one
    does not.
    """
    room = size - 2 * pad
    if sw >= sh:
        dw, dh = room, max(1, sh * room // sw)
    else:
        dw, dh = max(1, sw * room // sh), room
    small = downscale(src, sw, sh, dw, dh)
    out = bytearray(size * size * 4)
    ox, oy = (size - dw) // 2, (size - dh) // 2
    for y in range(dh):
        d = ((oy + y) * size + ox) * 4
        s = y * dw * 4
        out[d:d + dw * 4] = small[s:s + dw * 4]
    return bytes(out)


def write_png(w, h, rgba):
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))

    def chunk(t, b):
        c = t + b
        return struct.pack(">I", len(b)) + c + struct.pack(">I", zlib.crc32(c))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))
