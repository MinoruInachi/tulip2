# formant - a voice, and a mouth you can move.
#
# The big pad is the mouth. Down opens the jaw, left brings the tongue
# forward, and every note sounding changes vowel with it. Play notes on the
# strip along the bottom, or with the keys A to L. "sing" sings on its own;
# take the mouth away from it whenever you like.
#
# AMY has no oscillator that does this, so voice.c is one: C that the Tulip
# compiles when the app starts. Everything else is here, in Python.
import cc
import surfer
import synth
import ui

W, H = ui.W, ui.APP_H
PX, PY, PW, PH = 24, 92, 700, 326           # the mouth
KY, KH = 436, 98                            # the notes
SLOT = 1                                    # which of the four C oscillators

# where each vowel is: its first two formants, in Hz
VOWELS = (("see", 270, 2290), ("sit", 390, 1990), ("bed", 530, 1840),
          ("cat", 660, 1720), ("father", 730, 1090), ("saw", 570, 840),
          ("book", 440, 1020), ("too", 300, 870))
F1 = (220, 800)                             # top and bottom of the pad
F2 = (2500, 700)                            # left and right

NOTES = (45, 47, 48, 50, 52, 53, 55, 57, 59, 60, 62, 64, 65, 67)
LETTERS = "asdfghjkl"

# what it sings: a note, and the vowel to move to
SONG = ((57, "father"), (60, "too"), (64, "see"), (62, "bed"),
        (60, "saw"), (57, "father"), (59, "book"), (55, "too"),
        (57, "see"), (64, "father"), (65, "cat"), (64, "bed"),
        (62, "saw"), (60, "too"), (59, "sit"), (57, "father"))
LOW = (45, 41, 48, 43)                      # under it, one for every four

snd = synth.Group("formant")


def c_file(name):
    """The path of a file sitting beside this one."""
    return __file__.rsplit("/", 1)[0] + "/" + name


