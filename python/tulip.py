# Tulip 2 — the on-screen environment that boots on the device. For now
# this is a copy of surfer's repl.py (the REPL/UIScreen primitive) with a
# Tulip 2 welcome; the application layer grows here on top of surfer.
#
# Boots on the panel; `import tulip` at the raw REPL comes back to it.
import io
import sys
import time

import surfer

import clock
import midi
import net
import task
import audiofile
import wifi
import bt
import ui
try:
    import usbdisk          # the USB gadget's disks; device builds only
except ImportError:
    usbdisk = None
try:
    from c_usb import video_tick as usb_video   # ...and its camera's shutter
except ImportError:
    usb_video = None
try:
    from c_panel import mouse as _mouse         # a USB mouse's pointer, device only
except ImportError:
    _mouse = None

# FROM ui.py, NEVER A SECOND COPY. These two numbers were written down
# here as well, and a screen size held in two places is one that drifts:
# swapping the panel moved ui.W/ui.H and left this at 1024x600, so
# surfer.init() was still told the old screen while the framebuffer was
# the new one — which is not a layout bug but a heap smash (see the note
# in ui.py). It is the same reason the fonts below come from there.
W, H = ui.W, ui.H

# tulip2's fonts live in ui.py — one place, since every app draws with
# them (see the note there on why the AA ramp is usable now). The console
# needs a monospace face: a textgrid sizes its cell from 'M' and surfer
# refuses a proportional one.
CONSOLE_FONT = ui.FONT_MONO      # the boot default; prefs may replace it
# The console's ground: gamma9001's unselected-beat purple, so the REPL
# sits in the app palette instead of on black. Text stays white — this is
# dark enough (#241a3e) to keep a 1-bit terminal face crisp against it.
CONSOLE_BG = surfer.rgb(36, 26, 62)
SCROLLBACK = (10, 4, 2)   # screens of console history to try, most first
# A visible scrollbar on the console, OFF by default. surfer never adds
# one — a scrollbar is opt-in, four explicit lines — and a full-height bar
# over a fast-scrolled grid is the most expensive shape there is: it is
# repainted every frame its thumb moves, and a stretched 9-patch costs one
# hal op per source tile. Measured on the P4X against gamma9001's rows,
# which had the same arrangement: 43-67 ms/frame with the bar, 4.8-7.8
# without. The scrollback itself is untouched — dragging the TEXT still
# scrolls it and typing still snaps to the bottom; the bar was only the
# hint that history was there. Turn it on if you want that hint back.
CONSOLE_SCROLLBAR = False
FONT_SMALL = ui.FONT_SMALL
FONT_BIG = ui.FONT_BIG


def _fix_amy_path():
    """Make `import amy` find amy's Python PACKAGE, not the submodule.

    MicroPython puts the main script's directory at sys.path[0], and on
    the desktop that is the repo root — which holds the amy submodule as
    a plain directory. `import amy` finds THAT first and gets an empty
    namespace package: it imports fine, `amy.send` and `amy.PCM` don't
    exist, and an app dies at its first note. Half-built UI, no obvious
    cause. So hoist whichever path entry actually holds amy/__init__.py.

    A no-op on device (the manifest freezes the package) and whenever the
    right entry is already first.
    """
    import os
    for p in list(sys.path):
        try:
            os.stat(p + "/amy/__init__.py")
        except OSError:
            continue                 # no package here — keep looking
        if sys.path[0] != p:
            sys.path.remove(p)
            sys.path.insert(0, p)
        return


_fix_amy_path()

# Apps that need per-frame work (playback, animation) set this to a
# callable instead of running their own loop — on web a blocking loop
# inside an exec freezes the tab. Called once per frame after the REPL;
# return False to unhook.
app_frame = None


class UIScreen:
    """Holds the live UI objects, tulipcc-style. add() parents anything
    (widget or node) into this screen's group; the group detaches whole
    for app switching."""

    def __init__(self):
        self.elements = []
        self.group = surfer.group(0, 0)
        surfer.screen().add(self.group)

    def add(self, el, x=None, y=None):
        if x is not None:
            el.x_pos = x
        if y is not None:
            el.y_pos = y
        self.group.add(el)
        self.elements.append(el)
        return el

    def remove(self, el):
        el.detach()
        if el in self.elements:
            self.elements.remove(el)

    def hide(self):
        self.group.detach()

    def present(self):
        surfer.screen().add(self.group)


class Console:
    """A terminal-lite on a textgrid: sequential write() with wrap and
    scroll, plus an edited input line with an inverse-video cursor."""

    def __init__(self, cols, rows, font=None, x=0, y=0, parent=None):
        # read at CALL time, not import: the user's settings land in
        # ui.FONT_* during boot, after this module was imported
        font = font or ui.FONT_MONO
        self.parent = parent
        self.cols, self.rows = cols, rows
        self.fg = surfer.rgb(255, 255, 255)   # white on purple — BigBlue terminal
        self.bg = CONSOLE_BG
        # THE PAPER UNDER THE GRID. The grid is whole cells, so it stops
        # short of the task bar by whatever APP_H leaves after the last
        # row -- 16 px on the Tab5 -- and that strip showed the screen's
        # black, a dark band that read as part of the bar. A rect in the
        # console's own colour fills it; the grid is opaque, so the rect
        # costs only the strip it shows.
        self.paper = surfer.rect(x, y, W - x, ui.APP_H - y, self.bg)
        (parent or surfer.screen()).add(self.paper)
        self.grid = surfer.textgrid(cols, rows, self.fg, self.bg, font)
        # which characters this face draws two cells wide — see write()
        import vt
        self._wide = vt.wide_set(surfer.font(font))
        # Scrollback: drag the console to look back at what scrolled off.
        # Any write snaps to the bottom, so typing brings you back. The
        # visible bar is off by default now — see CONSOLE_SCROLLBAR.
        #
        # Ten screens is ~500 KB of cells at 128x50. That is a plain
        # calloc, and on the P4 it lands in PSRAM: IDF's SPIRAM_USE choice
        # defaults to SPIRAM_USE_MALLOC (nothing has to enable it), and
        # SPIRAM_MALLOC_ALWAYSINTERNAL defaults to 16 KB, so an allocation
        # this size prefers external RAM. The ladder is belt-and-braces
        # for a full heap, not an expected fallback; 0 means the console
        # behaves exactly as it did before.
        self.scrollback = 0
        for mult in SCROLLBACK:
            if self.grid.scrollback(mult):
                self.scrollback = mult
                break
        self.grid.x_pos = x
        self.grid.y_pos = y
        (parent or surfer.screen()).add(self.grid)
        self.bar = None
        if CONSOLE_SCROLLBAR and self.scrollback:
            self.bar = surfer.scrollbar(W - 10, 0, ui.APP_H)
            (parent or surfer.screen()).add(self.bar)
            self.bar.callback = self._bar_moved
            self._synced = (-1, -1)
        self.row = 0
        self.col = 0
        # THE SERIAL MIRROR — tulip4's other half. Off until boot turns
        # it on (device only): everything this console draws goes back
        # out sys.stdout too, so a serial terminal shows the session —
        # the prompt, the echo of keys typed on the USB keyboard, and
        # every result — while _Stdin carries the other direction. Off
        # on the desktop on purpose: make test reads stdout, and the
        # explicit stdout prints (banner, tracebacks) are that
        # contract's own mirror there.
        self.mirror = False


    def set_colors(self, fg, bg):
        """Recolour the text and its paper together."""
        self.fg, self.bg = fg, bg
        self.grid.set_colors(fg, bg)
        self.paper.set_color(bg)

    def _mir(self, s):
        if self.mirror:
            try:
                sys.stdout.write(s)
            except Exception:      # noqa: BLE001 — a mirror may not throw
                self.mirror = False

    def present(self):
        """Bring the console back to the front — grid AND bar, in that
        order. Re-adding only the grid buries the bar underneath it,
        which is what made the scrollbar invisible after every ^C."""
        into = self.parent or surfer.screen()
        self.grid.detach()
        into.add(self.grid)
        if self.bar is not None:
            self.bar.detach()
            into.add(self.bar)

    def _bar_moved(self, pos):
        """Bar dragged: pos counts from the top, the grid's view counts
        rows back from live, so they are mirror images of each other."""
        self.grid.view(self.grid.history() - int(pos))

    def sync_bar(self):
        """Once a frame: publish the grid's model to the bar. Cheap enough
        to poll, and it catches every way the view can move — typing,
        printing, or a drag on the text itself."""
        if self.bar is None:
            return
        hist, view = self.grid.history(), self.grid.view()
        if (hist, view) == self._synced:
            return
        self._synced = (hist, view)
        self.bar.set_range(hist + self.rows, self.rows, hist - view)

    def _newline(self):
        self.col = 0
        if self.row >= self.rows - 1:
            self.grid.grid_scroll(1)
        else:
            self.row += 1

    def write(self, s):
        """Text to the console, a RUN at a time.

        `grid.set_cells` writes a whole same-coloured run in one call
        instead of one call per character — measured 4.2x on the raw
        writes (2244 cells, 19 ms to 4.5 on the P4X). The console is the
        right place for it precisely because it keeps NO shadow: it
        writes and forgets, so the whole loop moves into C. The editor's
        terminal cannot use it for exactly that reason — see vt.py's
        _span, where a batched write measured slower because the shadow
        still has to be recorded on this side."""
        self._mir(s.replace("\n", "\r\n"))
        i, n = 0, len(s)
        wide = self._wide
        while i < n:
            if s[i] == "\n":
                self._newline()
                i += 1
                continue
            if self.col >= self.cols:
                self._newline()
            # AN EMOJI OWNS TWO CELLS AND set_cells DOES NOT KNOW IT —
            # that advance is set_row's business, deliberately, because a
            # caller of set_cells is keeping its own columns and a hidden
            # extra step would desync it (surfer's textgrid.c says so).
            # This console IS such a caller, so it counts the cells
            # itself: files.py's rule, and the gap CLAUDE.md used to
            # record as "the console is still not emoji-aware".
            if s[i] in wide:
                if self.col >= self.cols - 1:   # needs two: wrap early
                    self._newline()
                self.grid.set_cells(self.col, self.row, s[i],
                                    self.fg, self.bg)
                # blank the covered cell for set_row's reason: the paint
                # loop skips a cell owned by the wide glyph to its left,
                # so anything left there is invisible until the glyph
                # becomes something narrow and it appears from nowhere
                self.grid.set_cells(self.col + 1, self.row, " ",
                                    self.fg, self.bg)
                self.col += 2
                i += 1
                continue
            # up to the next newline, the right margin, or the next wide
            # glyph, whichever comes first
            room = self.cols - self.col
            j = i
            while (j < n and s[j] != "\n" and (j - i) < room
                   and s[j] not in wide):
                j += 1
            run = s[i:j]
            self.grid.set_cells(self.col, self.row, run, self.fg, self.bg)
            self.col += len(run)
            i = j

    def show_input(self, prompt, line, cursor):
        text = prompt + line
        self.grid.set_row(self.row, text)
        ccol = len(prompt) + cursor
        if ccol < self.cols:
            under = text[ccol] if ccol < len(text) else " "
            self.grid.set_cell(ccol, self.row, under, self.bg, self.fg)
        # the serial side renders the edited line the terminal way:
        # rewrite it in place, then park the cursor where the grid's is
        self._mir("\r\x1b[K" + text + "\r\x1b[%dC" % ccol
                  if ccol else "\r\x1b[K" + text + "\r")

    def clear(self):
        """Blank the console. `clear` at the prompt goes through _Clear."""
        self._mir("\x1b[2J\x1b[H")
        blank = " " * self.cols
        for r in range(self.rows):
            self.grid.set_row(r, blank)
        self.row = 0
        self.col = 0

    def commit_input(self, prompt, line):
        self.grid.set_row(self.row, prompt + line)
        self._mir("\r\x1b[K" + prompt + line + "\r\n")
        self._newline()


class _Clear:
    """`clear` bare at the prompt — upysh's idiom: __repr__ does the work
    and returns "", so evaluating the name is the command."""

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.c.clear()
        return ""

    def __call__(self):
        self.c.clear()


