"""exclusive.py -- running an EXCLUSIVE APP (docs/exec_design.md).

    tulip.exclusive("demo")

An exclusive app is a C program that takes the whole machine until it
exits: no task bar, no other app, no compositor. `drivers/exec.c` runs
it on a thread of its own and `drivers/tulip_bios.h` is everything it
may call. This module is the MicroPython half, the part that is the
"system" the program asks things of:

  - THE TAKEOVER. The host loop is one Python call deep in here for as
    long as the program runs, so nothing else is called: every other
    app is suspended exactly as it is when it is in the background, by
    its frame not running. AMY is reset to a silent synth with every
    oscillator free, which is what the program is promised.
  - THE FRAME. The program draws a whole screen and calls present();
    that arrives here, where it is `surfer.direct_tick()` -- the flip,
    the wait for the panel, the window's event pump on a desktop --
    and then this frame's keys, pads and touches are written into the
    program's snapshot before it runs on.
  - THE RETURN. AMY is reset again, its own standing synths are put
    back, `synth.resync()` rebuilds every app's instruments and
    patterns from the registry (the path AMY's overload reset already
    uses), and the screen that was up is repainted.

THE PROGRAM DRAWS STRAIGHT INTO THE PANEL'S BUFFERS where surfer can
hand them over (`surfer.direct`, its direct mode): no compositor and no
copy, and a different buffer every frame, which is why a program must
read `b->fb` again after each present(). Where surfer cannot, the
program draws into an image behind a full-screen sprite instead and a
frame costs one screen copy; the program cannot tell which it got.

A PROGRAM THAT STOPS PRESENTING is not left with the machine. ctrl-Q
asks it to leave (should_exit() turns true); one that has not gone
`GRACE_MS` later, or that has presented nothing for `HUNG_MS`, is
stopped. On the device that is a task deleted. On a desktop a thread
running somebody's loop cannot safely be killed, so there the polite
stop is the only one and a program that never calls the BIOS again
keeps the window: say so rather than pretend.
"""

import time

import surfer

GRACE_MS = 1500          # between asking and stopping
HUNG_MS = 2000           # no present() for this long: start looking for ^Q
WAIT_MS = 100            # one wait for the program, so the polls keep turning
SHOT_MS = 1500           # photograph(): this long after its first frame
SHOT_FRAMES = 8          # ...and at least this many of them
SHOT_LIMIT_MS = 8000     # ...or give up on it
ICON_MAX = 64 * 1024     # tools/mktx.py refuses a bigger one

# what a reset to "a silent synth, every oscillator free" is: amy's own
# overload reset, by number, since `amy` names them and this module must
# not care whether the package is importable
_RESET = 131072 | 8192 | 4096    # RESET_ALL_NOTES | RESET_ALL_OSCS | RESET_SEQUENCER

_KEYS = None             # surfer.KEY_* -> TULIP_KEY_*, built on first use
_PADS = None             # (surfer mask, in dpad?, TULIP_PAD_*)


def _maps():
    global _KEYS, _PADS
    if _KEYS is not None:
        return
    base = 0x110000
    names = ("LEFT", "RIGHT", "UP", "DOWN", "PGUP", "PGDN", "HOME", "END",
             "BACKSPACE", "DELETE", "ENTER", "ESC")
    _KEYS = {}
    for i, n in enumerate(names):
        k = getattr(surfer, "KEY_" + n, None)
        if k is not None:
            _KEYS[k] = base + i
    _PADS = []
    for i, n in enumerate(("UP", "DOWN", "LEFT", "RIGHT")):
        _PADS.append((getattr(surfer, "DPAD_" + n), True, 1 << i))
    for i, n in enumerate(("A", "B", "X", "Y", "L", "R", "START", "SELECT")):
        _PADS.append((getattr(surfer, "BTN_" + n), False, 0x10 << i))


def supported():
    """Can this build run one at all? Every build runs a .tx file now:
    the device natively, the rest through drivers/exec_rv.h."""
    try:
        import c_exec
    except ImportError:
        return False
    return c_exec.supported()


def programs():
    """The programs compiled into this build."""
    import c_exec
    return c_exec.programs()


