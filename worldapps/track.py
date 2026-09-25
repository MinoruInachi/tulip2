# track — Super Sprint in a diorama: eight of Atari's circuits, the
# road drawn as a wide ribbon on a lawn, four Car Kit vehicles (the
# race car, the truck, the suv, the van — atlas ids D23JE, WWC7U,
# 67DAK, 28JYE) lapping it, turning in 3D through every hairpin. The
# RED CAR IS YOURS: pad 0 drives it (dpad steers, A is the throttle,
# B brakes and backs up — and the keyboard IS pad 0 on a desktop,
# arrows + space/Z and X, surfer's own merge). The other three run
# the racing line, on lanes wide enough to pass each other. The
# button in the corner (or `t`) steps to the next track.
#
# THE ROAD IS A RIBBON, NOT A MESH. The first version assembled the
# circuit out of Kenney Racing Kit tiles and baked it as one .glb —
# and the kit's two pieces, a straight and a 2x2 corner, can make a
# rounded rectangle and nothing else. Super Sprint's tracks are
# hairpins, combs and a crossover, so each is a list of WAYPOINTS
# here, run through a closed Catmull-Rom spline, resampled at an even
# pitch along its length, and drawn into the full-screen background
# as ONE polygon: the left edge forward, the right edge back. surfer's
# fill is nonzero-winding, so where the ribbon crosses itself (track
# 3) the overlap unions instead of leaving a hole, and the whole road
# lands with no seam anywhere. Every edge point goes through the same
# perspective the cars use (mesh.c's projection, reproduced from the
# generator's META), so the road is honestly wider at the near edge
# — a flat surface in the cars' own 3D frame.
#
# THE SAME RIBBON, DRAWN FLAT AT 16 PX A CELL, IS THE ROAD MASK: one
# pixel read answers "is this tarmac", which is what the player's grip
# and speed limit ask every frame. A distance-to-polyline would be
# hundreds of square roots a frame on the device; the mask is one
# index into a buffer, and it cannot disagree with the picture because
# it is the picture, unprojected.
#
# THE CARS ARE THE ONLY LIVE PIXELS: the player's car is a small ARGB
# image re-rendered when its HEADING has turned enough to show (a
# straightaway costs no renders at all); the three CPU cars are strips
# of CPU_HEADINGS headings rendered at build, picked with set_src, so a
# render (6.8 ms on the P4X) is never more than one car's. Each is
# placed by the projection and
# scaled by its pw, so a car on the near straight is honestly bigger
# than one at the far edge. Their size on screen is HELD at what the
# stadium build drew — CAR_LEN_PX — whatever the world's cell comes
# out at, so a bigger track does not mean smaller cars.
#
# THE TREES ARE SPRITES TOO, NOT PART OF THE BAKE — because a tree in
# the background is a tree every car drives in front of, whichever
# side of it the car is on. They ride the same painter's order as the
# cars, by z, so a car passing behind a trunk goes behind it. Three
# each tree is rendered once, AT its own pw, into an image of its own:
# not a shared render scaled by the sprite, because surfer re-scales a
# scaled sprite whole for every dirty rect it touches, every frame
# (~1.2 ms per tree per rect on the P4X). At scale 1 a still sprite is
# one blend of what a car's damage uncovers.
#
# A REORDER MOVES ONLY WHAT IS OUT OF ORDER, and it is the biggest cost
# this app had. The first version re-added every car, every tree, the
# status line and the button whenever the z-sort changed at all -- a
# car passing a tree on the far side of the lawn included -- and a
# detach and re-add damages each node's whole rect, so the next compose
# was ~41 ms on the P4X, on one frame in eight. Measured with a probe
# on tulip.profile: 31 fps, p90 frame 56 ms. Order only matters where
# two sprites OVERLAP on screen, so _restack checks the car pairs that
# touch and moves the smallest set that fixes them (see its docstring);
# the cars and trees live in a layer group of their own so none of this
# ever touches the status line or the button above them.
import io
import math
import time

import deflate
import surfer

import ui

import track_models


def _glb(name):
    """A model's real .glb bytes: the generator stores them DEFLATED,
    because 448 KB of raw models is what overflowed the P4X's app
    partition by 20 KB — the flash pays 125 KB and this inflates at
    build time only."""
    return deflate.DeflateIO(io.BytesIO(track_models.MODELS[name]),
                             deflate.ZLIB).read()


