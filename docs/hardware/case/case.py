# Tulip 2 handheld case, parametric, first draft. Run headless with FreeCAD:
#   /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd case.py
# Writes out/*.stl, *.step and two .3mf print plates, and checks that nothing collides.
#
# Axes: z runs from the front face (z=0, the screen) to the back. x and y are the board's own,
# SEEN FROM THE BACK with the components facing you, as in the photo: x right and centred on the
# board, y up with 0 at the board's bottom edge. So from the FRONT, +x is on your LEFT: the jacks
# (x negative) are on the right of the screen, USB-C on the left, the stick under your left thumb.
#
# The parts: a FRONT shell (bezel, side walls up to the back of the main board, the faces of the
# two grips) and a BACK shell (the tub over the components and battery). The main board drops
# face-down into the front shell; six countersunk M3 screws go through the back shell, four of
# them through the board's corner holes, into bosses in the front shell. A second small board
# (the "case PCB": stick, four keys, CH32V003) sits in the chin and grips under the main board.
#
# WHERE THE NUMBERS COME FROM. Board outline, holes, LCD, top and bottom edge connectors:
# Elecrow's STEP models (measure.py). The parts along the two SIDE edges moved after the last
# STEP we have, so those are read off a photo of the sample and are good to about 1 mm:
# those marked MEASURED were then checked with calipers on the sample; PHOTO ones were not.
import os
import FreeCAD, Part, Mesh
from FreeCAD import Vector as V

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
os.makedirs(OUT, exist_ok=True)

# ---------------- main board (mm). X, Y here are BOARD coordinates seen from the BACK ----------
# (component side up, as in the photo): X right from the jack edge, Y up from the bottom edge.
BW, BH, BT = 222.67, 130.47, 1.6
CORNER_HOLES = [(2.99, 2.99), (219.69, 2.99), (2.99, 127.49), (219.69, 127.49)]   # 3.2 mm
BOTTOM_HOLES = [(40.08, 5.04), (182.57, 5.04)]                                    # 4.0 mm, measured
LCD = (5.98, 216.68, 1.94, 128.54)        # LCD module and its glass, X0 X1 Y0 Y1
GLASS_T, GLUE_T, LCD_T, LCD_GAP = 1.5, 0.5, 5.0, 0.4   # glass, adhesive, module, gap to the board.
# MEASURED: glass front to the board's back face is 9.0 (the STEP says 9.6); the gap takes the difference
LIT_M = (6.0, 6.0, 6.0, 9.0)              # MEASURED: glass edge to the lit area: left, right, top, bottom.
# With the STEP's 210.7 x 126.5 glass that is a 198.7 x 111.5 picture, which is a 9" 16:9 panel.
REVEAL = 0.5                              # the bezel opening is this much bigger than the picture, all round
REVEAL_B = 6.0                            # ...except below it: room for a fingertip on the task bar
WIN_CH = 1.4                              # 45 degree chamfer on the opening's outside edge (the wall is 2.0)
WIN = (LCD[1] - LCD[0] - LIT_M[0] - LIT_M[1] + 2 * REVEAL, LCD[3] - LCD[2] - LIT_M[2] - LIT_M[3] + 2 * REVEAL)
WIN_DY = (LIT_M[3] - LIT_M[2]) / 2        # the opening's centre sits this far above the glass's centre
WIN_DX = 2.0                              # MEASURED on the first print: 2.5 mm of unlit border showed on the right
                                          # seen from the front, 0.5 of it the reveal. So the picture sits 2.0 to the left (+x here)
TALLEST = 9.3                             # tallest part on the back (2.54 mm headers)

