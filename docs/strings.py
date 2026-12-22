# strings.py - twelve strings to strum, over a bass and chords.
#
# The Python version of strings.tx. That one works out every sample of the
# strings itself, in C; here AMY does it, with its own plucked-string
# oscillator (wave=KS), so there is no per-sample loop to write.
#
# Drag a finger across the strings. A or space strums them all, B or the
# button turns the echo on and off, left and right or the slider move the
# filter. Left alone it plays by itself.
import random

import surfer
import synth
import ui

W, H = ui.W, ui.APP_H
TOP, FOOT = 116, H - 116            # where the strings start and end
N = 12
SPACE = W // N
TICK = 24                           # an eighth note, at 48 ticks a quarter
CHORD = 16 * TICK                   # each chord lasts two bars

# A minor, F, C, G: the bass note, the chord, and the strings
BASS = (33, 29, 36, 31)
PAD = ((57, 60, 64), (57, 60, 65), (55, 60, 64), (55, 59, 62))
TUNE = ((45, 52, 57, 60, 64, 69, 72, 76, 81, 84, 88, 93),
        (41, 48, 53, 57, 60, 65, 69, 72, 77, 81, 84, 89),
        (48, 52, 55, 60, 64, 67, 72, 76, 79, 84, 88, 91),
        (43, 50, 55, 59, 62, 67, 71, 74, 79, 83, 86, 91))
HUES = ((90, 216, 255), (255, 176, 88), (150, 255, 80), (245, 150, 196))

BENDS = 7                           # pictures of a string, straight to full bend
CELL = 40

amy = synth.amy
# Two groups, so the echo is on the strings and not on the band.
snd = synth.Group("strings")
band = synth.Group("strings band")


