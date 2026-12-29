# Tulip 2 handheld case, second design: for the V0.2 board, 19 mm thick, round grips.
#   /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd case_v2.py
#   CASE_OUT=out_v2 freecadcmd render.py
# Writes out_v2/: STEP and STL of the three printed parts, three .3mf plates, and checks that
# nothing collides. case.py is the first design (24.5 mm, for the first sample board), which was
# printed and fitted; this one has NOT been printed. It is the starting point for a designer.
#
# Axes, as in case.py: z runs from the front face (z=0, the screen) to the back. x and y are the
# board's own, SEEN FROM THE BACK: x right and centred on the board, y up with 0 at the board's
# bottom edge. From the FRONT, +x is on your LEFT: jacks (x negative) on the right of the screen,
# USB-C on the left, the stick under the left thumb.
#
# WHERE THE NUMBERS COME FROM. Part positions and heights: Elecrow's V0.2 3D model of 2026-12-23,
# listed below in V02_PARTS. The screen opening and the glass-to-board depth: measured on the
# first printed case (README.md). The mounting holes: the Eurorack positions we asked for; the
# model could not be read for them. Everything under "case" is a design choice.
import os, math
import FreeCAD, Part, Mesh
from FreeCAD import Vector as V

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_v2")
os.makedirs(OUT, exist_ok=True)

# ---------------- main board, V0.2. X from the jack edge, Y up from the bottom edge, from the BACK
BW, BH, BT = 222.67, 130.47, 1.6
HOLES = [(2.99, 3.99), (219.69, 3.99), (2.99, 126.49), (219.69, 126.49)]   # 3.2 mm, ASKED FOR, not confirmed
LCD = (5.98, 216.68, 1.94, 128.54)        # LCD module and its glass, from the 2026-10-09 assembly
GLASS_T, GLUE_T, LCD_T, LCD_GAP = 1.5, 0.5, 5.0, 0.4   # MEASURED: glass front to board back is 9.0
LIT_M = (6.0, 6.0, 6.0, 9.0)              # MEASURED: glass edge to the picture: left, right, top, bottom
REVEAL, REVEAL_B = 0.5, 6.0               # opening is bigger than the picture: all round, and below (task bar)
WIN_DX = 2.0                              # MEASURED on the first print: the picture sits 2.0 toward +x
WIN_CH = 1.0                              # 45 degree chamfer on the opening's outside edge

JACK_Y = [22.4 + 11.0 * k for k in range(8)]
JACK_Z = 2.2                              # jack centre above the board's back face
USB_Y, USB_Z = [32.1, 53.2, 74.2, 95.1], 1.3
SD_Y = 115.2
SW_Y = 112.0                              # power slider. On V0.2 its lever points out of the side, 1.6 past the edge
I2C_X = [91.0, 111.5]                     # right-angle Grove jacks, open at the top edge
BTN_XY = [(172.15, 125.15), (183.55, 125.15)]   # BOOT and RESET

# Every part on the back of the V0.2 model that is taller than 2.2 mm: X0, X1, Y0, Y1, height in
# the model, height the case is built for, name. Where the two heights differ, the case counts on
# Elecrow fitting a lower part; the reason is in the name. The 32 thin 10.5 mm posts in the model
# are left out (we think they are test points with the wrong 3D model).
V02_PARTS = [(0.1, 19.6, y - 4.5, y + 4.5, 5.3, 5.3, "jack") for y in JACK_Y] + \
            [(214.7, 222.2, y - 4.5, y + 4.5, 3.3, 3.3, "USB-C") for y in USB_Y] + [
    (0.1, 14.6, 108.0, 122.4, 1.9, 1.9, "microSD"),
    (43.2, 56.4, 113.8, 130.4, 2.5, 2.5, "connector on the top edge"),
    (64.2, 70.1, 12.4, 22.8, 2.5, 2.5, "three small parts"),
    (85.0, 97.0, 119.5, 129.7, 5.2, 5.2, "I2C"), (105.5, 117.5, 119.5, 129.7, 5.2, 5.2, "I2C"),
    (87.5, 135.7, 8.5, 15.7, 9.1, 5.0, "GPIO header J7: Elecrow confirmed a 5 mm custom header"),
    (107.7, 115.7, 1.1, 6.1, 2.9, 2.9, "case connector"),
    (168.9, 175.4, 122.9, 127.4, 7.5, 4.5, "BOOT: Elecrow's report says 4.5 mm"),
    (180.3, 186.8, 122.9, 127.4, 7.5, 4.5, "RESET: Elecrow's report says 4.5 mm"),
    (175.5, 182.8, 83.2, 90.5, 7.7, 5.8, "7.3 mm square part: ASKED to be 5.8 or lower, no answer yet"),
    (182.7, 189.9, 83.1, 90.4, 7.7, 5.8, "7.3 mm square part: ASKED, no answer yet"),
    (206.3, 213.6, 62.7, 70.0, 7.7, 5.8, "7.3 mm square part: ASKED, no answer yet"),
    (188.0, 196.0, -0.8, 7.7, 5.6, 5.6, "battery connector J3"),
    (201.6, 211.6, 117.9, 128.5, 6.1, 6.0, "5V_EXT: Elecrow is sourcing a 6 mm part"),
    (215.1, 224.3, 107.4, 116.5, 3.5, 3.5, "power slider"),
]
LOW = 2.2                                 # everything else on the back is this tall or lower

