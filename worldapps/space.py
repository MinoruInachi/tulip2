# Copied from surfer's examples and converted to tulip5's app model
# (ui.UIScreen): the host owns the frame loop, so this builds its UI and
# returns instead of looping. surfer keeps its own copy for its own repl.
# The sprite demo: runtime PNGs (Kenney "Space Shooter Redux", CC0)
# moving, scaling, and quarter-turn rotating over the live UI. Run from
# repl mode with `import space`; the compositor repaints whatever the
# sprites uncover — no manual redraw of the background.
#
# Ship follows a touch/drag; meteors tumble and wrap; lasers fire on tap.
import time

import surfer

import ui
import space_assets as assets

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

ship_img = surfer.image(assets.SHIP)
enemy_img = surfer.image(assets.ENEMY)
met_big_img = surfer.image(assets.METEOR_BIG)
met_small_img = surfer.image(assets.METEOR_SMALL)
laser_img = surfer.image(assets.LASER)


class Space(ui.App):
    def build(self):
        layer = surfer.group(0, 0)
        self.ui.add(layer)
        self.layer = layer

        # a dim starfield so motion reads even over empty screen areas
        rng = 12345
        for _i in range(24):
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            x = rng % W
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            y = rng % H
            layer.add(surfer.rect(x, y, 2, 2, surfer.rgb(90, 95, 110)))

        # meteors: mixed sizes, mixed scales, tumbling in quarter turns
        self.meteors = []
        for i in range(6):
            img = met_big_img if i % 2 == 0 else met_small_img
            m = surfer.sprite(img, 80 + i * 150, 60 + (i % 3) * 140)
            m.scale = 0.5 + (i % 4) * 0.5   # 0.5 .. 2.0
            layer.add(m)
            self.meteors.append({
                "n": m,
                "vx": 1 + (i % 3),
                "vy": 1 + ((i + 1) % 2),
                "spin": 20 + i * 8,          # frames between quarter turns
            })

        self.enemy = surfer.sprite(enemy_img, W // 2, 40)
        self.enemy.scale = 0.75
        layer.add(self.enemy)

        self.ship = surfer.sprite(ship_img, W // 2 - 49, H - 100)
        layer.add(self.ship)
        self.ship.on_touch = self.on_touch   # drag it; lasers also autofire

        self.lasers = []
        self.frames = 0
        self.dir = 3
        try:
            import os
            self.shot = os.getenv("SURF_SHOT")
        except (ImportError, AttributeError):
            self.shot = None

    def fire(self):
        if len(self.lasers) >= 8:
            return
        l = surfer.sprite(laser_img, self.ship.x_pos + self.ship.w // 2 - 4,
                          self.ship.y_pos - 40)
        self.layer.add(l)
        self.lasers.append(l)

    def on_touch(self, phase, x, y):
        self.ship.x_pos = x - self.ship.w // 2
        if phase == surfer.TOUCH_DOWN:
            self.fire()

    def frame(self):
        self.frames += 1
        f = self.frames

        for m in self.meteors:
            n = m["n"]
            nx, ny = n.x_pos + m["vx"], n.y_pos + m["vy"]
            if nx > W:
                nx = -n.w
            if ny > H:
                ny = -n.h
            n.x_pos = nx
            n.y_pos = ny
            if f % m["spin"] == 0:
                n.rot = (n.rot + 90) % 360

        # enemy strafes and pulses its scale
        ex = self.enemy.x_pos + self.dir
        if ex < 40 or ex > W - 120:
            self.dir = -self.dir
        self.enemy.x_pos = ex
        self.enemy.scale = 0.75 + 0.35 * ((f // 4) % 8) / 8.0

        for l in self.lasers[:]:
            l.y_pos = l.y_pos - 12
            if l.y_pos < -60:
                l.detach()
                self.lasers.remove(l)
        if f % 45 == 0:
            self.fire()

        if self.shot and f == 60:
            surfer.screenshot(self.shot)
        if self.shot and f >= 60:
            return False        # headless: done
        return True


Space().present()
if __name__ == "__main__":
    ui.run_standalone()
