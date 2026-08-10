"""ssh — a terminal on somebody else's computer.

    ssh                    at the prompt, or the Apps launcher

**THE TERMINAL WAS ALREADY WRITTEN, AND THAT IS NOT LUCK.** `vt.py` is a
VT100/ANSI terminal on a surfer textgrid, built for the editor, and its
module docstring has said from the first commit that "an ssh session is
the same problem with the bytes arriving from a socket instead of a local
library, which is why this parses a stream rather than exposing
goto/clear calls". So this app is the socket, the menu and the key
routing; the escape sequences, the scroll regions, the 256-colour SGR and
the shadow buffer are all vt's, unchanged. `vt.key_bytes` even turns a
surfer key event into the bytes a remote program expects, because pye
needed exactly that mapping.

**THE CHOOSER IS DRAWN IN THE TERMINAL, not in widgets**, which is the
tracker's and friend's argument: this app's entire screen is a grid of
text, so a menu is `term.write()` and a keystroke, and a second UI
toolkit on top would be a second thing to lay out at every font size. It
also means the whole app is one node — the grid — however many servers
you have.

**A SESSION IS A GENERATOR AND SO IS THE CONNECT**, because tulip5's host
owns the frame loop. `sshclient` yields whenever it would wait; this
polls it once a frame. A key exchange takes about fourteen of those, so
connecting costs a quarter of a second of frames and nothing stutters.

**BACKGROUNDING DOES NOT DISCONNECT.** A suspended app's `frame()` stops
being called, so the socket simply stops being drained and TCP's own
window holds the server back — the connection is exactly where you left
it when you switch back, which is what anybody who has left a build
running over ssh expects. It is the music-box side of this machine's
divide, not the game side. What it does mean is that nothing arrives
while you are away, so a long `make` finishes on its own schedule and the
output is all there on return.

^Q quits and closes the connection. ^Tab switches away and leaves it up.
"""

import surfer
import ui
import vt

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(0, 0, 0)
C_INK = surfer.rgb(229, 229, 229)
C_DIM = surfer.rgb(128, 128, 128)
C_WARN = surfer.rgb(245, 160, 40)
C_GOOD = surfer.rgb(35, 209, 139)

# SGR strings rather than surfer colours: everything below goes through
# vt.write, so the menu is coloured the same way a remote program would
# colour itself. One less path to keep in step.
S_RESET = "\x1b[0m"
S_DIM = "\x1b[90m"
S_WARN = "\x1b[33m"
S_GOOD = "\x1b[32m"
S_BOLD = "\x1b[1m"


