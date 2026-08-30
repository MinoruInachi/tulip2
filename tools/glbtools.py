"""glTF-binary surgery shared by the bakers and the asset service.

`strip_glb` repacks a .glb to carry only what surfer.mesh() reads —
POSITION, TEXCOORD_0, COLOR_0 and the indices. UnityGLTF exports NORMAL
(12 bytes a vertex) and TANGENT (16) as well, and surfer computes face
normals from the triangles at load, so those accessors are payload spent
on nothing: stripping roughly halves the file. What comes out is still a
REAL .glb — the same bytes a user's own model goes through.

`embed_png=` additionally bakes a texture INTO the file: the PNG lands
in the binary chunk as its own bufferView and every `images[]` entry is
pointed at it. Kenney's kits reference an external `Textures/
colormap.png` (a UnityGLTF export habit), which surfer answers with a
caller-supplied second argument — fine for an app that ships the kit's
one texture beside its models, and wrong for a model SERVED AS A FILE:
two models from two kits in one app folder would fight over one
`colormap.png` name. Embedded, a model is one self-contained file and
`surfer.mesh(glb)` needs no second argument at all; the loader decodes
a bufferView image natively (mesh.c) and frees it after sampling, so
the runtime cost is identical.

This began life inside tools/gen_lowpoly.py; it moved here when the
asset service became its second caller, pnglite's rule — a fix must
reach both.
"""
import json
import struct

KEEP_ATTRS = ("POSITION", "TEXCOORD_0", "COLOR_0")

COMP_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def read_glb(data):
    """-> (json dict, binary chunk). Raises on anything not a glTF 2 .glb."""
    magic, ver, _length = struct.unpack_from("<III", data, 0)
    assert magic == 0x46546C67 and ver == 2, "not a glTF 2 .glb"
    off = 12
    js = bin = None
    while off + 8 <= len(data):
        clen, ctype = struct.unpack_from("<II", data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk)
        elif ctype == 0x004E4942:
            bin = chunk
        off += 8 + clen
    return js, bin


def tri_count(js):
    """Triangles in the file, off the index accessors: what an app pays
    per render, and the number atlas prints under a model."""
    n = 0
    acc = js.get("accessors", ())
    for mesh in js.get("meshes", ()):
        for prim in mesh.get("primitives", ()):
            i = prim.get("indices")
            if i is not None and i < len(acc):
                n += acc[i].get("count", 0) // 3
    return n


def strip_glb(data, embed_png=None, embed_uris=None):
    """Repack keeping only the accessors surfer.mesh reads; optionally
    embed textures (see the module header).

    `embed_png` maps EVERY image at one PNG — right for the starter
    kits, whose models all reference one shared colormap. `embed_uris`
    is the general form: {uri: png bytes}, each image resolved by the
    uri it names — which is what the multi-texture kits (Retro Urban,
    Blocky Characters) need, where two models from one kit reference
    two different files. An image already embedded (bufferView, no uri)
    is CARRIED THROUGH: its bytes are copied into the new binary chunk,
    because the strip rebuilds the bufferView table and a stale index
    into the old one would decode garbage."""
    js, bin = read_glb(data)

    keep = []                      # old accessor indices, in first-use order
    for mesh in js.get("meshes", ()):
        for prim in mesh.get("primitives", ()):
            attrs = prim.get("attributes", {})
            prim["attributes"] = {k: v for k, v in attrs.items()
                                  if k in KEEP_ATTRS}
            for k in KEEP_ATTRS:
                if k in prim["attributes"]:
                    keep.append(prim["attributes"][k])
            if "indices" in prim:
                keep.append(prim["indices"])

    remap = {}
    new_acc, new_bv, out = [], [], bytearray()
    for old in keep:
        if old in remap:
            continue
        acc = dict(js["accessors"][old])
        bv = js["bufferViews"][acc.pop("bufferView")]
        csize = COMP_SIZE[acc["componentType"]]
        ncomp = NCOMP[acc["type"]]
        packed = csize * ncomp
        stride = bv.get("byteStride", packed)
        base = bv.get("byteOffset", 0) + acc.pop("byteOffset", 0)
        while len(out) % 4:
            out.append(0)
        start = len(out)
        for i in range(acc["count"]):
            p = base + i * stride
            out += bin[p:p + packed]
        new_bv.append({"buffer": 0, "byteOffset": start,
                       "byteLength": acc["count"] * packed})
        acc.pop("min", None)
        acc.pop("max", None)
        acc["bufferView"] = len(new_bv) - 1
        new_acc.append(acc)
        remap[old] = len(new_acc) - 1

    for mesh in js.get("meshes", ()):
        for prim in mesh.get("primitives", ()):
            prim["attributes"] = {k: remap[v]
                                  for k, v in prim["attributes"].items()}
            if "indices" in prim:
                prim["indices"] = remap[prim["indices"]]

    js["accessors"] = new_acc
    orig_bv = js["bufferViews"]        # the embed block reads these for
    js["bufferViews"] = new_bv         # images that were already embedded
    for k in ("extensionsUsed", "extensionsRequired", "samplers"):
        js.pop(k, None)
    for tex in js.get("textures", ()):
        tex.pop("sampler", None)

    if js.get("images") and (embed_png is not None or embed_uris
                             or any("bufferView" in im
                                    for im in js["images"])):
        placed = {}                    # bytes we already wrote, by key

        def _bv_of(key, blob):
            if key in placed:
                return placed[key]
            while len(out) % 4:
                out.append(0)
            start = len(out)
            out.extend(blob)
            new_bv.append({"buffer": 0, "byteOffset": start,
                           "byteLength": len(blob)})
            placed[key] = len(new_bv) - 1
            return placed[key]

        new_images = []
        for im in js["images"]:
            uri = im.get("uri")
            blob = None
            if uri is not None and embed_uris and uri in embed_uris:
                blob = embed_uris[uri]
                key = ("uri", uri)
            elif uri is not None and embed_png is not None:
                blob = embed_png
                key = ("png",)
            elif "bufferView" in im:
                # already embedded: carry the bytes across, because the
                # bufferView table was just rebuilt under it
                obv = orig_bv[im["bufferView"]]
                o = obv.get("byteOffset", 0)
                blob = bin[o:o + obv.get("byteLength", 0)]
                key = ("bv", im["bufferView"])
            if blob is not None:
                new_images.append({"bufferView": _bv_of(key, blob),
                                   "mimeType": im.get("mimeType",
                                                      "image/png")})
            else:
                new_images.append(im)  # an unresolvable uri stays one
        js["images"] = new_images

    js["buffers"] = [{"byteLength": len(out)}]

    jb = json.dumps(js, separators=(",", ":")).encode()
    jb += b" " * ((4 - len(jb) % 4) % 4)
    while len(out) % 4:
        out.append(0)
    total = 12 + 8 + len(jb) + 8 + len(out)
    return (struct.pack("<III", 0x46546C67, 2, total) +
            struct.pack("<II", len(jb), 0x4E4F534A) + jb +
            struct.pack("<II", len(out), 0x004E4942) + bytes(out))
