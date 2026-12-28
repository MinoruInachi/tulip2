#!/usr/bin/env python3
"""The Tulip 2 handheld case as an ask to a moulder: three drawings, to scale.

Board numbers are Elecrow's V0.2 model of 2026-12-23 (docs/hardware/case/out/parts_v02.tsv)
and the caliper measurements in docs/hardware/case/README.md. The case itself is a concept:
every case number is a constant below. Writes docs/hardware/tulip2_case_{front,inside,stack}.svg
"""
import os

o = []
def R(x, y, w, h, f, s="none", r=0, sw=.25, extra=""):
    o.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" rx="{r}" fill="{f}" stroke="{s}" stroke-width="{sw}" {extra}/>')
def C(x, y, r, f, s="none", sw=.25):
    o.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{f}" stroke="{s}" stroke-width="{sw}"/>')
def T(x, y, t, a="start", z=3.1, f="#222", b=False):
    o.append(f'<text x="{x:.2f}" y="{y:.2f}" font-size="{z}" text-anchor="{a}" fill="{f}" font-weight="{700 if b else 400}">{t}</text>')
def L(x1, y1, x2, y2, c="#777", w=.25, extra=""):
    o.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{c}" stroke-width="{w}" {extra}/>')
def P(d, f, s="none", sw=.3, extra=""):
    o.append(f'<path d="{d}" fill="{f}" stroke="{s}" stroke-width="{sw}" {extra}/>')
def save(name, w, h, k=6):
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../docs/hardware/tulip2_case_%s.svg" % name)
    open(out, "w").write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w*k}" height="{int(h*k)}" font-family="Helvetica, Arial, sans-serif"><rect width="{w}" height="{h}" fill="#fff"/>' + "\n".join(o) + "</svg>\n")
    o.clear()

# ---- board (V0.2). X from the jack edge, Y up from the bottom edge, seen from the BACK ----
BW, BH = 222.67, 130.47
JACKS = [22.4 + 11.0 * k for k in range(8)]
USB = [32.1, 53.2, 74.2, 95.1]
SD, SW, I2C = 115.2, 112.0, (91.0, 111.5)
CASECON, BATTCON = 111.7, 192.0                 # on the bottom edge
HOLES = [(2.99, 3.99), (219.69, 3.99), (2.99, 126.49), (219.69, 126.49)]
# ---- case ----
WALL, GAP, TOP = 2.0, 0.5, 2.5
W = BW + 2 * (WALL + GAP)
CHIN, DROP, GW = 12.0, 46.0, 62.0               # below the board: between the grips, and the grips
YB = TOP + BH + GAP                             # board's bottom edge, from the case's top
YC, H = YB + CHIN, YB + DROP
RC, RO, RI, RF = 8.0, 24.0, 18.0, 8.0           # corner radii: body, grip outside, grip inside, chin
OPEN = (199.7, 118.0)                           # screen opening, as on the printed case
SX, KX, CY = GW / 2, W - GW / 2, YB + 23.0      # stick and key centres
BATT = (138.0, 85.0, 3.5)
BATT_XY = (28.0, 26.0)
STAND_X, STAND_W, STAND_HY, STAND_FOOT = (22.5, 171.5), 5.0, 116.5, -40.0   # kickstand legs: centres, width, hinge, foot
FRONT_T, FOAM, STACK, CAV, BACK_T = 1.5, 0.3, 9.0, 6.2, 1.8
DEPTH = FRONT_T + FOAM + STACK + CAV + BACK_T

def outline(ox, oy, flip=False):
    pts = (f"M{RC},0 L{W-RC},0 A{RC},{RC} 0 0 1 {W},{RC} L{W},{H-RO} A{RO},{RO} 0 0 1 {W-RO},{H} "
           f"L{W-GW+RI},{H} A{RI},{RI} 0 0 1 {W-GW},{H-RI} L{W-GW},{YC+RF} A{RF},{RF} 0 0 0 {W-GW-RF},{YC} "
           f"L{GW+RF},{YC} A{RF},{RF} 0 0 0 {GW},{YC+RF} L{GW},{H-RI} A{RI},{RI} 0 0 1 {GW-RI},{H} "
           f"L{RO},{H} A{RO},{RO} 0 0 1 0,{H-RO} L0,{RC} A{RC},{RC} 0 0 1 {RC},0 Z")
    return pts, f'transform="translate({ox},{oy})"'