JACK_Y = [21.5 + (99.0 - 21.5) / 7 * k for k in range(8)]   # MEASURED 12-11: 21.5 .. 99.0, eight jacks on the X=0 edge
JACK_Z = 2.2                              # jack centre above the board's back face
SD_Y = 115.0                              # MEASURED. microSD, opens on the X=0 edge
USB_Y = [31.5 + (94.0 - 31.5) / 3 * k for k in range(4)]    # MEASURED: 31.5 .. 94.0. USB-C on the X=BW edge
USB_Z = 1.3
SW_Y, SW_TOP = 112.0, 6.0                 # MEASURED. power slider near the X=BW edge. Its lever points
                                          # straight up from the board and ends 6.0 above the back face
SW_X = BW - 4.7                           # its centre, from the STEP
SW_BODY = 3.5                             # MEASURED: height of the switch body under the lever
I2C_X = [91.0, 112.9]                     # the two I2C jacks on the top edge
BTN_XY = [(172.0, BH - 5.0), (184.0, BH - 5.0)]   # MEASURED. BOOT and RESET, reached through pinholes
BTN_H = 7.6

# ---------------- case ----------------
T = 2.5            # side wall
G = 0.6            # gap from the board edge to the wall
R = 6.5            # outside corner radius (the cavity's is R-T, and must clear the board's 3 mm corners)
FRONT_T = 2.0      # bezel thickness in front of the glass
GASKET = 0.3       # foam between bezel and glass
BACK_T = 2.2
CHIN = 20.0        # how far the case goes below the main board, between the grips
GRIP_D = 58.0      # how far the grips hang below the main board
GRIP_W = 64.0
BATT = (95.0, 62.0, 8.0)                  # the pouch. PLACEHOLDER until a cell is chosen
BATT_C = (111.3, 65.0)                    # its centre on the board
BATT_LIFT = 2.6                           # above the board's back face (clears the low parts)

# case PCB and controls: the NULLLAB mini-joystick module's own parts, measured off its 3D model.
# A PS2-style thumbstick (through-hole) and four 12 x 12 x 7.3 mm tact switches with round caps.
CPCB_T = 1.6
KEY_TOP, KEY_CAP = 12.2, 13.9             # cap's top above the PCB, and its diameter
STICK_BODY, STICK_TOP, STICK_CAP = 10.7, 21.0, 18.3   # body and cap top above the PCB; cap diameter
KEY_PROUD = 2.0                           # how far the key caps stand out of the front face
CPCB_Z = KEY_TOP - KEY_PROUD              # the PCB's front face. The stick then stands 10.8 proud
STICK_HOLE = 21.0
KEY_HOLE, KEY_R = KEY_CAP + 0.7, 12.25    # hole diameter, and the diamond's radius (the module's)
CTRL_Y = -27.0                            # centre of the stick and of the key diamond

# kickstand: a U-shaped frame let into the back. Two legs run down the grip columns, where nothing
# tall sits behind the board, and a bar across the chin joins them. It turns on two M3 screws.
ST_T, ST_W, ST_GAP = 4.0, 14.0, 0.4       # leg thickness and width; clearance round it in its pocket
ST_X = 84.0                               # each leg's centre, either side of the middle
ST_HY = 108.0                             # hinge height: above the last jack, below the microSD
ST_FOOT = -GRIP_D + 6.0                   # where the legs end, 6 mm up from the bottom of the grips
ST_BAR = (-16.0, -6.0)                    # the cross bar, in the chin
ST_BARREL, ST_AX_IN = 6.5, 4.5            # hinge barrel diameter; the axis is this far under the back face
ST_FLOOR = 1.0                            # plastic left under the pockets