def reboot():
    """Hard-reset the machine. The API; `reboot` at the prompt and the
    settings app's button are both this.

    Does NOT return when it works. When it cannot — a build whose
    `machine` has no reset — it returns a string saying why, so a caller
    can put that wherever it shows text rather than this having to know
    about consoles."""
    # Web keeps its files in IndexedDB until told; a no-op elsewhere, but
    # a reboot is exactly the moment an unflushed write is lost.
    try:
        import fs
        fs.sync()
    except ImportError:
        pass
    # Guarded on machine.reset rather than on the platform name: the unix
    # port builds `machine` too (MICROPY_PY_MACHINE) but gives it no
    # reset, so asking the attribute is the portable question.
    try:
        import machine
        reset = getattr(machine, "reset", None)
    except ImportError:
        reset = None
    if reset is None:
        # WEB: THE PAGE IS THE MACHINE, so restarting it is a reload —
        # which is a real reboot here, not an approximation of one: the
        # wasm is re-instantiated, every C static goes with it and the
        # filesystem comes back from IndexedDB exactly as a device comes
        # back from flash.
        #
        # c_fs.reload rather than `import js; js.location.reload()`,
        # because syncfs is ASYNCHRONOUS: a reload issued from here races
        # the flush above and loses whatever was just saved. The driver
        # reloads from inside the sync callback instead. Guarded on the
        # attribute, the same way machine.reset is — an older web build
        # has c_fs without it.
        try:
            import c_fs
            web_reload = getattr(c_fs, "reload", None)
        except ImportError:
            web_reload = None
        if web_reload is not None:
            web_reload()             # does not return; the page goes away
            return None
        # iOS: A FRESH VM IS THE REBOOT. c_ios.reboot raises SystemExit,
        # the machine unwinds out of `import tulip`, and the host loop
        # in ios/main_ios.c starts another one — which re-imports every
        # module, so every layout number is computed again from whatever
        # the phone's orientation now is. See c_ios.reboot.
        try:
            import c_ios
            ios_reboot = getattr(c_ios, "reboot", None)
        except ImportError:
            ios_reboot = None
        if ios_reboot is not None:
            ios_reboot()             # does not return
            return None
        return "not on this build - close the window instead"
    reset()                          # does not return
    return None                      # unreachable; keeps the shape honest


class _UsbShare:
    """`share` / `unshare`, bare at the prompt -- reboot's idiom -- and
    `share_sd` / `unshare_sd`, the same two words by their older names.
    The SD card is the only disk: the flash drawer is LittleFS so it
    survives a crash, and no computer mounts that (python/usbdisk.py).
    What a refusal says is what usbdisk raises, since the reasons -- no
    card, the disk switched off on the port -- are the ones worth
    reading."""

    def __init__(self, console, on, word):
        self.c = console
        self.on = on
        self.word = word

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self):
        shared = usbdisk.shared()
        try:
            if self.on:
                if shared:
                    self.c.write("the sd card is already on the computer\n")
                    return
                usbdisk.share()
                self.c.write("the sd card is on the computer now, and "
                             "read-only here until you eject it there or "
                             "`unshare`\n")
            else:
                if not shared:
                    self.c.write("the sd card wasn't shared\n")
                    return
                usbdisk.unshare()
                self.c.write("the sd card is back\n")
        except Exception as e:      # noqa: BLE001 -- the reason is the answer
            self.c.write("%s: %s\n" % (self.word, e))


class _FormatSD:
    """`format_sd` bare says what it would do; `format_sd("erase")` does
    it. The word is the confirmation: a bare word at this prompt acts,
    and this is the one that must not."""

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, what=None):
        import sd
        on, pct, _ = sd.format_state()
        if on:
            self.c.write("formatting: %d%%\n" % pct)
            return
        if what != "erase":
            self.c.write("this erases EVERYTHING on the SD card. to do it:\n"
                         '  format_sd("erase")\n')
            return

        def done(err):
            self.c.write("format_sd: %s\n" % err if err
                         else "the sd card is blank now, and mounted at /sd\n")
        try:
            sd.format(done)
            self.c.write("formatting the sd card. leave it in the slot.\n")
        except Exception as e:      # noqa: BLE001 -- the reason is the answer
            self.c.write("format_sd: %s\n" % e)


class _Reboot:
    """`reboot` bare at the prompt — the same idiom as `clear`.

    This is a HARD reset, and on device it is a different thing from
    Ctrl-D. A soft reset throws away every Python object but leaves the
    machine as the last session set it up: AMY still sounding whatever it
    was last told, the panel and USB host still running, the C scene still
    holding nodes. That asymmetry is why synth.reset() has to run at boot
    (see below). `reboot` skips all of it and comes up from the bootloader.

    All it adds over `tulip.reboot()` is the bare-name idiom and somewhere
    to print the answer when the machine cannot be reset — desktop and web
    say so instead of failing with an AttributeError at the prompt.
    """

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self):
        msg = reboot()
        if msg:
            self.c.write("reboot: %s\n" % msg)


class _Friend:
    """`friend` bare at the prompt — upysh's idiom, chosen here because
    it is the shape the thing being imitated has: you cd somewhere and
    type one word.

        friend            here
        friend("apps")    ...there, cd'ing on the way

    `cd` and then start, rather than passing the path into the app,
    because that is what typing `claude` in a terminal means and because
    the machine has one working directory: an assistant looking at a tree
    the shell is not standing in would be the confusing half of the
    trick. The app takes the cwd when it is built and keeps it for the
    session, so it says where it is even after you have moved on.

    friend is MULTI (`ui.App(multi=True)`), so `friend` with a session
    already up starts ANOTHER one — which is also what typing `claude`
    in a second terminal means, and each session's task-bar slot names
    the folder it is working in. The one that was up keeps everything
    it had; ^Tab and the bar are the way back to it.

    Not an `import friend` here: apps/ is on the path, so importing it to
    reach a launcher would RUN the app at boot. ui.start does the import
    at the moment somebody asks for it."""

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, path=None):
        if path is not None:
            import os
            try:
                os.chdir(path)
            except OSError as e:
                self.c.write("friend: %s: %s\n" % (path, e))
                return
        try:
            ui.start("friend")
        except ImportError:
            self.c.write("friend: not in this build\n")


class _Stdin:
    """The terminal that launched `make run` is a SECOND KEYBOARD.

    Type or paste into it and the characters arrive as ordinary key
    events, so they land wherever a keystroke would have: the prompt,
    friend's box, the editor. That is the whole feature, and it is worth
    it for one thing the SDL window cannot do — **paste**. There is no
    clipboard here (that is SDL's, and a surfer question), but the
    terminal already has one, and a machine you can paste a paragraph
    into is a different machine to test with.

    **IT GOES INTO THE KEY QUEUE, NOT INTO THE REPL.** Input belongs to
    the app on screen — that is the rule the key queue exists to keep —
    so typing here has to mean exactly what typing at the window means,
    or the terminal would be a back door that only ever reached the
    prompt. Paste into friend, and it goes into friend.

    **AND IT HAS TO BE METERED, because that queue is 64 deep and DROPS
    SILENTLY WHEN FULL** ("typing outran the reader", surfer's keys.c).
    A key event also carries `char utf8[8]`, so a pasted line cannot
    ride in one of them however much you would like it to. Shovelling a
    500-character paste in at once therefore delivers about 64 of it,
    with no error anywhere and no way to tell which end was lost. So
    stdin is drained into a buffer of our own — the kernel's pipe buffer
    is not somewhere to leave data either — and `PER_FRAME` events go in
    per tick. A sentence lands in a few frames; a very long paste types
    itself in visibly, which is the honest thing for it to look like.

    **THE DEVICE GETS IT TOO NOW — the serial terminal is tulip4's
    second keyboard again.** This used to be desktop-only, on the
    argument that on the device `sys.stdin` is the serial console
    MicroPython's own REPL reads, and taking it here would take away
    the one way in when the panel is not working. That argument is
    answered by the machinery around it: while tulip's loop runs there
    IS no serial prompt (the REPL is blocked inside `import tulip`), so
    nothing is being taken away; the way in is double-^C, which lives
    BELOW stdin (the driver turns ^C into the VM interrupt before any
    buffering, so this class never even sees one); and the moment that
    bail stops the loop, this stops being polled and the serial REPL is
    exactly what it always was. Paired with Console's serial MIRROR,
    the port is a full second terminal: what you type here lands in the
    app on screen, what the console draws comes back out.

    A serial terminal differs from the desktop's canonical tty in what
    it SENDS, so the pump speaks both: Enter arrives as \\r (not \\n),
    backspace as \\x7f, and the arrows as ESC [ A..D — the desktop's
    line-buffered stdin produces none of those, so the extra cases cost
    it nothing.

    Two guards, and both matter:

    - **A PLATFORM LIST, still.** linux, darwin, esp32 — the ports
      where `sys.stdin` is a real stream someone can type into. `select`
      exists everywhere here, so the try/except is not the guard; the
      platform check is.
    - **EOF TURNS IT OFF FOR GOOD.** A closed or exhausted stdin polls
      readable for ever and reads "", so without this it is a hot loop
      on every frame for the rest of the session. That is the state
      every piped invocation ends in, `make test` included.
    """

    # Under surfer's 64, with room left for somebody typing at the
    # window into the same queue on the same frame.
    PER_FRAME = 24
    # How much to take out of the kernel in one tick. Bigger than
    # PER_FRAME on purpose: reading is cheap and leaving a paste sitting
    # in a pipe is not, so the buffer here fills faster than it empties.
    PER_READ = 1024

    def __init__(self, stream=None):
        self.pending = ""
        self.poll = None
        self.esc_stall = 0
        self.stream = stream if stream is not None else sys.stdin
        if sys.platform not in ("linux", "darwin", "esp32"):
            return
        try:
            import select
            p = select.poll()
            p.register(self.stream, select.POLLIN)
            self.poll = p
        except Exception:      # noqa: BLE001 — a convenience may not throw
            self.poll = None

    def ready(self):
        return self.poll is not None

    def coming(self, ms):
        """Whether a byte is waiting, or arrives within `ms` -- WITHOUT
        reading it. The ^C handler asks this: whatever comes next has
        to be left in the stream for the serial REPL to read."""
        if self.poll is None:
            return False
        try:
            return bool(self.poll.poll(ms))
        except Exception:      # noqa: BLE001
            return False

    def _drain(self):
        """Take what is there, without waiting for what is not."""
        if self.poll is None:
            return
        for _ in range(self.PER_READ):
            if not self.poll.poll(0):
                return
            try:
                ch = self.stream.read(1)
            except Exception:  # noqa: BLE001
                self.poll = None
                return
            if not ch:                    # EOF: readable for ever after
                self.poll = None
                return
            self.pending += ch

    # What a serial terminal's special keys look like on the wire. CSI
    # finals for the navigation set, plus the vt-number '~' forms and
    # SS3 ('O') application-mode arrows some terminals send.
    _CSI = {"A": "KEY_UP", "B": "KEY_DOWN", "C": "KEY_RIGHT",
            "D": "KEY_LEFT", "H": "KEY_HOME", "F": "KEY_END"}
    _TILDE = {"1": "KEY_HOME", "3": "KEY_DELETE", "4": "KEY_END",
              "5": "KEY_PGUP", "6": "KEY_PGDN", "7": "KEY_HOME",
              "8": "KEY_END"}

    def _pump(self, grew):
        """Up to PER_FRAME key events into the queue, as typing.

        The pump SCANS rather than slicing blind, because a serial
        terminal's Enter is \\r, its backspace \\x7f, and its arrows are
        multi-byte escape sequences that may split across reads — a
        partial sequence at the tail is HELD for the next tick. `grew`
        says whether the drain just added bytes: a lone ESC someone
        actually pressed is an escape sequence that never grows, and
        two quiet ticks is how it stops waiting and becomes KEY_ESC.
        """
        s = self.pending
        if not s:
            return
        i, emitted, n = 0, 0, len(s)
        while i < n and emitted < self.PER_FRAME:
            ch = s[i]
            if ch == "\x1b":
                kind, used = self._esc(s, i)
                if used == 0:            # incomplete: wait, or give up
                    if grew:
                        self.esc_stall = 0
                        break
                    self.esc_stall += 1
                    if self.esc_stall < 2:
                        break
                    kind, used = "KEY_ESC", 1
                self.esc_stall = 0
                if kind:
                    surfer._key(getattr(surfer, kind), "", False)
                    emitted += 1
                i += used
            elif ch == "\r":
                surfer._key(surfer.KEY_ENTER, "", False)
                emitted += 1
                i += 1
                if i < n and s[i] == "\n":
                    i += 1               # \r\n is one Enter, not two
            elif ch == "\n":
                surfer._key(surfer.KEY_ENTER, "", False)
                emitted += 1
                i += 1
            elif ch in ("\x7f", "\x08"):
                surfer._key(surfer.KEY_BACKSPACE, "", False)
                emitted += 1
                i += 1
            else:
                surfer._key(surfer.KEY_TEXT, ch, False)
                emitted += 1
                i += 1
        self.pending = s[i:]

    def _esc(self, s, i):
        """Decode one escape sequence at s[i]. Returns (kind, used);
        used == 0 means incomplete — hold the tail for the next tick.
        A complete sequence nothing maps is consumed and dropped, which
        beats typing its tail into somebody's document (vt.py's
        unmapped-chord lesson, from the other direction)."""
        n = len(s)
        if i + 1 >= n:
            return None, 0
        lead = s[i + 1]
        if lead == "O":                          # SS3 arrows
            if i + 2 >= n:
                return None, 0
            return self._CSI.get(s[i + 2]), 3
        if lead != "[":
            return "KEY_ESC", 1                  # ESC then ordinary text
        j = i + 2
        while j < n and not ("@" <= s[j] <= "~"):
            j += 1                               # parameter bytes
        if j >= n:
            return None, 0
        fin = s[j]
        used = j - i + 1
        if fin == "~":
            return self._TILDE.get(s[i + 2:j].split(";")[0]), used
        return self._CSI.get(fin), used

    def tick(self):
        """One frame's worth. Whatever will not block, and return."""
        had = len(self.pending)
        self._drain()
        self._pump(len(self.pending) > had)