def dim_h(x0, x1, y, t):
    L(x0, y, x1, y, "#444", .2); L(x0, y-1.5, x0, y+1.5, "#444", .2); L(x1, y-1.5, x1, y+1.5, "#444", .2)
    T((x0+x1)/2, y-1.2, t, "middle", 3.2, "#222")
def dim_v(x, y0, y1, t, side=1):
    L(x, y0, x, y1, "#444", .2); L(x-1.5, y0, x+1.5, y0, "#444", .2); L(x-1.5, y1, x+1.5, y1, "#444", .2)
    o.append(f'<text x="{x+side*2.6:.2f}" y="{(y0+y1)/2:.2f}" font-size="3.2" text-anchor="middle" fill="#222" transform="rotate(-90 {x+side*2.6:.2f} {(y0+y1)/2:.2f})">{t}</text>')

# ================= 1. front =================
ox, oy = 50, 30
T(ox + W/2, 9, "Tulip 2 handheld case: front", "middle", 6, b=True)
T(ox + W/2, 15, "one stick on the left, four keys on the right, all ports open at the sides and top", "middle", 3.6, "#666")
d, tr = outline(ox, oy)
P(d, "#d9d4cb", "#8a857c", .5, tr)
fx = lambda X: ox + WALL + GAP + (BW - X)       # board X -> front view
fy = lambda Y: oy + TOP + (BH - Y)
wx = ox + W/2 - 2.0 - OPEN[0]/2; wy = oy + 9.9
R(wx - 1.2, wy - 1.2, OPEN[0] + 2.4, OPEN[1] + 2.4, "#c4bfb5", "none", 1.6)      # chamfer
R(wx, wy, OPEN[0], OPEN[1], "#1c2028", "#000", .8, .3)
R(wx + .5, wy + .5, OPEN[0] - 1, OPEN[1] - 6.5, "#26314a", "none", .4)
R(wx + .5, wy + OPEN[1] - 15.5, OPEN[0] - 1, 9.5, "#b9bcc2", "none")
T(wx + OPEN[0]/2, wy + 52, "9 inch screen, 1024 x 600, touch", "middle", 5, "#9fb0d6")
T(wx + OPEN[0]/2, wy + 60, "opening %.1f x %.1f mm" % OPEN, "middle", 3.6, "#9fb0d6")
T(wx + 4, wy + OPEN[1] - 8.6, "task bar", "start", 3, "#333")
T(wx + OPEN[0]/2, wy + OPEN[1] - 1.6, "6 mm of bare glass under the picture, with a chamfered edge, so a finger reaches the task bar", "middle", 2.8, "#aab")
# stick
C(ox + SX, oy + CY, 10.5, "#b9b4aa", "#8a857c", .3); C(ox + SX, oy + CY, 8, "#2a2c31", "#111", .4); C(ox + SX, oy + CY, 5.2, "#3a3d44", "#555", .3)
# keys
for dx, dy, n, col in ((0, -10, "Y", "#e3b23c"), (10, 0, "A", "#c0392b"), (0, 10, "B", "#2e86c1"), (-10, 0, "X", "#2e9e5b")):
    C(ox + KX + dx, oy + CY + dy, 4.9, col, "#333", .3); T(ox + KX + dx, oy + CY + dy + 1.2, n, "middle", 3.4, "#fff", True)
# edge parts
for y in USB:
    R(ox - .3, fy(y) - 4.6, 1.6, 9.2, "#333", r=.6)
T(ox - 5, fy(USB[1]) - 12, "4 x USB-C", "end", 3.2, b=True)
R(ox - 1.6, fy(SW) - 4.5, 2.2, 9, "#c0392b", r=.5); 
T(ox - 5, fy(SW) - 1.5, "power switch", "end", 3.2, b=True); T(ox - 5, fy(SW) + 2.2, "lever through the side", "end", 2.7, "#666")
for y in JACKS:
    C(ox + W - .2, fy(y), 1.9, "#333")
