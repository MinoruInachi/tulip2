# tweens — node.tween(), the surfer feature this demos.
#
# A property walks to a value over time, driven by surfer's own tick, so
# an app writes one line and never touches a clock in frame():
#
#     spr.tween("x_pos", 300, 1000, ease="out")
#
# THE PROPERTY IS A NAME because Python cannot pass one by reference —
# `spr.tween(spr.x_pos, ...)` would hand over the integer 40, not the
# slot it came from. Qt and Cocoa take a name for the same reason.
#
# Several run at once on one node: the falling row drifts AND fades,
# which is two tweens on the same sprite.
#
# The animals are `tweens_assets`, baked by tools/gen_tweens_assets.py
# from assets/tweens (Kenney, CC0) — the drawer version drew them with
# `art.node` off files beside its main.py, and a shipped app has no
# folder on a frozen target. Decoded once per run and never destroyed,
# solitaire's bargain for the same four-small-images money.
import surfer
import tweens_assets
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
K = ui.FIT        # ...and the animals' sprite scale with it

BG = surfer.rgb(18, 20, 32)
INK = surfer.rgb(235, 238, 250)
DIM = surfer.rgb(130, 140, 170)
ACC = surfer.rgb(120, 220, 255)

ANIMALS = ("parrot", "bear", "duck", "frog")
EASES = ("linear", "in", "out", "in_out")


class Tweens(ui.App):
    def build(self):
        g = self.ui
        g.add(surfer.rect(0, 0, W, H, BG))
        g.add(surfer.label("node.tween()", F(20), F(6), INK, ui.FONT_BIG))
        g.add(surfer.label('spr.tween("x_pos", 300, 1000, ease="out")   |   '
                           "surfer's own tick drives it - no clock in frame()",
                           F(20), F(42), ACC, ui.FONT_SMALL))

        self.imgs = {n: surfer.image(getattr(tweens_assets, n.upper()))
                     for n in ANIMALS}
        self.race_y = F(84)
        self.build_race(g)
        self.build_pair(g)
        self.build_scale(g)

        self.build_value(g)
        self.leg = 0
        self.go()          # start at once, so a still catches them spread

    def animal(self, name, x, y, scale):
        s = surfer.sprite(self.imgs[name], x, y)
        s.scale = scale * K
        return s

    # ---- 1: four eases, same distance, same duration ---------------
    def build_race(self, g):
        g.add(surfer.label("four eases, one distance, one duration — "
                           "they start and finish together",
                           F(20), self.race_y, DIM, ui.FONT_SMALL))
        self.racers = []
        lane = F(62)
        for i, (name, ease) in enumerate(zip(ANIMALS, EASES)):
            y = self.race_y + F(26) + i * lane
            g.add(surfer.label(ease, F(20), y + F(18), ACC, ui.FONT_SMALL))
            s = self.animal(name, F(90), y, 0.42)
            g.add(s)
            self.racers.append((s, ease))
        # the finish post, so "together" is visible rather than claimed
        g.add(surfer.rect(W - F(250), self.race_y + F(22), F(2),
                          lane * len(ANIMALS), surfer.rgb(80, 90, 120)))

    def go(self):
        # A TAP MAY NOT ACT and neither may a timer that rebuilds — but
        # a tween only writes a property, so it is safe from anywhere.
        self.leg ^= 1
        far = W - F(250) - F(56)
        for s, ease in self.racers:
            s.tween("x_pos", far if self.leg else F(90), 1400, ease=ease)
        self.ui.after(1900, self.go)
        return False

    # ---- 2: two tweens on ONE node ---------------------------------
    def build_pair(self, g):
        x = W - F(220)
        g.add(surfer.label("two at once", x, self.race_y, DIM, ui.FONT_SMALL))
        g.add(surfer.label("drift + fade, one node",
                           x, self.race_y + F(18), DIM, ui.FONT_SMALL))
        self.faller = self.animal("duck", x + F(20), self.race_y + F(44), 0.5)
        g.add(self.faller)
        self.drop()

    def drop(self):
        f = self.faller
        f.tween("y_pos", self.race_y + F(44), 0)     # snap back
        f.tween("opacity", 1.0, 0)
        f.tween("y_pos", self.race_y + F(190), 1200, ease="in")
        f.tween("opacity", 0.0, 1200)
        self.ui.after(1600, self.drop)
        return False

    # ---- 4: a value NO NODE CARRIES --------------------------------
    def build_value(self, g):
        y = self.race_y + F(300)
        g.add(surfer.label("self.ui.tween(a, b, ms, fn) — the other half: a "
                           "number a node has not got, here a rect's colour",
                           F(20), y, DIM, ui.FONT_SMALL))
        self.bars = []
        n = 8
        wd = min(F(64), (W - F(300)) // n)
        for i in range(n):
            # a visible starting ramp: a still of this app should show
            # the row, not eight rectangles the colour of the paper
            v = 30 + i * 28
            r = surfer.rect(F(20) + i * (wd + F(8)), y + F(24), wd, F(44),
                            surfer.rgb(v // 3, v, 255 - v))
            g.add(r)
            self.bars.append(r)
        self.wash()

    def wash(self):
        # a colour is not a node property, so this one runs in Python on
        # the app's own timers -- and freezes with the app, which for
        # decoration is exactly right
        for i, r in enumerate(self.bars):
            self.ui.after(i * 70, (lambda rect: lambda: self.ui.tween(
                0, 255, 600, lambda v: rect.set_color(
                    surfer.rgb(int(v) // 3, int(v), 255 - int(v)))))(r))
        self.ui.after(1400, self.wash)
        return False

    # ---- 3: scale ---------------------------------------------------
    def build_scale(self, g):
        x = W - F(220)
        y = self.race_y + F(250)
        g.add(surfer.label("scale, ease in_out", x, y, DIM, ui.FONT_SMALL))
        self.pulse = self.animal("frog", x + F(30), y + F(30), 0.4)
        g.add(self.pulse)
        self.big = False
        self.beat()

    def beat(self):
        self.big = not self.big
        self.pulse.tween("scale", (0.75 if self.big else 0.35) * K, 700,
                         ease="in_out")
        self.ui.after(800, self.beat)
        return False

    def frame(self):
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Tweens().present()
if __name__ == "__main__":
    ui.run_standalone()
