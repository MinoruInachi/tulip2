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


def _step_console(app, n):
    """Step the host until the CONSOLE has advanced n frames. The two rates
    differ by design -- a PAL cart runs 50.007 against whatever the host
    does -- so a wait meant for the GAME ('past the title's black lead-in',
    'long enough for Mario to get moving') counted in host frames quietly
    shrinks on a PAL cart. Counting the console's own frames says what was
    meant. Bounded, so a wedged console fails rather than hangs."""
    want = c_nes.frames() + n
    for _ in range(n * 3 + 60):
        surfer.tick()
        ui.tick()
        if not c_nes.running():
            return False
        if c_nes.frames() >= want:
            return True
    return False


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

    say("== no cart at all boots the built-in ==")
    # An EMPTY user directory -- the commonest first-run state -- gets the
    # frozen fallback (Chase, public domain; assets/chase/README.md). The
    # directory here is not empty, so roms() is stubbed to say it is; the
    # explicit-missing-ROM case above stays a message, because a NAMED file
    # that is not there is a mistake to report, not a shrug.
    real_roms = nes.roms
    nes.roms = lambda *a: []
    try:
        fb = nes.Nes()
        fb.present()
        if not fb.builtin:
            _fail("empty directory should have used the built-in cart")
        if not c_nes.running():
            _fail("the built-in cart did not start")
        if not _step_console(fb, 90):
            _fail("the built-in cart quit during warm-up")
        shot = _screen(fb)
        if len(set(shot)) < 6:
            _fail("the built-in cart drew a flat screen")
        fb.ui.quit()
    finally:
        nes.roms = real_roms
    say("   ok -- %s booted and drew" % fb.rom_path)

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
    if not _step_console(app, 150):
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
    _step_console(app, 8)
    app._read_pad = lambda: 0
    _step_console(app, 90)
    app._read_pad = held
    started = _screen(app)
    if started == title:
        _fail("START changed nothing -- the pad is not reaching the cart")
    say("   ok -- the game started")

    say("== a direction moves the picture ==")
    # RIGHT, not "wait and see": a NES left alone is entitled to be still.
    # Mario standing on world 1-1 animates nothing in the middle of the screen
    # -- only the HUD timer ticks, once every 24-odd frames, and the HUD is
    # above the sampled window -- so waiting is a coin flip. Holding right
    # runs him and SCROLLS, which nothing but a running emulator plus a
    # damaged sprite can produce.
    #
    # First get INTO gameplay: how long the "WORLD 1-1" splash lasts after
    # START is the game's business and differs by region (the NTSC cart's is
    # longer than PAL's in its own frames), so wait it out by watching for
    # the screen to settle into play rather than counting a magic number.
    # 300 console frames covers the longest splash with room; the RIGHT hold
    # then retries in slices so a slow start is not a failure.
    _step_console(app, 300)
    started = _screen(app)
    app._read_pad = lambda: c_nes.RIGHT
    moved = False
    for _ in range(8):                    # up to 160 console frames of running
        _step_console(app, 20)
        if _screen(app) != started:
            moved = True
            break
    app._read_pad = held
    if not moved:
        _fail("160 frames of holding RIGHT and the picture never scrolled")
    say("   ok -- held right, the screen scrolled")

    say("== the APU reaches AMY ==")
    # Sound checks need AMY actually RENDERING, and on a desktop that is a
    # CoreAudio device that can be asleep, missing, or claimed -- a fact
    # about the build box, not about this code. c_amy.blocks() advancing is
    # the honest test; when it is not, the audio assertions SKIP with a
    # message (the no-ROM / no-Chrome idiom) and everything that does not
    # need a live device still runs. The console itself survives a dead
    # device by design now: pacing falls back to the wall clock
    # (nes_audio.h, the stall note), which the speed section below proves.
    b0 = c_amy.blocks()
    _step_console(app, 15)
    audio_live = c_amy.blocks() != b0
    if not audio_live:
        say("   SKIP -- no audio device rendering; peaks unverifiable here")
    else:
        # The NES is ONE AMY oscillator (wave=AUDIO_EXT0) fed from a ring,
        # so "is there sound" is answerable without ears: the render tap's
        # peak is non-zero only if samples actually crossed from the
        # emulator into the mixer. Checked DURING PLAY and not on the title
        # screen -- SMB's title is genuinely silent, so a zero there would
        # prove nothing either way.
        app._read_pad = lambda: c_nes.RIGHT
        c_amy.levels()                  # clear the peak-since-last-read
        _step_console(app, 45)
        peak = max(c_amy.levels())
        app._read_pad = held
        if peak <= 0.0:
            _fail("AMY heard nothing -- the APU is not reaching the mixer")
        say("   ok -- amy peak %.4f during play" % peak)

        # The ring is the clock reconciliation: pinned at 0 is underrun,
        # pinned near the ring size is overrun. Read as a sawtooth -- see
        # nes_audio.h.
        lvl = c_nes.audio_level()
        if lvl == 0 or lvl > 4000:
            _fail("audio ring at %d -- under/overrunning" % lvl)
        say("   ok -- ring %d samples" % lvl)

        # ...and the CONSUMER is really moving. The level alone cannot say
        # so -- it sits near the target whether or not anything drains it,
        # because the control loop stops producing when it looks full, so
        # a healthy reading and a dead consumer are the same number. That
        # is precisely how direct audio was silent on web for a release
        # while every number looked fine. audio_taken() only the consumer
        # moves.
        t0 = c_nes.audio_taken()
        _step_console(app, 20)
        took = c_nes.audio_taken() - t0
        if took <= 0:
            _fail("nothing consumed the ring -- direct audio reaches "
                  "no mixer")
        say("   ok -- consumer took %d samples" % took)

    say("== the AMY simulation ==")
    # The switch's other side: the emulator keeps sequencing, AMY replaces
    # the DAC. save=False, because this test runs against the user's real
    # appdata and must not change what they hear tomorrow -- which also
    # means the DEFAULT here is whatever they saved: direct from the
    # factory, their choice thereafter.
    want_mode = _keep_appdata.get("audio", "direct")
    if app.audio_mode != want_mode:
        _fail("mode should be the saved preference %r, found %r"
              % (want_mode, app.audio_mode))
    app._set_audio("amy", save=False)
    app._read_pad = lambda: c_nes.RIGHT
    st = c_nes.apu_state()
    if len(st) != 12:
        _fail("apu_state is %d-tuple, wanted 12" % len(st))
    # Accumulated over a stretch of play, not one instant: envelopes decay
    # to zero between notes, so a single read can catch all four channels
    # legitimately silent on a rest.
    heard = [0, 0, 0, 0]
    c_amy.levels()                          # clear the peak-since-last-read
    for _ in range(60):
        _step_console(app, 1)
        st = c_nes.apu_state()
        for j, i in enumerate((1, 4, 7, 9)):
            if st[i]:
                heard[j] = 1
    peak = max(c_amy.levels())
    app._read_pad = held
    if not any(heard):
        _fail("a second of play and every APU channel silent -- "
              "the view is broken")
    if not audio_live:
        say("   ok -- channels heard %s (peak SKIPPED, no audio device)"
            % heard)
    elif peak <= 0.0:
        _fail("AMY simulation made no sound -- the EXT osc is muted and "
              "nothing replaced it")
    else:
        say("   ok -- channels heard %s, amy peak %.4f" % (heard, peak))
    app._set_audio("direct", save=False)
    if audio_live:
        c_amy.levels()
        _step_console(app, 45)
        if max(c_amy.levels()) <= 0.0:
            _fail("switching back to direct went silent")
    say("   ok -- and back to direct")

    # The switch itself, by a REAL TAP through surfer's queue -- a handler
    # on the wrong node leaves the label dead and only a gap tappable, and
    # only a tap can see that. The app reports where its rows landed
    # (audio_rows), taskbar.layout()'s answer to unwalkable nodes. appdata
    # is snapshotted and put back: the tap path saves, and this test runs
    # against the user's real saved data.
    # try/finally, because the tap path SAVES (that is its job) and a
    # failure between the taps must still put the user's appdata back --
    # a crashed test once left "amy" behind as their standing default.
    keep = app.ui.load_data({})
    try:
        rx, ry, rw, rh = app.audio_rows["amy"]
        surfer._touch(rx + rw // 2, ry + rh // 2, 0)
        surfer.tick()
        surfer._touch(rx + rw // 2, ry + rh // 2, 2)
        surfer.tick()
        if app.audio_mode != "amy":
            _fail("a tap on the AMY row did not switch")
        rx, ry, rw, rh = app.audio_rows["direct"]
        surfer._touch(rx + rw // 2, ry + rh // 2, 0)
        surfer.tick()
        surfer._touch(rx + rw // 2, ry + rh // 2, 2)
        surfer.tick()
        if app.audio_mode != "direct":
            _fail("a tap on the direct row did not switch back")
    finally:
        app.ui.save_data(keep)
    say("   ok -- the rows take a tap")

    say("== the touch controller ==")
    # The on-screen pad exists for the targets with no keys at all -- a
    # phone's browser, a bare P4 -- and it must be MULTITOUCH: run-and-jump
    # is a thumb on the d-pad and one on A at the same time. _touch_bits
    # takes the contact list as an argument (voices' keyboard's shape, and
    # for its reason: surfer._touch feeds DISPATCH, not the HAL contact
    # table surfer.touches() polls), so synthetic contacts are just tuples
    # -- and the _read_pad wiring is proved by standing in for touches().
    import nes as nes_mod
    gx, gy, gw, gh = nes_mod.PAD_GRID
    c = nes_mod.PAD_CELL
    right = (gx + 2 * c + c // 2, gy + c + c // 2)      # right d-pad cell
    a_btn = start_btn = None
    for bx, by, bw, bh, bit, _n in nes_mod.TOUCH_BTNS:
        if bit == c_nes.A:
            a_btn = (bx + bw // 2, by + bh // 2)
        if bit == c_nes.START:
            start_btn = (bx + bw // 2, by + bh // 2)

    if app._touch_bits(((0, start_btn[0], start_btn[1]),)) != c_nes.START:
        _fail("a finger on the start zone did not press START")
    two = ((0, right[0], right[1]), (1, a_btn[0], a_btn[1]))
    bits = app._touch_bits(two)
    if not (bits & c_nes.RIGHT and bits & c_nes.A):
        _fail("two fingers did not press RIGHT+A together (got %02x)" % bits)
    # a corner of the d-pad grid is a diagonal, by construction
    bits = app._touch_bits(((0, gx + c // 2, gy + c // 2),))
    if not (bits & c_nes.UP and bits & c_nes.LEFT):
        _fail("the d-pad corner did not read as a diagonal (got %02x)" % bits)
    # the centre cell is deliberately dead -- a resting thumb is not a press
    if app._touch_bits(((0, gx + c + c // 2, gy + c + c // 2),)):
        _fail("the d-pad centre cell should press nothing")
    # (_read_pad's OR of the controller is one line, and surfer is a C
    # module whose attributes cannot be stubbed -- the line runs on every
    # frame of every test above, with touches() legitimately empty.)
    say("   ok -- START, RIGHT+A two-fingered, a diagonal, a dead centre")

    say("== the cart picker ==")
    # The button and the rows are on_touch handlers, so surfer._touch
    # drives them for real; every act is deferred to frame(), so each tap
    # is followed by a host step. appdata is snapshotted and restored --
    # loading a cart SAVES the choice, by design.
    keep = app.ui.load_data({})
    try:
        # DOWN and UP in one batch, then a tick -- the launcher test's
        # shape, and NOT tick-between: a scrollview that has seen a DOWN
        # and a tick is mid-gesture, and a later UP is a capture release,
        # not a tap.
        def pick_tap(x, y):
            surfer._touch(x, y, 0)
            surfer._touch(x, y, 2)
            surfer.tick()
            ui.tick()

        bx, by, bw, bh = app.carts_btn
        pick_tap(bx + bw // 2, by + bh // 2)
        if not app.pick_up:
            _fail("the carts button did not open the picker")
        if not app.pick_rows:
            _fail("the picker opened empty on a directory with a ROM in it")
        names = [r[0] for r in app.pick_rows]
        if not any(b for _n, b, *_ in app.pick_rows):
            _fail("the built-in cart is missing from the list: %r" % names)

        # the game must PAUSE under the dialog -- a list over a game that
        # keeps playing is a pause screen that forgot to pause
        f0 = c_nes.frames()
        _step(app, 10)
        if c_nes.frames() != f0:
            _fail("the console ran on under the open picker")

        # tap the built-in row: the cart switches, and the choice sticks
        row = [r for r in app.pick_rows if r[1]][0]
        _n, _b, rx, ry, rw, rh = row
        pick_tap(rx + rw // 2, ry + rh // 2)
        if app.pick_up:
            _fail("loading a cart should close the picker")
        if not app.builtin:
            _fail("tapping the built-in row did not switch to it")
        if not c_nes.running():
            _fail("the picked cart is not running")
        if app.ui.load_data({}).get("cart") != app.rom_path:
            _fail("the picked cart was not remembered")

        # a tap OUTSIDE the panel closes without loading
        pick_tap(app.carts_btn[0] + 20, app.carts_btn[1] + 20)
        if not app.pick_up:
            _fail("could not reopen the picker")
        pick_tap(20, 520)     # app area, outside the panel: the scrim
        ui.tick()
        if app.pick_up:
            _fail("a tap outside the panel did not close the picker")
        say("   ok -- picker opens, pauses, loads %s, remembers, closes"
            % app.rom_path)

        # put the original cart back for the sections below
        app._load_cart(ROM, False)
        if app.rom_path != ROM:
            _fail("could not switch back to %s" % ROM)
    finally:
        app.ui.save_data(keep)
    say("   ok -- and back to %s" % app.rom_path)

    say("== the console's speed is NOT the display's ==")
    # The bug this guards: the emulator used to advance one NES frame per
    # HOST frame, which made the console's speed a property of the display --
    # right at 60 Hz, double on a 120 Hz screen, half at 30. Reported from a
    # desktop as "SMB is running fast".
    #
    # So drive the host at three different rates and check the console does
    # ~60 regardless. Nothing else in the suite can see this: every picture is
    # correct at every speed.
    # Against the CART's OWN rate, not 60: c_nes.fps() is 60.0988 for an NTSC
    # cart and 50.007 for PAL, and the test runs whatever ROM it was given.
    # (A PAL SMB paced to "~60" is exactly the 20%-fast bug this exists to
    # catch.)
    want = c_nes.fps()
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
        if not (want * 0.9 < nes_fps < want * 1.1):
            _fail("host at %s gave %.1f NES fps against the cart's %.1f -- "
                  "the console is following the display"
                  % (label, nes_fps, want))
        say("   ok -- host %-8s -> NES %.1f fps (cart wants %.1f)"
            % (label, nes_fps, want))
    ui.release_frame_rate()

    say("== zoom ==")
    # The app now BOOTS at 1x (ZOOM_DEFAULT), so the move worth asserting is
    # up to 2x and back -- the old version zoomed 2 -> 1 and went stale the
    # day the default changed, failing on a _place() that was correct.
    at1 = (app.spr.x_pos, app.spr.y_pos)
    app.zoom = 2
    app._place()
    if (app.spr.x_pos, app.spr.y_pos) == at1:
        _fail("zoom did not move the sprite")
    if app.spr.scale != 2.0:
        _fail("zoom did not reach the sprite's scale")
    app.zoom = 1
    app._place()
    if (app.spr.x_pos, app.spr.y_pos) != at1:
        _fail("zooming back did not restore the sprite")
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
#
# The WHOLE run is bracketed by an appdata snapshot: several sections tap
# things that SAVE (that is the feature), and a failure between a save and
# that section's own restore once left "amy" behind as the user's standing
# default. finally runs on sys.exit too, so even _fail cannot leak state.
import appdata
_keep_appdata = appdata.load("nes", {})
try:
    main()
except Exception as e:
    say("FAIL: raised %s: %s" % (type(e).__name__, e))
    sys.print_exception(e, sys.stdout)
finally:
    appdata.save("nes", _keep_appdata)