# ---------------- derived ----------------
Z_GLASS = FRONT_T + GASKET
Z_PF = Z_GLASS + GLASS_T + GLUE_T + LCD_T + LCD_GAP      # main board, front face
Z_PB = Z_PF + BT                                         # main board, back face = the parting line
Z_CEIL = max(Z_PB + TALLEST + 0.7, Z_PB + BATT_LIFT + BATT[2] + 0.4)
DEPTH = Z_CEIL + BACK_T
XO = BW / 2 + G + T                                      # outside half width
YT = BH + G + T                                          # outside top
XG = XO - GRIP_W / 2                                     # grip centre
STICK_X, KEYS_X = XG, -XG                                 # left and right grip, seen from the front
GRIP_SCREW = [(-(XO - 9.0), -GRIP_D + 9.0), (XO - 9.0, -GRIP_D + 9.0)]   # outer bottom corner of each grip
CPCB_BOSS = [(-(XO - 8.0), -6.5), (XO - 8.0, -6.5), (-40.0, -9.0), (40.0, -9.0)]
# the case PCB's outline: 1 mm inside the walls, under the main board. Sharp corners here;
# gen_pcb.py rounds them
_xi, _xg = XO - T - 1.0, XO - GRIP_W + T + 1.0
_yb, _yc, _yt = -GRIP_D + T + 1.0, -CHIN + T + 1.0, -1.5
CPCB_PTS = [(-_xi, _yt), (-_xi, _yb), (-_xg, _yb), (-_xg, _yc), (_xg, _yc), (_xg, _yb), (_xi, _yb), (_xi, _yt)]


def bx(X):                 # board X (from the jack edge) -> case x (centred)
    return X - BW / 2


