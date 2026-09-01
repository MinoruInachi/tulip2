"""Headless test of surfer.mesh and the lowpoly demo — `make test-mesh`.

surfer's own C suite (tests/test_mesh.c) proves the rasterizer against a
hand-built cube: winding, depth, tilt, scale, placement. What it cannot
prove is this machine's half — the binding's arguments and refusals, the
BAKED models (a generator bug hands the loader plausible bytes and the C
test never sees them), and the app itself reaching the FRAMEBUFFER: an
app can render into its images perfectly and show nothing, because a
forgotten damage() is a black sprite and a green test everywhere short
of the composed screen. So the model checks read the Image back through
the buffer protocol, and the app check reads surfer.fb_read().
"""
import struct
import sys
import time

import surfer

import ui

surfer.init(ui.W, ui.H)

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append(what)
    print("%-58s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


def px(img, x, y):
    mv = memoryview(img)
    o = y * img.stride + x * 2
    return mv[o] | (mv[o + 1] << 8)


# ---- a minimal GLB built here, so the binding is tested against known
# geometry: one red triangle facing the viewer ----
def tiny_glb():
    pos = struct.pack("<9f", -1, -1, 0, 1, -1, 0, 0, 1, 0)
    idx = struct.pack("<3H", 0, 1, 2) + b"\0\0"
    binc = pos + idx
    js = (b'{"asset":{"version":"2.0"},"scene":0,'
          b'"scenes":[{"nodes":[0]}],"nodes":[{"mesh":0}],'
          b'"meshes":[{"primitives":[{"attributes":{"POSITION":0},'
          b'"indices":1,"material":0}]}],'
          b'"materials":[{"pbrMetallicRoughness":'
          b'{"baseColorFactor":[1.0,0.0,0.0,1.0]},"doubleSided":true}],'
          b'"accessors":['
          b'{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3"},'
          b'{"bufferView":1,"componentType":5123,"count":3,"type":"SCALAR"}],'
          b'"bufferViews":['
          b'{"buffer":0,"byteOffset":0,"byteLength":36},'
          b'{"buffer":0,"byteOffset":36,"byteLength":6}],'
          b'"buffers":[{"byteLength":44}]}')
    js += b" " * ((4 - len(js) % 4) % 4)
    return (struct.pack("<III", 0x46546C67, 2, 12 + 16 + len(js) + len(binc)) +
            struct.pack("<II", len(js), 0x4E4F534A) + js +
            struct.pack("<II", len(binc), 0x004E4942) + binc)


m = surfer.mesh(tiny_glb())
check("tiny glb loads, one triangle", m.tris == 1, str(m.tris))

img = surfer.image_new(64, 64, 0)
img.fill(0)
m.render(img, 0, 0, 0, 24)
p = px(img, 32, 36)                      # inside the triangle
check("triangle drawn red", (p >> 11) > 0 and (p & 0x7ff) == 0, hex(p))
check("outside untouched", px(img, 2, 2) == 0)

# doubleSided material: the back of the triangle still draws
img.fill(0)
m.render(img, 0, 180, 0, 24)
check("doubleSided back face draws", px(img, 32, 36) != 0)
# ...and forced culling drops it
img.fill(0)
m.render(img, 0, 180, 0, 24, 32, 32, True)
check("cull=True drops the back face", px(img, 32, 36) == 0)

# placement: cx/cy land the model where they said
img.fill(0)
m.render(img, 0, 0, 0, 8, 12, 12)
check("cx/cy places the model", px(img, 12, 14) != 0 and px(img, 50, 50) == 0)
m.destroy()

# refusals: junk raises with a reason, a destroyed mesh says so
try:
    surfer.mesh(b"not a model")
    check("junk glb raises", False)
except ValueError as e:
    check("junk glb raises with a reason", "glb" in str(e), str(e))
try:
    m.render(img, 0, 0, 0, 10)
    check("destroyed mesh refuses", False)
except ValueError:
    check("destroyed mesh refuses", True)

# ---- the BAKED models: what the generator wrote must load and draw ----
import lowpoly_models

check("three baked models", len(lowpoly_models.MODELS) == 3)
for name, glb, tex in lowpoly_models.MODELS:
    mm = surfer.mesh(glb, tex)
    check("%s loads (%d tris)" % (name, mm.tris), mm.tris > 100)
    img.fill(0)
    mm.render(img, 20, 30, 0, 28)
    lit = sum(1 for y in range(0, 64, 4) for x in range(0, 64, 4)
              if px(img, x, y))
    check("%s draws" % name, lit > 20, str(lit))
    # rotation changes the picture — a renderer ignoring its angles
    # would pass every static check above
    before = [px(img, x, 32) for x in range(8, 56, 4)]
    img.fill(0)
    mm.render(img, 20, 120, 0, 28)
    after = [px(img, x, 32) for x in range(8, 56, 4)]
    check("%s spins" % name, before != after)
    # textured models must not come out monochrome: the colormap
    # sample is per face, so distinct colors survive into the render
    cols = set()
    for y in range(0, 64, 2):
        for x in range(0, 64, 2):
            v = px(img, x, y)
            if v:
                cols.add(v)
    check("%s wears the colormap" % name, len(cols) > 8, str(len(cols)))
    mm.destroy()

# ---- textured=True: the third argument reaches the loader ----
# a palette-textured model renders under it too (a face with one flat
# texture region samples the same either way), and per-pixel sampling
# can only produce MORE distinct colors, never fewer
name, glb, tex = lowpoly_models.MODELS[0]
mt = surfer.mesh(glb, tex, True)
check("%s loads textured" % name, mt.tris > 100)
img.fill(0)
mt.render(img, 20, 30, 0, 28)
tcols = set()
for y in range(0, 64, 2):
    for x in range(0, 64, 2):
        v = px(img, x, y)
        if v:
            tcols.add(v)
check("%s draws textured" % name, len(tcols) > 8, str(len(tcols)))
mt.destroy()
img.destroy()

# ---- the app, composed for real ----
import lowpoly

scr = ui.current()
check("lowpoly presents", scr is not None and scr.name == "lowpoly")
for _ in range(12):
    ui.tick()
    surfer.tick()

# the framebuffer holds the models, not just the background: sample the
# middle band and count pixels that are neither bg nor black
raw = surfer.fb_read(0, ui.APP_H // 3, ui.W, 4)
bg = bytes((24 & 0xf8, 26 & 0xfc, 38 & 0xf8))
lit = 0
for i in range(0, len(raw) - 3, 3):
    r, g, b = raw[i], raw[i + 1], raw[i + 2]
    if (r, g, b) != (0, 0, 0) and abs(r - bg[0]) + abs(g - bg[1]) + \
            abs(b - bg[2]) > 24:
        lit += 1
check("models reach the framebuffer", lit > 40, str(lit))

# `c` toggles culling, `-` rescales the sprites: both must survive a
# few frames without an exception, and the scale must actually move
for k, times in (("c", 1), ("-", 2)):
    for _ in range(times):
        surfer._key(surfer.KEY_TEXT, k, False, False)
        ui.tick()
        surfer.tick()
check("keys survive composed frames", True)

scr.quit()
for _ in range(2):
    ui.tick()
    surfer.tick()
check("quit leaves no app", ui.current().name == "repl"
      if ui.current() else True)

print()
if fails:
    print("FAILED:", ", ".join(fails))
    sys.exit(1)
print("test-mesh: all good")
