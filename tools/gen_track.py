"""Bake assets/track/*.glb into build/gen/track_models.py — and build
the CIRCUIT while we are here.

The track app's whole stage is ONE .glb assembled in this generator:
every road piece, grandstand and tree is a glTF node referencing its
piece's meshes, placed on the kit's own 1-unit lattice. That is not a
convenience — it is what makes the picture possible. surfer.mesh
renders with a real perspective (MESH_CAM), so two tiles rendered
SEPARATELY each get their own vanishing point and the road's edge
lines shear at every seam (measured: pw runs 0.84..1.24 across one
tile at this tilt). One merged model is one projection: the whole
circuit bakes in a single render with no seam anywhere, and repeated
pieces share their mesh and their texture, so forty placements cost
one copy of the geometry and ONE copy of the kit's colormap
(deduped by content below).

Every blob is stored zlib-DEFLATED, because the flash said so: the
raw payload was 448 KB and the P4X's app partition refused the image
by 20 KB (`Error: app partition is too small ... overflow 0x4e40`).
glb geometry compresses to ~27%, MicroPython carries the decompressor
on every target (only the COMPRESSOR is absent — the PNG encoder's
note), so the app inflates through deflate.DeflateIO at build time
and the flash pays 125 KB for what RAM briefly holds at 448.

The cars otherwise pass through as-is. META carries what the app
cannot ask
surfer for: each model's bbox center and radius, computed EXACTLY the
way mesh.c normalizes (bbox center, max vertex distance), so the app
can project world points onto the track render and put a car's wheels
on the road it is looking at.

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

CELL = 1.0                     # the racing kit's lattice, world units

# ---- the circuit: (piece, cellx, cellz, yaw degrees, anchor) ----
# x grows screen-right, z grows toward the viewer. anchor "min" places
# the piece's rotated footprint min corner at the cell (road tiles, so
# a 2x2 corner names its top-left cell); "ctr" centers it there
# (decor). Yaw is about +y, degrees, counter-clockwise seen from above.
GRID_W, GRID_D = 10, 6

TRACK = []


def _ring():
    """A rounded-rectangle circuit: large corners, straights between,
    the painted start grid on the near straight."""
    for x in range(2, 8):                       # far straight, row 0
        TRACK.append(("roadStraight", x, 0, 90, "min"))
    for x in (2, 3, 6, 7):                      # near straight, row 5
        TRACK.append(("roadStraight", x, 5, 90, "min"))
    TRACK.append(("roadStartPositions", 4, 5, 90, "min"))
    for z in (2, 3):
        TRACK.append(("roadStraight", 0, z, 0, "min"))    # left side
        TRACK.append(("roadStraight", 9, z, 0, "min"))    # right side
    TRACK.append(("roadCornerLarge", 0, 0, 0, "min"))
    TRACK.append(("roadCornerLarge", 8, 0, 270, "min"))
    TRACK.append(("roadCornerLarge", 8, 4, 180, "min"))
    TRACK.append(("roadCornerLarge", 0, 4, 90, "min"))


def _decor():
    """Dressing, all of it on the FAR side of a road or in the
    infield: the cars are sprites drawn OVER the baked track, so a
    tall piece between the viewer and the near straight would be
    driven through. Keeping decor at smaller z than any road beside
    it makes the painter's order true by construction."""
    for x in (2.2, 3.4, 4.6, 5.8, 7.0):         # the stands, far side
        TRACK.append(("grandStand", x, -0.55, 0, "ctr"))
    TRACK.append(("treeSmall", 0.2, -0.7, 0, "ctr"))
    TRACK.append(("treeSmall", 8.6, -0.75, 0, "ctr"))
    TRACK.append(("treeSmall", 9.6, 0.1, 0, "ctr"))
    # infield: the pits' tent, a checkered flag at the start line,
    # pylons marking the corners
    TRACK.append(("tentRoof", 4.6, 2.6, 0, "ctr"))
    TRACK.append(("flagCheckers", 5.15, 4.62, 0, "ctr"))
    for x, z in ((1.7, 1.7), (8.3, 1.7), (8.3, 4.3), (1.7, 4.3)):
        TRACK.append(("pylon", x, z, 0, "ctr"))
    for x in (2.9, 3.5):                        # barriers by the tent
        TRACK.append(("barrierRed" if x < 3.2 else "barrierWhite",
                      x, 3.35, 0, "ctr"))