class _Fix:
    """`fix` bare at the prompt — hand the last crash back to friend.

        exploder crashed:
        Traceback (most recent call last):
          File "main.py", line 33, in frame
        TypeError: can't convert tuple to int
        `fix` and friend will try to repair exploder, or
        `edit("exploder/main.py")` to look at it yourself.

    THE OFFER IS AT THE PROMPT BECAUSE THAT IS WHERE THE CRASH LEAVES
    YOU. An app that throws is quit and the screen goes back here, so a
    traceback with no next move on the end of it is a dead end for
    anybody who did not write the code — which for an app friend wrote
    is everybody. The word is `fix` for `friend`'s reason: bare-name,
    upysh's idiom, one thing to type.

    It never guesses at WHICH app: `ui.last_crash()` is what died, and
    an app friend cannot open (a shipped one, frozen and with no file
    anywhere) is refused out loud rather than opened as an empty folder
    of that name."""

    def __init__(self, console):
        self.c = console

    def _w(self, msg):
        self.c.write(msg + "\n")

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self):
        crash = ui.last_crash()
        if crash is None:
            self._w("fix: nothing has crashed")
            return
        app = crash["app"]
        if not ui.repairable(app):
            self._w("fix: %s is not one of yours - I can only repair an "
                    "app in a folder here" % app)
            return
        try:
            ui.start("friend")
        except ImportError:
            self._w("fix: friend is not in this build")
            return
        # friend is a MODULE once ui.start has imported it, and the
        # repair belongs to the app rather than to this word: everything
        # here does is point it at what died. It defers to its own next
        # frame, for the reason every friend command does — this runs
        # from the REPL's exec, and friend's group is not ours to draw
        # into.
        mod = sys.modules.get("friend")
        entry = getattr(mod, "fix_now", None)
        if entry is None:
            self._w("fix: this friend is older than `fix`")
            return
        entry(app, crash["tb"])


class _World:
    """`world` bare at the prompt starts TULIP WORLD; the verbs on it are
    the board without the app.

        world                      the app
        world.files()              what is up there
        world.download(3)          ...fetch one, into the cwd
        world.upload("song.trk", "a bassline")
        world.say("hello")         one line into the room
        world.login("me", "...")   / .register(...) / .logout()

    **THE ANSWER ARRIVES LATER, AND THAT IS NOT OPTIONAL.** `net.py` is
    non-blocking because a prompt that waits on a socket is a machine
    that has stopped — so each of these prints a line now and the real
    one when the request lands, from `net.poll()` in the host tick.
    friend does the same thing for the same reason; it reads oddly for
    about one command and then reads as a machine that stayed alive.

    Download REFUSES to overwrite unless told twice. At a prompt there is
    nobody to ask — a modal needs a frame loop and this is a REPL — so
    the first call says what it found and `replace=True` is the second
    word. The app puts a real dialog on it.
    """

    def __init__(self, console):
        self.c = console

    def _w(self, msg):
        self.c.write(msg + "\n")

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, path=None):
        if path is not None:
            import os
            try:
                os.chdir(path)
            except OSError as e:
                self._w("world: %s: %s" % (path, e))
                return
        try:
            ui.start("world")
        except ImportError:
            self._w("world: not in this build")

    # ---- who ---------------------------------------------------------
    def register(self, name, password, email="", mail_ok=False):
        import worldnet
        self._w("registering %s ..." % name)

        def landed(r):
            self._w("welcome, %s" % worldnet.whoami() if r.ok
                    else "world: %s" % worldnet.why(r))
        worldnet.register(name, password, email, mail_ok, done=landed)

    def login(self, name, password):
        import worldnet
        self._w("signing in ...")

        def landed(r):
            self._w("hello, %s" % worldnet.whoami() if r.ok
                    else "world: %s" % worldnet.why(r))
        worldnet.login(name, password, done=landed)

    def logout(self):
        import worldnet
        was = worldnet.whoami()
        worldnet.logout()
        self._w("signed out%s" % (" (%s)" % was if was else ""))

    def me(self):
        import worldnet
        return worldnet.whoami() or "(not signed in)"

    # ---- the board ---------------------------------------------------
    def files(self, q=""):
        import worldnet
        self._w("looking ...")

        def landed(r):
            d = worldnet._json(r) or {}
            if not r.ok:
                return self._w("world: %s" % worldnet.why(r))
            items = d.get("items") or []
            if not items:
                return self._w("nothing here yet")
            for it in items:
                self._w("%4d  %-28s %8d  %-10s %s"
                        % (it["id"], it["name"][:28], it["bytes"],
                           it["owner"][:10], it["descr"][:30]))
            self._w("%d of %d" % (len(items), d.get("total", 0)))
        worldnet.files(q=q, done=landed)

    def download(self, item_id, replace=False):
        import worldnet
        self._w("downloading %s ..." % item_id)

        def got_item(r):
            d = worldnet._json(r) or {}
            if not r.ok:
                return self._w("world: %s" % worldnet.why(r))
            it = d.get("item") or {}

            def landed(rr):
                if not rr.ok:
                    return self._w("world: %s" % worldnet.why(rr))
                try:
                    ok, msg = worldnet.save(rr, it.get("name", "download"),
                                            it.get("kind", "file"), replace)
                except OSError as e:
                    return self._w("world: could not write it: %s" % e)
                self._w(msg if ok
                        else "%s — world.download(%s, replace=True) to "
                             "overwrite" % (msg, item_id))
            worldnet.fetch(item_id, done=landed, size=it.get("bytes"))
        worldnet.item(item_id, done=got_item)

    def upload(self, path, descr="", shot=True):
        """Put a file or a folder on the board.

        A FOLDER THAT IS AN APP IS RUN ONCE ON THE WAY OUT, and tagged
        `app` on the board with the picture that came back — the same
        thing the app's upload panel does, because the two must not
        disagree about what somebody's folder is. It flickers: the app
        is genuinely on screen for a few frames, which is the honest
        thing for "it is being run" to look like. `shot=False` skips it
        for anybody who would rather it did not.
        """
        import appshot
        import worldnet
        if not worldnet.signed_in():
            return self._w("world: sign in first — world.login(name, pw)")
        is_app = appshot.looks_like_app(path)
        pic = None
        if is_app and shot:
            self._w("%s looks like an app — running it for a picture ..."
                    % path)
            pic, note = appshot.shoot(path)
            self._w("  " + note)
        self._w("uploading %s ..." % path)

        def landed(r):
            d = worldnet._json(r) or {}
            self._w("uploaded %s as #%s" % (d.get("name"), d.get("id"))
                    if r.ok else "world: %s" % worldnet.why(r))
        try:
            worldnet.upload(path, descr, done=landed, is_app=is_app, shot=pic)
        except OSError as e:
            self._w("world: %s: %s" % (path, e))

    # ---- the room ----------------------------------------------------
    def say(self, text):
        import worldnet
        if not worldnet.signed_in():
            return self._w("world: sign in first — world.login(name, pw)")

        def landed(r):
            if not r.ok:
                self._w("world: %s" % worldnet.why(r))
        worldnet.say(text, done=landed)

    def chat(self, n=20):
        import worldnet

        def landed(r):
            d = worldnet._json(r) or {}
            if not r.ok:
                return self._w("world: %s" % worldnet.why(r))
            for m in (d.get("messages") or [])[-n:]:
                self._w("%-12s %s" % (m["who"][:12], m["text"]))
        worldnet.chat(limit=n, done=landed)


