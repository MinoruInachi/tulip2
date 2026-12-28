# Parallax scrolling on surfer layers: three wrap-scrolling strips at
# Tulip 2's parallax: surfer's compositor demo grown into the real game —
# it plays music and sound through AMY when the device build (c_amy) is
# present, and runs silent anywhere else (desktop SDL, web).
# 0.1x / 0.5x / 1x with a bobbing ship on top, and a once-a-second fps
# print — the "how fast can surfer scroll full-screen graphics"
# measurement (numbers in DESIGN.md).
#
# The layer recipe: bake tiles into ONE opaque strip per layer at load
# time (surfer.image_new + img.blit), stack surfer.layer() nodes in
# vertically DISJOINT bands, fast_scroll(True) each. Per frame each band
# is one DMA band copy from the last-presented frame plus a sliver
# repaint (the streaming band_shift path) instead of a full recompose —
# 19 fps naive vs full frame rate this way, on the P4. Overlay sprites
# (the ship) must be later siblings of the layers; the layers damage
# them as they shift.
#
# The mountains are PROCEDURAL: gradient-filled triangles from the shape
# API (img.poly with linear-gradient paints), snowcaps included — no
# mountain art anywhere. Three of them are volcanoes: their lava veins
# are bezier strokes baked into A8 masks (coverage-with-falloff), each
# an overlay sprite whose .tint cycles through ember colors per frame —
# Amiga-style color cycling, one hardware blend per volcano.
#
# Run from repl mode: import parallax   (desktop, P4, or web)
import math
import time

import surfer

import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

# The run, at module scope so `parallax.state["score"]` works from the
# REPL and a test can watch a crash happen. "dead" is the frames left in
# the you-died sequence and "sigh" the index of the next note of it.
state = {"frames": 0, "t0": 0, "n": 0, "score": 0, "dead": 0, "sigh": 0}

# tulip2's UI faces, surfer built-ins by name (see tulip.py): Adobe X11
# Helvetica, a real bitmap face at each designed size.
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG
SW = 2048                     # strip width; % 64 == 0 so tiles seam cleanly

# LETTERBOXED, and it is a performance decision as much as a look.
#
# Every band-shifted layer must repair whatever is painted ABOVE it —
# surf_damage_above, the fix that stopped tulip's task bar smearing. When
# the bands tiled the full 600px, the sky band contained the switch/quit
# buttons (y 4..30) and the ground band contained `apps` (y 566..594), so
# each frame's shifts re-damaged tulip's chrome and this app's own HUD.
# Measured: surfer.tick() was 22-28ms of a 33ms budget, ~9-12 dirty rects
# over ~52 kpx, and compose cost tracks AREA (~0.17ms/kpx) far more than
# rect count.
#
# So the scrolling world gets a band that touches no chrome, and the bar
# on top is a plain static rect. Nothing above a layer means nothing to
# repair.
#
# AND NO CLIP ROUND THE WORLD, which is the other half and the one that
# broke. The world used to be laid out for a 600px screen (a bar top AND
# bottom, 528 rows between) while the app is only ever given ui.APP_H,
# so the ground ran under tulip's task bar and a clipped `scene` group
# hid the overhang. surfer refuses the band-shift fast path for any
# layer with a clipping ancestor, so all three layers silently fell back
# to a FULL repaint every frame: ~1 Mpx of PPA work plus its triple-
# buffer forward copy, 28 ms of a 33 ms frame (measured on the P4X,
# 2026-09-24, 25 fps). The world now ends where the task bar starts,
# and the sky -- a procedural gradient, the one band free to change
# height -- takes up the difference.
BAR = 36                      # the HUD's bar across the top
PLAY_H = H - BAR              # the world runs down to the task bar
MT_H = 229                    # disjoint bands: sky / mountains / ground
GND_H = 112
SKY_H = PLAY_H - MT_H - GND_H  # 169 on a 546-row app screen
ST = SKY_H + MT_H             # the sky gradient spans both bands

LIB = "assets/kenney/lib/"

try:
    import parallax_assets as _PA   # frozen bytes (P4/web builds)
except ImportError:
    _PA = None


def img(path):
    if _PA is not None:
        name = path.rsplit("/", 1)[-1][:-4].upper()
        return surfer.image(getattr(_PA, name))
    with open(LIB + path, "rb") as f:
        return surfer.image(f.read())


SKY_TOP = surfer.rgb(64, 108, 196)
SKY_HOR = surfer.rgb(214, 188, 156)     # warm haze at the horizon


def build_sky():
    sky = surfer.image_new(SW, SKY_H)
    # one smooth vertical gradient; the mountain band continues the same
    # axis so the seam between the two layers is invisible
    sky.poly([(0, 0), (SW, 0), (SW, SKY_H), (0, SKY_H)],
             ((0, 0, SKY_TOP), (0, ST, SKY_HOR)))
    for i, name in enumerate(["cloud1", "cloud2", "cloud3", "cloud4",
                              "cloud5", "cloud6"]):
        c = img("2d/Background Elements Remastered/%s.png" % name)
        sky.blit(c, 40 + i * 335, 18 + (i % 3) * 32)
        c.destroy()
    return sky