W, H = ui.W, ui.APP_H
GRASS = surfer.rgb(96, 150, 80)
ASPHALT = surfer.rgb(50, 48, 62)
EDGE = surfer.rgb(198, 202, 214)
WHITE = surfer.rgb(240, 240, 240)
BLACK = surfer.rgb(24, 24, 28)
INK = surfer.rgb(235, 240, 250)
BTN = surfer.rgb(60, 70, 110)
TILT = 38.0
CAM = 3.0                  # mesh.c's MESH_CAM, part of the projection
CAR_LEN_PX = 50.6          # a car's length on screen at pw 1: what the
                           # stadium build drew, and held
YAW_TRIM = 90.0            # heading 0 (screen east) -> render yaw
# (calibrated off the VAN, whose cab cannot be misread — the race
# car's rear wing fooled the first pass and the field lapped in
# reverse)
TURN_STEP = 3.0            # degrees of heading a re-render of the
                           # PLAYER's car is worth; it is the only car
                           # rendered live (6.8 ms a render on the P4X)
CPU_HEADINGS = 24          # the other three are pre-rendered at this
                           # many headings at build and picked with
                           # set_src -- no 3D in the frame loop at all
CAR_PX = 96

GW, GD = 11.0, 9.0         # the world, in cells: x right, z toward you
ROAD_HALF = 0.6            # centerline to edge — 1.2 cells, four cars
EDGE_W = 0.045             # the pale kerb outside it, cells
DS = 0.05                  # centerline sample pitch, cells
SUB = 10                   # spline samples per waypoint span
MASK_PX = 16               # the road mask's resolution, px per cell
TREES = 9
TREE_CLEAR = 0.85          # a tree's base stands this far off the
                           # centerline: just off the kerb
TREE_SCALE = 1.15          # the kit's large tree, a little fuller
TREE_YAWS = (0, 40, 80)    # the trees cycle through these yaws

# ---- the player's physics, tuned for feel not fact ----
# The throttle is an exponential approach to the surface's top speed
# (strong off the line, tapering at the top — how a motor reads), the
# grip model is two velocities in the CAR's frame (forward and slide:
# steering rotates the frame, the old velocity picks up a lateral
# component, and grip eats it — tight on tarmac, loose on the lawn),
# and the grass is a speed limit plus drag rather than a wall, Super
# Off Road's own bargain: the shortcut is allowed and it is slower.
ACCEL = 2.3                # throttle authority, cells/s^2
VMAX_ROAD = 2.7            # cells/s — the AI cruises ~2, so you can win
VMAX_GRASS = 1.0
VREV = 0.9                 # reverse, cells/s
COAST = 0.45               # engine braking + rolling drag, cells/s^2
BRAKE = 3.4                # cells/s^2
GRASS_DRAG = 1.6           # /s, on top of the grass's low ceiling
STEER = 3.3                # rad/s at speed; a parked car cannot turn
GRIP_ROAD = 7.0            # /s decay of the slide component
GRIP_GRASS = 2.4

# per car: base speed (cells/s), lane offset (cells, + is track-left),
# and the phase of a slow speed swell so the field trades places
CARS = (("race", 2.05, -0.3, 0.0),
        ("truck", 1.90, 0.3, 1.7),
        ("suv", 1.96, -0.1, 3.9),
        ("van", 1.86, 0.1, 5.1))

