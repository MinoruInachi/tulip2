"""Bake assets/track/*.glb into build/gen/track_models.py.

What ships is the four Car Kit vehicles in their player liveries and
two pieces of Racing Kit dressing (the large tree, the checkered flag),
each a real .glb the app inflates and hands to surfer.mesh. THE
CIRCUIT IS NOT HERE ANY MORE: it used to be assembled in this file
out of road tiles on the kit's lattice and baked as one mesh, and the
kit's two pieces (a straight and a 2x2 corner) can make a rounded
rectangle and nothing else. Super Sprint's hairpins, combs and
crossovers are drawn by the app as a projected ribbon — see
apps/track.py — so the road geometry is a list of waypoints there,
and the only 3D in the bake is the dressing.

Every blob is stored zlib-DEFLATED, because the flash said so: the
raw payload was 448 KB and the P4X's app partition refused the image
by 20 KB (`Error: app partition is too small ... overflow 0x4e40`).
glb geometry compresses to ~27%, MicroPython carries the decompressor
on every target (only the COMPRESSOR is absent — the PNG encoder's
note), so the app inflates through deflate.DeflateIO at build time
and the flash pays for what RAM briefly holds.

META carries what the app cannot ask surfer for: each model's bbox
center and radius, computed EXACTLY the way mesh.c normalizes (bbox
center, max vertex distance), so the app can place a model by its own
projection arithmetic and put a car's wheels on the road it drew.

Usage: gen_track.py <assets/track dir> <out.py>
"""
import json
import math
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import glbtools  # noqa: E402
from pnglite import decode_png, write_png  # noqa: E402

CARS = ("race", "truck", "suv", "van")
DECOR = ("treeLarge", "flagCheckers")

# ---- player liveries: the recolor API's general form — a function
# of (r, g, b), art._recolor_glb's own contract (art.palette_fn's
# exact-swatch dict is just one way to build one) — applied at BAKE
# time, because the runtime form (art.mesh(name, palette={...}))
# repaints through _repaint_png at a few seconds per 512px texture ON
# THE DEVICE, and four cars of that is a launch nobody waits for.
# Exact-pair mapping was tried first and MISSED: a car body is a few
# LARGE faces over several nearby swatches (the census that found this
# is in the app's history), so each livery claims a HUE FAMILY —
# dominant channel plus a saturation floor that leaves window glass
# (141,147,177-ish, saturation 36) and every gray alone — and scales
# the target by the source's brightness, so the kit's own shading
# survives the repaint.

def _family(dom, target):
    """dominant-channel test + saturation floor -> target scaled by
    the source pixel's brightness. dom: 0=r, 1=g, 2=b."""
    tr, tg, tb = target

    def fn(r, g, b):
        c = (r, g, b)
        rest = [c[i] for i in range(3) if i != dom]
        if c[dom] > max(rest) + 18 and max(c) - min(c) > 40:
            # normalize against the kit's body-swatch brightness (~190)
            # rather than white, or every livery lands ~35% dark —
            # the truck's first yellow was olive
            v = min(1.0, c[dom] / 190.0)
            return (min(255, int(tr * v + 0.5)),
                    min(255, int(tg * v + 0.5)),
                    min(255, int(tb * v + 0.5)))
        return c
    return fn


LIVERY = {
    "race": _family(0, (255, 46, 40)),     # oranges + reds -> red
    "truck": _family(1, (255, 205, 42)),   # greens -> yellow
    "suv": _family(1, (74, 240, 86)),      # greens -> brighter green
    "van": _family(2, (72, 132, 255)),     # blues -> brighter blue
}


def _relivery(data, mapping):
    """A car .glb with its livery applied: every embedded texture
    repainted through the mapping fn (memoized per colour — a colormap
    is flat swatches) and the baseColorFactor mapped too,
    art._recolor_glb to the letter, in CPython with pnglite's
    codecs."""
    fn = mapping
    js, bin = glbtools.read_glb(data)
    blob = bytearray(bin)
    bvs = js.get("bufferViews", [])
    for im in js.get("images", ()):
        bv = im.get("bufferView")
        if bv is None:
            continue
        o = bvs[bv].get("byteOffset", 0)
        ln = bvs[bv].get("byteLength", 0)
        w, h, px = decode_png(bytes(blob[o:o + ln]))
        out = bytearray(px)
        seen = {}
        for i in range(0, len(out), 4):
            key = (out[i], out[i + 1], out[i + 2])
            got = seen.get(key)
            if got is None:
                got = seen[key] = fn(*key)
            out[i], out[i + 1], out[i + 2] = got
        png2 = write_png(w, h, bytes(out))
        while len(blob) % 4:
            blob.append(0)
        bvs.append({"buffer": 0, "byteOffset": len(blob),
                    "byteLength": len(png2)})
        blob += png2
        im["bufferView"] = len(bvs) - 1
    for mat in js.get("materials", ()):
        pbr = mat.get("pbrMetallicRoughness")
        if pbr and "baseColorFactor" in pbr:
            c = pbr["baseColorFactor"]
            nr, ng, nb = fn(int(c[0] * 255), int(c[1] * 255),
                            int(c[2] * 255))
            pbr["baseColorFactor"] = [nr / 255, ng / 255, nb / 255,
                                      c[3] if len(c) > 3 else 1.0]
    if js.get("buffers"):
        js["buffers"][0]["byteLength"] = len(blob)
    return pack(js, bytes(blob))