T(ox + W + 10, fy(JACKS[4]) - 3.2, "8 x 3.5 mm jacks", "start", 3.2, b=True)
T(ox + W + 10, fy(JACKS[4]) + .6, "line in / out, MIDI in / out,", "start", 2.7, "#666")
T(ox + W + 10, fy(JACKS[4]) + 4.2, "CV in / out, gate in / out", "start", 2.7, "#666")
R(ox + W - 1.3, fy(SD) - 6, 1.6, 12, "#333", r=.4); L(ox + W + 3, fy(SD), ox + W + 9, fy(SD), "#999"); T(ox + W + 10, fy(SD) + 1.1, "microSD", "start", 3.2, b=True)
for x in I2C:
    R(fx(x) - 5, oy - .3, 10, 1.6, "#333", r=.4)
L(fx(I2C[0]) - 5, oy - 2.5, fx(I2C[0]) - 5, oy - 6, "#999"); T(fx(I2C[0]) - 5, oy - 7.2, "2 x I2C (Grove), open at the top", "middle", 3.2, b=True)
T(ox + SX, oy + CY + 17.5, "analog stick with click", "middle", 2.9, "#444")
T(ox + KX, oy + CY + 20.4, "4 keys", "middle", 2.9, "#444")
dim_h(ox, ox + W, oy + H + 8, "%.1f mm" % W)
dim_v(ox - 40, oy, oy + H, "%.1f mm" % H, -1)
dim_v(ox + W + 48, oy, oy + YC, "%.1f mm at the middle" % YC)
T(ox + W/2, oy + YC + 9, "open space between the grips", "middle", 3, "#888")
T(ox + W/2, oy + YC + 14, "grip corners: outside R%.0f, inside R%.0f" % (RO, RI), "middle", 3, "#888")
T(6, oy + H + 18, "To scale. The board, ports and screen opening are Tulip 2 V0.2 positions. The case shape, stick and keys are a concept for your mechanical engineer to finish.", "start", 3, "#555")
save("front", 336, oy + H + 22)

# ================= 2. inside, from the back =================
ox, oy = 20, 30
T(ox + W/2, 9, "Inside, seen from the back with the back shell removed", "middle", 6, b=True)
T(ox + W/2, 15, "the battery lies over the low parts of the main board; the grips board sits below it", "middle", 3.6, "#666")
d, tr = outline(ox, oy)
P(d, "#e9e6df", "#8a857c", .5, tr)
bx = lambda X: ox + WALL + GAP + X
by = lambda Y: oy + TOP + (BH - Y)
R(bx(0), by(BH), BW, BH, "#2f7d4f", "#1d5535", 1.5, .3)
T(bx(22), by(BH) + 5.5, "Tulip 2 main board (V0.2), back side", "start", 3.2, "#cfe8d8", True)
def part(x0, x1, y0, y1, col, t=None, tz=2.5, tc="#fff"):
    R(bx(x0), by(y1), x1 - x0, y1 - y0, col, "#222", .4, .2)
    if t: T(bx((x0 + x1)/2), by((y0 + y1)/2) + .9, t, "middle", tz, tc)
for y in JACKS: part(0.1, 17.2, y - 3, y + 3, "#555")
part(0.1, 14.6, 107.1, 123.3, "#888", "SD")
for y in USB: part(214.7, 222.2, y - 4.5, y + 4.5, "#555")
part(215.1, 224.3, 107.4, 116.5, "#c0392b")
part(85, 97, 119.5, 129.7, "#555", "I2C"); part(105.5, 117.5, 119.5, 129.7, "#555", "I2C")
part(87.5, 135.7, 8.5, 15.7, "#444"); T(bx(140), by(12.1) + 1, "GPIO header, 5 mm", "start", 2.5, "#fff")
part(107.7, 115.7, 1.1, 6.1, "#1d6fd1")
part(188, 196, -0.8, 7.7, "#e08a1c")
part(201.6, 211.6, 117.9, 128.5, "#7a4fb0", "5V", 2.4)
part(169.9, 174.4, 122.9, 127.4, "#999"); part(181.3, 185.8, 122.9, 127.4, "#999")
T(bx(178), by(120.3), "BOOT RESET", "middle", 2.4, "#fff")
for x0, x1, y0, y1 in ((175.5, 182.8, 83.2, 90.5), (182.7, 189.9, 83.1, 90.4), (206.3, 213.6, 62.7, 70.0)):
    part(x0, x1, y0, y1, "#b3262c")
