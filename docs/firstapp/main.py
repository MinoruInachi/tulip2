# My first Tulip 2 app: a button that plays a note, and a bee flying by.
import surfer
import synth
import ui

W, H = ui.W, ui.APP_H           # the part of the screen above the task bar

snd = synth.Group("firstapp")   # this app's sounds


class Firstapp(ui.App):

    def build(self):
        # A background and a title.
        self.ui.add(surfer.rect(0, 0, W, H, surfer.rgb(24, 30, 52)))
        self.ui.add(surfer.label("My first Tulip app", 40, 30,
                                 surfer.rgb(240, 240, 250), ui.FONT_BIG))

        # A button. Its callback runs when it is tapped.
        button = surfer.button(40, 100, 220, 60, "play a note")
        button.callback = self.play
        self.ui.add(button)

        # A synth to play the note on: patch 0 is a Juno-6 sound.
        self.piano = snd.Synth(polyphony=1, patch=0)

        # A sprite: the bee emoji, baked into an image and drawn 4x bigger.
        bee = self.ui.own(surfer.text_image(surfer.emoji("bee"),
                                            surfer.rgb(255, 255, 255),
                                            ui.FONT_MID))
        self.bee = surfer.sprite(bee, 0, 300)
        self.bee.scale = 4.0
        self.ui.add(self.bee)
        self.x = 0.0

    def play(self, pressed):
        self.piano.send(note=60, vel=1)                              # note on
        self.ui.after(400, lambda: self.piano.send(note=60, vel=0))  # off, 0.4 s later

    def frame(self):
        # Called every frame while the app is on screen.
        self.x += 3
        if self.x > W:
            self.x = -64                 # off the right edge: back to the left
        self.bee.x_pos = int(self.x)
        return True


Firstapp().present()
