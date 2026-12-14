# preview pictures of the assembly: freecadcmd render.py   (after case.py)
# A small z-buffer renderer: matplotlib's 3D painter sorts whole triangles, and a case is made
# of a few very large flat ones, so it drew the inside through the outside.
import os, numpy as np, Mesh
from PIL import Image, ImageDraw
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
COL = {"front": (217, 212, 203), "back": (120, 116, 150), "board": (46, 125, 70), "lcd": (28, 32, 40),
       "battery": (185, 188, 196), "controls": (192, 57, 43),
       "kickstand": (230, 150, 40), "kickstand_open": (230, 150, 40)}
S, W, H = 3.6, 1100, 900          # px per mm, picture size

def tris(name):
    m = Mesh.Mesh(os.path.join(OUT, "asm_" + name + ".stl"))
    return np.array([[list(p) for p in f.Points] for f in m.Facets])

def rot(yaw, pitch):              # yaw about the case's y (up), then pitch about the screen's x
    a, b = np.radians(yaw), np.radians(pitch)
    Ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return Rx @ Ry

def view(names, yaw, pitch, fname, title, explode=None, scale=S):
    """yaw 0 looks at the FRONT; 180 at the back. The camera looks along +z of the turned model."""
    M = rot(yaw, pitch)
    zbuf = np.full((H, W), 1e9); img = np.full((H, W, 3), 255, np.uint8)
    light = np.array([-0.35, 0.5, -0.8]); light /= np.linalg.norm(light)
    for n in names:
        t = tris(n)
        if explode and n in explode:
            t = t + np.array([0, 0, explode[n]])
        t = (t - np.array([0, 40, 12])) @ M.T
        t[:, :, 0] *= -1          # looking along +z with y up, +x is to the left: flip to screen x
        nrm = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); nrm /= (np.linalg.norm(nrm, axis=1)[:, None] + 1e-9)
        shade = 0.35 + 0.65 * np.abs(nrm @ light)
        px = t[:, :, 0] * scale + W / 2; py = H / 2 - t[:, :, 1] * scale; pz = t[:, :, 2]
        for i in range(len(t)):
            x, y, z = px[i], py[i], pz[i]
            x0, x1 = max(int(x.min()), 0), min(int(x.max()) + 1, W - 1)
            y0, y1 = max(int(y.min()), 0), min(int(y.max()) + 1, H - 1)
            if x0 > x1 or y0 > y1:
                continue
            den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            l0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
            l1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
            l2 = 1 - l0 - l1
            zz = l0 * z[0] + l1 * z[1] + l2 * z[2]
            sub = zbuf[y0:y1 + 1, x0:x1 + 1]
            ok = (l0 >= 0) & (l1 >= 0) & (l2 >= 0) & (zz < sub)
            sub[ok] = zz[ok]
            img[y0:y1 + 1, x0:x1 + 1][ok] = (np.array(COL[n]) * shade[i]).astype(np.uint8)
    im = Image.fromarray(img); ImageDraw.Draw(im).text((20, 16), title, fill=(0, 0, 0))
    im.save(os.path.join(OUT, fname))

ALL = ["front", "back", "board", "lcd", "battery", "controls", "kickstand"]
OPEN = ALL[:-1] + ["kickstand_open"]
view(ALL, 0, 0, "view_front_flat.png", "front, straight on")
view(ALL, -28, 14, "view_front.png", "front (jacks on the right, USB-C on the left)")
view(ALL, -75, 8, "view_usb_side.png", "USB-C side")
view(ALL, 75, 8, "view_jack_side.png", "jack side")
view(ALL, 152, 14, "view_back.png", "back")
view(ALL, 215, 22, "view_back_usb.png", "back, jack side nearest: the notch in the far top corner is the power slider well")
view(OPEN, 152, 14, "view_stand_open.png", "back, stand swung out 35 degrees")
view(OPEN, 100, 6, "view_stand_side.png", "from the jack side, stand out")
view(["front", "board", "lcd", "battery", "controls"], 152, 18, "view_back_open.png", "back shell off")
view(ALL, -40, 18, "view_exploded.png", "exploded", scale=2.6,
     explode={"front": -70, "lcd": -40, "controls": -25, "board": 0, "battery": 30, "back": 75, "kickstand": 105})
print("ok")
