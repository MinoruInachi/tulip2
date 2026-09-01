# isostage — an isometric platformer diorama out of the Kenney
# Platformer Kit (frozen via isostage_models, the same stripped bytes
# the asset service serves) — and it PLAYS ITSELF: the little
# oobi runs a scripted route, hops the coin arc, collects the heart,
# jumps the hill and takes the flag, then it all resets and loops.
# Drag turns the camera; pinch (or the wheel, the desktop's pinch)
# zooms.
#
# THE STAGE IS SPRITES, NOT A SCENE RENDER. Each unique model+angle is
# rendered ONCE into a transparent ARGB tile, and the stage is many
# sprites sharing those few images placed on an iso grid — so the 6x6
# floor costs one mesh render at build and per-sprite compositor ops
# after. The four ANIMATED pieces (coins, heart, star, the runner)
# re-render their SHARED image each frame: one render spins every coin
# at once, the coin sweep's economics.
#
# THE CAMERA IS A REBAKE, NOT A TRANSFORM. Rotating means every baked
# tile is wrong, so a drag re-renders the ~8 unique statics at the new
# yaw (quantized to STEP degrees — a rebake per pixel of drag would be
# absurd) and re-places everything; occlusion is kept honest by
# re-adding every sprite in depth order whenever the camera turns or
# the runner crosses a cell, since nodes draw in add order and that is
# the only lever surfer gives. ZOOM is the free half: sprite.scale (the
# PPA on the device) plus re-placement, no rebake at all.
#
# Gesture handling is pixie's, to the letter: contacts POLLED and taken
# as an argument (a test cannot put a synthetic finger on the HAL), a
# second finger cancels the rotate-drag rather than steering it, and
# the wheel is the trackpad's pinch.
import math
import time

import surfer

import ui

import isostage_models

W, H = ui.W, ui.APP_H
SKY = surfer.rgb(96, 158, 224)

TILT = 27.0
K = 65.0                 # grid pitch in px at zoom 1 (0.5 aspect for y)
ZH = 52.0                # z step in px at zoom 1
OX, OY = W // 2, 263     # where the stage's CENTER lands on screen
STEP = 15                # camera quantum, degrees: what a drag rebakes to
SPEED = 1.7              # runner, cells per second

# name -> (model, image px, render radius)
STATICS = {
    "block":  ("block-grass", 128, 56),
    "slope":  ("block-grass-large-slope", 152, 68),
    "tree":   ("tree-pine", 160, 74),
    "flag":   ("flag", 110, 50),
    "chest":  ("chest", 84, 38),
    "flower": ("flowers", 72, 32),
    "shroom": ("mushrooms", 64, 28),
    "fence":  ("fence-straight", 96, 44),
}

# The runner's route: (gx, gy, gz, hop) — z is where its FEET are, and
# hop arcs the segment INTO this waypoint (the coin row, and the two
# jumps up the hill). Collection is proximity, so passing a pickup's
# cell takes it.
PATH = [
    (0.0, 5.0, 1.0, 0),
    (1.0, 4.0, 1.0, 0),
    (2.0, 4.0, 1.0, 0),      # the heart
    (1.2, 3.0, 1.0, 0),
    (0.0, 2.0, 1.0, 0),      # coin
    (1.0, 2.0, 1.0, 1),      # coin (hop)
    (2.0, 2.0, 1.0, 1),      # coin (hop)
    (3.0, 2.0, 1.0, 1),      # coin (hop)
    (4.0, 2.0, 1.0, 1),      # coin
    (4.0, 1.0, 2.0, 1),      # jump onto the hill
    (4.0, 0.0, 3.0, 1),      # jump to the summit: the flag
]
CELEBRATE = 1.6              # seconds of spinning at the flag
FACE = 270.0                 # yaw trim so the runner faces its travel


def _zkey(th):
    """The painter's key: depth PLUS height, then height.

    Depth alone was the bug: the floor block one row nearer the runner
    has the larger depth, so its top face drew AFTER the runner and
    over the runner's lower half — from three of the eight camera
    quadrants the character stood in a hole in the grass, whole from
    the others. A thing standing ON a block is above every neighbouring
    top face at that level, so a unit of height has to buy a unit of
    depth: the classic iso rule (x + y + z on a 45-degree grid), with
    the depth axis already turned to the camera. A nearer block that is
    ALSO taller still wins, which is what a hill in front of the runner
    wants; the tiebreak keeps a column stacking bottom-up when the yaw
    lands on 0 or 90 and depths tie exactly."""
    return (th["depth"] + th["gz"], th["gz"])