# ---------------- case ----------------
WALL, GAP, TOP = 2.0, 0.5, 2.5            # side wall; board edge to wall; top wall
FRONT_T, FOAM, BACK_T = 1.5, 0.3, 1.8
CAV = 6.2                                 # board's back face to the inside of the back shell
CHIN, DROP, GW = 12.0, 46.0, 62.0         # below the board: between the grips; the grips; grip width
RC, RO, RI, RF = 8.0, 24.0, 18.0, 8.0     # plan radii: body top corners, grip outside, grip inside, chin
RCAV = 4.0                                # the cavity's top corners (the board's corners are R3)
EDGE_F, EDGE_B, EDGE_BI = 1.5, 3.0, 1.2   # edge rounds: front outside, back outside, back inside
BATT = (138.0, 85.0, 3.5)                 # the largest pouch that fits. No cell is chosen yet
BATT_XY, BATT_LIFT = (28.0, 26.0), 2.4    # its low corner on the board; its height above the board's back

# grips board (stick, four keys, CH32V003). PLACEHOLDER parts: none is chosen yet.
CPCB_T = 1.6
STICK_BODY, STICK_FOOT = 5.0, 16.0        # a low-profile thumbstick: body height and footprint
STICK_PROUD, STICK_CAP, STICK_HOLE = 6.0, 15.0, 18.0
KEY_PROUD, KEY_CAP, KEY_R = 1.8, 9.5, 10.0   # caps 9.5 across, in a diamond 20 across
KEY_HOLE = KEY_CAP + 0.6
CPCB_Z = FRONT_T + STICK_BODY + 0.3       # the board's front face: the stick's body just clears the front wall
CTRL_Y = -23.0

# kickstand: two legs and a bar, let into the outside of the back, flush when folded
ST_T, ST_W, ST_GAP = 3.0, 4.5, 0.3        # leg thickness and width; clearance in its groove
ST_X = (23.0, 171.5)                      # leg centres on the board (X). The only two strips with nothing tall
ST_HY, ST_FOOT = 116.5, -34.0             # hinge and foot (Y)
ST_BAR = (-9.0, -4.5)                     # the bar, across the chin
ST_HEAD, ST_BARREL, ST_PIN = 9.0, 4.0, 2.0   # hinge end of a leg: width, barrel diameter, pin
ST_FLOOR, ST_WALL = 0.8, 0.8              # plastic under and beside the grooves

# ---------------- derived ----------------
Z_GLASS = FRONT_T + FOAM
Z_PF = Z_GLASS + GLASS_T + GLUE_T + LCD_T + LCD_GAP      # main board, front face
Z_PB = Z_PF + BT                                         # main board, back face = the parting line
Z_CEIL = Z_PB + CAV
DEPTH = Z_CEIL + BACK_T
XO = BW / 2 + GAP + WALL
YT = BH + GAP + TOP
XG = XO - GW / 2
STICK_X, KEYS_X = XG, -XG
GRIP_SCREW = [(-(XO - 11.0), -DROP + 12.0), (XO - 11.0, -DROP + 12.0)]
CPCB_BOSS = [(-(XO - 8.0), -8.0), (XO - 8.0, -8.0), (-30.0, -5.25), (30.0, -5.25),
             (-(XO - GW + 8.0), -DROP + 16.0), (XO - GW + 8.0, -DROP + 16.0)]


