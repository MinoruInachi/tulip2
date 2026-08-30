# Spinning low-poly glTF models — Kenney starter-kit art through
# surfer.mesh(), which loads a real .glb and flat-shades it in C.
#
# The drawing follows the machine's own economy end to end: each model
# renders SMALL (REND px square) into an RGB565 Image the C rasterizer
# owns per call, and the sprite's .scale does the enlarging — the PPA's
# SRM block on the device, i.e. free — so +/- changes how big a model is
# on screen without changing what a frame costs. The renders happen in
# frame() on the app's own call (never the compose path), one
# img.flush() after the last write per image, then sprite.damage(): the
# NES app's contract exactly.
#
# Drag spins everything (sideways) and tilts it (up and down);
# `c` toggles backface culling, and the readout shows what each choice
# costs, measured — the models' materials all say doubleSided (a
# UnityGLTF export habit), and on closed models like these culling
# draws the same picture for roughly half the fill.
import time

import surfer

import ui

import lowpoly_models

W, H = ui.W, ui.APP_H
BG = surfer.rgb(24, 26, 38)

REND = 160            # render-target size; the sprite scales it up
SPEED = (40, 24, 16)  # degrees per second, one lazy Susan each


class Lowpoly(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        pitch = W // len(lowpoly_models.MODELS)
        size = min(pitch - 10, H - ui.px(60))
        self.base = size / REND
        self.zoom = 1.0
        self.models = []      # (mesh, img, spr, phase)
        top = (H - ui.px(40) - size) // 2
        for i, (name, glb, tex) in enumerate(lowpoly_models.MODELS):
            m = surfer.mesh(glb, tex)
            img = surfer.image_new(REND, REND, 0, True)   # RGB565, fast
            spr = surfer.sprite(img, 0, 0)
            spr.scale = self.base
            self.ui.add(spr)
            self.models.append((m, img, spr, i * 120.0))
            lb = surfer.label("%s - %d tris" % (name, m.tris), 0, 0,
                              surfer.rgb(160, 165, 185), ui.FONT_SMALL)
            self.ui.add(lb)
            lb.x_pos = pitch * i + (pitch - lb.w) // 2
            lb.y_pos = top + size + ui.px(8)
        self.pitch, self.top, self.size = pitch, top, size
        self.place()

        self.status = surfer.label("", 10, H - ui.px(22),
                                   surfer.rgb(120, 125, 150), ui.FONT_SMALL)
        self.ui.add(self.status)

        self.tilt = 18.0
        self.spin = 0.0       # the drag's contribution, on top of time
        self.cull = True
        self.drag = None      # (id, x, y) of the finger being followed
        self.acc_us = 0
        self.acc_n = 0
        self.said = -1.0

    def place(self):
        """Sprites centered in their columns at the current zoom."""
        for i, (_m, _img, spr, _ph) in enumerate(self.models):
            spr.scale = self.base * self.zoom
            px = int(REND * spr.scale)
            spr.x_pos = self.pitch * i + (self.pitch - px) // 2
            spr.y_pos = self.top + (self.size - px) // 2
            spr.damage()

    def frame(self):
        # one finger steers: sideways spins, up and down tilts
        pts = surfer.touches()
        if pts:
            t = pts[0]
            if self.drag and self.drag[0] == t[0]:
                self.spin += (t[1] - self.drag[1]) * 0.5
                self.tilt = max(-80.0, min(80.0,
                                self.tilt + (t[2] - self.drag[2]) * 0.3))
            self.drag = (t[0], t[1], t[2])
        else:
            self.drag = None

        for kind, text, _s, _c in surfer.keys():
            if kind != surfer.KEY_TEXT:
                continue
            if text in ("+", "="):
                self.zoom = min(4.0, self.zoom * 1.25)
                self.place()
            elif text == "-":
                self.zoom = max(0.25, self.zoom / 1.25)
                self.place()
            elif text == "c":
                self.cull = not self.cull

        t = self.ui.now()
        t0 = time.ticks_us()
        for i, (m, img, spr, phase) in enumerate(self.models):
            img.fill(BG)
            m.render(img, self.tilt, t * SPEED[i] + phase + self.spin, 0,
                     REND * 0.46, REND / 2, REND / 2, self.cull)
            img.flush()
            spr.damage()
        self.acc_us += time.ticks_diff(time.ticks_us(), t0)
        self.acc_n += 1

        if t - self.said >= 1.0 and self.acc_n:
            self.said = t
            self.status.set_text(
                "%.1f ms for %d tris - cull %s (c) - +/- scale (%.2fx) - "
                "drag to spin" % (self.acc_us / self.acc_n / 1000.0,
                                  sum(m.tris for m, _i, _s, _p in self.models),
                                  "on" if self.cull else "off",
                                  self.base * self.zoom))
            self.acc_us = self.acc_n = 0
        return True

    def closing(self):
        # nes.py's order: sprite off the tree BEFORE its image goes — a
        # node left drawing a destroyed image exits with status 0 and no
        # traceback anywhere. The meshes are C allocations with no
        # finalizer, so quitting without this would leak them too.
        for m, img, spr, _ph in self.models:
            spr.detach()
            img.destroy()
            m.destroy()
        self.models = []


Lowpoly().present()
if __name__ == "__main__":
    ui.run_standalone()