class Isostage(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, SKY))
        self.cam = 45.0          # baked yaw; a drag moves it in STEPs
        self.zoom = 1.0
        self.drag = None         # (id, anchor x) of the rotating finger
        self.pinch = None        # (id_a, id_b, dist, zoom at start)

        self.timgs = {}
        for name, (fn, px, radius) in STATICS.items():
            img = surfer.image_new(px, px, 1, True)
            self.timgs[name] = (img, bytes(len(memoryview(img))), radius)
        # the animated four: shared images, re-rendered per frame
        for name, px in (("coin", 64), ("heart", 72), ("star", 72),
                         ("guy", 84)):
            img = surfer.image_new(px, px, 1, True)
            self.timgs[name] = (img, bytes(len(memoryview(img))),
                                px * 0.40)
        self.meshes = {n: surfer.mesh(isostage_models.MODELS[f])
                       for n, (f, _p, _r) in STATICS.items()}
        for n, f in (("coin", "coin-gold"), ("heart", "heart"),
                     ("star", "star"), ("guy", "character-oobi")):
            self.meshes[n] = surfer.mesh(isostage_models.MODELS[f])
        self.bake_statics()

        # ---- the stage: dicts so the runner and pickups can move/hide
        self.things = []

        def put(kind, gx, gy, gz, pickup=False):
            img = self.timgs[kind][0]
            spr = surfer.sprite(img, 0, 0)
            self.ui.add(spr)
            th = {"kind": kind, "img": img, "spr": spr, "gx": gx,
                  "gy": gy, "gz": gz, "pickup": pickup, "taken": False,
                  "depth": 0.0}
            self.things.append(th)
            return th

        for gx in range(6):
            for gy in range(6):
                put("block", gx, gy, 0)
        for gx, gy in ((3, 0), (4, 0), (3, 1), (4, 1)):
            put("block", gx, gy, 1)
        put("block", 4, 0, 2)
        put("flag", 4, 0, 3)
        put("slope", 2, 1, 1)
        for kind, gx, gy, gz in (("tree", 5, 4, 1), ("tree", 0, 0, 1),
                                 ("fence", 5, 0, 1), ("fence", 5, 1, 1),
                                 ("chest", 1, 5, 1), ("flower", 0, 4, 1),
                                 ("shroom", 5, 2, 1), ("flower", 2, 5, 1)):
            put(kind, gx, gy, gz)
        put("coin", 0, 2, 1, pickup=True)
        put("coin", 1, 2, 2, pickup=True)
        put("coin", 2, 2, 2, pickup=True)
        put("coin", 3, 2, 2, pickup=True)
        put("coin", 4, 2, 1, pickup=True)
        put("heart", 2, 4, 1, pickup=True)
        put("star", 5, 3, 2)     # decoration, off the route
        self.guy = put("guy", PATH[0][0], PATH[0][1], PATH[0][2])

        self.leg = 0             # which PATH segment the runner is on
        self.frac = 0.0
        self.cheer = 0.0         # >0: spinning at the flag
        self.face = 315.0        # render yaw, kept while standing
        self.t = 0.0
        self.guy_cell = None
        # the fps counter, lowpoly's shape: whole host frames edge to
        # edge, and the mesh renders inside them, said twice a second
        self.status = surfer.label("", 10, H - ui.px(22),
                                   surfer.rgb(235, 240, 250),
                                   ui.FONT_SMALL)
        self.ui.add(self.status)
        self.f_us = 0
        self.f_n = 0
        self.r_us = 0
        self.last_us = None
        self.said = -1.0
        self.relayout()
        self.reorder()
        self.spin_frame()

    # ------------------------------------------------------ placement
    def project(self, gx, gy, gz):
        a = math.radians(self.cam)
        u, v = gx - 2.5, gy - 2.5
        depth = u * math.sin(a) + v * math.cos(a)
        sx = OX + (u * math.cos(a) - v * math.sin(a)) * K * self.zoom
        sy = OY + depth * K * 0.5 * self.zoom - gz * ZH * self.zoom
        return sx, sy, depth

    def place(self, th):
        sx, sy, depth = self.project(th["gx"], th["gy"], th["gz"])
        th["spr"].x_pos = int(sx - th["img"].w * self.zoom / 2)
        th["spr"].y_pos = int(sy - th["img"].h * self.zoom / 2)
        th["spr"].scale = self.zoom
        th["depth"] = depth
        return depth

    def relayout(self):
        for th in self.things:
            self.place(th)

    def reorder(self):
        """The FULL re-sort: every sprite re-added in depth order and
        damaged. Nodes draw in add order — the only occlusion lever
        there is — and this costs a whole-scene compose (~50 ms on the
        P4X), so it is reserved for the one event that changes every
        depth at once: a camera step. A cell crossing takes
        reslot_guy() instead, and zoom takes neither — order is
        zoom-invariant."""
        for th in self.things:
            th["spr"].detach()
        self.order = sorted(self.things, key=_zkey)
        for th in self.order:
            self.ui.group.add(th["spr"])
            th["spr"].damage()
        # the counter stays on top — nodes draw in add order, atlas's
        # caption rule
        self.status.detach()
        self.ui.group.add(self.status)

    def reslot_guy(self):
        """Move ONLY the runner to its new depth slot.

        The statics' relative order cannot change while the camera
        stands still, so re-adding the tail after the runner's new slot
        in its existing order leaves every one of those sprites drawing
        IDENTICAL pixels — which is why only the runner is damaged.
        This is what a cell crossing costs now, instead of the full
        reorder's whole-scene compose: ~30 detach/add calls and one
        sprite's region."""
        order = self.order
        g = self.guy
        order.remove(g)
        key = _zkey(g)
        j = 0
        while j < len(order) and _zkey(order[j]) <= key:
            j += 1
        g["spr"].detach()
        for th in order[j:]:
            th["spr"].detach()
        self.ui.group.add(g["spr"])
        for th in order[j:]:
            self.ui.group.add(th["spr"])
        order.insert(j, g)
        g["spr"].damage()
        self.status.detach()
        self.ui.group.add(self.status)

    def bake_statics(self):
        for name, (fn, px, radius) in STATICS.items():
            img, zero, r = self.timgs[name]
            memoryview(img)[:] = zero
            self.meshes[name].render(img, TILT, self.cam, 0, r,
                                     px / 2, px / 2, True)
            img.flush()

    # ------------------------------------------------------ animation
    def spin_frame(self):
        t = self.t
        for name, spd, tilt in (("coin", 130.0, 14.0),
                                ("heart", 60.0, 18.0),
                                ("star", 90.0, 20.0)):
            img, zero, r = self.timgs[name]
            memoryview(img)[:] = zero
            self.meshes[name].render(img, tilt, t * spd, 0, r,
                                     img.w / 2, img.h / 2, True)
            img.flush()
        # the runner faces where it is going, in CAMERA terms — and a
        # celebration is a spin on the spot
        img, zero, r = self.timgs["guy"]
        yaw = self.face
        if self.cheer > 0:
            yaw = self.t * 460.0
        memoryview(img)[:] = zero
        self.meshes["guy"].render(img, 16.0, yaw, 0, r,
                                  img.w / 2, img.h / 2, True)
        img.flush()

    def step_guy(self, dt):
        if self.cheer > 0:
            self.cheer -= dt
            if self.cheer <= 0:
                for th in self.things:      # reset: the loop restarts
                    if th["pickup"]:
                        th["taken"] = False
                        th["spr"].hidden = False
                        th["spr"].damage()
                self.leg, self.frac = 0, 0.0
                g = self.guy
                g["gx"], g["gy"], g["gz"] = PATH[0][:3]
            return
        ax, ay, az, _h = PATH[self.leg]
        bx, by, bz, hop = PATH[self.leg + 1]
        seg = math.sqrt((bx - ax) ** 2 + (by - ay) ** 2) or 0.5
        self.frac += dt * SPEED / seg
        f = min(self.frac, 1.0)
        g = self.guy
        g["gx"] = ax + (bx - ax) * f
        g["gy"] = ay + (by - ay) * f
        g["gz"] = az + (bz - az) * f + (0.55 * 4 * f * (1 - f) if hop
                                        else 0.06 * abs(
                                            math.sin(self.t * 9)))
        self.face = (self.cam
                     - math.degrees(math.atan2(by - ay, bx - ax)) + FACE)
        if self.frac >= 1.0:
            self.frac = 0.0
            self.leg += 1
            if self.leg >= len(PATH) - 1:
                self.leg = len(PATH) - 2
                self.cheer = CELEBRATE
        # pickups: proximity takes them
        for th in self.things:
            if th["pickup"] and not th["taken"]:
                if (abs(th["gx"] - g["gx"]) < 0.5
                        and abs(th["gy"] - g["gy"]) < 0.5):
                    th["taken"] = True
                    th["spr"].hidden = True
                    th["spr"].damage()

    # ------------------------------------------------------- gestures
    def gestures(self, pts, wheel):
        """Contacts as an ARGUMENT, pixie's rule. One finger turns the
        camera; two pinch the zoom; the wheel is the desktop's pinch."""
        turned = zoomed = False
        if len(pts) >= 2:
            self.drag = None
            a, b = pts[0], pts[1]
            d = math.sqrt((a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) or 1.0
            if (self.pinch and self.pinch[0] == a[0]
                    and self.pinch[1] == b[0]):
                nz = max(0.4, min(2.0, self.pinch[3] * d / self.pinch[2]))
                if nz != self.zoom:
                    self.zoom = nz
                    zoomed = True
            else:
                self.pinch = (a[0], b[0], d, self.zoom)
        elif len(pts) == 1:
            self.pinch = None
            t = pts[0]
            if self.drag and self.drag[0] == t[0]:
                turn = (t[1] - self.drag[1]) * 0.4
                if abs(turn) >= STEP:
                    steps = int(turn / STEP)
                    self.cam = (self.cam + steps * STEP) % 360.0
                    self.drag = (t[0],
                                 self.drag[1] + steps * STEP / 0.4)
                    turned = True
                # the finger keeps its anchor until a step is earned
            else:
                self.drag = (t[0], t[1])
        else:
            self.drag = self.pinch = None
        # a wheel event is (x, y, dx, dy) — position AND delta, so a
        # caller can zoom about the pointer; here the whole diorama
        # zooms, so only dy matters
        for _x, _y, _dx, dy in wheel:
            if not dy:
                continue
            self.zoom = max(0.4, min(2.0, self.zoom * (1.1 if dy > 0
                                                       else 1 / 1.1)))
            zoomed = True
        if turned:
            self.bake_statics()
            self.relayout()
            self.reorder()
        elif zoomed:
            # zoom changes every position and no ORDER: a relayout is
            # enough, and the full reorder here was a whole-scene
            # compose per wheel notch
            self.relayout()

    # ---------------------------------------------------------- frame
    def frame(self):
        now_us = time.ticks_us()
        dt = 1.0 / 60
        if self.last_us is not None:
            step = time.ticks_diff(now_us, self.last_us)
            self.f_us += step
            self.f_n += 1
            # REAL time, not a frame count: the runner covers cells per
            # SECOND and the coins spin degrees per SECOND, so a frame
            # that took 33 ms advances the world 33 ms — the stage
            # plays at one speed whatever the fps is doing. Clamped
            # (ui._frame_dt's rule) so a stalled frame is a hiccup,
            # not a teleport.
            dt = min(0.25, step / 1e6)
        self.last_us = now_us
        self.t += dt
        self.gestures(surfer.touches(), surfer.wheel())
        self.step_guy(dt)
        # THE SHARED IMAGES ANIMATE AT A RATE THE ZOOM CAN AFFORD:
        # 30 Hz at zoom 1, stepping down to 15 as it grows. A damaged
        # sprite costs its on-screen AREA, repainted through EVERY
        # overlapping layer as a transformed blit — measured on the
        # P4X, zoom 2 with the set animating at 30 Hz was 73 ms a
        # frame, almost none of it the renders — so the damage RATE is
        # the one lever the app holds, and a big slow coin reads
        # exactly like a small fast one. The runner still MOVES every
        # frame; only the pictures update on the beat.
        # TWO bands, measured on the P4X twice over: the middle 20 Hz
        # band lost to the 15 Hz one at every zoom it covered (1.3 at
        # 20 Hz was slower than 1.5 at 15) — the animated area grows
        # faster than a one-step rate drop pays for. 30 Hz up close,
        # 15 Hz zoomed, nothing between.
        period = 2 if self.zoom <= 1.25 else 4
        self.phase = (getattr(self, "phase", 0) + 1) % period
        self.parity = self.phase == 0
        if self.parity:
            t0 = time.ticks_us()
            self.spin_frame()
            self.r_us += time.ticks_diff(time.ticks_us(), t0)
        g = self.guy
        self.place(g)
        cell = (int(g["gx"] + 0.5), int(g["gy"] + 0.5), int(g["gz"]))
        if cell != self.guy_cell:
            self.guy_cell = cell
            self.reslot_guy()
        if self.parity:
            for th in self.things:
                if th["kind"] in ("coin", "heart", "star", "guy"):
                    if not th["taken"]:
                        th["spr"].damage()
        if self.t - self.said >= 0.5 and self.f_n:
            self.said = self.t
            self.status.set_text(
                "%.1f fps - renders %.1f ms - drag spins, pinch zooms"
                % (1e6 * self.f_n / self.f_us,
                   self.r_us / self.f_n / 1000.0))
            self.f_us = self.f_n = self.r_us = 0
        return True

    def closing(self):
        # sprites off the tree, then the images, then the meshes —
        # lowpoly's order: a node outliving its image draws freed
        # memory, and a mesh is a C allocation with no finalizer
        for th in self.things:
            th["spr"].detach()
        for img, _z, _r in self.timgs.values():
            img.destroy()
        for m in self.meshes.values():
            m.destroy()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Isostage().present()
if __name__ == "__main__":
    ui.run_standalone()