def build_mountains():
    """Gradient-triangle ranges; returns (strip, volcano list)."""
    mt = surfer.image_new(SW, MT_H)
    mt.poly([(0, 0), (SW, 0), (SW, MT_H), (0, MT_H)],
            ((0, -SKY_H, SKY_TOP), (0, MT_H, SKY_HOR)))

    # back ridge: hazy blue-grey, fading into the horizon color
    for i in range(7):
        bx = i * 300 - 40
        bw = 380 + (i * 67) % 120
        mh = 130 + (i * 53) % 70
        ax = bx + bw // 2 + (i * 37) % 80 - 40
        mt.poly([(bx, MT_H), (ax, MT_H - mh), (bx + bw, MT_H)],
                ((ax, MT_H - mh, surfer.rgb(150, 158, 186)),
                 (ax, MT_H, surfer.rgb(120, 132, 168))))

    # front ridge: brown gradients lit from the peak; some snowcapped,
    # three of them volcanoes (lava masks made in build_lava)
    volcanoes = []
    front = [(40, 460, 225, 0.42, True), (560, 420, 190, 0.55, False),
             (1080, 480, 235, 0.45, True), (1620, 400, 205, 0.50, True)]
    for i, (bx, bw, mh, apx, lava) in enumerate(front):
        ax = bx + int(bw * apx)
        ay = MT_H - mh
        dark = surfer.rgb(78, 54, 38)
        lit = surfer.rgb(172, 124, 74)
        mt.poly([(bx, MT_H), (ax, ay), (bx + bw, MT_H)],
                ((bx, MT_H, dark), (ax, ay, lit)))
        if lava:
            # crater notch instead of a snowcap
            mt.poly([(ax - 16, ay + 10), (ax, ay), (ax + 16, ay + 10),
                     (ax + 8, ay + 16), (ax - 8, ay + 16)],
                    surfer.rgb(52, 34, 26))
            volcanoes.append((bx, bw, mh, ax - bx))
        else:
            cap = mh // 4
            mt.poly([(ax - int(bw * 0.13), ay + cap), (ax, ay),
                     (ax + int(bw * 0.13), ay + cap),
                     (ax + int(bw * 0.05), ay + cap - 8),
                     (ax - int(bw * 0.06), ay + cap - 4)],
                    ((ax, ay, surfer.rgb(244, 246, 250)),
                     (ax, ay + cap, surfer.rgb(198, 206, 224))))
    return mt, volcanoes


def build_lava(bw, mh, axl):
    """One volcano's lava: bezier veins + crater glow in an A8 mask.
    Coverage fades toward the foot (gradient-alpha paint); the color is
    the mask's .tint, cycled per frame by the caller. The mask is
    cropped to the vein column — these sprites ride a scrolling layer,
    so they re-blend every frame and their bbox is the price."""
    x0 = axl - int(bw * 0.07) - 14
    mw = int(bw * 0.15) + 28
    mhh = int(mh * 0.85) + 4
    ax = axl - x0
    m = surfer.image_new(mw, mhh, surfer.A8)
    fade = ((ax, 6, 0xffff, 255), (ax, mh * 0.85, 0xffff, 0))
    m.bezier([(ax - 2, 8), (ax - 14, mh * 0.3), (ax - 2, mh * 0.5),
              (ax - int(bw * 0.07), mh * 0.82)], fade, 5)
    m.bezier([(ax + 2, 10), (ax + 16, mh * 0.33), (ax + 5, mh * 0.5),
              (ax + int(bw * 0.08), mh * 0.74)], fade, 3.5)
    m.bezier([(ax - 3, 12), (ax - 8, mh * 0.28), (ax - 15, mh * 0.44)],
             fade, 2.5)
    m.ellipse(ax, 8, 9, 4, (0xffff, 255))         # the crater pool
    return m, x0


def build_flame(length):
    """Engine flame: an elongated A8 ellipse fading toward the tail.
    One mask per length — the PPA can't scale A8, so the throttle picks
    a baked length; .tint cycles red/orange/yellow for the flicker."""
    h = 18
    m = surfer.image_new(length, h, surfer.A8)
    fade = ((length - 2, h / 2, 0xffff, 255), (0, h / 2, 0xffff, 25))
    m.ellipse(length * 0.52, h / 2, length * 0.47, h * 0.33, fade)
    m.ellipse(length * 0.72, h / 2, length * 0.26, h * 0.19, (0xffff, 255))
    return m


def build_fireball():
    """Explosion: concentric-circle fireball (linear gradients only, so
    the radial look is layered alpha rings) in an ARGB image — color
    art scales in hardware, so the animation is just .scale per frame."""
    e = surfer.image_new(64, 64, True)
    e.circle(32, 32, 30, (surfer.rgb(255, 70, 10), 60))
    e.circle(32, 32, 24, (surfer.rgb(255, 110, 20), 120))
    e.circle(32, 32, 17, (surfer.rgb(255, 170, 40), 190))
    e.circle(32, 32, 10, (surfer.rgb(255, 225, 90), 255))
    e.circle(32, 32, 5, (surfer.rgb(255, 250, 200), 255))
    return e