# ---- the circuits: Super Sprint's eight, traced off the arcade's
# track sheet by eye. Waypoints in (u, v), 0..1 across and down the
# world; the first is the start line and the second says which way the
# field goes. Two lanes side by side are ~0.2 apart — 1.8 cells, which
# leaves a wall between two 1.2-cell roads — and a hairpin is two
# waypoints across the turn, so the spline rounds it wider than the
# road (a turn tighter than ROAD_HALF folds the inner edge over).
TRACKS = (
    # 1: the outer loop, and a channel up the middle that runs under
    # the top bar and back down the diagonal — the "2"
    ("1", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.30), (0.08, 0.75),
           (0.18, 0.92), (0.35, 0.92), (0.40, 0.75), (0.40, 0.50),
           (0.55, 0.42), (0.75, 0.42), (0.68, 0.58), (0.58, 0.75),
           (0.68, 0.92), (0.85, 0.92), (0.92, 0.75), (0.92, 0.28),
           (0.85, 0.08))),
    # 2: the loop with a "6" in it — in off the bottom, once round the
    # pillar, out to the right side
    ("2", ((0.50, 0.08), (0.18, 0.08), (0.08, 0.25), (0.08, 0.78),
           (0.18, 0.92), (0.42, 0.92), (0.50, 0.78), (0.42, 0.62),
           (0.30, 0.50), (0.36, 0.34), (0.52, 0.30), (0.66, 0.38),
           (0.70, 0.55), (0.72, 0.75), (0.82, 0.92), (0.92, 0.78),
           (0.92, 0.25), (0.85, 0.08))),
    # 3: the figure eight — the road crosses itself below the middle,
    # which is the whole reason the fill is nonzero-winding
    ("3", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.25), (0.10, 0.42),
           (0.30, 0.50), (0.60, 0.62), (0.80, 0.78), (0.75, 0.90),
           (0.55, 0.92), (0.30, 0.92), (0.12, 0.88), (0.10, 0.75),
           (0.25, 0.66), (0.55, 0.50), (0.80, 0.38), (0.90, 0.28),
           (0.88, 0.12), (0.70, 0.08))),
    # 4: the "@" — in off the bottom, once round a pillar, and out
    # through the right side
    ("4", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.30), (0.08, 0.80),
           (0.20, 0.92), (0.50, 0.92), (0.60, 0.78), (0.50, 0.62),
           (0.35, 0.58), (0.28, 0.44), (0.38, 0.30), (0.55, 0.32),
           (0.63, 0.45), (0.75, 0.56), (0.86, 0.70), (0.92, 0.55),
           (0.92, 0.25), (0.85, 0.08))),
    # 5: the comb — two fingers off the left side, joined by hairpins
    ("5", ((0.50, 0.08), (0.85, 0.08), (0.92, 0.20), (0.92, 0.80),
           (0.85, 0.92), (0.20, 0.92), (0.08, 0.80), (0.10, 0.65),
           (0.25, 0.62), (0.65, 0.62), (0.75, 0.52), (0.65, 0.42),
           (0.28, 0.42), (0.15, 0.30), (0.20, 0.10))),
    # 6: the S — across the middle, back along the lower channel,
    # then the bottom straight
    ("6", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.25), (0.08, 0.45),
           (0.20, 0.50), (0.70, 0.50), (0.80, 0.60), (0.70, 0.72),
           (0.35, 0.72), (0.25, 0.82), (0.35, 0.92), (0.82, 0.92),
           (0.92, 0.80), (0.92, 0.22), (0.85, 0.08))),
    # 7: two diagonal channels off the right side, a slanted S
    ("7", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.25), (0.08, 0.80),
           (0.20, 0.92), (0.80, 0.92), (0.92, 0.80), (0.90, 0.68),
           (0.75, 0.64), (0.40, 0.58), (0.28, 0.50), (0.40, 0.42),
           (0.75, 0.36), (0.90, 0.30), (0.92, 0.18), (0.82, 0.08))),
    # 8: the maze — three vertical channels with alternating hairpins
    ("8", ((0.50, 0.08), (0.15, 0.08), (0.08, 0.20), (0.08, 0.85),
           (0.18, 0.92), (0.30, 0.85), (0.30, 0.40), (0.41, 0.30),
           (0.52, 0.40), (0.52, 0.72), (0.63, 0.82), (0.74, 0.72),
           (0.74, 0.25), (0.85, 0.12))),
)


def _spline(way):
    """A closed Catmull-Rom through the waypoints, SUB samples a span,
    in world cells."""
    n = len(way)
    out = []
    for i in range(n):
        p0, p1, p2, p3 = way[i - 1], way[i], way[(i + 1) % n], \
            way[(i + 2) % n]
        for k in range(SUB):
            t = k / SUB
            t2 = t * t
            t3 = t2 * t
            pt = []
            for d, scale in ((0, GW), (1, GD)):
                a, b, c, e = p0[d], p1[d], p2[d], p3[d]
                v = 0.5 * (2 * b + (c - a) * t
                           + (2 * a - 5 * b + 4 * c - e) * t2
                           + (3 * b - a - 3 * c + e) * t3)
                pt.append(v * scale)
            out.append(pt)
    return out


def _centerline(way):
    """-> (xs, zs, hs, lap): the spline resampled every DS cells of
    arclength, with the heading at each sample. Uniform pitch is what
    makes path() an index rather than a search."""
    dense = _spline(way)
    n = len(dense)
    xs, zs = [], []
    carry = 0.0
    for i in range(n):
        x0, z0 = dense[i]
        x1, z1 = dense[(i + 1) % n]
        seg = math.sqrt((x1 - x0) ** 2 + (z1 - z0) ** 2)
        d = carry
        while d < seg:
            f = d / seg
            xs.append(x0 + (x1 - x0) * f)
            zs.append(z0 + (z1 - z0) * f)
            d += DS
        carry = d - seg
    m = len(xs)
    hs = [math.atan2(zs[(i + 1) % m] - zs[i - 1],
                     xs[(i + 1) % m] - xs[i - 1]) for i in range(m)]
    return xs, zs, hs, m * DS


