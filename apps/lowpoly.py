# Spinning low-poly glTF models — Kenney starter-kit art through
# surfer.mesh(), which loads a real .glb and flat-shades it in C.
#
# The drawing follows the machine's own economy end to end: each model
# renders into an RGB565 Image the C rasterizer owns per call, and the
# sprite's .scale fits it to the column — the PPA's SRM block on the
# device, i.e. free. The renders happen in frame() on the app's own
# call (never the compose path), one img.flush() after the last write
# per image, then sprite.damage(): the NES app's contract exactly.
#
# +/- change the RENDER-TARGET size up and down a ladder, at a constant
# on-screen size — sprite scaling is free, so the render target is the
# only size that costs anything, and the fps readout is the experiment:
# fill cost is per source pixel, so it moves with the SQUARE of the
# step. The app also runs UNCAPPED while it is on screen (frame_rate(0)
# skips the hal's vsync wait — parallax's take-and-hand-back pair, the
# other way), so the counter can read above the panel's own rate
# instead of pinning at it. What that costs is tear-freedom, which a
# speed test does not miss.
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

RENDS = (48, 64, 96, 128, 160, 224, 320, 448)   # the +/- ladder
REND0 = 160           # where the ladder starts
SPEED = (40, 24, 16)  # degrees per second, one lazy Susan each


class Lowpoly(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        pitch = W // len(lowpoly_models.MODELS)
        size = min(pitch - 10, H - ui.px(60))
        self.rend = REND0
        self.meshes = []      # (mesh, phase) — outlive a target rebuild
        self.models = []      # (mesh, img, spr, phase) — this target's
        top = (H - ui.px(40) - size) // 2
        for i, (name, glb, tex) in enumerate(lowpoly_models.MODELS):
            m = surfer.mesh(glb, tex)
            self.meshes.append((m, i * 120.0))
            lb = surfer.label("%s - %d tris" % (name, m.tris), 0, 0,
                              surfer.rgb(160, 165, 185), ui.FONT_SMALL)
            self.ui.add(lb)
            lb.x_pos = pitch * i + (pitch - lb.w) // 2
            lb.y_pos = top + size + ui.px(8)
        self.pitch, self.top, self.size = pitch, top, size
        self.retarget()

        self.status = surfer.label("", 10, H - ui.px(22),
                                   surfer.rgb(120, 125, 150), ui.FONT_SMALL)
        self.ui.add(self.status)

        self.tilt = 18.0
        self.spin = 0.0       # the drag's contribution, on top of time
        self.cull = True
        self.drag = None      # (id, x, y) of the finger being followed
        self.acc_us = 0       # render time inside frame()
        self.f_us = 0         # whole host frames, measured edge to edge
        self.f_n = 0
        self.last_us = None
        self.said = -1.0

    def retarget(self):
        """Rebuild the render targets at self.rend, same screen size.

        Sprites off the tree BEFORE their images go (nes.py's order),
        then fresh images and sprites; the meshes ride across untouched.
        """
        for _m, img, spr, _ph in self.models:
            spr.detach()
            img.destroy()
        self.models = []
        scale = self.size / self.rend
        for i, (m, phase) in enumerate(self.meshes):
            img = surfer.image_new(self.rend, self.rend, 0, True)
            spr = surfer.sprite(img, 0, 0)
            spr.scale = scale
            px = int(self.rend * scale)
            spr.x_pos = self.pitch * i + (self.pitch - px) // 2
            spr.y_pos = self.top + (self.size - px) // 2
            self.ui.add(spr)
            spr.damage()
            self.models.append((m, img, spr, phase))
        self.last_us = None   # the rebuild frame is nobody's fps

    def activate(self):
        ui.frame_rate(0)      # uncapped: no vsync wait while measuring

    def deactivate(self):
        ui.release_frame_rate()

    def frame(self):
        # the whole host frame, edge to edge — compose included
        now_us = time.ticks_us()
        if self.last_us is not None:
            self.f_us += time.ticks_diff(now_us, self.last_us)
            self.f_n += 1
        self.last_us = now_us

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
                i = RENDS.index(self.rend)
                if i + 1 < len(RENDS):
                    self.rend = RENDS[i + 1]
                    self.retarget()
            elif text == "-":
                i = RENDS.index(self.rend)
                if i:
                    self.rend = RENDS[i - 1]
                    self.retarget()
            elif text == "c":
                self.cull = not self.cull

        t = self.ui.now()
        r = self.rend
        t0 = time.ticks_us()
        for i, (m, img, spr, phase) in enumerate(self.models):
            img.fill(BG)
            m.render(img, self.tilt, t * SPEED[i] + phase + self.spin, 0,
                     r * 0.46, r / 2, r / 2, self.cull)
            img.flush()
            spr.damage()
        self.acc_us += time.ticks_diff(time.ticks_us(), t0)

        if t - self.said >= 0.5 and self.f_n:
            self.said = t
            self.status.set_text(
                "%.1f fps - render %.1f ms - %dpx targets (+/-) - "
                "cull %s (c) - drag to spin"
                % (1e6 * self.f_n / self.f_us,
                   self.acc_us / self.f_n / 1000.0,
                   r, "on" if self.cull else "off"))
            self.acc_us = self.f_us = self.f_n = 0

        return True

    def closing(self):
        # nes.py's order: sprite off the tree BEFORE its image goes — a
        # node left drawing a destroyed image exits with status 0 and no
        # traceback anywhere. The meshes are C allocations with no
        # finalizer, so quitting without this would leak them too.
        for m, img, spr, _ph in self.models:
            spr.detach()
            img.destroy()
        for m, _ph in self.meshes:
            m.destroy()
        self.models = []
        self.meshes = []


Lowpoly().present()
if __name__ == "__main__":
    ui.run_standalone()
