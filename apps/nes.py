"""nes -- a Nintendo Entertainment System in a window.

The emulator is nofrendo, vendored under drivers/nofrendo and driven through
`c_nes` (drivers/nes.c). This file is the whole of the Tulip side, and it is
short on purpose: the app model already answers most of what an emulator
window needs.

**One nes_frame per surfer frame, and nothing else paces it.** The NES runs at
60.0988 Hz and the P4 panel at 60.4, so there is no clock to reconcile and
nothing here counts time -- `ui.App(game=True)` takes surfer's frame-rate lock
and `frame()` runs exactly one NES frame per call. Being a frame behind on a
video game is invisible; being half a frame early forever is a tear.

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

        if self.rom_path is None:
            self._fail("no .nes found -- put a ROM in %s" % os.getcwd())
            return

        try:
            with open(self.rom_path, "rb") as f:
                data = f.read()
        except OSError as e:
            self._fail("cannot read %s: %s" % (self.rom_path, e))
            return

        try:
            c_nes.start(data)
        except (ValueError, MemoryError) as e:
            self._fail("%s: %s" % (self.rom_path, e))
            return

        # SOUND: the APU is ONE AMY OSCILLATOR.
        #
        # c_nes renders the APU into a ring and hands AMY a block at a time
        # through amy_set_external_input_buffer(); an osc with
        # wave=AUDIO_EXT0 plays whatever is in that buffer. So the NES sits
        # in the same mixer as everything else -- gamma9001 can be running
        # beside it -- and its level is an ordinary AMY amplitude.
        #
        # The osc NUMBER comes from synth.py and not from this file. AMY's
        # numbers are machine-wide and several apps are alive at once, which
        # is the whole reason that allocator exists (CLAUDE.md, "who owns
        # which AMY number").
        self.snd = synth.Group("nes")
        self.oscs = self.snd.Oscs(1)
        self.oscs.send(0, wave=synth.amy.AUDIO_EXT0, vel=1.0)

        # One image, made once, written every frame. RGB565 because that is
        # what the framebuffer is and what c_nes writes; anything else would
        # mean a conversion nobody asked for.
        self.img = surfer.image_new(c_nes.W, c_nes.H)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.ui.add(self.spr)
        self._place()

        self.title.set_text("nes  -  %s" % self.rom_path)
        self.ui.retitle(self.rom_path)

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
        return bits

    def _hotkeys(self):
        """`+`/`-` zoom, `r` resets the console. Read as EVENTS rather than off
        the pad, because these are things you do once and the pad reports a
        level -- holding `r` should not reset sixty times a second."""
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

    def frame(self):
        if self.rom_path is None:
            return True                      # the no-cart screen; still quits

        self._hotkeys()
        c_nes.pad(self._read_pad())

        if not c_nes.frame(self.img):
            return False                     # the cart powered itself off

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
                "%.1f fps   %dx   pad/arrows+ZX, C start, V select, "
                "+/- zoom, r reset, ^Q quit" % (self.fps, self.zoom))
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
