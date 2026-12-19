"""lifetv -- Conway's Life in colour, broadcast as a USB camera.

The demo for tulip.usb_display(): a 320x240 WINDOW of this screen is
the camera the computer sees, and everything around it -- the title,
the controls, the status line -- is for the person at the panel and
never goes out. Plug the gadget port into a computer, open the camera
`Tulip 2 Screen` in QuickTime, OBS or a video call, and it shows this
window and nothing else, at the panel's own frame rate.

The life runs on a 40x30 grid of 8-pixel cells inside the window --
1200 cells a step is what MicroPython on the P4 does comfortably at
the step rate the speed slider sets -- and a cell's colour is its AGE:
born yellow, through orange and red to a settled blue for anything
that has survived a while. Only cells that changed are repainted, into
one RGB565 image behind one sprite; the image is flushed and the
sprite damaged once a frame, the NES's economy (CLAUDE.md).

Controls, all outside the window: a speed slider, `reseed` for a fresh
random soup, and `pause / run`. The camera comes
up in build() and goes with the app -- usb_display's owner rule -- and
`closing` says so explicitly anyway. On a desktop or the web there is
no gadget port; the life runs just the same and the status line says
the camera is device-only.
"""
import random
import sys

import surfer
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

VW, VH = 320, 240              # the camera window, in pixels -- the
CELL = 8                       # computer's picture, so it never scales
COLS, ROWS = VW // CELL, VH // CELL
VX, VY = F(40), F(80)          # where the window sits on the screen

BG = surfer.rgb(18, 18, 24)
INK = surfer.rgb(230, 230, 236)
DIM = surfer.rgb(130, 130, 144)
FRAME = surfer.rgb(255, 120, 40)
DEAD = surfer.rgb(6, 6, 12)

# a cell's colour by age, 1 = just born; the last entry is every age past it
AGES = (surfer.rgb(255, 240, 80), surfer.rgb(255, 180, 40), surfer.rgb(255, 110, 40),
        surfer.rgb(230, 60, 60), surfer.rgb(190, 40, 120), surfer.rgb(120, 60, 200),
        surfer.rgb(60, 100, 230), surfer.rgb(40, 140, 220))


def _tulip():
    """the running machine, never imported -- that name BOOTS a Tulip"""
    return sys.modules.get("tulip")


class Lifetv(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.label("lifetv", F(24), F(14), INK, FONT_BIG))
        self.ui.add(surfer.label("the orange box is the USB camera; nothing else on this "
                                 "screen goes out", F(24), F(52), DIM,
                                 FONT_SMALL))
        # the window's frame, drawn just OUTSIDE the camera's rectangle so
        # the picture the computer gets has no border in it
        fw = F(3)
        self.ui.add(surfer.rect(VX - fw, VY - fw, VW + 2 * fw, VH + 2 * fw,
                                FRAME))
        self.img = surfer.image_new(VW, VH)
        self.img.fill(DEAD, 0, 0, VW, VH)
        self.spr = surfer.sprite(self.img, VX, VY)
        self.ui.add(self.spr)

        # the life: cells as one bytearray, an age per cell beside it
        self.cells = bytearray(COLS * ROWS)
        self.age = bytearray(COLS * ROWS)
        self.shown = bytearray(COLS * ROWS)    # the colour index each cell wears
        self.running = True
        self.steps = 0
        self.every = 4                          # frames between steps
        self.n = 0

        # controls, to the right of the window
        cx = VX + VW + F(40)
        self.ui.add(surfer.label("speed", cx, VY, DIM, FONT_SMALL))
        sl = surfer.slider(cx, VY + F(22), F(300), F(36))
        sl.value = 0.6
        sl.callback = self.set_speed
        self.ui.add(sl)
        b = surfer.button(cx, VY + F(80), F(120), F(36), "reseed")
        b.callback = lambda *_a: self.ui.soon(self.reseed)
        self.ui.add(b)
        b = surfer.button(cx + F(140), VY + F(80), F(120), F(36),
                          "pause / run")
        b.callback = lambda *_a: self.toggle()
        self.ui.add(b)
        self.status = surfer.label("", cx, VY + F(140), INK, FONT_SMALL)
        self.ui.add(self.status)
        self.cam = surfer.label("", F(24), VY + VH + F(20), DIM, FONT_SMALL)
        self.ui.add(self.cam)
        self.reseed()                           # the labels exist: say() may speak

        # THE CAMERA: this window, at the panel's rate
        t = _tulip()
        got = t.usb_display(VX, VY, VW, VH, quality=75, fps=60) if t else None
        if got:
            self.cam.set_text("camera: %dx%d at %d,%d - open 'Tulip 2 Screen' on the computer"
                              % (got[2], got[3], got[0], got[1]))
        else:
            self.cam.set_text("camera: the USB gadget is device-only; the life still runs")
        self.say()

    def set_speed(self, v):
        # 1 step every 12 frames at the slow end, every frame at the fast
        self.every = 1 + int(round((1.0 - v) * 11))
        self.say()

    def toggle(self):
        self.running = not self.running
        self.say()

    def say(self):
        self.status.set_text("%d steps, one every %d frame%s%s"
                             % (self.steps, self.every, "" if self.every == 1 else "s",
                                "" if self.running else " - stopped"))

    def reseed(self):
        c = self.cells
        for i in range(COLS * ROWS):
            c[i] = 1 if random.getrandbits(2) == 0 else 0
            self.age[i] = c[i]
        self.steps = 0
        self.paint()
        self.say()

    def step(self):
        """one generation, toroidal; ages advance, births are age 1"""
        c, a = self.cells, self.age
        nxt = bytearray(COLS * ROWS)
        cols, rows = COLS, ROWS
        for r in range(rows):
            up = ((r - 1) % rows) * cols
            me = r * cols
            dn = ((r + 1) % rows) * cols
            for x in range(cols):
                l = (x - 1) % cols
                rt = (x + 1) % cols
                n = (c[up + l] + c[up + x] + c[up + rt] + c[me + l] + c[me + rt]
                     + c[dn + l] + c[dn + x] + c[dn + rt])
                i = me + x
                if c[i]:
                    if n == 2 or n == 3:
                        nxt[i] = 1
                        if a[i] < 255:
                            a[i] += 1
                    else:
                        a[i] = 0
                elif n == 3:
                    nxt[i] = 1
                    a[i] = 1
        self.cells = nxt
        self.steps += 1

    def paint(self):
        """repaint only the cells whose colour moved, then publish once"""
        img, a, shown = self.img, self.age, self.shown
        last = len(AGES)
        changed = False
        for i in range(COLS * ROWS):
            age = a[i]
            k = 0 if age == 0 else (age if age < last else last)
            if k != shown[i]:
                shown[i] = k
                img.fill(DEAD if k == 0 else AGES[k - 1],
                         (i % COLS) * CELL, (i // COLS) * CELL, CELL, CELL)
                changed = True
        if changed:
            img.flush()
            self.spr.damage()

    def frame(self):
        self.n += 1
        if self.running and self.n % self.every == 0:
            self.step()
            self.paint()
            if self.steps % 10 == 0:
                self.say()
        return True

    def closing(self):
        t = _tulip()
        if t:
            t.usb_display()


Lifetv().present()
