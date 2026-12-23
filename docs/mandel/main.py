# mandel - a mandelbrot shader. mandel.c does the pixels, compiled here on
# the Tulip; the picture is drawn small and the display enlarges it.
#
# + and - change how small. The line at the bottom is the frame rate, and
# how long the C took of each frame.
import time

import cc
import surfer
import ui

W, H = ui.W, ui.APP_H


class Mandel(ui.App):

    def build(self):
        self.prog = cc.load(__file__.rsplit("/", 1)[0] + "/mandel.c")
        self.ui.add(surfer.rect(0, 0, W, H, 0))
        self.spr = self.img = self.note = None
        self.t = 0
        self.resize(4)

    def resize(self, scale):
        """Draw at 1/scale of the screen."""
        if self.spr:
            self.spr.destroy()
            self.img.destroy()
        self.scale = scale
        self.w, self.h = W // scale, H // scale
        self.img = surfer.image_new(self.w, self.h)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.spr.scale = scale
        self.ui.add(self.spr)
        if self.note:
            self.note.destroy()
        self.note = surfer.label("measuring...", 12, H - 24, surfer.rgb(255, 255, 255),
                                 ui.FONT_SMALL)
        self.ui.add(self.note)
        self.restart()

    def restart(self):
        self.n = self.us = 0
        self.t0 = time.ticks_us()

    def frame(self):
        for kind, text, shift, ctrl in surfer.keys():
            if kind == surfer.KEY_TEXT and text in "+=-":
                self.resize(max(2, min(8, self.scale + (1 if text == "-" else -1))))
        a = time.ticks_us()
        self.prog.call("mandel", self.img, self.w, self.h, self.img.stride, self.t)
        self.us += time.ticks_diff(time.ticks_us(), a)
        self.img.flush()
        self.spr.damage()
        self.t += 8
        self.n += 1
        if self.n == 60:
            took = time.ticks_diff(time.ticks_us(), self.t0)
            self.note.set_text("shader  %dx%d   %.1f fps   %.1f ms of C a frame"
                               % (self.w, self.h, 60e6 / took, self.us / 60e3))
            self.restart()
        return True

    def closing(self):
        self.prog.close()
        self.spr.destroy()
        self.img.destroy()


Mandel().present()
