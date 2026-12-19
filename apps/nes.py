"""nes -- a Nintendo Entertainment System in a window.

The emulator is nofrendo, vendored under drivers/nofrendo and driven through
`c_nes` (drivers/nes.c). This file is the whole of the Tulip side, and it is
short on purpose: the app model already answers most of what an emulator
window needs.

**The console runs at ITS rate, not the display's.** c_nes advances as many
NES frames as are owed against AMY's clock (or the wall, with sound off), so
a 30 Hz host does not halve the game and a 120 Hz one does not double it --
which it did, and which is what "SMB is running fast" turned out to be. Only
the last frame of a catch-up draws.

**The picture is an Image, not a pile of nodes.** c_nes writes 256x224 of
RGB565 straight into the pixels of one surfer Image and the app damages the one
sprite that shows it. That is the whole draw call -- no per-pixel Python, and
the compositor sees a single rectangle change.

**It is drawn at 1x and SCALED by the sprite**, not baked at 2x by the
emulator. On the P4 that scale is the PPA's hardware SRM block, so it costs
the compositor rather than the CPU, and the CPU is the side with an emulator
already on it. Zoom is therefore one attribute and can change per frame; `+`
and `-` do.

**Backgrounding pauses it for free.** A suspended app's `frame()` is never
called, so switching to the REPL stops the emulator mid-instruction and coming
back resumes it -- which is what a game should do, and is the opposite of what
gamma9001 and tb303 want (CLAUDE.md, "A music app does NOT stop when you
switch away from it").
"""

import math
import os
import time

import audiofile
import surfer
import synth
import ui

import c_nes

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BG = surfer.rgb(12, 12, 16)
INK = surfer.rgb(224, 228, 236)
DIM = surfer.rgb(120, 128, 144)
WARN = surfer.rgb(240, 180, 90)

# Integer zooms only. A NES pixel is already a lie (the hardware's are not
# square); a fractional scale on top of that shimmers as the picture moves,
# which on a scrolling platformer is the one artefact you cannot stop seeing.
#
# AND THE DEFAULT IS 1:1, because on the panel a scaled sprite is neither
# sharp nor free. Measured on the P4X with PAL SMB, the same frame split
# three ways (surfer.tick vs the app's own work):
#
#   zoom 1   tick 8.87 ms   app 7.64   ->  60.6 host fps, console 49.7
#   zoom 2   tick 14.3 ms   app 8.8    ->  42.8 host fps, console 48.1
#
# The picture is composed by the PPA's SRM block, which RESAMPLES rather
# than replicating -- so 2x is visibly soft on pixel art, exactly the
# artefact the note above is about, arriving by the other door. It also
# costs ~5.5 ms of compose, which is a third of the panel's 16.56 ms
# period: enough to put the host frame at 23 ms and drop the machine from
# 60 fps to 42. That in turn starves the audio ring (AMY took 42.4k of
# the 44.1k samples/s it renders, and the console paced off that ran
# 48.1 instead of 50), so ONE soft blit was costing sharpness, frame rate
# and emulation speed at once.
#
# 2x is still on `+` for anyone who wants the bigger picture and knows
# what it costs. A CRISP 2x is possible -- nearest-neighbour in the
# palette-conversion loop, writing a 512x480 image that then blits 1:1 --
# and is a bigger change than "make it 1:1 for now".
ZOOMS = (1, 2)
ZOOM_DEFAULT = 1

# ---- the AMY simulation's mix ----
#
# Channel levels matched to what the DIRECT path actually mixes, so flipping
# the switch compares timbre and not loudness: nofrendo renders a pulse at
# +/-(vol<<8) of int16 (0.117 full-scale at vol 15), the triangle at +/-8192
# (0.25), noise like a pulse. An AMY osc at vel v is v of full scale, so
# these are those numbers.
PULSE_LVL = 0.117
TRI_LVL = 0.25
NOISE_LVL = 0.15          # a touch over 0.117: the tracking LPF sheds energy

# The noise channel's low-pass tracks the LFSR clock -- hiss clocked slowly
# is dark, clocked fast is white -- and 16 kHz is "open".
NOISE_LPF_MAX = 16000.0

# ---- the simulation's mixer: four channels, three knobs each ----
#
# One row per APU channel, and every AMY osc gets a low-pass so that
# `cutoff` and `res` have something to move. The DEFAULTS ARE
# TRANSPARENT -- level 1.0, cutoff wide open, resonance at AMY's own
# neutral -- so a machine nobody has touched sounds exactly as it did
# before the panel existed.
MIX_CH = ("pulse1", "pulse2", "tri", "noise")
MIX_COLS = ("level", "cutoff", "res", "pitch", "env", "decay")

# The noise row has no PITCH -- it plays an LFSR clock rather than a note,
# and its cutoff knob already rides that clock. Its column is left EMPTY
# rather than closed up, so every row's knobs still line up under their
# headings; a hole under "pitch" reads as "not applicable" and a shuffled
# row reads as a bug.
MIX_NO_PITCH = 3

# 44 is 6.6 mm on the 169 dpi panel -- the task bar's own hit-box size,
# and the floor this repo is willing to go to.
# Capped under 52, where surfer switches to its 64 px art: the slot
# grows with the screen, the 40 px knob the design chose stays.
KNOB_D = min(F(44), 51)
MIX_X, MIX_Y = F(16), F(56)  # under the top bar, left of the game
MIX_NAME_W = F(44)        # the channel name, left of its row
MIX_COL_W = F(48)         # knob column pitch
MIX_ROW_H = F(54)
MIX_W = MIX_NAME_W + len(MIX_COLS) * MIX_COL_W
# a `defaults` button under the noise row, full width so it is unmissable,
# in a 44px hit band with its skin drawn inset -- the task bar's rule
MIX_BTN_TOP = F(22) + 4 * MIX_ROW_H
MIX_BTN_H = F(44)
MIX_H = MIX_BTN_TOP + MIX_BTN_H

# Knob 0..1 -> filter. Cutoff is logarithmic because pitch is: a linear
# sweep spends nine tenths of its travel above 2 kHz, where nothing much
# happens. 20 kHz is past anything the sample rate can carry, which is
# what makes a knob at the top mean "no filter at all".
CUT_MIN, CUT_MAX = 60.0, 20000.0
# tb303 MEASURED this: AMY's LPF24 at Q 8 self-oscillates and the patch
# peaks at full-scale saturation, so 5.0 is as far as the knob goes. Past
# that you are not hearing more resonance, you are hearing clipping.
RES_MIN, RES_MAX = 0.7, 5.0

# A resonant lowpass adds a LOT of linear gain around its corner, so the
# level comes DOWN as resonance goes up -- tb303's rule, and it is the
# difference between an acid line and a fuzz box. Without it, turning res
# up mostly just gets louder and eats the headroom the squelch needs.
RES_GAIN_K = 1.3