def bx(X):
    return X - BW / 2


def box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(abs(x1 - x0), y1 - y0, z1 - z0, V(min(x0, x1), y0, z0))


def cyl(x, y, d, z0, z1):
    return Part.makeCylinder(d / 2.0, z1 - z0, V(x, y, z0), V(0, 0, 1))


def xcyl(x0, x1, y, z, d):
    return Part.makeCylinder(d / 2.0, x1 - x0, V(x0, y, z), V(1, 0, 0))


def fuse(shapes):
    s = shapes[0]
    for o in shapes[1:]:
        s = s.fuse(o)
    return s.removeSplitter()


def rwire(pts, radii, z):
    """A closed wire through right-angle corners `pts`, each rounded with its own radius."""
    n, tang, edges = len(pts), [], []
    for i in range(n):
        c, p, q = V(pts[i][0], pts[i][1], z), V(pts[i - 1][0], pts[i - 1][1], z), V(pts[(i + 1) % n][0], pts[(i + 1) % n][1], z)
        u, v = p - c, q - c
        u.normalize(); v.normalize()
        w = u + v
        w.normalize()
        ctr = c + (u + v) * radii[i]
        tang.append((c + u * radii[i], ctr - w * radii[i], c + v * radii[i]))
    for i in range(n):
        a, mid, b = tang[i]
        edges.append(Part.Arc(a, mid, b).toShape())
        nxt = tang[(i + 1) % n][0]
        if (nxt - b).Length > 1e-6:
            edges.append(Part.makeLine(b, nxt))
    return Part.Wire(edges)


def owire(d, z, dt=None, rtop=None):
    """The case's outline (body, chin, two grips) moved `d` inward (`dt` at the top edge)."""
    dt = d if dt is None else dt
    xo, yt, yb, yc, xg = XO - d, YT - dt, -DROP + d, -CHIN + d, XO - GW + d
    rc = max((RC - d) if rtop is None else rtop, 0.4)
    pts = [(-xo, yt), (-xo, yb), (-xg, yb), (-xg, yc), (xg, yc), (xg, yb), (xo, yb), (xo, yt)]
    return rwire(pts, [rc, RO - d, RI - d, RF + d, RF + d, RI - d, RO - d, rc], z)


def rounded_solid(d, dt, z0, z1, rf, rb, rtop=None, n=8):
    """The outline extruded from z0 to z1, its front edge rounded by rf and its back edge by rb."""
    secs = []
    for k in range(n + 1) if rf > 0 else [n]:
        t = math.radians(90.0 * k / n)
        i = rf * (1 - math.sin(t))
        secs.append(owire(d + i, z0 + rf * (1 - math.cos(t)), dt + i, None if rtop is None else rtop - i))
    for k in range(n + 1) if rb > 0 else [n]:
        t = math.radians(90.0 * k / n)
        i = rb * (1 - math.cos(t))
        secs.append(owire(d + i, z1 - rb + rb * math.sin(t), dt + i, None if rtop is None else rtop - i))
    return Part.makeLoft(secs, True, True)


# ---------------- the shell, as one piece, then split at the board's back face ----------------
outer = rounded_solid(0, 0, 0, DEPTH, EDGE_F, EDGE_B)
cavity = rounded_solid(WALL, TOP, FRONT_T, Z_CEIL, 0, EDGE_BI, rtop=RCAV)
body = outer.cut(cavity)
front = body.common(box(-400, 400, -400, 400, -1, Z_PB))
back = body.common(box(-400, 400, -400, 400, Z_PB, DEPTH + 1))

# --- front shell ---
WIN = (LCD[1] - LCD[0] - LIT_M[0] - LIT_M[1] + 2 * REVEAL, LCD[3] - LCD[2] - LIT_M[2] - LIT_M[3] + 2 * REVEAL)
lcd_cx, lcd_cy = bx((LCD[0] + LCD[1]) / 2) + WIN_DX, (LCD[2] + LCD[3]) / 2 + (LIT_M[3] - LIT_M[2]) / 2
wx0, wx1 = lcd_cx - WIN[0] / 2, lcd_cx + WIN[0] / 2
wy0, wy1 = lcd_cy - WIN[1] / 2 - (REVEAL_B - REVEAL), lcd_cy + WIN[1] / 2
front = front.cut(box(wx0, wx1, wy0, wy1, -1, FRONT_T + 1))
def _rect(g, z):
    return Part.makePolygon([V(x, y, z) for x, y in ((wx0 - g, wy0 - g), (wx1 + g, wy0 - g), (wx1 + g, wy1 + g),
                                                     (wx0 - g, wy1 + g), (wx0 - g, wy0 - g))])
