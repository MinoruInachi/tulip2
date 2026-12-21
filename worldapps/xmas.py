# xmas -- a drive through the snow, to Jingle Bells.
#
# A winter night: stars and a moon over the hills, snow coming down, and
# the camera gliding between snowy trees, snowmen, presents and a
# reindeer while AMY plays Jingle Bells (James Pierpont, 1857: public
# domain) on a bell, a bass and a shake of sleigh bells.
#
# THE MODELS ARE REAL 3D (Kenney's Holiday Kit, CC0, the .glb files
# beside this one) AND THE SCENE IS NOT RENDERED IN 3D EVERY FRAME. A
# mesh render is milliseconds on the board and there are twenty things
# on screen, so each model is rendered at startup at a few sizes, each
# half the one before, and what moves through the scene is those
# pictures: placed by a perspective divide and SCALED by the sprite to
# the exact size the distance asks for, from the next picture up, so
# the scale is always between a half and one and nothing is blown up
# soft. (A mipmap, in other words.)
#
# THE SCALING IS THE EXPENSIVE PART ON THE BOARD, and is here on
# purpose: a scaled sprite is re-scaled whole for every dirty rect it
# touches (track's lesson), and every one of these moves every frame.
# The first cut wore the nearest of a dozen fixed sizes and never
# scaled, which popped 18% at a time. This is smooth, and what it costs
# on the glass has not been measured.
#
#   - every picture's size is EVEN, for the board's 2D engine.
#   - an image is the app's to free: self.ui.own().
#
# The three snowflakes turning in the sky ARE rendered live, a frame
# each in turn, because turning is the one thing a picture cannot do.
#
# The tune lives in AMY's C sequencer, written once: it keeps time
# whatever the frame rate is, and keeps playing behind the REPL.

import math

import surfer
import ui
import art

try:
    import synth
    amy = synth.amy
except ImportError:
    synth = None

W, H = ui.W, ui.APP_H
HORIZON = int(H * 0.40)
F = H * 0.40                   # pixels per world unit at z = 1
CAM_H = 1.5                    # the eye, above the snow: a sleigh's view
Z_NEAR = 1.0                   # where the ground meets the screen's foot
LOOP_Z = 15.0                  # the scene repeats every this far
SPEED = 1.5                    # world units a second
STEP = 0.5                     # one rung of a size ladder to the next

SKY_TOP = (6, 8, 30)
SKY_LOW = (24, 30, 78)
SNOW_FAR = (150, 170, 210)
SNOW_NEAR = (236, 242, 255)

# name: how big its picture is in the world, how far it is turned, and
# how much of the picture's width it uses (a tree is tall and narrow,
# and a square picture of one is 40% empty memory)
MODELS = {
    "tree-snow-a":         (2.1, 30, 0.62),
    "tree-snow-b":         (2.3, 200, 0.62),
    "tree-snow-c":         (1.9, 110, 0.62),
    "tree-decorated-snow": (2.4, 20, 0.62),
    "snowman-hat":         (1.1, 205, 0.8),
    "present-a-cube":      (0.55, 40, 1.0),
    "reindeer":            (1.3, 240, 1.0),
    "lantern":             (1.0, 30, 0.6),
    "sled":                (0.9, 300, 1.0),
    "train-locomotive":    (1.2, 250, 1.0),
}

# what stands where: (model, x across, z along), x in world units either
# side of the path. Trees crowd the edges; the small things sit nearer.
SCENE = [
    ("tree-snow-a", -2.1, 0.5), ("tree-snow-b", 2.4, 1.3),
    ("snowman-hat", -1.3, 2.2), ("tree-snow-c", 3.4, 2.9),
    ("tree-decorated-snow", -3.0, 3.8), ("present-a-cube", 1.2, 4.4),
    ("tree-snow-b", -4.4, 5.0), ("tree-snow-a", 2.0, 5.8),
    ("reindeer", -1.5, 6.6), ("tree-snow-c", -2.6, 7.3),
    ("lantern", 1.3, 8.0), ("tree-snow-b", 3.2, 8.6),
    ("tree-snow-a", -3.6, 9.4), ("sled", 1.5, 10.1),
    ("tree-decorated-snow", 2.6, 10.9), ("tree-snow-c", -1.9, 11.7),
    ("train-locomotive", -1.4, 12.6), ("tree-snow-b", 4.2, 13.2),
    ("tree-snow-a", -4.6, 13.9), ("present-a-cube", -1.1, 14.5),
]

