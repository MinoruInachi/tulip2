# Your first Tulip 2 app

A button that plays a note, and a bee flying across the screen. About
forty lines, and every one of them is explained below.

![your first app](img/firstapp.png)

## 1. Start Tulip

Open the Tulip 2 app on your Mac ([download it](https://tulip2-firmware.vercel.app/tulip2-macos.zip)), or go to
[tulip.computer/2](https://tulip.computer/2) in a browser, or start
`tulip2.exe` on Windows or the AppImage on Linux. You land at a Python
prompt.

## 2. Make a folder for your app

An app is a folder with a `main.py` in it. At the prompt:

```python
mkdir("firstapp")
```

## 3. Put the code in it

The code is [`firstapp/main.py`](firstapp/main.py), shown in full
below. Get it into your `firstapp` folder whichever way is easiest:

- **In a browser**, drag the `firstapp` folder (or `main.py`) onto the
  Tulip page. It is saved into the directory you are in, so `cd("firstapp")`
  first if you are dropping just the file.
- **On the desktop**, copy `main.py` into the `firstapp` folder in your
  Tulip directory. Type `pwd` at the prompt to see where that is.
- **Or type it in**: `edit("firstapp/main.py")`, type, and save with `^S`.

```python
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
```

## 4. Run it

```python
run("firstapp")
```

Tap **play a note**. The app has a slot on the task bar along the bottom:
`^Q` (or its red x) quits it, and `^Tab` switches back to the prompt
with the app still open (it pauses while you're away).

## What each part does

**An app is a class.** `Firstapp` subclasses `ui.App`, and its name on
the task bar is the folder's name. The last line, `Firstapp().present()`,
makes it and puts it on screen.

**`build()` runs once**, while the app starts. It makes everything on
screen: a rectangle for the background, a label, a button and a sprite.
Each one is a **node**, and `self.ui.add(...)` puts it on your app's
screen. After that you never "draw" anything: you change a node (its
position, its text) and Tulip repaints what changed.

**`W, H = ui.W, ui.APP_H`** is the space you have: the whole width of
the 1024x600 screen, and the height above the task bar.

**The button's `callback`** is a function Tulip calls when the button is
tapped; here, `self.play`.

**Sound comes from AMY**, Tulip's synthesizer. `synth.Group("firstapp")`
holds this app's sounds, `snd.Synth(patch=0)` is one instrument (a
Juno-6 patch; try any number from 0 to 255), and `send(note=60, vel=1)`
plays middle C. `vel=0` stops it, and `self.ui.after(400, ...)` does that
400 milliseconds later without holding anything up.

**The bee** is an emoji baked into an image with `surfer.text_image`, and
a **sprite** shows the image. `scale = 4.0` draws it four times bigger.
`self.ui.own(...)` frees the image when the app quits.

**`frame()` runs every frame** (about 60 times a second) while the app is
on screen. It moves the bee three pixels right and wraps it round.
Positions are whole numbers, which is why `self.x` is kept as a float
and written with `int()`. Returning `False` from `frame` would quit the
app.

## 5. Change it

Edit with `edit("firstapp")` and save with `^S`. Then quit the app
(`^Q` or its red x) and `run("firstapp")` again to see the change:
`run` on an app that is already open just brings it to the front.
Some things to try:

- A different sound: `patch=1`, or anything up to 255 (128 and up are
  DX7 sounds).
- A different note, or a chord: make the synth `polyphony=3` and send
  three notes at once.
- A different emoji: `surfer.emoji("rocket")`, `"fish"`, `"tulip"`.
  `fontshow`'s third tab lists them all.
- Make the bee faster, or have it bob up and down with `y_pos`.
- A second button that plays a different note.

If something is wrong, the app quits and the error is printed at the
prompt with its line number. Type `fix` and friend will offer to repair
it.

## Next

- **Your own picture.** Put a PNG in the `firstapp` folder and draw it
  with `art.node("ship.png", x, y)` (`import art`). The `atlas` app
  finds pictures in Kenney's free art library and saves them into your
  app's folder.
- **An icon.** A 32x32 `icon.png` in the folder is your app's icon in
  the launcher and on the task bar.
- **Share it.** `world.upload("firstapp")` puts it on TULIP WORLD, where
  anyone can download and run it.
- **Everything else** is in [the Tulip 2 API](tulip2_api.md): widgets,
  sound, MIDI, saving data, high scores, timers and more.
- **Or just ask.** Open `friend` and describe the app you want.
