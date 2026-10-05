"""splash -- the startup screen, drawn in time with the startup sting.

    splash.start(stings.preset("eno"), sound=True, screen=True)
    splash.tick()          # from the host's frame, until it says done

From black, the tulip's OUTLINE draws itself in, a pale line on the
black -- left petal, right petal, then the centre, a pen running round
each -- over the first notes of the sting. Then the petals fill: each appears on a note, its
colour spinning round the wheel and slowing until it SETTLES on its
own purple as the last note lands (lilac, violet, orchid: the app
icon's three). Then the pen comes back for the side petals' TOPS, the
inner edges above the centre, so the logo is outlined all round. A
beat of stillness, and the whole thing crossfades into the REPL
underneath as the reverb tail dies.

THE PICTURE IS THE APP ICON'S, redrawn here with surfer's shape API
from the same three bezier paths tools/gen_icon.py draws the .icns
from -- the numbers are copied, not shared, because gen_icon is a
CPython tool and this runs on the machine; change one and change the
other. The logo is SIX A8 MASKS behind six sprites: an outline and a
fill per petal, in the icon's own order (left outline, left fill, right
outline, right fill, centre outline, centre fill) so each later layer
covers the one before exactly as the icon's paint does. An A8 mask's
colour is its image's `.tint`, so spinning a petal's hue is a tint
write and a `damage()` per frame and no pixel is ever redrawn; the
outline draws in by APPENDING a few segments a frame (coverage is
additive in a mask, so nothing is cleared); and the crossfade is
`.opacity` on ONE ARGB copy of the finished tulip (the six masks
blitted together over a transparent ground, since six sprites fading
separately show their overlaps through each other) while the black
RECT under it walks its colour to the console's background. The rect
is the whole frame budget on the P4: it was a sprite scaled 9x, which
the hal re-scales whole for every dirty rect over it, and then a
fading full-screen copy of the screen, which left nothing opaque over
the console so every frame of the fade repainted the whole textgrid
beneath -- 70 to 150 ms a frame. An opaque rect stops the compose
walk. Nothing is written to a node whose look did not change: a tint
plus damage() is a repaint of the whole petal.

THE TIMELINE IS THE STING'S. Every phase boundary is read off
`stings.plan()`'s note onsets, so a preset with three slow notes and
one with eight quick ones each get a splash that keeps time with
them: the outline draws over the first two notes, the petals appear on
the notes after, the colours settle on the last, and the fade begins
half the hold later. It is driven by the MACHINE clock (time.ticks_ms)
rather than frames, so the desktop at 60 fps and a slow boot frame on
the board land on the same moments; the sting is written into the C
sequencer from one `synth.soon()` the same instant, so the two cannot
drift apart over five seconds.

It lives on the ROOT, over the task bar, ui.alert's shape: it is the
machine coming up, not an app, so it has no slot and cannot be
switched to. A tap on it skips to the crossfade. It is never started
under the headless harness (tulip.py checks SURF_REPL_FEED) -- a test
reading the framebuffer at frame 10 must not find a black screen with
a tulip on it -- and TULIP_SPLASH=0 / =1 overrides either way.
"""
import math
import time

import surfer

import stings
import ui

try:
    import synth
except ImportError:          # a build with no AMY: the picture, no sound
    synth = None
try:
    import task
except ImportError:
    task = None

# the app icon's colours -- tools/gen_icon.py's LEFT / CENTRE / RIGHT
LEFT = (0xDE, 0xAE, 0xFF)
CENTRE = (0x7A, 0x2C, 0xE2)
RIGHT = (0xE6, 0x62, 0xD4)
INK = (0x0A, 0x08, 0x10)
# THE PEN IS PALE, NOT THE ICON'S INK: this draws on a black screen,
# where a near-black outline is a pen drawing nothing (the first run
# showed three fills with gaps between them and no line anywhere).
# Lavender-white reads as the line being drawn, and the fills then
# colour in between the lines, which is the whole picture.
LINE = (0xF4, 0xEE, 0xFF)
OUTLINE = 46             # the icon's stroke, in its 1000-unit space

FADE_MS = 1500           # the crossfade into the REPL
TOPS_MS = 350            # the side petals' tops, drawn after the settle
APPEAR_MS = 220          # a petal's fill coming up
SPIN_DEG = 900           # how far a petal's hue travels before settling
LOGO = 0.155            # the logo's height as a fraction of the screen's: small, centred, a mark rather than a poster
TAIL_MS = 4000           # how long after the fade the synth is kept


