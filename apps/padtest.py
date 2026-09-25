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
                               24, 20, INK))

        self.pad = surfer.pad(0)

        # button indicators: (attr, label, x, y)
        defs = [("up", "Up", 120, 120), ("down", "Down", 120, 200),
                ("left", "Left", 40, 160), ("right", "Right", 200, 160),
                ("a", "A", 820, 200), ("b", "B", 880, 150),
                ("x", "X", 760, 150), ("y", "Y", 820, 100),
                ("l", "L", 740, 60), ("r", "R", 900, 60),
                ("start", "Start", 560, 500), ("select", "Select", 440, 500)]
        self.dots = {}
        for attr, lab, x, y in defs:
            r = surfer.rect(x, y, 48, 48, OFF)
            scene.add(r)
            scene.add(surfer.label(lab, x, y + 54, INK))
            self.dots[attr] = r

        self.lc, self.rc = (300, 340), (560, 340)
        self.lstick = self._stick(scene, 300, 340, "L stick")
        self.rstick = self._stick(scene, 560, 340, "R stick")

    def _stick(self, scene, cx, cy, name):
        """A box and a dot that tracks (x, y) in [-1, 1]."""
        scene.add(surfer.rect(cx - 90, cy - 90, 180, 180,
                              surfer.rgb(30, 34, 44)))
        scene.add(surfer.label(name, cx - 90, cy + 96, INK))
        d = surfer.rect(cx - 12, cy - 12, 24, 24, surfer.rgb(120, 180, 255))
        scene.add(d)
        return d

    def frame(self):
        pad = self.pad
        for attr, r in self.dots.items():
            r.set_color(ON if getattr(pad, attr) else OFF)
        self.lstick.x_pos = int(self.lc[0] + pad.lx * 78) - 12
        self.lstick.y_pos = int(self.lc[1] + pad.ly * 78) - 12
        self.rstick.x_pos = int(self.rc[0] + pad.rx * 78) - 12
        self.rstick.y_pos = int(self.rc[1] + pad.ry * 78) - 12
        return True


Padtest().present()
if __name__ == "__main__":
    ui.run_standalone()