# ---- Jingle Bells, in G. (note, beats); 0 is a rest. ----
G4, A4, B4, C5, D5, E5 = 67, 69, 71, 72, 74, 76
D4, E4, FS4 = 62, 64, 66
_HEAD = [(B4, 1), (B4, 1), (B4, 2), (B4, 1), (B4, 1), (B4, 2),
         (B4, 1), (D5, 1), (G4, 1.5), (A4, .5), (B4, 4),
         (C5, 1), (C5, 1), (C5, 1.5), (C5, .5),
         (C5, 1), (B4, 1), (B4, 1), (B4, .5), (B4, .5)]
CHORUS = (_HEAD + [(B4, 1), (A4, 1), (A4, 1), (B4, 1), (A4, 2), (D5, 2)]
          + _HEAD + [(D5, 1), (D5, 1), (C5, 1), (A4, 1), (G4, 4)])
VERSE = [(D4, 1), (B4, 1), (A4, 1), (G4, 1), (D4, 3), (D4, .5), (D4, .5),
         (D4, 1), (B4, 1), (A4, 1), (G4, 1), (E4, 4),
         (E4, 1), (C5, 1), (B4, 1), (A4, 1), (FS4, 4),
         (D5, 1), (D5, 1), (C5, 1), (A4, 1), (B4, 4),
         (D4, 1), (B4, 1), (A4, 1), (G4, 1), (D4, 4),
         (D4, 1), (B4, 1), (A4, 1), (G4, 1), (E4, 3), (E4, 1),
         (E4, 1), (C5, 1), (B4, 1), (A4, 1), (D5, 1), (D5, 1), (D5, 1), (D5, 1),
         (E5, 1), (D5, 1), (C5, 1), (A4, 1), (G4, 2), (0, 2)]
MELODY = VERSE + CHORUS
# one chord a bar: root, fifth (the bass walks between them)
_G, _C, _D, _A = (43, 50), (48, 43), (50, 45), (45, 52)
BARS = ([_G, _G, _G, _C, _C, _D, _D, _G, _G, _G, _G, _C, _C, _G, _D, _G]
        + [_G, _G, _G, _G, _C, _G, _A, _D, _G, _G, _G, _G, _C, _G, _D, _G])
PPQ = 48
LOOP = len(BARS) * 4 * PPQ
BPM = 112


def rgb(c):
    return surfer.rgb(c[0], c[1], c[2])


def mix(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t), int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


class Rand:
    """The same scene every time, and no clock to seed from."""

    def __init__(self, seed):
        self.s = seed

    def __call__(self, n):
        self.s = (self.s * 1103515245 + 12345) & 0x7fffffff
        return (self.s >> 8) % n