def _bez(p0, p1, p2, p3, n=20):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def _path(*segs):
    pts, cur = [], (0.0, 0.0)
    for seg in segs:
        if seg[0] == "m":
            cur = seg[1]
            pts.append(cur)
        else:
            pts.extend(_bez(cur, seg[1], seg[2], seg[3])[1:])
            cur = seg[3]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def _area(pts):
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    return abs(a) / 2


def _outset(pts, d):
    """gen_icon's: the polygon grown by d along the mean of each
    vertex's edge normals, mitred, on whichever side makes it bigger."""
    n = len(pts)

    def grow(sign):
        out = []
        for i in range(n):
            px, py = pts[i - 1]
            cx, cy = pts[i]
            nx, ny = pts[(i + 1) % n]
            ax, ay = cx - px, cy - py
            bx, by = nx - cx, ny - cy
            la = math.sqrt(ax * ax + ay * ay) or 1.0
            lb = math.sqrt(bx * bx + by * by) or 1.0
            n1 = (sign * ay / la, -sign * ax / la)
            n2 = (sign * by / lb, -sign * bx / lb)
            mx, my = n1[0] + n2[0], n1[1] + n2[1]
            lm = math.sqrt(mx * mx + my * my)
            if lm < 1e-6:
                out.append((cx + n1[0] * d, cy + n1[1] * d))
                continue
            mx, my = mx / lm, my / lm
            cos_half = mx * n1[0] + my * n1[1]
            scale = min(1.0 / max(cos_half, 1e-3), 2.5)
            out.append((cx + mx * d * scale, cy + my * d * scale))
        return out

    a, b = grow(1.0), grow(-1.0)
    return a if _area(a) > _area(b) else b


# The three petals, in the icon's 1000-unit space. The left petal's
# path is tip -> outer edge -> base sweep -> inner edge -> tip; only its
# first two curves are ever SEEN (the inner edge is under the centre
# petal), which is why the outline draws those and stops. VIS is how
# many points of the path that is.
_LEFT = (("m", (118, 128)),
         ("c", (56, 330), (70, 660), (300, 860)),
         ("c", (370, 900), (450, 912), (500, 880)),
         ("c", (500, 700), (490, 560), (500, 420)),
         ("c", (380, 330), (230, 250), (118, 128)))
_CENTRE = (("m", (500, 72)),
           ("c", (566, 250), (728, 470), (728, 640)),
           ("c", (728, 798), (626, 912), (500, 912)),
           ("c", (374, 912), (272, 798), (272, 640)),
           ("c", (272, 470), (434, 250), (500, 72)))
_VIS = 41                # 1 + 2 x 20: the tip and two flattened curves


def _petals():
    left = _path(*_LEFT)
    right = [(1000 - x, y) for x, y in left]
    centre = _path(*_CENTRE)
    return left, right, centre


def _inside(pt, poly):
    """even-odd point-in-polygon"""
    x, y = pt
    n = len(poly)
    hit = False
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            if x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                hit = not hit
    return hit


def _top_run(edge, under):
    """A side petal's INNER edge from its tip down to where it goes
    under the centre petal: the outset edge walked backwards from the
    tip (the inner curves are the end of the path), stopped one point
    past the first that lies inside the centre's ink, so the line
    tucks under the centre's stroke rather than stopping short of it."""
    run = [edge[0]]
    for i in range(len(edge) - 1, _VIS - 1, -1):
        run.append(edge[i])
        if _inside(edge[i], under):
            break
    return run


def _rgb(c):
    return surfer.rgb(c[0], c[1], c[2])


def _hsv(c):
    r, g, b = c[0] / 255.0, c[1] / 255.0, c[2] / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        h = 0.0
    elif mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return h, (d / mx if mx else 0.0), mx


def _from_hsv(h, s, v):
    h = h % 360
    i = int(h // 60)
    f = h / 60 - i
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    r, g, b = ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))[i]
    return surfer.rgb(int(r * 255), int(g * 255), int(b * 255))


def _unpack(c):
    """an rgb565 int (or an (r, g, b) tuple) -> (r, g, b)"""
    if isinstance(c, tuple):
        return c
    return (((c >> 11) & 31) << 3, ((c >> 5) & 63) << 2, (c & 31) << 3)


