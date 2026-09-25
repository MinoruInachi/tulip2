# hello.py - the smallest Tulip 2 app that is still a real one.
import surfer
import ui

# The screen an app gets: the task bar owns the bottom ui.BAR_H, so
# anything drawn below ui.APP_H is behind it.
W, H = ui.W, ui.APP_H

BG = surfer.rgb(16, 18, 24)
INK = surfer.rgb(230, 234, 240)
DIM = surfer.rgb(130, 138, 156)
VAL = surfer.rgb(120, 200, 255)


# An app is a class. Its name on the task bar is the class name,
# lower-cased, and what it remembers is attributes on self.
class Hello(ui.App):

    # build() runs once, while the screen is being made.
    def build(self):
        self.beats = 0
        self.level = 0.5
        # ...and it remembers what it had. load_data returns the default
        # when nothing is saved yet.
        d = self.ui.load_data({})
        self.level = d.get("level", self.level)
        self.beats = d.get("beats", self.beats)

        # The machine is on self.ui: the group to build into, saving,
        # quitting. Every other attribute is yours.
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.label("hello, tulip", 40, 36, INK, ui.FONT_BIG))
        self.ui.add(surfer.label("a slider, a button and a beating dot",
                                 40, 76, DIM, ui.FONT_SMALL))

        self.readout = surfer.label("", 40, 300, VAL, ui.FONT_MID)
        self.ui.add(self.readout)

        # A slider is vertical when it is taller than it is wide, and
        # horizontal when it is wider.
        self.slider = surfer.slider(40, 130, 320, 40)
        self.ui.add(self.slider)
        self.slider.callback = self.moved
        self.slider.value = self.level

        b = surfer.button(40, 200, 160, 48, "reset")
        b.callback = self.reset
        self.ui.add(b)

        # Moving a node is just setting its position; the compositor
        # repaints what it uncovers.
        self.dot = surfer.rect(420, 140, 24, 24, VAL)
        self.ui.add(self.dot)

        self.moved(self.level)

    def moved(self, v):
        self.level = v
        self.readout.set_text("level %.2f   beats %d" % (v, self.beats))

    def reset(self, _pressed):
        self.beats = 0
        self.moved(self.slider.value)

    def frame(self):
        """Called once a frame while the app is on screen. Return False
        to quit."""
        self.beats += 1
        n = self.beats // 20 % 8
        self.dot.y_pos = 140 + n * 12
        if self.beats % 20 == 0:
            self.moved(self.slider.value)
        return True

    def closing(self):
        """Going away for good."""
        self.ui.save_data({"level": self.level, "beats": self.beats})


# These three lines let the same file run under Tulip (run("hello")) and
# on its own (`micropython hello.py`). Leave them as they are.
if __name__ == "__main__":
    surfer.init(W, ui.H)
Hello().present()
if __name__ == "__main__":
    ui.run_standalone()
