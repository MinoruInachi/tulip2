# track — Super Off Road in a diorama: a full-screen stadium circuit
# out of the Kenney Racing Kit, four Car Kit vehicles (the race car,
# the truck, the suv, the van — atlas ids D23JE, WWC7U, 67DAK, 28JYE)
# lapping it, turning in 3D through every corner. The RED CAR IS
# YOURS: pad 0 drives it (dpad steers, A is the throttle, B brakes and
# backs up — and the keyboard IS pad 0 on a desktop, arrows + space/Z
# and X, surfer's own merge). The other three run the racing line.
#
# THE WHOLE STADIUM IS ONE MESH RENDER, and that is the app's load-
# bearing decision. surfer.mesh renders with a real perspective
# (MESH_CAM), so tiles rendered separately each get their own
# vanishing point and the road's edge lines shear at every seam.
# tools/gen_track.py therefore assembles the circuit — every road
# piece, grandstand and tree — into ONE .glb of glTF nodes on the
# kit's own 1-unit lattice, and build() bakes it in a single render
# into a full-screen background image: one projection, no seams, and
# the per-frame cost of the entire stage is nothing. The track mesh
# is destroyed the moment the bake lands.
#
# THE CARS ARE THE ONLY LIVE PIXELS: four small ARGB images
# re-rendered when a car's HEADING has turned enough to show
# (a straightaway costs no renders at all), placed by the same
# projection arithmetic mesh.c uses — reproduced here from the
# generator's META (bbox center + radius, computed exactly the way
# the loader normalizes) so a car's wheels sit on the road the bake
# drew. Perspective is honored twice: position through pw, and the
# SPRITE's scale carries pw too, so a car on the near straight is
# honestly bigger than one by the grandstands.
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
TILT = 38.0
CAM = 3.0                  # mesh.c's MESH_CAM, part of the projection
CL = 0.62                  # a car's length in track cells
YAW_TRIM = 90.0            # heading 0 (screen east) -> render yaw
# (calibrated off the VAN, whose cab cannot be misread — the race
# car's rear wing fooled the first pass and the field lapped in
# reverse)
TURN_STEP = 3.0            # degrees of heading a re-render is worth
CAR_PX = 96
R = 1.5                    # corner centerline radius, cells

# ---- the player's physics, tuned for feel not fact ----
# The throttle is an exponential approach to the surface's top speed
# (strong off the line, tapering at the top — how a motor reads), the
# grip model is two velocities in the CAR's frame (forward and slide:
# steering rotates the frame, the old velocity picks up a lateral
# component, and grip eats it — tight on tarmac, loose on the lawn),
# and the grass is a speed limit plus drag rather than a wall, Super
# Off Road's own bargain: the shortcut is allowed and it is slower.
ROAD_HALF = 0.55           # centerline to painted edge, cells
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
CARS = (("race", 2.05, -0.2, 0.0),
        ("truck", 1.90, 0.2, 1.7),
        ("suv", 1.96, -0.2, 3.9),
        ("van", 1.86, 0.2, 5.1))


def _segs():
    """The centerline, counterclockwise from the start line: straights
    and quarter arcs of radius R about the corner blocks' inner
    corners — the geometry gen_track.py's layout put on the ground."""
    segs = []

    def line(x0, z0, x1, z1):
        segs.append(("l", (x0, z0, x1, z1),
                     math.sqrt((x1 - x0) ** 2 + (z1 - z0) ** 2)))

    def arc(cx, cz, a0, a1):
        segs.append(("a", (cx, cz, a0, a1), abs(a1 - a0) * R))

    line(5.0, 5.5, 8.0, 5.5)
    arc(8.0, 4.0, math.pi / 2, 0.0)
    line(9.5, 4.0, 9.5, 2.0)
    arc(8.0, 2.0, 0.0, -math.pi / 2)
    line(8.0, 0.5, 2.0, 0.5)
    arc(2.0, 2.0, -math.pi / 2, -math.pi)
    line(0.5, 2.0, 0.5, 4.0)
    arc(2.0, 4.0, math.pi, math.pi / 2)
    line(2.0, 5.5, 5.0, 5.5)
    return segs, sum(s[2] for s in segs)