class Splash:
    def __init__(self, p, sound=True, screen=True, w=None, h=None, bg=None):
        self.p = stings.clamp(p)
        self.done = False
        self.group = None
        self.snd = None
        self.baked = None       # the finished tulip as ONE sprite, for the fade
        self.baked_img = None
        self._frames = []
        self._last_us = None
        self._n = 0             # ticks so far, for the round-robin below
        self._ground = None     # the rect's last colour, as written
        _log[0] = self._frames
        # what the fade lands on: the colour under the splash, the
        # console's background at boot
        self.bg = _unpack(bg) if bg is not None else INK
        W = w or ui.W
        H = h or ui.H
        ev, end = stings.plan(self.p)
        onsets = [e["at"] for e in ev if e["voice"] == "bell" and e["vel"] > 0]
        onsets.sort()
        n = len(onsets)
        # the phases, off the figure: see the module docstring
        self.lines_end = max(400.0, onsets[min(2, n - 1)]) if n > 1 else 600.0
        self.appear = []
        for k in range(3):
            i = int(math.ceil((k + 1) * (n - 1) / 3.0))
            self.appear.append(onsets[min(n - 1, max(1, i))] if n > 1 else self.lines_end)
        # settle on the LAST NOTE'S ONSET, not on the end of the hold:
        # the colours should land as the chord does, and the hold is the
        # stillness before the fade
        self.settle = max(onsets[-1] if n else 0.0, self.lines_end + 300.0)
        self.fade_at = self.settle + max(400.0, self.p["hold"] * 0.5)
        self.total = self.fade_at + FADE_MS
        self.t0 = time.ticks_ms()
        if sound and synth is not None:
            self._play(ev)
        if screen:
            self._build(W, H)

    # -- the sound --------------------------------------------------------

    def _play(self, ev):
        p = self.p
        self.snd = synth.Group("startup")
        bell = self.snd.Synth(polyphony=10, patch=stings.BELLS[p["bell"]][0])
        padp = stings.PADS[p["pad"]][0]
        pad = self.snd.Synth(polyphony=4, patch=padp) if padp is not None else None
        self.snd.volume(p["level"])
        for k, v in stings.fx(p).items():
            self.snd.fx(**{k: v})
        t = synth.soon()
        for e in ev:
            kw = {"note": e["note"], "vel": e["vel"],
                  "ticks": t + synth.ms_ticks(e["at"])}
            if e["voice"] == "bell":
                if "pan" in e:
                    kw["pan"] = e["pan"]
                bell.send(**kw)
            elif pad is not None:
                pad.send(**kw)

    # -- the picture ------------------------------------------------------

    def _build(self, W, H):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda _ph, _x, _y: self.skip()
        # the black: a RECT. It was a 128 px image scaled 9x to cover
        # the screen, and on the P4 that is the dearest node there is --
        # a scaled sprite is re-scaled WHOLE for every dirty rect over
        # it (track's lesson), so every petal that changed colour cost a
        # full re-scale of the black beneath it, and the animation
        # stuttered. A rect is one fill per dirty rect. It has no
        # opacity, and needs none: the fade hides it behind the baked
        # copy of the finished screen.
        self.black = surfer.rect(0, 0, W, H, _rgb(INK))
        g.add(self.black)

        S = int(min(W, H) * LOGO)
        self.k = S / 1000.0
        ox, oy = (W - S) // 2, (H - S) // 2
        self.box = (ox, oy, S)
        self.size = (W, H)
        left, right, centre = _petals()
        self.imgs = []
        self.sprites = []
        self.strokes = []       # per petal: [points to draw, drawn so far, sprite, image]
        self.tops = []          # the side petals' inner edges, drawn last
        self.fills = []
        centre_ink = _outset(centre, OUTLINE)
        self.boxes = []         # per image: where it sits in the logo's square
        for pts, col, closed in ((left, LEFT, False), (right, RIGHT, False),
                                 (centre, CENTRE, True)):
            # the outline is a stroke along the ink's own outer edge,
            # centred OUTLINE/2 out from the petal's edge and OUTLINE
            # wide, so what shows outside the fill is the icon's band
            edge = _outset(pts, OUTLINE / 2.0)
            # EACH LAYER'S IMAGE IS ITS PETAL'S BOUNDING BOX, not the
            # whole square: a damage() repaints the node, and a blend
            # costs its pixels, so a side petal's stroke in a square the
            # size of the logo was three times the pixels it needed every
            # time the pen moved. The box is the stroked edge's, grown by
            # the stroke's own half width.
            bx0 = int(min(x for x, _y in edge) - OUTLINE) - 1
            by0 = int(min(y for _x, y in edge) - OUTLINE) - 1
            bx1 = int(max(x for x, _y in edge) + OUTLINE) + 2
            by1 = int(max(y for _x, y in edge) + OUTLINE) + 2
            bw, bh = int((bx1 - bx0) * self.k) + 1, int((by1 - by0) * self.k) + 1
            px, py = int(bx0 * self.k), int(by0 * self.k)

            def L(ps, bx0=bx0, by0=by0):
                return [((x - bx0) * self.k, (y - by0) * self.k) for x, y in ps]
            run = edge if closed else edge[:_VIS]
            if closed:
                run = run + [run[0]]
            stroke = surfer.image_new(bw, bh, surfer.A8)
            stroke.tint = _rgb(LINE)
            sp = surfer.sprite(stroke, ox + px, oy + py)
            g.add(sp)
            self.imgs.append(stroke)
            self.boxes.append((px, py))
            self.sprites.append(sp)
            self.strokes.append([L(run), 1, sp, stroke])
            if not closed:
                self.tops.append([L(_top_run(edge, centre_ink)), 1, sp, stroke])
            fill = surfer.image_new(bw, bh, surfer.A8)
            fill.poly(L(pts), _rgb(col))
            fill.flush()
            fill.tint = _rgb(col)
            fp = surfer.sprite(fill, ox + px, oy + py)
            self.boxes.append((px, py))
            fp.opacity = 0.0
            g.add(fp)
            self.imgs.append(fill)
            self.sprites.append(fp)
            # [sprite, image, final hsv, last tint written, last opacity]
            self.fills.append([fp, fill, _hsv(col), None, 0.0])
        surfer.screen().add(g)
        self.group = g

    def skip(self):
        """Straight to the crossfade, from a tap."""
        now = time.ticks_diff(time.ticks_ms(), self.t0)
        if now < self.fade_at:
            self.t0 -= int(self.fade_at - now)

    def tick(self):
        """One frame; True while still on screen."""
        if self.done:
            return False
        t = time.ticks_diff(time.ticks_ms(), self.t0)
        us = time.ticks_us()
        if self._last_us is not None:
            self._frames.append((t, time.ticks_diff(us, self._last_us), 0))
        self._last_us = us
        r = self._tick(t)
        if self._frames:
            f = self._frames[-1]
            self._frames[-1] = (f[0], f[1], time.ticks_diff(time.ticks_us(), us))
        return r

    def _tick(self, t):
        if self.group is None:
            if t >= self.total:
                self._finish()
            return not self.done
        # 1. the outline draws in, one petal after another
        self._pen(self.strokes, t / self.lines_end)
        # 1b. ...and the side petals' TOPS, their inner edges above the
        # centre, once the colours have settled: the last lines drawn,
        # so the finished logo is outlined all round
        if t >= self.settle:
            self._pen(self.tops, (t - self.settle) / TOPS_MS)
        # 2. the petals fill, spinning, and settle. THE CENTRE FIRST: the
        # side petals' inner edges run under it (that is how the icon
        # hides them), so a side petal filled before the centre shows a
        # flat cut where the centre will be. Its sprite is topmost
        # already; only the order of appearance had to follow.
        # ONLY WHAT CHANGED IS WRITTEN: a tint write plus damage() is a
        # repaint of the whole petal, and after the settle (and after
        # the appear ramp) nothing about it is different from the frame
        # before. Writing it anyway kept three petals repainting every
        # frame for the rest of the show. AND ONE PETAL A FRAME, round
        # robin: three repainting in one frame is a dirty rect the size
        # of the logo and six blends over it, which on the P4X just
        # missed the vsync (a third of the spin's frames at 25 ms,
        # measured); one petal is its own box and lands inside it. A
        # colour step every third frame is 20 a second, which a spin
        # that is slowing anyway does not show.
        self._n += 1
        for i, f in enumerate(self.fills):
            if (i + self._n) % 3:
                continue
            sp, img, (h, s, v), last_tint, last_op = f
            at = self.appear[(i + 1) % 3]
            if t < at:
                continue
            op = min(1.0, (t - at) / float(APPEAR_MS))
            if op != last_op:
                sp.opacity = op
                f[4] = op
            span = max(1.0, self.settle - at)
            u = max(0.0, (self.settle - t) / span)      # 1 at appear, 0 at settle
            spin = SPIN_DEG * u * u                        # slows into place
            tint = _from_hsv(h + spin, s if u <= 0 else min(1.0, s + 0.3 * u), v)
            if tint != last_tint:
                img.tint = tint
                sp.damage()
                f[3] = tint
        # 2b. the composite for the fade is made in the STILLNESS, once
        # the pen and the last petal are done and before anything fades:
        # it is a 400 ms stall on the P4 (six per-pixel blits), and a
        # stall on a picture nothing is moving in is invisible, where
        # the same stall at the first frame of the fade was a hitch
        if self.baked is None and t >= self.settle + TOPS_MS + 40:
            self._bake()
        # 3. the crossfade -- OF ONE PICTURE, OVER AN OPAQUE RECT. Six
        # sprites fading separately show their overlaps through each
        # other half way down (the side petals' hidden edges surfacing
        # under the centre, which read as a solid piece going first), so
        # the finished tulip is composited ONCE into one ARGB image over
        # a transparent ground and that one sprite fades. Under it the
        # black RECT walks its colour to the console's background. The
        # rect is what keeps this at frame rate on the P4: a fading
        # full-screen copy of the whole screen (the previous cut) left
        # nothing opaque over the console, so every frame of the fade
        # repainted the entire textgrid underneath before blending a
        # screen's worth of pixels -- 70 to 150 ms a frame, measured. An
        # opaque rect stops the compose walk; a frame is then one fill
        # and a 372-pixel-square blend. What the REPL's text and the
        # task bar do is appear when the rect goes, a frame at the end.
        if t >= self.fade_at:
            if self.baked is None:
                self._bake()
            a = max(0.0, 1.0 - (t - self.fade_at) / float(FADE_MS))
            self.baked.opacity = a
            # the rect's colour is written only when its RGB565 value
            # moves: a recolour dirties the whole screen, and between
            # near-black and a dark console the walk has about a dozen
            # distinct 565 values in it, not ninety -- written every
            # frame it put the whole fade at 25 ms a frame on the P4X
            c = surfer.rgb(*[int(INK[i] * a + self.bg[i] * (1 - a)) for i in range(3)])
            if c != self._ground:
                self._ground = c
                self.black.set_color(c)
            if a <= 0:
                self._finish()
        return not self.done

    def _bake(self):
        """The six layers composited into one ARGB image, in their own
        order, over nothing -- image.blit is src-over and reads an A8
        mask through its tint -- so the tulip can fade alone."""
        ox, oy, S = self.box
        img = surfer.image_new(S, S, 1)            # ARGB
        mv = memoryview(img)
        mv[:] = bytes(len(mv))                     # transparent, not fill()'s full alpha
        for src, (bx, by) in zip(self.imgs, self.boxes):
            img.blit(src, bx, by)
        img.flush()
        self.baked_img = img
        for sp in self.sprites:
            sp.hidden = True
        self.baked = surfer.sprite(img, ox, oy)
        self.group.add(self.baked)

    def _pen(self, strokes, f):
        """Draw `strokes` up to fraction f of their total length, in
        order, appending only the segments not yet drawn."""
        f = min(1.0, max(0.0, f))
        total = sum(len(s[0]) - 1 for s in strokes)
        want = int(total * f)
        for st in strokes:
            run, drawn, sp, img = st
            seg = len(run) - 1
            if want <= 0:
                break
            k = min(seg, want)
            want -= seg
            if k > drawn - 1:
                img.lines(run[drawn - 1:k + 1], _rgb(INK), OUTLINE * self.k)
                img.flush()
                sp.damage()
                st[1] = k + 1

    def _finish(self):
        self.done = True
        if self.group is not None:
            g, self.group = self.group, None
            g.destroy()
            for img in self.imgs:
                img.destroy()
            if self.baked_img is not None:
                self.baked_img.destroy()
        if self.snd is not None:
            snd, self.snd = self.snd, None
            if task is not None:
                task.after(TAIL_MS, snd.release)      # the tail rings on
            else:
                snd.release()


_live = [None]
_log = [[]]              # the last run's frames: (ms since start, interval us, own tick us)


def frame_log():
    """The last splash's frames, one tuple each: ms since it started,
    the interval since the previous tick in microseconds, and how long
    its own tick took. For reading a stutter off a real boot over the
    serial mirror -- a splash started from the prompt runs on a machine
    that has finished coming up, and measured smooth where the boot's
    did not."""
    return _log[0]


def start(p=None, sound=True, screen=True, bg=None):
    """Begin one. A second start replaces the first. `bg` is the colour
    the fade lands on -- whatever is under the splash."""
    if _live[0] is not None:
        _live[0]._finish()
    _live[0] = Splash(p if p is not None else stings.preset(stings.STARTUP),
                      sound=sound, screen=screen, bg=bg)
    return _live[0]


def tick():
    """From the host's frame; cheap when nothing is up."""
    s = _live[0]
    if s is not None and not s.tick():
        _live[0] = None


def running():
    return _live[0] is not None