class Repl:
    def __init__(self, console, namespace):
        self.c = console
        self.g = namespace
        self.g["print"] = self._print
        self.line = ""
        self.cursor = 0
        self.history = []
        self.hist_i = 0
        self.pending = []  # continuation lines
        # No "objects: surfer, screen" line: the banner is ONE line, and
        # what is already in the namespace is a thing to discover with
        # Tab at the prompt (which completes every name there is) rather
        # than a list printed at somebody once, on every boot, for ever.
        self._prompt()

    def _print(self, *args, **kw):
        sep = kw.get("sep", " ")
        end = kw.get("end", "\n")
        self.c.write(sep.join(str(a) for a in args) + end)

    def _prompt(self):
        self.p = "... " if self.pending else ">>> "
        self.c.show_input(self.p, self.line, self.cursor)

    def _run(self, src):
        try:
            try:
                r = eval(src, self.g)
                if r is not None:
                    self.c.write(repr(r) + "\n")
            except SyntaxError:
                exec(src, self.g)
        except ui.TooManyApps as e:
            # The machine is full and has already said so in a window.
            # A traceback here would be the same news twice, in the less
            # readable of the two forms — and this is not a bug in what
            # was typed, it is an answer to it.
            self.c.write("%s\n" % (e,))
        except KeyboardInterrupt as e:
            # Ctrl-C (USB keyboard or serial) killed whatever src was
            # running — usually an app loop like `import parallax`. The
            # app's scene is still parented on screen, likely covering
            # the console: re-front the console so the prompt is visible.
            # (The app's nodes leak until a soft reset; the app model
            # will own real cleanup later.)
            #
            # The traceback is the debugging payload: it names the exact
            # line the app was on when interrupted, which for a
            # Python-level hang IS the hang site. Show it on the console
            # and mirror it to serial (a C-level hang never gets here —
            # see tools/hang_autopsy.py for that class).
            buf = io.StringIO()
            sys.print_exception(e, buf)
            tb = buf.getvalue()
            self.c.write("^C interrupted at:\n" + tb)
            if not self.c.mirror:      # the mirror already carried it
                print("^C interrupted at:\n" + tb, end="")
            self.c.present()
        except Exception as e:
            # sys.print_exception needs a native stream on the unix port
            buf = io.StringIO()
            sys.print_exception(e, buf)
            tb = buf.getvalue()
            self.c.write(tb)
            if not self.c.mirror:      # the mirror already carried it
                print(tb, end="")
            # EROFS with the card shared is not a bug in what was typed:
            # /sd is read-only while the computer holds it. The
            # traceback stays (it is true) and the next move follows.
            # (19 is ENODEV: the drawer between mounts, a frame wide.)
            if (isinstance(e, OSError) and usbdisk is not None
                    and e.args and e.args[0] in (2, 19, 30)
                    and usbdisk.shared()):
                self.c.write("the sd card is read-only while your computer "
                             "holds it: eject it there, or type unshare\n")
            # Re-front the console, exactly as the ^C path does. An app
            # that throws PART WAY through building its scene leaves that
            # scene parented and covering the console — the traceback
            # lands on a grid nobody can see, and the symptom presents as
            # "the UI came up but the buttons do nothing" (they do: the
            # callbacks are assigned after the line that threw).
            self.c.present()

    TAB_WIDTH = 4          # what a Tab inserts when there is nothing to complete

    # Characters a NAME is made of, plus the dot that joins two of them.
    # `str.isidentifier` is CPython-only, and this is the whole of what
    # completion has to recognise.
    NAME_CH = ("abcdefghijklmnopqrstuvwxyz"
               "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")

    def _word(self):
        """The dotted name the cursor is sitting at the end of."""
        i = self.cursor
        while i > 0 and (self.line[i - 1] in self.NAME_CH
                         or self.line[i - 1] == "."):
            i -= 1
        return i, self.line[i:self.cursor]

    def _resolve(self, head):
        """The object `head` names — by LOOKUP, never by eval.

        This is the whole safety argument for completing at a prompt: a
        Tab must not RUN anything. `foo().<tab>` and `things[0].<tab>`
        therefore complete nothing at all, which is the right answer —
        the alternative is a keystroke that calls a function, and an
        editor that fires your code when you ask it what your code is
        called is not a convenience.
        """
        parts = head.split(".")
        if parts[0] in self.g:
            obj = self.g[parts[0]]
        else:
            try:
                obj = getattr(__import__("builtins"), parts[0])
            except (ImportError, AttributeError):
                return None
        for p in parts[1:]:
            try:
                obj = getattr(obj, p)
            except AttributeError:
                return None
        return obj

    def _candidates(self, word):
        """(what is already typed, the names that could follow it)."""
        if "." in word:
            head, _, tail = word.rpartition(".")
            obj = self._resolve(head)
            if obj is None:
                return tail, []
            try:
                names = dir(obj)
            except Exception:
                return tail, []
        else:
            tail = word
            names = list(self.g)
            try:
                names += dir(__import__("builtins"))
            except ImportError:
                pass
        # a leading underscore is private until you type one
        out = [n for n in names
               if n.startswith(tail) and (tail.startswith("_")
                                          or not n.startswith("_"))]
        # MicroPython's sorted() is not stable, which does not matter for
        # a list of unique names — but dir() can repeat one across a
        # class and its bases, so they are de-duplicated first.
        return tail, sorted(set(out))

    def _complete(self):
        """Tab: finish the name, or show what it could be.

        readline's behaviour, minus the part of it that needs a bell.
        One match completes silently; several complete as far as they
        AGREE, and list themselves only when agreeing adds nothing —
        `surfer.la<tab>` types nothing new, so it shows `label layer`.
        Terminals ring the bell there and wait for a second Tab; this
        console has no bell, and a key that does nothing at all reads as
        a broken keyboard.
        """
        _at, word = self._word()
        if not word:
            return False                    # nothing to work with: indent
        tail, names = self._candidates(word)
        if not names:
            return True                     # a name with no matches: no beep
        # the longest prefix they all share is free to type for you
        common = names[0]
        for n in names[1:]:
            while not n.startswith(common):
                common = common[:-1]
        if len(common) > len(tail):
            add = common[len(tail):]
            self.line = self.line[:self.cursor] + add + self.line[self.cursor:]
            self.cursor += len(add)
            return True
        if len(names) == 1:
            return True                     # already complete
        self.c.commit_input(self.p, self.line)
        self._columns(names)
        return True

    def _columns(self, names):
        """The matches, down the console in as many columns as fit."""
        wide = max(len(n) for n in names) + 2
        per = max(1, self.c.cols // wide)
        for i in range(0, len(names), per):
            row = names[i:i + per]
            self.c.write("".join(n + " " * (wide - len(n)) for n in row).rstrip()
                         + "\n")

    def key(self, kind, text, shift):
        if kind == surfer.KEY_TEXT:
            # Tab COMPLETES what you are typing, and only falls back to
            # spaces when there is no name under the cursor — which is
            # what indenting a continuation line looks like. The console
            # has no tab stops, so an unrendered \t would be a hole.
            if text == "\t":
                if self._complete():
                    self._prompt()
                    return
                text = " " * self.TAB_WIDTH
            self.line = self.line[: self.cursor] + text + self.line[self.cursor :]
            self.cursor += len(text)
        elif kind == surfer.KEY_BACKSPACE and self.cursor > 0:
            self.line = self.line[: self.cursor - 1] + self.line[self.cursor :]
            self.cursor -= 1
        elif kind == surfer.KEY_DELETE:
            self.line = self.line[: self.cursor] + self.line[self.cursor + 1 :]
        elif kind == surfer.KEY_LEFT and self.cursor > 0:
            self.cursor -= 1
        elif kind == surfer.KEY_RIGHT and self.cursor < len(self.line):
            self.cursor += 1
        elif kind == surfer.KEY_HOME:
            self.cursor = 0
        elif kind == surfer.KEY_END:
            self.cursor = len(self.line)
        elif kind == surfer.KEY_UP and self.history:
            self.hist_i = max(0, self.hist_i - 1)
            self.line = self.history[self.hist_i]
            self.cursor = len(self.line)
        elif kind == surfer.KEY_DOWN and self.history:
            self.hist_i = min(len(self.history), self.hist_i + 1)
            self.line = (
                self.history[self.hist_i] if self.hist_i < len(self.history) else ""
            )
            self.cursor = len(self.line)
        elif kind == surfer.KEY_ENTER:
            self.c.commit_input(self.p, self.line)
            src = self.line
            if src.strip():
                self.history.append(src)
            self.hist_i = len(self.history)
            if self.pending or src.rstrip().endswith(":"):
                if src.strip() == "" and self.pending:
                    self._run("\n".join(self.pending))
                    self.pending = []
                else:
                    self.pending.append(src)
            elif src.strip():
                self._run(src)
            self.line = ""
            self.cursor = 0
        self._prompt()

    def feed(self, s):
        """Scripted input for demos/tests: printable chars + newlines."""
        for ch in s:
            if ch == "\n":
                self.key(surfer.KEY_ENTER, "", False)
            else:
                self.key(surfer.KEY_TEXT, ch, False)


# ------------------------------------------------------------------- CV
# The AMYboard shell's two control-voltage jacks, each way. This is the
# machine's spelling of them, and it exists because the SILENCE was the
# bug: amyworld's tulipcc-compat patch installed a no-op `cv_out` on this
# module whenever it found none — which was always — so a call that
# reached no hardware at all looked exactly like a call that worked. A
# DAC write that does nothing and says nothing is the worst answer there
# is, so both of these RAISE where there is no CV.
#
# VOLTS FIRST, matching tulipcc and every AMYboard sketch written against
# it. `c_amy` takes the CHANNEL first, so this flips them — which is the
# other half of why the wrapper is worth having.


def _cv(name):
    """The `c_amy` entry point, or None where this build has not got it.

    Asked per call rather than cached: a build either has these or does
    not, and one attribute lookup is nothing beside an I2C transaction.
    Web's c_amy binds neither, which is why the getattr is the portable
    question rather than the platform name — the same shape `reboot`
    uses for `machine.reset`."""
    try:
        import c_amy
    except ImportError:
        return None
    return getattr(c_amy, name, None)


NO_BATTERY_MV = 4350     # above any LiPo cell, charging or not
_CHARGE = ("idle", "charging", "full", "not charging", "charge fault")


def battery():
    """The battery, as the board's power MCU reports it, or None.

    {"mv": 3987, "percent": 70, "state": "charging", "led": 1,
     "charging": True}

    With nothing plugged into the battery connector the STC8 reads the
    charger's output and says "full"; that comes back as state "no
    battery" with percent None.

    None means there is no battery reading on this machine at all: only
    the Elecrow board carries one (its STC8, on the shared I2C bus),
    and a read that failed or came back out of range is None too, so a
    caller never draws a wrong number. `percent` is the STC8's straight
    line from 3500 mV (0) to 4200 mV (100) -- a voltage estimate, not a
    fuel gauge, and it sags under load. "charge fault" blinks the red
    LED exactly like a low battery does; the state is how to tell them
    apart. It answers from what a C task read last (once every ten
    seconds, since the STC8 shares the I2C bus with the CV chips), so it
    is free to call from a frame; the FIRST call starts that task and
    answers None, and so does a reading more than thirty seconds old."""
    try:
        import c_panel
        fn = c_panel.battery
    except (ImportError, AttributeError):
        return None
    r = fn()
    if r is None:
        return None
    mv, pct, st, led, _adc = r
    if mv > NO_BATTERY_MV:
        # Nothing on the connector: the STC8 is reading the charger's
        # own output (4.53 V on the bench, 2026-12-14) and calls it
        # "full" with the green LED lit. A single cell never sits this
        # high, even charging, so this is the only honest answer.
        return {"mv": mv, "percent": None, "state": "no battery",
                "led": led, "charging": False}
    return {"mv": mv, "percent": pct, "state": _CHARGE[st], "led": led,
            "charging": st == 1}


def cv_out(volts, channel=0):
    """Put `volts` on CV out `channel` (0 or 1). Nominal +/-10 V.

    Raises RuntimeError where there is no CV: no GP8413 answered at
    start, or this build has no CV path at all."""
    fn = _cv("cv_out")
    if fn is None:
        raise RuntimeError("no CV on this build")
    fn(channel, volts)               # c_amy takes the channel FIRST
    return None


def cv_in(channel=0):
    """Read CV in `channel` (0 or 1), in volts.

    This is what the poll task last cached — one scan per AMY block — so
    it never touches I2C and is free to call every frame. The jack is
    safe to +/-10 V but the ADC only RESOLVES a window the board
    sets (-10..+6.3 on an EV board, +/-5.1 on Elecrow's;
    `c_amy.pins()["cv_in"]`). Anything past it reads the end, which is where a 1V/oct quantizer's top
    octaves land. See `cv_read_task` in drivers/amy_p4.c.

    Raises RuntimeError where there is no CV, for cv_out's reason."""
    fn = _cv("cv_in")
    if fn is None:
        raise RuntimeError("no CV on this build")
    return fn(channel)


def cv_at(when_ms, volts, channel=0):
    """BOOK `volts` on CV out `channel` for an AMY millisecond.

    The clock is `synth.ticks_ms()`, and what consumes it is a table
    drained once per rendered block in drivers/amy_p4.c -- so the write
    lands within 1.45 ms of the moment it names rather than whenever
    the caller's frame ran, which on this panel is 16.6 ms and, worse,
    QUANTISES a period to a whole number of frames. python/gate.py's
    docstring has the measurement and the argument; this is the same
    table, so a CV and a gate booked for one millisecond share a clock
    by construction, which is the only way two jacks stay in step.

    WHEN FIRST HERE, where `cv_out` puts volts first: the immediate
    call keeps tulipcc's order for the sketches written against it, and
    a booking reads as a moment and then what happens at it -- the same
    shape as `gate.at`.

    Returns False if the table is full, which is a write LOST rather
    than delayed (`c_amy.cv_stats()['booked_dropped']` counts them)."""
    fn = _cv("cv_at")
    if fn is None:
        raise RuntimeError("no scheduled CV on this build")
    return fn(channel, when_ms & 0xFFFFFFFF, volts)


_usb_hdmi = False            # usb_display(hdmi=True) is up


def _usb_classes():
    """the gadget's switches, as prefs say -- what start() is handed.
    Settings' save asks here too, so it cannot undo HDMI mode."""
    import prefs
    out = dict(cdc=bool(prefs.get("usb_cdc")), midi=bool(prefs.get("usb_midi")),
               audio_out=bool(prefs.get("usb_audio_out")),
               audio_in=bool(prefs.get("usb_audio_in")),
               msc=bool(prefs.get("usb_msc")))
    if _usb_hdmi:
        out.update(midi=False, audio_out=True, audio_in=False)
    return out


# A MOUSE POINTER, drawn here and nowhere else. The driver keeps the
# position and the panel port has already turned the buttons into
# touches, so all that is left is the arrow: one ARGB sprite, the
# classic shape drawn once at first sight, moved when the pointer
# moves and re-fronted then (detach + add puts it above whatever an
# app or the bar added since). It sits ONE PIXEL down and right of the
# hotspot, so the pixel the click lands on is never the arrow's own --
# a hit walks up from the topmost node, and a sprite with no handler
# under the finger would swallow the tap.
_ARROW = ("B...........", "BB..........", "BWB.........", "BWWB........",
          "BWWWB.......", "BWWWWB......", "BWWWWWB.....", "BWWWWWWB....",
          "BWWWWWWWB...", "BWWWWWWWWB..", "BWWWWWWWWWB.", "BWWWWWWBBBBB",
          "BWWWBWWB....", "BWWB.BWWB...", "BWB..BWWB...", "BB....BWWB..",
          "B.....BWWB..", ".......BB...")
_ptr = None                  # [sprite, x, y, shown]


def _mouse_tick():
    global _ptr
    m = _mouse()
    # no pointer over the startup screen: the arrow is the one thing on
    # the glass that is not the tulip, and it is back the frame after
    if m is not None:
        try:
            import splash
            if splash.running():
                m = None
        except ImportError:
            pass
    if m is None:
        if _ptr is not None and _ptr[3]:
            _ptr[0].hidden = True
            _ptr[3] = False
        return
    x, y = m[0], m[1]
    if _ptr is None:
        img = surfer.image_new(len(_ARROW[0]), len(_ARROW), 1)   # ARGB: transparent
        black, white = surfer.rgb(0, 0, 0), surfer.rgb(255, 255, 255)
        for r, row in enumerate(_ARROW):
            for c, ch in enumerate(row):
                if ch != ".":
                    img.fill(black if ch == "B" else white, c, r, 1, 1)
        img.flush()
        spr = surfer.sprite(img, x + 1, y + 1)
        surfer.screen().add(spr)
        _ptr = [spr, x, y, True]
        return
    spr = _ptr[0]
    if not _ptr[3]:
        spr.hidden = False
        _ptr[3] = True
    if x != _ptr[1] or y != _ptr[2]:
        _ptr[1], _ptr[2] = x, y
        spr.x_pos = x + 1          # NOT node.move(): that is the textinput's caret
        spr.y_pos = y + 1
        spr.detach()
        surfer.screen().add(spr)


_usb_display = None          # (screen, x, y, w, h) while a window is broadcast


def usb_display(x=None, y=0, w=320, h=240, quality=75, fps=60, hdmi=False):
    """Broadcast a WINDOW of this screen as a USB camera. Returns the
    (x, y, w, h) actually used, or None on a build with no gadget.

        tulip.usb_display(40, 60)                  # a 320x240 window at 40,60
        tulip.usb_display(40, 60, 640, 480, quality=60, fps=30)
        tulip.usb_display(0, 0, 1024, 600, quality=40, hdmi=True)   # to a TV
        tulip.usb_display()                        # ...off again

    Draw into that rectangle with the ordinary surfer calls and it goes
    out over the gadget port as `Tulip 2 Screen`, an MJPEG camera any
    video app can open. THE WINDOW IS THE POINT: the encoder's time and
    the wire's bytes scale with pixels, so a 320x240 window at 60 fps
    costs the machine about a tenth of a frame where the whole panel
    cost half of one at 30. Small is where a video-effect instrument
    lives; a computer that wants the whole screen can run Tulip itself.

    ONE CAMERA. Calling it again -- from this app or another -- replaces
    the window, since the frame SIZE is in the descriptor the computer
    enumerated and a change re-enumerates the port (a second or so; the
    position alone can move live through c_usb.video_window). The window
    belongs to the app on screen when it asked: it goes when that app
    quits, so nothing has to remember to turn it off, and `closing` may
    call `usb_display()` to be explicit. The size rounds DOWN to the
    JPEG engine's 16x8 blocks.

    `hdmi=True` is for a USB-camera-to-HDMI converter: sound goes out
    with the picture, and USB MIDI is off the port while the window is
    up, back when it goes. The converter measured (2027-01-01) ignores
    the Tulip's sound whenever MIDI is there; serial and the disk do not
    bother it."""
    global _usb_display, _usb_hdmi
    try:
        import c_usb
    except ImportError:
        return None
    if x is None or x is False:
        if _usb_display is not None:
            _usb_display = None
            _usb_hdmi = False
            c_usb.start(**_usb_classes())
        return None
    _usb_hdmi = bool(hdmi)
    c_usb.start(video=True, quality=int(quality), fps=int(fps),
                x=int(x), y=int(y), w=int(w), h=int(h), **_usb_classes())
    cfg = c_usb.config()
    # asking(), not current(): from build() the app on screen is still
    # the one before this one, and the window must die with the asker
    _usb_display = (ui.asking(), cfg["x"], cfg["y"], cfg["w"], cfg["h"])
    return _usb_display[1:]


def _usb_display_poll():
    """the host tick: a broadcast whose app has quit is turned off"""
    if _usb_display is not None and not _usb_display[0].running:
        usb_display()


def _exclusive_polls():
    """What keeps turning while an exclusive app has the machine: the
    radio and Bluetooth (a Bluetooth keyboard has to be able to
    reconnect, and to reach ctrl-Q). Nothing that could call into
    another app's code. appshot.shoot_tx uses it too."""
    wifi.poll()
    bt.poll()
    clock.poll()


def exclusive(name="demo", psram=False, scale=None):
    """Run an EXCLUSIVE APP: a C program that takes the whole machine
    until it exits (docs/exec_design.md, python/exclusive.py). Returns
    its exit code. `tulip.exclusive("demo")` is the one compiled in;
    `tulip.exclusive("game.tx")` loads one built by tools/mktx.py.

    Not `tulip.exec`, which is what the design first called it: a module
    attribute named `exec` shadows the builtin for every line of this
    file, and the prompt is built on that builtin."""
    import exclusive as _x
    if sys.platform == "webassembly":
        # The browser owns the frame loop, so this cannot block: the
        # program is started and _frame() pumps it, a frame at a time.
        # Returns None at once; the exit code is printed when it ends.
        def done(code):
            c = globals().get("console")
            if c is not None:
                c.write("%s finished (%s)\n" % (name, code))
        _x.begin(name, _exclusive_polls, psram, scale, done)
        return None
    return _x.run(name, _exclusive_polls, psram, scale)


def screenshot(path=None, app=False, max_w=None, max_h=None, replace=False):
    """Save a PNG of the screen. Returns the path it wrote.

        tulip.screenshot()                 # -> "shot.png"
        tulip.screenshot("level3.png")     # ...named
        tulip.screenshot(app=True)         # without the task bar
        tulip.screenshot(max_w=320)        # a thumbnail, scaled by the PPA

    THE WHOLE SCREEN BY DEFAULT, task bar and all, because that is what
    a person means by a screenshot — `app=True` is for the caller who
    wants the app's own rectangle and nothing of the machine around it,
    which is what TULIP WORLD photographs an upload with.

    **IT DOES NOT CLOBBER.** With no name it walks `shot.png`,
    `shot-1.png`, `shot-2.png` and takes the first free one, so pressing
    it twice gives you two pictures rather than one; with a name it
    REFUSES and says so unless `replace=True`. Losing the shot you took
    a minute ago to the one you just took is the only way this can go
    wrong, and it is silent.

    It is on `tulip` rather than in an app because the screen belongs to
    the machine — the same shelf as `reboot()` and `drops()`. The bare
    word `shot` at the prompt is this with somewhere to print the
    answer.

    `fs.sync()` on the way out: on web the filesystem is IndexedDB and a
    picture written one frame with the tab closed the next simply never
    existed. appdata takes the same care with a few hundred bytes.
    """
    import appshot
    import fs
    import os
    if path is None:
        path, n = "shot.png", 0
        while _there(path):
            n += 1
            path = "shot-%d.png" % n
    elif _there(path) and not replace:
        raise OSError("%s is already there — pass replace=True" % path)
    png = appshot.capture(0, 0, ui.W, ui.APP_H if app else ui.H,
                          max_w=max_w, max_h=max_h)
    if png is None:
        raise RuntimeError("nothing to photograph")
    with open(path, "wb") as f:
        f.write(png)
    try:
        fs.sync()
    except Exception:                # noqa: BLE001 — a sync is best effort
        pass
    return path


def _there(path):
    import os
    try:
        os.stat(path)
        return True
    except OSError:
        return False


class _Shot:
    """`shot` bare at the prompt — `reboot`'s idiom, for its reason.

    A screenshot is a thing you take while looking at something, so
    typing one word beats typing a call with empty brackets; and the
    answer is a FILENAME, which needs somewhere to be printed or you
    are left guessing where it went. `shot("name.png")` still works,
    and so does everything `tulip.screenshot` takes.
    """

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, *a, **kw):
        try:
            p = screenshot(*a, **kw)
        except Exception as e:       # noqa: BLE001 — an answer, not a crash
            self.c.write("shot: %s\n" % e)
            return
        self.c.write("saved %s\n" % p)
        return p