_ring()
_decor()

CARS = ("race", "truck", "suv", "van")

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


# ---- the merge ----

def _quat_y(deg):
    h = math.radians(deg) / 2
    return [0.0, math.sin(h), 0.0, math.cos(h)]


def _rot_y(deg, x, z):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    # glTF +y rotation, right-handed: x' = c*x + s*z, z' = -s*x + c*z
    return c * x + s * z, -s * x + c * z


def merge(pieces, placements):
    """pieces: {name: (js, bin, lo, hi)}. placements as in TRACK.
    -> merged (js, bin) with every placement a node subtree of its own
    (glTF is a tree — a shared child would be conformant to nothing)
    and image BYTES deduped, so forty road tiles carry one colormap."""
    out = {"asset": {"version": "2.0"}, "scene": 0,
           "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
           "accessors": [], "bufferViews": [], "materials": [],
           "textures": [], "images": [], "buffers": []}
    blob = bytearray()
    img_by_bytes = {}
    piece_base = {}                # name -> (mesh base, node roots...)

    for name, (js, bin, _lo, _hi) in pieces.items():
        bv_base = len(out["bufferViews"])
        acc_base = len(out["accessors"])
        mat_base = len(out["materials"])
        tex_base = len(out["textures"])
        mesh_base = len(out["meshes"])

        def _append(raw):
            while len(blob) % 4:
                blob.append(0)
            start = len(blob)
            blob.extend(raw)
            return start

        img_map = {}
        for i, im in enumerate(js.get("images", ())):
            bv = js["bufferViews"][im["bufferView"]]
            o = bv.get("byteOffset", 0)
            raw = bytes(bin[o:o + bv.get("byteLength", 0)])
            if raw in img_by_bytes:
                img_map[i] = img_by_bytes[raw]
                continue
            out["bufferViews"].append(
                {"buffer": 0, "byteOffset": _append(raw),
                 "byteLength": len(raw)})
            out["images"].append(
                {"bufferView": len(out["bufferViews"]) - 1,
                 "mimeType": im.get("mimeType", "image/png")})
            img_map[i] = img_by_bytes[raw] = len(out["images"]) - 1

        geo_bv = {}                # old bufferView index -> new
        for ai, a in enumerate(js.get("accessors", ())):
            na = dict(a)
            ob = na["bufferView"]
            if ob not in geo_bv:
                bv = dict(js["bufferViews"][ob])
                bv["buffer"] = 0
                o = bv.get("byteOffset", 0)
                bv["byteOffset"] = _append(
                    bin[o:o + bv.get("byteLength", 0)])
                out["bufferViews"].append(bv)
                geo_bv[ob] = len(out["bufferViews"]) - 1
            na["bufferView"] = geo_bv[ob]
            out["accessors"].append(na)
        for t in js.get("textures", ()):
            nt = dict(t)
            nt["source"] = img_map[nt["source"]]
            out["textures"].append(nt)
        for m in js.get("materials", ()):
            nm = json.loads(json.dumps(m))
            bct = nm.get("pbrMetallicRoughness", {}).get(
                "baseColorTexture")
            if bct is not None:
                bct["index"] += tex_base
            out["materials"].append(nm)
        for me in js.get("meshes", ()):
            nme = json.loads(json.dumps(me))
            for prim in nme.get("primitives", ()):
                prim["attributes"] = {k: v + acc_base for k, v in
                                      prim["attributes"].items()}
                if "indices" in prim:
                    prim["indices"] += acc_base
                if "material" in prim:
                    prim["material"] += mat_base
            out["meshes"].append(nme)
        piece_base[name] = (mesh_base, js)

    for name, cx, cz, yaw, anchor in placements:
        mesh_base, js = piece_base[name]
        lo, hi = pieces[name][2], pieces[name][3]
        # where does the rotated footprint land? corners of the bbox,
        # spun numerically — no sign conventions to get wrong
        pts = [_rot_y(yaw, X, Z) for X in (lo[0], hi[0])
               for Z in (lo[2], hi[2])]
        if anchor == "min":
            ax = min(p[0] for p in pts)
            az = min(p[1] for p in pts)
            tx, tz = cx * CELL - ax, cz * CELL - az
        else:
            ax = sum(p[0] for p in pts) / 4
            az = sum(p[1] for p in pts) / 4
            tx, tz = cx * CELL - ax, cz * CELL - az
        kid_base = len(out["nodes"])
        # duplicate the piece's node subtree per placement: glTF nodes
        # are a tree, and a child with two parents is conformant to
        # nothing (mesh.c would take it; other tools would not)
        idx_map = {}
        for i, n in enumerate(js.get("nodes", ())):
            nn = json.loads(json.dumps(n))
            if "mesh" in nn:
                nn["mesh"] += mesh_base
            idx_map[i] = kid_base + i
            out["nodes"].append(nn)
        for i, n in enumerate(js.get("nodes", ())):
            if "children" in n:
                out["nodes"][idx_map[i]]["children"] = [
                    idx_map[c] for c in n["children"]]
        scenes = js.get("scenes")
        roots = (scenes[js.get("scene", 0)]["nodes"] if scenes
                 else [i for i in range(len(js.get("nodes", ())))])
        out["nodes"].append({"translation": [tx, 0.0, tz],
                             "rotation": _quat_y(yaw),
                             "children": [idx_map[r] for r in roots]})
        out["scenes"][0]["nodes"].append(len(out["nodes"]) - 1)

    out["buffers"] = [{"byteLength": len(blob)}]
    return out, bytes(blob)


