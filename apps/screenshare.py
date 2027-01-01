"""screenshare -- this Tulip's screen, as a camera on your computer.

    run("screenshare")

Plug the Tulip's USB port into a computer, press the big button, and open
the camera called `Tulip 2 Screen` in QuickTime, OBS, Zoom or a video
call. It shows the whole screen, whatever app is on it: switch away and
the sharing carries on. Come back here to stop it, or quit the app.

- **It starts OFF, every time.** The crop and the frame rate are
  remembered; being on air is not.
- **The crop** is dragged on the little screen on the left. That picture
  is what was up when you came here, so you can aim at something in it.
  Tap `whole screen` to share everything again, or `no taskbar` for
  everything but the strip along the bottom.
- **The frame rate is a ceiling.** The computer picks its own, at or
  under this one, and the line at the bottom right says what is really
  going out. Encoding costs time in proportion to the pixels, so a whole
  screen at 60 slows the app you are showing; 15 is a good default, and
  a small crop is nearly free.

- **HDMI adapter** is for a USB-camera-to-HDMI converter on the port in
  place of a computer. Those can ignore the sound when USB MIDI is there
  too, so with this on, MIDI is off the port while you share. It is
  remembered.

A new size or rate means the computer has to see a new camera, so the USB
port drops off for a second and the video app may want the camera picked
again. Moving a crop without resizing it does not.

Tulip hardware only: on a desktop or in a browser there is no USB port
to be a camera on, and the button says so.
"""
import sys

import surfer

import ui

try:
    import c_usb
except ImportError:
    c_usb = None

W, H = ui.W, ui.APP_H
SW, SH = ui.W, ui.H                     # what is shared: the bar as well
C_BG = surfer.rgb(24, 26, 34)
C_INK = surfer.rgb(236, 236, 244)
C_DIM = surfer.rgb(146, 148, 168)
C_ON = surfer.rgb(210, 40, 44)
C_OFF = surfer.rgb(70, 74, 92)
C_BTN = surfer.rgb(52, 56, 72)
C_PICK = surfer.rgb(40, 110, 200)
C_CROP = surfer.rgb(255, 196, 40)
C_MAP = surfer.rgb(60, 64, 84)

MAP_W = SW // 2                         # the little screen, half size
MAP_H = SH // 2
MAP_X, MAP_Y = 24, 112
COL_X = MAP_X + MAP_W + 32              # the controls' column
COL_W = W - COL_X - 24
RATES = (5, 10, 15, 30, 60)
MIN_W, MIN_H = 160, 120                 # the smallest camera worth offering


def _tulip():
    """the running machine, never imported -- that name BOOTS a Tulip"""
    return sys.modules.get("tulip")


def snap(x0, y0, x1, y1):
    """Two corners, any order, as an (x, y, w, h) the camera can do: on the
    screen, no smaller than MIN, in the encoder's 16x8 blocks."""
    x, y = max(0, min(x0, x1)), max(0, min(y0, y1))
    w = max(MIN_W, min(SW, max(x0, x1)) - x) // 16 * 16
    h = max(MIN_H, min(SH, max(y0, y1)) - y) // 8 * 8
    return min(x, SW - w), min(y, SH - h), w, h