class _Edit:
    """`edit` — or `editor` — bare at the prompt: a blank editor.
    `reboot`'s idiom, because an editor is a thing you reach for and
    `edit()` with empty brackets is typing for no answer.

    Called, it takes what the edit module takes — `edit("x.py")`, and
    `editor("x.py")` is the same word for whoever thinks of the app —
    plus one prompt courtesy: a FOLDER opens its `main.py`, because an
    app is a folder on this machine and `edit("bouncy")` says what it
    means. A folder with no main.py is TOLD, not guessed at — opening
    an arbitrary file out of somebody's folder would be a guess.

    The screen is deliberately not handed back: the prompt prints an
    expression's value, so the old binding answered every open with
    `<UIScreen object at ...>` — the mess this cleans up. Code that
    wants the screen imports `edit.edit`, which still returns it.
    """

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, *names, **kw):
        try:
            from edit import edit as _open
        except ImportError:
            self.c.write("edit: tulip-pye is not in this build\n")
            return
        args = []
        for n in names:
            n = str(n)
            if self._isdir(n):
                main = n.rstrip("/") + "/main.py"
                if not self._isfile(main):
                    self.c.write("edit: %s/ has no main.py - name a file"
                                 " in it\n" % n.rstrip("/"))
                    return
                n = main
            args.append(n)
        try:
            _open(*args, **kw)
        except Exception as e:   # noqa: BLE001 — an answer, not a crash
            self.c.write("edit: %s\n" % e)

    def _isdir(self, p):
        import os
        try:
            return bool(os.stat(p)[0] & 0x4000)
        except OSError:
            return False

    def _isfile(self, p):
        import os
        try:
            return not (os.stat(p)[0] & 0x4000)
        except OSError:
            return False


class _Hexdump:
    """`hexdump("x.bin")` at the prompt: a file's bytes (hexdump.py).
    Bare, it says what it wants, since it has nothing to show without a
    file. A file that will not open is a sentence, not a traceback."""

    def __init__(self, console):
        self.c = console

    def __repr__(self):
        self.c.write('hexdump("x.bin") shows what is in a file\n')
        return ""

    def __call__(self, path):
        import hexdump
        try:
            hexdump.hexdump(path)
        except (OSError, ui.TooManyApps) as e:
            self.c.write("hexdump: %s: %s\n" % (path, e))


class _Launch:
    """`pixie` bare at the prompt starts pixie — and `atlas`, `files`,
    `voices`, `rack` and `settings` the same, reboot's idiom applied to the
    machine's own front doors. `friend`, `world` and `edit` each carry a
    richer object here (a working directory, the board's verbs, a
    filename); these six just start, and a CALL is the same as the
    word, so a habit of typing `pixie()` is not punished with a repr.

    `settings("world")` opens that tab — ui.open_settings, the same door
    a game's "log in to save your high score!" goes through. An argument
    to any of the others is refused with a sentence rather than silently
    dropped: `pixie("pic.png")` plausibly means something, and starting
    the app as if nothing was asked would teach that it worked.
    """

    def __init__(self, name, console):
        self.name = name
        self.c = console

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, *a):
        try:
            if a and self.name == "settings":
                ui.open_settings(a[0])
            elif a:
                self.c.write("%s: takes nothing - just the word\n"
                             % self.name)
            else:
                ui.start(self.name)
        except Exception as e:   # noqa: BLE001 — an answer, not a crash
            self.c.write("%s: %s\n" % (self.name, e))


# The machine's own clock, in the shape an app should reach for.
# [accumulated ms, the raw ticks_ms it was last brought up to]
_MS = [0, 0]


def ticks_ms():
    """Milliseconds since boot: monotonic, and it does NOT wrap.

    **THIS EXISTS BECAUSE `time.time()` IS A TRAP HERE AND A SILENT
    ONE.** MicroPython on the device is built with SINGLE-precision
    floats, so at epoch scale (1.75e9) the gap between two
    representable values is about 82 SECONDS — and an app timing
    anything the obvious way:

        self.next = time.time() + 9.4          # WRONG on a board
        if time.time() >= self.next: ...

    stores no offset at all. The `+ 9.4` rounds straight back to where
    it started, the test is true on the very next frame, and whatever
    it guarded fires EVERY frame for ever. Measured on this build:
    offsets of 1, 9.4, 12 and 60 seconds all store as 0.0, and 200
    stores as 256.

    And it works PERFECTLY on the desktop, whose unix port has double
    precision — which is what makes it nasty rather than merely wrong.
    An app is written and tested on a laptop and is broken on every
    board, with no error anywhere. It arrived as a game off TULIP WORLD
    that threw all of its balls out at once.

    `time.ticks_ms()` is MicroPython's own answer and is immune, being
    small integers — but it WRAPS, so a bare `ticks_ms() + 500` tested
    with `>=` is wrong about every twelve days and `time.ticks_diff` is
    what you are meant to reach for instead. That is a second thing to
    remember, so this does the remembering: the count ACCUMULATES and
    never wraps, which makes `+` and `>=` mean what they look like.

        self.next = tulip.ticks_ms() + 9400
        if tulip.ticks_ms() >= self.next: ...

    Brought up to date on every call, so anything using it stays right;
    only a caller that asks twice more than twelve days apart, and
    never in between, could miss a wrap.
    """
    now = time.ticks_ms()
    _MS[0] += time.ticks_diff(now, _MS[1])
    _MS[1] = now
    return _MS[0]


def seconds():
    """`ticks_ms()` in seconds, as a float — the drop-in anywhere an app
    would have reached for `time.time()` to measure an INTERVAL. Small
    enough that single precision keeps milliseconds, where epoch
    seconds kept nothing at all.

    What time is it, and what is today, are a different question and
    this cannot answer them: that is `clock.local()`, which is a wall
    clock and is allowed to jump when NTP lands. This one only ever
    goes forward, which is what an interval needs."""
    return ticks_ms() / 1000.0


# The terminal's keyboard (_Stdin), which is also where pasted text
# waits its turn. main() makes it, on every target.
_typed = None


def paste(text=None):
    """Type `text` into whatever is on screen, as a paste.

    On the web cmd-V does this (ctrl+shift+V off a Mac): the page leaves
    the clipboard's text in `__tulip_paste` and calls with no argument.
    It is a page global rather than an argument because the call is
    Python SOURCE, and a clipboard is no place to be escaping quotes.

    It goes through the key queue, metered, for _Stdin's reasons. A
    screen can have it whole instead, by setting `on_paste`: a function
    that is given the text and returns True once it has dealt with it, or
    a string to be typed in its place."""
    if text is None:
        import js
        text = js.__tulip_paste
        js.__tulip_paste = None
    if not text or _typed is None:
        return
    # no escapes: _Stdin would read them as arrow keys
    text = "".join([c for c in text.replace("\r\n", "\n").replace("\r", "\n")
                    if c in "\n\t" or (c >= " " and c != "\x7f")])
    cur = ui.current()
    hook = getattr(cur, "on_paste", None)
    took = hook(text) if hook is not None else None
    if took is True:
        return
    if isinstance(took, str):
        text = took
    elif cur is repl_screen:
        text = _for_prompt(text)
    else:
        # A line copied whole brings its newline, and Enter is "send" in
        # most places text goes.
        text = text.rstrip("\n")
    # a Tab would complete a name at the prompt and leave a field elsewhere
    _typed.pending += text.replace("\t", "    ")


