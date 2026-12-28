"""acid -- an acid line and a picture that dances to it, for sharing.

    run("acid")

Made to be watched through `screenshare`: turn that on (no taskbar),
then come here. There are no controls on the glass, so the picture is
the whole screen.

    drag         the filter: across is cutoff, up is resonance
    tap          a new line
    space        stop and start

THE SOUND is two 303s (one oscillator each into a resonant LPF24, the
tb303 app's voice) and a 909, written a beat ahead by `synth.Ticks` into
AMY's sequencer. So it keeps time whatever the picture costs, and keeps
playing when you switch away. Sixteen bars go round: the line opens up,
a second one joins, the kick drops out, a snare roll brings it back.

THE PICTURE is a feedback tunnel at a fifth of the size: each frame is
the last one enlarged a little, dimmed, with this frame's drawing added
in the middle. What is drawn is a ring of the live waveform and a bead
for every note, so everything you hear flies out past you. Nothing here
flashes the whole screen, on purpose: this is made to be broadcast.
"""
import math
import random
import time

import c_shade
import surfer
import synth
import ui

try:
    import c_amy
    c_amy.scope
except (ImportError, AttributeError):
    c_amy = None

amy = synth.amy
W, H = ui.W, ui.APP_H

BPM = 138.0
TICK = 12                       # a sixteenth, at 48 PPQ
AHEAD = 24                      # how far in front the line is written
ROOT = 33                       # A1
FILTER_CEIL = 9000.0            # the LPF24 goes unstable far above this

# ---- the lines: (semitones above ROOT or None, accent, slide) x 16
LINES = (
    "0. 0. 12! 0. 3~ 0. -- 12! 0. 10~ 12. 0! -- 3. 0~ 1!",
    "0! 12. 0. 0~ 12. -- 15! 0. 0. 13~ 12! -- 0. 10. 0! 1~",
    "0. 0! 0~ 12. 0. 7! 0. -- 0~ 12! 0. 3. 0! 6~ 7. 0.",
    "0! -- 0. 12~ 15. 0! 0. 12. -- 0~ 1! 0. 12. 0! 10. 7~",
)


def parse(line):
    out = []
    for w in line.split():
        out.append((None, False, False) if w == "--" else
                   (int(w[:-1]), w[-1] == "!", w[-1] == "~"))
    return out


def mutate(pat):
    """The same line with a few of its steps thrown again."""
    pat = list(pat)
    for _ in range(4):
        pat[random.randint(0, 15)] = (
            random.choice((0, 0, 0, 1, 3, 7, 10, 12, 12, 15, None)),
            random.random() < 0.35, random.random() < 0.3)
    return pat


def hue(h, v=1.0):
    """A bright colour from round the wheel, h in 0..1."""
    h = (h % 1.0) * 6.0
    i = int(h)
    f = h - i
    r, g, b = ((1, f, 0), (1 - f, 1, 0), (0, 1, f),
               (0, 1 - f, 1), (f, 0, 1), (1, 0, 1 - f))[i % 6]
    return surfer.rgb(int(255 * v * r), int(255 * v * g), int(255 * v * b))