class Screenshare(ui.App):
    def build(self):
        saved = self.ui.load_data({})
        self.fps = saved.get("fps", 15)
        if self.fps not in RATES:
            self.fps = 15
        self.hdmi = bool(saved.get("hdmi", False))
        self.crop = snap(0, 0, SW, SH)
        try:
            x, y, w, h = saved["crop"]
            self.crop = snap(x, y, x + w, y + h)
        except (KeyError, TypeError, ValueError):
            pass                        # none saved, or an older shape
        self.on = False
        self.todo = None                # what a tap asked for; frame() does it
        self.drag = None                # where the finger went down, screen coords
        self.sent = 0                   # frames counted at the last look
        self.said = None

        add = self.ui.add
        add(surfer.rect(0, 0, W, H, C_BG))
        add(surfer.label("screenshare", 24, 14, C_INK, ui.FONT_BIG))
        add(surfer.label("your screen as a USB camera: open 'Tulip 2 Screen' on the computer",
                         24, 54, C_DIM, ui.FONT_SMALL))
        add(surfer.label("drag to crop", MAP_X, MAP_Y - 24, C_INK, ui.FONT_MID))

        # the little screen
        self.back = surfer.image_new(MAP_W, MAP_H)
        self.map = surfer.image_new(MAP_W, MAP_H)
        self.ui.own(self.back)
        self.ui.own(self.map)
        self.back.fill(C_MAP, 0, 0, MAP_W, MAP_H)
        g = surfer.group(MAP_X, MAP_Y)
        g.set_clip(MAP_W, MAP_H)
        self.spr = surfer.sprite(self.map, 0, 0)
        g.add(self.spr)
        g.on_touch = self.on_map
        add(g)
        self.what = surfer.label("", MAP_X, MAP_Y + MAP_H + 12, C_INK, ui.FONT_MID)
        add(self.what)
        self._button(MAP_X + MAP_W - 268, MAP_Y + MAP_H + 8, 130, 44, "whole screen",
                     lambda: self.ask("whole"))
        self._button(MAP_X + MAP_W - 130, MAP_Y + MAP_H + 8, 130, 44, "no taskbar",
                     lambda: self.ask("nobar"))

        # the big one
        g, self.big = self._button(COL_X, MAP_Y, COL_W, 150, "", lambda: self.ask("switch"), C_OFF)
        self.big_txt = []
        for text, y, face in (("OFF", 28, "ui48"), ("ON", 28, "ui48"),
                              ("tap to share", 104, ui.FONT_MID),
                              ("tap to stop", 104, ui.FONT_MID)):
            n = surfer.label(text, 0, 0, C_INK, face)
            n.x_pos, n.y_pos = (COL_W - n.w) // 2, y
            g.add(n)                    # inside the button, or the letters are dead
            self.big_txt.append(n)

        # the rates
        y = MAP_Y + 176
        add(surfer.label("frames a second, at most", COL_X, y, C_INK, ui.FONT_MID))
        bw = (COL_W - 8 * (len(RATES) - 1)) // len(RATES)
        self.rates = []
        for i, r in enumerate(RATES):
            self.rates.append(self._button(COL_X + i * (bw + 8), y + 28, bw, 52, str(r),
                                           lambda r=r: self.ask(("fps", r)))[1])
        self.note = surfer.label("", COL_X, y + 104, C_INK, ui.FONT_MID)
        self.note2 = surfer.label("", COL_X, y + 132, C_DIM, ui.FONT_SMALL)
        add(self.note)
        add(self.note2)

        # the HDMI switch
        g, self.hdmi_box = self._button(COL_X, y + 168, COL_W, 52, "",
                                        lambda: self.ask("hdmi"))
        self.hdmi_txt = []
        for text in ("HDMI adapter: off", "HDMI adapter: on"):
            n = surfer.label(text, 0, 0, C_INK, ui.FONT_MID)
            n.x_pos, n.y_pos = (COL_W - n.w) // 2, (52 - n.h) // 2
            g.add(n)
            self.hdmi_txt.append(n)

        self.look()
        self.paint()
        self.show()
        self.ui.every(1000, self.tell)

    def _button(self, x, y, w, h, text, fn, colour=C_BTN):
        """A drawn button -- a group with the handler on the group -- since
        these change colour and surfer's own button cannot. -> (group,
        its rect)"""
        g = surfer.group(x, y)
        g.set_clip(w, h)
        r = surfer.rect(0, 0, w, h, colour)
        g.add(r)
        if text:
            n = surfer.label(text, 0, 0, C_INK, ui.FONT_MID)
            n.x_pos, n.y_pos = (w - n.w) // 2, (h - n.h) // 2
            g.add(n)

        def touch(phase, _x, _y):
            if phase == surfer.TOUCH_UP:
                fn()
        g.on_touch = touch
        self.ui.add(g)
        return g, r

    # -- what a finger asks for ----------------------------------------------

    def ask(self, what):
        self.todo = what

    def on_map(self, phase, x, y):
        # to screen coordinates, whatever the drag wandered off
        x = max(0, min(SW, (x - MAP_X) * SW // MAP_W))
        y = max(0, min(SH, (y - MAP_Y) * SH // MAP_H))
        if phase == surfer.TOUCH_DOWN:
            self.drag = (x, y)
        elif self.drag is not None:
            dx, dy = self.drag
            if abs(x - dx) > 16 or abs(y - dy) > 16:     # a tap is not a crop
                self.pending = snap(dx, dy, x, y)
                self.ask("crop" if phase == surfer.TOUCH_UP else "draw")
            if phase == surfer.TOUCH_UP:
                self.drag = None

    # -- the camera ----------------------------------------------------------

    def start(self):
        t = _tulip()
        x, y, w, h = self.crop
        got = t.usb_display(x, y, w, h, quality=75, fps=self.fps,
                            hdmi=self.hdmi) if t else None
        self.on = bool(got)
        self.sent = self._frames()
        if not got:
            self.say("this needs Tulip hardware", "there is no USB port to be a camera on here")

    def stop(self):
        t = _tulip()
        if self.on and t:
            t.usb_display()
        self.on = False

    def mine(self):
        """Still ours? Another app may have asked for the one camera."""
        have = getattr(_tulip(), "_usb_display", None)
        return have is not None and have[0] is self.ui

    def _frames(self):
        try:
            return c_usb.stats()["uvc_frames"]
        except (AttributeError, KeyError):
            return 0

    # -- the screen ----------------------------------------------------------

    def look(self):
        """Photograph what is on the glass: called as this app arrives, when
        that is still the app you came from."""
        try:
            shot = surfer.fb_image()
        except (AttributeError, OSError, MemoryError, RuntimeError):
            return                      # the plain map does
        try:
            surfer.image_scale(self.back, shot)
        except ValueError:
            pass
        shot.destroy()

    def paint(self):
        """the little screen, with the crop outlined on it"""
        m = self.map
        m.blit(self.back, 0, 0)
        x, y, w, h = self.crop
        x, y = x * MAP_W // SW, y * MAP_H // SH
        w, h = w * MAP_W // SW, h * MAP_H // SH
        t = 3
        m.fill(C_CROP, x, y, w, t)
        m.fill(C_CROP, x, y + h - t, w, t)
        m.fill(C_CROP, x, y, t, h)
        m.fill(C_CROP, x + w - t, y, t, h)
        m.flush()
        self.spr.damage()
        cx, cy, cw, ch = self.crop
        if self.crop in (snap(0, 0, SW, SH), snap(0, 0, SW, H)):
            self.what.set_text("%s, %dx%d" % ("whole screen" if ch > H else "no taskbar", cw, ch))
        else:
            self.what.set_text("%dx%d at %d, %d" % (cw, ch, cx, cy))

    def show(self):
        self.big.set_color(C_ON if self.on else C_OFF)
        for i, n in enumerate(self.big_txt):
            n.hidden = bool(i % 2) != self.on
        for r, b in zip(RATES, self.rates):
            b.set_color(C_PICK if r == self.fps else C_BTN)
        self.hdmi_box.set_color(C_PICK if self.hdmi else C_BTN)
        for i, n in enumerate(self.hdmi_txt):
            n.hidden = bool(i) != self.hdmi

    def say(self, a, b=""):
        if (a, b) != self.said:
            self.said = (a, b)
            self.note.set_text(a)
            self.note2.set_text(b)

    def tell(self):
        """once a second: what is really going out"""
        if not self.on:
            return
        if not self.mine():
            self.on = False
            self.show()
            self.say("another app took the camera", "tap ON to take it back")
            return
        n = self._frames()
        got, self.sent = n - self.sent, n
        if got > 0:
            self.say("sending %d frames a second" % got,
                     "the computer asked for %d" % c_usb.config().get("host_fps", 0))
        elif c_usb.status().get("video"):
            self.say("the computer is watching, but nothing is going out",
                     "encoder error %d" % c_usb.stats().get("uvc_err", 0))
        elif self.hdmi:
            self.say("ready", "the HDMI adapter takes about ten seconds")
        else:
            self.say("ready", "open 'Tulip 2 Screen' in a video app on the computer")

    # -- the hooks -----------------------------------------------------------

    def frame(self):
        what, self.todo = self.todo, None
        if what is None:
            return True
        if what == "switch":
            if self.on:
                self.stop()
                self.say("not sharing")
            else:
                self.say("starting...")
                self.start()
            self.show()
            return True
        if what == "draw":              # the finger is still down
            keep, self.crop = self.crop, self.pending
            self.paint()
            self.crop = keep
            return True
        was, rate, hdmi = self.crop, self.fps, self.hdmi
        if what == "crop":
            self.crop = self.pending
        elif what == "whole":
            self.crop = snap(0, 0, SW, SH)
        elif what == "nobar":
            self.crop = snap(0, 0, SW, H)
        elif what == "hdmi":
            self.hdmi = not self.hdmi
        elif what[0] == "fps":
            self.fps = what[1]
        self.ui.save_data({"fps": self.fps, "crop": list(self.crop), "hdmi": self.hdmi})
        self.paint()
        self.show()
        if self.on and (self.crop != was or self.fps != rate or self.hdmi != hdmi):
            if self.crop[2:] == was[2:] and self.fps == rate and self.hdmi == hdmi:
                c_usb.video_window(self.crop[0], self.crop[1])    # just moved
            else:
                self.start()            # a new camera, as far as the host knows
                self.show()
        return True

    def activate(self):
        self.look()
        self.paint()

    def closing(self):
        self.stop()


APP = Screenshare()
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