class Parallax(ui.App):
    # A game: it locks the frame rate and drives AMY. Both are global, so
    # both are handed back in deactivate() and re-taken in activate().
    def build(self):
        # Bring the screen up only when we ARE the program. Imported by a
        # host (tulip mode: `import parallax` at the REPL) the scene is
        # already live, and surfer.init() on a live one is the SOFT-RESET
        # path, which invalidates every node the host still holds. Without
        # this guard `micropython apps/parallax.py` had no scene at all and
        # died on the first node — gamma9001 has had the guard, this never
        # did.

        # game mode: vsync-lock near 30 — heavy frames (two volcanoes + a
        # full laser stream) run ~15-21 ms, so a 60-class lock would wobble
        # between whole and half rate; a steady half-rate plays better than
        # a 45-70 swing. The panel's real refresh is measured (69.7 Hz on
        # the P4 bench board), so this locks 34.8 there; the meter should
        # sit dead flat on it.
        # A game: it locks the frame rate and drives AMY. Both are global, so
        # both have to be handed back when it is not the app on screen —
        # otherwise the REPL would run at half rate with the band still
        # playing. activate re-takes them, so switching back resumes.
        #
        # The audio half of that pair used to be hand-written and was the
        # place this app got it wrong: deactivate deleted the song's
        # sequencer tags and activate rebuilt only the sound effects, so the
        # second visit was lasers over a silent loop. snd.mute()/unmute() is
        # the same pair with the symmetry guaranteed — the Seq remembers
        # every event it wrote and puts it back. The tempo is ours alone:
        # the Group has a sequencer of its own (bpm=), so the song is at 132
        # whatever a drum machine next door is at, and leaves it there.
        self.lock = 30.0              # what the panel actually gave us
        self.bpm = 132
        root = self.ui                # present() calls activate() for us
        # The world sits under the top bar and ends at the task bar. NOT
        # clipped: a clipping ancestor disables every layer's band shift
        # (see PLAY_H above), and the bands already fit the screen.
        scene = surfer.group(0, BAR)
        root.add(scene)

        # Every image this builds is handed to self.ui.own(), which frees
        # it after the scene's sprites are gone: none of it was ever
        # destroyed, and ~10 launches ran the machine out (image_new
        # failed in build_sky).
        own = root.own
        sky = own(build_sky())
        mt, volcanoes = build_mountains()
        own(mt)
        strips = [sky, mt, own(build_ground())]
        ys = [0, SKY_H, SKY_H + MT_H]
        speeds = [1.2, 6.0, 12.0]         # 0.1x / 0.5x / 1x at 30 fps
        layers = []
        for strip, y in zip(strips, ys):
            l = surfer.layer(strip, 0, y, W)
            l.fast_scroll(True)
            scene.add(l)
            layers.append(l)
        offs = [0.0, 0.0, 0.0]

        # lava overlays ride the mountain layer (later siblings => the layer
        # damages them as it shifts; we retint + damage as they glow)
        lavas = []
        for k, (bx, bw, mh, axl) in enumerate(volcanoes):
            mask, ox = build_lava(bw, mh, axl)
            own(mask)
            s = surfer.sprite(mask, -bw, SKY_H + MT_H - mh)
            scene.add(s)
            lavas.append((s, mask, bx + ox, mask.w, k * 2.1))

        # alien saucers ride the world: they move at ground-layer speed, so
        # they hang still in the sky while the player rushes toward them
        ufo_imgs = [own(img("2d/Alien UFO Pack/shipBlue.png")),
                    own(img("2d/Alien UFO Pack/shipGreen.png"))]
        ufos = []
        for i in range(6):
            u = surfer.sprite(ufo_imgs[i % 2], 0, 0)
            u.scale = 0.5
            u.hidden = True
            scene.add(u)
            ufos.append({"s": u, "x": 0.0, "live": False})
        spawn = {"t": 60, "y": 0}

        # engine flame: baked lengths, throttle-indexed, under the ship
        flames = []
        for i in range(6):
            fm = own(build_flame(16 + i * 11))
            fs = surfer.sprite(fm, -100, -100)
            fs.hidden = True
            scene.add(fs)
            flames.append((fs, fm))
        FLAME = ((255, 40, 0), (255, 150, 0), (255, 230, 80))

        ship_img = own(img("2d/Space Shooter Remastered/playerShip1_blue.png"))
        ship = surfer.sprite(ship_img, 180, 0)
        ship.scale = 0.55
        ship.rot = 270          # art points up; face the direction of travel
        scene.add(ship)
        XMIN, XMAX = 8, W * 2 // 3 - ship.w   # nose stays left of the 2/3 line
        YMIN, YMAX = 16, SKY_H + MT_H - ship.h + 24
        pos = [180.0, float(SKY_H + MT_H - ship.h - 40)]
        vel = [0.0, 0.0]
        ACC, VMAX, DRAG = 2.2, 22.0, 0.74     # px/f^2, px/f, per-frame decay (30 fps)
        ship.y_pos = int(pos[1])

        # explosions: one fireball image, a sprite per possible blast; the
        # animation is scale 0.25 -> 1.6 over 12 frames, then hide
        fireball = own(build_fireball())
        booms = []
        for i in range(6):
            b = surfer.sprite(fireball, 0, 0)
            b.hidden = True
            scene.add(b)
            booms.append({"s": b, "t": 0, "cx": 0, "cy": 0})

        # laser pool: 6 circle shots, each an A8 mask with its own cycling
        # phase (purple -> pink -> green). Tiny masks: shots ride the fast
        # bands, and a moving overlay costs its bbox every frame.
        shots = []
        for i in range(6):
            m = own(surfer.image_new(16, 16, surfer.A8))
            m.circle(8, 8, 5, (0xffff, 255))
            m.circle(8, 8, 7, (0xffff, 90), 2)    # soft outer glow ring
            sp = surfer.sprite(m, 0, 0)
            sp.hidden = True
            scene.add(sp)
            shots.append({"s": sp, "m": m, "x": 0, "y": 0, "live": False})
        cool = [0]

        LASER = ((172, 64, 255), (255, 96, 208), (96, 255, 128))

        def laser_color(t):
            i = int(t * 3) % 3
            a, b = LASER[i], LASER[(i + 1) % 3]
            u = t * 3 - int(t * 3)
            return surfer.rgb(int(a[0] + (b[0] - a[0]) * u),
                              int(a[1] + (b[1] - a[1]) * u),
                              int(a[2] + (b[2] - a[2]) * u))

        # read one abstract controller: the built-in keyboard map feeds pad 0
        # (arrows/WASD to move, space to fire), and a USB/i2c gamepad or the
        # touch overlay would feed the same slot — the game never knows which.
        pad = surfer.pad(0)
        try:
            import parallax_auto        # test autopilot: drive(frame, pad)
            surfer.pad_keys(-1)         # it writes the pad itself; no keyboard
            auto = parallax_auto
        except ImportError:
            auto = None

        # ---- sound: AMY, through synth.py ------------------------------
        # A Juno-6 groove sequenced in AMY's C sequencer (jitter-free no
        # matter what the frame loop does), DX7 zaps for the laser, and one
        # raw panned osc per saucer for its warble. This doubles as the
        # audio+graphics stress test: the sequencer, the game, and the
        # compositor all run flat out together.
        #
        # NOTHING here picks an AMY number. synth.Group hands them out and
        # knows which app holds what, so the drum machine can be running in
        # the next app over without the two of them scribbling on each
        # other's synths and sequencer slots (which, with the numbers written
        # in by hand, they did: this song's tags started at 100 and
        # gamma9001's pattern covers 0..127).
        amy = synth.amy                  # constants only; sends go via snd
        snd = synth.Group("parallax", bpm=self.bpm)
        # synth drops every send when there is no AMY, so this is not needed
        # for correctness — it is here because the per-frame callers below
        # are in the game loop and should not build a kwargs dict for a
        # message nobody will hear.
        SND = synth.live()
        bass = snd.Synth(polyphony=2, patch=1)            # Juno bass
        stab = snd.Synth(polyphony=4, patch=7)            # Juno stabs

        # The song's kit is this app's OWN: a DrumSynth holding kit 0
        # (TR-808) on an allocated number, so it rides parallax's bus,
        # mutes with the rest of its audio on deactivate, and its
        # voices really do go back on quit — none of which the old
        # borrow of the machine's channel 10 could promise.
        drum = snd.DrumSynth(kit=0)

        # 32-step loop (2 bars): bar A vamps Am, bar B walks F -> G with a
        # snare fill into the repeat.
        KICK  = "x...x...x...x..." "x...x...x..xx..."
        SNARE = "....x.......x..." "....x.......x.xx"
        HAT   = "x.xxx.xxx.xxx.xx" "x.xxx.xxxxxxx.xx"
        BASS  = "a.a.c.a.e.g.a.g." "f.f.a.f.c.f.g.b."   # letters below
        BASSN = {"a": 45, "c": 48, "e": 52, "g": 55, "f": 53, "b": 59}
        STAB  = "..s.....t.....s." "..u.....u...t.t."
        STABC = {"s": (57, 60, 64),          # Am
                 "t": (55, 59, 62),          # G
                 "u": (57, 60, 65)}          # F (A C F voicing)
        # The whole loop is uploaded ONCE into AMY's C sequencer (48 PPQ:
        # a 16th is 12 ticks, the loop is 192) and plays with zero per-frame
        # Python work — the first version scheduled each beat from the game
        # loop and its string churn doubled the worst frame times (GC).
        TICK = 12
        LOOP = 32 * TICK

        # Build the event list first, THEN ask for exactly that many slots.
        # 114 today; asking for a round 128 would take half the pool off
        # everyone else for the sake of a number nobody reads.
        song = []
        for i in range(32):
            t = i * TICK
            if KICK[i] == "x":
                song.append((t, {"synth": drum.number, "note": 36, "vel": 1.0}))
            if SNARE[i] == "x":
                song.append((t, {"synth": drum.number, "note": 38, "vel": 0.8}))
            if HAT[i] == "x":
                song.append((t, {"synth": drum.number, "note": 42, "vel": 0.4}))
            b = BASS[i]
            if b != ".":
                song.append((t, {"synth": bass.number,
                                 "note": BASSN[b] - 12, "vel": 0.9}))
                song.append((t + TICK - 2, {"synth": bass.number,
                                            "note": BASSN[b] - 12, "vel": 0}))
            c = STAB[i]
            if c != ".":
                for n in STABC[c]:
                    song.append((t, {"synth": stab.number,
                                     "note": n, "vel": 0.5}))
                    song.append((t + 2 * TICK, {"synth": stab.number,
                                                "note": n, "vel": 0}))

        seq = snd.Seq(len(song))
        for i, (t, kw) in enumerate(song):
            seq.set(i, tick=t, period=LOOP, **kw)

        # Raw oscs: 0 is the engine bed, 1..6 the saucer warbles. They are a
        # block, allocated at the top of the pool where AMY's own voice
        # allocator looks last — the old hardcoded 900 was above the desktop
        # build's entire 250-osc pool, so the engine was silent on a mac.
        ENG, WARB = 0, 1
        PEW = 1 + len(ufos)
        oscs = snd.Oscs(2 + len(ufos))

        # A laser is a pitch that FALLS. The first version fired a fixed note
        # on a DX7 patch with a fast decay, which is the definition of a peep:
        # the sweep is the whole sound. eg1 adds OCTAVES to the frequency (the
        # coefs combine in the log domain), so a 2.6-octave envelope decaying
        # over 110ms drops it from ~1.2kHz to 200Hz — and 'note' has to be
        # zeroed or the note sent to retrigger would pitch it as well.
        def pew_setup():
            oscs.send(PEW, wave=amy.SAW_DOWN,
                      freq={"const": 200, "note": 0, "eg1": 2.6},
                      bp0="0,1,150,0,10,0",          # amp: gone in 150ms
                      bp1="0,1,110,0,10,0",          # pitch: the fall
                      filter_type=amy.FILTER_LPF, resonance=2.6,
                      filter_freq={"const": 900, "eg1": 2.0},
                      amp="0.55,0,1,1")

        def pew():
            # note-on retriggers both envelopes; the amp env ends at zero, so
            # it needs no note-off of its own
            oscs.send(PEW, note=60, vel=1.0)

        # A saucer's warble is ONE note that wobbles, not thirty a second:
        # this is called every other frame while the saucer lives, so the
        # note-on has to happen on the first of those calls and never
        # again -- same rule as the engine above. `warbling` is which
        # slots are already sounding; warb_off is the only way out of it,
        # and it is already called for a saucer that dies or leaves.
        warbling = set()

        def warb(i, x01, f):
            import math
            freq = (300 + i * 60) * (1.0 + 0.10 *
                                     math.sin((f + i * 7) * 0.35))
            kw = {"freq": freq, "pan": max(0.0, min(1.0, x01))}
            if i not in warbling:
                warbling.add(i)
                kw["wave"] = amy.SINE
                kw["vel"] = 1.0        # the note-on, once per saucer
                kw["amp"] = 0.36       # ...and its level, as a level
            oscs.send(WARB + i, **kw)

        def warb_off(i):
            warbling.discard(i)
            oscs.off(WARB + i)

        # engine: a lowpassed noise bed whose cutoff (and a little level)
        # rides the ship's throttle — x position maps to boost 0.5..2
        #
        # THE LEVEL IS `amp`, NOT `vel`, because this runs every frame and
        # vel is a NOTE-ON: AMY restarts the amplitude envelope on any
        # velocity above zero ("new note on even if something is already
        # playing on this osc"), so riding the throttle with vel retriggered
        # the bed sixty times a second and its envelope never developed.
        # The note-on is the setup send below and happens once.
        #
        # Swapping which of the two carries the number is exactly level-
        # preserving: amp's const and vel go through the same log-domain
        # map in amp_combine_controls, so vel=1 with amp=x sounds like
        # vel=x with amp=1, which is what this was.
        def engine(boost):
            oscs.send(ENG, filter_freq=int(200 + 1400 * (boost - 0.5)),
                      amp=0.10 + 0.10 * (boost - 0.5))

        oscs.send(ENG, wave=amy.NOISE, freq=800, vel=1.0, amp=0.15,
                  filter_type=amy.FILTER_LPF, resonance=2.0, filter_freq=600)
        pew_setup()      # remembered by Oscs, so unmute puts it back

        # The bar. Static, opaque, and OUTSIDE the scrolling group — which is
        # the whole point: a layer shift has nothing above it to repair here.
        # Added after `scene` so it paints over any sprite that rises into
        # it. (There was a bottom bar too, laid out for a 600px screen; it
        # sat entirely behind the task bar.)
        black = surfer.rgb(0, 0, 0)
        root.add(surfer.rect(0, 0, W, BAR, black))

        # HUD on the bars, not in the world. These used to sit inside `scene`
        # over the sky band, so every sky shift re-damaged them; on a bar they
        # are repainted only when their text changes.
        # "34 fps (35)" = measured (vsync lock target), cpu busy per core
        meter = surfer.label("-- fps", 12, 8, surfer.rgb(255, 255, 160), FONT_SMALL)
        root.add(meter)
        cpu_meter = surfer.label("", 150, 8, surfer.rgb(255, 255, 160), FONT_SMALL)
        root.add(cpu_meter)

        # Score, centred on the top bar in the big face: the right corner
        # belongs to tulip's chrome and the left is the fps meters. A kill is
        # worth the ship's X, so pushing forward — where the saucers arrive
        # with less warning — is what pays.
        score_lbl = surfer.label("0", W // 2 - 20, 2, surfer.rgb(255, 236, 150),
                                 FONT_BIG)
        root.add(score_lbl)

        # TULIP WORLD's shared table: key "high_scores", name -> best run
        # score, the machine-wide schema. Read once here; die() writes.
        world = {"me": ui.world_user(), "scores": {}}
        best_lbl = surfer.label("", 0, 8, surfer.rgb(255, 236, 150),
                                FONT_SMALL)
        root.add(best_lbl)

        def show_best():
            b = sorted(world["scores"].items(), key=lambda kv: -kv[1])[:1]
            if b:
                best_lbl.set_text("best %d %s" % (b[0][1], b[0][0]))
                best_lbl.x_pos = W - best_lbl.w - 12

        def got_world(value, err):
            world["scores"] = value if isinstance(value, dict) else {}
            show_best()

        self.ui.kv_get("high_scores", done=got_world)

        state.update({"frames": 0, "t0": time.ticks_ms(), "n": 0, "score": 0,
                      "dead": 0, "sigh": 0})

        def show_score():
            t = "%d" % state["score"]
            score_lbl.set_text(t)
            score_lbl.x_pos = W // 2 - 9 * len(t)      # measured centring

        def boom_at(cx, cy):
            for bo in booms:
                if bo["t"] == 0:
                    bo["t"] = 12
                    bo["cx"], bo["cy"] = cx, cy
                    return True
            return False

        DEATH_FRAMES = 96                 # ~3s at the locked 30 fps
        SIGH = (52, 51, 48, 45)           # a chromatic slide down, then a drop

        def die(uo):
            """Ship met saucer. Both go up, the music stops, and the sigh
            plays over the wreckage until the restart."""
            state["dead"] = DEATH_FRAMES
            state["sigh"] = 0
            ship.hidden = True
            for fs, _fm in flames:
                fs.hidden = True
            boom_at(int(pos[0]) + ship.w // 2, int(pos[1]) + ship.h // 2)
            boom_at(int(uo["x"]) + uo["s"].w // 2,
                    uo["s"].y_pos + uo["s"].h // 2)
            uo["live"] = False
            uo["s"].hidden = True
            if SND:
                # the song is the Seq: muting deletes its events and REMEMBERS
                # them, so coming back is one call and not a rebuild
                seq.mute()
                # mute(), NOT all_off(): all_off FORGETS every send it has
                # made, and these oscs are standing configurations that later
                # calls only nudge — pew() sends a note, engine() a cutoff.
                # Forgetting the wave and the envelopes left the laser
                # silent for the rest of the session.
                oscs.mute()
                drum.send(note=49, vel=1.0)
                drum.send(note=45, vel=1.0)
            if world["me"] and state["score"]:
                best = max(int(state["score"]),
                           world["scores"].get(world["me"], 0))
                world["scores"][world["me"]] = best
                self.ui.kv_set("high_scores", world["scores"],
                               done=lambda err: None)
                show_best()

        def restart():
            state["dead"] = 0
            state["score"] = 0
            show_score()
            pos[0], pos[1] = 180.0, float(SKY_H + MT_H - ship.h - 40)
            vel[0] = vel[1] = 0.0
            ship.x_pos, ship.y_pos = int(pos[0]), int(pos[1])
            ship.hidden = False
            for uo in ufos:
                uo["live"] = False
                uo["s"].hidden = True
            for sh in shots:
                sh["live"] = False
                sh["s"].hidden = True
            spawn["t"] = 60
            cool[0] = 0
            if SND:
                seq.unmute()
                oscs.unmute()              # re-drives the engine and the laser
                for i in range(len(ufos)):
                    warb_off(i)            # ...but not saucers that are gone
                stab.all_off()

        def _step():
            f = state["frames"] = state["frames"] + 1

            # controller flight model: analog stick gives proportional
            # thrust; a dpad/keyboard reads as full deflection. Momentum
            # while pushed, drag when centered. keys() drains the event
            # queue so nothing leaks to the REPL.
            surfer.keys()
            if auto:
                auto.drive(f, pad)
            if cool[0] > 0:
                cool[0] -= 1

            if state["dead"]:
                # the world rushes on without you: layers keep scrolling (the
                # boost freezes at whatever the ship had), the wreck burns
                # down, and the sigh plays a note every 16 frames
                state["dead"] -= 1
                n = (DEATH_FRAMES - state["dead"]) // 16
                if SND and n < len(SIGH) and n == state["sigh"]:
                    state["sigh"] = n + 1
                    if n:
                        stab.send(note=SIGH[n - 1], vel=0)
                    stab.send(note=SIGH[n], vel=0.75)
                if state["dead"] == 0:
                    restart()
            ax = pad.lx
            if abs(ax) < 0.2:
                ax = 1.0 if pad.right else -1.0 if pad.left else 0.0
            ay = pad.ly
            if abs(ay) < 0.2:
                ay = 1.0 if pad.down else -1.0 if pad.up else 0.0
            firing = pad.a
            if state["dead"]:
                ax = ay = 0.0
                firing = False
                vel[0] = vel[1] = 0.0     # the wreck holds its place in the world
            vel[0] = (vel[0] + ax * ACC) if ax else vel[0] * DRAG
            vel[1] = (vel[1] + ay * ACC) if ay else vel[1] * DRAG
            vel[0] = min(max(vel[0], -VMAX), VMAX)
            vel[1] = min(max(vel[1], -VMAX), VMAX)
            pos[0] += vel[0]
            pos[1] += vel[1]
            for i, lo, hi in ((0, XMIN, XMAX), (1, YMIN, YMAX)):
                if pos[i] < lo:
                    pos[i], vel[i] = lo, 0.0
                elif pos[i] > hi:
                    pos[i], vel[i] = hi, 0.0
            if firing and cool[0] == 0:
                for sh in shots:
                    if not sh["live"]:
                        sh["live"] = True
                        sh["x"] = int(pos[0]) + ship.w
                        sh["y"] = int(pos[1]) + ship.h // 2 - 8
                        sh["s"].hidden = False
                        cool[0] = 8
                        if SND:
                            pew()
                        break

            # forward position sets the pace: 0.5x at the left edge up to
            # 2x at the 2/3 line — pushing ahead feels like accelerating
            boost = 0.5 + 1.5 * (pos[0] - XMIN) / (XMAX - XMIN)
            if SND and f % 2 == 1:
                engine(boost)
            for i, l in enumerate(layers):
                offs[i] = (offs[i] + speeds[i] * boost) % SW
                l.set_offset(offs[i])

            # overlays move only AFTER the layers shift: a fast layer heals
            # the smear at each overlay's position as of set_offset time, so
            # shift-then-move keeps old ghosts inside the healed region
            ship.x_pos = int(pos[0])
            ship.y_pos = int(pos[1])

            # flame: length follows the throttle (boost 0.5..2 -> mask 0..5),
            # one-step flicker, ember tint cycling
            # -1 while dead: the flame belongs to an engine that just exploded,
            # and this block unhides one every frame — so hiding them in die()
            # lasted exactly one frame
            fi = -1 if state["dead"] else int((boost - 0.5) * (len(flames) - 1)
                                              / 1.5 + 0.5)
            if fi > 0 and f % 3 == 0:
                fi -= 1
            ft = (f * 0.13) % 1.0
            ci = int(ft * 3) % 3
            a, b = FLAME[ci], FLAME[(ci + 1) % 3]
            u = ft * 3 - int(ft * 3)
            for i, (fs, fm) in enumerate(flames):
                if i != fi:
                    fs.hidden = True
                    continue
                fs.hidden = False
                fs.x_pos = int(pos[0]) - fm.w + 10
                fs.y_pos = int(pos[1]) + (ship.h - 18) // 2 + 1
                fm.tint = surfer.rgb(int(a[0] + (b[0] - a[0]) * u),
                                     int(a[1] + (b[1] - a[1]) * u),
                                     int(a[2] + (b[2] - a[2]) * u))
                fs.damage()

            # saucers drift with the world (ground speed); spawn from the right
            spawn["t"] -= 1
            if spawn["t"] <= 0:
                for uo in ufos:
                    if not uo["live"]:
                        uo["live"] = True
                        uo["x"] = float(W + 70)
                        spawn["y"] = (spawn["y"] * 73 + 41) % 331
                        uo["s"].y_pos = 30 + spawn["y"]
                        uo["s"].hidden = False
                        break
                spawn["t"] = 45 + (f * 17) % 50
            for i, uo in enumerate(ufos):
                if not uo["live"]:
                    continue
                uo["x"] -= speeds[2] * boost
                if uo["x"] < -70:
                    uo["live"] = False
                    uo["s"].hidden = True
                    if SND:
                        warb_off(i)
                    continue
                uo["s"].x_pos = int(uo["x"])
                if SND and f % 2 == 0:
                    warb(i, uo["x"] / W, f)

            # ship vs saucer: the one collision that ends the run. Checked
            # after the saucers move, so a UFO cannot pass through the ship
            # inside a single frame's step.
            if not state["dead"]:
                for uo in ufos:
                    if uo["live"] and ship.hits(uo["s"]):
                        die(uo)
                        break

            # shot vs saucer: footprint collision -> fireball, both vanish
            for sh in shots:
                if not sh["live"]:
                    continue
                for uo in ufos:
                    if uo["live"] and sh["s"].hits(uo["s"]):
                        uo["live"] = False
                        uo["s"].hidden = True
                        sh["live"] = False
                        sh["s"].hidden = True
                        state["score"] += int(pos[0])
                        show_score()
                        if SND:
                            warb_off(ufos.index(uo))
                            drum.send(note=49, vel=1.0)
                            drum.send(note=45, vel=0.9)
                        for bo in booms:
                            if bo["t"] == 0:
                                bo["t"] = 12
                                bo["cx"] = int(uo["x"]) + uo["s"].w // 2
                                bo["cy"] = uo["s"].y_pos + uo["s"].h // 2
                                break
                        break

            for bo in booms:
                if bo["t"] == 0:
                    continue
                bo["t"] -= 1
                bs = bo["s"]
                if bo["t"] == 0:
                    bs.hidden = True
                    continue
                bs.scale = 0.25 + (12 - bo["t"]) * 0.11
                bs.hidden = False
                bs.x_pos = bo["cx"] - bs.w // 2
                bs.y_pos = bo["cy"] - bs.h // 2

            for k, sh in enumerate(shots):
                if not sh["live"]:
                    continue
                sh["x"] += 32
                if sh["x"] > W:
                    sh["live"] = False
                    sh["s"].hidden = True
                    continue
                sh["m"].tint = laser_color((f * 0.04 + k / 3.0) % 1.0)
                sh["s"].x_pos = sh["x"]   # the move damages; tint rides along
                sh["s"].y_pos = sh["y"]

            for s, mask, bx, bw, phase in lavas:
                sx = (bx - offs[1]) % SW
                if sx >= SW - bw:
                    sx -= SW            # wrapping in from the left edge
                if sx <= -bw or sx >= W:
                    s.hidden = True     # off-screen: no blend, no damage
                    continue
                s.hidden = False
                s.x_pos = int(sx)
                glow = 0.5 + 0.5 * math.sin(f * 0.22 + phase)
                mask.tint = surfer.rgb(255, int(60 + 165 * glow), int(34 * glow))
                s.damage()

            state["n"] += 1
            now = time.ticks_ms()
            dt = time.ticks_diff(now, state["t0"])
            if dt >= 1000:
                fps = state["n"] * 1000.0 / dt
                print("parallax: %.1f fps (%.2f ms/frame)" % (fps, dt / state["n"]))
                meter.set_text("%d fps (%d)" % (int(fps + 0.5), int(self.lock + 0.5)))
                cpu = surfer.cpu()
                if cpu:
                    cpu_meter.set_text("cpu " + " / ".join(
                        "%d%%" % int(c + 0.5) for c in cpu))
                state["t0"] = now
                state["n"] = 0
            return True

        try:
            import os
            shot = os.getenv("SURF_SHOT")
        except (ImportError, AttributeError):
            shot = None

        self.step = _step
        self.shot = shot
        self.snd = snd

    def frame(self):
        if self.step() is False:
            return False
        if self.shot and state["frames"] == 75:
            surfer.screenshot(self.shot)    # a settled scene, mid-flight
            return False
        return True

    def activate(self):
        self.lock = ui.frame_rate(30)
        print("parallax: locked to %.1f fps" % self.lock)
        self.snd.unmute()

    def deactivate(self):
        ui.release_frame_rate()       # give the host its pacing back --
        # frame_rate(0) is UNCAPPED, which is the opposite of handing it back
        self.snd.mute()

    def closing(self):
        self.deactivate()
        self.snd.release()            # gone for good: the numbers go back


def build_ground():
    g = surfer.image_new(SW, GND_H)
    top = img("2d/New Platformer Pack/Sprites/Tiles/terrain_grass_block_top.png")
    fill = img("2d/New Platformer Pack/Sprites/Tiles/terrain_grass_block.png")
    for x in range(0, SW, 64):
        g.blit(top, x, 0)
        g.blit(fill, x, 64)
    top.destroy()
    fill.destroy()
    decor = ["grass", "bush", "mushroom_red", "fence", "rock", "grass",
             "mushroom_brown", "sign", "grass_purple", "fence_broken"]
    for i, name in enumerate(decor):
        d = img("2d/New Platformer Pack/Sprites/Tiles/%s.png" % name)
        g.blit(d, 40 + i * 200, -d.h + 66)
        d.destroy()
    return g


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Parallax(game=True).present()
if __name__ == "__main__":
    ui.run_standalone()
