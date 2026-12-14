# Draw the case PCB (stick, four keys, CH32V003) as a KiCad board: outline, holes, parts placed
# and netted, NOT routed. Run after case.py, with KiCad's own Python:
#   /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 gen_pcb.py
# Writes pcb/tulip2_case.kicad_pcb. The board is drawn as seen from the FRONT of the case, so
# KiCad's front copper is the face with the stick and keys on it.
import os, json, math
import wx
_app = wx.App(False)        # pcbnew's footprint loader wants a wx app to exist, even headless
import pcbnew
from pcbnew import VECTOR2I, FromMM

HERE = os.path.dirname(os.path.abspath(__file__))
G = json.load(open(os.path.join(HERE, "out", "case_pcb.json")))
LIB = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints"
OX, OY = 150.0, 60.0

def K(x, y):                     # case coords (x right seen from the BACK, y up) -> KiCad mm
    return (OX - x, OY - y)      # seen from the front: x flips; KiCad's y runs down

def P(x, y):
    return VECTOR2I(FromMM(x), FromMM(y))

b = pcbnew.BOARD()
nets = {}
def net(name):
    if name not in nets:
        n = pcbnew.NETINFO_ITEM(b, name); b.Add(n); nets[name] = n
    return nets[name]

def edge(shape):
    shape.SetLayer(pcbnew.Edge_Cuts); shape.SetWidth(FromMM(0.1)); b.Add(shape)

# ---- outline: the polygon from case.py with its corners rounded ----
pts = [K(x, y) for x, y in G["outline"]]
n = len(pts)
def unit(a, c):
    d = math.hypot(c[0] - a[0], c[1] - a[1]); return ((c[0] - a[0]) / d, (c[1] - a[1]) / d)
corners = []
for i in range(n):
    p0, p, p1 = pts[i - 1], pts[i], pts[(i + 1) % n]
    u, v = unit(p, p0), unit(p, p1)
    cross = u[0] * v[1] - u[1] * v[0]
    convex_r = {0: 1.0, 7: 1.0}.get(i, 3.0)          # the two top corners are small
    r = 1.0 if i in (3, 4) else convex_r             # 3 and 4 are the inside corners at the chin
    a = (p[0] + u[0] * r, p[1] + u[1] * r); c = (p[0] + v[0] * r, p[1] + v[1] * r)
    ctr = (p[0] + (u[0] + v[0]) * r, p[1] + (u[1] + v[1]) * r)
    bis = unit(ctr, p)
    mid = (ctr[0] + bis[0] * r, ctr[1] + bis[1] * r)
    corners.append((a, mid, c))
for i in range(n):
    a, mid, c = corners[i]
    s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_ARC); s.SetArcGeometry(P(*a), P(*mid), P(*c)); edge(s)
    nxt = corners[(i + 1) % n][0]
    s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetStart(P(*c)); s.SetEnd(P(*nxt)); edge(s)
for x, y in G["grip_screw"]:                          # the case's own screw bosses pass through
    s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_CIRCLE)
    c = K(x, y); s.SetCenter(P(*c)); s.SetEnd(P(c[0] + 4.25, c[1])); edge(s)

