"""shaders -- the procedural drawing demos, in one window.

Replaces the separate `fire` and `noise` apps: one picture, a list of
demos down the left, four knobs under it whose MEANING changes with the
demo, a tint picker, and a speed knob. The generators are `c_shade`
(drivers/shade.c) plus the fire in `c_fire`; the filters are c_shade too.

**The demo table is the app.** Each entry is a name, how to draw it, and
four knob labels -- so adding a shader is a row here and a case in the C,
not a new screen. That is the whole reason the C takes four normalised
floats whatever the effect is.

**A FILTER NEEDS TWO BUFFERS and a generator needs one**, which is the
one thing a user of this has to understand. A filter reads neighbours of
pixels it is also writing, so it cannot work in place; the demos that
filter draw a source first and then run the filter into the shown image.
Two 512x336 images is 688 KB, which is why it is the app that owns them
and not the library.

**Speed is decoupled from the frame rate**, as in the old noise app: the
picture is redrawn only when its own period is due. Cheap shaders can run
at 60, an fBm at four octaves cannot, and the readout says what was asked
for and what was achieved so the knob cannot lie about the difference.

**What it costs**, MEASURED on the P4X at the full 512x336 (172k px),
one frame each -- and these are why the resolution ladder exists:

    static     5.5 ms     ppa blur    5.0 ms  (hardware)
    crt       36.8        feedback   22.4
    grade     39.0        gradient   50.1
    sobel     59.0        sdf        67.5
    plasma   125          blur      146
    value    208          bloom     183
    perlin   260          fire     1579

Only the static and the PPA blur run full-screen at any speed. The write
floor alone is ~5 ms of that, so those two are at it and everything else
is CPU on top.

AT THE DEFAULT RUNG (192x126) almost everything comes back:

    ppa blur   0.50 ms   static     0.13    feedback   1.9
    crt        4.1       grade      4.4     gradient   6.5
    sobel      7.2       sdf        9.0     blur      16.7
    plasma    16.9       bloom     20.9     value     28.8
    perlin    36.0       fire     220

-- so everything down to plasma holds 60, the noises hold 28-35, and only
the fire is stuck. And the cost is DEAD LINEAR in pixels: plasma over the
five rungs is 7.6 / 17.2 / 30.9 / 69.9 / 123.9 ms for 10.7k to 172k
pixels, a 16.3x spread over a 16x one.

A rung down is also worth something the numbers do not show: at 128x84
and 192x126 the render target FITS INTERNAL SRAM (fast=True gets it), and
above that it falls back to PSRAM.

**THE WOBBLE IS A DIFFERENT KIND OF SHADER**, and it is here to answer
whether a whole-screen post-effect is possible at all. It is: the picture
is shown through N horizontal strip sprites and each is offset in x, so
no CPU touches a pixel and the compositor does the work. Measured at the
FULL 1024x600 on the P4X, 16 strips cost 29.6 ms a frame and 32 cost
31.4 -- about 32 fps, against 16.5 ms for merely damaging the whole
screen. So it works and it halves the frame rate, because an offset band
damages both where it was and where it went: the bill is bandwidth, and
it is proportional to the AREA warped rather than to the effect. Over a
game's viewport or the NES's 256x240 it is cheap; over the whole panel it
is a deliberate trade.

THE PPA BLUR IS THE ONE TO NOTICE: full-screen it is 5.0 ms against the
CPU blur's 146 -- twenty-nine times quicker AND a wider blur, because it
is two scaled blits on the 2D engine instead of a kernel per pixel. That
is what surf_image_scale was added to surfer for.
"""

import time

import surfer
import ui

import c_fire
import c_shade

W, H = ui.W, ui.APP_H

BG = surfer.rgb(10, 10, 12)
INK = surfer.rgb(232, 230, 228)
DIM = surfer.rgb(140, 140, 148)
PANEL = surfer.rgb(28, 28, 34)
SEL = surfer.rgb(60, 60, 96)