# ---- exact bbox: decode POSITION through the node transforms, the
# same walk mesh.c makes, so META's center/radius match the loader's
# normalization to the float ----

def _node_mat(n):
    if "matrix" in n:
        c = n["matrix"]
        return [[c[0], c[4], c[8], c[12]],
                [c[1], c[5], c[9], c[13]],
                [c[2], c[6], c[10], c[14]]]
    tx, ty, tz = n.get("translation", (0, 0, 0))
    sx, sy, sz = n.get("scale", (1, 1, 1))
    qx, qy, qz, qw = n.get("rotation", (0, 0, 0, 1))
    xx, yy, zz = qx * qx, qy * qy, qz * qz
    xy, xz, yz = qx * qy, qx * qz, qy * qz
    wx, wy, wz = qw * qx, qw * qy, qw * qz
    r = [[1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)],
         [2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)],
         [2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)]]
    return [[r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
            [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
            [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz]]


def _mat_mul(a, b):
    out = [[0.0] * 4 for _ in range(3)]
    for r in range(3):
        for c in range(4):
            out[r][c] = sum(a[r][k] * b[k][c] for k in range(3))
        out[r][3] += a[r][3]
    return out


def _apply(m, v):
    return tuple(m[r][0] * v[0] + m[r][1] * v[1] + m[r][2] * v[2] +
                 m[r][3] for r in range(3))


def _verts(js, bin):
    """Every world-space vertex of the default scene."""
    out = []

    def walk(ni, parent):
        n = js["nodes"][ni]
        m = _mat_mul(parent, _node_mat(n))
        mi = n.get("mesh")
        if mi is not None:
            for prim in js["meshes"][mi].get("primitives", ()):
                ai = prim.get("attributes", {}).get("POSITION")
                if ai is None:
                    continue
                a = js["accessors"][ai]
                bv = js["bufferViews"][a["bufferView"]]
                off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
                stride = bv.get("byteStride", 12)
                for i in range(a["count"]):
                    v = struct.unpack_from("<3f", bin, off + i * stride)
                    out.append(_apply(m, v))
        for c in n.get("children", ()):
            walk(c, m)

    ident = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
    scenes = js.get("scenes")
    roots = (scenes[js.get("scene", 0)]["nodes"] if scenes
             else range(len(js.get("nodes", ()))))
    for r in roots:
        walk(r, ident)
    return out


def _bbox(verts):
    lo = [min(v[i] for v in verts) for i in range(3)]
    hi = [max(v[i] for v in verts) for i in range(3)]
    ctr = [(lo[i] + hi[i]) / 2 for i in range(3)]
    rad = max(math.sqrt(sum((v[i] - ctr[i]) ** 2 for i in range(3)))
              for v in verts)
    return lo, hi, ctr, rad


def pack(js, blob):
    jb = json.dumps(js, separators=(",", ":")).encode()
    jb += b" " * ((4 - len(jb) % 4) % 4)
    blob += b"\0" * ((4 - len(blob) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(blob)
    return (struct.pack("<III", 0x46546C67, 2, total) +
            struct.pack("<II", len(jb), 0x4E4F534A) + jb +
            struct.pack("<II", len(blob), 0x004E4942) + blob)


def main(src, dst):
    lines = ["# generated by tools/gen_track.py -- do not edit.",
             "# Kenney (kenney.nl) Racing Kit + Car Kit models, CC0;",
             "# see assets/track/README.md for provenance.", "",
             "MODELS = {"]
    meta = {}
    total = 0
    for name in CARS + DECOR:
        data = open(os.path.join(src, name + ".glb"), "rb").read()
        if name in LIVERY:
            data = _relivery(data, LIVERY[name])
        js, bin = glbtools.read_glb(data)
        lo, hi, ctr, rad = _bbox(_verts(js, bin))
        lines.append('    "%s": %r,' % (name, zlib.compress(data, 9)))
        meta[name] = {"ctr": tuple(round(v, 6) for v in ctr),
                      "rad": round(rad, 6),
                      "lo": tuple(round(v, 6) for v in lo),
                      "hi": tuple(round(v, 6) for v in hi)}
        total += len(data)
    lines.append("}")
    lines.append("")
    lines.append("META = %r" % (meta,))
    lines.append("")
    with open(dst, "w") as f:
        f.write("\n".join(lines))
    print("  -> %s (%d model bytes raw; stored deflated)" % (dst, total))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