front = front.cut(Part.makeLoft([_rect(WIN_CH + 0.05, -0.05), _rect(0, WIN_CH)], True))
print(f"screen opening: {wx1 - wx0:.1f} x {wy1 - wy0:.1f}")
add, holes = [], []
for X, Y in HOLES:                               # the board sits on these; the case screws thread into them
    add.append(cyl(bx(X), Y, 5.6, FRONT_T - 0.1, Z_PF))
    holes.append(cyl(bx(X), Y, 2.5, FRONT_T + 1.0, Z_PF + 1))
for x, y in GRIP_SCREW:
    add.append(cyl(x, y, 7.0, FRONT_T - 0.1, Z_PB))
    holes.append(cyl(x, y, 2.5, FRONT_T + 1.0, Z_PB + 1))
for x, y in CPCB_BOSS:                           # M2 self-tappers hold the grips board
    add.append(cyl(x, y, 4.5, FRONT_T - 0.1, CPCB_Z))
    holes.append(cyl(x, y, 1.7, FRONT_T + 0.8, CPCB_Z + 1))
front = fuse([front] + add)
for h in holes:
    front = front.cut(h)
front = front.cut(cyl(STICK_X, CTRL_Y, STICK_HOLE, -1, FRONT_T + 1))
KEYS = {"top": (KEYS_X, CTRL_Y + KEY_R), "right": (KEYS_X - KEY_R, CTRL_Y),
        "bottom": (KEYS_X, CTRL_Y - KEY_R), "left": (KEYS_X + KEY_R, CTRL_Y)}   # as seen from the front
for x, y in KEYS.values():
    front = front.cut(cyl(x, y, KEY_HOLE, -1, FRONT_T + 1))

# --- back shell: posts, holes, battery pocket ---
add = [cyl(bx(X), Y, 6.0, Z_PB, Z_CEIL + 0.1) for X, Y in HOLES]            # press the board onto the front bosses
add += [cyl(x, y, 7.0, Z_PB, Z_CEIL + 0.1) for x, y in GRIP_SCREW]
# the battery pocket: four ribs that hang from the back shell to just over the low parts
bx0, bx1, by0, by1 = bx(BATT_XY[0]), bx(BATT_XY[0] + BATT[0]), BATT_XY[1], BATT_XY[1] + BATT[1]
RIB, RIB_GAP, RIB_Z = 1.2, 0.4, Z_PB + LOW + 0.4
ribs = [box(bx0 - RIB_GAP - RIB, bx0 - RIB_GAP, by0 + 10, by1 - 10, RIB_Z, Z_CEIL + 0.1),
        box(bx1 + RIB_GAP, bx1 + RIB_GAP + RIB, by0 + 22, by1 - 10, RIB_Z, Z_CEIL + 0.1),    # short: the wires leave under it
        box(bx0 + 20, bx1 - 20, by1 + RIB_GAP, by1 + RIB_GAP + RIB, RIB_Z, Z_CEIL + 0.1),
        box(bx0 + 20, bx1 - 40, by0 - RIB_GAP - RIB, by0 - RIB_GAP, RIB_Z, Z_CEIL + 0.1)]
back = fuse([back] + add + ribs)
for x, y in [(bx(X), Y) for X, Y in HOLES] + GRIP_SCREW:
    back = back.cut(cyl(x, y, 3.4, Z_PB - 1, DEPTH + 1))
    back = back.cut(Part.makeCone(1.7, 3.3, 1.7, V(x, y, DEPTH - 1.7), V(0, 0, 1)))      # countersink
for X, Y in BTN_XY:
    back = back.cut(cyl(bx(X), Y, 2.2, Z_CEIL - 1, DEPTH + 1))                           # paper-clip holes
back = back.cut(box(bx(201.1), bx(212.1), 117.4, 129.0, Z_CEIL - 0.1, Z_CEIL + 0.5))     # relief over 5V_EXT