# ---- the filter envelope: what actually makes it squelch ----
#
# A static cutoff is a tone control however resonant it is. The 303's
# sound IS the sweep, so env mod adds octaves to the cutoff through eg1
# and decay is how long they take to fall away.
#
# AMY CLAMPS A FILTER'S FLOOR AND NOT ITS CEILING, and filter_freq
# combines in the LOG domain -- so env mod ADDS octaves on top of the
# cutoff knob. tb303 measured where that ends: cutoff and env mod both up
# reached ~6 MHz, the LPF24 coefficients went unstable and the output
# saturated at full scale. So the octaves are shared out from whatever is
# left under the ceiling, which is also what the hardware does -- with
# the filter already open there is nothing for the envelope to open.
FILTER_CEIL_HZ = 11000.0
ENVMOD_OCT = 6.5
DECAY_MIN_MS, DECAY_SPAN_MS = 60, 1800
LN2 = 0.6931471805599453

# A NEW PITCH IS A NEW NOTE, and the filter envelope has to be retriggered
# or the squelch happens once and never again: NES music very often holds
# a channel's volume flat and moves only its frequency, so waiting for a
# silence->sound edge would leave env mod doing nothing at all on exactly
# the melodic lines you want it on. A SEMITONE is the threshold, so that
# vibrato and the sweep unit's fine steps do not machine-gun it.
REATTACK_RATIO = 1.0595

# Pitch is a MULTIPLIER on whatever the APU asked for, so the game still
# plays its own tune and the knob transposes it. Centre-detented at 0.5
# for unity and an octave either way -- exponential, because pitch is.
PITCH_OCT = 1.0

# ---- the touch pad ----
#
# A NES you cannot press START on is a title screen, and two targets have
# no key to press it with: the web build on a phone (iOS only raises its
# keyboard for an editable element, and the machine is a canvas -- there
# is nothing to focus, so no keyboard ever opens) and a P4 with nothing
# plugged in. So the margins the centred picture leaves free are a
# controller: a d-pad on the left, B/A and select/start on the right,
# read from surfer.touches() -- the multitouch poll, voices' keyboard's
# API -- because run-and-jump is two fingers down at once and widgets
# follow one.
#
# The ZONES are this data; the art is drawn inset within them, the task
# bar's rule -- what you can hit is bigger than what you see. The d-pad
# is one 3x3 grid and the corners fall out as diagonals for free.
#
# 56 rather than the 72 it was: the mixer above it wants the room, and a
# cell is still 8.4 mm on the 169 dpi panel -- comfortably past Google's
# 9.0 mm guidance once the whole 3x3 is counted, and past Apple's 6.9 mm
# per cell. Shrinking it further would start costing thumbs.
PAD_CELL = F(56)
PAD_GRID = (F(16), F(346), 3 * PAD_CELL, 3 * PAD_CELL)   # x, y, w, h
TOUCH_BTNS = (                          # x, y, w, h, pad bit, legend
    (F(782), F(350), F(106), F(106), c_nes.B, "B"),
    (F(902), F(350), F(106), F(106), c_nes.A, "A"),
    (F(782), F(476), F(106), F(48), c_nes.SELECT, "select"),
    (F(902), F(476), F(106), F(48), c_nes.START, "start"),
)
BTN_BG = surfer.rgb(38, 42, 52)


def roms():
    """Every .nes the machine can see, sorted: bare names from the user
    directory (fs.setup chdirs there at boot, so they open as-is), full
    paths from every other root — a mounted SD card, which is where a
    ROM library belongs on a machine whose internal flash is small.
    Both forms open with the same open(), and a saved cart in appdata
    matches either."""
    import fs
    all_roots = fs.roots()
    found = []
    for i, r in enumerate(all_roots):
        try:
            names = os.listdir(r.rstrip("/") or "/")
        except OSError:
            continue
        for f in names:
            if f.lower().endswith(".nes"):
                found.append(f if i == 0 else r + f)
    found.sort()
    return found


