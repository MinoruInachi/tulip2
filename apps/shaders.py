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

THE PPA BLUR IS THE ONE TO NOTICE: full-screen it is 5.0 ms against the
CPU blur's 146 -- twenty-nine times quicker AND a wider blur, because it
is two scaled blits on the 2D engine instead of a kernel per pixel. That
is what surf_image_scale was added to surfer for.

**AND THE LAST ROW IS YOURS.** "your C" compiles `shader.c` out of the
user's drawer with the machine's own C compiler (`cc`, drivers/cc.c) and
calls its `shade()` for every frame. The file is written the first time
the row is picked, so there is something to change; `edit("shader.c")`,
save, come back, and the app compiles it again -- it watches the file's
size and mtime on the status line's own half-second cadence, so nothing
has to be told. A program that will not compile leaves the LAST GOOD one
drawing and puts the compiler's line and reason under the picture: an
editor on one screen and a blank rectangle on the other is not a loop
anybody keeps going round.
"""

import array

import time

import surfer
import ui

import c_fire
import c_shade
import cc
import fs

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BG = surfer.rgb(10, 10, 12)
INK = surfer.rgb(232, 230, 228)
DIM = surfer.rgb(140, 140, 148)
BAD = surfer.rgb(255, 120, 100)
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
VIEW_W, VIEW_H = F(512), F(336)
VIEW_X, VIEW_Y = F(210), F(64)

SIZES = ((128, 84), (192, 126), (256, 168), (384, 252), (512, 336))
SIZE_DEFAULT = 1

LIST_X, LIST_W, ROW_H = F(12), F(184), F(30)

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
    # shader.c from the user's drawer, compiled here: see the docstring
    ("your C",    "user", 0,                 ("p[0]", "p[1]", "p[2]", "p[3]")),
)

USER_FILE = "shader.c"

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

        self.title = surfer.label("shaders", F(12), F(8), INK, ui.FONT_MID)
        self.ui.add(self.title)
        self.status = surfer.label("", F(210), F(40), DIM, ui.FONT_SMALL)
        self.ui.add(self.status)

        # fast=True is the right ask even where it cannot be met: 344 KB
        # will not fit the P4X's ~49 KB of internal, and it falls back
        # silently, but a smaller VIEW would get it.
        self.size_i = SIZE_DEFAULT
        self.img = None
        self.src = None
        self.spr = None
        self._make_images()
        # the ppa blur's small buffer. Made at the WIDEST divisor and
        # used at whatever size the knob asks for -- a smaller image
        # inside a bigger allocation is still a valid scale target, and
        # remaking it per knob move would churn the heap for nothing.
        self.small = None
        self.small_div = 0
        self.ppa_hw = None

        # "your C": the compiled program, what the file looked like when
        # it was compiled, and the six ints shade() is handed
        self.user_path = fs.root() + USER_FILE
        self.user_prog = None
        self.user_stamp = None
        self.user_err = ""
        self.user_p = array.array("i", [0] * 6)
        # two labels because a label's colour is baked: one says how to
        # change the program, the other says why it did not compile
        self.hint = surfer.label("", VIEW_X, VIEW_Y + VIEW_H + F(10), DIM,
                                 ui.FONT_SMALL)
        self.ui.add(self.hint)
        self.err = surfer.label("", VIEW_X, VIEW_Y + VIEW_H + F(32), BAD,
                                ui.FONT_SMALL)
        self.ui.add(self.err)

        self._demo_list()
        self._controls()
        self._select(0)

    def _make_images(self):
        """(Re)build the render target and the filters' second buffer at
        the current rung, and point the sprite at the new one.

        SPRITE FIRST, THEN IMAGES, always: an Image is not freed when
        Python drops it, and a sprite left pointing at freed pixels exits
        with status 0 and no traceback anywhere."""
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

    def _demo_list(self):
        self.rows = []
        for i, d in enumerate(DEMOS):
            y = VIEW_Y + i * ROW_H
            g = surfer.group(LIST_X, y)
            g.set_clip(LIST_W, ROW_H - F(2))
            bg = surfer.rect(0, 0, LIST_W, ROW_H - F(2), PANEL)
            g.add(bg)
            g.add(surfer.label(d[0], F(10), (ROW_H - F(2)) // 2 - F(9), INK,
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
        x0 = VIEW_X + VIEW_W + F(20)
        self.ui.add(surfer.label("tint", x0, VIEW_Y, DIM, ui.FONT_SMALL))
        cp = surfer.colorpicker(x0, VIEW_Y + F(20), F(150))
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
            ky = VIEW_Y + F(200) + (i // 2) * F(84)
            kx = x0 + (i % 2) * F(96)
            l = surfer.label("", kx, ky, DIM, ui.FONT_SMALL)
            self.ui.add(l)
            self.knob_lbl.append(l)
            k = surfer.knob(kx, ky + F(20), F(56))
            self.ui.add(k)
            k.value = 0.5

            def moved(_v, i=i, k=k):
                self.knob_v[i] = k.value
                self._draw()
            k.callback = moved
            self.knobs.append(k)

        sy = VIEW_Y + F(200) + 2 * F(84)
        self.ui.add(surfer.label("speed", x0, sy, DIM, ui.FONT_SMALL))
        sk = surfer.knob(x0, sy + F(20), F(56))
        self.ui.add(sk)
        sk.value = (self.speed - 1) / 59.0

        def sped(_v, k=sk):
            self.speed = 1 + int(k.value * 59 + 0.5)
        sk.callback = sped
        self.ui.add(surfer.label("+/- resolution, ^Q quit", x0, H - F(26),
                                 DIM, ui.FONT_SMALL))

    def _user_load(self):
        """Compile shader.c if it is not the file already compiled. A
        failure keeps the program that was running and says why."""
        cc.ensure(self.user_path, cc.SHADER)
        st = cc.stamp(self.user_path)
        if st == self.user_stamp:
            return
        self.user_stamp = st
        try:
            p = cc.load(self.user_path)
            if "shade" not in p.symbols():
                p.close()
                raise ValueError("%s has no shade() function" % USER_FILE)
        except (ValueError, OSError, MemoryError) as e:
            self._user_say(str(e))
            return
        if self.user_prog:
            self.user_prog.close()
        self.user_prog = p
        self._user_say("")

    def _user_say(self, why):
        self.user_err = why
        # the path is the user's own; the message wants the file's name
        self.err.set_text(why.replace(self.user_path, USER_FILE)[:110])

    def _select(self, i):
        self.demo = i
        if DEMOS[i][1] == "user":
            self._user_load()
            self.hint.set_text('edit("%s") to change it; saving compiles it '
                               'again' % USER_FILE)
        else:
            self.hint.set_text("")
            self.err.set_text("")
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
        elif kind == "user":
            if self.user_prog:
                up = self.user_p
                for j in range(4):
                    up[j] = int(p[j] * 1000)
                up[4] = self.tint
                w, h = SIZES[self.size_i]
                a = time.ticks_us()
                try:
                    self.user_prog.call("shade", self.img, w, h,
                                        self.img.stride, int(t * 1000), up)
                except RuntimeError as e:
                    # only the interpreter can say this (a bad pointer, a
                    # loop with no end); natively it is a crash
                    self.user_prog.close()
                    self.user_prog = None
                    self._user_say("stopped: %s" % e)
                self.render_us = time.ticks_diff(time.ticks_us(), a)
                self.img.flush()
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
            if DEMOS[self.demo][1] == "user":
                self._user_load()      # the file may have been saved
                if self.user_prog:
                    extra = "   %d bytes %s" % (
                        self.user_prog.size()[0],
                        "native" if cc.native() else "interpreted")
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
        if self.user_prog:
            self.user_prog.close()
            self.user_prog = None
        return True


Shaders().present()