# ---- parts ----
def place(lib, name, ref, value, x, y, rot=0, back=False, pads=None):
    fp = pcbnew.FootprintLoad(lib, name)
    assert fp is not None, name
    fp.SetReference(ref); fp.SetValue(value)
    b.Add(fp)                    # before Flip: flipping a footprint that is on no board crashes
    kx, ky = K(x, y)
    fp.SetPosition(P(kx, ky))
    if back:
        fp.Flip(P(kx, ky), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    fp.SetOrientationDegrees(rot)
    for pad in fp.Pads():
        nm = (pads or {}).get(pad.GetNumber())
        if nm:
            pad.SetNet(net(nm))
    return fp

std = lambda d: os.path.join(LIB, d + ".pretty")
for i, (x, y) in enumerate(G["boss"]):
    place(std("MountingHole"), "MountingHole_2.7mm_M2.5", "H%d" % (i + 1), "M2.5", x, y)

KEYNET = {"A": "BTN_A", "B": "BTN_B", "C": "BTN_C", "D": "BTN_D"}
for k, (x, y) in G["keys"].items():
    # the left and right keys are turned a quarter, as on the module, so the four sets of pads
    # point outwards and the diamond can be this tight
    place(std("Button_Switch_SMD"), "SW_Push_1P1T_NO_CK_PTS125Sx73SMTR", "SW_" + k, "PTS125SM73 + cap", x, y,
          rot=90 if k in "BD" else 0, pads={"1": KEYNET[k], "2": "GND"})
sx, sy = G["stick"]
place(os.path.join(HERE, "pcb", "tulip2_case.pretty"), "Thumbstick_PS2_PLACEHOLDER", "JOY1", "PS2 thumbstick 10k", sx, sy,
      pads={"5": "+3V3", "6": "JOY_X", "7": "GND", "8": "GND", "9": "JOY_Y", "10": "+3V3"})

# everything else is on the back, in the chin strip under the main board's case connector
U1 = {"2": "BTN_C", "3": "BTN_B", "4": "BTN_D", "5": "JOY_Y", "6": "JOY_X", "7": "GND", "8": "LED",
      "9": "+3V3", "10": "TX", "11": "SDA", "12": "SCL", "13": "INT", "14": "JOY_SW", "18": "SWIO", "19": "BTN_A"}
place(std("Package_SO"), "TSSOP-20_4.4x6.5mm_P0.65mm", "U1", "CH32V003F4P6", -12, -9, back=True, pads=U1)
place(std("Connector_JST"), "JST_SH_SM06B-SRSS-TB_1x06-1MP_P1.00mm_Horizontal", "J1", "to U26", G["u26"][0], -5.5, back=True,
      pads={"1": "+3V3", "2": "SDA", "3": "SCL", "4": "GND", "5": "INT", "6": "AUX", "MP": "GND"})
place(std("Capacitor_SMD"), "C_0603_1608Metric", "C1", "100n", -17.5, -9, rot=90, back=True, pads={"1": "+3V3", "2": "GND"})
place(std("Capacitor_SMD"), "C_0805_2012Metric", "C2", "10u", -20.5, -9, rot=90, back=True, pads={"1": "+3V3", "2": "GND"})
RES = [("R1", "4k7", "BTN_A"), ("R2", "4k7", "BTN_B"), ("R3", "4k7", "BTN_C"), ("R4", "4k7", "BTN_D"),
       ("R5", "4k7", "JOY_SW"), ("R6", "4k7 DNP", "SDA"), ("R7", "4k7 DNP", "SCL")]
for i, (ref, val, nm) in enumerate(RES):
    place(std("Resistor_SMD"), "R_0603_1608Metric", ref, val, 12 + 3.2 * i, -6, rot=90, back=True, pads={"1": "+3V3", "2": nm})
place(std("Resistor_SMD"), "R_0603_1608Metric", "R8", "2k", 12, -12, rot=90, back=True, pads={"1": "LED", "2": "LED_K"})
place(std("LED_SMD"), "LED_0603_1608Metric", "D1", "red", 16, -12, rot=90, back=True, pads={"1": "GND", "2": "LED_K"})
place(std("Connector_PinHeader_2.54mm"), "PinHeader_1x04_P2.54mm_Vertical", "J2", "GND 3V3 SWIO TX", -25.5, -9, rot=270, back=True,
      pads={"1": "GND", "2": "+3V3", "3": "SWIO", "4": "TX"})
place(std("TestPoint"), "TestPoint_Pad_D1.5mm", "TP1", "AUX", 6, -12, back=True, pads={"1": "AUX"})
place(std("TestPoint"), "TestPoint_Pad_D1.5mm", "TP2", "JOY_SW", sx - 12, sy + 12, back=True, pads={"1": "JOY_SW"})

out = os.path.join(HERE, "pcb", "tulip2_case.kicad_pcb")
pcbnew.SaveBoard(out, b)
bb = b.GetBoardEdgesBoundingBox()
print("board %.1f x %.1f mm, %d footprints, %d nets" % (pcbnew.ToMM(bb.GetWidth()), pcbnew.ToMM(bb.GetHeight()),
      len(b.GetFootprints()), len(nets)))