# ---------------------------------------------------------------- sound
class Band:
    RING = 128                  # one-shot slots: two bars and more of them

    def __init__(self):
        self.lead = synth.Group("acid", bpm=BPM)    # at 138 and nobody else is
        self.drums = synth.Group("acid drums")
        self.a = self.lead.Oscs(1)
        self.b = self.lead.Oscs(1)
        self.kick = self.drums.DrumHitSynth("909BD")
        self.hat = self.drums.DrumHitSynth("909HH")
        self.open = self.drums.DrumHitSynth("909OH-SHORT")
        self.clap = self.drums.DrumHitSynth("909CLAP")
        self.snare = self.drums.DrumHitSynth("909SD-SHORT")
        self.crash = self.drums.DrumHitSynth("909CRASH")
        self.seq = self.lead.Seq(self.RING)
        self.slot = 0
        self.plan = {}          # step -> what sounds on it, for the picture
        self.pat = parse(LINES[0])
        self.grab = None        # (cutoff, resonance) while a finger is down
        self.cut = 0.3
        self.on = False
        self.ticks = None
        self.phase = 0
        for osc, wave in ((self.a, amy.SAW_DOWN), (self.b, amy.PULSE)):
            osc.send(0, wave=wave, duty=0.5, filter_type=amy.FILTER_LPF24,
                     resonance=3.0, amp="0.4,0,1,1",
                     filter_freq=dict(const=300, eg1=3.0, vel=1.5),
                     bp0="0,1,3000,0.9,8,0", bp1="0,1,180,0,10,0")
        # a dotted eighth of echo, and some dirt
        self.lead.fx(echo=[0.28, int(45000 / BPM), 500, 0.35, 0.0],
                     dist_clip=1, dist_fold=0, dist_drive=3.0, dist_mix=0.5,
                     dist_crush=0)
        self.lead.volume(2.6)
        self.drums.volume(4.6)

    def start(self):
        if self.on:
            return
        self.on = True
        self.phase = self.lead.sequencer.downbeat()
        self.plan = {}
        self.ticks = self.lead.Ticks(self.write, ahead=AHEAD)

    def stop(self):
        if not self.on:
            return
        self.on = False
        self.ticks.release()
        self.ticks = None
        for i in range(self.RING):
            self.seq.clear(i)
        self.a.off(0)
        self.b.off(0)

    def release(self):
        self.stop()
        self.lead.release()
        self.drums.release()

    def put(self, tick, **kw):
        self.seq.oneshot(self.slot, tick, **kw)
        self.slot = (self.slot + 1) % self.RING

    def hit(self, drum, tick, vel):
        self.put(tick, synth=drum.number, note=drum.note(), vel=vel)

    def write(self, t0, t1):
        """Every sixteenth in [t0, t1), none of which has happened yet."""
        n = (t0 - self.phase + TICK - 1) // TICK
        while True:
            tick = self.phase + n * TICK
            if tick >= t1:
                return
            if n >= 0:
                self.step(n, tick)
            n += 1

    def knobs(self, bar, st):
        """(cutoff, resonance), 0..1: the arrangement's, or a finger's."""
        if self.grab is not None:
            return self.grab
        x = (bar + st / 16.0)
        if bar < 8:
            return 0.22 + 0.40 * x / 8.0, 0.60
        if bar < 12:
            return 0.62 - 0.22 * (x - 8) / 4.0, 0.72
        return 0.18 + 0.70 * (x - 12) / 4.0, 0.85       # the climb

    def step(self, n, tick):
        st, bar = n % 16, (n // 16) % 16
        if n and n % 256 == 0:
            self.pat = mutate(self.pat)                 # round again, changed
        cut, res = self.knobs(bar, st)
        self.cut = cut
        semi, acc, _sl = self.pat[st]
        kick = clap = roll = False

        if semi is not None:
            self.note(self.a, st, tick, ROOT + semi, acc, cut, res, self.pat)
        if 8 <= bar < 12 and st % 4 != 0:
            other = self.pat[(st * 3 + 5) % 16]
            if other[0] is not None:
                self.note(self.b, st, tick, ROOT + 24 + other[0] % 12,
                          other[1], cut * 0.8 + 0.15, res, None)

        if bar < 12:
            kick = st % 4 == 0
            clap = st in (4, 12)
        elif bar >= 14:
            roll = st % 2 == 0 or bar == 15
        if kick:
            self.hit(self.kick, tick, 1.0)
        if clap:
            self.hit(self.clap, tick, 0.55)
        if roll:
            self.hit(self.snare, tick, 0.2 + 0.4 * ((bar - 14) * 16 + st) / 32.0)
        if st % 4 == 2:
            self.hit(self.open, tick, 0.45)
        elif bar >= 4:
            self.hit(self.hat, tick, 0.4 if st % 2 == 0 else 0.22)
        if n % 256 == 0:
            self.hit(self.crash, tick, 0.5)

        self.plan[n] = (semi, acc, kick, clap, roll, cut)
        self.plan.pop(n - 32, None)

    def note(self, osc, st, tick, note, acc, cut, res, pat):
        """One 303 note. A slide holds this one into the next, which then
        glides; `pat` None is the second line, which never slides."""
        slide_in = slide_out = False
        if pat is not None:
            was, nxt = pat[(st - 1) % 16], pat[(st + 1) % 16]
            slide_in = was[2] and was[0] is not None
            slide_out = pat[st][2] and nxt[0] is not None
        base = 110.0 * 32.0 ** min(1.0, max(0.0, cut))
        head = math.log(FILTER_CEIL / base, 2)
        eg = min(3.4, head)
        self.put(tick, synth=osc.number, osc=0, note=note,
                 vel=1.0 if acc else 0.6, portamento=55 if slide_in else 0,
                 resonance=0.8 + 4.0 * res ** 1.5,
                 filter_freq=dict(const=base, eg1=eg,
                                  vel=min(1.6, max(0.0, head - eg))),
                 bp1="0,1,%d,0,10,0" % (110 if acc else 240))
        if not slide_out:
            self.put(tick + 7, synth=osc.number, osc=0, vel=0)


# -------------------------------------------------------------- picture
SW, SH = 192, 102               # the tunnel; the screen is five of these
Q = SW / 256.0                  # what is drawn in it was sized at 256 across
STEP_MS = 33                    # a step of the tunnel
PTS = 32                        # points round the ring: a stroke's cost
FACE = 232


def smiley(mouth):
    img = surfer.image_new(FACE, FACE, True)
    c, ink = FACE // 2, surfer.rgb(18, 14, 6)
    img.circle(c, c, 112, ink)
    img.circle(c, c, 105, ((0, 0, surfer.rgb(255, 238, 60)),
                           (0, FACE, surfer.rgb(255, 176, 0))))
    for x in (-34, 34):
        img.ellipse(c + x, c - 30, 12, 25, ink)
    if mouth:                                   # an accent opens it
        img.ellipse(c, c + 40, 42, 34, ink)
        img.ellipse(c, c + 56, 24, 14, surfer.rgb(232, 52, 60))
    else:
        img.bezier([(c - 66, c + 14), (c - 44, c + 82), (c + 44, c + 82),
                    (c + 66, c + 14)], ink, 11)
        for s in (-1, 1):
            img.line(c + s * 74, c + 18, c + s * 58, c + 8, ink, 9)
    img.flush()
    return img


class Acid(ui.App):
    def build(self):
        scr = self.ui
        self.band = Band()
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = self.touch
        scr.add(g)

        self.tun = scr.own(surfer.image_new(SW, SH))
        self.ink = scr.own(surfer.image_new(SW, SH))
        # the last frame, enlarged: a small step, a bigger one when the
        # machine is behind, and the biggest for a kick
        self.zoom = [scr.own(surfer.image_new(SW + d, SH + d // 2))
                     for d in (12, 20, 28)]
        for i in [self.tun, self.ink] + self.zoom:
            i.fill(0)
            i.flush()
        # sixteenths, since that is what the hardware scales in
        k = int(max(W / SW, H / SH) * 16 + 0.99) / 16.0
        self.back = surfer.sprite(self.tun, int(W - SW * k) // 2,
                                  int(H - SH * k) // 2)
        self.back.scale = k
        g.add(self.back)

        self.faces = [scr.own(smiley(m)) for m in (False, True)]
        self.face = []
        for img in self.faces:
            s = surfer.sprite(img, (W - FACE) // 2, (H - FACE) // 2)
            g.add(s)
            self.face.append(s)
        self.face[1].hidden = True
        self.mouth = 0

        self.hint = surfer.label("drag: the filter     tap: a new line     "
                                 "space: stop", 0, 0, surfer.rgb(255, 255, 255),
                                 ui.FONT_SMALL)
        self.hint.x_pos = (W - self.hint.w) // 2
        self.hint.y_pos = H - self.hint.h - 10
        g.add(self.hint)
        scr.after(6000, self.hide_hint)

        self.ring = [(math.cos(i * 2 * math.pi / PTS),
                      math.sin(i * 2 * math.pi / PTS)) for i in range(PTS)]
        self.kick = self.acc = 0.0
        self.peak = 600             # the waveform's own recent size
        self.duet = False           # the second line is playing
        self.last = -1
        self.t = 0.0
        self.was = time.ticks_ms()
        self.down = None
        self.line = 0
        self.band.start()

    def hide_hint(self):
        self.hint.hidden = True

    # ------------------------------------------------------------ hands
    def touch(self, phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            self.down = (x, y, False)
        elif self.down is not None:
            x0, y0, moved = self.down
            moved = moved or abs(x - x0) + abs(y - y0) > 12
            self.down = (x0, y0, moved)
            if moved:
                self.band.grab = (min(1.0, max(0.0, x / W)),
                                  min(1.0, max(0.0, 1.0 - y / H)))
            if phase == surfer.TOUCH_UP:
                self.down = self.band.grab = None
                if not moved:
                    self.new_line()

    def new_line(self):
        self.line = (self.line + 1) % len(LINES)
        self.band.pat = mutate(parse(LINES[self.line]))

    # ------------------------------------------------------- every frame
    def frame(self):
        for kind, txt, _s, _c in surfer.keys():
            if kind == surfer.KEY_TEXT and txt == " ":
                if self.band.on:
                    self.band.stop()
                else:
                    self.band.start()
        # THIRTY STEPS A SECOND, whatever the panel runs at. Each step
        # rounds the dying colours down in 5 bits, so more of them would
        # be shorter trails, and a shared screen is sent at 15 or 30.
        now = time.ticks_ms()
        dt = time.ticks_diff(now, self.was)
        if dt < STEP_MS - 6:
            return True
        self.was = now
        dt = min(100, dt)
        self.t += dt / 1000.0
        self.draw(dt)
        return True

    def draw(self, dt):
        band, ink, t = self.band, self.ink, self.t
        fade = 0.5 ** (dt / 90.0)
        self.kick *= fade
        self.acc *= fade
        cx = SW / 2 + 18 * Q * math.sin(t * 0.7)
        cy = SH / 2 + 9 * Q * math.sin(t * 1.1)

        ink.fill(0)
        n = (band.lead.sequencer.tick() - band.phase) // TICK if band.on else -1
        if n != self.last:
            for m in range(max(self.last + 1, n - 3), n + 1):
                p = band.plan.get(m)
                if p is not None:
                    self.bead(m, p, cx, cy)
            self.last = n

        # the ring: the waveform AMY is playing right now, bent round
        wave = c_amy.scope(PTS)[0] if c_amy is not None else (0,) * PTS
        self.peak = max(600, self.peak * 0.96, max(wave), -min(wave))
        k = (7 + 6 * self.acc) * Q / self.peak
        col = t * 0.09 + 0.3 * band.cut
        self.loop(cx, cy, (28 + 9 * self.kick) * Q, k, wave, hue(col),
                  3 if self.acc > 0.4 else 2)
        if self.duet:                           # the second line's own ring
            self.loop(cx, cy, (41 + 13 * self.kick) * Q, -k, wave,
                      hue(col + 0.5, 0.8), 2)

        # the last frame, bigger and dimmer, with that drawn over it
        z = self.zoom[2 if self.kick > 0.75 else 1 if dt > 45 else 0]
        surfer.image_scale(z, self.tun)
        dx, dy = z.w - SW, z.h - SH
        self.tun.blit(z, -int(dx * cx / SW + 0.5), -int(dy * cy / SH + 0.5))
        c_shade.filter(self.tun, ink, c_shade.FEEDBACK,
                       0.95 if dt < 45 else 0.92, 0.0, 0.0)
        self.back.damage()

        # the face bounces on the kick and opens its mouth for an accent
        m = 1 if self.acc > 0.45 else 0
        if m != self.mouth:
            self.face[self.mouth].hidden = True
            self.face[m].hidden = False
            self.mouth = m
        k = 0.8 + 0.22 * self.kick
        f = self.face[m]
        f.scale = k
        f.x_pos = int(W * cx / SW - FACE * k / 2)
        f.y_pos = int(H * cy / SH - FACE * k / 2 - 14 * self.kick)

    def loop(self, cx, cy, r, k, wave, colour, width):
        """The waveform bent into a ring of radius r."""
        pts = [(cx + c * (r + v * k), cy + s * (r + v * k))
               for (c, s), v in zip(self.ring, wave)]
        pts.append(pts[0])
        self.ink.lines(pts, colour, width)

    def bead(self, n, p, cx, cy):
        semi, acc, kick, clap, roll, _cut = p
        ink = self.ink
        self.duet = 8 <= (n // 16) % 16 < 12
        if kick:
            self.kick = 1.0
        if acc and semi is not None:
            self.acc = 1.0
        if semi is not None:                    # a note, placed by its pitch
            a = n * math.pi / 8 + semi * 0.26
            r = (38 + semi) * Q
            ink.circle(cx + r * math.cos(a), cy + r * 0.8 * math.sin(a),
                       6 if acc else 3,
                       surfer.rgb(255, 255, 255) if acc
                       else hue(semi / 15.0 + self.t * 0.05))
        if clap or roll:                        # four sparks to the corners
            c = hue(0.88 if clap else 0.12, 1.0 if clap else 0.7)
            for i in range(4):
                a = math.pi * (i / 2 + 0.25) + n * 0.1
                x, y = math.cos(a), math.sin(a)
                ink.line(cx + 40 * Q * x, cy + 34 * Q * y,
                         cx + 62 * Q * x, cy + 52 * Q * y, c, 2)

    def closing(self):
        self.band.release()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Acid().present()
if __name__ == "__main__":
    ui.run_standalone()