# --- openings in the side walls. They cross the parting line, so the board drops straight in ---
JW = (-XO - 1, -XO + WALL + 1.0)                 # the wall at the jacks
UW = (XO - WALL - 1.0, XO + 1)                   # the wall at USB-C
cuts = [
    # one window for the jack row: a plug's body is wider than the jack pitch leaves wall for
    box(JW[0], JW[1], JACK_Y[0] - 5.5, JACK_Y[-1] + 5.5, Z_PB + JACK_Z - 4.6, Z_PB + JACK_Z + 4.6),
    box(JW[0], JW[1], SD_Y - 8.0, SD_Y + 8.0, Z_PB - 1.5, Z_PB + 3.0),                   # microSD
    box(-XO - 1, -XO + 1.0, SD_Y - 11.0, SD_Y + 11.0, Z_PB - 3.0, Z_PB + 4.5),           # ...and a scoop for a fingernail
    # the power slider: its lever comes out sideways. A scoop thins the wall to 0.6 so the lever
    # stands 0.5 proud of the scoop's floor. A longer lever would be better; we asked for one.
    box(UW[0], UW[1], SW_Y - 6.1, SW_Y + 6.1, Z_PB - 0.5, Z_PB + 4.3),
    box(XO - 1.4, XO + 1, SW_Y - 11.0, SW_Y + 11.0, Z_PB - 3.0, Z_PB + 6.0),
]
cuts += [box(UW[0], UW[1], y - 6.5, y + 6.5, Z_PB + USB_Z - 3.75, Z_PB + USB_Z + 3.75) for y in USB_Y]
cuts += [box(bx(X) - 7.5, bx(X) + 7.5, YT - TOP - 1.0, YT + 1, Z_PB - 0.3, Z_PB + 6.0) for X in I2C_X]
for c in cuts:
    front = front.cut(c)
    back = back.cut(c)

# --- the kickstand's grooves. Each is a tub that hangs into the case, then is hollowed from outside
ST_AX = DEPTH - ST_BARREL / 2 - 0.2              # hinge axis: the barrel sits 0.2 under the back face
z_leg = DEPTH - ST_T - ST_GAP                    # floor of the leg and bar grooves
z_hinge = ST_AX - ST_BARREL / 2 - ST_GAP         # floor of the two hinge pockets
z_pin = ST_AX - ST_PIN / 2 - 0.15                # floor of the channel a hinge pin slides in from
lx = [bx(X) for X in ST_X]
hw, hh = ST_W / 2 + ST_GAP, ST_HEAD / 2 + ST_GAP
LUG = 2.5                                        # plastic each side of a hinge pocket, for the pin to bear in
pockets = [(lx[0], lx[1], ST_BAR[0] - ST_GAP, ST_BAR[1] + ST_GAP, z_leg, ST_WALL),          # the bar
           (18.0, 38.0, ST_BAR[1], 2.0, z_leg, ST_WALL)]                                    # a finger notch over it
pins = []
for x, inb in ((lx[0], 1), (lx[1], -1)):         # inb: which way is the middle of the case
    pockets.append((x - hw, x + hw, ST_FOOT - ST_GAP, ST_HY - 3.0, z_leg, ST_WALL))         # a leg
    pockets.append((x - hh, x + hh, ST_HY - 3.0, ST_HY + 3.0, z_hinge, LUG))                # its hinge
    c0 = x + inb * (hh + LUG)                                                               # the pin's channel
    pockets.append((min(c0, c0 + inb * 16.5), max(c0, c0 + inb * 16.5), ST_HY - 1.15, ST_HY + 1.15, z_pin, ST_WALL))
    pins.append(xcyl(min(x - inb * (hh + 2.0), c0), max(x - inb * (hh + 2.0), c0), ST_HY, ST_AX, ST_PIN + 0.1))
back = fuse([back] + [box(x0 - w, x1 + w, y0 - w, y1 + w, zf - ST_FLOOR, DEPTH - 0.5) for x0, x1, y0, y1, zf, w in pockets])
for x0, x1, y0, y1, zf, w in pockets:
    back = back.cut(box(x0, x1, y0, y1, zf, DEPTH + 1))
for p in pins:
    back = back.cut(p)

