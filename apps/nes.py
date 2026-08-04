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

import os
import time

import surfer
import synth
import ui

import c_nes

W, H = ui.W, ui.APP_H

BG = surfer.rgb(12, 12, 16)
INK = surfer.rgb(224, 228, 236)
DIM = surfer.rgb(120, 128, 144)
WARN = surfer.rgb(240, 180, 90)

# Integer zooms only. A NES pixel is already a lie (the hardware's are not
# square); a fractional scale on top of that shimmers as the picture moves,
# which on a scrolling platformer is the one artefact you cannot stop seeing.
ZOOMS = (1, 2)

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
PAD_GRID = (15, 292, 216, 216)          # x, y, w, h -- 3x3 of PAD_CELL
PAD_CELL = 72
TOUCH_BTNS = (                          # x, y, w, h, pad bit, legend
    (782, 350, 106, 106, c_nes.B, "B"),
    (902, 350, 106, 106, c_nes.A, "A"),
    (782, 476, 106, 48, c_nes.SELECT, "select"),
    (902, 476, 106, 48, c_nes.START, "start"),
)
BTN_BG = surfer.rgb(38, 42, 52)


def roms(where="."):
    """Every .nes in a directory, sorted. The launcher entry needs SOME cart
    and the machine has one working directory (fs.setup chdirs into it at
    boot), so that directory is where a ROM is looked for."""
    try:
        found = [f for f in os.listdir(where) if f.lower().endswith(".nes")]
    except OSError:
        return []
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

        self.zoom = 2
        self.img = None
        self.spr = None
        self.snd = None
        self.pad_bits = 0

        # fps is measured rather than asserted: this app exists to answer
        # "does surfer hold 60 with a real frame's work behind it", and a
        # number nobody printed is a number nobody checked.
        self.frames = 0
        self.last_ms = time.ticks_ms()
        self.fps = 0.0

        self.title = surfer.label("nes", 12, 8, INK, ui.FONT_MID)
        self.ui.add(self.title)
        self.status = surfer.label("", 12, H - 26, DIM, ui.FONT_SMALL)
        self.ui.add(self.status)

        if self.rom_path is None:
            found = roms()
            if found:
                self.rom_path = found[0]

        # No .nes anywhere is the commonest first-run state there is, so
        # the app ships a cart of its own: Chase, Shiru's public-domain
        # homebrew, frozen as nes_fallback (assets/chase/README.md is the
        # provenance -- it is the ONLY ROM this repo may carry). A ROM
        # dropped into the user directory always wins over it.
        self.builtin = False
        if self.rom_path is None:
            try:
                import nes_fallback
                self.builtin = True
                self.rom_path = nes_fallback.NAME
            except ImportError:
                self._fail("no .nes found -- put a ROM in %s" % os.getcwd())
                return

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
        self._audio_panel()
        self._touchpad()
        saved = self.ui.load_data({}).get("audio")
        if saved == "amy":
            self._set_audio("amy", save=False)

        # One image, made once, written every frame. RGB565 because that is
        # what the framebuffer is and what c_nes writes; anything else would
        # mean a conversion nobody asked for.
        self.img = surfer.image_new(c_nes.W, c_nes.H)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.ui.add(self.spr)
        self._place()

        self.title.set_text("nes  -  %s" % self.rom_path)
        self.ui.retitle(self.rom_path)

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
        self.ui.add(surfer.rect(gx + c, gy + 8, c, gh - 16, BTN_BG))
        self.ui.add(surfer.rect(gx + 8, gy + c, gw - 16, c, BTN_BG))
        for x, y, w, h, _bit, name in TOUCH_BTNS:
            self.ui.add(surfer.rect(x + 4, y + 4, w - 8, h - 8, BTN_BG))
            l = surfer.label(name, x, y, DIM, ui.FONT_SMALL)
            self.ui.add(l)
            # centred by MEASURING (n.w exists once built) -- the house rule,
            # because an estimate drifts the day the font changes
            l.x_pos = x + (w - l.w) // 2
            l.y_pos = y + (h - 19) // 2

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
        """The switch, on the side: two rows in the margin the centred
        picture leaves free. Each row is a GROUP with the handler on the
        group -- a handler on a background rect leaves the label dead and
        only the gap tappable, the settings-font-list bug -- and 44px tall,
        which is 6.6 mm on the panel: what you can hit is bigger than the
        led you look at."""
        x, w, row = 20, 216, 44
        y = 150
        self.ui.add(surfer.label("audio", x + 4, y - 24, DIM, ui.FONT_SMALL))
        for i, (mode, name) in enumerate((("direct", "direct audio"),
                                          ("amy", "AMY simulation"))):
            g = surfer.group(x, y + i * row)
            g.set_clip(w, row)
            led = surfer.led(10, row // 2 - 8, surfer.rgb(120, 220, 120))
            g.add(led)
            g.add(surfer.label(name, 44, row // 2 - 9, INK, ui.FONT_SMALL))

            def pick(phase, _x, _y, m=mode):
                # Selecting only ever touches osc parameters and led
                # brightness -- no node is made or destroyed, so acting
                # inside the touch dispatch is safe here.
                if phase == surfer.TOUCH_DOWN and m != self.audio_mode:
                    self._set_audio(m)
            g.on_touch = pick
            self.ui.add(g)
            self._audio_leds[mode] = led
            # surfer nodes cannot be walked from Python, so the panel says
            # where its rows landed -- taskbar.layout()'s answer to the same
            # problem, and what lets make test-nes tap them for real.
            self.audio_rows[mode] = (x, y + i * row, w, row)
        self._audio_leds["direct"].value = 1.0
        self._audio_leds["amy"].value = 0.12

    def _set_audio(self, mode, save=True):
        """Route the sound: mute one path, arm the other. The APU keeps
        being rendered into the ring EITHER WAY -- its envelopes, sweeps
        and length counters are clocked inside that render, and the
        simulation reads their resolved state -- so the switch only decides
        which voice is audible, never what the emulation does."""
        self.audio_mode = mode
        for m, led in self._audio_leds.items():
            led.value = 1.0 if m == mode else 0.12
        if mode == "amy":
            self.oscs.send(0, vel=0)
            # The four voices, armed whole, so a flip mid-tune starts clean.
            self.oscs.send(1, wave=synth.amy.PULSE, freq=440.0, duty=0.5,
                           vel=0)
            self.oscs.send(2, wave=synth.amy.PULSE, freq=440.0, duty=0.5,
                           vel=0)
            self.oscs.send(3, wave=synth.amy.TRIANGLE, freq=440.0, vel=0)
            self.oscs.send(4, wave=synth.amy.NOISE, freq=440.0, vel=0,
                           filter_type=synth.amy.FILTER_LPF,
                           filter_freq=NOISE_LPF_MAX)
            self._apu_last = None          # force a full resend next frame
        else:
            for i in range(1, 5):
                self.oscs.send(i, vel=0)
            self.oscs.send(0, vel=1.0)
        if save:
            d = self.ui.load_data({})
            d["audio"] = mode
            self.ui.save_data(d)

    def _apu_to_amy(self):
        """One frame of the simulation: read the resolved channel state and
        tell AMY only what CHANGED. A game rewrites its registers every NMI
        whether or not anything moved, so the dedupe is what keeps this to
        a handful of messages a frame instead of a dozen."""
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
            kw = {}
            if last is None or vol != last[i + 1]:
                kw["vel"] = PULSE_LVL * vol / 15.0
            if vol and hz > 0 and (last is None or hz != last[i]):
                kw["freq"] = hz
            if last is None or duty16 != last[i + 2]:
                kw["duty"] = duty16 / 16.0
            if kw:
                send(1 + ch, **kw)

        # the triangle: an octave-down voice with no volume control of its
        # own -- it is on or it is off
        tri_hz, tri_vol = st[6], st[7]
        kw = {}
        if last is None or tri_vol != last[7]:
            kw["vel"] = TRI_LVL if tri_vol else 0.0
        if tri_vol and tri_hz > 0 and (last is None or tri_hz != last[6]):
            kw["freq"] = tri_hz
        if kw:
            send(3, **kw)

        # the noise: white noise through a low-pass that tracks the LFSR
        # clock. The 93-step short mode is not hiss at all -- it repeats
        # fast enough to read as a buzzy TONE at clock/93, so it is voiced
        # as one.
        n_hz, n_vol, n_short = st[8], st[9], st[10]
        kw = {}
        if last is None or n_short != last[10]:
            if n_short:
                kw["wave"] = synth.amy.PULSE
                kw["duty"] = 0.5
                kw["filter_freq"] = NOISE_LPF_MAX
            else:
                kw["wave"] = synth.amy.NOISE
        if last is None or n_vol != last[9]:
            kw["vel"] = NOISE_LVL * n_vol / 15.0
        if n_vol and n_hz > 0 and (last is None or n_hz != last[8]
                                   or n_short != last[10]):
            if n_short:
                kw["freq"] = n_hz / 93.0
            else:
                f = n_hz * 0.5
                kw["filter_freq"] = f if f < NOISE_LPF_MAX else NOISE_LPF_MAX
        if kw:
            send(4, **kw)

        self._apu_last = st

    def _fail(self, msg):
        """No cart is not a crash. The app comes up, says what is wrong and
        what to do about it, and ^Q or the red x closes it like anything
        else."""
        self.rom_path = None
        self.ui.add(surfer.label(msg, 12, H // 2 - 10, WARN, ui.FONT_MID))
        self.ui.add(surfer.label("^Q to quit", 12, H // 2 + 20, DIM,
                                 ui.FONT_SMALL))

    def _place(self):
        """Centre the picture at the current zoom. Measured off c_nes.W/H
        rather than written down, so 256 and 224 live in exactly one place."""
        w, h = c_nes.W * self.zoom, c_nes.H * self.zoom
        self.spr.scale = float(self.zoom)
        top = 36
        # x_pos / y_pos, not x / y: surfer keeps the short names for a node's
        # own geometry read-outs (.w/.h) and spells the writable position out.
        self.spr.x_pos = (W - w) // 2
        self.spr.y_pos = top + (H - top - 30 - h) // 2

    def _read_pad(self):
        """surfer merges the keyboard into pad slot 0 (arrows and WASD are the
        d-pad, space/Z is A, X is B), so ONE read serves a gamepad and a
        laptop both and neither has a code path of its own.

        START and SELECT are the exception and it is surfer's mapping that
        forces it: the keyboard half has no chord for either, so they ride the
        two spare face buttons -- C and V on a keyboard, the real Start and
        Select on a pad."""
        p = surfer.pad(0)
        bits = 0
        if p.up:     bits |= c_nes.UP
        if p.down:   bits |= c_nes.DOWN
        if p.left:   bits |= c_nes.LEFT
        if p.right:  bits |= c_nes.RIGHT
        if p.a:      bits |= c_nes.A
        if p.b:      bits |= c_nes.B
        if p.start or p.x:   bits |= c_nes.START
        if p.select or p.y:  bits |= c_nes.SELECT
        # ...and the on-screen controller, for the two targets with no
        # keys at all: a phone's browser and a bare P4.
        return bits | self._touch_bits(surfer.touches())

    def _hotkeys(self):
        """`+`/`-` zoom, `r` resets the console, `p` toggles NTSC/PAL. Read as
        EVENTS rather than off the pad, because these are things you do once
        and the pad reports a level -- holding `r` should not reset sixty
        times a second."""
        for k in surfer.keys():
            kind, text, _shift = k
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
            self.fps = self.frames * 1000.0 / dt
            self.frames = 0
            self.last_ms = now
            self.status.set_text(
                "%.1f fps (%s %.1f)   %dx   pad/arrows+ZX, C start, "
                "V select, +/- zoom, r reset, p pal, ^Q quit"
                % (self.fps, "PAL" if c_nes.is_pal() else "NTSC",
                   c_nes.fps(), self.zoom))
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