# WHERE THE PICTURE GOES, and what is actually RENDERED into it are two
# different sizes, because on this board they have to be. Measured on the
# P4X at the full 512x336, plasma is 125 ms a frame and perlin fBm is
# 260 -- four and eight frames a second. A shader's cost is per PIXEL and
# the scale up to the window is the PPA's, which is free, so the ladder
# below is the knob that decides whether a demo moves at all.
#
# `+` and `-` walk it; the default is the rung where most of these run.
VIEW_W, VIEW_H = 512, 336
VIEW_X, VIEW_Y = 210, 64

SIZES = ((128, 84), (192, 126), (256, 168), (384, 252), (512, 336))
SIZE_DEFAULT = 1

LIST_X, LIST_W, ROW_H = 12, 184, 30

# name, kind, id, four knob labels ("" = knob unused)
#
# kind is "gen" (writes the shown image), "fire" (c_fire's own entry
# point), or "fil" (draws a source into the scratch image, then filters
# it into the shown one).
DEMOS = (
    ("fire",      "fire", 0,                 ("", "", "", "")),
    ("static",    "gen",  c_shade.STATIC,    ("cell w", "cell h", "", "")),
    ("value fBm", "gen",  c_shade.VALUE,     ("scale", "octaves", "drift", "")),
    ("perlin fBm", "gen", c_shade.PERLIN,    ("scale", "octaves", "drift", "")),
    ("plasma",    "gen",  c_shade.PLASMA,    ("scale", "warp", "", "")),
    ("gradient",  "gen",  c_shade.GRADIENT,  ("angle", "radial", "colour 2", "")),
    ("sdf shape", "gen",  c_shade.SDF,       ("shape", "size", "round", "soft")),
    ("blur",      "fil",  c_shade.BLUR,      ("passes", "", "", "")),
    ("bloom",     "fil",  c_shade.BLOOM,     ("threshold", "passes", "amount", "")),
    ("crt",       "fil",  c_shade.CRT,       ("scanline", "vignette", "fringe", "")),
    ("grade",     "fil",  c_shade.GRADE,     ("levels", "gain", "", "")),
    ("sobel",     "fil",  c_shade.SOBEL,     ("gain", "", "", "")),
    ("feedback",  "fil",  c_shade.FEEDBACK,  ("decay", "", "", "")),
    # not a c_shade filter at all: two SCALED BLITS through the PPA. Down
    # then up is a bilinear blur, and on this board the 2D engine does it
    # with no CPU per pixel -- the cheapest wide blur there is here.
    ("ppa blur",  "ppa",  0,                 ("radius", "", "", "")),
    # Not a pixel effect at all: the picture is shown through a stack of
    # horizontal STRIP SPRITES and each strip is offset in x. No CPU
    # touches a pixel -- moving a band is one attribute and the
    # compositor blits it. This is the whole-screen "in/out shader"
    # question answered in the affirmative, with a price tag; see the
    # header.
    ("wobble",    "warp", 0,                 ("amount", "speed", "strips",
                                              "")),
)

# What a wobble is made of. 16 and 32 measured within 6% of each other on
# the P4X (29.6 vs 31.4 ms full-screen) because the cost is BANDWIDTH --
# each offset band damages where it was and where it went -- so more
# strips buys smoothness nearly free until the PPA's ~85us-per-op floor
# takes over at 64 (51.2 ms).
WARP_STRIPS = (8, 12, 16, 24, 32)

# how far down the ppa blur goes before coming back up. Wider = blurrier,
# and the cost barely moves, because the work is two DMA passes and not a
# kernel per pixel.
PPA_MIN_DIV, PPA_MAX_DIV = 2, 16

# what a filter demo draws to filter. Plasma, because it has edges,
# gradients and bright spots -- everything a filter wants to show off.
FILTER_SOURCE = c_shade.PLASMA