# the stand itself, folded away
kick = [box(lx[0], lx[1], ST_BAR[0], ST_BAR[1], DEPTH - ST_T, DEPTH)]
for x in lx:
    kick.append(box(x - ST_W / 2, x + ST_W / 2, ST_FOOT, ST_HY - 2.0, DEPTH - ST_T, DEPTH))
    kick.append(box(x - ST_HEAD / 2, x + ST_HEAD / 2, ST_HY - 2.6, ST_HY, DEPTH - ST_T, DEPTH))
    kick.append(xcyl(x - ST_HEAD / 2, x + ST_HEAD / 2, ST_HY, ST_AX, ST_BARREL))
kick = fuse(kick)
for x in lx:
    kick = kick.cut(xcyl(x - ST_HEAD / 2 - 1, x + ST_HEAD / 2 + 1, ST_HY, ST_AX, ST_PIN + 0.2))

# ---------------- what goes inside (for the collision check and the pictures) ----------------
def bbox(X0, X1, Y0, Y1, h0, h1):                # a part on the board's back face, in board coords
    return box(bx(X0), bx(X1), Y0, Y1, Z_PB + h0, Z_PB + h1)

pcb = box(-BW / 2 + 3, BW / 2 - 3, 0, BH, Z_PF, Z_PB).fuse(box(-BW / 2, BW / 2, 3, BH - 3, Z_PF, Z_PB))
for X, Y in ((3, 3), (BW - 3, 3), (3, BH - 3), (BW - 3, BH - 3)):
    pcb = pcb.fuse(cyl(bx(X), Y, 6.0, Z_PF, Z_PB))
pcb = pcb.removeSplitter()
low = pcb.copy()                                 # a blanket the shape of the board: all the low parts
low.translate(V(0, 0, BT)); low = low.common(box(-400, 400, -400, 400, Z_PB, Z_PB + LOW))
for X, Y in HOLES:
    pcb = pcb.cut(cyl(bx(X), Y, 3.2, Z_PF - 1, Z_PB + 1))
    low = low.cut(cyl(bx(X), Y, 7.0, Z_PB - 1, Z_PB + LOW + 1))                  # nothing can sit at a screw
board = fuse([pcb, low] + [bbox(p[0], p[1], p[2], p[3], 0, p[5]) for p in V02_PARTS])
lcd = fuse([box(bx(LCD[0]), bx(LCD[1]), LCD[2], LCD[3], Z_GLASS, Z_GLASS + GLASS_T),
            box(bx(LCD[0]), bx(LCD[1]), LCD[2], LCD[3], Z_GLASS + GLASS_T + GLUE_T, Z_PF - LCD_GAP)])
battery = box(bx0, bx1, by0, by1, Z_PB + BATT_LIFT, Z_PB + BATT_LIFT + BATT[2])

# grips board: under the main board's bottom edge and into both grips, 1 mm inside the walls
e = WALL + 1.0
_xo, _yb, _xg, _yc, _yt = XO - e, -DROP + e, XO - GW + e, -CHIN + e, -1.5
CPCB_PTS = [(-_xo, _yt), (-_xo, _yb), (-_xg, _yb), (-_xg, _yc), (_xg, _yc), (_xg, _yb), (_xo, _yb), (_xo, _yt)]
cpcb = Part.Face(rwire(CPCB_PTS, [1.0, RO - e, RI - e, RF + e, RF + e, RI - e, RO - e, 1.0], CPCB_Z)).extrude(V(0, 0, CPCB_T))
for x, y in GRIP_SCREW:
    cpcb = cpcb.cut(cyl(x, y, 8.0, 0, DEPTH))
for x, y in CPCB_BOSS:
    cpcb = cpcb.cut(cyl(x, y, 2.3, 0, DEPTH))
stick = fuse([box(STICK_X - STICK_FOOT / 2, STICK_X + STICK_FOOT / 2, CTRL_Y - STICK_FOOT / 2, CTRL_Y + STICK_FOOT / 2,
                  CPCB_Z - STICK_BODY, CPCB_Z),
              cyl(STICK_X, CTRL_Y, 4.0, -STICK_PROUD + 2.0, CPCB_Z - STICK_BODY),
              cyl(STICK_X, CTRL_Y, STICK_CAP, -STICK_PROUD, -STICK_PROUD + 3.0)])
keys = fuse([fuse([box(x - 3, x + 3, y - 3, y + 3, CPCB_Z - 4.3, CPCB_Z),
                   cyl(x, y, KEY_CAP, -KEY_PROUD, CPCB_Z - 4.3)]) for x, y in KEYS.values()])
