# Tulip 5 — the on-screen environment that boots on the device. For now
# this is a copy of surfer's repl.py (the REPL/UIScreen primitive) with a
# Tulip 5 welcome; the application layer grows here on top of surfer.
#
# Boots on the panel; `import tulip` at the raw REPL comes back to it.
import io
import sys
import time

import surfer

W, H = 1024, 600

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

    def __init__(self, cols, rows, font=None, x=0, y=0):
        self.cols, self.rows = cols, rows
        self.fg = surfer.rgb(255, 255, 255)   # white on black — BigBlue terminal
        self.bg = surfer.rgb(0, 0, 0)
        if font is not None:
            self.grid = surfer.textgrid(cols, rows, self.fg, self.bg, font)
        else:
            self.grid = surfer.textgrid(cols, rows, self.fg, self.bg)
        self.grid.x_pos = x
        self.grid.y_pos = y
        surfer.screen().add(self.grid)
        self.row = 0
        self.col = 0

    def _newline(self):
        self.col = 0
        if self.row >= self.rows - 1:
            self.grid.grid_scroll(1)
        else:
            self.row += 1

    def write(self, s):
        for ch in s:
            if ch == "\n":
                self._newline()
            else:
                if self.col >= self.cols:
                    self._newline()
                self.grid.set_cell(self.col, self.row, ch, self.fg, self.bg)
                self.col += 1

    def show_input(self, prompt, line, cursor):
        text = prompt + line
        self.grid.set_row(self.row, text)
        ccol = len(prompt) + cursor
        if ccol < self.cols:
            under = text[ccol] if ccol < len(text) else " "
            self.grid.set_cell(ccol, self.row, under, self.bg, self.fg)

    def commit_input(self, prompt, line):
        self.grid.set_row(self.row, prompt + line)
        self._newline()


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
        self.c.write("objects: surfer, screen\n")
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
            print("^C interrupted at:\n" + tb, end="")
            self.c.grid.detach()
            surfer.screen().add(self.c.grid)
        except Exception as e:
            # sys.print_exception needs a native stream on the unix port
            buf = io.StringIO()
            sys.print_exception(e, buf)
            self.c.write(buf.getvalue())

    def key(self, kind, text, shift):
        if kind == surfer.KEY_TEXT:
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


def main():
    surfer.init(W, H)
    print("Welcome to Tulip 5")

    # TULIP's console font: BigBlue Terminal Plus, 8x12, no antialiasing,
    # loaded at runtime (surfer.font). Falls back to surfer's default if
    # the blob module isn't on the path.
    try:
        import bigblue_font
        font = surfer.font(bigblue_font.FONT)
    except (ImportError, ValueError):
        font = None

    white, black = surfer.rgb(255, 255, 255), surfer.rgb(0, 0, 0)
    cell = surfer.textgrid(1, 1, white, black, font) if font \
        else surfer.textgrid(1, 1)
    cols, rows = W // max(1, cell.w), H // max(1, cell.h)
    cell.destroy()

    # module globals: app/hosts reach these as tulip.console / .screen / .repl
    global console, screen, repl
    console = Console(cols, rows, font)
    console.write("Welcome to Tulip 5 (%dx%d)\n" % (W, H))

    # UI layer sits in front of the console text, tulip-style
    screen = UIScreen()

    # AMY, the synth: on the device the AMYboard shell hangs off
    # I2S/I2C/UART (drivers/amy_p4.c). start() probes for the shell's
    # codec and quietly declines when it isn't wired, so the same
    # firmware boots with or without it. Desktop/web have no c_amy yet.
    try:
        import c_amy
        if c_amy.start():
            console.write("AMY running - try: import amy; "
                          "amy.send(synth=1, vel=1, note=60)\n")
        else:
            console.write("AMY: no AMYboard shell detected\n")
    except ImportError:
        pass

    ns = {"surfer": surfer, "screen": screen, "console": console}
    repl = Repl(console, ns)
    ns["repl"] = repl

    import os
    feed = os.getenv("SURF_REPL_FEED") if hasattr(os, "getenv") else None
    shot = os.getenv("SURF_SHOT") if hasattr(os, "getenv") else None
    state = {"frames": 0}

    def _frame():
        """One tick of Tulip 5; False when the host wants to quit."""
        global app_frame
        if not surfer.tick():
            return False
        for kind, text, shift in surfer.keys():
            repl.key(kind, text, shift)
        if app_frame is not None and app_frame() is False:
            app_frame = None
        state["frames"] += 1
        if feed and state["frames"] == 5:
            repl.feed(feed)
        if shot and state["frames"] == 10:
            surfer.screenshot(shot)
            if feed:
                return False
        return True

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
            if last_int and time.ticks_diff(now, last_int) < 1500:
                console.write("^C -> serial REPL (import tulip to return)\n")
                break
            last_int = now
            console.write("^C  (again within 1.5s for serial REPL)\n")
            repl._prompt()


main()