SEGS, LAP = _segs()


def path(s):
    """-> (x, z, heading): where the centerline is at arclength s and
    which way it points, heading as atan2(dz, dx)."""
    s %= LAP
    for kind, p, L in SEGS:
        if s > L:
            s -= L
            continue
        f = s / L
        if kind == "l":
            x0, z0, x1, z1 = p
            return (x0 + (x1 - x0) * f, z0 + (z1 - z0) * f,
                    math.atan2(z1 - z0, x1 - x0))
        cx, cz, a0, a1 = p
        a = a0 + (a1 - a0) * f
        d = 1.0 if a1 > a0 else -1.0
        return (cx + R * math.cos(a), cz + R * math.sin(a),
                math.atan2(d * math.cos(a), -d * math.sin(a)))
    x0, z0, x1, z1 = SEGS[0][1]
    return x0, z0, math.atan2(z1 - z0, x1 - x0)


def surface(x, z):
    """Signed distance from the track's CENTERLINE — one rect-distance,
    because the centerline is exactly the locus dist(p, [2,8]x[2,4])
    == R: the corner arcs are circles about that rectangle's corners
    and the straights run R off its sides, which is what the layout
    put on the ground. Negative is the infield side; |d| <= ROAD_HALF
    is tarmac."""
    dx = max(2.0 - x, 0.0, x - 8.0)
    dz = max(2.0 - z, 0.0, z - 4.0)
    return math.sqrt(dx * dx + dz * dz) - R


