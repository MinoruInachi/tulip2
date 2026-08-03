"""test_nes.py -- the NES app, headless, driven through the real host loop.

The EMULATOR is not what this covers: tools/nes_harness.c already runs the
6502, the PPU and the palette with no VM and no window, and a wrong opcode
shows up there in a second. What a harness cannot see is everything between
the emulator and the glass, and that is what this is for:

  * a frame of NES actually reaches the FRAMEBUFFER -- not just the image.
    Writing an Image's pixels is invisible to the compositor, which tracks
    nodes, so a missing spr.damage() is a black window and a green test.
  * the picture MOVES. A title screen that has frozen looks exactly like one
    that is running, in a screenshot and in a log.
  * a button reaches the cart. Pressing START on SMB's title screen starts a
    game, which is a change no attract-mode animation makes on its own.
  * NO CART IS NOT A CRASH -- the commonest first-run state, and one that must
    come up saying so rather than raising into tulip's app-crash handler.
  * quitting gives the picture back (the Image is destroyed) and the app can
    be started again, which is the leak the launcher would hit first.

Run: make test-nes
"""

import os
import sys
import time

import surfer
import ui

import c_amy
import c_nes
import nes


def say(s):
    """tulip's print() draws on the GLASS -- its console is the REPL's, not
    stdout. A test is read from the log, so it writes to stdout by hand. This
    is what every other tools/test_*.py does."""
    sys.stdout.write(s + "\n")

# A cart is somebody's copyrighted game, so none is committed and none can be.
# The test SKIPS rather than fails when there is none -- `make test-web` does
# the same where there is no browser, for the same reason: a build box that
# lacks a thing it was never given should not go red over it.
#
# Where it looks: $NES_ROM, else any .nes in the user directory, which is the
# cwd by the time an app runs (fs.setup chdirs there at boot).
ROM = os.getenv("NES_ROM") or (nes.roms() or [None])[0]
if ROM is None:
    say("NES SKIP -- no .nes in %s and $NES_ROM unset" % os.getcwd())
    say("NES OK")          # a skip is not a failure
    raise SystemExit(0)


def _step(app, n):
    """n frames through the HOST's own tick, not the app's frame() directly.

    surfer.tick() composes and ui.tick() runs the current app's frame -- the
    pair is one frame of the real machine, and it is the pair that matters
    here: calling app.frame() by hand writes the image but nothing composes
    it, so the framebuffer stays whatever it was and the test reads a flat
    rectangle. That is the same failure a missing damage() gives, which is
    precisely the thing this file exists to catch, so it has to be driven the
    honest way."""
    for _ in range(n):
        surfer.tick()
        ui.tick()
        if not c_nes.running():
            return False
    return True


# A WINDOW out of the middle of the picture, not the whole of it. The whole
# 512x448 is 688 KB of RGB888 through fb_read, and this VM's heap will not
# take it twice (a 1024x546 read raises MemoryError outright). 160x160 out of
# the centre is where a NES puts its picture and is 77 KB.
SAMPLE = 160


def _screen(app):
    """The bytes actually on the glass where the app put the picture."""
    x = app.spr.x_pos + (c_nes.W * app.zoom - SAMPLE) // 2
    y = app.spr.y_pos + (c_nes.H * app.zoom - SAMPLE) // 2
    return surfer.fb_read(x, y, SAMPLE, SAMPLE)


def _fail(msg):
    say("FAIL: %s" % msg)
    sys.exit(1)