def pack(js, blob):
    jb = json.dumps(js, separators=(",", ":")).encode()
    jb += b" " * ((4 - len(jb) % 4) % 4)
    blob += b"\0" * ((4 - len(blob) % 4) % 4)
    total = 12 + 8 + len(jb) + 8 + len(blob)
    return (struct.pack("<III", 0x46546C67, 2, total) +
            struct.pack("<II", len(jb), 0x4E4F534A) + jb +
            struct.pack("<II", len(blob), 0x004E4942) + blob)


def main(src, dst):
    pieces = {}
    for fn in sorted(os.listdir(src)):
        if not fn.endswith(".glb"):
            continue
        name = fn[:-4]
        data = open(os.path.join(src, fn), "rb").read()
        js, bin = glbtools.read_glb(data)
        lo, hi, _c, _r = _bbox(_verts(js, bin))
        pieces[name] = (js, bin, lo, hi)

    used = {name for name, _x, _z, _y, _a in TRACK}
    tj, tb = merge({n: pieces[n] for n in used}, TRACK)
    track = pack(tj, tb)
    tlo, thi, tctr, trad = _bbox(_verts(tj, tb))

    lines = ["# generated by tools/gen_track.py -- do not edit.",
             "# Kenney (kenney.nl) Racing Kit + Car Kit models, CC0;",
             "# see assets/track/README.md for provenance.", "",
             "MODELS = {"]
    lines.append('    "track": %r,' % zlib.compress(track, 9))
    meta = {"track": {"ctr": tuple(round(v, 6) for v in tctr),
                      "rad": round(trad, 6),
                      "lo": tuple(round(v, 6) for v in tlo),
                      "hi": tuple(round(v, 6) for v in thi),
                      "cells": (GRID_W, GRID_D)}}
    total = len(track)
    for name in CARS:
        data = open(os.path.join(src, name + ".glb"), "rb").read()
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
    print("  -> %s (%d model bytes raw, track %d; stored deflated)"
          % (dst, total, len(track)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