class Track(ui.App):
    def build(self):
        self.cT = math.cos(math.radians(TILT))
        self.sT = math.sin(math.radians(TILT))
        # the world frame: mesh.c normalizes a model about its bbox
        # center to radius 1, and the cars were calibrated against a
        # stadium mesh that way — so the lawn gets a center and a
        # radius of its own and the same arithmetic projects it
        self.ctr = (GW / 2, 0.0, GD / 2)
        self.rad = math.sqrt((GW / 2) ** 2 + (GD / 2) ** 2)
        us = [self._unit(x, 0.0, z) for x in (0.0, GW) for z in (0.0, GD)]
        uxs = [u[0] for u in us]
        uys = [u[1] for u in us]
        self.S = min(0.985 * W / (max(uxs) - min(uxs)),
                     0.975 * H / (max(uys) - min(uys)))
        self.CX = W / 2 - self.S * (max(uxs) + min(uxs)) / 2
        self.CY = H / 2 - self.S * (max(uys) + min(uys)) / 2
        self.px_cell = self.S / self.rad         # px per cell at pw 1
        # a car's length in CELLS, so it draws CAR_LEN_PX long
        self.cl = CAR_LEN_PX / self.px_cell

        self.bg = surfer.image_new(W, H, 0, True)
        self.bg_spr = surfer.sprite(self.bg, 0, 0)
        self.ui.add(self.bg_spr)
        # the cars and the trees, between the lawn and the chrome:
        # _restack re-adds inside this group, so the status line and
        # the button stay on top without ever being moved
        self.layer = surfer.group(0, 0)
        self.ui.add(self.layer)
        self.stack = []
        self.mask = surfer.image_new(int(GW * MASK_PX), int(GD * MASK_PX))
        self.mask_mv = memoryview(self.mask)
        self.decor = {n: surfer.mesh(_glb(n)) for n in
                      ("treeLarge", "flagCheckers")}
        self.props = []

        self.cars = []
        for name, speed, lane, phase in CARS:
            cm = track_models.META[name]
            length = cm["hi"][2] - cm["lo"][2]
            live = name == "race"
            n = 1 if live else CPU_HEADINGS
            img = surfer.image_new(CAR_PX * n, CAR_PX, 1, True)
            spr = surfer.sprite(img, 0, 0)
            self.layer.add(spr)
            c = {
                "mesh": surfer.mesh(_glb(name)),
                "img": img, "live": live, "cell": None,
                "zero": bytes(len(memoryview(img))) if live else None,
                "spr": spr, "speed": speed, "lane": lane,
                "phase": phase, "s": 0.0,
                # size: cl cells of screen through the car's own
                # normalization, per-pw applied at render
                "sc": self.cl * self.S * cm["rad"] / (self.rad * length),
                # wheels on the road: the render centers the car's
                # bbox center, which sits this far above the ground
                "lift": (cm["ctr"][1] - cm["lo"][1]) * (self.cl / length),
                "yaw": None, "z": 0.0, "i": len(self.cars),
                "bb": (0, 0, 0, 0),
            }
            if live:
                self.player = c
            else:
                # the heading strip: one cell per heading, rendered once
                memoryview(img)[:] = bytes(len(memoryview(img)))
                for k in range(n):
                    c["mesh"].render(img, TILT, k * 360.0 / n, 0, c["sc"],
                                     (k + 0.5) * CAR_PX, CAR_PX / 2, True)
                img.flush()
                spr.set_src(0, 0, CAR_PX, CAR_PX)
            self.cars.append(c)
            self.stack.append(c)

        # the track button: a GROUP with the handler on it (a handler
        # on the rect leaves the word dead), asking rather than acting
        # — the rebake destroys nothing, but the rule costs nothing
        # either
        bw, bh = ui.px(150), ui.px(34)
        g = surfer.group(W - bw - 8, 6)
        g.set_clip(bw, bh)
        g.add(surfer.rect(0, 0, bw, bh, BTN))
        self.btn_label = surfer.label("", 10, 7, INK, ui.FONT_SMALL)
        g.add(self.btn_label)

        def tap(phase, _x, _y):
            if phase == surfer.TOUCH_DOWN:
                self.want = (self.track + 1) % len(TRACKS)
        g.on_touch = tap
        self.ui.add(g)
        self.btn = g

        self.status = surfer.label("", 10, H - ui.px(22), INK,
                                   ui.FONT_SMALL)
        self.ui.add(self.status)
        self.t = 0.0
        self.last_us = None
        self.f_us = 0
        self.f_n = 0
        self.said = -1.0
        self.sorted = False
        self.track = -1
        self.want = 0
        self.set_track(0)

    # projection: mesh.c's own arithmetic, on the world's frame
    def _unit(self, wx, wy, wz):
        nx = (wx - self.ctr[0]) / self.rad
        ny = (wy - self.ctr[1]) / self.rad
        nz = (wz - self.ctr[2]) / self.rad
        vx = nx
        vy = self.cT * ny - self.sT * nz
        vz = self.sT * ny + self.cT * nz
        pw = CAM / max(0.05, CAM - vz)
        return vx * pw, -vy * pw, pw

    def project(self, wx, wy, wz):
        ux, uy, pw = self._unit(wx, wy, wz)
        return self.CX + ux * self.S, self.CY + uy * self.S, pw

    # ------------------------------------------------------ the road
    def path(self, s):
        """-> (x, z, heading) at arclength s along the centerline."""
        s %= self.lap
        i = int(s / DS)
        f = s / DS - i
        j = (i + 1) % self.n
        return (self.xs[i] + (self.xs[j] - self.xs[i]) * f,
                self.zs[i] + (self.zs[j] - self.zs[i]) * f,
                self.hs[i])

    def on_road(self, x, z):
        mx, mz = int(x * MASK_PX), int(z * MASK_PX)
        if not (0 <= mx < self.mask.w and 0 <= mz < self.mask.h):
            return False
        o = mz * self.mask.stride + mx * 2
        return (self.mask_mv[o] | self.mask_mv[o + 1]) != 0

    def _edges(self, i, half=ROAD_HALF):
        """The road's left and right edge at sample i, world (x, z)."""
        nx, nz = -math.sin(self.hs[i]), math.cos(self.hs[i])
        return ((self.xs[i] + half * nx, self.zs[i] + half * nz),
                (self.xs[i] - half * nx, self.zs[i] - half * nz))

    def set_track(self, k):
        """Lay out track k: the centerline, the mask, the bake, and the
        field back on the grid."""
        self.track = self.want = k
        name, way = TRACKS[k]
        self.xs, self.zs, self.hs, self.lap = _centerline(way)
        self.n = len(self.xs)
        # the ribbon, once per point budget: left edge forward, right
        # edge back — one polygon, nonzero-filled
        step = max(1, (2 * self.n) // 3900 + 1)
        idx = list(range(0, self.n, step))
        L = [self._edges(i)[0] for i in idx]
        R = [self._edges(i)[1] for i in idx]
        # the mask, flat: 16 px a cell
        self.mask.fill(0)
        self.mask.poly([(x * MASK_PX, z * MASK_PX) for x, z in L]
                       + [(x * MASK_PX, z * MASK_PX)
                          for x, z in reversed(R)], 0xffff)
        # the bake, projected. THE EDGE IS A WIDER RIBBON UNDERNEATH,
        # not a line on top: a stroke along the inner edge of a hairpin
        # loops where the offset folds over, and at the crossover it
        # runs straight across the other road's tarmac. A pale ribbon
        # EDGE_W wider with the asphalt over it shows only where the
        # asphalt does not reach, which is exactly the edge
        self.bg.fill(GRASS)
        pL = [self.project(x, 0.0, z)[:2]
              for x, z in (self._edges(i, ROAD_HALF + EDGE_W)[0]
                           for i in idx)]
        pR = [self.project(x, 0.0, z)[:2]
              for x, z in (self._edges(i, ROAD_HALF + EDGE_W)[1]
                           for i in idx)]
        self.bg.poly(pL + pR[::-1], EDGE)
        pL = [self.project(x, 0.0, z)[:2] for x, z in L]
        pR = [self.project(x, 0.0, z)[:2] for x, z in R]
        self.bg.poly(pL + pR[::-1], ASPHALT)
        self._start_line()
        self.bg.flush()
        self.bg_spr.damage()
        self._dress(k)
        self.sorted = False
        self.btn_label.set_text("track %s of %d  >" % (name, len(TRACKS)))
        # the field: two by two behind the line
        for i, c in enumerate(self.cars):
            c["s"] = self.lap - 0.95 * (i // 2) - 0.4 * (i % 2)
            c["yaw"] = None
            c["cell"] = None
            if c is self.player:
                x, z, hd = self.path(c["s"])
                c["x"] = x + c["lane"] * -math.sin(hd)
                c["zw"] = z + c["lane"] * math.cos(hd)
                c["hd"] = hd
                c["vp"] = c["vl"] = 0.0

    def _start_line(self):
        """A checkered strip across the road at s=0, two rows of six."""
        rows = (0, 2, 4)
        for r in range(2):
            a, b = rows[r], rows[r + 1]
            la, ra = self._edges(a)
            lb, rb = self._edges(b)
            for k in range(6):
                f0, f1 = k / 6.0, (k + 1) / 6.0
                pts = []
                for (l, rr), f in ((la, ra), f0), ((la, ra), f1), \
                        ((lb, rb), f1), ((lb, rb), f0):
                    x = l[0] + (rr[0] - l[0]) * f
                    z = l[1] + (rr[1] - l[1]) * f
                    pts.append(self.project(x, 0.0, z)[:2])
                self.bg.poly(pts, WHITE if (k + r) % 2 else BLACK)

    def _dress(self, k):
        """Trees on the lawn just off the kerb, and the flag by the
        line — as SPRITES in self.props, so the painter's sort below
        can put a car behind a trunk. A tree stays TREE_CLEAR off the
        centerline so its base is never on the road."""
        for pr in self.props:
            pr["spr"].destroy()
        for pr in self.props:
            pr["img"].destroy()
        self.stack = [t for t in self.stack if t in self.cars]
        self.props = []
        step = 4
        cx = self.xs[::step]
        cz = self.zs[::step]
        spots = []
        pitch = 0.75
        nx, nz = int((GW - 1.2) / pitch), int((GD - 1.2) / pitch)
        for ix in range(nx + 1):
            for iz in range(nz + 1):
                h = (ix * 7 + iz * 13 + k * 5) % 11
                x = 0.6 + ix * pitch + (h / 11.0 - 0.5) * 0.5
                z = 0.6 + iz * pitch + ((h * 3) % 11 / 11.0 - 0.5) * 0.5
                if not (0.5 < x < GW - 0.5 and 0.5 < z < GD - 0.5):
                    continue
                d2 = min((x - px) ** 2 + (z - pz) ** 2
                         for px, pz in zip(cx, cz))
                if d2 < TREE_CLEAR * TREE_CLEAR:
                    continue
                if any((x - sx) ** 2 + (z - sz) ** 2 < 1.6 * 1.6
                       for sx, sz in spots):
                    continue
                spots.append((x, z))
                if len(spots) >= TREES:
                    break
            if len(spots) >= TREES:
                break
        for i, (x, z) in enumerate(spots):
            self._place("treeLarge", TREE_YAWS[i % len(TREE_YAWS)],
                        TREE_SCALE, x, z)
        # the flag beside the line, off the road's left edge
        lx, lz = self._edges(0)[0]
        nx_, nz_ = -math.sin(self.hs[0]), math.cos(self.hs[0])
        self._place("flagCheckers", 0, 1.0,
                    lx + 0.35 * nx_, lz + 0.35 * nz_)

    def _place(self, name, yaw, scale, x, z):
        """One dressing sprite at world (x, z), its base on the
        ground: the image holds the model's bbox center, which sits
        lift above the base, and the sprite's scale is its pw."""
        m = track_models.META[name]
        lift = (m["ctr"][1] - m["lo"][1]) * scale
        sx, sy, pw = self.project(x, lift, z)
        # rendered AT its pw rather than scaled to it: a scaled sprite
        # is re-scaled whole into scratch for every dirty rect it
        # touches, every frame -- measured ~1.2 ms per tree per rect on
        # the P4X, for a picture that never changes. At scale 1 it is
        # one blend of the visible part.
        r = m["rad"] * self.px_cell * scale * pw
        px = int(2 * r) + 6
        img = surfer.image_new(px, px, 1, True)
        memoryview(img)[:] = bytes(len(memoryview(img)))
        self.decor[name].render(img, TILT, yaw, 0, r,
                                px / 2, px / 2, True)
        img.flush()
        spr = surfer.sprite(img, 0, 0)
        spr.x_pos = int(sx - px / 2)
        spr.y_pos = int(sy - px / 2)
        self.layer.add(spr)
        x0, y0 = spr.x_pos, spr.y_pos
        pr = {"spr": spr, "img": img, "z": z, "x": x,
              "i": len(self.cars) + len(self.props),
              "bb": (x0, y0, x0 + px, y0 + px)}
        self.props.append(pr)
        self.stack.append(pr)

    # ------------------------------------------------------ driving
    def drive(self, c, dt):
        """One player step off pad 0. Returns (x, z, heading)."""
        p = surfer.pad(0)
        steer = (1 if p.right else 0) - (1 if p.left else 0)
        gas = p.a or p.up
        brake = p.b or p.down
        road = self.on_road(c["x"], c["zw"])
        vmax = VMAX_ROAD if road else VMAX_GRASS
        grip = GRIP_ROAD if road else GRIP_GRASS
        vp, vl = c["vp"], c["vl"]
        if gas:
            vp += ACCEL * max(0.0, 1.0 - vp / vmax) * dt
        elif brake:
            if vp > 0.12:
                vp = max(0.0, vp - BRAKE * dt)
            else:
                # from a stop, the brake is reverse — its own gentle
                # exponential, so backing off the grass feels driven
                vp -= ACCEL * 0.5 * max(0.0, 1.0 + vp / VREV) * dt
        else:
            drag = (COAST + 0.4 * abs(vp)) * dt
            if vp > 0:
                vp = max(0.0, vp - drag)
            else:
                vp = min(0.0, vp + drag)
        if not road and vp > 0:
            vp = max(0.0, vp - vp * GRASS_DRAG * dt)   # the lawn grabs
        if steer and (vp or vl):
            # no turning a parked car; reversing steers mirrored, the
            # way wheels do
            d = (STEER * min(1.0, abs(vp) / 0.7) * dt * steer *
                 (1 if vp >= 0 else -1))
            c["hd"] += d
            # rotating the car rotates the FRAME: the old velocity
            # picks up a slide component...
            vp, vl = vp + vl * d, vl - vp * d
        vl *= max(0.0, 1.0 - grip * dt)   # ...and the grip eats it
        ch, sh = math.cos(c["hd"]), math.sin(c["hd"])
        c["x"] += (ch * vp - sh * vl) * dt
        c["zw"] += (sh * vp + ch * vl) * dt
        # the lawn's edge is the end of the world: stop, not bounce
        if not 0.3 <= c["x"] <= GW - 0.3:
            c["x"] = min(GW - 0.3, max(0.3, c["x"]))
            vp *= 0.2
            vl = 0.0
        if not 0.3 <= c["zw"] <= GD - 0.3:
            c["zw"] = min(GD - 0.3, max(0.3, c["zw"]))
            vp *= 0.2
            vl = 0.0
        c["vp"], c["vl"] = vp, vl
        return c["x"], c["zw"], c["hd"]

    def frame(self):
        now_us = time.ticks_us()
        dt = 1.0 / 60
        if self.last_us is not None:
            step = time.ticks_diff(now_us, self.last_us)
            self.f_us += step
            self.f_n += 1
            dt = min(0.25, step / 1e6)   # real time, isostage's rule
        self.last_us = now_us
        self.t += dt

        # `t` steps the track from a keyboard; the button asked
        # through self.want, and this is where either is answered
        for k in surfer.keys():
            if k[0] == surfer.KEY_TEXT and k[1] in ("t", "T"):
                self.want = (self.track + 1) % len(TRACKS)
        if self.want != self.track:
            self.set_track(self.want)

        for c in self.cars:
            if c is self.player:
                x, z, hd = self.drive(c, dt)
            else:
                # the swell: each car surges and eases on its own
                # phase, so the field spreads, bunches and trades
                # places
                c["s"] += dt * c["speed"] * (
                    1.0 + 0.22 * math.sin(self.t * 0.31 + c["phase"]))
                x, z, hd = self.path(c["s"])
                # lane: offset left of travel, plus a little wander
                off = c["lane"] + 0.06 * math.sin(
                    self.t * 1.7 + c["phase"] * 2.1)
                x += off * -math.sin(hd)
                z += off * math.cos(hd)
            sx, sy, pw = self.project(x, c["lift"], z)
            yaw = YAW_TRIM - math.degrees(hd)
            # the player's car re-renders when its heading has visibly
            # turned; the others step through their pre-rendered
            # strip. A straightaway costs sprite moves and nothing else
            if not c["live"]:
                # the nearest pre-rendered heading; set_src damages
                # itself, and only when the cell actually changes
                step = 360.0 / CPU_HEADINGS
                k = int((yaw % 360.0) / step + 0.5) % CPU_HEADINGS
                if k != c["cell"]:
                    c["cell"] = k
                    c["spr"].set_src(k * CAR_PX, 0, CAR_PX, CAR_PX)
                    c["yaw"] = k * step
            elif c["yaw"] is None or abs(yaw - c["yaw"]) >= TURN_STEP:
                memoryview(c["img"])[:] = c["zero"]
                c["mesh"].render(c["img"], TILT, yaw, 0, c["sc"],
                                 CAR_PX / 2, CAR_PX / 2, True)
                c["img"].flush()
                c["yaw"] = yaw
                # new pixels are the one change surfer cannot see; a
                # move or a rescale damages itself, and a car that sat
                # still used to be repainted every frame for nothing
                c["spr"].damage()
            spr = c["spr"]
            spr.scale = pw
            half = CAR_PX * pw / 2
            spr.x_pos = int(sx - half)
            spr.y_pos = int(sy - half)
            c["z"] = z
            x0, y0 = spr.x_pos, spr.y_pos
            side = int(2 * half) + 1
            c["bb"] = (x0, y0, x0 + side, y0 + side)
        self._restack()

        if self.t - self.said >= 0.5 and self.f_n:
            self.said = self.t
            self.status.set_text(
                "the RED car is yours: dpad steers, A gas, B brake;"
                " t is the next track - %.1f fps"
                % (1e6 * self.f_n / self.f_us))
            self.f_us = self.f_n = 0
        return True

    @staticmethod
    def _key(t):
        # nearer z draws later; the index breaks a tie the same way
        # from both sides, or two cars level with each other would
        # swap places every frame
        return (t["z"], t["i"])

    def _restack(self):
        """Painter's order among the cars AND the dressing, by moving
        as little as possible.

        A group draws its children in the order they were added and the
        only move there is is detach + re-add, which puts a sprite on
        TOP. So: find each car pair that overlaps on screen and is the
        wrong way round, and take the one that should be on top. Moving
        it up puts it above everything, including overlapping sprites
        that should still be above IT, so those join the set too,
        transitively. The set is then re-added in z order; everything
        it overlaps that stayed behind is farther away by construction,
        and pairs that do not overlap cannot be seen to be wrong.

        The trees never move, so a tree-tree pair is right once and
        stays right: only pairs with a car in them are checked. A new
        track resets `sorted` and gets one full sort instead."""
        st = self.stack
        key = self._key
        if not self.sorted:
            self.sorted = True
            move = st
        else:
            pos = {}
            for n, t in enumerate(st):
                pos[t["i"]] = n
            move = []
            moving = set()
            for c in self.cars:
                a = c["bb"]
                for t in st:
                    if t is c:
                        continue
                    b = t["bb"]
                    if (a[0] >= b[2] or b[0] >= a[2] or a[1] >= b[3]
                            or b[1] >= a[3]):
                        continue
                    lo, hi = (c, t) if key(c) < key(t) else (t, c)
                    if pos[lo["i"]] > pos[hi["i"]] and hi["i"] not in moving:
                        moving.add(hi["i"])
                        move.append(hi)
            if not move:
                return
            # the closure: whatever overlaps a mover and belongs above it
            n = 0
            while n < len(move):
                m = move[n]
                a = m["bb"]
                for t in st:
                    if t["i"] in moving or key(t) < key(m):
                        continue
                    b = t["bb"]
                    if not (a[0] >= b[2] or b[0] >= a[2] or a[1] >= b[3]
                            or b[1] >= a[3]):
                        moving.add(t["i"])
                        move.append(t)
                n += 1
        move = sorted(move, key=key)
        moving = set(t["i"] for t in move)
        keep = [t for t in st if t["i"] not in moving]
        for t in move:
            t["spr"].detach()
            self.layer.add(t["spr"])
        self.stack = keep + move

    def closing(self):
        # sprites off the tree, then images, then meshes — the order
        # that never draws freed memory (lowpoly's rule)
        for c in self.cars:
            c["spr"].detach()
        for pr in self.props:
            pr["spr"].destroy()
        self.bg_spr.detach()
        for c in self.cars:
            c["img"].destroy()
            c["mesh"].destroy()
        for pr in self.props:
            pr["img"].destroy()
        for m in self.decor.values():
            m.destroy()
        self.bg.destroy()
        self.mask.destroy()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Track().present()
if __name__ == "__main__":
    ui.run_standalone()
