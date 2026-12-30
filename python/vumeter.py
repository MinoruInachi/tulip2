"""A stereo level meter: two rows of segments, green, yellow and red.

    self.vu = vumeter.Meter(self.ui, x, y, 340)     # 48 pixels high
    def frame(self):
        self.vu.show(*synth.meter("tb303"))

show() takes the two levels, 1 being the most AMY can play cleanly, which
is 0 on the scale. It goes straight up and comes down slowly enough to
see. The lit row is one picture of it all lit, showing as much of itself
as it is loud, so a frame costs nothing until a segment changes.
"""
import math
import time

import surfer

import ui

SEGS = 28               # 1.5 dB each
TOP_DB = 6.0            # ...ending here. Past 0 is more than AMY can play
FALL = 30.0             # dB a second
F = ui.fit        # a length from the 1024x546 layout, on this screen
BAR_H = F(14)
GAP = F(20)             # between the rows, room for the scale
LAB_W = F(16)           # the L and R
H = 2 * BAR_H + GAP


class Meter:
    def __init__(self, scr, x, y, w, bg, ink):
        self.lit = [0, 0]               # segments
        self.db = [-99.0, -99.0]
        self.at = time.ticks_ms()
        self.bars = []
        self.seg = seg = (w - LAB_W) // SEGS
        if seg < 4:
            return                      # no room: a narrow screen
        lit, dark = [surfer.image_new(SEGS * seg, BAR_H, 0) for _ in (0, 1)]
        scr.own(lit)
        scr.own(dark)
        for img, by in ((lit, 1.0), (dark, 0.22)):
            img.fill(bg)
            for i in range(SEGS):
                top = TOP_DB - 1.5 * (SEGS - 1 - i)     # what lights it all
                r, g, b = ((240, 60, 50) if top > 0 else
                           (240, 200, 60) if top > -9 else (70, 200, 80))
                img.fill(surfer.rgb(int(r * by), int(g * by), int(b * by)),
                         i * seg, 0, seg - F(2), BAR_H)
        for c, name in enumerate("LR"):
            by = y + c * (BAR_H + GAP)
            scr.add(surfer.label(name, x, by - 1, ink, ui.FONT_SMALL))
            scr.add(surfer.sprite(dark, x + LAB_W, by))
            s = surfer.sprite(lit, x + LAB_W, by)
            s.hidden = True
            scr.add(s)
            self.bars.append(s)
        for db in (-30, -20, -10, -5, 0, 5):
            lab = surfer.label("%+d" % db if db > 0 else "%d" % db, 0,
                               y + BAR_H + F(2), ink, ui.FONT_SMALL)
            at = SEGS + (db - TOP_DB) / 1.5
            lab.x_pos = int(x + LAB_W + at * seg - lab.w / 2)
            scr.add(lab)

    def show(self, left, right):
        now = time.ticks_ms()
        fall = FALL * time.ticks_diff(now, self.at) / 1000.0
        self.at = now
        for c, s in enumerate(self.bars):
            v = right if c else left
            db = max(20.0 * math.log10(v) if v > 0.00001 else -99.0,
                     self.db[c] - fall, -99.0)
            self.db[c] = db
            n = min(SEGS, max(0, int(math.ceil(SEGS + (db - TOP_DB) / 1.5))))
            if n != self.lit[c]:
                self.lit[c] = n
                s.hidden = n == 0
                if n:
                    s.set_src(0, 0, n * self.seg, BAR_H)