class Track(ui.App):
    def build(self):
        meta = track_models.META["track"]
        self.ctr, self.rad = meta["ctr"], meta["rad"]
        self.cT = math.cos(math.radians(TILT))
        self.sT = math.sin(math.radians(TILT))

        # fit the stadium to the screen: the projection is linear in
        # the render size, so the bbox corners in pw-scaled units say
        # exactly what S and the center must be
        lo, hi = meta["lo"], meta["hi"]
        us = [self._unit(x, y, z) for x in (lo[0], hi[0])
              for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
        uxs = [u[0] for u in us]
        uys = [u[1] for u in us]
        self.S = min(0.97 * W / (max(uxs) - min(uxs)),
                     0.96 * H / (max(uys) - min(uys)))
        self.CX = W / 2 - self.S * (max(uxs) + min(uxs)) / 2
        self.CY = H / 2 - self.S * (max(uys) + min(uys)) / 2

        # the bake: whole stadium, one render, then the mesh goes
        self.bg = surfer.image_new(W, H, 0, True)
        self.bg.fill(GRASS)
        tm = surfer.mesh(_glb("track"))
        tm.render(self.bg, TILT, 0, 0, self.S, self.CX, self.CY, True)
        self.bg.flush()
        tm.destroy()
        self.bg_spr = surfer.sprite(self.bg, 0, 0)
        self.ui.add(self.bg_spr)

        self.cars = []
        for i, (name, speed, lane, phase) in enumerate(CARS):
            cm = track_models.META[name]
            length = cm["hi"][2] - cm["lo"][2]
            img = surfer.image_new(CAR_PX, CAR_PX, 1, True)
            spr = surfer.sprite(img, 0, 0)
            self.ui.add(spr)
            c = {
                "mesh": surfer.mesh(_glb(name)),
                "img": img, "zero": bytes(len(memoryview(img))),
                "spr": spr, "speed": speed, "lane": lane,
                "phase": phase,
                # grid start: two by two behind the line
                "s": LAP - 0.95 * (i // 2) - 0.4 * (i % 2),
                # size: CL cells of screen through the car's own
                # normalization, per-pw applied at render
                "sc": CL * self.S * cm["rad"] / (self.rad * length),
                # wheels on the road: the render centers the car's
                # bbox center, which sits this far above the ground
                "lift": (cm["ctr"][1] - cm["lo"][1]) * (CL / length),
                "yaw": None, "z": 0.0,
            }
            if name == "race":
                # the player: free state on its grid slot, engine off
                x, z, hd = path(c["s"])
                c["x"] = x + lane * -math.sin(hd)
                c["zw"] = z + lane * math.cos(hd)
                c["hd"] = hd
                c["vp"] = c["vl"] = 0.0
                self.player = c
            self.cars.append(c)

        self.status = surfer.label("", 10, H - ui.px(22),
                                   surfer.rgb(235, 240, 250),
                                   ui.FONT_SMALL)
        self.ui.add(self.status)
        self.t = 0.0
        self.last_us = None
        self.f_us = 0
        self.f_n = 0
        self.said = -1.0

    # projection: mesh.c's own arithmetic, on the track's META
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

    def drive(self, c, dt):
        """One player step off pad 0. Returns (x, z, heading)."""
        p = surfer.pad(0)
        steer = (1 if p.right else 0) - (1 if p.left else 0)
        gas = p.a or p.up
        brake = p.b or p.down
        road = abs(surface(c["x"], c["zw"])) <= ROAD_HALF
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
        # the stadium's edge is the end of the world: stop, not bounce
        if not 0.3 <= c["x"] <= 9.7:
            c["x"] = min(9.7, max(0.3, c["x"]))
            vp *= 0.2
            vl = 0.0
        if not 0.2 <= c["zw"] <= 5.8:
            c["zw"] = min(5.8, max(0.2, c["zw"]))
            vp *= 0.2
            vl = 0.0
        c["vp"], c["vl"] = vp, vl
        c["s"] = 0.0                      # unused for the player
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

        for c in self.cars:
            if c is self.player:
                x, z, hd = self.drive(c, dt)
            else:
                # the swell: each car surges and eases on its own
                # phase, so the field spreads, bunches and trades
                # places
                c["s"] += dt * c["speed"] * (
                    1.0 + 0.22 * math.sin(self.t * 0.31 + c["phase"]))
                x, z, hd = path(c["s"])
                # lane: offset left of travel, plus a little wander
                off = c["lane"] + 0.045 * math.sin(
                    self.t * 1.7 + c["phase"] * 2.1)
                x += off * -math.sin(hd)
                z += off * math.cos(hd)
            sx, sy, pw = self.project(x, c["lift"], z)
            yaw = YAW_TRIM - math.degrees(hd)
            # a re-render is only owed when the heading has visibly
            # turned: a straightaway costs sprite moves and nothing
            # else, and the corners are where the 3D happens
            if c["yaw"] is None or abs(yaw - c["yaw"]) >= TURN_STEP:
                memoryview(c["img"])[:] = c["zero"]
                c["mesh"].render(c["img"], TILT, yaw, 0, c["sc"],
                                 CAR_PX / 2, CAR_PX / 2, True)
                c["img"].flush()
                c["yaw"] = yaw
            spr = c["spr"]
            spr.scale = pw
            half = CAR_PX * pw / 2
            spr.x_pos = int(sx - half)
            spr.y_pos = int(sy - half)
            spr.damage()
            c["z"] = z
        # painter's order among the cars: nearer z draws later. Four
        # sprites, so the re-add on an order CHANGE costs nothing
        # worth avoiding (the background never moves)
        order = tuple(sorted(range(4), key=lambda i: self.cars[i]["z"]))
        if order != getattr(self, "order", None):
            self.order = order
            for i in order:
                self.cars[i]["spr"].detach()
                self.ui.group.add(self.cars[i]["spr"])
            self.status.detach()
            self.ui.group.add(self.status)

        if self.t - self.said >= 0.5 and self.f_n:
            self.said = self.t
            self.status.set_text(
                "the RED car is yours: dpad steers, A gas, B brake"
                " - %.1f fps" % (1e6 * self.f_n / self.f_us))
            self.f_us = self.f_n = 0
        return True

    def closing(self):
        # sprites off the tree, then images, then meshes — the order
        # that never draws freed memory (lowpoly's rule)
        for c in self.cars:
            c["spr"].detach()
        self.bg_spr.detach()
        for c in self.cars:
            c["img"].destroy()
            c["mesh"].destroy()
        self.bg.destroy()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Track().present()
if __name__ == "__main__":
    ui.run_standalone()