T(bx(182.7), by(92.3), "7.8 mm tall", "middle", 2.5, "#ffd9d9", True); T(bx(210), by(72), "7.8", "middle", 2.5, "#ffd9d9", True)
for hx, hy in HOLES: C(bx(hx), by(hy), 1.6, "#fff", "#222", .3)
for hx in (40.08, 182.57): C(bx(hx), by(5.04), 2.0, "#fff", "#222", .3)
# battery and its holder
x0, y0 = BATT_XY
R(bx(x0) - 2.2, by(y0 + BATT[1]) - 2.2, BATT[0] + 4.4, BATT[1] + 4.4, "none", "#f0c040", 1.2, 1.1, 'stroke-dasharray="14 5"')
R(bx(x0), by(y0 + BATT[1]), BATT[0], BATT[1], "#b9bcc4", "#666", 1.5, .3)
T(bx(x0 + BATT[0]/2), by(y0 + BATT[1]/2) - 4, "battery", "middle", 6, "#333", True)
T(bx(x0 + BATT[0]/2), by(y0 + BATT[1]/2) + 3, "up to %.0f x %.0f x %.1f mm, about 5000 mAh" % BATT, "middle", 3.6, "#333")
T(bx(x0 + BATT[0]/2), by(y0 + BATT[1]/2) + 9, "holder: ribs in the back shell (yellow), foam pad, no glue on the board", "middle", 3, "#555")
o.append(f'<polyline points="{bx(x0+BATT[0]):.1f},{by(y0+6):.1f} {bx(180):.1f},{by(y0+6):.1f} {bx(180):.1f},{by(12):.1f} {bx(192):.1f},{by(12):.1f} {bx(192):.1f},{by(7.7):.1f}" fill="none" stroke="#c0392b" stroke-width=".9"/>')
T(bx(199), by(10), "battery plug", "start", 2.7, "#ffe2b8", True)
# grips board
gy0, gy1 = oy + YB + 1.5, oy + H - 3.0
gp = (f"M{ox+3},{gy0} L{ox+W-3},{gy0} L{ox+W-3},{gy1-RO+4} A{RO-3},{RO-3} 0 0 1 {ox+W-RO},{gy1} L{ox+W-GW+RI},{gy1} "
      f"A{RI-3},{RI-3} 0 0 1 {ox+W-GW+3},{gy1-RI+3} L{ox+W-GW+3},{oy+YC-3} L{ox+GW-3},{oy+YC-3} L{ox+GW-3},{gy1-RI+3} "
      f"A{RI-3},{RI-3} 0 0 1 {ox+GW-RI},{gy1} L{ox+RO},{gy1} A{RO-3},{RO-3} 0 0 1 {ox+3},{gy1-RO+4} Z")
P(gp, "#3a6ea5", "#1f4470", .3)
T(ox + 8, oy + YB + 7.6, "grips board (new): one PCB across the bottom and into both grips", "start", 3, "#fff", True)
C(ox + W - SX, oy + CY, 9, "#27496d", "#fff", .3); T(ox + W - SX, oy + CY + 1, "stick", "middle", 3, "#fff")
for dx, dy in ((0, -10), (10, 0), (0, 10), (-10, 0)): R(ox + GW/2 + dx - 3, oy + CY + dy - 3, 6, 6, "#27496d", "#fff", .5, .3)
T(ox + GW/2, oy + CY + 1, "keys", "middle", 2.6, "#fff")
R(bx(CASECON) - 4, gy0 + .5, 8, 3, "#1d6fd1", "#fff", .3, .2)
T(bx(CASECON) + 6, gy0 + 3.2, "", "start", 2.4, "#fff")
L(bx(CASECON), by(1.1), bx(CASECON), gy0 + .5, "#ffd23f", 1.0)
T(bx(CASECON) - 6, by(3.6) + 1, "case connector", "end", 2.7, "#dfe9ff", True)
R(ox + W - GW + 8, oy + YB + 14, 6, 6, "#111", "#888", .3, .2); T(ox + W - GW + 16, oy + YB + 18, "MCU", "start", 2.4, "#fff")
# kickstand: two legs and a bar, let into the outside of the back shell
for X in STAND_X:
    R(bx(X) - STAND_W/2, by(STAND_HY) - 2.5, STAND_W, (STAND_HY - STAND_FOOT) + 2.5, "#e6962a", "#8a4b00", 1.2, .3, 'fill-opacity=".8"')
    R(bx(X) - 6, by(STAND_HY) - 2.5, 12, 5, "#8a4b00", "#000", 1, .2)
