"""world -- TULIP WORLD: the file board and the room.

Two tabs. **Files** is what people have uploaded; tapping one opens a
detail view with the description, the preview and a Download button.
**Chat** is one room, a textgrid, polled. `python/worldnet.py` is the
protocol and this file is only the drawing — which is why `world.files()`
and `world.download(3)` work at the prompt with this app never opened.

**A TAP ASKS; `frame()` ACTS.** Every handler here sets a field and
returns. Opening the detail view, closing a dialog, starting a download
and presenting a picker all destroy or rebuild nodes, and a handler runs
from inside surfer's touch dispatch — which is walking the very tree the
rebuild frees. That is the launcher's rule and this app breaks it in five
places if it is not obeyed on purpose (`self.todo`).

**A ROW IS A GROUP WITH THE HANDLER ON THE GROUP**, never a rect with
labels stacked over it — on a rect the text is dead and only the gap
between the lines is tappable. This repo has made that mistake twice
(the settings font list, midicontrol's readout), so it is written down
here as well.

**NOTHING BLOCKS.** `net.py` is non-blocking, so every request sets a
"waiting" line and a callback fills it in later; the frame loop keeps
running and the tab keeps painting. What that costs is that every
callback has to cope with the app having moved on — the guards read
`self.<thing> is None` rather than assuming what is on screen.

**DOWNLOAD ASKS BEFORE IT CLOBBERS.** The one thing a file board must
never do is quietly replace something you made with something a stranger
uploaded, so an existing name puts up a confirm rather than writing. At
the prompt there is nobody to ask and `world.download(id, replace=True)`
is the second word instead; here there is a frame loop, so it is a
dialog.
"""

import os
import time

import surfer
import ui
import worldnet

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(18, 20, 30)
C_PANEL = surfer.rgb(32, 36, 52)
C_ROW = surfer.rgb(40, 45, 64)
C_ROW2 = surfer.rgb(46, 52, 74)
C_INK = surfer.rgb(226, 230, 240)
C_DIM = surfer.rgb(150, 158, 180)
C_OK = surfer.rgb(120, 220, 150)
C_WARN = surfer.rgb(240, 150, 120)
C_TAB = surfer.rgb(24, 27, 40)
C_FIELD = surfer.rgb(30, 34, 48)
C_FIELD_ON = surfer.rgb(52, 60, 84)      # a focused field, visibly so

FIELD_H = 30

TAB_H = 34
PAGE_Y = TAB_H
PAGE_H = H - TAB_H - 4

ROW_H = 46                     # 6.9 mm on the panel -- the touch floor
ROWS_SHOWN = 8

POLL_FRAMES = 90               # ~1.5 s between chat polls at 60 fps
CHAT_COLS = 92
CHAT_ROWS = 16


def _fit(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 2] + ".."


def _size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f K" % (n / 1024.0)
    return "%.1f M" % (n / 1048576.0)