def box(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(abs(x1 - x0), y1 - y0, z1 - z0, V(min(x0, x1), y0, z0))


def cyl(x, y, d, z0, z1):
    return Part.makeCylinder(d / 2.0, z1 - z0, V(x, y, z0), V(0, 0, 1))


def fuse(shapes):
    s = shapes[0]
    for o in shapes[1:]:
        s = s.fuse(o)
    return s.removeSplitter()


def outline(off):
    """The case's front-view outline as a face: body, chin and two grips, grown by `off` from a
    skeleton that sits R inside the outside. Growing by R gives the outside, by R-T the cavity."""
    p = [(-XO + R, YT - R), (-XO + R, -GRIP_D + R), (-XO + GRIP_W - R, -GRIP_D + R),
         (-XO + GRIP_W - R, -CHIN + R), (XO - GRIP_W + R, -CHIN + R), (XO - GRIP_W + R, -GRIP_D + R),
         (XO - R, -GRIP_D + R), (XO - R, YT - R)]
    w = Part.makePolygon([V(x, y, 0) for x, y in p + p[:1]])
    f = Part.Face(w)
    return f.makeOffset2D(off, join=0) if off else f


def slab(off, z0, z1):
    f = outline(off)
    f.translate(V(0, 0, z0))
    return f.extrude(V(0, 0, z1 - z0))


# ---------------- the shell, as one piece, then split ----------------
outer = slab(R, 0, DEPTH)
cavity = slab(R - T, FRONT_T, Z_CEIL)
body = outer.cut(cavity)

front = body.common(box(-400, 400, -400, 400, -1, Z_PB))
back = body.common(box(-400, 400, -400, 400, Z_PB, DEPTH + 1))

# --- front shell ---
lcd_cx, lcd_cy = bx((LCD[0] + LCD[1]) / 2) + WIN_DX, (LCD[2] + LCD[3]) / 2 + WIN_DY
# the opening. Below the picture it is REVEAL_B bigger, not REVEAL: with the wall right at the
# picture's edge a fingertip could not reach the task bar. The glass has 9 mm of black border there,
# so the wall still laps 3 mm of glass. And the opening's outside edge is chamfered all round.
wx0, wx1 = lcd_cx - WIN[0] / 2, lcd_cx + WIN[0] / 2
wy0, wy1 = lcd_cy - WIN[1] / 2 - (REVEAL_B - REVEAL), lcd_cy + WIN[1] / 2
front = front.cut(box(wx0, wx1, wy0, wy1, -1, FRONT_T + 1))
def _rect(g, z):
    return Part.makePolygon([V(x, y, z) for x, y in ((wx0 - g, wy0 - g), (wx1 + g, wy0 - g), (wx1 + g, wy1 + g),
                                                     (wx0 - g, wy1 + g), (wx0 - g, wy0 - g))])
front = front.cut(Part.makeLoft([_rect(WIN_CH + 0.05, -0.05), _rect(0, WIN_CH)], True))
print(f"screen opening: {wx1 - wx0:.1f} x {wy1 - wy0:.1f}, {REVEAL_B:.1f} below the picture, "
      f"wall laps {LIT_M[3] - REVEAL_B:.1f} mm of glass at the bottom; {WIN_CH} mm chamfer")
add, holes = [], []
for X, Y in CORNER_HOLES:                       # the board sits on these; the case screws thread into them
    add.append(cyl(bx(X), Y, 5.6, FRONT_T - 0.1, Z_PF))
    holes.append(cyl(bx(X), Y, 2.5, FRONT_T + 1.0, Z_PF + 1))
for x, y in GRIP_SCREW:
    add.append(cyl(x, y, 7.0, FRONT_T - 0.1, Z_PB))
    holes.append(cyl(x, y, 2.5, FRONT_T + 1.0, Z_PB + 1))
for x, y in CPCB_BOSS:                          # M2.5 self-tappers hold the case PCB
    add.append(cyl(x, y, 5.5, FRONT_T - 0.1, CPCB_Z))
    holes.append(cyl(x, y, 2.1, FRONT_T + 1.0, CPCB_Z + 1))
front = fuse([front] + add)
for h in holes:
    front = front.cut(h)
front = front.cut(cyl(STICK_X, CTRL_Y, STICK_HOLE, -1, FRONT_T + 1))
# seen from the front: A at the top, B on the right, C at the bottom, D on the left, as on the module
KEYS = {"A": (KEYS_X, CTRL_Y + KEY_R), "B": (KEYS_X - KEY_R, CTRL_Y),
        "C": (KEYS_X, CTRL_Y - KEY_R), "D": (KEYS_X + KEY_R, CTRL_Y)}
for x, y in KEYS.values():
    front = front.cut(cyl(x, y, KEY_HOLE, -1, FRONT_T + 1))

# --- back shell ---
add, holes = [], []
for X, Y in CORNER_HOLES:                       # posts that press the board onto the front bosses
    add.append(cyl(bx(X), Y, 6.4, Z_PB, Z_CEIL + 0.1))
for x, y in GRIP_SCREW:
    add.append(cyl(x, y, 7.5, Z_PB, Z_CEIL + 0.1))
for X, Y in BOTTOM_HOLES:                       # two more posts, each with a pin into the board's hole
    add.append(cyl(bx(X), Y, 6.0, Z_PB, Z_CEIL + 0.1))
    add.append(cyl(bx(X), Y, 3.7, Z_PB - 1.2, Z_PB + 0.1))
back = fuse([back] + add)
for x, y in [(bx(X), Y) for X, Y in CORNER_HOLES] + GRIP_SCREW:
    back = back.cut(cyl(x, y, 3.4, Z_PB - 1, DEPTH + 1))
    back = back.cut(Part.makeCone(1.7, 3.3, 1.7, V(x, y, DEPTH - 1.7), V(0, 0, 1)))   # countersink
for X, Y in BTN_XY:
    back = back.cut(cyl(bx(X), Y, 2.2, Z_CEIL - 1, DEPTH + 1))
# the microSD socket sits right under one corner post: relieve the post around it
back = back.cut(box(bx(-1.0), bx(15.0), SD_Y - 7.7, SD_Y + 7.7, Z_PB - 1, Z_PB + 2.6))

# --- openings in the side walls (they cross the parting line, so the board drops straight in) ---
JACK_WALL = (-XO - 1, -XO + T + 1.5)            # the wall at board X=0: jacks and microSD
USB_WALL = (XO - T - 1.5, XO + 1)               # the wall at board X=BW: USB-C and power
cuts = [
    # one window for the whole jack row: a plug's body is wider than the jack pitch leaves wall for
    box(JACK_WALL[0], JACK_WALL[1], JACK_Y[0] - 6.0, JACK_Y[-1] + 6.0, Z_PB + JACK_Z - 5.0, Z_PB + JACK_Z + 5.0),
    box(JACK_WALL[0], JACK_WALL[1], SD_Y - 8.0, SD_Y + 8.0, Z_PB - 1.5, Z_PB + 4.0),
]
for y in USB_Y:
    cuts.append(box(USB_WALL[0], USB_WALL[1], y - 6.5, y + 6.5, Z_PB + USB_Z - 3.75, Z_PB + USB_Z + 3.75))
for X in I2C_X:
    cuts.append(box(bx(X) - 7.0, bx(X) + 7.0, YT - T - 1.5, YT + 1, Z_PB, Z_PB + 8.6))
for c in cuts:
    front = front.cut(c)
    back = back.cut(c)
# SEEN ON THE BOARD: the I2C jacks are vertical, the plug goes in from the BACK, not the top. So each
# slot in the top wall carries on through the back wall: a notch a plug drops into, cable out the back.
for X in I2C_X:
    back = back.cut(box(bx(X) - 7.0, bx(X) + 7.0, 123.8 - 2.0, YT + 1, Z_PB, DEPTH + 1))

# --- the power slider: a well in the back corner, open to the side, so a thumb reaches the lever.
# The lever is 5 mm below the back of the case, too deep for a plain slot. The well's floor sits
# 0.3 over the switch body and the lever stands 1.3 mm proud of it through a slot.
sw_floor = Z_PB + SW_BODY + 0.3 + 0.9          # body, clearance, a 0.9 mm floor
sx = bx(SW_X)
back = back.fuse(box(sx - 6.7, XO - 0.01, SW_Y - 9.2, SW_Y + 9.2, sw_floor - 0.9, DEPTH)).removeSplitter()
back = back.cut(box(sx - 5.5, XO + 1, SW_Y - 8.0, SW_Y + 8.0, sw_floor, DEPTH + 1))
back = back.cut(box(sx - 2.5, sx + 2.5, SW_Y - 5.5, SW_Y + 5.5, sw_floor - 2, sw_floor + 1))   # the lever's slot

# --- the kickstand's pockets. Each is a tub that hangs into the case, then is hollowed from outside.
ST_AX = DEPTH - ST_AX_IN                       # hinge axis
z_leg = DEPTH - ST_T - ST_GAP                  # floor of the leg and bar pockets
z_hinge = ST_AX - ST_BARREL / 2 - ST_GAP       # floor of the two hinge pockets
hw = ST_W / 2 + ST_GAP
pockets = [(-ST_X, ST_X, ST_BAR[0] - ST_GAP, ST_BAR[1] + ST_GAP, z_leg, 1.6),      # the bar
           (-11.0, 11.0, ST_BAR[1], 2.0, z_leg, 1.6)]                              # a finger scallop over it
for sgn in (-1, 1):
    x0, x1 = sgn * ST_X - hw, sgn * ST_X + hw
    pockets.append((x0, x1, ST_FOOT - ST_GAP, ST_HY - 4.0, z_leg, 1.6))            # a leg
    pockets.append((x0, x1, ST_HY - 4.0, ST_HY + 5.2, z_hinge, 2.6))               # its hinge
back = fuse([back] + [box(x0 - w, x1 + w, y0 - 1.6, y1 + 1.6, zf - ST_FLOOR, DEPTH) for x0, x1, y0, y1, zf, w in pockets])
for x0, x1, y0, y1, zf, w in pockets:
    back = back.cut(box(x0, x1, y0, y1, zf, DEPTH + 1))
for sgn in (-1, 1):
    # the hinge screw goes in from the middle of the case, head inside, nyloc nut on the far side
    xa, xb = sorted((sgn * (ST_X - hw - 3.6), sgn * (ST_X + hw + 3.6)))
    back = back.cut(Part.makeCylinder(1.65, xb - xa, V(xa, ST_HY, ST_AX), V(1, 0, 0)))
    for u0, u1 in ((ST_X - hw - 2.6 - 28.0, ST_X - hw - 2.6), (ST_X + hw + 2.6, ST_X + hw + 2.6 + 5.5)):
        xa, xb = sorted((sgn * u0, sgn * u1))                                       # room for head and nut
        back = back.cut(box(xa, xb, ST_HY - 3.6, ST_HY + 3.6, Z_CEIL - 0.5, ST_AX + 3.4))

# the stand itself, folded away
kick = [box(-ST_X, ST_X, ST_BAR[0], ST_BAR[1], DEPTH - ST_T, DEPTH)]
for sgn in (-1, 1):
    kick.append(box(sgn * ST_X - ST_W / 2, sgn * ST_X + ST_W / 2, ST_FOOT, ST_HY, DEPTH - ST_T, DEPTH))
    kick.append(Part.makeCylinder(ST_BARREL / 2, ST_W + 0.5, V(sgn * ST_X - ST_W / 2 - 0.25, ST_HY, ST_AX), V(1, 0, 0)))
kick = fuse(kick)
for sgn in (-1, 1):
    kick = kick.cut(Part.makeCylinder(1.65, ST_W + 2, V(sgn * ST_X - ST_W / 2 - 1, ST_HY, ST_AX), V(1, 0, 0)))

# ---------------- what goes inside (for the collision check and the pictures) ----------------
def bbox(X0, X1, Y0, Y1, h0, h1):               # a part on the board's back face, in board coords
    return box(bx(X0), bx(X1), Y0, Y1, Z_PB + h0, Z_PB + h1)

pcb = box(-BW / 2 + 3, BW / 2 - 3, 0, BH, Z_PF, Z_PB).fuse(box(-BW / 2, BW / 2, 3, BH - 3, Z_PF, Z_PB))
for X, Y in CORNER_HOLES:                       # the board's corners are rounded, about the holes
    pcb = pcb.fuse(cyl(bx(X), Y, 6.0, Z_PF, Z_PB))
pcb = pcb.removeSplitter()
for X, Y in CORNER_HOLES:
    pcb = pcb.cut(cyl(bx(X), Y, 3.2, Z_PF - 1, Z_PB + 1))
for X, Y in BOTTOM_HOLES:
    pcb = pcb.cut(cyl(bx(X), Y, 4.0, Z_PF - 1, Z_PB + 1))
lcd = fuse([box(bx(LCD[0]), bx(LCD[1]), LCD[2], LCD[3], Z_GLASS, Z_GLASS + GLASS_T),
            box(bx(LCD[0]), bx(LCD[1]), LCD[2], LCD[3], Z_GLASS + GLASS_T + GLUE_T, Z_PF - LCD_GAP)])
parts = [bbox(-0.1, 17.0, y - 3.0, y + 3.0, -0.8, 5.3) for y in JACK_Y]
parts += [bbox(BW - 6.9, BW + 1.1, y - 4.5, y + 4.5, -0.9, 3.4) for y in USB_Y]
parts += [bbox(0.0, 14.5, SD_Y - 7.2, SD_Y + 7.2, -0.5, 2.1),            # microSD
          bbox(BW - 8.1, BW - 1.3, SW_Y - 4.5, SW_Y + 4.5, 0, SW_BODY),  # power slider's body
          bbox(SW_X - 2.0, SW_X + 2.0, SW_Y - 4.5, SW_Y + 4.5, 0, SW_TOP),   # and its lever, over its travel
          bbox(96.4, 126.9, 8.2, 15.5, 0, 9.2),                           # 2x12 socket
          bbox(3.0, 12.0, 7.0, 19.0, 0, 9.3), bbox(210.0, 219.0, 8.0, 20.0, 0, 9.3),   # 2x4 headers
          bbox(107.7, 115.7, 0.5, 5.5, 0, 3.0),                           # U26, the case connector
          bbox(189.0, 197.0, -0.8, 7.7, 0, 5.7),                          # battery connector
          bbox(201.0, 211.0, 121.0, 130.0, 0, 6.2)]                       # 5V_EXT
parts += [bbox(X - 6.0, X + 6.0, 123.8, 129.0, 0.1, 8.3) for X in I2C_X]
parts += [bbox(X - 2.3, X + 2.3, Y - 3.3, Y + 3.3, 0, BTN_H) for X, Y in BTN_XY]
board = fuse([pcb] + parts)
battery = box(bx(BATT_C[0]) - BATT[0] / 2, bx(BATT_C[0]) + BATT[0] / 2, BATT_C[1] - BATT[1] / 2,
              BATT_C[1] + BATT[1] / 2, Z_PB + BATT_LIFT, Z_PB + BATT_LIFT + BATT[2])

# case PCB: everything under the main board, 1 mm inside the walls
cpcb = Part.Face(Part.makePolygon([V(x, y, CPCB_Z) for x, y in CPCB_PTS + CPCB_PTS[:1]])).extrude(V(0, 0, CPCB_T))
for x, y in GRIP_SCREW:
    cpcb = cpcb.cut(cyl(x, y, 8.5, 0, DEPTH))
for x, y in CPCB_BOSS:
    cpcb = cpcb.cut(cyl(x, y, 2.7, 0, DEPTH))
# stick and keys as the NULLLAB module has them (measured off its 3D model), on the PCB's front face
stick = fuse([box(STICK_X - 6.6, STICK_X + 6.6, CTRL_Y - 6.6, CTRL_Y + 6.6, CPCB_Z - STICK_BODY, CPCB_Z),
              cyl(STICK_X, CTRL_Y, 5.0, CPCB_Z - STICK_TOP + 1, CPCB_Z - STICK_BODY),
              cyl(STICK_X, CTRL_Y, STICK_CAP, CPCB_Z - STICK_TOP, CPCB_Z - STICK_TOP + 8.0)])
keys = fuse([fuse([box(x - 6, x + 6, y - 6, y + 6, CPCB_Z - 7.1, CPCB_Z),
                   cyl(x, y, KEY_CAP, CPCB_Z - KEY_TOP, CPCB_Z - 4.1)]) for x, y in KEYS.values()])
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
bb = outer.BoundBox
print(f"outside: {bb.XLength:.1f} wide x {bb.YLength:.1f} tall x {DEPTH:.1f} deep")
print(f"board back face at z={Z_PB:.1f}, ceiling at z={Z_CEIL:.1f}; battery to ceiling "
      f"{Z_CEIL - (Z_PB + BATT_LIFT + BATT[2]):.1f} mm")
print(f"case screws: M3 x {DEPTH - Z_PF + 6:.0f} countersunk (corners), M3 x {DEPTH - Z_PB + 6:.0f} (grips)")

import math
_L, _h = ST_HY - ST_FOOT, ST_HY + GRIP_D
print(f"kickstand: legs {_L:.0f} mm, hinge {_h:.0f} mm above the table edge; steepest lean "
      f"{math.degrees(math.acos(_L / _h)):.0f} deg back from upright; hinge screws M3 x 25 + nyloc nut")
print(f"under the leg pockets: {z_leg - ST_FLOOR - Z_PB:.1f} mm above the board; under the hinges: "
      f"{z_hinge - ST_FLOOR - Z_PB:.1f} mm")

# ---------------- export ----------------
def export(name, s):
    s.exportStep(os.path.join(OUT, name + ".step"))
    Mesh.Mesh(s.tessellate(0.05)).write(os.path.join(OUT, name + ".stl"))

front_p = front.copy()                                    # front face already at z=0: prints face down
b = front_p.BoundBox; front_p.translate(V(-b.XMin, -b.YMin, -b.ZMin))
back_p = back.copy(); back_p.rotate(V(0, 0, 0), V(0, 1, 0), 180)   # outside of the back on the bed
# mouse ears: the first print of the back lifted at a corner. A thin disc under each of the six
# outside corners holds it to the bed and cuts off afterwards. Only on the print plate, not the STEP.
EAR_R, EAR_T, EAR_IN = 12.0, 0.4, 5.0           # two 0.2 mm layers; centred 5 mm inside the sharp corner
_ears = []
for cx, cy in ((XO, YT), (XO, -GRIP_D), (XO - GRIP_W, -GRIP_D)):
    for sgn in (1, -1):
        ix = EAR_IN if (cx == XO) else -EAR_IN     # the grips' inner corners point the other way
        _ears.append(Part.makeCylinder(EAR_R, EAR_T, V(sgn * (cx - ix), cy + (EAR_IN if cy < 0 else -EAR_IN),
                                                       DEPTH - EAR_T)))
_fp = outline(R - 0.4); _fp.translate(V(0, 0, DEPTH - EAR_T - 1)); _fp = _fp.extrude(V(0, 0, EAR_T + 2))
ears = fuse(_ears).cut(_fp)                     # keep only the part outside the case: 0.4 into the wall, to fuse
# ...and only what sticks out SIDEWAYS. Ears past the front and back edges made the plate 14 mm
# deeper, and Bambu Studio then refused it: the front-left one reached the X1's exclusion area.
ears = ears.common(box(-400, 400, -GRIP_D, YT, DEPTH - EAR_T - 1, DEPTH + 1))
ears.rotate(V(0, 0, 0), V(0, 1, 0), 180)
b = back_p.BoundBox
back_p.translate(V(-b.XMin, -b.YMin, -b.ZMin)); ears.translate(V(-b.XMin, -b.YMin, -b.ZMin))
back_plate = back_p.fuse(ears)
kick_p = kick.copy(); kick_p.rotate(V(0, 0, 0), V(0, 1, 0), 180)   # its outside face on the bed too
b = kick_p.BoundBox; kick_p.translate(V(-b.XMin, -b.YMin, -b.ZMin))
export("tulip2_case_front", front_p)
export("tulip2_case_back", back_p)
export("tulip2_case_stand", kick_p)
for name, s in (("tulip2_case_plate1_front", front_p), ("tulip2_case_plate2_back", back_plate),
                ("tulip2_case_plate3_stand", kick_p)):
    m = Mesh.Mesh(); q = s.copy(); q.translate(V(5 + EAR_R, 5, 0)); m.addMesh(Mesh.Mesh(q.tessellate(0.05)))
    m.write(os.path.join(OUT, name + ".3mf"))
print(f"print size: {front_p.BoundBox.XLength:.0f} x {front_p.BoundBox.YLength:.0f} mm (bed is 256 x 256)")

# what gen_pcb.py needs to draw the case PCB, in case coordinates
import json
json.dump({"outline": CPCB_PTS, "grip_screw": GRIP_SCREW, "boss": CPCB_BOSS, "stick": [STICK_X, CTRL_Y],
           "keys": KEYS, "u26": [bx(111.7), 3.0]}, open(os.path.join(OUT, "case_pcb.json"), "w"), indent=1)

asm = dict(solid); asm.update(stand)
ko = kick.copy(); ko.rotate(V(0, ST_HY, ST_AX), V(1, 0, 0), -35)          # swung out 35 degrees, for the pictures
asm["kickstand_open"] = ko
for k, s in asm.items():
    Mesh.Mesh(s.tessellate(0.2)).write(os.path.join(OUT, "asm_" + k + ".stl"))
print("done")