R(bx(STAND_X[0]), by(-4), STAND_X[1] - STAND_X[0], 5, "#e6962a", "#8a4b00", 1.2, .3, 'fill-opacity=".8"')
T(bx(STAND_X[0]) + 8, by(STAND_HY) + 1, "hinge", "start", 2.6, "#fff", True); T(bx(STAND_X[1]) - 8, by(STAND_HY) + 1, "hinge", "end", 2.6, "#fff", True)
T(ox + W + 4, oy + 84, "orange: kickstand,", "start", 3, "#b06a00", True); T(ox + W + 4, oy + 88, "on the outside of the", "start", 2.8, "#444"); T(ox + W + 4, oy + 92, "back shell. Its legs run", "start", 2.8, "#444"); T(ox + W + 4, oy + 96, "beside the battery", "start", 2.8, "#444")
# screws
for sx_, sy_ in [(bx(h[0]), by(h[1])) for h in HOLES] + [(ox + 12, oy + H - 14), (ox + W - 12, oy + H - 14)]:
    C(sx_, sy_, 3.0, "none", "#e6007e", .7)
T(ox + 18, oy + H - 12.8, "", "start", 2.6)
T(ox + W + 4, oy + 58, "pink rings:", "start", 3, "#e6007e", True); T(ox + W + 4, oy + 62, "6 screws from the back", "start", 2.8, "#444")
T(ox + W + 4, oy + 66, "(4 through the board's", "start", 2.8, "#444"); T(ox + W + 4, oy + 70, "corner holes, 2 in grips)", "start", 2.8, "#444")
T(ox + W + 4, oy + 32, "red parts are taller", "start", 3, "#b3262c", True); T(ox + W + 4, oy + 36, "than the rest: please", "start", 2.8, "#444"); T(ox + W + 4, oy + 40, "make them 5.5 mm or", "start", 2.8, "#444"); T(ox + W + 4, oy + 44, "lower in V0.2", "start", 2.8, "#444")
T(ox + W + 4, by(SW) + 1, "power switch", "start", 3, "#c0392b", True)
T(6, oy + H + 10, "To scale. Part positions and heights are from the V0.2 3D model of Dec 23. The battery size is the largest that fits the low area of the board. The grips board is a concept.", "start", 3, "#555")
o.append('')
save("inside", 322, oy + H + 14)

# ================= 3. thickness =================
K = 5.0
ox, oy = 34, 34
T(150, 9, "Thickness: about %.0f mm" % DEPTH, "middle", 6, b=True)
T(150, 15, "a cut through the middle of the case, front (screen) at the top. Thickness is drawn 5 times larger than width", "middle", 3.4, "#666")
Wd = 190
z = 0.0
rows = []
def layer(t, col, name, note, x0=0, w=Wd, edge="#444", tc="#222"):
    global z
    R(ox + x0, oy + z * K, w, t * K, col, edge, 0, .2)
    rows.append((z, t, name, note)); z += t