class World(ui.App):

    # ------------------------------------------------------------ build
    def build(self):
        self.todo = None           # what the next frame should do
        self.fields = []           # (textinput, its rect, submit)
        self.focused = None
        self.items = []
        self.rows = []
        self.detail_id = None
        self.pending = None        # an in-flight request we are showing
        self.chat_last = 0
        self.chat_req = None
        self.chat_lines = []
        self.tick = 0
        self.pick_cb = None
        self.pick_dirs_ok = True
        self.pick_cwd = self._home()
        self.pick_rows = []
        self.upload_path = None
        self.image_path = None
        self.confirm_cb = None

        self.ui.add(surfer.rect(0, 0, W, H, C_BG))

        tabs = surfer.tabs(0, 0, W, H - 4, ("files", "chat"), TAB_H,
                           C_BG, C_TAB)
        self.ui.add(tabs)
        self.tabs = tabs
        files_p, chat_p = tabs.page(0), tabs.page(1)

        self._build_files(files_p)
        self._build_chat(chat_p)
        self._build_detail()
        self._build_signin()
        self._build_picker()
        self._build_confirm()
        self._build_upload()

        self._who()
        self.refresh()

    # ------------------------------------------------------------ files
    def _build_files(self, page):
        page.add(surfer.rect(0, 0, W, PAGE_H, C_BG))

        up = surfer.button(10, 8, 100, 32, "upload")
        up.callback = lambda _v: self._ask("upload")
        page.add(up)

        rf = surfer.button(118, 8, 90, 32, "refresh")
        rf.callback = lambda _v: self._ask("refresh")
        page.add(rf)

        page.add(surfer.label("search", 224, 15, C_DIM, ui.FONT_SMALL))
        self.q = self._field(page, 278, 8, 248, submit="refresh")
        go = surfer.button(530, 8, 70, 32, "go")
        go.callback = lambda _v: self._ask("refresh")
        page.add(go)

        # Who I am, and the way in and out. It is on the FILES page rather
        # than floating over both because the task bar owns the top of the
        # screen and a second always-there strip would cost a row of list.
        self.who_l = surfer.label("", 620, 15, C_DIM, ui.FONT_SMALL)
        page.add(self.who_l)
        self.sign_b = surfer.button(W - 116, 8, 106, 32, "sign in")
        self.sign_b.callback = lambda _v: self._ask("signin")
        page.add(self.sign_b)

        self.list = surfer.scrollview(10, 50, W - 20, ROWS_SHOWN * ROW_H)
        page.add(self.list)

        self.note_text = ""
        self.note_l = surfer.label("", 10, 50 + ROWS_SHOWN * ROW_H + 6,
                                   C_DIM, ui.FONT_SMALL)
        page.add(self.note_l)

    def refresh(self):
        self.note("looking ...")
        worldnet.files(q=self.q.text or "", done=self._files_landed)

    def _files_landed(self, r):
        d = worldnet._json(r) or {}
        if not r.ok:
            return self.note("could not list: %s" % worldnet.why(r))
        self.items = d.get("items") or []
        self.note("%d of %d" % (len(self.items), d.get("total", 0))
                  if self.items else "nothing up here yet -- upload something")
        self._fill_rows()

    def _fill_rows(self):
        for n in self.rows:
            n.detach()
        del self.rows[:]
        for i, it in enumerate(self.items):
            row = surfer.group(0, i * ROW_H)
            row.set_clip(W - 40, ROW_H - 4)
            row.add(surfer.rect(0, 0, W - 40, ROW_H - 4,
                                C_ROW if i % 2 else C_ROW2))
            mark = "[]" if it["kind"] == "folder" else "  "
            row.add(surfer.label("%s %s" % (mark, _fit(it["name"], 30)),
                                 10, 5, C_INK, ui.FONT_SMALL))
            row.add(surfer.label(_fit(it["descr"] or "-", 46),
                                 10, 25, C_DIM, ui.FONT_SMALL))
            row.add(surfer.label(_size(it["bytes"]), W - 240, 5, C_DIM,
                                 ui.FONT_SMALL))
            row.add(surfer.label(_fit(it["owner"], 14), W - 160, 5, C_DIM,
                                 ui.FONT_SMALL))
            if it["gets"]:
                row.add(surfer.label("%d get%s" % (it["gets"],
                                                   "" if it["gets"] == 1
                                                   else "s"),
                                     W - 160, 25, C_DIM, ui.FONT_SMALL))

            # ON THE GROUP. A handler on the background rect leaves every
            # label above it dead and only the gaps tappable.
            def pick(phase, _x, _y, i=i):
                if phase == surfer.TOUCH_DOWN:
                    self._ask("detail", i)
            row.on_touch = pick
            self.list.add(row)
            self.rows.append(row)

    def note(self, s):
        """Say it, and REMEMBER having said it.

        A surfer label is write-only — `set_text` goes in and nothing
        comes back — so the string is kept beside the node. That is what
        lets `make test-world` check the sentence somebody actually sees
        rather than only that a request returned 200, and it is the same
        trick `taskbar.layout()` uses for the same reason.
        """
        self.note_text = s
        self.note_l.set_text(_fit(s, 96))

    def dnote(self, s):
        self.d_note_text = s
        self.d_note.set_text(_fit(s, 60))

    def snote(self, s):
        self.s_note_text = s
        self.s_note.set_text(_fit(s, 60))

    def unote(self, s):
        self.u_note_text = s
        self.u_note.set_text(_fit(s, 60))


    # ------------------------------------------------------------ fields
    def _field(self, parent, x, y, w, submit=None, mask=None):
        """A text field: a rect, a textinput on top, and a way to focus it.

        **A `textinput` HAS NO KEYBOARD OF ITS OWN.** It draws the text and
        a caret and nothing else — so an app that does not hand it keys has
        given somebody a box they cannot type in, which is exactly the bug
        this fixes. `frame()` drains `surfer.keys()` and feeds whichever
        field is focused; midicontrol's name field is the same bargain.

        It draws no BOX either, hence the rect. The rect is kept because a
        focused field has to look different from an idle one — `set_color`
        works on a rect and is a silent no-op on a label, so the colour
        lives in the rectangle and never in the type (rally's rule).

        The handler is on the GROUP, so the whole plate is the target and
        not just the sliver either side of the caret.
        """
        g = surfer.group(x, y)
        g.set_clip(w, FIELD_H)
        bg = surfer.rect(0, 0, w, FIELD_H, C_FIELD)
        g.add(bg)
        ti = surfer.textinput(6, 5, w - 12, C_INK, ui.FONT_SMALL)
        if mask:
            ti.mask = mask
        g.add(ti)

        def hit(phase, _x, _y, ti=ti):
            if phase == surfer.TOUCH_DOWN:
                self._ask("focus", ti)
        g.on_touch = hit
        parent.add(g)
        self.fields.append((ti, bg, submit))
        return ti

    def _focus(self, ti):
        """One field at a time, and it SHOWS. Nothing else here can tell
        you where your typing is going."""
        self.focused = ti
        for f, bg, _sub in self.fields:
            f.focus(f is ti)
            bg.set_color(C_FIELD_ON if f is ti else C_FIELD)

    def _focus_next(self):
        live = [f for f in self.fields if not self._field_hidden(f[0])]
        if not live:
            return
        names = [f[0] for f in live]
        i = names.index(self.focused) + 1 if self.focused in names else 0
        self._focus(names[i % len(names)])

    def _field_hidden(self, ti):
        """Which fields are reachable depends on which panel is up. A
        `hidden` node cannot be asked, so this reads the app's own record
        of what is open — the same reason every status line is mirrored."""
        if ti in (self.s_name, self.s_pw, self.s_email):
            return not self.signin_open
        if ti is self.u_desc:
            return not self.upload_open
        return self.signin_open or self.upload_open or self.picker_open

    # ----------------------------------------------------------- detail
    def _build_detail(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None      # modal: swallow the misses
        x0, y0, dw, dh = 80, 60, W - 160, 420
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.d_name = surfer.label("", x0 + 16, y0 + 14, C_INK, ui.FONT_BIG)
        g.add(self.d_name)
        self.d_meta = surfer.label("", x0 + 16, y0 + 54, C_DIM, ui.FONT_SMALL)
        g.add(self.d_meta)
        self.d_desc = []
        for i in range(6):
            l = surfer.label("", x0 + 16, y0 + 84 + i * 20, C_INK,
                             ui.FONT_SMALL)
            g.add(l)
            self.d_desc.append(l)
        self.d_note = surfer.label("", x0 + 16, y0 + dh - 86, C_OK,
                                   ui.FONT_SMALL)
        self.d_note_text = ""
        g.add(self.d_note)

        dl = surfer.button(x0 + 16, y0 + dh - 56, 130, 38, "download")
        dl.callback = lambda _v: self._ask("download")
        g.add(dl)
        self.d_del = surfer.button(x0 + 156, y0 + dh - 56, 110, 38, "delete")
        self.d_del.callback = lambda _v: self._ask("delete")
        g.add(self.d_del)
        cl = surfer.button(x0 + dw - 116, y0 + dh - 56, 100, 38, "close")
        cl.callback = lambda _v: self._ask("close_detail")
        g.add(cl)

        g.hidden = True
        self.detail = g
        self.detail_open = False
        self.ui.add(g)

    def open_detail(self, i):
        if not 0 <= i < len(self.items):
            return
        it = self.items[i]
        self.detail_id = it["id"]
        self.d_name.set_text(_fit(it["name"], 34))
        self.d_meta.set_text("%s  -  %s  -  by %s  -  %d download%s"
                             % (it["kind"], _size(it["bytes"]), it["owner"],
                                it["gets"], "" if it["gets"] == 1 else "s"))
        # Wrapped by hand into fixed labels: a description is prose and
        # the panel is a fixed height, so what does not fit is cut rather
        # than allowed to grow the dialog off the bottom of the screen.
        words = (it["descr"] or "").split()
        lines, cur = [], ""
        for wd in words:
            if len(cur) + len(wd) + 1 > 64:
                lines.append(cur)
                cur = wd
            else:
                cur = (cur + " " + wd) if cur else wd
        if cur:
            lines.append(cur)
        for j, l in enumerate(self.d_desc):
            l.set_text(lines[j] if j < len(lines) else "")
        self.d_del.node.hidden = it["owner"] != worldnet.whoami()
        self.dnote("")
        self.detail.hidden = False
        self.detail_open = True

    def close_detail(self):
        self.detail.hidden = True
        self.detail_open = False

    # --------------------------------------------------------- download
    def do_download(self, replace=False):
        if self.detail_id is None:
            return
        it = self._item(self.detail_id)
        if it is None:
            return
        name = worldnet.safe_name(it["name"])
        if not replace and self._exists(name):
            return self.ask_confirm(
                "%s is already here. Replace it?" % _fit(name, 40),
                lambda: self.do_download(True))
        self.dnote("downloading ...")
        self._dl_replace = replace
        worldnet.fetch(self.detail_id, done=self._dl_landed)

    def _dl_landed(self, r):
        it = self._item(self.detail_id)
        if it is None:
            return
        if not r.ok:
            return self.dnote("could not: %s" % worldnet.why(r))
        try:
            ok, msg = worldnet.save(r, it["name"], it["kind"],
                                    self._dl_replace)
        except OSError as e:
            return self.dnote("could not write it: %s" % e)
        self.dnote(msg)

    def do_delete(self):
        if self.detail_id is None:
            return

        def landed(r):
            if r.ok:
                self._ask("close_detail")
                self._ask("refresh")
            else:
                self.dnote("could not: %s" % worldnet.why(r))
        worldnet.remove(self.detail_id, done=landed)

    # ----------------------------------------------------------- signin
    def _build_signin(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = 200, 70, W - 400, 400
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        g.add(surfer.label("tulip world", x0 + 16, y0 + 12, C_INK,
                           ui.FONT_BIG))
        g.add(surfer.label("a username and a password. the e-mail is only "
                           "for resetting it.", x0 + 16, y0 + 50, C_DIM,
                           ui.FONT_SMALL))

        def field(label, dy, mask=None):
            g.add(surfer.label(label, x0 + 16, y0 + dy + 6, C_DIM,
                               ui.FONT_SMALL))
            return self._field(g, x0 + 116, y0 + dy, dw - 146, mask=mask)

        self.s_name = field("username", 84)
        # The buffer is untouched -- the mask is only what is DRAWN, so
        # the password still posts as typed.
        self.s_pw = field("password", 122, mask="*")
        self.s_email = field("e-mail", 160)

        self.s_mail = surfer.checkbox(x0 + 110, y0 + 190)
        g.add(self.s_mail)
        g.add(surfer.label("send me the occasional tulip e-mail",
                           x0 + 146, y0 + 192, C_DIM, ui.FONT_SMALL))

        self.s_note = surfer.label("", x0 + 16, y0 + 230, C_WARN,
                                   ui.FONT_SMALL)
        self.s_note_text = ""
        g.add(self.s_note)

        reg = surfer.button(x0 + 16, y0 + dh - 60, 150, 40, "make an account")
        reg.callback = lambda _v: self._ask("register")
        g.add(reg)
        lg = surfer.button(x0 + 176, y0 + dh - 60, 110, 40, "sign in")
        lg.callback = lambda _v: self._ask("login")
        g.add(lg)
        out = surfer.button(x0 + 296, y0 + dh - 60, 110, 40, "sign out")
        out.callback = lambda _v: self._ask("logout")
        g.add(out)
        cl = surfer.button(x0 + dw - 106, y0 + dh - 60, 90, 40, "close")
        cl.callback = lambda _v: self._ask("close_signin")
        g.add(cl)

        g.hidden = True
        self.signin = g
        self.signin_open = False
        self.ui.add(g)

    def _who(self):
        me = worldnet.whoami()
        self.who_l.set_text(("signed in as %s" % _fit(me, 16)) if me
                            else "not signed in")

    def do_register(self):
        n, p = self.s_name.text or "", self.s_pw.text or ""
        if len(n) < 2 or len(p) < 8:
            return self.snote("a username, and a password of at "
                              "least 8 characters")
        self.snote("making the account ...")

        def landed(r):
            if r.ok:
                self.snote("")
                self._ask("close_signin")
                self._who()
            else:
                # The server checks the name is free and says so in words;
                # showing its sentence beats inventing a second one that
                # could disagree with it.
                self.snote(worldnet.why(r))
        worldnet.register(n, p, self.s_email.text or "",
                          bool(self.s_mail.value), done=landed)

    def do_login(self):
        n, p = self.s_name.text or "", self.s_pw.text or ""

        def landed(r):
            if r.ok:
                self.snote("")
                self._ask("close_signin")
                self._who()
            else:
                self.snote(worldnet.why(r))
        self.snote("signing in ...")
        worldnet.login(n, p, done=landed)

    def do_logout(self):
        worldnet.logout()
        self._who()
        self.snote("signed out")

    # ----------------------------------------------------------- picker
    def _build_picker(self):
        """Choose a file OR a folder. atlas's Save dialog, one step wider.

        atlas picks a DESTINATION so its list is folders only; this picks
        a THING TO SEND, so files are pickable too and a folder is both
        somewhere to go and something to choose. Hence two ways out: tap
        a file to take it, or `send this folder` to take where you are.
        """
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = 120, 60, W - 240, 420
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.p_title = surfer.label("", x0 + 16, y0 + 12, C_INK, ui.FONT_MID)
        g.add(self.p_title)
        self.p_path = surfer.label("", x0 + 16, y0 + 40, C_OK, ui.FONT_SMALL)
        g.add(self.p_path)
        self.p_rows = surfer.scrollview(x0 + 10, y0 + 66, dw - 20, 260)
        g.add(self.p_rows)
        self.p_here = surfer.button(x0 + 16, y0 + dh - 54, 150, 38,
                                    "send this folder")
        self.p_here.callback = lambda _v: self._ask("pick_here")
        g.add(self.p_here)
        no = surfer.button(x0 + dw - 106, y0 + dh - 54, 90, 38, "cancel")
        no.callback = lambda _v: self._ask("close_picker")
        g.add(no)
        g.hidden = True
        self.picker = g
        self.picker_open = False
        self.ui.add(g)

    def open_picker(self, title, cb, dirs_ok=True, only=None):
        self.p_title.set_text(title)
        self.pick_cb = cb
        self.pick_dirs_ok = dirs_ok
        self.pick_only = only
        self.p_here.node.hidden = not dirs_ok
        self.pick_cwd = self._home()
        self.fill_picker()
        self.picker.hidden = False
        self.picker_open = True

    def close_picker(self):
        self.picker.hidden = True
        self.picker_open = False
        self.pick_cb = None

    def fill_picker(self):
        h = self._home()
        shown = self.pick_cwd
        self.p_path.set_text(("~" + shown[len(h):]) if shown.startswith(h)
                             else shown)
        for n in self.pick_rows:
            n.detach()
        del self.pick_rows[:]
        dirs, files = [], []
        try:
            for e in os.ilistdir(self.pick_cwd):
                (dirs if e[1] & 0x4000 else files).append(e[0])
        except OSError:
            pass
        dirs.sort()
        files.sort()
        if self.pick_only:
            files = [f for f in files if f.lower().endswith(self.pick_only)]
        # `..` leads and STOPS AT HOME, atlas's rule: above it is the
        # host's filesystem, which is not this app's business.
        listing = ([("..", True)] if self.pick_cwd != h else [])
        listing += [(d, True) for d in dirs] + [(f, False) for f in files]
        for i, (name, is_dir) in enumerate(listing):
            row = surfer.group(0, i * 34)
            row.set_clip(W - 280, 32)
            row.add(surfer.rect(0, 0, W - 280, 32,
                                C_ROW if i % 2 else C_ROW2))
            row.add(surfer.label(("[] " if is_dir else "   ") + _fit(name, 48),
                                 10, 7, C_INK if not is_dir else C_OK,
                                 ui.FONT_SMALL))

            def hit(phase, _x, _y, name=name, is_dir=is_dir):
                if phase == surfer.TOUCH_DOWN:
                    self._ask("pick_row", (name, is_dir))
            row.on_touch = hit
            self.p_rows.add(row)
            self.pick_rows.append(row)

    def picked_row(self, name, is_dir):
        if is_dir:
            if name == "..":
                self.pick_cwd = self.pick_cwd.rsplit("/", 1)[0] or "/"
            else:
                self.pick_cwd = self.pick_cwd.rstrip("/") + "/" + name
            return self.fill_picker()
        cb = self.pick_cb
        self.close_picker()
        if cb:
            cb(self.pick_cwd.rstrip("/") + "/" + name)

    # ----------------------------------------------------------- upload
    def _build_upload(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = 200, 90, W - 400, 330
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        g.add(surfer.label("about this upload", x0 + 16, y0 + 12, C_INK,
                           ui.FONT_MID))
        self.u_what = surfer.label("", x0 + 16, y0 + 44, C_OK, ui.FONT_SMALL)
        g.add(self.u_what)
        g.add(surfer.label("what is it?", x0 + 16, y0 + 78, C_DIM,
                           ui.FONT_SMALL))
        self.u_desc = self._field(g, x0 + 12, y0 + 96, dw - 24,
                                  submit="send")
        img = surfer.button(x0 + 16, y0 + 140, 130, 34, "picture...")
        img.callback = lambda _v: self._ask("pick_image")
        g.add(img)
        self.u_img = surfer.label("(optional PNG)", x0 + 156, y0 + 148,
                                  C_DIM, ui.FONT_SMALL)
        g.add(self.u_img)
        self.u_note = surfer.label("", x0 + 16, y0 + 190, C_WARN,
                                   ui.FONT_SMALL)
        self.u_note_text = ""
        g.add(self.u_note)
        send = surfer.button(x0 + 16, y0 + dh - 56, 120, 38, "send it")
        send.callback = lambda _v: self._ask("send")
        g.add(send)
        no = surfer.button(x0 + dw - 106, y0 + dh - 56, 90, 38, "cancel")
        no.callback = lambda _v: self._ask("close_upload")
        g.add(no)
        g.hidden = True
        self.upload = g
        self.upload_open = False
        self.ui.add(g)

    def start_upload(self):
        if not worldnet.signed_in():
            return self._ask("signin")
        self.open_picker("what would you like to send?", self._chose_upload)

    def _chose_upload(self, path):
        self.upload_path = path
        self.image_path = None
        self.u_what.set_text(_fit(path, 60))
        self.u_img.set_text("(optional PNG)")
        self.unote("")
        self.upload.hidden = False
        self.upload_open = True

    def _chose_image(self, path):
        self.image_path = path
        self.u_img.set_text(_fit(path.rsplit("/", 1)[-1], 30))
        self.upload.hidden = False
        self.upload_open = True

    def do_send(self):
        if not self.upload_path:
            return
        self.unote("sending ...")

        def landed(r):
            d = worldnet._json(r) or {}
            if not r.ok:
                return self.unote(worldnet.why(r))
            if self.image_path:
                # The picture is its own request -- see worldnet's header.
                # Its failure is reported and does NOT undo the upload,
                # which has already landed and is the thing that mattered.
                try:
                    with open(self.image_path, "rb") as f:
                        worldnet.put_image(d["id"], f.read())
                except OSError:
                    pass
            self._ask("uploaded")
        try:
            worldnet.upload(self.upload_path, self.u_desc.text or "",
                            done=landed)
        except OSError as e:
            self.unote("could not read it: %s" % e)

    # ---------------------------------------------------------- confirm
    def _build_confirm(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = 260, 200, W - 520, 150
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.c_text = surfer.label("", x0 + 16, y0 + 20, C_INK, ui.FONT_SMALL)
        g.add(self.c_text)
        yes = surfer.button(x0 + 16, y0 + dh - 54, 120, 38, "replace")
        yes.callback = lambda _v: self._ask("confirm_yes")
        g.add(yes)
        no = surfer.button(x0 + dw - 106, y0 + dh - 54, 90, 38, "keep")
        no.callback = lambda _v: self._ask("confirm_no")
        g.add(no)
        g.hidden = True
        self.confirm = g
        self.confirm_open = False
        self.ui.add(g)

    def ask_confirm(self, text, cb):
        self.c_text.set_text(_fit(text, 60))
        self.confirm_cb = cb
        self.confirm.hidden = False
        self.confirm_open = True

    # ------------------------------------------------------------- chat
    def _build_chat(self, page):
        page.add(surfer.rect(0, 0, W, PAGE_H, C_BG))
        self.grid = surfer.textgrid(CHAT_COLS, CHAT_ROWS, C_INK, C_BG,
                                    ui.FONT_MONO)
        self.grid.x_pos, self.grid.y_pos = 12, 10
        page.add(self.grid)
        self.say_in = self._field(page, 8, PAGE_H - 56, W - 132,
                                  submit="say")
        sb = surfer.button(W - 118, PAGE_H - 56, 100, 34, "say")
        sb.callback = lambda _v: self._ask("say")
        page.add(sb)

    def do_say(self):
        text = self.say_in.text or ""
        if not text.strip():
            return
        if not worldnet.signed_in():
            return self._ask("signin")
        worldnet.say(text, done=lambda r: self._ask("poll_chat"))
        self.say_in.text = ""

    def poll_chat(self):
        """One poll in flight at a time.

        Without this, sending a line starts a poll AND the periodic one
        can fire in the same breath -- two requests carrying the same
        `since`, both answered with the same new message. That is not
        theoretical: it is what "chats appear twice when I send them"
        was. The id filter below makes the duplicate harmless even so;
        this stops the pointless second request.
        """
        if self.chat_req is not None and not self.chat_req.done():
            return
        self.chat_req = worldnet.chat(since=self.chat_last,
                                      done=self._chat_landed)

    def _chat_landed(self, r):
        d = worldnet._json(r) or {}
        if not r.ok:
            return
        got = d.get("messages") or []
        if got:
            for m in got:
                # THE ID DECIDES, not the fact it arrived. `since` is
                # applied by the server when the request is SENT, so two
                # polls that overlap are both told about the same message
                # and appending on arrival shows it twice.
                if m["id"] <= self.chat_last:
                    continue
                # Advanced per message, and from the message -- NOT from
                # the reply's `last`, which is the newest id in the whole
                # room. With more new messages than fit one page, that
                # would step past the ones this answer did not carry and
                # they would never be shown.
                self.chat_last = m["id"]
                who = _fit(m["who"], 12)
                # Wrapped to the grid, with the continuation indented under
                # the name -- a chat line that runs off the right edge is
                # the one thing a fixed grid must not do.
                body = m["text"]
                first = True
                while body:
                    room = CHAT_COLS - 15
                    cut = body[:room]
                    if len(body) > room and " " in cut:
                        cut = cut[:cut.rindex(" ")]
                    self.chat_lines.append(
                        ("%-13s %s" % (who, cut)) if first
                        else ("%13s %s" % ("", cut)))
                    body = body[len(cut):].lstrip()
                    first = False
            self.chat_lines = self.chat_lines[-200:]
        else:
            # Nothing new: the room's own high-water mark is safe to adopt
            # and keeps `since` honest if messages were pruned.
            self.chat_last = max(self.chat_last, d.get("last", 0))
        self._draw_chat()

    def _draw_chat(self):
        shown = self.chat_lines[-CHAT_ROWS:]
        for y in range(CHAT_ROWS):
            line = shown[y] if y < len(shown) else ""
            # MicroPython's `str` has NO `ljust` -- the same family of gap
            # as the missing `isalnum` that once spun the editor until the
            # OOM killer arrived. Pad by hand.
            line = (line[:CHAT_COLS] + " " * CHAT_COLS)[:CHAT_COLS]
            self.grid.set_cells(0, y, line, C_INK, C_BG)

    # ------------------------------------------------------------ hooks
    def _ask(self, what, arg=None):
        """A handler's whole vocabulary. See the module docstring."""
        self.todo = (what, arg)

    def _keys(self):
        """Hand the keyboard to whichever field is focused.

        A textinput has no keyboard of its own — this is the loop that
        makes every box in this app typable, and without it they draw a
        caret and accept nothing. midicontrol's window is the same
        bargain.

        Tab and Down move on, Enter does the obvious thing where there IS one
        (search, say, send) and moves on where there are two buttons and
        no obvious default. ^Q is never seen here: the host takes it out
        of the queue before the app runs.
        """
        for k in surfer.keys():
            if self.focused is None:
                continue
            # There is no KEY_TAB: surfer's hal pushes Tab as TEXT 0x09,
            # because SDL only sometimes emits it and the control-character
            # filter eats it otherwise. ^Tab (0x1e) never arrives here at
            # all — the host takes it to switch apps.
            if (k[0] == surfer.KEY_TEXT and k[1] == "\t") or \
                    k[0] == surfer.KEY_DOWN:
                self._focus_next()
                continue
            if k[0] == surfer.KEY_ENTER:
                sub = None
                for f, _bg, s_ in self.fields:
                    if f is self.focused:
                        sub = s_
                if sub:
                    self._ask(sub)
                else:
                    self._focus_next()
                continue
            self.focused.key(k)

    def frame(self):
        self._keys()
        job, arg = self.todo if self.todo else (None, None)
        self.todo = None
        if job == "refresh":
            self.refresh()
        elif job == "detail":
            self.open_detail(arg)
        elif job == "close_detail":
            self.close_detail()
        elif job == "download":
            self.do_download()
        elif job == "delete":
            self.do_delete()
        elif job == "focus":
            self._focus(arg)
        elif job == "signin":
            self.signin.hidden = False
            self.signin_open = True
            # A dialog you have to tap before you can type is a dialog
            # that looks broken for the first second.
            self._focus(self.s_name)
        elif job == "close_signin":
            self.signin.hidden = True
            self.signin_open = False
            self._focus(self.q)
        elif job == "register":
            self.do_register()
        elif job == "login":
            self.do_login()
        elif job == "logout":
            self.do_logout()
        elif job == "upload":
            self.start_upload()
        elif job == "close_upload":
            self.upload.hidden = True
            self.upload_open = False
        elif job == "pick_row":
            self.picked_row(arg[0], arg[1])
        elif job == "pick_here":
            cb = self.pick_cb
            here = self.pick_cwd
            self.close_picker()
            if cb:
                cb(here)
        elif job == "close_picker":
            self.close_picker()
        elif job == "pick_image":
            self.upload.hidden = True
            self.upload_open = False
            self.open_picker("a PNG to show with it", self._chose_image,
                             dirs_ok=False, only=".png")
        elif job == "send":
            self.do_send()
        elif job == "uploaded":
            self.upload.hidden = True
            self.upload_open = False
            self.upload_path = None
            self.refresh()
        elif job == "confirm_yes":
            cb = self.confirm_cb
            self.confirm.hidden = True
            self.confirm_open = False
            self.confirm_cb = None
            if cb:
                cb()
        elif job == "confirm_no":
            self.confirm.hidden = True
            self.confirm_open = False
            self.confirm_cb = None
        elif job == "say":
            self.do_say()
        elif job == "poll_chat":
            self.poll_chat()

        # The room, on its own cadence. ANCHORED to a counter rather than
        # to a clock, so a slow frame does not turn into a burst of polls.
        self.tick += 1
        if self.tick % POLL_FRAMES == 0:
            self.poll_chat()
        return True

    def activate(self):
        self._who()
        self.poll_chat()

    # ------------------------------------------------------------ small
    def _item(self, item_id):
        for it in self.items:
            if it["id"] == item_id:
                return it
        return None

    def _home(self):
        try:
            return os.getcwd()
        except OSError:
            return "/"

    def _exists(self, path):
        try:
            os.stat(path)
            return True
        except OSError:
            return False


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)

World().present()