controls = fuse([cpcb, stick, keys])

# ---------------- checks ----------------
solid = {"front": front, "back": back}
stand = {"board": board, "lcd": lcd, "battery": battery, "controls": controls, "kickstand": kick}
problems = 0
for pname, p in stand.items():
    for sname, s in solid.items():
        v = p.common(s).Volume
        if v > 1.0:
            problems += 1
            print(f"COLLIDE {pname} with {sname}: {v:.1f} mm3")
            for q in p.common(s).Solids:
                b = q.BoundBox
                print(f"   at board X {b.XMin + BW / 2:.1f}..{b.XMax + BW / 2:.1f}, Y {b.YMin:.1f}..{b.YMax:.1f}, "
                      f"{b.ZMin - Z_PB:.1f}..{b.ZMax - Z_PB:.1f} above the board")
names = list(stand)
for i in range(len(names)):
    for j in range(i + 1, len(names)):
        v = stand[names[i]].common(stand[names[j]]).Volume
        if v > 1.0:
            problems += 1
            print(f"COLLIDE {names[i]} with {names[j]}: {v:.1f} mm3")
v = front.common(back).Volume
if v > 1.0:
    problems += 1
    print(f"COLLIDE front with back: {v:.1f} mm3")
print("collisions:", problems)
for p in V02_PARTS:
    if p[4] != p[5]:
        print(f"ASSUMED LOWER: {p[4]} mm in the V0.2 model, case built for {p[5]}: {p[6]}")
bb = outer.BoundBox
print(f"outside: {bb.XLength:.1f} wide x {bb.YLength:.1f} tall x {DEPTH:.1f} deep")
print(f"volumes (cm3): front {front.Volume / 1000:.1f}, back {back.Volume / 1000:.1f}, stand {kick.Volume / 1000:.1f}")
print(f"battery to back shell: {Z_CEIL - (Z_PB + BATT_LIFT + BATT[2]):.1f} mm; under the leg grooves: "
      f"{z_leg - ST_FLOOR - Z_PB:.1f} mm above the board; under the hinges: {z_hinge - ST_FLOOR - Z_PB:.1f} mm")
print(f"case screws: M3 x {DEPTH - Z_PF + 5:.0f} countersunk (corners), M3 x {DEPTH - Z_PB + 5:.0f} (grips)")
_L, _h = ST_HY - ST_FOOT, ST_HY + DROP
print(f"kickstand: legs {_L:.1f} mm, hinge {_h:.1f} mm up the back; steepest screen angle "
      f"{math.degrees(math.asin(_L / _h)):.0f} degrees from the table")

# ---------------- export ----------------
def export(name, s):
    s.exportStep(os.path.join(OUT, name + ".step"))
    Mesh.Mesh(s.tessellate(0.05)).write(os.path.join(OUT, name + ".stl"))

def bedded(s, flip):
    q = s.copy()
    if flip:
        q.rotate(V(0, 0, 0), V(0, 1, 0), 180)    # the outside face down
    b = q.BoundBox
    q.translate(V(-b.XMin, -b.YMin, -b.ZMin))
    return q

front_p, back_p, kick_p = bedded(front, False), bedded(back, True), bedded(kick, True)
for name, s in (("tulip2_case_v2_front", front_p), ("tulip2_case_v2_back", back_p), ("tulip2_case_v2_stand", kick_p)):
    export(name, s)
    m = Mesh.Mesh(); q = s.copy(); q.translate(V(10, 10, 0)); m.addMesh(Mesh.Mesh(q.tessellate(0.05)))
    m.write(os.path.join(OUT, name.replace("v2_", "v2_plate_") + ".3mf"))
asm = dict(solid); asm.update(stand)
asm_step = Part.makeCompound([front, back, kick, board, lcd, battery, controls])
asm_step.exportStep(os.path.join(OUT, "tulip2_case_v2_assembly.step"))
ko = kick.copy(); ko.rotate(V(0, ST_HY, ST_AX), V(1, 0, 0), -35)
asm["kickstand_open"] = ko
for k, s in asm.items():
    Mesh.Mesh(s.tessellate(0.2)).write(os.path.join(OUT, "asm_" + k + ".stl"))
print(f"print size: {front_p.BoundBox.XLength:.0f} x {front_p.BoundBox.YLength:.0f} mm")
print("done")