class Strings(ui.App):

    def build(self):
        rgb = surfer.rgb
        ink, dim = rgb(255, 255, 255), rgb(130, 134, 146)
        self.ui.add(surfer.rect(0, 0, W, H, rgb(8, 12, 10)))
        self.ui.add(surfer.rect(0, TOP - 12, W, FOOT - TOP + 24, rgb(16, 20, 34)))
        self.ui.add(surfer.label("strings", 24, 14, ink, ui.FONT_BIG))
        self.ui.add(surfer.label("drag across them to strum. A strums them all, "
                                 "B is the echo, left and right the filter",
                                 24, 66, dim, ui.FONT_SMALL))

        b = surfer.button(W - 160, 20, 136, 52, "echo")
        b.callback = lambda _p: self.set_echo(not self.echo)
        self.ui.add(b)
        self.led = surfer.led(W - 200, 34, rgb(120, 255, 120))
        self.ui.add(self.led)
        self.slider = surfer.slider(W - 520, 22, 280, 48)
        self.slider.callback = self.set_filter
        self.ui.add(self.slider)

        # One picture per string colour: the same string at each bend,
        # drawn once here. A string on screen is a sprite choosing a cell.
        self.dark = self.picture((123, 125, 123))
        self.lit = [self.picture(c) for c in HUES]
        self.string, self.loud = [], [0.0] * N
        for i in range(N):
            x = i * SPACE + SPACE // 2
            sp = surfer.sprite(self.dark, x - CELL // 2, TOP)
            sp.set_src(0, 0, CELL, FOOT - TOP)
            self.ui.add(sp)
            self.string.append(sp)
            for y in (TOP - 8, FOOT):
                self.ui.add(surfer.rect(x - 8, y, 16, 8, rgb(190, 190, 190)))

        # ---- sound
        self.oscs = snd.Oscs(N)
        for i in range(N):
            self.oscs.send(i, wave=amy.KS, feedback=0.996, pan=0.15 + 0.7 * i / (N - 1),
                           filter_type=amy.FILTER_LPF24, resonance=0.7)
        self.bass = band.Synth(polyphony=1, patch_string=synth.patch(
            dict(osc=0, wave=amy.SAW_DOWN, filter_type=amy.FILTER_LPF24,
                 filter_freq="180,0,0,0,3", resonance=1.5,
                 bp0="4,1,500,0.35,300,0", bp1="0,1,350,0,0,0")))
        self.pad = band.Synth(polyphony=6, patch_string=synth.patch(
            dict(osc=0, wave=amy.TRIANGLE, bp0="500,1,2600,0.4,600,0")))
        self.seq = band.Seq(4 * 4 + 4 + 4)
        self.solo, self.next, self.due = snd.Seq(8), 0, []
        self.start = synth.downbeat()
        self.write_song()
        self.ticks = band.Ticks(self.wander, ahead=TICK)

        snd.volume(2.0)                 # a plucked string is quiet beside a synth
        self.echo = False
        self.set_echo(True)
        self.slider.value = 0.8
        self.set_filter(0.8)
        self.fingers = {}               # id -> last x
        self.hand = -10.0               # when somebody last played
        self.was = 0
        self.flip = 0

    def picture(self, c):
        """Every bend of one string, side by side in one image."""
        h = FOOT - TOP
        img = self.ui.own(surfer.image_new(CELL * BENDS, h, True))
        for k in range(BENDS):
            x, d = k * CELL + CELL // 2, k * 5
            img.bezier([(x, 0), (x + d, h // 2), (x, h)], surfer.rgb(*c), 4)
        return img

    # ---- the band: written once, and AMY's sequencer plays it for ever

    def write_song(self):
        loop, slot = 4 * CHORD, 0
        for c in range(4):
            at = self.start + c * CHORD
            for step in (0, 6, 8, 14):
                note = BASS[c] + (12 if step == 14 else 0)
                self.seq.set(slot, tick=at + step * TICK, period=loop,
                             synth=self.bass.number, note=note, vel=0.6)
                slot += 1
            for on, when in ((0.12, at), (0, at + CHORD - 4)):
                self.seq.set_many(slot, [dict(synth=self.pad.number, note=n, vel=on)
                                         for n in PAD[c]], tick=when, period=loop)
                slot += 1

    def chord(self, tick=None):
        if tick is None:
            tick = synth.seq_tick()
        return (tick - self.start) // CHORD % 4

    # ---- the strings

    def pluck(self, i, vel):
        c = self.chord()
        self.oscs.send(i, note=TUNE[c][i], vel=vel)
        self.ring(i, vel, c)

    def ring(self, i, vel, c):
        self.loud[i] = vel
        self.show(i, self.lit[c], 0)

    def show(self, i, img, bend):
        # the picture first: set_image() goes back to showing all of it
        self.string[i].set_image(img)
        self.string[i].set_src(bend * CELL, 0, CELL, FOOT - TOP)

    def wander(self, t0, t1):
        """Called just ahead of the music: play a string if nobody else is."""
        for t in range(t0, t1):
            if (t - self.start) % TICK == 0 and self.ui.active \
                    and self.ui.now() - self.hand > 3:
                step = (t - self.start) // TICK % 16
                if step % 4 != 3 or random.random() < 0.5:
                    i = step + 2 if step < 8 else 17 - step
                    c = self.chord(t)
                    self.next = (self.next + 1) % 8
                    self.solo.oneshot(self.next, t, synth=self.oscs.number,
                                      osc=i, note=TUNE[c][i], vel=0.6)
                    self.due.append((t, i, c))      # frame() moves the string

    def strum(self):
        for i in range(N):
            self.pluck(i, 0.6)
        self.hand = self.ui.now()

    def set_filter(self, v):
        for i in range(N):
            self.oscs.send(i, filter_freq=200 * 60 ** v)     # 200 Hz to 12 kHz

    def set_echo(self, on):
        self.echo = on
        self.led.value = on
        # level, delay ms, the longest delay there will be, feedback, tone
        snd.fx(echo=[0.35 if on else 0, 345, 500, 0.45, 0])

    def play_fingers(self):
        now = {}
        for (id, x, y) in surfer.touches():
            if not TOP <= y <= FOOT:
                continue
            last = self.fingers.get(id)
            lo, hi = (x - 28, x + 28) if last is None else (min(last, x), max(last, x))
            for i in range(N):
                if lo < i * SPACE + SPACE // 2 <= hi:
                    self.pluck(i, 1.0)
            now[id] = x
            self.hand = self.ui.now()
        self.fingers = now

    def frame(self):
        self.play_fingers()
        p = surfer.pad(0)
        down = p.buttons & ~self.was
        self.was = p.buttons
        if down & surfer.BTN_A:
            self.strum()
        if down & surfer.BTN_B:
            self.set_echo(not self.echo)
        if p.left or p.right:
            v = self.slider.value + (0.02 if p.right else -0.02)
            self.slider.value = min(1.0, max(0.0, v))
            self.set_filter(self.slider.value)

        while self.due and self.due[0][0] <= synth.seq_tick():
            _t, i, c = self.due.pop(0)
            self.ring(i, 0.6, c)

        self.flip = 1 - self.flip
        for i in range(N):
            if self.loud[i]:
                self.loud[i] *= 0.97
                bend = min(BENDS - 1, int(self.loud[i] * BENDS))
                sp = self.string[i]
                sp.set_src(bend * CELL, 0, CELL, FOOT - TOP)
                sp.mirror_x = bool(self.flip)
                if self.loud[i] < 0.02:
                    self.loud[i] = 0.0
                    self.show(i, self.dark, 0)
        return True

    def activate(self):
        snd.unmute()
        band.unmute()

    def deactivate(self):
        snd.mute()
        band.mute()

    def closing(self):
        snd.release()
        band.release()


Strings().present()