# the two side walls run the whole depth
R(ox - 9, oy, 9, DEPTH * K, "#d9d4cb", "#444", 1, .2); R(ox + Wd, oy, 9, DEPTH * K, "#d9d4cb", "#444", 1, .2)
layer(FRONT_T, "#d9d4cb", "front shell (bezel)", "%.1f mm" % FRONT_T)
R(ox + 18, oy, Wd - 36, FRONT_T * K, "#fff", "none")                        # the opening
layer(FOAM, "#f0c040", "foam gasket", "%.1f mm" % FOAM)
R(ox + 18, oy + FRONT_T * K, Wd - 36, FOAM * K, "#fff", "none")
layer(1.5, "#9fc3e0", "touch glass", "")
layer(0.5, "#cfd8dc", "adhesive", "")
layer(5.0, "#1c2028", "LCD module", "")
layer(0.4, "#fff", "gap", "")
layer(1.6, "#2f7d4f", "main board", "")
zb = z
R(ox, oy + z * K, Wd, CAV * K, "#f6f5f1", "#444", 0, .2)
R(ox + 30, oy + (zb + 2.4) * K, 120, BATT[2] * K, "#b9bcc4", "#666", 1, .2); T(ox + 90, oy + (zb + 2.4 + BATT[2]/2) * K + 1.2, "battery, 3.5 mm", "middle", 3.2, "#222", True)
for x_, w_, h_ in ((34, 8, 1.2), (50, 14, 2.2), (72, 6, 1.0), (88, 10, 1.8), (110, 16, 2.2), (134, 8, 1.4)):
    R(ox + x_, oy + zb * K, w_, h_ * K, "#555")
T(ox + 90, oy + (zb + 1.2) * K + 5.6, "", "middle", 2.6)
R(ox + 4, oy + zb * K, 18, 5.4 * K, "#555", "#222", .5, .2); T(ox + 13, oy + (zb + 2.7) * K + 1, "jack", "middle", 2.8, "#fff")
R(ox + 160, oy + zb * K, 14, 5.7 * K, "#e08a1c", "#222", .5, .2); T(ox + 167, oy + (zb + 2.9) * K + 1, "5.7", "middle", 2.8, "#fff")
R(ox + 26, oy + (zb + 2.4) * K - .6, 3, (BATT[2] + .4) * K, "#f0c040"); R(ox + 151, oy + (zb + 2.4) * K - .6, 3, (BATT[2] + .4) * K, "#f0c040")
z += CAV
R(ox, oy + z * K, Wd, BACK_T * K, "#787496", "#444", 0, .2); R(ox + 26, oy + (z - 1.0) * K, 3, 1.0 * K, "#787496"); R(ox + 151, oy + (z - 1.0) * K, 3, 1.0 * K, "#787496")
z += BACK_T
# labels on the right
lx = ox + Wd + 16
def lab(z0, z1, t, t2="", col="#222"):
    ym = oy + (z0 + z1) / 2 * K
    L(ox + Wd + 9.5, ym, lx - 1.5, ym, "#999")
    T(lx, ym + 1.1, t, "start", 3.2, col, True)
    if t2: T(lx + 46, ym + 1.1, t2, "start", 3.0, "#555")
lab(0, FRONT_T, "front shell", "%.1f mm" % FRONT_T)
lab(FRONT_T + FOAM, FRONT_T + FOAM + STACK, "screen + main board", "%.1f mm (measured on the sample)" % STACK)
lab(zb, zb + CAV, "parts and battery", "%.1f mm: tallest part 5.7 + 0.5 clear" % CAV)
lab(zb + CAV, zb + CAV + BACK_T, "back shell", "%.1f mm" % BACK_T)
dim_v(ox - 16, oy, oy + DEPTH * K, "%.1f mm" % DEPTH, -1)
T(ox + 90, oy + (zb + 2.4 + BATT[2]) * K + 3.4, "", "middle", 2.6)
T(ox + 22, oy + (zb + CAV) * K + BACK_T * K + 6, "yellow: ribs of the battery holder, part of the back shell. Grey blocks: parts under the battery, up to 2.2 mm tall.", "start", 3, "#555")
T(ox - 12, oy + DEPTH * K + 13, "Our 3D printed sample for the first board is 24.5 mm thick. The difference comes from the lower parts on V0.2 (no 9.3 mm headers) and a 3.5 mm battery instead of 8 mm.", "start", 3, "#555")
save("stack", 322, oy + DEPTH * K + 18)
print("case %.1f x %.1f x %.1f" % (W, H, DEPTH))