class Shaders(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        self.demo = 0
        self.speed = 20
        self.tint = surfer.rgb(255, 200, 120)
        self.knob_v = [0.5, 0.5, 0.5, 0.5]
        self.render_us = 0
        self.next_draw = time.ticks_ms()
        self.made = 0
        self.made_fps = 0.0
        self.last_ms = time.ticks_ms()
        self.t0 = time.ticks_ms()

        self.title = surfer.label("shaders", 12, 8, INK, ui.FONT_MID)
        self.ui.add(self.title)
        self.status = surfer.label("", 210, 40, DIM, ui.FONT_SMALL)
        self.ui.add(self.status)

        # fast=True is the right ask even where it cannot be met: 344 KB
        # will not fit the P4X's ~49 KB of internal, and it falls back
        # silently, but a smaller VIEW would get it.
        self.size_i = SIZE_DEFAULT
        self.img = None
        self.src = None
        self.spr = None
        self.strips = []           # the wobble's band sprites
        self.warp_n = 0
        self.warp_t = 0
        self._make_images()        # clears strips, so they exist by here
        # the ppa blur's small buffer. Made at the WIDEST divisor and
        # used at whatever size the knob asks for -- a smaller image
        # inside a bigger allocation is still a valid scale target, and
        # remaking it per knob move would churn the heap for nothing.
        self.small = None
        self.small_div = 0
        self.ppa_hw = None

        self._demo_list()
        self._controls()
        self._select(0)

    def _make_images(self):
        """(Re)build the render target and the filters' second buffer at
        the current rung, and point the sprite at the new one.

        SPRITE FIRST, THEN IMAGES, always: an Image is not freed when
        Python drops it, and a sprite left pointing at freed pixels exits
        with status 0 and no traceback anywhere."""
        # The wobble's strips POINT AT self.img, so they go first too --
        # same rule, one level out.
        self._warp_strips(0)
        if self.spr:
            self.spr.detach()
            self.spr = None
        for a in ("img", "src", "small"):
            im = getattr(self, a, None)
            if im:
                im.destroy()
                setattr(self, a, None)
        self.small_div = 0

        w, h = SIZES[self.size_i]
        # fast=True: written every frame, which is the case that flag is
        # for. The small rungs FIT the P4X's internal SRAM (128x84 is
        # 22 KB) and the big ones fall back silently.
        self.img = surfer.image_new(w, h, 0, True)
        self.src = surfer.image_new(w, h, 0, True)
        self.spr = surfer.sprite(self.img, VIEW_X, VIEW_Y)
        self.spr.scale = float(VIEW_W) / w
        self.ui.add(self.spr)

    def _keys(self):
        for kind, text, _shift, _ctrl in surfer.keys():
            if kind != surfer.KEY_TEXT or not text:
                continue
            c = text[0].lower()
            if c in "+=" and self.size_i < len(SIZES) - 1:
                self.size_i += 1
                self._make_images()
            elif c == "-" and self.size_i > 0:
                self.size_i -= 1
                self._make_images()

    def _warp_strips(self, n):
        """Show the picture through `n` horizontal bands instead of one
        sprite, so each band can be moved on its own.

        The main sprite is HIDDEN rather than destroyed: it is what every
        other demo draws through, and destroying the node a demo switch is
        standing on is the launcher's rule all over again. Bands are
        rebuilt only when the count changes — 32 sprites is 32 of a pool
        the whole machine shares, so they are not made per frame.
        """
        if n == self.warp_n:
            return
        for sp in self.strips:
            sp.detach()
        del self.strips[:]
        self.warp_n = n
        if not n:
            self.spr.hidden = False
            return
        self.spr.hidden = True
        w, h = SIZES[self.size_i]
        band = max(1, h // n)
        scale = float(VIEW_W) / w
        for i in range(n):
            y = i * band
            # ONE SOURCE ROW OF OVERLAP, deliberately. The sprite scales
            # by a fraction (512/192 = 2.67), so a band's drawn height
            # rounds and consecutive bands do not tile — the first cut
            # drew a black hairline between every pair. Overlapping costs
            # one row drawn twice, which at this scale nobody can see, and
            # is the difference between a wobble and a venetian blind.
            tall = (band + 1) if i < n - 1 else h - y
            sp = surfer.sprite(self.img, VIEW_X,
                               VIEW_Y + int(y * scale))
            sp.set_src(0, y, w, tall)
            sp.scale = scale
            self.ui.add(sp)
            self.strips.append(sp)

    def _warp(self, p):
        """Offset each band. The whole effect, and it is four lines.

        A sine would be prettier and costs a table lookup per band per
        frame; the triangle here is arithmetic, and at eight to thirty-two
        bands nobody can tell. What matters for the measurement is that
        NO PIXEL IS TOUCHED — this is the compositor moving bands it was
        going to blit anyway.
        """
        amount = int(p[0] * 12) + 1
        self.warp_t += 1 + int(p[1] * 6)
        scale = float(VIEW_W) / SIZES[self.size_i][0]
        for i, sp in enumerate(self.strips):
            ph = (self.warp_t + i * 5) % 64
            tri = ph - 32 if ph < 32 else 96 - ph - 32
            sp.x_pos = VIEW_X + int(tri * amount * scale / 32)

    def _demo_list(self):
        self.rows = []
        for i, d in enumerate(DEMOS):
            y = VIEW_Y + i * ROW_H
            g = surfer.group(LIST_X, y)
            g.set_clip(LIST_W, ROW_H - 2)
            bg = surfer.rect(0, 0, LIST_W, ROW_H - 2, PANEL)
            g.add(bg)
            g.add(surfer.label(d[0], 10, (ROW_H - 2) // 2 - 9, INK,
                               ui.FONT_SMALL))

            def pick(phase, _x, _y, i=i):
                # a row only changes which demo draws -- no node is made
                # or destroyed -- so this is safe inside touch dispatch
                if phase == surfer.TOUCH_DOWN:
                    self._select(i)
            # the handler is on the GROUP, not the background rect: on a
            # rect the label on top of it is dead and only the gap round
            # it is tappable. The settings-font-list bug, twice learned.
            g.on_touch = pick
            self.ui.add(g)
            self.rows.append(bg)

    def _controls(self):
        x0 = VIEW_X + VIEW_W + 20
        self.ui.add(surfer.label("tint", x0, VIEW_Y, DIM, ui.FONT_SMALL))
        cp = surfer.colorpicker(x0, VIEW_Y + 20, 150)
        cp.value = self.tint

        def picked(v):
            self.tint = v
            self._draw()
        cp.callback = picked
        self.ui.add(cp)

        # four knobs for the demo's own parameters, plus speed
        self.knob_lbl = []
        self.knobs = []
        for i in range(4):
            ky = VIEW_Y + 200 + (i // 2) * 84
            kx = x0 + (i % 2) * 96
            l = surfer.label("", kx, ky, DIM, ui.FONT_SMALL)
            self.ui.add(l)
            self.knob_lbl.append(l)
            k = surfer.knob(kx, ky + 20, 56)
            self.ui.add(k)
            k.value = 0.5

            def moved(_v, i=i, k=k):
                self.knob_v[i] = k.value
                self._draw()
            k.callback = moved
            self.knobs.append(k)

        sy = VIEW_Y + 200 + 2 * 84
        self.ui.add(surfer.label("speed", x0, sy, DIM, ui.FONT_SMALL))
        sk = surfer.knob(x0, sy + 20, 56)
        self.ui.add(sk)
        sk.value = (self.speed - 1) / 59.0

        def sped(_v, k=sk):
            self.speed = 1 + int(k.value * 59 + 0.5)
        sk.callback = sped
        self.ui.add(surfer.label("+/- resolution, ^Q quit", x0, H - 26,
                                 DIM, ui.FONT_SMALL))

    def _leave_warp(self):
        if self.warp_n:
            self._warp_strips(0)

    def _select(self, i):
        self.demo = i
        for j, bg in enumerate(self.rows):
            bg.set_color(SEL if j == i else PANEL)
        for n, lbl in zip(DEMOS[i][3], self.knob_lbl):
            lbl.set_text(n)
        self._draw()

    def _draw(self):
        name, kind, which, _ = DEMOS[self.demo]
        t = time.ticks_diff(time.ticks_ms(), self.t0) / 1000.0
        p = self.knob_v
        if kind == "fire":
            self.render_us = c_fire.render(self.img, t, True)
        elif kind == "gen":
            self.render_us = c_shade.render(self.img, which, t,
                                            p[0], p[1], p[2], p[3], self.tint)
        elif kind == "warp":
            # The source is an ordinary generated picture; the effect is
            # entirely in how it is SHOWN, so the render cost here is just
            # the plasma and the warp is whatever the compositor charges.
            c_shade.render(self.img, FILTER_SOURCE, t, 0.3, 0.5, 0.5, 0.5,
                           self.tint)
            n = WARP_STRIPS[min(int(p[2] * len(WARP_STRIPS)),
                                len(WARP_STRIPS) - 1)]
            self._warp_strips(n)
            self._warp(p)
        elif kind == "ppa":
            # draw a source, scale it DOWN, then back UP. The round trip
            # through a smaller image is the blur; the PPA does both legs.
            c_shade.render(self.src, FILTER_SOURCE, t, 0.3, 0.5, 0.5, 0.5,
                           self.tint)
            div = PPA_MIN_DIV + int(p[0] * (PPA_MAX_DIV - PPA_MIN_DIV) + 0.5)
            if div != self.small_div:
                if self.small:
                    self.small.destroy()
                w, h = SIZES[self.size_i]
                self.small = surfer.image_new(max(2, w // div),
                                              max(2, h // div), 0, True)
                self.small_div = div
            a = time.ticks_us()
            hw = surfer.image_scale(self.small, self.src)
            surfer.image_scale(self.img, self.small)
            self.render_us = time.ticks_diff(time.ticks_us(), a)
            self.ppa_hw = hw
        else:
            # a filter needs something to filter: draw the source, then
            # run the filter from it into the image on screen. FEEDBACK is
            # the exception -- it accumulates into the shown image, so it
            # reads src and blends rather than replacing.
            c_shade.render(self.src, FILTER_SOURCE, t, 0.3, 0.5, 0.5, 0.5,
                           self.tint)
            self.render_us = c_shade.filter(self.img, self.src, which,
                                            p[0], p[1], p[2])
        self.spr.damage()
        self.made += 1

    def frame(self):
        self._keys()
        # anchored cadence, not "now + period": restarting the clock after
        # each draw beats against the host frame and loses up to half the
        # rate. ui.due() and the NES pacer do the same thing.
        now = time.ticks_ms()
        period = 1000 // self.speed
        if time.ticks_diff(now, self.next_draw) >= 0:
            self._draw()
            self.next_draw = time.ticks_add(self.next_draw, period)
            if time.ticks_diff(now, self.next_draw) > period:
                self.next_draw = time.ticks_add(now, period)

        dt = time.ticks_diff(time.ticks_ms(), self.last_ms)
        if dt >= 500:
            self.made_fps = self.made * 1000.0 / dt
            self.made = 0
            self.last_ms = time.ticks_ms()
            extra = ""
            if DEMOS[self.demo][1] == "ppa":
                extra = "   1/%d  %s" % (self.small_div,
                                         "HARDWARE" if self.ppa_hw else "cpu")
            w, h = SIZES[self.size_i]
            self.status.set_text(
                "%s   %dx%d (x%.1f)   %.2f ms   %d/s asked, %.1f done%s"
                % (DEMOS[self.demo][0], w, h, self.spr.scale,
                   self.render_us / 1000.0, self.speed, self.made_fps, extra))
        return True

    def closing(self):
        """Sprites before images: an Image is not freed when Python drops
        it, and one still being drawn from freed pixels exits with status
        0 and no traceback."""
        if self.spr:
            self.spr.detach()
            self.spr = None
        for a in ("img", "src", "small"):
            im = getattr(self, a, None)
            if im:
                im.destroy()
                setattr(self, a, None)
        return True


Shaders().present()