def _for_prompt(text):
    """A blank line ends a block at the prompt, so one INSIDE a pasted
    function would run the first half of it and choke on the second."""
    lines, out = text.split("\n"), []
    for i, ln in enumerate(lines):
        if not ln.strip():
            after = [x for x in lines[i + 1:i + 20] if x.strip()]
            if after and after[0][0] in " \t":
                continue
        out.append(ln)
    return "\n".join(out)


def drops():
    """Take in whatever was dragged onto the window, and SAY SO.

    Web only in practice: the page's drop handler calls this once it has
    staged the bytes (bindings/tulip2/web/index.html, and the hook they
    go through is in drivers/fs_web.c). fs.take_drops() decides where
    they land — the working directory — and this is the half that belongs
    to the machine rather than to the filesystem: a file that arrives
    with no word anywhere is indistinguishable from a drop the browser
    ignored, which is what dragging onto a canvas normally does.

    Reported TWO ways, because the console is only on screen sometimes.
    It is always written there, so it is in the scrollback when you get
    back to the prompt; and when an app is covering it, `ui.alert` is the
    machine's own voice over the top — the one thing here that is not an
    app talking. Returns how many files landed."""
    import fs
    try:
        took = fs.take_drops()
    except Exception as e:           # noqa: BLE001 — never crash on a drop
        console.write("drop failed: %r\n" % (e,))
        took = []
    if not took:
        return 0
    saved = []
    for name, size, note in took:
        if size < 0:
            console.write("drop failed: %s: %s\n" % (name, note))
        else:
            saved.append(name)
            console.write("saved %s (%d bytes)%s\n"
                          % (name, size, " - replaced" if note else ""))
    if ui.current() is repl_screen:
        repl._prompt()               # the lines went in above the prompt
    elif not saved:
        ui.alert("could not save the dropped file")
    elif len(saved) == 1:
        # the panel is a fixed width and a label is not clipped to it, so
        # a long name is cut here rather than drawn off the end of it
        ui.alert("saved " + (saved[0][:26] + "..."
                             if len(saved[0]) > 29 else saved[0]))
    else:
        ui.alert("saved %d files" % len(saved))
    return len(saved)


# Armed by framebench.py; see _tick(). None costs one `is None` test a
# frame, which is why it can live in the real loop rather than in a
# bench's copy of it.
profile = None
def boot_splash():
    """The startup sting and screen, as the prefs ask for them.

    The boot calls this itself everywhere but the WEB, where a browser
    starts its AudioContext suspended until a click and a sting played
    before one is simply lost. There the page holds a play button over
    the canvas, and its click resumes the audio and THEN calls this
    (bindings/tulip2/web/index.html). Netted: a boot must not fail for
    want of a picture."""
    try:
        import prefs
        import splash
        import stings
        bs, bp = prefs.get("boot_sound", True), prefs.get("boot_screen", True)
        if bs or bp:
            splash.start(stings.preset(stings.STARTUP), sound=bool(bs),
                         screen=bool(bp), bg=CONSOLE_BG)
    except Exception as e:          # noqa: BLE001
        print("splash: %s" % e)


def _cache_builtins():
    """Put the C modules in sys.modules, so `import time` INSIDE A
    FUNCTION is a dict hit and not a disk search.

    MEASURED ON THE P4X, 2026-10-04: a function-local `import time` or
    `import os` cost 39-40 ms EVERY CALL, against 94 us for `import
    splash`. A builtin module is not in sys.modules, so each import of
    one walks sys.path -- '', .frozen, /lib, /, /sd, /sd/lib -- stat'ing
    for a .py and .mpy in every entry before falling back to the C
    module, and with the card mounted on the SDMMC controller the radio
    shares, those stats crawl exactly while the radio is joining.
    wifi.poll() did two of them a frame and the boot ran at 7 fps for
    the length of the join, which is the length of the startup screen
    (tulip.boot_frames named it). Function-local imports are all over
    this tree and every World app, so the fix is the cache and not a
    sweep: once a module is in sys.modules the search never runs."""
    for name in ("time", "os", "sys", "gc", "socket", "select", "json",
                 "struct", "math", "random", "binascii", "hashlib", "re",
                 "io", "errno", "machine", "network", "micropython",
                 "collections"):
        if name in sys.modules:
            continue
        try:
            sys.modules[name] = __import__(name)
        except ImportError:
            pass


# THE BOOT'S FIRST FRAMES, STAGE BY STAGE: for BOOT_PROF_FRAMES frames
# after boot, _tick stamps the clock after every poll and keeps the
# deltas here, one tuple a frame, in microseconds, in this order:
# surfer.tick, splash.tick, usb-display+mouse, midi+synth, wifi, bt,
# clock, task, net, keys+disk+audiodev, ui.tick. A diagnostic that is
# always on, because the thing it measures -- what the machine is doing
# while the startup screen plays -- happens once, before anyone can
# type `tulip.profile = ...`: the boot splash stuttered at 6 fps on the
# P4X while the same splash from the prompt ran at 60, and this is how
# the stage holding the frame was named. `tulip.boot_frames` to read.
BOOT_PROF_FRAMES = 400
boot_frames = []


def build_line():
    """THE WHOLE BANNER, in one line, the same on every target:

        Welcome to Tulip 2 🌷 20260818-18 TULIP_P4

    The VERSION carries the date now, so the build timestamp and the
    sha came off the line: three spellings of "which build" is a boot
    nobody reads, and the one that is readable AND orderable won.
    settings' Update tab still shows all four fields for whoever wants
    the detail. A build with no VERSION — no git, a shallow clone —
    falls back to the old `build <stamp> <sha>` form, because a machine
    must still name itself somehow.

    It was four lines and a module list, and a boot that says six things
    is a boot nobody reads -- the one fact worth having on screen every
    time is WHICH BUILD THIS IS. Everything else that used to print here
    either never changes (the resolution), is reachable at the prompt
    (`ui.modules()`, `pysh.ls`), or is a hint rather than a fact. What
    survives is the exceptions: a boot note now prints only when
    something went WRONG, because a silent failure is worse than a
    second line.

    build_info is generated on every build (tools/gen_build_info.py) and
    frozen by the shared manifest, so a flashed board and a deployed page
    can say what they are -- otherwise both look exactly like the version
    before them, which is the whole problem this answers.

    A build without the module says so rather than raising: this runs
    before there is anywhere to report an exception to, and a machine
    that will not boot because it cannot name itself is a bad trade.
    """
    bits = ["Welcome to Tulip 2", "\U0001F337"]
    try:
        import build_info
    except ImportError:
        bits.append("build unknown")
        return " ".join(bits)
    # VERSION is the name -- YYYYMMDD-N, what OTA and TULIP WORLD
    # compare, wearing its own `+` when the tree was dirty; getattr
    # because a build_info frozen before the field existed is exactly
    # the machine an upgrade prompt most needs to reach.
    if getattr(build_info, "VERSION", None):
        bits.append(build_info.VERSION)
    else:
        bits.append("build " + build_info.BUILD)
        if build_info.COMMIT:
            bits.append(build_info.COMMIT)
    if build_info.TARGET:
        bits.append(build_info.TARGET)
    return " ".join(bits)


def _audio_in_at_boot(c_amy):
    """Open the mic on iOS, which is where the machine's glass is also
    its only jack — a Tulip you can filter, delay and granulate live
    sound through, without a cable or a preference to find first.

    ONLY where the platform asks PERMISSION for it, which is the whole
    reason this is a boot step rather than a default in the driver: iOS
    puts up its dialog on the first open, and the honest moment for
    that question is while somebody is looking at the machine they just
    started. A laptop opens the capture device with no dialog at all
    and would simply be listening, unasked, for ever — so the desktop
    keeps `c_amy.audio_in(True)` as something you type.

    `surfer.screen_keyboard()` is the platform test the whole iOS layer
    already keys off (the bar's kb/pd buttons, vpad): it answers None
    wherever the input is not the glass. And the DIALOG IS ASKED FOR
    ONCE — iOS remembers the answer, so a refusal is not re-asked every
    boot; a machine that nags is a machine people delete.

    A refusal costs nothing but the mic: audio_in comes back False, the
    device is reopened playback-only, and everything else about the
    synth is exactly as it was."""
    try:
        import surfer
        if surfer.screen_keyboard() is None:
            return
        c_amy.audio_in(True)
    except Exception as e:
        # never take the boot down for a microphone
        print("audio in: %s" % e)