class Formant(ui.App):

    def build(self):
        rgb = surfer.rgb
        ink, dim = rgb(240, 236, 230), rgb(150, 140, 150)
        self.ui.add(surfer.rect(0, 0, W, H, rgb(26, 16, 24)))
        self.ui.add(surfer.label("formant", 24, 16, ink, ui.FONT_BIG))
        self.ui.add(surfer.label("drag in the mouth to change the vowel. Play "
                                 "the strip below, or the keys A to L",
                                 24, 62, dim, ui.FONT_SMALL))

        # ---- the mouth: a group, so a finger anywhere in it counts
        self.pad = surfer.group(PX, PY)
        self.pad.set_clip(PW, PH)
        self.pad.add(surfer.rect(0, 0, PW, PH, rgb(96, 28, 44)))
        for name, f1, f2 in VOWELS:
            x, y = self.place(f1, f2)
            word = surfer.label(name, 0, 0, rgb(255, 190, 190), ui.FONT_MID)
            word.x_pos = min(PW - word.w - 6, max(6, x - word.w // 2))
            word.y_pos = min(PH - word.h - 6, max(6, y - word.h // 2))
            self.pad.add(word)
        img = self.ui.own(surfer.image_new(48, 48, True))
        img.circle(24, 24, 22, (rgb(255, 240, 220), 90))
        img.circle(24, 24, 20, rgb(255, 240, 220), 4)
        self.dot = surfer.sprite(img, 0, 0)
        self.pad.add(self.dot)
        self.pad.on_finger = self.on_pad
        self.ui.add(self.pad)

        # ---- the notes
        self.strip = surfer.group(PX, KY)
        self.strip.set_clip(W - 2 * PX, KH)
        self.key_w = (W - 2 * PX) // len(NOTES)
        self.keys = []
        for i in range(len(NOTES)):
            r = surfer.rect(i * self.key_w, 0, self.key_w - 4, KH, self.key_colour(i))
            self.strip.add(r)
            self.keys.append(r)
            if i < len(LETTERS):
                self.strip.add(surfer.label(LETTERS[i], i * self.key_w + 10, KH - 26,
                                            rgb(60, 40, 50), ui.FONT_SMALL))
        self.strip.on_finger = self.on_strip
        self.ui.add(self.strip)

        # ---- the controls
        x = PX + PW + 28
        self.ui.add(surfer.label("throat: big to small", x, PY, dim, ui.FONT_SMALL))
        self.throat = surfer.slider(x, PY + 22, W - x - 24, 50)
        self.throat.value = 0.4
        self.throat.callback = lambda _v: self.say()
        self.ui.add(self.throat)
        b = surfer.button(x, PY + 100, W - x - 24, 56, "sing")
        b.callback = lambda _p: self.sing(not self.singing)
        self.ui.add(b)
        self.readout = surfer.label("", x, PY + 180, ink, ui.FONT_MID)
        self.ui.add(self.readout)

        # ---- the voice. cc.osc() compiles it and hands back the program,
        # so mouth() in there can be called from here.
        self.prog = cc.osc(c_file("voice.c"), slot=SLOT)
        self.voice = snd.Synth(polyphony=6, patch_string=cc.patch(
            SLOT, bp0="60,1,400,0.8,350,0"))
        snd.fx(reverb=[0.5, 0.85, 0.5, 3000])
        snd.volume(2.0)

        self.at = [730.0, 1090.0]           # where the mouth is heading
        self.touching = None                # the finger on the mouth
        self.fingers = {}                   # finger on the strip -> its key
        self.typed = set()                  # letters held down
        self.sung = None
        self.low = None
        self.step = 0
        self.singing = False
        self.say()
        self.sing(True)
        self.ui.every(700, self.beat)

    # ---- the mouth

    def place(self, f1, f2):
        return (int((f2 - F2[0]) * PW / (F2[1] - F2[0])),
                int((f1 - F1[0]) * PH / (F1[1] - F1[0])))

    def on_pad(self, phase, x, y, id):
        if phase == surfer.TOUCH_UP:
            if id == self.touching:
                self.touching = None
            return
        if self.touching is None:
            self.touching = id
        if id == self.touching:
            x = min(PW, max(0, x - PX))     # touches come in screen pixels
            y = min(PH, max(0, y - PY))
            self.at = [F1[0] + (F1[1] - F1[0]) * y / PH,
                       F2[0] + (F2[1] - F2[0]) * x / PW]
            self.say()

    def say(self):
        """Tell the C where the mouth is. A smaller throat rings higher."""
        size = 0.85 + 0.5 * self.throat.value
        f1, f2 = self.at
        self.prog.call("mouth", int(f1 * size), int(f2 * size), int(2750 * size))
        x, y = self.place(f1, f2)
        self.dot.x_pos, self.dot.y_pos = x - 24, y - 24
        self.readout.set_text("%d Hz, %d Hz" % (f1 * size, f2 * size))

    # ---- the notes

    def key_colour(self, i, down=False):
        if down:
            return surfer.rgb(255, 170, 120)
        return surfer.rgb(226, 206, 200) if NOTES[i] % 12 != 9 else surfer.rgb(246, 226, 180)

    def press(self, i, down):
        self.voice.send(note=NOTES[i], vel=0.8 if down else 0)
        self.keys[i].set_color(self.key_colour(i, down))

    def on_strip(self, phase, x, y, id):
        i = min(len(NOTES) - 1, max(0, (x - PX) // self.key_w))
        was = self.fingers.get(id)
        if phase == surfer.TOUCH_UP:
            i = None
        if i == was:
            return
        if was is not None:
            self.press(was, False)
        if i is None:
            self.fingers.pop(id, None)
        else:
            self.fingers[id] = i
            self.press(i, True)

    def letters(self):
        held = set()
        for kind, text in surfer.keys_held():
            if kind == surfer.KEY_TEXT and text in LETTERS:
                held.add(LETTERS.index(text))
        for i in held - self.typed:
            self.press(i, True)
        for i in self.typed - held:
            self.press(i, False)
        self.typed = held

    # ---- singing by itself

    def sing(self, on):
        self.singing = on
        if not on:
            self.hush()

    def hush(self):
        for n in (self.sung, self.low):
            if n is not None:
                self.voice.send(note=n, vel=0)
        self.sung = self.low = None

    def beat(self):
        if not self.singing:
            return
        note, word = SONG[self.step % len(SONG)]
        if self.step % 4 == 0:
            if self.low is not None:
                self.voice.send(note=self.low, vel=0)
            self.low = LOW[self.step // 4 % len(LOW)]
            self.voice.send(note=self.low, vel=0.6)
        if self.sung is not None:
            self.voice.send(note=self.sung, vel=0)
        self.sung = note
        self.voice.send(note=note, vel=0.8)
        if self.touching is None:
            self.at = [[f1, f2] for (name, f1, f2) in VOWELS if name == word][0]
            self.say()
        self.step += 1

    # ---- the app

    def frame(self):
        surfer.keys()                       # nothing here types; keep it empty
        self.letters()
        return True

    def activate(self):
        snd.unmute()

    def deactivate(self):
        self.hush()
        snd.mute()

    def closing(self):
        snd.release()
        cc.osc_off(SLOT)


Formant().present()