class Xmas(ui.App):
    def build(self):
        self.rnd = Rand(1225)
        self.dist = 0.0
        self.live = 0
        self.snd = None
        self.sky()
        self.ladders = {}
        for name in MODELS:
            self.ladders[name] = self.ladder(name)
        self.things = []
        self.layer = surfer.group(0, 0)
        self.layer.set_clip(W, H)       # a group with no size draws nothing
        self.ui.add(self.layer)
        for name, x, z in SCENE:
            rungs = self.ladders[name]["rungs"]
            sprites = []
            for size, img, _w in rungs:
                sp = surfer.sprite(img, 0, 0)
                sp.hidden = True
                sprites.append(sp)
            self.things.append({"name": name, "x": x, "z": z,
                                "sprites": sprites, "on": -1})
        self.order = None
        self.flakes3d()
        self.snow()
        t = surfer.label("Happy holidays from SPSS", 0, 14,
                         surfer.rgb(255, 240, 200), ui.FONT_BIG)
        t.x_pos = (W - t.w) // 2
        self.ui.add(t)
        self.music()
        self.place(0.0)

    # ---- the still part: sky, stars, moon, hills, snow ----
    def sky(self):
        img = surfer.image_new(W, H, 0)
        self.ui.own(img)
        for y in range(0, HORIZON, 2):
            img.fill(rgb(mix(SKY_TOP, SKY_LOW, y / HORIZON)), 0, y, W, 2)
        rnd = self.rnd
        for _ in range(150):
            x, y = rnd(W), rnd(HORIZON - 20)
            b = 120 + rnd(136)
            s = 1 + (rnd(7) == 0)
            img.fill(surfer.rgb(b, b, min(255, b + 30)), x, y, s, s)
        mx, my = int(W * 0.80), int(HORIZON * 0.30)
        img.circle(mx, my, 34, surfer.rgb(250, 246, 220))
        img.circle(mx - 12, my - 8, 30, rgb(mix(SKY_TOP, SKY_LOW, 0.3)))
        # two ranges of hills against the sky, the far one darker
        for base, amp, col, ph in ((HORIZON - 6, 26, (40, 50, 96), 0.0),
                                   (HORIZON + 2, 16, (88, 104, 150), 2.1)):
            pts = [(0, HORIZON + 4)]
            for i in range(0, 33):
                x = i * W // 32
                h = amp * (0.55 + 0.45 * math.sin(i * 0.61 + ph)
                           * math.sin(i * 0.23 + ph * 2))
                pts.append((x, int(base - h)))
            pts.append((W, HORIZON + 4))
            img.poly(pts, rgb(col))
        for y in range(HORIZON, H, 2):
            t = (y - HORIZON) / (H - HORIZON)
            img.fill(rgb(mix(SNOW_FAR, SNOW_NEAR, t ** 0.6)), 0, y, W, 2)
        self.ui.add(surfer.sprite(img, 0, 0))
        # a few stars that twinkle: a rect each, shown and hidden
        self.twinkle = []
        for _ in range(10):
            r = surfer.rect(rnd(W), rnd(HORIZON - 40), 3, 3,
                            surfer.rgb(255, 255, 255))
            self.ui.add(r)
            self.twinkle.append((r, rnd(1000) / 100.0))

    # ---- one model, rendered at every size it will be seen at ----
    def ladder(self, name):
        world, turn, wide = MODELS[name]
        top = int(world * F / Z_NEAR * 0.85) // 2 * 2    # its size up close
        top = max(48, min(top, 380))
        mesh = art.mesh(name + ".glb")
        rungs = []
        foot = 1.0
        size = top
        while size >= 28:
            # RENDERED, not scaled down from the big one: surfer's image
            # scaler has no CPU path for a picture with transparency, so
            # on a desktop or in a browser the copies came out empty.
            # The model is a few hundred triangles; this is a moment at
            # startup and every size is as sharp as the first.
            w = int(size * wide) // 2 * 2
            img = surfer.image_new(w, size, 1)
            self.ui.own(img)
            mv = memoryview(img)
            mv[:] = bytes(len(mv))              # transparent, not black
            mesh.render(img, 10, turn, 0, size * 0.46, w / 2, size / 2)
            img.flush()
            if not rungs:
                # where it stands: the lowest row with anything in it
                stride = img.stride
                blank = bytes(stride)
                base = size
                while base > 1 and \
                        bytes(mv[(base - 1) * stride:base * stride]) == blank:
                    base -= 1
                foot = base / size
            rungs.append((size, img, w))
            size = int(size * STEP) // 2 * 2
        return {"rungs": rungs, "foot": foot, "world": world}

    def flakes3d(self):
        self.flake_mesh = art.mesh("snowflake-a.glb")
        self.flakes = []
        for i, (fx, fy) in enumerate(((0.16, 0.20), (0.50, 0.30), (0.66, 0.12))):
            img = surfer.image_new(72, 72, 1)
            self.ui.own(img)
            sp = surfer.sprite(img, int(W * fx), int(HORIZON * fy) + 36)
            self.ui.add(sp)
            self.flakes.append((img, sp, i * 1.7))
        self.flake_clear = bytes(len(memoryview(self.flakes[0][0])))
        for i in range(len(self.flakes)):
            self.turn_flake(i, 0.0)

    def turn_flake(self, i, t):
        img, sp, ph = self.flakes[i]
        memoryview(img)[:] = self.flake_clear
        self.flake_mesh.render(img, 20 + 15 * math.sin(t * 0.7 + ph),
                               t * 50 + ph * 60, t * 20, 30)
        img.flush()
        sp.damage()

    def snow(self):
        rnd = self.rnd
        self.snowflakes = []
        for i in range(56):
            depth = i % 3                       # 0 far .. 2 near
            s = 2 + depth * 2
            r = surfer.rect(0, 0, s, s, surfer.rgb(255, 255, 255))
            self.ui.add(r)
            self.snowflakes.append([r, float(rnd(W)), float(rnd(H)),
                                    40.0 + depth * 45 + rnd(20),
                                    rnd(628) / 100.0, depth])

    # ---- the tune ----
    def music(self):
        if synth is None:
            return
        snd = self.snd = synth.Group("xmas")
        bell = snd.Synth(polyphony=4, patch=118)        # Juno "Ping Bell"
        bass = snd.Synth(polyphony=1, patch=0)
        jingle = snd.Synth(polyphony=1, patch_string=synth.patch(dict(
            osc=0, wave=amy.NOISE, filter_type=amy.FILTER_HPF,
            filter_freq=7000, resonance=1.5, bp0="0,1,45,0.15,60,0")))
        song = []
        t = 0
        for note, beats in MELODY:
            if note:
                song.append((t, dict(synth=bell.number, note=note + 12,
                                     vel=0.55)))
            t += int(beats * PPQ)
        for bar, (root, fifth) in enumerate(BARS):
            b0 = bar * 4 * PPQ
            for beat, n in ((0, root), (2, fifth)):
                at = b0 + beat * PPQ
                song.append((at, dict(synth=bass.number, note=n, vel=0.5)))
                song.append((at + PPQ + 30, dict(synth=bass.number, note=n,
                                                 vel=0)))
            for beat in range(4):               # sleigh bells on the beat,
                at = b0 + beat * PPQ            # and softer between
                song.append((at, dict(synth=jingle.number, note=96, vel=0.22)))
                song.append((at + PPQ // 2, dict(synth=jingle.number, note=96,
                                                 vel=0.10)))
        self.tempo_was = synth.tempo()
        synth.tempo(BPM)
        phase = synth.downbeat()
        seq = snd.Seq(len(song))
        for i, (at, kw) in enumerate(song):
            seq.set(i, tick=phase + at, period=LOOP, **kw)
        snd.fx(reverb=[0.6, 0.85, 0.5])
        snd.volume(0.8)

    def activate(self):
        if self.snd is not None:
            synth.tempo(BPM)
            self.snd.unmute()

    def deactivate(self):
        if self.snd is not None:
            self.snd.mute()

    def closing(self):
        if self.snd is not None:
            self.snd.release()
            synth.tempo(self.tempo_was)

    # ---- every frame ----
    def place(self, t):
        cam_x = 0.55 * math.sin(t * 0.27) + 0.25 * math.sin(t * 0.11)
        order = []
        for th in self.things:
            z = (th["z"] - self.dist) % LOOP_Z + Z_NEAR
            th["zz"] = z
            order.append((z, th))
        # far things first, and only when the order really changed: a
        # re-add damages each sprite, so it happens once per thing that
        # wraps round to the back, not once a frame
        order.sort(key=lambda p: -p[0])
        ids = [id(p[1]) for p in order]
        if ids != self.order:
            self.order = ids
            for _z, th in order:
                for sp in th["sprites"]:
                    sp.detach()
                    self.layer.add(sp)
        for z, th in order:
            lad = self.ladders[th["name"]]
            px = lad["world"] * F / z           # the size it should be
            rungs = lad["rungs"]
            k = 0                               # the smallest picture
            while k + 1 < len(rungs) and rungs[k + 1][0] >= px:   # not under it
                k += 1
            size, _img, wpx = rungs[k]
            sc = px / size
            if sc > 1.25:
                sc = 1.25                       # right up close: do not blow up
            sx = W // 2 + int((th["x"] - cam_x) * F / z)
            gy = HORIZON + int(CAM_H * F / z)
            sprites = th["sprites"]
            if th["on"] != k:
                if th["on"] >= 0:
                    sprites[th["on"]].hidden = True
                sprites[k].hidden = False
                th["on"] = k
                th["sc"] = None
            sp = sprites[k]
            if th.get("sc") is None or abs(sc - th["sc"]) > 0.004:
                th["sc"] = sc
                sp.scale = sc
            sc = th["sc"]
            sp.x_pos = sx - int(wpx * sc / 2)
            sp.y_pos = gy - int(lad["foot"] * size * sc)
            # in from the mist at the far end, and out past the eye
            far = LOOP_Z + Z_NEAR - z
            op = 1.0
            if far < 2.0:
                op = far / 2.0
            elif z < Z_NEAR + 0.25:
                op = (z - Z_NEAR) / 0.25
            op = max(0.0, min(1.0, op))
            if op != th.get("op"):
                th["op"] = op
                sp.opacity = op

    def frame(self):
        t = self.ui.now()
        dt = t - getattr(self, "last", t)
        self.last = t
        if dt > 0.1:
            dt = 0.1
        self.dist += SPEED * dt
        self.place(t)
        # snow: down, and sideways on a slow breeze
        wind = 18.0 * math.sin(t * 0.4)
        for f in self.snowflakes:
            r, x, y, vy, ph, depth = f
            y += vy * dt
            x += (wind + 14.0 * math.sin(t * 1.3 + ph)) * dt * (0.5 + depth * 0.4)
            if y > H:
                y -= H + 6
            if x < -6:
                x += W + 6
            elif x > W:
                x -= W + 6
            f[1], f[2] = x, y
            r.x_pos, r.y_pos = int(x), int(y)
        for r, ph in self.twinkle:
            r.hidden = math.sin(t * 2.2 + ph * 6.28) < 0.2
        self.live = (self.live + 1) % (len(self.flakes) * 2)
        if self.live % 2 == 0:                  # one flake every other frame
            self.turn_flake(self.live // 2, t)
        for k in surfer.keys():
            pass
        return True


Xmas().present()