def main():
    # `import nes` PRESENTS one, the way every app in this repo does (it is
    # what makes ui.start() work by importing). There is one console behind
    # c_nes, so that app has to go before this test can own it -- and the
    # launcher never hits this, because ui.start() focuses a running app by
    # name rather than building a second.
    for scr in list(ui._order):
        if getattr(scr, "app", None) == "nes":
            scr.quit()

    say("== no cart is not a crash ==")
    # A name nothing will find. build() must survive it and say so.
    # present(), not just the constructor: App.__init__ BUILDS the screen but
    # does not put it on, which is why every app file ends in `X().present()`.
    # Without it ui.tick() keeps running the REPL and nothing here draws.
    blank = nes.Nes(rom="definitely-not-here.nes")
    blank.present()
    if blank.rom_path is not None:
        _fail("a missing ROM should have left rom_path None")
    if blank.frame() is not True:
        _fail("the no-cart screen should keep running, not quit")
    blank.ui.quit()
    say("   ok -- came up, stayed up, quit")

    say("== a real cart ==")
    app = nes.Nes(rom=ROM)
    app.present()
    if app.rom_path != ROM:
        _fail("did not load %s" % ROM)
    if not c_nes.running():
        _fail("c_nes says nothing is running")

    # Past nofrendo's four warm-up frames AND past the second or so of black
    # that SMB shows before its title screen -- read at 30 and the picture is
    # legitimately almost flat, which is indistinguishable from broken.
    if not _step(app, 150):
        _fail("quit during warm-up")

    title = _screen(app)
    if len(set(title)) < 6:
        _fail("the framebuffer where the picture goes is flat -- "
              "a missing damage() looks exactly like this")
    say("   ok -- %d bytes on the glass, %d distinct" %
          (len(title), len(set(title))))

    say("== START reaches the cart ==")
    # This is also the "is it running or is it a frozen picture" check, and
    # the two have to be one test in this order: SMB's TITLE screen is
    # genuinely static -- nothing on it moves until the attract demo starts
    # seconds later -- so "the framebuffer did not change" is the correct
    # answer there and proves nothing. A picture that changes because a
    # BUTTON was pressed cannot be a frozen picture.
    #
    # The app reads the pad itself every frame (_read_pad), so poking
    # c_nes.pad from out here would be overwritten a microsecond later. Hold
    # the button by replacing that one method: what is under test is the wire
    # from the app into the cart, not surfer's key-to-pad mapping.
    held = app._read_pad
    app._read_pad = lambda: c_nes.START
    _step(app, 8)
    app._read_pad = lambda: 0
    _step(app, 90)
    app._read_pad = held
    started = _screen(app)
    if started == title:
        _fail("START changed nothing -- the pad is not reaching the cart")
    say("   ok -- the game started")

    say("== a direction moves the picture ==")
    # RIGHT, not "wait and see": a NES left alone is entitled to be still.
    # Mario standing on world 1-1 animates nothing in the middle of the screen
    # -- only the HUD timer ticks, once every 24-odd frames -- so waiting is a
    # coin flip. Holding right runs him and SCROLLS, which nothing but a
    # running emulator plus a damaged sprite can produce.
    app._read_pad = lambda: c_nes.RIGHT
    _step(app, 40)
    app._read_pad = held
    later = _screen(app)
    if later == started:
        _fail("40 frames of holding RIGHT and the picture never scrolled")
    say("   ok -- held right, the screen scrolled")

    say("== the APU reaches AMY ==")
    # The NES is ONE AMY oscillator (wave=AUDIO_EXT0) fed from a ring, so
    # "is there sound" is answerable without ears: the render tap's peak is
    # non-zero only if samples actually crossed from the emulator into the
    # mixer. Checked DURING PLAY and not on the title screen -- SMB's title
    # is genuinely silent, so a zero there would prove nothing either way.
    app._read_pad = lambda: c_nes.RIGHT
    c_amy.levels()                      # clear the peak-since-last-read
    _step(app, 45)
    peak = max(c_amy.levels())
    app._read_pad = held
    if peak <= 0.0:
        _fail("AMY heard nothing -- the APU is not reaching the mixer")
    say("   ok -- amy peak %.4f during play" % peak)

    # The ring is the clock reconciliation: pinned at 0 is underrun, pinned
    # near the ring size is overrun. Read as a sawtooth -- see nes_audio.h.
    lvl = c_nes.audio_level()
    if lvl == 0 or lvl > 4000:
        _fail("audio ring at %d -- under/overrunning" % lvl)
    say("   ok -- ring %d samples" % lvl)

    say("== the console's speed is NOT the display's ==")
    # The bug this guards: the emulator used to advance one NES frame per
    # HOST frame, which made the console's speed a property of the display --
    # right at 60 Hz, double on a 120 Hz screen, half at 30. Reported from a
    # desktop as "SMB is running fast".
    #
    # So drive the host at three different rates and check the console does
    # ~60 regardless. Nothing else in the suite can see this: every picture is
    # correct at every speed.
    for cap, label in ((60, "60"), (0, "uncapped"), (30, "30")):
        if cap:
            ui.frame_rate(cap)
        else:
            surfer.frame_rate(0)
        for _ in range(30):
            surfer.tick(); ui.tick()          # settle
        f0 = c_nes.frames()
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < 1500:
            surfer.tick(); ui.tick()
        dt = time.ticks_diff(time.ticks_ms(), t0)
        nes_fps = (c_nes.frames() - f0) * 1000.0 / dt
        if not (54.0 < nes_fps < 66.0):
            _fail("host at %s gave %.1f NES fps -- the console is following "
                  "the display" % (label, nes_fps))
        say("   ok -- host %-8s -> NES %.1f fps" % (label, nes_fps))
    ui.release_frame_rate()

    say("== zoom ==")
    at2 = (app.spr.x_pos, app.spr.y_pos)
    app.zoom = 1
    app._place()
    if (app.spr.x_pos, app.spr.y_pos) == at2:
        _fail("zoom did not move the sprite")
    if app.spr.scale != 1.0:
        _fail("zoom did not reach the sprite's scale")
    app.zoom = 2
    app._place()
    say("   ok -- 2x and 1x place differently")

    say("== quitting gives it back ==")
    app.ui.quit()
    if c_nes.running():
        _fail("the cart is still running after quit")
    # A quit that leaves the last AMY block looping is a BUZZ, not a pause --
    # AUDIO_EXT re-reads amy_external_in_block every block, so a producer that
    # stops without the consumer being told would repeat 256 samples forever.
    #
    # Settle FIRST, then measure. Oscs.release() sends vel=0, which starts a
    # release envelope, so the window straight after a quit legitimately still
    # has sound in it -- measuring there fails on a correct machine, which is
    # how this check first went red.
    for _ in range(40):
        surfer.tick(); ui.tick()
    c_amy.levels()                       # clear the peak, THEN listen
    for _ in range(40):
        surfer.tick(); ui.tick()
    tail = max(c_amy.levels())
    if tail > 0.01:
        _fail("still making noise %.4f after quit -- a looping last block?" % tail)
    say("   ok -- silent after quit (%.4f)" % tail)
    if app.img is not None:
        _fail("the Image was not destroyed -- 112 KB a time")

    # ...and the launcher's case: start it again.
    again = nes.Nes(rom=ROM)
    again.present()
    if not c_nes.running():
        _fail("could not start a second time")
    _step(again, 10)
    again.ui.quit()
    say("   ok -- stopped, freed, and started again")

    say("NES OK")


# Fed to the REPL, so an exception in here is printed by the REPL -- to the
# console ON THE GLASS, which a log-reading test cannot see. Without this the
# failure mode is a run that stops with no reason recorded anywhere.
try:
    main()
except Exception as e:
    say("FAIL: raised %s: %s" % (type(e).__name__, e))
    sys.print_exception(e, sys.stdout)