class Ssh(ui.App):

    def __init__(self):
        # Several sessions at once is what a terminal is FOR — one per
        # server, side by side on the bar. The second line carries the
        # server's label (set in open()), which is what tells the slots
        # apart.
        super().__init__(multi=True)

    # ------------------------------------------------------------ build
    def build(self):
        scr = self.ui
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        self.term = vt.Terminal(W, H, parent=scr.group)
        self.conn = None
        self.chan = None
        self.job = None
        self.dec_out = vt.Utf8()    # replaced per session in opened()
        self.dec_err = vt.Utf8()
        self.mode = "menu"          # menu | ask | connecting | session | dead
        self.ask = None             # {"label", "text", "mask", "then"}
        self.profile = None
        self.rows = []
        self.status = ""
        # A dialog owns ^Q while it is up — the editor's bargain, since
        # Esc cancels here and ^Q would otherwise quit the whole app
        # from inside a password prompt.
        scr.holds_quit_key = lambda: self.mode == "ask"
        self.menu()

    # ------------------------------------------------------------- menu
    def menu(self):
        import servers
        self.mode = "menu"
        self.rows = servers.all()
        t = self.term
        t.clear()
        t.write(S_BOLD + "  Tulip SSH" + S_RESET + "\r\n")
        t.write(S_DIM + "  a terminal on somebody else's computer" +
                S_RESET + "\r\n\r\n")
        import sshclient
        if not sshclient.supported():
            t.write(S_WARN + "  Not in a browser.\r\n\r\n" + S_RESET)
            t.write("  A browser tab has no sockets at all - only fetch -\r\n")
            t.write("  so ssh needs the desktop app or a Tulip board.\r\n")
            self.mode = "dead"
            self.draw_cursor()
            return
        if not self.rows:
            t.write(S_DIM + "  No servers saved yet.\r\n" + S_RESET)
        for i, p in enumerate(self.rows):
            import servers as _s
            t.write("   %s%d%s  %-16s %s%s%s\r\n" %
                    (S_GOOD, i + 1, S_RESET, p["name"][:16],
                     S_DIM, _s.label(p), S_RESET))
        t.write("\r\n")
        t.write("   %sn%s  new server        %sd%s  delete a server\r\n" %
                (S_GOOD, S_RESET, S_GOOD, S_RESET))
        t.write("   %s^Q%s quit\r\n" % (S_GOOD, S_RESET))
        if self.status:
            t.write("\r\n  " + self.status + "\r\n")
            self.status = ""
        self.draw_cursor()

    def draw_cursor(self):
        try:
            self.term.draw_cursor()
        except Exception:                               # noqa: BLE001
            pass

    # ---------------------------------------------------------- prompts
    def prompt(self, label, then, text="", mask=False):
        """One line of input, drawn where the cursor is. `mask` is what
        makes this usable for a password: the characters are kept and
        only the ECHO is stars, so backspace still works on the real
        string."""
        self.mode = "ask"
        self.ask = {"label": label, "text": text, "mask": mask, "then": then}
        self.term.write("\r\n  " + label + ": ")
        self.redraw_ask()

    def redraw_ask(self):
        a = self.ask
        shown = ("*" * len(a["text"])) if a["mask"] else a["text"]
        # \r, the label, the value, then erase to end of line so a
        # backspace does not leave the old tail behind.
        self.term.write("\r  %s: %s\x1b[K" % (a["label"], shown))
        self.draw_cursor()

    def key_ask(self, kind, text, shift, ctrl):
        a = self.ask
        if kind == surfer.KEY_ENTER:
            self.mode = "menu"
            self.ask = None
            self.term.write("\r\n")
            a["then"](a["text"])
            return
        if kind == surfer.KEY_ESC or (kind == surfer.KEY_TEXT and
                                      text == ui.QUIT_KEY):
            self.mode = "menu"
            self.ask = None
            self.menu()
            return
        if kind == surfer.KEY_BACKSPACE:
            a["text"] = a["text"][:-1]
        elif kind == surfer.KEY_TEXT and text and " " <= text <= "~":
            a["text"] += text
        else:
            return
        self.redraw_ask()

    # ------------------------------------------------------- new server
    def new_server(self):
        p = {}

        def host(v):
            if not v.strip():
                return self.menu()
            p["host"] = v.strip()
            self.prompt("user", user, "")

        def user(v):
            p["user"] = v.strip() or "root"
            self.prompt("port (blank for 22)", port, "")

        def port(v):
            p["port"] = int(v) if v.strip().isdigit() else 22
            self.prompt("key file (blank for password)", keyf, "")

        def keyf(v):
            p["key"] = v.strip()
            if p["key"]:
                return save(None)
            self.prompt("password (blank to be asked each time)",
                        save, "", mask=True)

        def save(v):
            import servers
            if v:
                p["password"] = v
                p["save_password"] = True
            p["name"] = p["host"]
            servers.save(p)
            self.status = S_GOOD + "saved " + p["host"] + S_RESET
            self.menu()

        self.prompt("host or IP", host, "")

    def delete_server(self):
        def go(v):
            import servers
            if v.strip().isdigit():
                i = int(v) - 1
                if 0 <= i < len(self.rows):
                    servers.remove(self.rows[i]["name"])
                    self.status = S_DIM + "deleted" + S_RESET
            self.menu()
        self.prompt("delete which number", go, "")

    # -------------------------------------------------------- connect
    def start(self, p):
        import servers
        self.profile = p
        if servers.needs_password(p):
            self.prompt("password for " + servers.label(p),
                        lambda v: self.open(p, v), "", mask=True)
        else:
            self.open(p, None)

    def open(self, p, password):
        import servers
        self.mode = "connecting"
        # The bar's second line says WHOSE machine this window is, and
        # it stays through "dead" — a slot that held a session to prod1
        # is still the prod1 window.
        self.ui.retitle(servers.label(p))
        self.term.clear()
        self.term.write("  connecting to %s ...\r\n" % servers.label(p))
        self.draw_cursor()
        try:
            self.conn = servers.connect(p, password)
        except Exception as e:                          # noqa: BLE001
            self.fail("%s" % e)

    def fail(self, why):
        import sshclient
        self.mode = "menu"
        self.conn = None
        self.chan = None
        self.job = None
        if isinstance(why, sshclient.HostKeyChanged):
            self.status = (S_WARN + "HOST KEY CHANGED for " + why.host +
                           S_RESET + "\r\n  was " + why.old + "\r\n  now " +
                           why.new + "\r\n  " + S_DIM +
                           "if you trust this, run "
                           "sshclient.forget_host(\"%s\") at the prompt" %
                           why.host + S_RESET)
        else:
            self.status = S_WARN + str(why) + S_RESET
        self.menu()

    def opened(self):
        """The connection reached `ready`: take a pty and a shell."""
        c = self.conn
        self.chan = c.open_session()
        ch = self.chan
        term = self.term
        self.dec_out = vt.Utf8()
        self.dec_err = vt.Utf8()
        # A QUERY NEEDS SOMEWHERE TO ANSWER. `CSI c` and `CSI 6n` are
        # questions the remote asks, and a Terminal owns a grid rather
        # than a socket — so the app is the only thing holding both ends.
        term.reply = lambda s: ch.send(s.encode())

        def go():
            yield from c.wait(ch)
            yield from ch.pty(cols=term.cols, rows=term.rows)
            yield from ch.shell()
            self.mode = "session"
            # ^C BELONGS TO THE REMOTE while a session is up: claim it
            # (the editor's wants_interrupt idiom) and the host re-
            # injects the chord as \x03, which key_bytes passes to the
            # channel like any other byte -- an interrupt on the far
            # end, which is what ^C at a shell means. Without the claim
            # it dumped you at the local REPL mid-session. Double-^C
            # within 1.5s still bails to the serial REPL, and the claim
            # is dropped the moment the session ends, so at the menu ^C
            # is the machine's own again.
            self.ui.wants_interrupt = True
        self.job = c.spawn(go())
        self.term.clear()
        if c.banner:
            self.term.write(c.banner.replace("\n", "\r\n"))

    # ---------------------------------------------------------- frame
    def frame(self):
        self.keys()
        c = self.conn
        if c is not None:
            c.poll()
            if c.state == "failed":
                self.fail(c.error or "connection failed")
            elif c.state == "ready" and self.chan is None:
                self.opened()
            elif c.state == "closed" and self.mode == "session":
                self.ended()
        if self.chan is not None and self.mode == "session":
            # THE DECODE IS STATEFUL, one per stream — see vt.Utf8. A
            # character split across two reads used to arrive as two
            # replacement marks and knock every column after it out of
            # step, and a TUI is thousands of three-byte characters, so
            # a read landing mid-character is only a matter of time.
            data = self.chan.recv()
            if data:
                self.term.write(self.dec_out.feed(data))
                self.draw_cursor()
            err = self.chan.recv_err()
            if err:
                self.term.write(self.dec_err.feed(err))
                self.draw_cursor()
            if self.chan.closed:
                self.ended()
        return True

    def ended(self):
        code = self.chan.exit_status if self.chan else None
        self.mode = "menu"
        self.ui.wants_interrupt = False
        if self.conn:
            self.conn.close()
        self.conn = self.chan = self.job = None
        self.status = S_DIM + ("session ended" if code in (None, 0)
                               else "session ended (%s)" % code) + S_RESET
        self.menu()

    # ------------------------------------------------------------ keys
    def keys(self):
        for kind, text, shift, ctrl in surfer.keys():
            mode = self.mode
            if mode == "ask":
                self.key_ask(kind, text, shift, ctrl)
            elif mode == "session":
                # Straight through: the remote end owns every key, which
                # is the whole point of a terminal. ^Q and ^Tab never
                # arrive — the host takes those before an app sees them.
                b = vt.key_bytes(kind, text, shift, ctrl)
                if b:
                    self.chan.send(b)
            elif mode == "menu":
                self.key_menu(kind, text)

    def key_menu(self, kind, text):
        if kind != surfer.KEY_TEXT or not text:
            return
        if text in ("n", "N"):
            return self.new_server()
        if text in ("d", "D") and self.rows:
            return self.delete_server()
        if text.isdigit() and text != "0":
            i = int(text) - 1
            if 0 <= i < len(self.rows):
                self.start(self.rows[i])

    # ----------------------------------------------------------- hooks
    def closing(self):
        self.ui.wants_interrupt = False
        if self.conn is not None:
            self.conn.close()
        self.conn = self.chan = self.job = None


Ssh().present()
if __name__ == "__main__":
    ui.run_standalone()
