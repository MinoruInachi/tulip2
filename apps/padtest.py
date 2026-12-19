# Copied from surfer's examples and converted to tulip2's app model
# (ui.App): the host owns the frame loop, so this builds its UI and
# returns instead of looping. surfer keeps its own copy for its own repl.
# Controller tester: shows surfer.pad(0) live on screen. Plug in a USB
# gamepad (or use the keyboard map: arrows/WASD + space/ZXCV) and every
# button lights up, both sticks track. Use it to confirm a new driver's
# mapping. Run from repl mode: import padtest
import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
FACE = ui.face("ui12")   # surfer's default label face, scaled
OFF = surfer.rgb(40, 46, 60)      # indicator: not pressed
ON = surfer.rgb(90, 230, 130)     # indicator: pressed
INK = surfer.rgb(230, 234, 240)


class Padtest(ui.App):
    def build(self):
        surfer.frame_rate(60)
        scene = surfer.group(0, 0)
        self.ui.add(scene)
        scene.add(surfer.rect(0, 0, W, H, surfer.rgb(16, 18, 24)))
        scene.add(surfer.label("surfer.pad(0) tester  -  move the controller",
                               F(24), F(20), INK, FACE))

        self.pad = surfer.pad(0)

        # button indicators: (attr, label, x, y)
        defs = [("up", "Up", 120, 120), ("down", "Down", 120, 200),
                ("left", "Left", 40, 160), ("right", "Right", 200, 160),
                ("a", "A", 820, 200), ("b", "B", 880, 150),
                ("x", "X", 760, 150), ("y", "Y", 820, 100),
                ("l", "L", 740, 60), ("r", "R", 900, 60),
                ("start", "Start", 560, 500), ("select", "Select", 440, 500)]
        self.dots = {}
        # Start/Select's labels sit past APP_H on the 1024 design (554 of
        # 546, behind the bar); scaled up they would be wholly gone, so a
        # bigger screen lifts that row clear of the bar
        lift = 0 if ui.FIT == 1.0 else F(500) + F(76) - H
        for attr, lab, x, y in defs:
            x, y = F(x), F(y) - (lift if y == 500 else 0)
            r = surfer.rect(x, y, F(48), F(48), OFF)
            scene.add(r)
            scene.add(surfer.label(lab, x, y + F(54), INK, FACE))
            self.dots[attr] = r

        self.lc, self.rc = (F(300), F(340)), (F(560), F(340))
        self.lstick = self._stick(scene, self.lc[0], self.lc[1], "L stick")
        self.rstick = self._stick(scene, self.rc[0], self.rc[1], "R stick")

    def _stick(self, scene, cx, cy, name):
        """A box and a dot that tracks (x, y) in [-1, 1]."""
        scene.add(surfer.rect(cx - F(90), cy - F(90), F(180), F(180),
                              surfer.rgb(30, 34, 44)))
        scene.add(surfer.label(name, cx - F(90), cy + F(96), INK, FACE))
        d = surfer.rect(cx - F(12), cy - F(12), F(24), F(24),
                        surfer.rgb(120, 180, 255))
        scene.add(d)
        return d

    def frame(self):
        pad = self.pad
        for attr, r in self.dots.items():
            r.set_color(ON if getattr(pad, attr) else OFF)
        k, d = 78 * ui.FIT, F(12)
        self.lstick.x_pos = int(self.lc[0] + pad.lx * k) - d
        self.lstick.y_pos = int(self.lc[1] + pad.ly * k) - d
        self.rstick.x_pos = int(self.rc[0] + pad.rx * k) - d
        self.rstick.y_pos = int(self.rc[1] + pad.ry * k) - d
        return True


Padtest().present()
if __name__ == "__main__":
    ui.run_standalone()