class Nes(ui.App):
    def __init__(self, rom=None):
        # BEFORE super().__init__, not after: UIScreen builds the screen from
        # inside the constructor, so build() has already run by the time the
        # super call returns and anything it reads has to exist first.
        self.rom_path = rom
        # game=True asks for the frame-rate lock, which is what makes this a
        # steady 60 rather than as-fast-as-it-goes.
        super().__init__(game=True)

    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))

        self.zoom = ZOOM_DEFAULT
        self.img = None
        self.spr = None
        self.snd = None
        self.mix_group = None     # _place() asks it whether it has room
        self.pad_bits = 0

        # fps is measured rather than asserted: this app exists to answer
        # "does surfer hold 60 with a real frame's work behind it", and a
        # number nobody printed is a number nobody checked.
        #
        # TWO RATES, AND CONFLATING THEM MISREADS AS A BUG. The status line
        # used to print the HOST frame rate next to the cart's nominal one
        # -- "41.5 fps (PAL 50.0)" -- which reads as a console running 17%
        # slow when it is nothing of the kind: 41.5 was how often the
        # PICTURE was reaching the panel, and the console underneath was at
        # 48. They are genuinely different questions (is the emulation at
        # the right speed / is the machine keeping up with the display) and
        # they are answered by different counters, so both are shown and
        # each is named. c_nes.frames() is the console's own; self.frames
        # counts calls to this method.
        self.frames = 0
        self.cframes = 0
        self.last_ms = time.ticks_ms()
        self.fps = 0.0
        self.cfps = 0.0

        self.title = surfer.label("nes", F(12), F(8), INK, ui.FONT_MID)
        self.ui.add(self.title)
        self.status = surfer.label("", F(12), H - F(26), DIM, ui.FONT_SMALL)
        self.ui.add(self.status)

        # No .nes anywhere is the commonest first-run state there is, so
        # the app ships a cart of its own: Chase, Shiru's public-domain
        # homebrew, frozen as nes_fallback (assets/chase/README.md is the
        # provenance -- it is the ONLY ROM this repo may carry). A ROM
        # dropped into the user directory wins over it by default, and the
        # picker's last choice wins over BOTH -- a cart you chose is a cart
        # you meant, next boot included.
        self.builtin = False
        if self.rom_path is None:
            found = roms()
            saved = self.ui.load_data({}).get("cart")
            if saved and saved in found:
                self.rom_path = saved
            elif found and saved != self._fallback_name():
                self.rom_path = found[0]

        if self.rom_path is None:
            if self._fallback_name() is None:
                self._fail("no .nes found -- put a ROM in %s" % os.getcwd())
                return
            self.builtin = True
            self.rom_path = self._fallback_name()

        if not self._start_cart():
            return

        # SOUND, two ways, and a switch on the side of the window.
        #
        # DIRECT AUDIO: the APU is ONE AMY OSCILLATOR. c_nes renders the APU
        # into a ring and hands AMY a block at a time through
        # amy_set_external_input_buffer(); an osc with wave=AUDIO_EXT0 plays
        # whatever is in that buffer. Sample-accurate -- it IS the emulated
        # DAC -- so it is the default.
        #
        # AMY SIMULATION: the emulator stays the SEQUENCER and AMY replaces
        # the DAC. c_nes.apu_state() reports the four tone channels resolved
        # -- envelopes, sweeps, length counters all applied by the real APU
        # emulation, which keeps running either way -- and this file voices
        # them on four AMY oscillators: two PULSEs that follow the game's
        # duty settings, a TRIANGLE, and a NOISE whose low-pass tracks the
        # LFSR clock. The DMC (sample channel) has no tone to voice and is
        # simply absent from this mode.
        #
        # The osc NUMBERS come from synth.py and not from this file. AMY's
        # numbers are machine-wide and several apps are alive at once, which
        # is the whole reason that allocator exists (CLAUDE.md, "who owns
        # which AMY number").
        self.snd = synth.Group("nes")
        self.oscs = self.snd.Oscs(5)   # 0 = EXT direct; 1..4 = the channels
        self.oscs.send(0, wave=synth.amy.AUDIO_EXT0, vel=1.0)
        self._apu_last = None
        self.audio_mode = "direct"
        self._audio_leds = {}
        self.audio_rows = {}
        self._mix_defaults()      # before the panel: the knobs read it
        self._audio_panel()
        self._mix_panel()
        self._touchpad()
        # BOTH modes go through _set_audio, including the default one --
        # it is what tells c_nes the oscillator number, and a default
        # that skipped it was silent on web while every other route
        # worked. One function, no path that only some builds take.
        self._lent_input = False    # see frame()
        saved = self.ui.load_data({}).get("audio")
        self._set_audio("amy" if saved == "amy" else "direct", save=False)

        # `carts` at the top right opens the picker. Drawn inset in a hit
        # group taller than itself, the task bar's rule. The tap only asks
        # (pick_choice); frame() does the showing.
        bw, bh = F(120), F(36)
        bx, by = W - bw - F(16), F(2)
        g = surfer.group(bx, by)
        g.set_clip(bw, F(44))
        g.add(surfer.rect(0, F(4), bw, bh, BTN_BG))
        l = surfer.label("carts", 0, F(4) + (bh - F(19)) // 2, INK,
                         ui.FONT_SMALL)
        g.add(l)
        l.x_pos = (bw - l.w) // 2

        def carts_tap(phase, _x, _y):
            if phase == surfer.TOUCH_DOWN and not self.pick_up:
                self.pick_choice = ("open",)
        g.on_touch = carts_tap
        self.ui.add(g)
        self.carts_btn = (bx, by, bw, F(44))
        # One image, made once, written every frame. RGB565 because that is
        # what the framebuffer is and what c_nes writes; anything else would
        # mean a conversion nobody asked for.
        #
        # FAST, because this is the image that case exists for: c_nes fills
        # all 57k pixels of it every frame. Measured on the P4X, the palette
        # blit costs 2.44 ms writing into ordinary (PSRAM) image memory and
        # 1.45 into internal SRAM -- and the 6502 gains another 0.5 ms with
        # it, because 114 KB a frame through the cache was evicting the
        # emulator's own working set. It is a hint that falls back silently,
        # so a build with no fast memory left simply runs as it did.
        self.img = surfer.image_new(c_nes.W, c_nes.H, 0, True)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.ui.add(self.spr)
        self._place()

        self.title.set_text("nes  -  %s" % self.rom_path)
        self.ui.retitle(self.rom_path)

        # LAST, after the picture's sprite: nodes draw in the order they
        # were added, so a dialog built any earlier sits UNDER the game --
        # found as a picker whose rows the sprite painted over, and whose
        # taps landed on a picture with no handler.
        self._picker_build()

    def _fallback_name(self):
        """The built-in cart's name, or None on a build without one."""
        try:
            import nes_fallback
            return nes_fallback.NAME
        except ImportError:
            return None

    # ---- the cart picker -------------------------------------------------

    def _picker_build(self):
        """Built ONCE and hidden, midicontrol's rule -- rebuilding a fixed
        dialog per open is node-pool churn. Only the ROWS are refilled per
        open (settings' font list does the same), because the filesystem
        can change under a running app: the web build takes carts by
        drag-and-drop.

        The scrim is a clipped GROUP, the editor's Files idiom: it draws
        nothing, so the game stays visible behind the dialog, and it
        swallows every tap that misses the panel -- which is also how the
        dialog closes."""
        self.pick_up = False        # `hidden` is write-only; remember it
        self.pick_choice = None     # a tap ASKS; frame() acts
        self.pick_rows = []         # (name, builtin, x, y, w, h) as drawn
        self._pick_row_nodes = []

        scrim = surfer.group(0, 0)
        scrim.set_clip(W, H)
        scrim.on_touch = self._pick_scrim_touch
        scrim.hidden = True
        self.ui.add(scrim)
        self.pick_scrim = scrim

        # Wide and tall enough to COVER the picture at 2x (512x448 from
        # y=36), or the game shows above and below the dialog and reads as
        # something still playing behind a menu. The scrim draws nothing by
        # design -- it is a hit-catcher, not a sheet of colour -- so the
        # covering is the panel's job.
        pw, ph = F(560), F(474)
        px, py = (W - pw) // 2, F(30)
        panel = surfer.group(px, py)
        panel.add(surfer.rect(0, 0, pw, ph, surfer.rgb(60, 64, 78)))
        panel.add(surfer.rect(F(2), F(2), pw - F(4), ph - F(4),
                              surfer.rgb(24, 26, 34)))
        panel.add(surfer.label("pick a cart", F(20), F(14), INK, ui.FONT_MID))
        panel.add(surfer.label("tap to load -- anywhere else closes",
                               F(20), F(40), DIM, ui.FONT_SMALL))
        sv = surfer.scrollview(F(12), F(68), pw - F(24), ph - F(80))
        panel.add(sv)
        panel.hidden = True
        self.ui.add(panel)
        self.pick_panel = panel
        self.pick_sv = sv
        self.pick_geom = (px, py, pw, ph)

    def _pick_scrim_touch(self, phase, x, y):
        """A tap outside the panel closes; the panel's own rectangle falls
        through to the rows. Deferred to frame(), the launcher's rule --
        this runs inside surfer's dispatch."""
        if phase != surfer.TOUCH_DOWN or not self.pick_up:
            return
        px, py, pw, ph = self.pick_geom
        if not (px <= x < px + pw and py <= y < py + ph):
            self.pick_choice = ("close",)

    def _picker_fill(self):
        """The rows: every .nes in the user directory, then the built-in.
        The cart on screen gets the filled row, the launcher's mark."""
        for n in self._pick_row_nodes:
            n.detach()
        del self._pick_row_nodes[:]
        del self.pick_rows[:]

        entries = [(f, False) for f in roms()]
        if self._fallback_name():
            entries.append((self._fallback_name(), True))

        px, py, pw, _ph = self.pick_geom
        ROW_H, ROW_W = F(44), pw - F(24)
        for i, (name, builtin) in enumerate(entries):
            g = surfer.group(0, i * ROW_H)
            g.set_clip(ROW_W, ROW_H)
            current = (name == self.rom_path and builtin == self.builtin)
            bg = (surfer.rgb(58, 76, 104) if current else
                  surfer.rgb(40, 42, 52) if i % 2 else surfer.rgb(32, 34, 44))
            g.add(surfer.rect(0, F(1), ROW_W, ROW_H - F(2), bg))
            label = name + ("   (built-in)" if builtin else "")
            g.add(surfer.label(label, F(16), (ROW_H - F(19)) // 2, INK,
                               ui.FONT_SMALL))

            def tap(phase, x, y, choice=(name, builtin), down=[0, 0]):
                # A tap is a press and release without much travel; the
                # bound must stay under the scrollview's 8px steal, or a
                # scroll-past becomes a load (the launcher's Safari bug).
                if phase == surfer.TOUCH_DOWN:
                    down[0], down[1] = x, y
                elif phase == surfer.TOUCH_UP:
                    dx, dy = x - down[0], y - down[1]
                    if dx * dx + dy * dy < 36:
                        self.pick_choice = ("load",) + choice
            g.on_touch = tap
            self.pick_sv.add(g)
            self._pick_row_nodes.append(g)
            # where the row landed, for a test's finger -- taskbar.layout()'s
            # answer; true while the list is unscrolled, which a fresh open is
            self.pick_rows.append((name, builtin,
                                   px + 12, py + 68 + i * ROW_H,
                                   ROW_W, ROW_H))

    def _picker_show(self, up):
        self._picker_fill() if up else None
        self.pick_scrim.hidden = not up
        self.pick_panel.hidden = not up
        self.pick_up = up

    def _load_cart(self, name, builtin):
        """Switch carts in place. The choice is REMEMBERED (appdata "cart"),
        because a cart you chose is the cart the machine should come back
        up in."""
        old = (self.rom_path, self.builtin)
        self.rom_path, self.builtin = name, builtin
        if not self._start_cart():
            # the failed start already stopped the old cart, so put it
            # back ON, not just back in the name
            self.rom_path, self.builtin = old
            self._start_cart()
            return
        self._apu_last = None
        self.title.set_text("nes  -  %s" % self.rom_path)
        self.ui.retitle(self.rom_path)
        d = self.ui.load_data({})
        d["cart"] = name
        self.ui.save_data(d)

    def _tv_choice(self):
        """Which console this cart was made for -- a fact about the CART that
        the file mostly fails to record, so it is answered in layers:

          1. what the player said last time (`p` toggles, and it sticks,
             per ROM, through appdata)
          2. the filename -- "(e)", "europe", "pal" are how dumps have named
             the region for thirty years
          3. the header, via c_nes's TV_AUTO -- NES 2.0 has a real timing
             field; iNES 1.0's is optional and usually zeroed whatever the
             truth, which is exactly the SMB (Europe) that prompted all this

        A PAL cart run at NTSC pacing is 20% fast in everything you can
        perceive -- game clock, physics, music tempo -- so the answer
        matters, and so does being able to correct it with one key."""
        saved = self.ui.load_data({}).get("tv", {}).get(self.rom_path)
        if saved == "pal":
            return c_nes.TV_PAL
        if saved == "ntsc":
            return c_nes.TV_NTSC
        n = self.rom_path.lower()
        if "(e)" in n or "europe" in n or "pal" in n:
            return c_nes.TV_PAL
        return c_nes.TV_AUTO

    def _start_cart(self, tv=None):
        """Start (or restart) the cart. Reading the file again on a TV toggle
        beats keeping a second copy of the ROM alive for the life of the app
        -- c_nes already holds its own. The built-in fallback has no file:
        its bytes are the frozen module's."""
        if self.builtin:
            import nes_fallback
            data = nes_fallback.ROM
        else:
            try:
                with open(self.rom_path, "rb") as f:
                    data = f.read()
            except OSError as e:
                self._fail("cannot read %s: %s" % (self.rom_path, e))
                return False
        try:
            c_nes.start(data, True, self._tv_choice() if tv is None else tv)
        except (ValueError, MemoryError) as e:
            self._fail("%s: %s" % (self.rom_path, e))
            return False
        # the console's frame counter restarts with the cart, so the baseline
        # the status line differences against has to as well -- otherwise the
        # first sample after a cart change or a `p` toggle is negative.
        self.cframes = 0
        return True

    def _tv_toggle(self):
        """`p`: this cart was made for the other console. Restarts the cart
        (the APU's clock is chosen at start) and REMEMBERS, because a region
        is a property of the ROM and not of the session."""
        tv = c_nes.TV_NTSC if c_nes.is_pal() else c_nes.TV_PAL
        if not self._start_cart(tv):
            return
        d = self.ui.load_data({})
        d.setdefault("tv", {})[self.rom_path] = \
            "pal" if tv == c_nes.TV_PAL else "ntsc"
        self.ui.save_data(d)

    def _touchpad(self):
        """Draw the controller. The hit zones are the module-level data;
        this only puts pictures inside them, slightly inset."""
        gx, gy, gw, gh = PAD_GRID
        c = PAD_CELL
        # the d-pad's plus: two bars, meeting on the centre cell
        self.ui.add(surfer.rect(gx + c, gy + F(8), c, gh - F(16), BTN_BG))
        self.ui.add(surfer.rect(gx + F(8), gy + c, gw - F(16), c, BTN_BG))
        for x, y, w, h, _bit, name in TOUCH_BTNS:
            self.ui.add(surfer.rect(x + F(4), y + F(4), w - F(8), h - F(8),
                                    BTN_BG))
            l = surfer.label(name, x, y, DIM, ui.FONT_SMALL)
            self.ui.add(l)
            # centred by MEASURING (n.w exists once built) -- the house rule,
            # because an estimate drifts the day the font changes
            l.x_pos = x + (w - l.w) // 2
            l.y_pos = y + (h - F(19)) // 2

    def _touch_bits(self, pts):
        """Contacts -> controller bits, polled per frame. A NES pad is a
        LEVEL, so this just ORs whatever is under every finger right now:
        run-and-jump is a thumb on the d-pad and one on A, which is why
        this reads the multitouch poll and not a widget. Takes the points
        as an argument, voices' keyboard's shape, and for its reason: a
        test hands it synthetic contacts (surfer._touch feeds DISPATCH,
        not the HAL's contact table that surfer.touches() reports)."""
        bits = 0
        gx, gy, gw, gh = PAD_GRID
        for _cid, x, y in pts:
            if gx <= x < gx + gw and gy <= y < gy + gh:
                col = (x - gx) // PAD_CELL
                row = (y - gy) // PAD_CELL
                if col == 0:
                    bits |= c_nes.LEFT
                elif col == 2:
                    bits |= c_nes.RIGHT
                if row == 0:
                    bits |= c_nes.UP
                elif row == 2:
                    bits |= c_nes.DOWN
            else:
                for bx, by, bw, bh, bit, _n in TOUCH_BTNS:
                    if bx <= x < bx + bw and by <= y < by + bh:
                        bits |= bit
        return bits

    def _audio_panel(self):
        """The switch, as a HORIZONTAL RADIO on the top bar, sharing the
        title's and `carts`' baseline. It used to be two stacked rows down
        the left-hand margin, which is exactly where the mixer now lives --
        and a mode switch belongs with the other chrome anyway, since it is
        a thing you set once rather than a thing you play.

        Anchored to the RIGHT, just inside `carts`, so the title can be as
        long as the cart's filename without the two ever meeting.

        Each cell is a GROUP with the handler on the group -- a handler on
        a background rect leaves the label dead and only the gap tappable,
        the settings-font-list bug -- and the full 44px of the bar, which
        is 6.6 mm on the panel: what you can hit is bigger than the led you
        look at."""
        cell, rh = F(112), F(44)
        x = W - F(136) - F(16) - 2 * cell    # just left of the carts button
        y = F(2)
        self.ui.add(surfer.rect(x, y + F(4), 2 * cell, rh - F(8), BTN_BG))
        for i, (mode, name) in enumerate((("direct", "direct"),
                                          ("amy", "AMY sim"))):
            g = surfer.group(x + i * cell, y)
            g.set_clip(cell, rh)
            led = surfer.led(F(12), rh // 2 - 8, surfer.rgb(120, 220, 120))
            g.add(led)
            g.add(surfer.label(name, F(36), rh // 2 - F(9), INK,
                               ui.FONT_SMALL))

            def pick(phase, _x, _y, m=mode):
                # Selecting only ever touches osc parameters, led brightness
                # and one group's `hidden` -- no node is made or destroyed,
                # so acting inside the touch dispatch is safe here.
                if phase == surfer.TOUCH_DOWN and m != self.audio_mode:
                    self._set_audio(m)
            g.on_touch = pick
            self.ui.add(g)
            self._audio_leds[mode] = led
            # surfer nodes cannot be walked from Python, so the panel says
            # where its rows landed -- taskbar.layout()'s answer to the same
            # problem, and what lets make test-nes tap them for real.
            self.audio_rows[mode] = (x + i * cell, y, cell, rh)
        self._audio_leds["direct"].value = 1.0
        self._audio_leds["amy"].value = 0.12

    # ---- the simulation's mixer -----------------------------------------

    def _cut_hz(self, ch):
        """Knob 0..1 -> cutoff, logarithmically (see CUT_MIN/CUT_MAX)."""
        return CUT_MIN * (CUT_MAX / CUT_MIN) ** self.mix_cut[ch]

    def _res_q(self, ch):
        return RES_MIN + (RES_MAX - RES_MIN) * self.mix_res[ch]

    def _env_oct(self, ch, cut_hz):
        """Octaves the filter envelope adds, SHARED OUT under the ceiling
        -- see FILTER_CEIL_HZ. Zero when the knob is down, which is what
        makes the default byte-identical to having no envelope."""
        if not self.mix_env[ch] or cut_hz <= 0:
            return 0.0
        head = math.log(FILTER_CEIL_HZ / cut_hz) / LN2
        want = ENVMOD_OCT * self.mix_env[ch]
        if head <= 0.0:
            return 0.0
        return want if want < head else head

    def _decay_ms(self, ch):
        """Squared, so the knob's low end has the resolution: the
        difference between 60 and 200 ms is the whole character of a
        pluck, and the difference between 1.5 and 1.8 s is nothing."""
        return int(DECAY_MIN_MS + DECAY_SPAN_MS * self.mix_decay[ch] ** 2)

    def _reattack(self, ch, hz, was_hz):
        """Is this a new NOTE rather than the same one drifting? Only asked
        when env mod is up, so with the knob down nothing about the
        message stream changes at all -- see _apu_to_amy's note."""
        if not self.mix_env[ch] or hz <= 0 or was_hz <= 0:
            return False
        r = hz / was_hz
        return r >= REATTACK_RATIO or r <= 1.0 / REATTACK_RATIO

    def _filter_kw(self, ch, cut_hz):
        """The filter, as AMY wants it: a cutoff that is the knob PLUS
        however many octaves eg1 is worth, and eg1's own shape.

        bp1 rides along only while env mod is UP. The noise channel
        re-sends its cutoff on every LFSR clock change -- a drum hit is
        several a second -- and a breakpoint string on each of those is
        wire nobody is listening to when the coefficient is zero. Moving
        the knob goes through _ch_apply, which installs it."""
        kw = {"filter_freq": {"const": cut_hz,
                              "eg1": self._env_oct(ch, cut_hz)}}
        if self.mix_env[ch]:
            kw["bp1"] = "0,1,%d,0,10,0" % self._decay_ms(ch)
        return kw

    def _pitch_mul(self, ch):
        """Knob 0..1 -> a frequency multiplier, 0.5 being unity. The APU's
        own note is multiplied rather than replaced, so the game keeps
        playing its tune and the knob transposes it."""
        return 2.0 ** ((self.mix_pitch[ch] - 0.5) * 2.0 * PITCH_OCT)

    def _ch_hz(self, ch):
        """What this channel is sounding right now, pitch knob applied --
        or None if it is silent or has no note to speak of. Read back off
        the last APU state, so moving the knob can re-pitch a note that is
        already playing without waiting for the game to change it."""
        st = self._apu_last
        if st is None or ch >= MIX_NO_PITCH:
            return None
        hz = (st[0], st[3], st[6])[ch]
        return hz * self._pitch_mul(ch) if hz > 0 else None

    def _amp_of(self, ch, vol):
        """One place the amp is computed, so the resonance compensation
        cannot apply on some paths and not others: the NES's own volume,
        the level knob, and the gain that comes off as resonance goes on."""
        lvl = self.mix_level[ch] / (1.0 + RES_GAIN_K * self.mix_res[ch])
        return lvl if ch == 2 else vol / 15.0 * lvl

    def _ch_amp(self, ch):
        """This channel's amp right now. None when the channel is silent --
        amp is not how you mute an osc (a zero coefficient is DROPPED, not
        applied), so there is nothing useful to send and the note-off
        already did the work."""
        if ch == 2:                       # the triangle has no volume of its
            return self._amp_of(ch, 15)   # own; the knob is the whole level
        st = self._apu_last
        if st is None:
            return self._amp_of(ch, 15)
        vol = st[1] if ch == 0 else st[4] if ch == 1 else st[9]
        if not vol:
            return None
        return self._amp_of(ch, vol)

    def _ch_apply(self, ch):
        """Push one channel's mixer settings, touching nothing that could
        retrigger it: amp, cutoff and resonance are all continuous
        parameters, and `vel` is deliberately absent."""
        cut = self._cut_hz(ch)
        if ch == 3:
            # The noise's cutoff TRACKS the LFSR clock -- that tracking IS
            # the channel's character -- so the knob is its CEILING rather
            # than an absolute, which is the role NOISE_LPF_MAX played on
            # its own before there was a knob. Turning it down darkens the
            # hiss; wide open leaves the tracking exactly as it was.
            top = min(NOISE_LPF_MAX, cut)
            st = self._apu_last
            if st and not st[10] and st[8] > 0:
                tracked = st[8] * 0.5
                cut = tracked if tracked < top else top
            else:
                cut = top                   # short mode is a tone, not hiss
        kw = self._filter_kw(ch, cut)
        kw["resonance"] = self._res_q(ch)
        amp = self._ch_amp(ch)
        if amp is not None:
            kw["amp"] = amp
        # so the pitch knob moves a note that is already sounding, rather
        # than waiting for the game to play the next one
        hz = self._ch_hz(ch)
        if hz is not None:
            kw["freq"] = hz
        self.oscs.send(ch + 1, **kw)

    def _mix_panel(self):
        """Four rows of three knobs -- one row per APU channel -- in the
        margin the centred picture leaves free, and only up while the AMY
        simulation is the thing making the sound. There is nothing for them
        to do in direct mode, where the APU's own DAC is the voice.

        The group is exactly the size of the panel rather than the screen:
        a clipped full-screen group is hittable, and one sitting over the
        top bar would take taps meant for `carts`.

        `hidden` is write-only on a node, so which panel is up is
        remembered in audio_mode rather than read back off the tree."""
        g = surfer.group(MIX_X, MIX_Y)
        g.set_clip(MIX_W, MIX_H)
        g.hidden = True
        self.ui.add(g)
        self.mix_group = g
        self.mix_knobs = []

        for c, name in enumerate(MIX_COLS):
            l = surfer.label(name, 0, 0, DIM, ui.FONT_SMALL)
            g.add(l)
            # centred by MEASURING, the house rule: an estimate in
            # characters drifts the day the chrome font changes
            l.x_pos = MIX_NAME_W + c * MIX_COL_W + (KNOB_D - l.w) // 2

        for ch, ch_name in enumerate(MIX_CH):
            top = F(22) + ch * MIX_ROW_H
            g.add(surfer.label(ch_name, 0, top + KNOB_D // 2 - F(9), INK,
                               ui.FONT_SMALL))
            row = {}
            for c, col in enumerate(MIX_COLS):
                if col == "pitch" and ch == MIX_NO_PITCH:
                    continue       # a HOLE, not a shuffle: see MIX_NO_PITCH
                k = surfer.knob(MIX_NAME_W + c * MIX_COL_W, top, KNOB_D)
                # parent, THEN set the value, THEN take the callback --
                # tb303's order, and the callback last so setting the
                # starting position cannot report itself back as a move.
                g.add(k)
                k.value = self._mix_lists()[c][ch]

                def moved(_v, ch=ch, c=c, k=k):
                    self._mix_lists()[c][ch] = k.value
                    self._ch_apply(ch)
                k.callback = moved
                row[c] = k         # keyed by COLUMN, so the noise row's
            self.mix_knobs.append(row)     # missing pitch cannot shift it

        # `defaults` -- twelve knobs is enough that finding your way back to
        # transparent by hand is a chore, and this panel is for experimenting.
        b = surfer.group(0, MIX_BTN_TOP)
        b.set_clip(MIX_W, MIX_BTN_H)
        b.add(surfer.rect(0, F(5), MIX_W, MIX_BTN_H - F(10), BTN_BG))
        bl = surfer.label("defaults", 0, MIX_BTN_H // 2 - F(9), INK,
                          ui.FONT_SMALL)
        b.add(bl)
        bl.x_pos = (MIX_W - bl.w) // 2

        def reset(phase, _x, _y):
            # Only widget values and osc parameters change -- no node is
            # made or destroyed -- so this is safe inside touch dispatch.
            if phase != surfer.TOUCH_DOWN:
                return
            self._mix_defaults()
            lists = self._mix_lists()
            for ch, knobs in enumerate(self.mix_knobs):
                for c, k in knobs.items():
                    k.value = lists[c][ch]
                self._ch_apply(ch)
        b.on_touch = reset
        g.add(b)
        self.mix_btn = (MIX_X, MIX_Y + MIX_BTN_TOP, MIX_W, MIX_BTN_H)

    def _mix_defaults(self):
        """Plain attributes, and NOTHING is written to disk. The mixer is a
        live tweak of how the simulation sounds, not a preference: it goes
        back to transparent every time the app starts, the same way a
        scope's knobs do.

        The app's appdata is for choices you MADE and would be annoyed to
        make again -- which cart, which TV system, which audio path. Those
        are one write per decision. Twelve knobs are not: a drag reports
        continuously, and appdata.save writes a file and fs.sync()s it, so
        persisting them means a debounce, a dirty flag and a flush on quit
        to avoid hammering the filesystem for a knob still moving.

        Defaults are TRANSPARENT: full level, cutoff wide open, AMY's own
        neutral resonance, pitch centred -- so an untouched machine sounds
        exactly as it did before this panel existed."""
        self.mix_level = [1.0] * 4
        self.mix_cut = [1.0] * 4
        self.mix_res = [0.0] * 4
        self.mix_pitch = [0.5] * 4      # 0.5 is unity; the noise row is unused
        self.mix_env = [0.0] * 4        # no envelope: a plain static cutoff
        self.mix_decay = [0.4] * 4      # ~350 ms, and inaudible while env is 0

    def _mix_show(self):
        """The one place that decides whether the mixer is up, because
        `hidden` is write-only and two conditions now drive it.

        It needs AMY to be the voice -- there is nothing for it to do when
        the APU's own DAC is -- and it needs the room. Six columns is 332px
        and the picture's left edge lands at 256 at 2x, so at that zoom the
        panel would sit UNDER the game with its right half unreadable and
        unhittable. Half-covered knobs are worse than none, so it stands
        down and `-` brings it back. That is the trade 2x already is: a
        bigger, softer picture instead of the machine's other affordances."""
        fits = MIX_X + MIX_W <= (W - c_nes.W * self.zoom) // 2
        self.mix_group.hidden = self.audio_mode != "amy" or not fits

    def _mix_lists(self):
        """The knob columns, in MIX_COLS order -- one place that mapping
        lives, so a column added to the panel cannot get its callback
        wired to the wrong list."""
        return (self.mix_level, self.mix_cut, self.mix_res, self.mix_pitch,
                self.mix_env, self.mix_decay)

    def _set_audio(self, mode, save=True):
        """Route the sound: mute one path, arm the other. The APU keeps
        being rendered into the ring EITHER WAY -- its envelopes, sweeps
        and length counters are clocked inside that render, and the
        simulation reads their resolved state -- so the switch only decides
        which voice is audible, never what the emulation does."""
        self.audio_mode = mode
        for m, led in self._audio_leds.items():
            led.value = 1.0 if m == mode else 0.12
        # Arm or disarm c_nes's direct path. The web build's trigger is
        # per-oscillator and finds ours by its AUDIO_EXT0 wave
        # (nes_audio.h) -- synth.py no longer hands out raw osc numbers,
        # so there is no number to pass, only armed (0) or not (-1).
        # -1 while the simulation is up, so only one of the two is ever
        # feeding the mixer.
        c_nes.audio_osc(0 if mode == "direct" else -1)

        if mode == "amy":
            self.oscs.send(0, vel=0)
            # The four voices, armed whole, so a flip mid-tune starts clean.
            # EVERY one gets a low-pass, not just the noise: that is what
            # gives the mixer's cutoff and res something to move, and with
            # the knobs at their defaults it is wide open and inaudible.
            self.oscs.send(1, wave=synth.amy.PULSE, freq=440.0, duty=0.5,
                           vel=0, filter_type=synth.amy.FILTER_LPF24)
            self.oscs.send(2, wave=synth.amy.PULSE, freq=440.0, duty=0.5,
                           vel=0, filter_type=synth.amy.FILTER_LPF24)
            self.oscs.send(3, wave=synth.amy.TRIANGLE, freq=440.0, vel=0,
                           filter_type=synth.amy.FILTER_LPF24)
            self.oscs.send(4, wave=synth.amy.NOISE, freq=440.0, vel=0,
                           filter_type=synth.amy.FILTER_LPF24,
                           filter_freq=NOISE_LPF_MAX)
            self._apu_last = None          # force a full resend next frame
            for ch in range(4):
                self._ch_apply(ch)
        else:
            for i in range(1, 5):
                self.oscs.send(i, vel=0)
            self.oscs.send(0, vel=1.0)
        self._mix_show()
        if save:
            d = self.ui.load_data({})
            d["audio"] = mode
            self.ui.save_data(d)

    def _apu_to_amy(self):
        """One frame of the simulation: read the resolved channel state and
        tell AMY only what CHANGED. A game rewrites its registers every NMI
        whether or not anything moved, so the dedupe is what keeps this to
        a handful of messages a frame instead of a dozen.

        **`vel` IS A NOTE-ON; A LEVEL CHANGE IS `amp`.** This is the whole
        shape of the translation and it was wrong at first, expensively so.
        AMY treats ANY velocity greater than zero as "new note on (even if
        something is already playing on this osc)" (amy.c, play_delta) --
        it restarts the envelope, re-reads the pitch and re-triggers the
        mod source. So sending the channel's VOLUME as `vel`, which is
        what this did, made every step of an NES envelope a fresh note.

        On its own that is a buzz. What made it a reported bug is the
        second half: the pitch was sent only when it CHANGED, so a
        spurious note-on carried no frequency and the oscillator sounded
        again at whatever it was last told. Any flicker in an idle
        channel's volume therefore replayed the last SOUND EFFECT that
        channel had voiced -- heard in SMB 1-2 as the coin you just
        collected being struck again on every note of the bass line, a
        channel away.

        So: `vel` on the silence->sound EDGE and nowhere else, `amp` for
        the level (a coef that lands on COEF_CONST and multiplies through
        in the log domain, leaving the note alone), and the pitch goes
        WITH the note-on as well as with a change, so no note can ever
        sound at a stale frequency again.

        `amp=0` is not silence, which is the trap on the other side:
        amp_combine_controls skips a zero coefficient entirely (`if (coef
        == 0) continue`), so it removes the term rather than muting the
        osc. Going quiet is a `vel=0` note-off, as it should be.

        THE ONE EXCEPTION IS THE FILTER ENVELOPE, and it only exists when
        the env-mod knob is up. A note-on is also what retriggers eg1, and
        NES music very often holds a channel's volume flat and moves only
        its frequency -- so on exactly the melodic lines you want squelch
        on, waiting for a silence->sound edge would sweep the filter once
        at the start of the tune and never again. A pitch move of a
        SEMITONE or more therefore counts as a new note (REATTACK_RATIO),
        which is what it is musically, while vibrato and the sweep unit's
        fine steps stay under the bar and do not machine-gun it.

        Re-sending `vel` mid-note is safe in a way it would not be in
        other synths: AMY does not reset phase on note-on (it resets it
        when an osc falls silent), and the amp envelope here is a plain
        gate already at full, so what actually restarts is eg1 -- which
        is the entire point."""
        st = c_nes.apu_state()
        last = self._apu_last
        if st == last:
            return
        send = self.oscs.send

        # the two pulses: freq, envelope-resolved volume, and the duty the
        # game chose (2/4/8/12 sixteenths -- SMB's lead vs harmony timbres)
        for ch in (0, 1):
            i = ch * 3
            hz, vol, duty16 = st[i], st[i + 1], st[i + 2]
            was = last[i + 1] if last else 0
            kw = {}
            if last is None or duty16 != last[i + 2]:
                kw["duty"] = duty16 / 16.0
            # the pitch goes with the note-on as well as with a change, so a
            # note can never sound at the pitch of whatever played last.
            # The dedupe compares the APU's RAW hz; the knob is applied on
            # the way out, so transposing does not look like a note change.
            if vol and hz > 0 and (not was or last is None or hz != last[i]):
                kw["freq"] = hz * self._pitch_mul(ch)
            if vol and not was:
                kw["vel"] = PULSE_LVL          # note ON
                kw["amp"] = self._amp_of(ch, vol)
            elif vol and was and self._reattack(ch, hz, last[i]):
                kw["vel"] = PULSE_LVL          # a new PITCH is a new note
                kw["amp"] = self._amp_of(ch, vol)
            elif vol and vol != was:           # louder or softer, same note
                kw["amp"] = self._amp_of(ch, vol)
            elif was and not vol:
                kw["vel"] = 0.0                # note OFF
            if kw:
                send(1 + ch, **kw)

        # the triangle: an octave-down voice with no volume control of its
        # own -- it is on or it is off, so its level never moves and every
        # change of tri_vol IS an edge
        tri_hz, tri_vol = st[6], st[7]
        tri_was = last[7] if last else 0
        kw = {}
        if last is None or tri_vol != tri_was:
            if tri_vol:
                kw["vel"] = TRI_LVL
                kw["amp"] = self._amp_of(2, 15)
            else:
                kw["vel"] = 0.0
        elif tri_vol and self._reattack(2, tri_hz, last[6]):
            kw["vel"] = TRI_LVL                # a new PITCH is a new note
            kw["amp"] = self._amp_of(2, 15)
        if tri_vol and tri_hz > 0 and (not tri_was or last is None
                                       or tri_hz != last[6]):
            kw["freq"] = tri_hz * self._pitch_mul(2)
        if kw:
            send(3, **kw)

        # the noise: white noise through a low-pass that tracks the LFSR
        # clock. The 93-step short mode is not hiss at all -- it repeats
        # fast enough to read as a buzzy TONE at clock/93, so it is voiced
        # as one.
        n_hz, n_vol, n_short = st[8], st[9], st[10]
        n_was = last[9] if last else 0
        kw = {}
        # the cutoff knob is this channel's CEILING rather than an absolute:
        # the tracking below is the noise's whole character, so the knob
        # darkens it rather than replacing it. NOISE_LPF_MAX was doing this
        # job alone before there was a knob.
        n_top = min(NOISE_LPF_MAX, self._cut_hz(3))
        if last is None or n_short != last[10]:
            if n_short:
                kw["wave"] = synth.amy.PULSE
                kw["duty"] = 0.5
                kw.update(self._filter_kw(3, n_top))
            else:
                kw["wave"] = synth.amy.NOISE
        if n_vol and not n_was:
            kw["vel"] = NOISE_LVL              # note ON
            kw["amp"] = self._amp_of(3, n_vol)
        elif n_vol and n_vol != n_was:         # level only
            kw["amp"] = self._amp_of(3, n_vol)
        elif n_was and not n_vol:
            kw["vel"] = 0.0                    # note OFF
        if n_vol and n_hz > 0 and (not n_was or last is None or n_hz != last[8]
                                   or n_short != last[10]):
            if n_short:
                kw["freq"] = n_hz / 93.0
            else:
                f = n_hz * 0.5
                kw.update(self._filter_kw(3, f if f < n_top else n_top))
        if kw:
            send(4, **kw)

        self._apu_last = st

    def _fail(self, msg):
        """No cart is not a crash. The app comes up, says what is wrong and
        what to do about it, and ^Q or the red x closes it like anything
        else."""
        self.rom_path = None
        self.ui.add(surfer.label(msg, F(12), H // 2 - F(10), WARN,
                                 ui.FONT_MID))
        self.ui.add(surfer.label("^Q to quit", F(12), H // 2 + F(20), DIM,
                                 ui.FONT_SMALL))

    def _place(self):
        """Centre the picture at the current zoom. Measured off c_nes.W/H
        rather than written down, so 256 and 224 live in exactly one place."""
        w, h = c_nes.W * self.zoom, c_nes.H * self.zoom
        self.spr.scale = float(self.zoom)
        top = F(36)
        # x_pos / y_pos, not x / y: surfer keeps the short names for a node's
        # own geometry read-outs (.w/.h) and spells the writable position out.
        self.spr.x_pos = (W - w) // 2
        self.spr.y_pos = top + (H - top - F(30) - h) // 2
        # zoom decides whether the mixer has room to exist
        if self.mix_group is not None:
            self._mix_show()

    def _read_pad(self):
        """surfer merges the keyboard into pad slot 0 (arrows and WASD are the
        d-pad, space/Z is `a`, X is `b`), so ONE read serves a gamepad and a
        laptop both and neither has a code path of its own.

        **THE TWO FACE BUTTONS ARE CROSSED, and that is the point.** A NES
        pad has exactly two, side by side, with B on the LEFT and A on the
        right. A modern pad has a diamond, and on the XInput layout this
        machine speaks its `a` is the BOTTOM button and its `b` is the
        RIGHT one. Mapping like to like puts the NES's A where your thumb
        expects B and every jump comes out as a fireball; mapping a->B and
        b->A puts the pair on the diagonal that matches the hardware, which
        is what an emulator on an Xbox-shaped pad has always done.

        It fixes the keyboard in the same move, by accident and for the
        same reason: Z is left of X exactly as B is left of A, so Z is now
        the NES's B and X its A, where before they were reversed.

        **X and Y do NOTHING.** They used to be START and SELECT, because
        surfer's keyboard map has no chord for either -- but a real pad HAS
        both, and doubling them onto the diamond put four live buttons on a
        console with two, so a thumb that slipped paused the game. The
        keyboard keeps them by reading C and V off the held set directly,
        which is where they were coming from all along (surfer maps c to
        BTN_X and v to BTN_Y); reading the KEYS rather than the pad is what
        lets the pad's own X and Y go quiet without taking the keyboard's
        start and select with them."""
        p = surfer.pad(0)
        bits = 0
        if p.up:     bits |= c_nes.UP
        if p.down:   bits |= c_nes.DOWN
        if p.left:   bits |= c_nes.LEFT
        if p.right:  bits |= c_nes.RIGHT
        if p.a:      bits |= c_nes.B
        if p.b:      bits |= c_nes.A
        if p.start:  bits |= c_nes.START
        if p.select: bits |= c_nes.SELECT
        for kind, text in surfer.keys_held():
            if kind == surfer.KEY_TEXT and text:
                k = text[0].lower()
                if k == "c":
                    bits |= c_nes.START
                elif k == "v":
                    bits |= c_nes.SELECT
        # ...and the on-screen controller, for the two targets with no
        # keys at all: a phone's browser and a bare P4.
        return bits | self._touch_bits(surfer.touches())

    def _hotkeys(self):
        """`+`/`-` zoom, `r` resets the console, `p` toggles NTSC/PAL. Read as
        EVENTS rather than off the pad, because these are things you do once
        and the pad reports a level -- holding `r` should not reset sixty
        times a second."""
        for k in surfer.keys():
            kind, text = k[0], k[1]
            if kind != surfer.KEY_TEXT or not text:
                continue
            c = text[0].lower()
            if c in "+=" and self.zoom < ZOOMS[-1]:
                self.zoom += 1
                self._place()
            elif c == "-" and self.zoom > ZOOMS[0]:
                self.zoom -= 1
                self._place()
            elif c == "r":
                c_nes.reset()
            elif c == "p":
                self._tv_toggle()

    def frame(self):
        if self.rom_path is None:
            return True                      # the no-cart screen; still quits

        # A sound file (audiofile.py) plays through the same external input
        # as the direct APU. While one is up the APU is simulated.
        if audiofile.current() is not None:
            if self.audio_mode == "direct":
                self._set_audio("amy", save=False)
                self._lent_input = True
        elif self._lent_input:
            self._lent_input = False
            self._set_audio("direct", save=False)

        # The picker's deferred acts, the launcher's rule: a tap inside
        # surfer's dispatch only ASKS, and this is where the answer runs.
        if self.pick_choice is not None:
            act, choice = self.pick_choice[0], self.pick_choice[1:]
            self.pick_choice = None
            if act == "open":
                self._picker_show(True)
            elif act == "close":
                self._picker_show(False)
            elif act == "load":
                self._picker_show(False)
                self._load_cart(*choice)

        # While the dialog is up the game neither runs nor takes input --
        # a cart list over a game that keeps playing is a pause screen
        # that forgot to pause.
        if self.pick_up:
            return True

        self._hotkeys()
        c_nes.pad(self._read_pad())

        if not c_nes.frame(self.img):
            return False                     # the cart powered itself off

        if self.audio_mode == "amy":
            self._apu_to_amy()

        # Writing an image's pixels is invisible to the compositor -- it
        # tracks NODES -- so the sprite has to say it changed.
        self.spr.damage()

        self.frames += 1
        now = time.ticks_ms()
        dt = time.ticks_diff(now, self.last_ms)
        if dt >= 500:
            cf = c_nes.frames()
            self.fps = self.frames * 1000.0 / dt
            self.cfps = (cf - self.cframes) * 1000.0 / dt
            self.frames = 0
            self.cframes = cf
            self.last_ms = now
            # console first, against the rate the cart is entitled to, then
            # how often that reached the glass. "PAL 49.7/50.0  video 60.6".
            self.status.set_text(
                "%s %.1f/%.1f fps   video %.1f   %dx   pad/arrows, Z=B X=A, "
                "C start, V select, +/- zoom, r reset, p pal, ^Q quit"
                % ("PAL" if c_nes.is_pal() else "NTSC", self.cfps,
                   c_nes.fps(), self.fps, self.zoom))
        return True

    def activate(self):
        """A game, so it stops when you switch away -- the divide CLAUDE.md
        draws between a music box (gamma9001, tb303: keeps playing) and a
        game or instrument (parallax, voices: goes quiet).

        Backgrounding already silences it on its own, because frame() stops
        being called and c_nes feeds AMY silence once the ring drains. Muting
        is the explicit half: it says so, and it does not depend on the ring
        running dry to be true."""
        if self.snd:
            self.snd.unmute()

    def deactivate(self):
        if self.snd:
            self.snd.mute()

    def closing(self):
        """Give the cart and its ROM copy back. An Image is not freed when
        Python drops it -- only destroy() frees the pixels -- so opening and
        quitting the app repeatedly would otherwise leak 112 KB a time."""
        c_nes.stop()
        # Hand the oscillator back. Falling silent is not the same as
        # releasing it -- an app started and quit repeatedly would otherwise
        # leak AMY's pool one osc at a time.
        if self.snd:
            self.snd.release()
            self.snd = None
        if self.spr:
            self.spr.detach()
            self.spr = None
        if self.img:
            self.img.destroy()
            self.img = None
        return True


Nes().present()
