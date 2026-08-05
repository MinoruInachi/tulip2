"""fire -- a fragment shader, per pixel, in C, on the glass.

The classic Shadertoy fire: four-octave fbm over simplex-ish noise, a
bump-mapped distortion pass, a gradient into an orange ramp. The shader
is `c_fire` (drivers/fire.c); this is the window round it.

**It exists to answer a question, so it MEASURES.** The header shows the
shader's own microseconds, the host frame, and the pixel rate -- and
`+`/`-` walk the render resolution while it runs, which is the whole
experiment: a shader's cost is per PIXEL, and on the P4 the scale up to
the window costs nothing extra because the PPA does it.

**Rendered small and SCALED, deliberately.** nes.py's note says a scaled
sprite resamples and is soft, which for pixel art is a fault; for fire it
is free anti-aliasing, and it is what buys the resolution to run at all.
Quarter size is a sixteenth of the work.

`b` drops the distortion pass, which is three of the four fbm calls --
the honest way to see what that effect costs.

**WHAT IT ACTUALLY COSTS**, measured, best-of-5 on the shader alone:

    render     px      P4X on    P4X off   |  mac on   mac off
    80x52     4160     38.3 ms    10.0     |   0.74      0.18
    160x105  16800    154.6       40.6     |   2.65      0.61
    320x210  67200    618.1      163.3     |   8.43      2.09

Dead linear in pixels, as a shader should be: **0.11 Mpx/s** with the
distortion and **0.41** without, on the P4X. The Mac is ~72x quicker,
which is not a broken build -- the compiler is emitting hardware float
(rv32imafc, -mabi=ilp32f, -O2) and a 400 MHz in-order core against an
M-series is about that.

So the honest answer to "how fast are shaders here" is **roughly a
hundred thousand shaded pixels a second** for something this heavy: 16
noise evaluations and ~1000 float ops per pixel. Sixty frames a second
of it is ~1800 pixels. That is what the resolution ladder is for -- and
why the DEFAULT is the smallest rung.

The levers, in the order they are worth pulling: drop the distortion
(4x, measured); compute the distortion field at a QUARTER resolution and
interpolate, since a normal map is smooth and this is three of the four
fbm calls (untried, and the big one); fewer octaves in fbm (linear).
"""

import time

import surfer
import ui

import c_fire

W, H = ui.W, ui.APP_H

BG = surfer.rgb(8, 6, 10)
INK = surfer.rgb(232, 228, 224)
DIM = surfer.rgb(150, 140, 140)

# Where the picture goes on screen: a 4:3 window under the header, big
# enough to read the shape of the noise.
VIEW_W, VIEW_H = 640, 420
VIEW_X, VIEW_Y = (W - VIEW_W) // 2, 70

# Render sizes, smallest first. The window is fixed and the sprite scales
# whatever we render up to it -- so this ladder is a pure cost knob, and
# the numbers either side of it are the answer to "how fast".
#
# They are chosen to divide VIEW_W/VIEW_H tidily rather than to be round:
# an integer scale keeps the sprite's resampling honest.
SIZES = ((80, 52), (160, 105), (214, 140), (320, 210))
# The smallest rung, and deliberately: with the distortion on this is the
# only one that moves at all (18 fps against 5.8 at the next size up).
SIZE_DEFAULT = 0


class Fire(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        self.size_i = SIZE_DEFAULT
        self.img = None
        self.spr = None
        self.bump = True
        self.t0 = time.ticks_ms()

        self.frames = 0
        self.last_ms = time.ticks_ms()
        self.fps = 0.0
        self.shader_us = 0
        self.host_us = 0

        self.title = surfer.label("fire", 12, 8, INK, ui.FONT_MID)
        self.ui.add(self.title)
        self.status = surfer.label("", 12, 40, DIM, ui.FONT_SMALL)
        self.ui.add(self.status)
        self.help = surfer.label(
            "+/- resolution, b distortion on/off, ^Q quit",
            12, H - 26, DIM, ui.FONT_SMALL)
        self.ui.add(self.help)

        self._make_image()

    def _make_image(self):
        """(Re)build the render target at the current size.

        An Image is NOT freed when Python drops it -- only destroy() frees
        the pixels -- and a sprite outliving its image draws from freed
        memory, which exits with status 0 and no traceback. So: sprite
        first, then image, atlas.py's ordering rule.
        """
        if self.spr:
            self.spr.detach()
            self.spr = None
        if self.img:
            self.img.destroy()
            self.img = None

        w, h = SIZES[self.size_i]
        # fast=True asks for memory the CPU writes quickly -- and unlike
        # the NES's 114 KB frame, these fit: at 80x52 the image is 6.6 KB
        # and lands in internal SRAM on the P4X (verified at 0x4ff99d80),
        # which is what the ~49 KB of DMA-capable internal free there can
        # hold. It falls back silently at the larger rungs.
        self.img = surfer.image_new(w, h, 0, True)
        self.spr = surfer.sprite(self.img, VIEW_X, VIEW_Y)
        self.spr.scale = float(VIEW_W) / w
        self.ui.add(self.spr)

    def _keys(self):
        for kind, text, _shift in surfer.keys():
            if kind != surfer.KEY_TEXT or not text:
                continue
            c = text[0].lower()
            if c in "+=" and self.size_i < len(SIZES) - 1:
                self.size_i += 1
                self._make_image()
            elif c == "-" and self.size_i > 0:
                self.size_i -= 1
                self._make_image()
            elif c == "b":
                self.bump = not self.bump

    def frame(self):
        self._keys()

        a = time.ticks_us()
        t = time.ticks_diff(time.ticks_ms(), self.t0) / 1000.0
        self.shader_us = c_fire.render(self.img, t, self.bump)
        # Writing an image's pixels is invisible to the compositor -- it
        # tracks NODES -- so the sprite has to say it changed.
        self.spr.damage()
        self.host_us = time.ticks_diff(time.ticks_us(), a)

        self.frames += 1
        now = time.ticks_ms()
        dt = time.ticks_diff(now, self.last_ms)
        if dt >= 500:
            self.fps = self.frames * 1000.0 / dt
            self.frames = 0
            self.last_ms = now
            w, h = SIZES[self.size_i]
            px = w * h
            self.status.set_text(
                "%dx%d (%d px, x%.1f)   shader %.2f ms   %.1f Mpx/s   "
                "%.1f fps   distortion %s"
                % (w, h, px, self.spr.scale, self.shader_us / 1000.0,
                   px / max(1.0, float(self.shader_us)),
                   self.fps, "on" if self.bump else "off"))
        return True

    def closing(self):
        """An Image outlives Python's reference to it; the sprite has to go
        first or it draws from freed pixels."""
        if self.spr:
            self.spr.detach()
            self.spr = None
        if self.img:
            self.img.destroy()
            self.img = None
        return True


Fire().present()