def main():
    _cache_builtins()        # before anything polls: see its docstring
    surfer.init(W, H)
    # BOTH ways out, and each has a reader the other has not: stdout is
    # the serial console on the board (so a flash can be confirmed before
    # the panel is even up) and the page's console.log in a browser,
    # while the glass is what somebody sitting in front of the machine
    # reads. This one goes out before anything that can fail.
    print(build_line())

    # The user's filesystem, then their settings — both BEFORE the console
    # exists, because the console's font and its background are settings.
    # Neither is worth failing a boot over: a read-only home or a broken
    # settings file leaves the defaults and says so once there is
    # somewhere to say it.
    # A BOOT NOTE IS AN EXCEPTION NOW, not a running commentary: the
    # banner is one line, so anything else on screen means something did
    # not go the way it should. Where the user directory IS is reachable
    # at the prompt (`pysh.pwd`, `ls`) and never changes between boots.
    boot_notes = []
    try:
        import fs
        fs.setup()
    except Exception as e:      # a read-only or missing home is not fatal
        boot_notes.append("files: unavailable (%s)" % e)
    # A mounted card is an EVENT worth one line — someone put it there —
    # where an empty slot is the resting state and says nothing.
    try:
        import sd
        if sd.path():
            total, free = sd.info(sd.path())
            boot_notes.append("sd: %s mounted, %d MB free"
                              % (sd.path(), free // (1024 * 1024)))
    except Exception:           # noqa: BLE001 -- the note must not cost a boot
        pass
    # examples/ in the drawer: C programs to read and change (cc.py).
    # Written once, when the folder is not there, so this is a stat.
    try:
        import cc
        cc.examples()
    except Exception:           # noqa: BLE001 -- examples must not cost a boot
        pass
    import prefs
    prefs.load()
    # THE USB GADGET PORT, from what prefs say it should offer. Before
    # the console exists on purpose: the port's descriptor is built
    # from these and the computer at the other end enumerates it now,
    # so the serial port is there for the boot banner. Netted -- a
    # build with no gadget has no c_usb, and a computer's port is not
    # a reason a machine fails to boot.
    try:
        import c_usb
        c_usb.start(**_usb_classes())
    except Exception:          # noqa: BLE001 -- see above
        pass
    ui.fit_fonts()              # a 1024 default grows on a bigger screen
    ui.FONT_SMALL = prefs.get("font_small")
    ui.FONT_MID = prefs.get("font_mid")
    ui.FONT_BIG = prefs.get("font_big")
    ui.FONT_MONO = prefs.get("font_mono")
    # ...and a saved face this build has not got falls back to the
    # default. A settings file that PARSES but names a font that no
    # longer exists used to die three lines further down, at
    # surfer.font(ui.FONT_MONO) — before the console it is configuring
    # exists, so the traceback went to the serial port and the panel
    # stayed black. Measured on the bench: a P4X remembering `mono16g`
    # from before the font cull.
    boot_notes.extend(ui.check_fonts())
    # the saved backlight, now that surfer.init() has brought the panel
    # up. A brightness you have to set again every power cycle is not a
    # setting, which is the whole reason panel.py exists.
    try:
        import panel
        panel.restore()
    except Exception as e:      # noqa: BLE001 — never fail a boot for this
        boot_notes.append("brightness: unavailable (%s)" % e)
    ui.chrome_font()        # after init(), and after prefs picked the face
    bg = prefs.get("console_bg")
    if bg is not None:
        global CONSOLE_BG
        CONSOLE_BG = bg

    # The console font, and the grid sized FROM it. This has to come after
    # the settings above: cols/rows are W/H divided by the cell, so
    # computing them against the default face and then drawing with the
    # user's gives a grid that covers part of the screen — a purple box
    # 80% of the way across, with the text wrapping early inside it.
    # ...and rows against ui.APP_H, not H: the task bar owns the bottom
    # strip permanently, and a grid sized to the whole screen would put
    # its last line (the one you are typing on) behind it.
    cell = surfer.font(ui.FONT_MONO)
    cols, rows = W // max(1, cell.cell_w), ui.APP_H // max(1, cell.cell_h)

    # module globals: app/hosts reach these as tulip.console / .screen / .repl
    global console, screen, repl, repl_screen
    # The REPL is app #0 — the one you switch back to, and the one whose
    # presence means "no app is running". Everything else is a UIScreen
    # alongside it (ui.py).
    repl_screen = ui.UIScreen("repl")
    console = Console(cols, rows, parent=repl_screen.group)
    console.write(build_line() + "\n")
    # THE SERIAL MIRROR GOES ON HERE, banner already delivered both
    # ways (stdout got its own print above, the glass the write above),
    # so nothing is said twice. Device only — the desktop's stdout is
    # make test's to read, and its explicit prints are that mirror.
    console.mirror = sys.platform == "esp32"
    # ...AND THE GADGET PORT IS A SECOND SERIAL TERMINAL, on the device
    # builds that have one (drivers/usb_gadget.c, `make ... USB=cdc`).
    # Its RX already lands in sys.stdin from C, where _Stdin below picks
    # it up; TX is this: a stream os.dupterm hands every stdout write
    # to, so the mirror above, a traceback and the raw REPL a double-^C
    # bails to all reach the cable. Netted, and a build with no CDC
    # answers None: a machine must not fail to boot for want of a port.
    try:
        import os
        import c_usb
        _cdc = c_usb.cdc()
        if _cdc is not None:
            os.dupterm(_cdc)
    except Exception:          # noqa: BLE001 — a convenience may not throw
        pass

    # UI layer sits in front of the console text, tulip-style
    screen = UIScreen()
    repl_screen.present()

    # AMY, the synth. Two drivers behind one module: on device the
    # AMYboard shell hangs off I2S/I2C/UART (drivers/amy_p4.c) and start()
    # probes for its codec, quietly declining when it isn't wired, so the
    # same firmware boots either way. On the desktop it is miniaudio and
    # the default output device (drivers/amy_desktop.c). Web has no c_amy.
    try:
        import c_amy
        if not c_amy.start():
            # only the FAILURE is worth a line: a synth that came up is
            # the expected case and says nothing you cannot hear
            console.write("AMY: no AMYboard shell detected\n")
        _audio_in_at_boot(c_amy)
    except ImportError:
        pass

    # WHICH device and WHICH port, where that is a question at all — the
    # mac menu bar's Devices menu. install() joins the bar SDL made a
    # moment ago (surfer.init at the top of main); apply_saved() resolves
    # the names the prefs remember against what is plugged in right now.
    # Both no-op everywhere else by asking whether the binding is there
    # rather than by naming a platform. Netted, because a machine that
    # will not boot because it could not find a microphone is a worse
    # machine than one with the wrong output selected.
    # Bound explicitly, because _tick closes over this name: unbound is
    # a NameError sixty times a second on a build with no menu — the
    # same trap `synth` below already carries a note about.
    audiodev = None
    try:
        import audiodev as _audiodev
        _audiodev.apply_saved()
        _audiodev.install()
        audiodev = _audiodev
    except Exception as e:
        print("devices: %s" % e)

    # The AMY resource allocator (python/synth.py). reset() here is what
    # makes a SOFT RESET clean: Ctrl-D throws away every Python object,
    # so the registry comes back empty while AMY — running in C — still
    # holds whatever the last session's apps set up. Without it the first
    # allocation of the second boot lands on a synth that is still
    # configured, and possibly still sounding.
    try:
        import synth
        synth.reset()
        vol = prefs.get("volume")
        if vol is not None and vol != 1.0:
            synth.send(volume=vol)
    except ImportError:
        # bound explicitly, because _tick closes over this name: unbound
        # is a NameError sixty times a second on a build with no AMY.
        synth = None

    # Rejoin the saved network, if there is one. This RETURNS AT ONCE —
    # associating happens over the next few seconds in wifi.poll(), on
    # the tick, so the console and the panel come up now rather than
    # after DHCP. A board with no radio or no saved network says nothing.
    task.reset()      # Ctrl-D dropped every generator; don't step the dead

    wifi.start()
    bt.start()       # the Bluetooth keyboard, iff the pref says so
    # the launcher's scan of the drawer, a module a frame, a moment after
    # the console is up -- so the first tap on the tulip button opens the
    # list as fast as every later one (ui.warm_launcher)
    # ...but NOT under the startup screen: the scan's first step is the
    # drawer's listing (half a second on a mounted card) and every step
    # after it reads a file, 23-40 ms each on the P4X -- stepped under
    # the splash they halved its frame rate. It waits until that is
    # done; the first tap on the tulip button is still seconds away.
    def _warm():
        if splash.running():
            task.after(300, _warm)
        else:
            task.run(ui.warm_launcher())
    task.after(1500, _warm)

    for note in boot_notes:
        console.write(note + "\n")

    ns = {"surfer": surfer, "screen": screen, "console": console}
    repl = Repl(console, ns)
    global prompt
    prompt = repl               # what a test reaches for, like `frame`
    ns["repl"] = repl

    # pysh at the prompt: `ls` bare, `cd("x")`, `cat("f")`. Its output has
    # to reach the console rather than the serial terminal, so hand it the
    # REPL's print — the module keeps the builtin otherwise.
    try:
        import pysh
        pysh.echo = repl._print
        for _n in ("ls", "pwd", "cd", "cat", "head", "cp", "mv", "rm",
                   "mkdir", "rmdir", "df", "man"):
            ns[_n] = getattr(pysh, _n)
        ns["pysh"] = pysh
        ns["clear"] = _Clear(console)
    except ImportError:
        pass

    # `reboot` at the prompt. Not inside the pysh guard above: it needs
    # nothing from the file shell, and a build without pysh should still
    # be able to restart the machine.
    ns["reboot"] = _Reboot(console)
    # `share` / `unshare` bare: the SD card to the computer on the gadget
    # port and back (python/usbdisk.py, its handover rule). Only where
    # there is a gadget; the words simply do not exist elsewhere.
    if usbdisk is not None:
        ns["share"] = _UsbShare(console, True, "share")
        ns["unshare"] = _UsbShare(console, False, "unshare")
        ns["share_sd"] = _UsbShare(console, True, "share_sd")
        ns["unshare_sd"] = _UsbShare(console, False, "unshare_sd")
        ns["format_sd"] = _FormatSD(console)
    # `shot` at the prompt — a PNG of the screen, into the working
    # directory, saying where it went.
    ns["shot"] = _Shot(console)
    # `play("song.mp3")`, and `audiofile.stop()` / .pause() / .resume()
    ns["play"] = audiofile.play
    ns["audiofile"] = audiofile
    # `run("gamma9001")` — start an app over, every time. See ui.run:
    # `import` only ever runs a module once, so it cannot restart a
    # quitted app or pick up an edit.
    ns["run"] = ui.run
    ns["midi"] = midi
    # `tulip` and `amy` are there from boot, so `tulip.battery()` or
    # `amy.send(...)` is the first thing typed rather than the second.
    # tulip is THIS module, taken out of sys.modules -- `import tulip`
    # here is harmless (the name is already claimed) but says the wrong
    # thing to a reader. amy is the one synth.py imported, under its
    # guard of that same name; where there is no AMY the word is absent.
    ns["tulip"] = sys.modules.get("tulip") or sys.modules[__name__]
    if synth is not None and getattr(synth, "amy", None) is not None:
        ns["amy"] = synth.amy

    # the editor: `edit` bare for a blank one, edit("file.py") for a
    # file, edit("folder") for its main.py — and `editor` is the same
    # word for whoever thinks of the app's name. See _Edit.
    ns["edit"] = ns["editor"] = _Edit(console)
    ns["hexdump"] = _Hexdump(console)

    # `friend` bare at the prompt — the code-writing helper, at the
    # drawer you are standing in.
    ns["friend"] = _Friend(console)
    # ...and `fix` is what the crash handler tells you to type. It is
    # bound unconditionally, so a machine with no friend answers the
    # word rather than raising NameError at somebody who was told to
    # type it.
    ns["fix"] = _Fix(console)
    ns["world"] = _World(console)
    # ...and the rest of the machine's front doors, each a bare word.
    # See _Launch; settings also takes a tab name.
    for _app in ("pixie", "atlas", "settings", "files", "voices", "rack"):
        ns[_app] = _Launch(_app, console)

    import os

    def env(name):
        """**Only the unix port has `os.getenv`.** MicroPython's esp32 `os`
        does not, so a bare call here is an AttributeError on the way up —
        and this runs before there is a console, so what you get is a
        board that drops to the serial REPL with a traceback and never
        draws anything.

        That happened: two of the four reads below went in without the
        guard the other two had, and nothing caught it, because every test
        in this repo runs on the desktop where the call works. One helper
        rather than four guards, so the next one cannot be missed.

        Everything read through here is a DESKTOP-ONLY hook — the smoke
        test's scripted REPL input and the screenshot gallery — so on
        device they are all correctly absent."""
        return os.getenv(name) if hasattr(os, "getenv") else None

    # THE TERMINAL IS A KEYBOARD, on the targets that have one. Off with
    # TULIP_STDIN=0 — a desktop where something else wants stdin, or a
    # harness that would rather this stayed out of the way.
    # Made everywhere all the same: it is where paste() puts its text.
    global _typed
    host_keys = _typed = _Stdin()
    if env("TULIP_STDIN") == "0":
        host_keys.poll = None
    elif host_keys.ready():
        # TO STDOUT, where the person who could use it is looking.
        # Nobody discovers this by staring at the window, and the
        # window is the only place the banner goes.
        print("stdin: this terminal is a keyboard too - type or "
              "paste, Enter sends")

    feed = env("SURF_REPL_FEED")
    shot = env("SURF_SHOT")
    # Which frame to shoot, and whether to stop afterwards. Both exist for
    # the screenshot gallery (tools/shoot_apps.py): an animated app wants
    # more frames before it looks like itself, and an app that never quits
    # would otherwise hold this loop to its frame cap once the picture has
    # been taken. `make test` passes neither and behaves exactly as before.
    shot_at = int(env("SURF_SHOT_FRAME") or 10)
    shot_quit = bool(env("SURF_SHOT_QUIT"))

    # THE STARTUP SCREEN AND THE STING (python/splash.py, python/stings.py),
    # over the REPL that is already up underneath, crossfading into it as
    # the tail dies. Two prefs, each a switch on settings' Startup tab.
    # Never under the headless harness (a scripted run, SURF_REPL_FEED):
    # a test reading the framebuffer at frame 10 must not find a black
    # screen with a tulip on it. TULIP_SPLASH=1 forces it there, =0 skips
    # it anywhere. Netted: a boot must not fail for want of a picture.
    # ON THE WEB THE PAGE STARTS IT, from the click on its play button:
    # audio there is silent until a gesture, so a sting at boot is lost.
    import splash
    _want = env("TULIP_SPLASH")
    if sys.platform != "webassembly" and (
            _want == "1" or (_want != "0" and not feed)):
        boot_splash()
    state = {"frames": 0, "last_crash": None, "repeats": 0}
    pad_cursor = ui.PadCursor()      # a gamepad's d-pad at the prompt

    # Web: writes land in memory and reach IndexedDB only on syncfs, so
    # flush on a divider. ~2s at 60fps, tulipcc's approach — emscripten's
    # autoPersist alone drops the last edits often enough to matter.
    fs_sync_every = 120 if sys.platform == "webassembly" else 0

    def _tick():
        """The frame's real work; False when the host wants to quit."""
        global app_frame
        # FRAME PROFILING, off unless something arms it. `tulip.profile`
        # is a callable given four microsecond stamps a frame — entry,
        # after surfer.tick(), after the polls, after the app's frame —
        # and framebench.py is what reads them.
        #
        # It has to be HERE rather than in a bench's own loop, because
        # the question it exists to answer is about the real one: a
        # `surfer.tick()` that measures 16.5 ms with nothing to do is
        # mostly a WAIT (wait_frame, one vsync at the host's 60 fps
        # pacing), and a wait and a cost are indistinguishable in a
        # total. Splitting them is the whole point.
        prof = profile
        bp = [time.ticks_us()] if state["frames"] < BOOT_PROF_FRAMES else None
        t0 = bp[0] if bp else (time.ticks_us() if prof else 0)
        # TOUCH HANDLERS RUN IN HERE, dispatched from C, and they are
        # app code: the blame-is-the-app-on-screen rule, applied to
        # allocation. A synth made inside one is stamped with the app
        # on screen, so `UIScreen.quit` can sweep it — see
        # synth.owner(). Two dict writes a frame; the chrome's own
        # handlers never allocate, so the blunt attribution costs
        # nothing.
        scr = ui.current()
        owning = synth is not None and scr is not None
        prev = synth.owner(scr.name) if owning else None
        # THE POINTER MOVES BEFORE THE COMPOSE, not after it. After it,
        # the arrow drew where the mouse was a frame ago -- and for a
        # Bluetooth mouse two: its reports are Python (bt.py) and wait
        # for the GIL, which surfer.tick() holds, so they are let in
        # just AFTER the tick returns, which is exactly when the arrow
        # used to be placed. Here every report the last frame queued has
        # been applied, and this frame shows it.
        if _mouse is not None:
            _mouse_tick()
        try:
            alive = surfer.tick()
            if bp:
                bp.append(time.ticks_us())
            splash.tick()            # the startup screen, while it is up
            if bp:
                bp.append(time.ticks_us())
        finally:
            if owning:
                synth.owner(prev)
        if not alive:
            return False
        # THE USB CAMERA'S SHUTTER, right here and nowhere else: the
        # frame surfer just presented is complete and nothing draws
        # into its buffer until the next compose, so this is the one
        # moment a picture of it has no tear in it (drivers/usb_gadget.c,
        # the UVC section). A no-op unless a computer is watching.
        if usb_video is not None:
            usb_video()
            _usb_display_poll()
        if bp:
            bp.append(time.ticks_us())
        t1 = time.ticks_us() if prof else 0
        console.sync_bar()
        # Incoming MIDI, drained from the driver's ring and handed to
        # whoever subscribed (python/midi.py). Before ui.tick(), so an
        # app's frame sees this frame's controller moves rather than
        # last frame's.
        midi.poll()
        # ...and the machine's MUSICAL clock, for an app scheduling what
        # it has not decided yet (synth.Ticks). It belongs HERE rather
        # than in ui.tick() precisely so it outlives being switched away
        # from: a music box's pattern keeps playing in C when its frame
        # stops, and the code choosing that pattern has to keep running
        # with it or the app goes quiet a bar after you look away.
        if synth is not None:
            synth.tick_poll()
            # ...and amy's overload failsafe, which resets the whole synth
            # to keep the machine responsive under too much polyphony and
            # used to do it in silence: every app's patterns and patches
            # are put back from synth's registry, and the console is told.
            said = synth.overload_poll()
            if said:
                console.write(said + "\n")
        # ...and the radio, for the same reason and in the same shape:
        # associating plus DHCP takes SECONDS, and a wait here would
        # freeze the panel and every running app for the duration. This
        # is a state machine that answers "has it landed yet".
        if bp:
            bp.append(time.ticks_us())
        wifi.poll()
        if bp:
            bp.append(time.ticks_us())
        bt.poll()
        # ...and the time. A board with no RTC battery boots at
        # 2000-01-01 and should not have to be told to find out what
        # time it is: this watches for the radio coming up and asks an
        # NTP server, in the same one-datagram-per-tick shape. A no-op
        # where the host owns the clock.
        if bp:
            bp.append(time.ticks_us())
        clock.poll()
        # ...and the general version of the same idea: timers and tasks
        # an app parked with task.after()/task.run(). See task.py — the
        # scheduler is what lets a slow thing be written as a sequence
        # instead of as a callback maze, on every target including web.
        if bp:
            bp.append(time.ticks_us())
        # a sound file: decode a little more of it (audiofile.py)
        audiofile.poll()
        task.poll()
        # ...and any transfer in flight. net.poll does whatever will not
        # block and returns: a whole HTTPS GET measured 384 ms on the
        # P4X, which is 23 frames of a picture that does not move.
        if bp:
            bp.append(time.ticks_us())
        net.poll()
        if bp:
            bp.append(time.ticks_us())
        # ...and the TERMINAL, which on a desktop is a second keyboard —
        # the one with a clipboard behind it. Same shape as every poll
        # above: take what is there, never wait for what is not. See
        # _Stdin for why it is metered rather than shovelled in.
        host_keys.tick()
        # ...and a disk the computer has EJECTED, which is the moment it
        # is this machine's again: usbdisk mounts it back and says so.
        if usbdisk is not None:
            for name in usbdisk.poll():
                console.write("the %s card is back\n" % name)
        # ...and the mac menu bar, whose Devices menu can only LATCH a
        # choice: its action fires inside SDL's pump, which is inside
        # the surfer.tick() above, so acting there would tear the audio
        # device down from the middle of a frame. Same shape as every
        # poll here — take what is there, never wait for what is not.
        if audiodev is not None:
            audiodev.poll()
        t2 = time.ticks_us() if prof else 0
        if bp:
            bp.append(time.ticks_us())
        ui.tick()                    # the active app's frame, if any
        if bp:
            bp.append(time.ticks_us())
            boot_frames.append(tuple(time.ticks_diff(bp[i + 1], bp[i])
                                     for i in range(len(bp) - 1)))
        if prof:
            prof(t0, t1, t2, time.ticks_us())
        if fs_sync_every and state["frames"] % fs_sync_every == 0:
            import fs
            fs.sync()
        # Keys go to whoever is on screen. The REPL only reads them when
        # it IS the current app — otherwise it would drain the queue an
        # app is about to read, and typing would land at a prompt nobody
        # can see.
        if ui.current() is repl_screen:
            # ...and a gamepad's d-pad walks the prompt's cursor and its
            # history, the same as it walks the editor's caret. Polled
            # only while the REPL is the app on screen, for exactly the
            # reason the key queue is: a game reads the pad itself.
            for kind, text, shift, _ctrl in list(surfer.keys()) + pad_cursor.poll():
                repl.key(kind, text, shift)
        if app_frame is not None and app_frame() is False:
            app_frame = None
        return True

    def _crash(e):
        """An app threw. Kill THAT app, not the machine.

        An app's exception reaches us from two places and both are inside
        _tick(): its frame() by way of ui.tick(), and its touch handlers,
        which surfer dispatches from inside surfer.tick(). Neither can be
        caught closer to the app without wrapping every callback, so the
        HOST is where it has to be caught — one try around the frame, the
        same shape as the REPL's own try around exec().

        Who to blame is a heuristic and deliberately a blunt one: the app
        on screen. A frame() belongs to it by definition, and a touch
        lands on visible nodes, so a hit is its own or the chrome's — and
        chrome that throws will be blamed on the innocent app in front of
        it. That trade is worth taking: leaving a machine dead is worse
        than quitting one app too many, and the traceback names the real
        file either way.
        """
        buf = io.StringIO()
        sys.print_exception(e, buf)
        tb = buf.getvalue()
        scr = ui.current()
        who = None
        what = None
        failed = ui.failed_launch(e)
        if failed is not None:
            # A LAUNCH that threw: ui has already put the half-built app
            # away, and the app on screen is an innocent bystander.
            who = what = failed
        elif scr is not None and scr is not repl_screen:
            who = scr.name
            # The FOLDER name, not the bar's: a repair opens a folder,
            # and the bar has de-duplicated a second instance to
            # "edit 2". ui remembers it for exactly this.
            what = scr.app
            # quit() runs the app's own quit hook — the hook of an app
            # that has just proved it can throw — so it gets its own net.
            # A hook that fails must not stop the app being torn down.
            try:
                scr.quit()
            except Exception as e2:
                sys.print_exception(e2, buf)
                tb = buf.getvalue()
        # A crash with nobody to blame (the REPL is on screen, or the
        # chrome threw with no app up) would otherwise repeat every frame
        # at 60 fps and bury the console under one traceback. Say it once.
        head = ("%s crashed:\n" % who) if who else "crashed:\n"
        if who is None and state["last_crash"] == tb:
            state["repeats"] += 1
            if state["repeats"] == 1:
                console.write("... repeating, further copies hidden\n")
                console.present()
            return
        state["last_crash"] = tb if who is None else None
        state["repeats"] = 0
        console.write(head + tb)
        if not console.mirror:         # the mirror already carried it
            print(head + tb, end="")
        # WHAT DIED, WHERE SOMETHING ELSE CAN READ IT. The traceback has
        # been printed and the screen is about to go back to the prompt,
        # and until now that was the end of it — the app that WROTE the
        # broken line never heard. Recorded for friend, and offered right
        # here, because after a crash the prompt is where you are
        # standing and a traceback with no next move is a dead end.
        if what:
            ui.note_crash(what, who, tb)
            if ui.repairable(what):
                console.write(
                    "`fix` and friend will try to repair %s, or "
                    "`edit(\"%s/main.py\")` to look at it yourself.\n"
                    % (what, what))
        # Back to the prompt: the dead app's scene is gone, but if it was
        # not the app on screen that died the console is still behind
        # whatever is.
        if ui.current() is not repl_screen:
            repl_screen.present()
        console.present()
        repl._prompt()

    def _frame():
        """One tick of Tulip 2; False when the host wants to quit."""
        if not ui.due():
            return True          # web: a rAF the frame rate did not want
        # AN EXCLUSIVE APP STARTED WITH begin() HAS THE FRAME (the web,
        # where tulip.exclusive cannot block): pump it and do nothing
        # else, which is what "every other app is suspended" means when
        # the host loop is not one call deep inside the runner.
        xmod = sys.modules.get("exclusive")
        if xmod is not None and xmod.live():
            try:
                host_keys.tick()     # a paste, while it has the keys
                xmod.pump()
            except Exception as e:
                _crash(e)
            state["frames"] += 1
            return True
        try:
            alive = _tick()
        except Exception as e:
            _crash(e)
            alive = True             # the machine survives its apps
        state["frames"] += 1
        if feed and state["frames"] == 5:
            repl.feed(feed)
        if shot and state["frames"] == shot_at:
            surfer.screenshot(shot)      # whatever is on screen by now
            if shot_quit:
                return
        # A scripted run ends when the app under test has finished — it
        # quits itself and hands the screen back — rather than at a fixed
        # frame. Apps share this loop now instead of blocking it, so a
        # fixed exit would cut them off mid-run (it cut fontshow off
        # before its own per-page screenshots). The frame cap is the
        # backstop for an app that never quits.
        # ...but never before the frame it was asked to photograph.
        if feed and state["frames"] > max(10, shot_at if shot else 0):
            if ui.current() is repl_screen or state["frames"] > 600:
                return False
        return alive

    # Pace the host loop. Without this a tick with nothing damaged costs
    # ~0.02 ms and the loop below spins, holding a core at ~99% for no
    # frames anyone sees. See ui.HOST_FPS.
    ui.release_frame_rate()

    global frame
    frame = _frame






    if sys.platform == "webassembly":
        # the browser owns the loop; looping here would wedge the VM.
        return

    # Single Ctrl-C interrupts the running app (handled in Repl._run) or
    # just echoes ^C at an idle prompt. A SECOND Ctrl-C within 1.5 s
    # exits tulip to the raw serial REPL — that path must stay reachable
    # or serial automation (and mpremote) is locked out while tulip runs,
    # which is exactly the bug this replaced.
    last_int = 0
    while True:
        try:
            if not frame():
                break
        except KeyboardInterrupt:
            now = time.ticks_ms()
            # THE DOUBLE-TAP IS UNCONDITIONAL and checked FIRST: it is
            # the panic button, and it must work even when the app on
            # screen has claimed single ^C below — an editor stuck in
            # its own loop can eat re-injected keys for ever, but it
            # cannot eat this.
            if last_int and time.ticks_diff(now, last_int) < 1500:
                console.write("^C -> serial REPL (Ctrl-D reboots back into tulip)\n")
                break
            # ...AND SO IS A ^C THAT SERIAL AUTOMATION FOLLOWS AT ONCE.
            # mpremote sends ONE "\r\x03" and then "\r\x01" for the raw
            # REPL a few ms later, so the double-tap never comes and the
            # ^A used to be typed into the Tulip prompt ("could not
            # enter raw repl"). Bytes on the serial stdin right behind
            # the ^C mean a program is talking: leave them UNREAD and
            # go, so the REPL that takes over reads the ^A itself. A
            # person at a serial terminal does not type within a tenth
            # of a second of ^C; a USB keyboard never reaches stdin.
            if sys.platform == "esp32" and _typed is not None \
                    and _typed.coming(150):
                console.write("^C -> serial REPL (Ctrl-D reboots back into tulip)\n")
                break
            last_int = now
            # AN APP MAY CLAIM SINGLE ^C (`wants_interrupt` on its
            # screen — the editor, where ^C is copy). The drivers still
            # interrupt the VM (they must: when a runaway loop has the
            # machine stuck, the key queue is dead and this wire is the
            # only one left), so the claim is honoured HERE, by putting
            # the chord back into the queue as the \x03 the app's keymap
            # expects and not presenting the REPL. The runaway-loop
            # rescue is untouched: code typed at the prompt runs with
            # the REPL current, which never claims.
            cur = ui.current()
            if cur is not repl_screen and getattr(cur, "wants_interrupt",
                                                  False):
                surfer._key(surfer.KEY_TEXT, "\x03", False)
                continue
            # apps no longer block the loop, so ^C is not how you leave
            # one — but it should still get you back to the prompt.
            if cur is not repl_screen:
                repl_screen.present()
            console.write("^C  (again within 1.5s for serial REPL)\n")
            repl._prompt()


main()
