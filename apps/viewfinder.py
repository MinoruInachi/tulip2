"""viewfinder -- the camera, live, and a button to take a photo.

The demo for the `camera` module: the newest frame copied into a
320x180 RGB565 image every time one lands, shown by one sprite the
compositor enlarges 2x (or 3x) above the controls.
The read never waits -- camera.read() answers None when no new frame
has finished -- so the app keeps the panel's frame rate whatever the
sensor does.

  snap     the next frame at the camera's full 1280x720, as a JPEG
           (camera.photo, the P4's hardware encoder) on the SD card when
           one is in, in the drawer when not
  mirror   flips the preview left to right, the way a front camera is
           usually shown; a photo is always saved the right way round
  auto     exposure and white balance follow the scene, or hold
  size     the preview at 2x or 3x its 320x180 (3x is slower: the
           compose costs by the area it covers)

The camera is powered only while this app is on screen: deactivate
stops it, activate starts it again. On a machine with no camera it
says so and does nothing else.
"""
import os

import camera
import fs
import surfer
import ui

W, H = ui.W, ui.APP_H
F = ui.fit
FONT_SMALL, FONT_MID = ui.FONT_SMALL, ui.FONT_MID

# the preview's own pixels; the sprite enlarges them. Small on purpose: a
# read costs one cold PSRAM row per row kept (320x180 is 13 ms, 640x360
# 36 ms -- drivers/tab5_cam.c), and it is paid on this app's frame.
PW, PH = 320, 180
# ...and enlarged by a WHOLE number, because the compose is the bigger
# bill and a fractional scale costs over twice an integer one. Measured
# on the Tab5 (its panel is rotated, so every damaged pixel is turned on
# the way out too): 2x, 640x360 on the glass, 28 ms; 3x, 960x540, 59 ms;
# 640x360 at 1.56x, 76 ms. So 2x is the default and `size` offers 3x.
ZOOMS = (2, 3)
BAR = F(56)                    # the control strip under the picture

BG = surfer.rgb(10, 10, 14)
INK = surfer.rgb(230, 230, 236)
DIM = surfer.rgb(130, 130, 144)


class Viewfinder(ui.App):
    def build(self):
        self.bg = surfer.rect(0, 0, W, H, BG)
        self.ui.add(self.bg)
        self.have = camera.available()
        self.running = False
        self.shown = 0                       # frames shown since the last count
        self.fps = 0
        self.msg = ""
        saved = self.ui.load_data({})
        self.mirror = saved.get("mirror", True)
        self.zooms = [z for z in ZOOMS if PW * z <= W and PH * z <= H - BAR] or [1]
        self.zoom = saved.get("zoom", self.zooms[0])
        if self.zoom not in self.zooms:
            self.zoom = self.zooms[0]

        self.img = surfer.image_new(PW, PH)
        self.img.fill(BG, 0, 0, PW, PH)
        self.ui.own(self.img)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.spr.mirror_x = self.mirror
        self.ui.add(self.spr)
        self.place()

        y = H - BAR + (BAR - F(40)) // 2
        bw = F(110)
        x = W - F(16) - 4 * bw - 3 * F(12)
        self.btn_snap = surfer.button(x, y, bw, F(40), "snap")
        self.btn_snap.callback = lambda *_a: self.snap()
        self.ui.add(self.btn_snap)
        b = surfer.button(x + bw + F(12), y, bw, F(40), "mirror")
        b.callback = lambda *_a: self.flip()
        self.ui.add(b)
        b = surfer.button(x + 2 * (bw + F(12)), y, bw, F(40), "auto")
        b.callback = lambda *_a: self.toggle_auto()
        self.ui.add(b)
        b = surfer.button(x + 3 * (bw + F(12)), y, bw, F(40), "size")
        b.callback = lambda *_a: self.ui.soon(self.resize)
        self.ui.add(b)
        self.auto = True

        self.status = surfer.label("", F(16), y + F(10), INK, FONT_SMALL)
        self.ui.add(self.status)
        if not self.have:
            self.ui.add(surfer.label("no camera on this machine", F(40),
                                     F(40), DIM, FONT_MID))
        self.ui.every(500, self.count)
        self.say()

    # -- the camera follows the screen ----------------------------------

    def activate(self):
        if not self.have or self.running:
            return
        try:
            camera.start()
            camera.auto(self.auto)
            self.running = True
        except OSError as e:
            self.msg = "camera would not start: %s" % str(e).split("\n")[0]
        self.say()

    def deactivate(self):
        self.stop()

    def closing(self):
        self.stop()

    def stop(self):
        if self.running:
            camera.stop()
            self.running = False

    def frame(self):
        if self.running and camera.read(self.img) is not None:
            self.img.flush()
            self.spr.damage()
            self.shown += 1
        return True

    # -- the controls ------------------------------------------------------

    def count(self):
        self.fps = self.shown * 2
        self.shown = 0
        self.say()

    def say(self):
        if self.msg:
            t = self.msg
        elif not self.have:
            t = ""
        elif not self.running:
            t = "camera off"
        else:
            s = camera.state()
            t = "%d fps   exposure %d   gain %.1fx   %s" % (
                self.fps, s["lines"], s["gain"],
                "auto" if s["auto"] else "held")
        self.status.set_text(t)

    def place(self):
        k = self.zoom
        self.spr.scale = k
        self.spr.x_pos = (W - PW * k) // 2
        self.spr.y_pos = (H - BAR - PH * k) // 2
        self.spr.damage()

    def resize(self):
        i = self.zooms.index(self.zoom) if self.zoom in self.zooms else 0
        self.zoom = self.zooms[(i + 1) % len(self.zooms)]
        # the old, bigger picture is left on the background where the new
        # one does not cover it: paint the background back over it
        self.bg.damage()
        self.place()
        self.save_prefs()

    def save_prefs(self):
        self.ui.save_data({"mirror": self.mirror, "zoom": self.zoom})

    def flip(self):
        self.mirror = not self.mirror
        self.spr.mirror_x = self.mirror
        self.spr.damage()
        self.save_prefs()

    def toggle_auto(self):
        self.auto = not self.auto
        if self.running:
            camera.auto(self.auto)
        self.say()

    def snap(self):
        if not self.running:
            return
        self.msg = "saving..."
        self.say()
        # a frame to put "saving..." on the glass before the write holds it
        self.ui.after(50, self.save)

    def save(self):
        try:
            jpg = camera.photo(90)
            path = _free_name(_where())
            with open(path, "wb") as f:
                f.write(jpg)
            fs.sync()
            self.msg = "saved %s (%d KB)" % (path, len(jpg) // 1024)
        except (OSError, MemoryError) as e:
            self.msg = "could not save: %s" % str(e).split("\n")[0]
        self.say()
        self.ui.after(4000, self.clear_msg)

    def clear_msg(self):
        self.msg = ""
        self.say()


def _where():
    """The SD card when one is mounted -- the internal flash is kept for
    settings -- else the drawer."""
    r = fs.roots()
    return r[-1]


def _free_name(d):
    n = 1
    while True:
        p = "%sphoto-%d.jpg" % (d, n)
        try:
            os.stat(p)
        except OSError:
            return p
        n += 1


Viewfinder().present()