def _input(c_exec, pads, state, scale=1):
    """This frame's input into the program's snapshot. Only ever called
    while the program is blocked in present(). Returns True on ctrl-Q."""
    quit_ = False
    for ev in surfer.keys():
        kind, text = ev[0], ev[1]
        shift = ev[2] if len(ev) > 2 else False
        ctrl = ev[3] if len(ev) > 3 else False
        mods = (1 if shift else 0) | (2 if ctrl else 0)
        if kind == surfer.KEY_TEXT:
            if text == "\x11":               # ctrl-Q, the machine's quit key
                quit_ = True
                continue
            for ch in text:
                c_exec.key(ord(ch), mods)
        else:
            code = _KEYS.get(kind)
            if code is not None:
                c_exec.key(code, mods)
    for i, p in enumerate(pads):
        d, b = p.dpad, p.buttons
        bits = 0
        if d or b:
            for mask, is_dpad, out in _PADS:
                if (d if is_dpad else b) & mask:
                    bits |= out
        sticks = (int(p.lx * 32767), int(p.ly * 32767),
                  int(p.rx * 32767), int(p.ry * 32767))
        cur = (bits,) + sticks
        if state[i] != cur:                  # a resting pad costs nothing
            state[i] = cur
            c_exec.pad(i, bits, sticks[0], sticks[1], sticks[2], sticks[3])
    t = surfer.touches()
    if scale > 1:                # fingers are in the program's own pixels
        t = tuple((i, x // scale, y // scale) for (i, x, y) in t)
    c_exec.touches(t)
    return quit_


def _program(name):
    """What c_exec.start() takes for `name`: the name itself when it is
    one compiled in, the bytes of the file when it is a .tx."""
    import c_exec
    if not name.endswith(".tx"):
        if name in c_exec.programs():
            return name
        name = name + ".tx"
    try:
        with open(name, "rb") as f:
            data = f.read()
    except OSError:
        raise OSError("no program called %s" % name)
    import binascii
    if len(data) < 32 or data[:4] != b"TTX1":
        raise ValueError("%s is not a .tx file" % name)
    want = int.from_bytes(data[28:32], "little")
    if binascii.crc32(data[32:]) & 0xffffffff != want:
        raise ValueError("%s is damaged (checksum)" % name)
    return data


def icon(path):
    """The PNG a .tx carries as its icon, or None.

    `tools/mktx.py --icon` links it into the program as data and puts
    where it is in the header: flags bits 8 and up, in words from the
    start of the image, 0 for none. It is inside the program rather than
    after it because the loader refuses a file with anything extra on
    the end, and this way a Tulip from before icons still runs it.

    Read from the file piece by piece: the launcher asks this of every
    .tx it lists, and a program can be megabytes on a slow card."""
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if len(head) < 32 or head[:4] != b"TTX1":
                return None
            size = int.from_bytes(head[8:12], "little")
            at = (int.from_bytes(head[24:28], "little") >> 8) * 4
            if not at or at + 8 > size:
                return None
            f.seek(32 + at)
            sig = f.read(8)
            if sig != b"\x89PNG\r\n\x1a\n":
                return None
            # a PNG says where it ends: walk its chunks to IEND
            out = [sig]
            left = min(size - at, ICON_MAX) - 8
            while left >= 12:
                h = f.read(8)
                n = int.from_bytes(h[:4], "big") + 4     # data and CRC
                left -= 8 + n
                if len(h) < 8 or left < 0:
                    return None
                out.append(h)
                out.append(f.read(n))
                if h[4:] == b"IEND":
                    return b"".join(out)
    except OSError:
        pass
    return None


def photograph(name, polls=None):
    """Run a program just long enough for a picture of it, end it, and
    return the picture as PNG bytes -- None if it never drew.

    It is a real run: the program has the screen, and is heard, for
    about a second and a half. What is waited for is SHOT_MS after its
    FIRST frame rather than after the start, since loading is not
    drawing, and SHOT_FRAMES of them, so a slow program has got past
    whatever it shows first. One that has not drawn by SHOT_LIMIT_MS is
    ended without.

    A program that asked for a smaller screen (TULIP_TX_SCALE) is
    pictured at the size it draws, not enlarged."""
    got = []
    st = {"t0": time.ticks_ms(), "first": None, "n": 0}

    def watch(shown, img):
        now = time.ticks_ms()
        if shown:
            st["n"] += 1
            if st["first"] is None:
                st["first"] = now
        late = time.ticks_diff(now, st["t0"]) > SHOT_LIMIT_MS
        if shown and ((st["n"] >= SHOT_FRAMES
                       and time.ticks_diff(now, st["first"]) >= SHOT_MS)
                      or (late and st["n"] >= 4)):
            if img is not None:
                got.append(surfer.write_png(img))
            else:
                full = surfer.fb_image()
                try:
                    got.append(surfer.write_png(full))
                finally:
                    full.destroy()
            return True
        return late

    out = [None]
    for _ in _session(name, polls, False, None, WAIT_MS, out, watch):
        pass
    return got[0] if got else None


def run(name="demo", polls=None, psram=False, scale=None):
    """Run the exclusive app `name` and return its exit code. Blocks
    until the program has gone; `_session` is what it does."""
    out = [None]
    for _ in _session(name, polls, psram, scale, WAIT_MS, out):
        pass
    return out[0]


# ---- a frame at a time, for a host that cannot block ------------------
#
# A browser owns the frame loop: Python is called once a frame and must
# return, so run() above -- one call that lasts as long as the program --
# would freeze the tab. There the host calls begin() and then pump()
# from each of its frames instead of doing its own work. It is the same
# session, stepped from outside: an interpreted .tx has no thread, so
# "wait for the program" IS the program running, a slice at a time.
_live = None
PUMP_MS = 12                 # of interpreting per host frame, at most


def live():
    """Is a program running under begin()?"""
    return _live is not None


def begin(name="demo", polls=None, psram=False, scale=None, done=None):
    """Start `name` and return at once. The host must call pump() every
    frame until live() is False. `done(code)` is called at the end."""
    global _live
    if _live is not None:
        raise OSError("an exclusive app is already running")
    out = [None]
    gen = _session(name, polls, psram, scale, 4, out)
    req = next(gen)          # set up, started: raises here if it cannot
    _live = (gen, out, done, req)


def pump():
    """One host frame's worth: run the program until it has shown a
    frame, or PUMP_MS is up. False once it has ended."""
    global _live
    if _live is None:
        return False
    import c_exec
    gen, out, done, _req = _live
    t0 = time.ticks_ms()
    try:
        while True:
            req = next(gen)
            if req == c_exec.PRESENT:
                break
            if time.ticks_diff(time.ticks_ms(), t0) >= PUMP_MS:
                break
    except StopIteration:
        _live = None
        if done is not None:
            done(out[0])
        return False
    except BaseException:
        _live = None
        raise
    return True


def stop():
    """End a begin()-started program now."""
    global _live
    if _live is not None:
        gen = _live[0]
        _live = None
        gen.close()


def _session(name, polls, psram, scale, wait_ms, out, watch=None):
    """The whole life of one run, as a generator: it yields what the
    program last asked for, once per turn of the service loop, and
    leaves the exit code in out[0]. run() drains it in one call; pump()
    takes a few turns a frame.

    `name` is a program compiled into this build (`programs()`) or a
    .tx file built by tools/mktx.py. `psram=True` loads a file into
    PSRAM even when it would fit internal RAM, which is how running
    code from PSRAM gets tested.

    `scale` None is what the program asked for itself (TULIP_TX_SCALE
    in its source, kept in the .tx header), and a number overrides that.
    `scale` above 1 gives the program a screen that many times smaller
    each way, which the display hardware enlarges to fill the panel:
    `scale=2` is a quarter of the pixels to draw. The program draws into
    a small image and the scaler enlarges it straight into the panel's
    buffer, one hardware pass a frame.

    `polls` is a callable the host loop gives so the machine's own
    housekeeping (the radio, Bluetooth, MIDI) keeps turning while the
    program has the screen. Blocks until the program has gone and the
    machine is back as it was.

    `watch(shown, img)` is photograph()'s: called after each frame has
    been shown, and with shown=False on a turn that brought none. True
    ends the program, as ctrl-Q does. AFTER the frame, because on the
    board reading the panel's buffer drops whatever the CPU has not
    written back yet; once a frame is shown, the buffer on offer is one
    from a frame or two earlier, whole and in memory."""
    import c_exec
    if not c_exec.supported():
        raise OSError("exclusive apps do not run on this build yet")
    try:
        import synth
    except ImportError:
        synth = None
    try:
        import ui
        W, H = ui.W, ui.H
    except ImportError:
        ui = None
        W, H = surfer.screen().w, surfer.screen().h
    _maps()
    program = _program(name)
    import txcalls
    # a picture run (watch) must not write to a board nobody is playing on
    calls = txcalls.Calls(name if isinstance(program, str)
                          or name.endswith(".tx") else name + ".tx",
                          offline=watch is not None)

    img = spr = None
    direct = False
    send = synth.amy.send if synth is not None else None
    lines = []
    code = None
    # MIDI IN STOPS PLAYING AMY while the program has it. The reset just
    # below forgets the synths a keyboard would play, and a note for a
    # synth that is not there is a line printed from the audio path --
    # on the device, a dropout. Put back as found on the way out.
    try:
        import midi
        ports = [(p, midi.to_synth(p)) for p in (midi.TRS, midi.USB,
                                                 midi.LOCAL, midi.BLE)]
        for p, _on in ports:
            midi.to_synth(p, False)
        midi.hold(True)
    except Exception:
        midi, ports = None, []
    # A sound file waits where it is until the program has gone.
    try:
        import audiofile
        audiofile.hold(True)
    except ImportError:
        audiofile = None
    # A picture run (watch) reaches no instrument and no rack.
    mask = midi.port_mask() if midi is not None and watch is None else 0
    c_exec.jacks(mask, watch is None)
    try:
        if send is not None:
            send(reset=_RESET)
        # Drop what was typed to get here (the Enter of the prompt, the
        # tap on the launcher): it is not the program's.
        surfer.tick()
        surfer.keys()

        # WHERE IT DRAWS: the panel's own buffers when surfer can hand
        # them over (direct mode), which costs a frame no copy at all;
        # otherwise an image behind a sprite, which costs one.
        if scale is None:
            # the program's own wish, out of the file's header
            scale = 1
            if not isinstance(program, str) and len(program) >= 28:
                scale = program[24]
        scale = min(8, max(1, int(scale)))
        direct = hasattr(surfer, "direct") and surfer.direct(True)
        if direct and scale == 1:
            target = (W, H)
        elif direct:
            # a small image the scaler enlarges straight into the
            # panel's buffer: no compositor, one hardware pass a frame
            img = surfer.image_new(W // scale, H // scale, 0)
            target = img
        else:
            img = surfer.image_new(W // scale, H // scale, 0)
            spr = surfer.sprite(img, 0, 0)
            if scale > 1:
                spr.scale = scale
            surfer.screen().add(spr)
            target = img

        pads = [surfer.pad(i) for i in range(4)]
        state = [None] * 4
        asked = None             # when ctrl-Q was pressed
        last = time.ticks_ms()   # the last present()
        c_exec.start(program, target, 2 if psram else 0)
        program = None           # the driver has its own copy
        yield 0                  # started: begin() returns here
        while True:
            req = c_exec.wait(wait_ms)
            now = time.ticks_ms()
            if req == c_exec.EXIT:
                break
            if req == c_exec.PRESENT:
                if direct and img is not None:
                    alive = surfer.direct_tick(img)
                elif direct:
                    alive = surfer.direct_tick()
                    c_exec.frame()           # its next buffer
                else:
                    img.flush()
                    spr.damage()
                    alive = surfer.tick()
                if not alive:                # the window was closed
                    asked = asked or now
                    c_exec.ask_exit()
                if _input(c_exec, pads, state, scale) and asked is None:
                    asked = now
                    c_exec.ask_exit()
                if watch is not None and asked is None and watch(True, img):
                    asked = time.ticks_ms()
                    c_exec.ask_exit()
                last = now
                c_exec.ack()
                calls.flush()
            elif req == c_exec.CALL:
                c_exec.reply(calls.answer(*c_exec.call()))
            elif req == c_exec.LOG:
                lines.append(c_exec.text())
                c_exec.ack()
            elif time.ticks_diff(now, last) > HUNG_MS:
                # It has stopped presenting. Nobody is reading the keys,
                # so read them here, for the one that means "get me out".
                surfer.tick()
                for ev in surfer.keys():
                    if ev[0] == surfer.KEY_TEXT and ev[1] == "\x11":
                        asked = asked or now
                        c_exec.ask_exit()
            if (watch is not None and asked is None
                    and req != c_exec.PRESENT and watch(False, img)):
                asked = now
                c_exec.ask_exit()
            if polls is not None:
                polls()
            if midi is not None and watch is None \
                    and mask != midi.port_mask():
                mask = midi.port_mask()      # Bluetooth came, or went
                c_exec.jacks(mask, True)
            calls.pump()
            if asked is not None and time.ticks_diff(now, asked) > GRACE_MS:
                if c_exec.kill():
                    lines.append("%s: stopped" % name)
                    break
                if time.ticks_diff(now, asked) > 4 * GRACE_MS:
                    asked = now          # still there; say so once a while
                    print("exclusive: %s is not answering" % name)
            yield req
    except BaseException:
        # ^C at the terminal, or anything of ours going wrong: the
        # program must not be left running under a machine that thinks
        # it has gone.
        deadline = time.ticks_add(time.ticks_ms(), 3000)
        while not c_exec.kill():
            c_exec.wait(20)
            if time.ticks_diff(time.ticks_ms(), deadline) > 0:
                break
        raise
    finally:
        if not c_exec.running():
            code = c_exec.finish()
        if midi is not None:
            for ch, n in c_exec.midi_held():     # on somebody else's synth
                midi.send(bytes((0x80 | ch, n, 0)))
            midi.hold(False)
        # the sound first, so nothing the program left ringing outlasts it
        if send is not None:
            send(reset=_RESET)
            c_exec.amy_defaults()
            try:
                synth.resync()
            except Exception as e:
                print("exclusive: sound not restored:", e)
        if audiofile is not None:
            audiofile.hold(False)
        for p, on in ports:
            midi.to_synth(p, on)
        if direct:
            surfer.direct(False)         # damages the whole screen
        if spr is not None:
            # sprites before images: a sprite that outlives its image
            # draws freed memory (art.py's rule)
            spr.destroy()
        if img is not None and not c_exec.running():
            img.destroy()                # never under a live program
        surfer.keys()                    # nothing typed in there is ours
        calls.flush()
        for s in lines + calls.last_words():
            print(s)
        out[0] = code
