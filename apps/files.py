"""files — Midnight Commander, on one textgrid, with pictures for names.

    import files

Two panels side by side, a path over each, and every operation on the
word row along the bottom. Tap a folder to go in, tap a file to open it
in whatever app owns that extension, and the seven buttons do the rest:
new folder, rename, copy, move, delete, reload.

WHY ONE TEXTGRID AND NO WIDGETS — tracker's argument, and a file manager
is the case it was made for. A listing IS a column of text, and the
thing you actually read is a NAME, so every pixel a widget would spend
on a border is a pixel taken off the only content there is. It also
costs the node pool two nodes (a grid and a backing rect) however many
files are in the directory, which a row of widgets could not promise —
a folder here can hold hundreds.

EMOJI ARE WHAT A FILE MANAGER WAS MISSING, and that is not decoration.
A listing is a wall of near-identical strings and the eye has nothing to
land on; a picture per KIND turns "which of these is the folder" into a
question you answer without reading. surfer's emoji are a FALLBACK FACE
(surfer's CLAUDE.md), so they are just characters in a cell — no image,
no sprite, no node, nothing to free.

  AN EMOJI OWNS TWO CELLS AND `set_cells` DOES NOT KNOW IT. That advance
  is `set_row`'s business, deliberately: a caller using `set_cells` is
  doing its own column arithmetic and a hidden extra step would desync
  it (surfer's textgrid.c says so in as many words). This app is exactly
  such a caller — it writes an icon, a mark, a name and a size at four
  computed columns — so `put()` below counts the columns, and it decides
  which characters are wide by asking `surfer.emoji()` for the whole set
  rather than by guessing at codepoint ranges.

  The second cell is BLANKED under the picture, which set_row also does
  and for the same reason: the paint loop skips a cell owned by the wide
  glyph to its left, so whatever was there is invisible right up until
  the icon is replaced by something narrow and a stale character
  appears from nowhere.

THE LAYOUT IS COMPUTED, NOT WRITTEN DOWN. Everything derives from
`surfer.font(ui.FONT_MONO).cell_w/cell_h`, because the house mono face
is a user PREFERENCE: mono16 gives 102x28 — two 50-column panels, 22
rows of files — and portfolio6x8 gives 170x68 with 62 rows. A hardcoded
column table would have been wrong on the glass the first time somebody
changed the font in settings.

A TAP CHOOSES; A SECOND TAP OPENS. atlas's rule, and here it is also the
safety rail: every destructive button acts on what is HIGHLIGHTED, so a
listing you can arm with one careless tap is a listing you can delete
with two. The first tap on a row only moves the highlight (and takes the
focus to that panel); tapping the row that is already highlighted, in
the panel that already has focus, is what opens it.

...AND A TAP ASKS, `frame()` ACTS. Opening a file presents another app
and every dialog rebuilds cells, both from inside surfer's touch
dispatch, which is walking the tree they would be changing. The
launcher's rule; here it costs one `state["want"]` and nothing else.

WHAT OPENS WHAT is hardcoded, as the one piece of policy in the file:

    .py .txt .json .md ...   edit()      — the editor, a new one each time
    .png                     pixie       — the pixel editor

pixie is handed its file through `appdata` rather than an argument,
because that is the handshake it already has with atlas: they are
separate screens with separate lifetimes and a file is the thing both
can read whichever order they run in.

RUN IS THE ONE BUTTON THAT COMES AND GOES. It is at the end of the row
while the highlight is something that runs — a Tulip app's folder or a
.tx — and is not drawn at all otherwise. At the END, so that its coming
and going never moves another button under a finger.

MARKS, AND WHY THEY ARE WORTH THE TWENTY LINES. Space marks the row and
moves down, and every operation acts on the marks when there are any and
on the highlight when there are not. Moving four files is the thing this
app is FOR, and four trips through copy-and-come-back is the version of
it nobody uses.

EVERY MUTATION SYNCS. `fs.sync()` is a no-op on a laptop and a real
flush to IndexedDB in a browser, where a file written one frame and a
tab closed the next simply never existed. appdata.save() already takes
this care with a few hundred bytes of settings; a folder somebody just
moved deserves at least as much.

KEYS

    tab            the other panel      arrows/pgup/pgdn/home/end  move
    enter          open / go in         backspace   up a directory
    space          mark this one, move down
    a              mark all / none      g   reload both panels
    n              new folder           r   rename
    c              copy to the other panel
    m              move to the other panel
    d / del        delete
    x              run it, when the highlight is an app or a .tx
    esc            answer no to whatever is being asked
"""
import os
import time

import surfer

import fs
import ui

W, H = ui.W, ui.APP_H

# --------------------------------------------------------------- pictures
#
# WHICH PICTURE FOR WHICH EXTENSION. A tuple of pairs rather than a dict
# because the order is the answer for anything that ends up matching
# twice, and because this is a table somebody will want to read.
ICONS = ((".py", "snake"),
         (".txt", "memo"), (".md", "memo"), (".log", "memo"),
         (".json", "clipboard"), (".trk", "music_note"),
         (".cfg", "gear"), (".ini", "gear"), (".toml", "gear"),
         (".yaml", "gear"), (".yml", "gear"), (".sh", "gear"),
         (".c", "gear"), (".h", "gear"),
         (".png", "art"), (".gif", "art"), (".bmp", "art"),
         (".jpg", "camera"), (".jpeg", "camera"),
         (".wav", "speaker"), (".mp3", "headphones"), (".ogg", "headphones"),
         (".nes", "video_game"), (".tx", "video_game"),
         (".csv", "bar_chart"), (".tsv", "bar_chart"),
         (".tar", "package"), (".zip", "package"), (".gz", "package"),
         (".html", "link"), (".css", "art"), (".js", "page"))
ICON_FILE = "page"
ICON_DIR = "folder"
ICON_HERE = "open_folder"        # the directory a panel is standing in
ICON_UP = "arrow_up"
ICON_MARK = "check"


def _e(name):
    """One emoji character, or "" on a build whose set does not carry it.

    Never a placeholder: a name that is not in the set drawing SOMETHING
    is the one failure nothing downstream could detect, so it draws
    nothing at all and the line simply has a gap where a picture would
    be."""
    return surfer.emoji(name) or ""


# EVERY WIDE CHARACTER THERE IS, read off the set rather than guessed at.
# "is this codepoint astral" is the tempting test and it is wrong in both
# directions — the set carries U+2757 and U+00A9-shaped things that are
# narrow in a text face, and the answer is a property of which face
# ANSWERED for the codepoint, which only surfer knows. This is that
# answer, asked once.
WIDE = {}
for _n in surfer.emoji():
    _c = surfer.emoji(_n)
    if _c:
        WIDE[_c] = True


def dwidth(s):
    """How many CELLS a string will occupy."""
    n = 0
    for ch in s:
        n += 2 if ch in WIDE else 1
    return n


# --------------------------------------------------- what opens what
#
# THE ONE PIECE OF POLICY IN THE FILE, and it is deliberately a table and
# not a guess: there is no MIME anywhere on this machine and an app that
# tried to sniff a file's first bytes would open the wrong editor on a
# `.py` that happens to start with a byte-order mark. An extension it
# does not know is listed, highlighted and inert — the editor's Files
# dialog makes the same call, because pye reading a PNG as text leaves
# you looking at mojibake with an unsaved-changes prompt behind it.
OPEN_WITH = (("edit", (".py", ".txt", ".json", ".md", ".trk", ".csv",
                       ".tsv", ".cfg", ".ini", ".toml", ".c", ".h", ".sh",
                       ".html", ".css", ".js", ".xml", ".yaml", ".yml",
                       ".log")),
             ("pixie", (".png",)))


def ext_of(name):
    dot = name.rfind(".")
    return name[dot:].lower() if dot > 0 else ""


def opener(name):
    """Which app opens this file, or None."""
    ext = ext_of(name)
    for app, exts in OPEN_WITH:
        for e in exts:               # MicroPython's `in` on a tuple is fine,
            if e == ext:             # but the loop reads the same and is
                return app           # what the ICONS table already does
    return None


def icon_for(name, is_dir):
    if is_dir:
        return ICON_DIR
    ext = ext_of(name)
    for e, pic in ICONS:
        if e == ext:
            return pic
    return ICON_FILE


# --------------------------------------------------------------- palette
C_BG = surfer.rgb(14, 16, 22)
C_PANEL = surfer.rgb(20, 23, 32)         # the inactive panel's body
C_ACTIVE = surfer.rgb(26, 30, 42)        # ...and the active one's
C_INK = surfer.rgb(226, 231, 242)
C_DIM = surfer.rgb(126, 136, 160)
C_DIR = surfer.rgb(146, 196, 255)
C_SEL = surfer.rgb(52, 96, 152)          # the highlight, focused panel
C_SELDIM = surfer.rgb(40, 48, 66)        # ...and unfocused
C_SELINK = surfer.rgb(246, 249, 255)
C_MARK = surfer.rgb(248, 206, 108)
C_SEP = surfer.rgb(48, 56, 78)
C_HEAD = surfer.rgb(244, 204, 122)
C_BTN = surfer.rgb(32, 38, 54)
C_BTNINK = surfer.rgb(212, 220, 238)
C_RUN = surfer.rgb(30, 84, 56)           # the run button, green for go
C_WARN = surfer.rgb(246, 138, 108)
C_OK = surfer.rgb(140, 226, 168)

# ---------------------------------------------------------------- layout
_cell = surfer.font(ui.FONT_MONO)
CW, CH = _cell.cell_w, _cell.cell_h
COLS = W // CW
GROWS = H // CH
GX = (W - COLS * CW) // 2
GY = (H - GROWS * CH) // 2

R_TITLE = 0
R_HEAD = 1                       # each panel's path
R_RULE = 2
R_FIRST = 3
R_INFO = GROWS - 3               # what is highlighted, in full
R_BTN = GROWS - 2
R_STATUS = GROWS - 1
VIS = R_INFO - R_FIRST           # listing rows on screen at once

PW = COLS // 2                   # the left panel's border-to-border width
SIZEW = 5                        # "1023M" is the widest thing that goes here
ICON_AT = 1                      # ...inside the panel, past its border
MARK_AT = 3
NAME_AT = 4


def pan_x0(p):
    """The column of panel p's LEFT border."""
    return p * PW


def pan_end(p):
    """...and of its right one. The right panel takes what is left, which
    is a column more or less than the left one on an odd COLS — derived
    rather than assumed, or the seam moves when the font does."""
    return COLS - 1 if p else PW


def pan_w(p):
    """Content columns, between the two borders."""
    return pan_end(p) - pan_x0(p) - 1


def name_w(p):
    return pan_w(p) - NAME_AT - SIZEW - 2


# --------------------------------------------------------------- the disk
_DIR = 0x4000                    # stat.S_IFDIR


def isdir(path):
    try:
        return (os.stat(path)[0] & _DIR) != 0
    except OSError:
        return False


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def join(a, b):
    return (a if a.endswith("/") else a + "/") + b


def parent(path):
    """One level up, floored at the root. Never "" — a panel with an
    empty path lists the process's cwd, which on the device is not where
    you were and on a laptop is somebody else's directory."""
    p = path.rstrip("/")
    cut = p.rfind("/")
    if cut < 0:
        return p or "/"
    return p[:cut] or "/"


def at_root(path):
    """Is there anywhere above this? Asked of `parent` rather than of the
    string, so the two can never disagree about where the top is — and
    the device's root really is "/", where a `..` row would be a way out
    of the machine."""
    return parent(path).rstrip("/") == path.rstrip("/")


def under(child, folder):
    """Is `child` inside `folder` (or the same place)? The test that stops
    a directory being copied into itself, which otherwise recurses until
    the filesystem or the heap gives out."""
    a = child.rstrip("/") + "/"
    b = folder.rstrip("/") + "/"
    return a.startswith(b)


def listing(path):
    """(name, is_dir, size), folders first and then names.

    NOT `sorted(key=...)` on a merged list: MicroPython's sort is not
    STABLE (the trap `make test-edit` found), so ties inside a group
    would reorder between two identical listings. Two sorted lists
    concatenated cannot."""
    dirs, plain = [], []               # not `files`: that is this module
    try:
        entries = os.ilistdir(path)
    except AttributeError:                     # no ilistdir: stat each name
        entries = [(n, 0, 0) for n in os.listdir(path)]
    for e in entries:
        name = e[0]
        mode = e[1] if len(e) > 1 else 0
        size = e[3] if len(e) > 3 else -1
        # FAT's ilistdir hands back the size; the unix port's returns
        # (name, type, inode) only — so stat what is missing rather than
        # draw a listing with an empty size column. pysh does the same.
        if not mode or size < 0:
            try:
                st = os.stat(join(path, name))
                mode, size = st[0], st[6]
            except OSError:
                pass
        if mode & _DIR:
            dirs.append((name, True, 0))
        else:
            plain.append((name, False, max(0, size)))
    dirs.sort()
    plain.sort()
    return dirs + plain


def human(n):
    """A size in five characters or fewer, which is what the column is."""
    if n < 1024:
        return "%d" % n
    n //= 1024
    if n < 1024:
        return "%dK" % n
    n //= 1024
    if n < 1024:
        return "%dM" % n
    return "%dG" % (n // 1024)


def copy_file(src, dst):
    """Chunked, because a file here can be a megabyte of NES cart and
    read() would hold two of it. fs.py copies a dropped file this way for
    the same reason."""
    buf = bytearray(1024)
    mv = memoryview(buf)
    with open(src, "rb") as s:
        with open(dst, "wb") as d:
            while True:
                n = s.readinto(buf)
                if not n:
                    break
                d.write(mv[:n])


def copy_tree(src, dst):
    if isdir(src):
        if not exists(dst):
            os.mkdir(dst)
        for name, _is_dir, _size in listing(src):
            copy_tree(join(src, name), join(dst, name))
    else:
        copy_file(src, dst)


def rm_tree(path):
    if isdir(path):
        for name, _is_dir, _size in listing(path):
            rm_tree(join(path, name))
        os.rmdir(path)
    else:
        os.remove(path)


# ---------------------------------------------------------------- state
#
# A panel is a place, a listing, a cursor and a set of marks. Two of them,
# and `act` says which one has the keyboard.
# ------------------------------------------------------------- the remote
#
# A PANEL CAN BE SOMEBODY ELSE'S COMPUTER, and almost nothing above this
# section had to learn about it. A panel is a path and a list of rows; a
# remote panel is a path and a list of rows that took a round trip to
# arrive. Everything that draws, marks, highlights, pages and reports
# carries on unchanged, which is the whole reason this fits in one app
# rather than being a second one.
#
# **THE ONE THING THAT GENUINELY DIFFERS IS THAT A LISTING IS NOT
# INSTANT.** `refill()` is called from key handlers and from `activate`
# and has always returned with the rows in hand; over a network it cannot.
# So a remote refill FIRES a job and returns, the panel draws `...` until
# the answer lands, and `frame()` — which is already polling the
# connection — fills the rows in and marks the screen dirty. That is the
# same bargain net.py makes and for the same reason: the host owns the
# frame loop.
#
# **THE PROTOCOL IS `ls`, AND THAT IS A DELIBERATE CHOICE OVER SFTP.**
# SFTP is the non-deprecated way to list a directory and it is twenty
# packet types, a request-id table and a second subsystem channel; `ls
# -lLA` is one exec channel and a split. Both ends of that trade were
# considered and the deciding fact is that this app only ever needs four
# verbs — list, delete, mkdir, rename — and each is one line of shell,
# while the transfers go over scp either way. If this ever grows resume,
# or a progress bar that needs a size before it starts, SFTP earns its
# keep and `sshclient` is where it would go.
#
# `-L` dereferences symlinks, so a link to a directory reads as a
# directory and the `->` that would break the split never appears. The
# name is taken with `split(None, 8)` because that is the one form that
# survives both GNU's and BSD's date columns, and because a file called
# `my holiday photos` must not become three files.

_conns = []                 # every live connection, polled once a frame


def remote(pn):
    return pn.get("conn") is not None


def rlabel(pn):
    return pn.get("host") or "remote"


def _parse_ls(text):
    rows = []
    for line in text.split("\n"):
        line = line.rstrip("\r")
        if not line or line.startswith("total "):
            continue
        parts = line.split(None, 8)
        if len(parts) < 9:
            continue
        mode, name = parts[0], parts[8]
        if name in (".", ".."):
            continue
        is_dir = mode[:1] == "d"
        try:
            size = int(parts[4])
        except ValueError:
            size = 0
        rows.append((name, is_dir, size))
    # Folders first, then files, each alphabetical — the order ui.pick
    # and the local listing already use, applied here so the two panels
    # never disagree about how a directory is arranged.
    rows.sort(key=lambda r: (0 if r[1] else 1, r[0].lower()))
    return rows


def rrefill(pn, keep=None):
    """Ask the server what is in this directory. Returns at once."""
    import sshclient
    c = pn["conn"]
    if c is None or c.state != "ready":
        return
    pn["pending"] = True

    def landed(err, out, errout, status):
        pn["pending"] = False
        if err is not None or status not in (0, None):
            why = (errout or b"").decode("utf-8", "replace").strip()
            say(why or ("cannot read %s" % pn["path"]), True)
            pn["rows"] = [("..", True, 0)] if pn["path"] != "/" else []
            dirty()
            return
        rows = _parse_ls(out.decode("utf-8", "replace"))
        if pn["path"] != "/":
            rows = [("..", True, 0)] + rows
        pn["rows"] = rows
        pn["marks"] = {}
        if keep is not None:
            for i, r in enumerate(rows):
                if r[0] == keep:
                    pn["sel"] = i
                    break
            else:
                pn["sel"] = min(pn["sel"], len(rows) - 1)
        clamp(pn)
        dirty()

    c.spawn(sshclient.run(
        c, "cd %s && ls -lLA" % _sq(pn["path"]), landed))


def _sq(path):
    """Single-quote for the remote shell. Every remote path this app
    sends goes through here — a folder called `don't` is not exotic, and
    an unquoted one would be a syntax error at best."""
    return "'" + path.replace("'", "'\\''") + "'"


def rrun(pn, cmd, ok_msg):
    """One shell command on the remote, reported the way a local
    operation is."""
    import sshclient
    c = pn["conn"]
    if c is None or c.state != "ready":
        say("not connected", True)
        return

    def landed(err, out, errout, status):
        if err is not None or status not in (0, None):
            why = (errout or b"").decode("utf-8", "replace").strip()
            say(why or "%s" % (err or "failed"), True)
        else:
            say(ok_msg)
        refill(pn, None)
    c.spawn(sshclient.run(c, cmd, landed))


def disconnect(pn):
    c = pn.get("conn")
    if c is not None:
        try:
            c.close()
        except Exception:                               # noqa: BLE001
            pass
        if c in _conns:
            _conns.remove(c)
    pn["conn"] = None
    pn["host"] = ""
    pn["pending"] = False
    pn["path"] = pn.get("last_local") or "/"
    refill(pn, None)
    dirty()


def new_panel(path):
    return {"path": path, "rows": [], "sel": 0, "top": 0, "marks": {},
            # None until this panel is somebody else's computer
            "conn": None, "host": "", "pending": False}


state = {"pans": [new_panel("/"), new_panel("/")],
         "act": 0,
         "mode": "browse",           # browse | prompt | confirm
         "ask": None,                # {"label", "text", "ok"} — a name
         "yn": None,                 # {"label", "ok"} — a y/n question
         "msg": "", "warn": False, "msg_at": 0,
         "want": None,               # what a tap asked frame() to do
         # what was DRAWN on the two lines that carry sentences. A label
         # cannot be read back and neither can a grid cell, so the app
         # reports them — taskbar.layout()'s answer, and what lets a test
         # check the sentence somebody actually reads.
         "status_text": "", "info_text": "",
         "dirty": True}

# How long a report stays up before the legend comes back. The legend is
# the manual, so a message that never expires costs you the only place
# the key bindings are written down.
MSG_MS = 5000

grid = None


def say(msg, warn=False):
    state["msg"] = msg
    state["warn"] = warn
    state["msg_at"] = time.ticks_ms()
    dirty()


def msg_live():
    return (state["msg"]
            and time.ticks_diff(time.ticks_ms(), state["msg_at"]) < MSG_MS)


def dirty():
    state["dirty"] = True


def pan(p=None):
    return state["pans"][state["act"] if p is None else p]


def other():
    return state["pans"][1 - state["act"]]


def entry(pn):
    """What the cursor is on, or None on an empty directory."""
    rows = pn["rows"]
    return rows[pn["sel"]] if 0 <= pn["sel"] < len(rows) else None


def is_up(row):
    return row is not None and row[0] == ".."


# path -> does it run. Asking reads the folder's main.py, and the row is
# redrawn on every move of the highlight, which on a card is too slow to
# do twice. Any re-read of a panel empties it: that is when it can change.
_runs = {}


def runnable(pn):
    """Is the highlight something Run can start: a Tulip app's folder, or
    a .tx? By the tests an upload uses (appshot), which read and never
    run. Never on a server: what is there is not here to be run."""
    row = entry(pn)
    if row is None or is_up(row) or remote(pn) or row[0].startswith("."):
        return False
    path = join(pn["path"], row[0])
    if path not in _runs:
        import appshot
        _runs[path] = (appshot.looks_like_app(path) if row[1]
                       else appshot.looks_like_tx(path))
    return _runs[path]


def targets(pn):
    """What an operation acts on: the marks if there are any, else the
    highlight. `..` is never one of them — the parent directory is a way
    out of here and not a file you can move."""
    if pn["marks"]:
        return [r for r in pn["rows"] if r[0] in pn["marks"] and not is_up(r)]
    row = entry(pn)
    return [] if row is None or is_up(row) else [row]


def refill(pn, keep=None):
    """Re-read a panel from the disk, holding the cursor on `keep` if it
    is still there. Marks are dropped, because a mark names a file in a
    listing that no longer exists."""
    _runs.clear()
    if remote(pn):
        return rrefill(pn, keep)
    try:
        rows = listing(pn["path"])
    except OSError as e:
        say("cannot read %s: %s" % (pn["path"], e), True)
        rows = []
    if not at_root(pn["path"]):
        rows = [("..", True, 0)] + rows
    pn["rows"] = rows
    pn["marks"] = {}
    if keep is not None:
        for i, r in enumerate(rows):
            if r[0] == keep:
                pn["sel"] = i
                break
        else:
            pn["sel"] = min(pn["sel"], len(rows) - 1)
    clamp(pn)


def refill_both():
    for pn in state["pans"]:
        row = entry(pn)
        refill(pn, row[0] if row else None)
    dirty()


def clamp(pn):
    n = len(pn["rows"])
    pn["sel"] = 0 if n == 0 else max(0, min(pn["sel"], n - 1))
    if pn["sel"] < pn["top"]:
        pn["top"] = pn["sel"]
    if pn["sel"] >= pn["top"] + VIS:
        pn["top"] = pn["sel"] - VIS + 1
    pn["top"] = max(0, min(pn["top"], max(0, n - VIS)))


def go(pn, path, keep=None):
    """Take a panel somewhere. The cursor lands on `keep` — which is how
    going UP puts you on the folder you just came out of, rather than at
    the top of a directory you now have to search for it in."""
    # A remote panel cannot be asked "is that a folder?" without a round
    # trip, so it is not asked: `ls` will say so, and a wrong turn costs
    # an error message rather than a wrong screen.
    if not remote(pn) and not isdir(path):
        say("%s is not a folder" % path, True)
        return
    pn["path"] = path
    pn["sel"] = 0
    pn["top"] = 0
    refill(pn, keep)
    remember()
    dirty()


# ---------------------------------------------------------------- drawing
def put(x, y, s, fg, bg):
    """set_cells, but an emoji owns TWO cells. Returns the next column.

    The advance is counted HERE because `set_cells` deliberately does not
    do it (surfer's textgrid.c: that is set_row's business, and a hidden
    step would desync a caller keeping its own columns — which this app
    is). The cell under the picture's right half is blanked for the same
    reason set_row blanks it: the paint loop never draws it while the
    wide glyph is there, so anything left in it appears out of nowhere
    the moment the icon becomes something narrow."""
    run = ""
    for ch in s:
        if ch in WIDE:
            if run:
                grid.set_cells(x, y, run, fg, bg)
                x += len(run)
                run = ""
            grid.set_cells(x, y, ch, fg, bg)
            grid.set_cells(x + 1, y, " ", fg, bg)
            x += 2
        else:
            run += ch
    if run:
        grid.set_cells(x, y, run, fg, bg)
        x += len(run)
    return x


def blank(y, bg=C_BG):
    grid.set_cells(0, y, " " * COLS, C_INK, bg)


def fit(s, w):
    """Cut a name to the CELLS it has, marking that it was cut.

    Cells and not characters, because people put emoji in file names and
    one of those is two cells wide — a `len()` cut would leave a name a
    column longer than its column, and what is to the right of it is the
    size, at a fixed place. `~` rather than `...` because a column this
    narrow cannot spare three of them."""
    if dwidth(s) <= w:
        return s
    if w < 2:
        return ""
    out, n = "", 0
    for ch in s:
        cw = 2 if ch in WIDE else 1
        if n + cw > w - 1:
            break
        out += ch
        n += cw
    return out + "~"


def fit_tail(s, w):
    """A PATH cut from the left. The tail is the part that says where you
    are; the head is a prefix every panel shares."""
    if dwidth(s) <= w:
        return s
    if w < 2:
        return ""
    # walked by index rather than with `reversed`, which is behind a
    # MicroPython config option and is not a thing to bet a panel on
    out, n, i = "", 0, len(s) - 1
    while i >= 0:
        ch = s[i]
        cw = 2 if ch in WIDE else 1
        if n + cw > w - 1:
            break
        out = ch + out
        n += cw
        i -= 1
    return "~" + out


def rjust(s, w):
    """MicroPython's str has no rjust — the same family of gap as the
    missing isalnum that once spun the editor."""
    s = s[:w]
    return " " * (w - len(s)) + s


def draw_row(p, sr):
    """One listing row of panel p; sr is 0..VIS-1."""
    pn = state["pans"][p]
    y = R_FIRST + sr
    i = pn["top"] + sr
    x0, w = pan_x0(p), pan_w(p)
    active = p == state["act"]
    body = C_ACTIVE if active else C_PANEL

    grid.set_cells(x0, y, "|", C_SEP, C_BG)
    if p == 1:
        grid.set_cells(COLS - 1, y, "|", C_SEP, C_BG)
    if i >= len(pn["rows"]):
        grid.set_cells(x0 + 1, y, " " * w, C_INK, body)
        return

    name, is_dir, size = pn["rows"][i]
    marked = name in pn["marks"]
    on = i == pn["sel"]
    bg = (C_SEL if active else C_SELDIM) if on else body
    if on:
        fg = C_SELINK if active else C_INK
    elif marked:
        fg = C_MARK
    elif is_dir:
        fg = C_DIR
    else:
        fg = C_INK

    grid.set_cells(x0 + 1, y, " " * w, fg, bg)
    pic = ICON_UP if name == ".." else icon_for(name, is_dir)
    put(x0 + ICON_AT, y, _e(pic), fg, bg)
    if marked:
        put(x0 + MARK_AT, y, _e(ICON_MARK), C_MARK, bg)
    put(x0 + NAME_AT, y, fit(name, name_w(p)), fg, bg)
    tag = "UP" if name == ".." else ("DIR" if is_dir else human(size))
    grid.set_cells(pan_end(p) - SIZEW, y, rjust(tag, SIZEW),
                   C_DIM if not on else fg, bg)


def draw_listing():
    for p in (0, 1):
        for sr in range(VIS):
            draw_row(p, sr)


def draw_heads():
    blank(R_HEAD)
    blank(R_RULE)
    for p in (0, 1):
        x0 = pan_x0(p)
        active = p == state["act"]
        grid.set_cells(x0, R_HEAD, "|", C_SEP, C_BG)
        grid.set_cells(x0, R_RULE, "+", C_SEP, C_BG)
        grid.set_cells(x0 + 1, R_RULE, "-" * pan_w(p), C_SEP, C_BG)
        pn = state["pans"][p]
        # A remote panel wears a different picture and says whose machine
        # it is. Without that the two halves of the screen are identical
        # and `delete` acts on whichever one you last touched — which is
        # a keypress away from deleting the wrong computer's files.
        x = put(x0 + ICON_AT, R_HEAD,
                _e("globe_with_meridians" if remote(pn) else ICON_HERE),
                C_HEAD if active else C_DIM, C_BG)
        head = pn["path"]
        if remote(pn):
            head = "%s:%s" % (rlabel(pn), pn["path"] or "~")
            if pn.get("pending"):
                head += "  ..."
        head = fit_tail(head, pan_end(p) - x - 1)
        put(x, R_HEAD, head, C_HEAD if active else C_DIM, C_BG)
    grid.set_cells(COLS - 1, R_HEAD, "|", C_SEP, C_BG)
    grid.set_cells(COLS - 1, R_RULE, "+", C_SEP, C_BG)
    # The bar's second line: where the ACTIVE panel is standing —
    # several files apps run at once now, and the folder is what tells
    # the slots apart. The last segment only (fit_tail's reasoning: the
    # tail is the part that says where you are), and retitle() dedupes,
    # so redrawing the heads costs the bar nothing unless you moved.
    scr = _screen[0]
    if scr is not None:
        pn = state["pans"][state["act"]]
        tail = (pn["path"] or "/").rstrip("/").rsplit("/", 1)[-1] or "/"
        if remote(pn):
            tail = "%s:%s" % (rlabel(pn), tail)
        scr.ui.retitle(tail)


def draw_title():
    blank(R_TITLE)
    x = put(1, R_TITLE, _e(ICON_HERE) + " files", C_INK, C_BG)
    pn = pan()
    n = len([r for r in pn["rows"] if not is_up(r)])
    right = "%d item%s" % (n, "" if n == 1 else "s")
    if pn["marks"]:
        right += ", %d marked" % len(pn["marks"])
    right += "   %s panel" % ("left" if state["act"] == 0 else "right")
    x = max(x + 2, COLS - 1 - len(right))
    grid.set_cells(x, R_TITLE, right[:COLS - x], C_DIM, C_BG)


def draw_info():
    blank(R_INFO)
    row = entry(pan())
    if row is None:
        state["info_text"] = "(empty folder)"
        grid.set_cells(1, R_INFO, state["info_text"], C_DIM, C_BG)
        return
    name, is_dir, size = row
    if name == "..":
        state["info_text"] = "up to " + parent(pan()["path"])
    elif is_dir:
        state["info_text"] = "%s   %s" % (
            name, "Tulip app" if runnable(pan()) else "folder")
    elif runnable(pan()):
        state["info_text"] = "%s   %s bytes   a program: run starts it" % (
            name, size)
    else:
        app = opener(name)
        state["info_text"] = "%s   %s bytes   %s" % (
            name, size, ("opens in " + app) if app else "no app for this kind")
    x = put(1, R_INFO, _e(ICON_HERE if is_dir else icon_for(name, False)),
            C_DIM, C_BG)
    grid.set_cells(x + 1, R_INFO, state["info_text"][:COLS - x - 2],
                   C_INK, C_BG)


# The word row. Its CONTENT depends on the mode, because a machine that
# may have no keyboard plugged in has to be able to answer a question it
# was just asked — a y/N in the status line with no y on screen is a
# dialog you cannot get out of with a finger.
BROWSE_BTNS = ((ICON_HERE, "open", "open"), (ICON_DIR, "new", "mkdir"),
               ("pencil", "rename", "rename"), ("clipboard", "copy", "copy"),
               ("scissors", "move", "move"), ("trash", "delete", "delete"),
               ("arrows_cw", "reload", "reload"),
               ("globe_with_meridians", "connect", "connect"))
RUN_BTN = ("play", "run", "run")         # only while runnable()
YN_BTNS = (("check", "yes", "yes"), ("cross_mark", "no", "no"))
ASK_BTNS = (("check", "ok", "yes"), ("cross_mark", "cancel", "no"))
_btn_hits = []


def buttons():
    if state["mode"] == "confirm":
        return YN_BTNS
    if state["mode"] == "prompt":
        return ASK_BTNS
    return BROWSE_BTNS


def btn_w(pic, label):
    # " <pic> label " — MEASURED, because a build whose emoji set is
    # missing that name draws nothing at all there and the box would
    # otherwise be two cells wider than what is in it.
    return 2 + dwidth(_e(pic)) + len(label)


def draw_button(x, pic, label, action, bg=C_BTN):
    """Draw one at `x`; returns where the next goes."""
    w = btn_w(pic, label)
    grid.set_cells(x, R_BTN, " " * w, C_BTNINK, bg)
    cx = put(x + 1, R_BTN, _e(pic), C_BTNINK, bg)
    grid.set_cells(cx, R_BTN, label, C_BTNINK, bg)
    _btn_hits.append((x, x + w, action))
    return x + w + 1


def draw_buttons():
    blank(R_BTN)
    del _btn_hits[:]
    x = 1
    run = state["mode"] == "browse" and runnable(pan())
    # A row too narrow for everything gives up its last buttons, never
    # this one: it is only here because it is what the highlight is for.
    end = COLS - (btn_w(*RUN_BTN[:2]) + 1 if run else 0)
    for pic, label, action in buttons():
        if x + btn_w(pic, label) > end:
            break
        x = draw_button(x, pic, label, action)
    if run:
        draw_button(x, *RUN_BTN, bg=C_RUN)


LEGEND = ("tab panel  enter open  space mark  n new  r rename  "
          "c copy  m move  d delete  g reload  s server")


def draw_status():
    blank(R_STATUS)
    if state["mode"] == "prompt":
        a = state["ask"]
        shown = "*" * len(a["text"]) if a.get("mask") else a["text"]
        line = "%s: %s_" % (a["label"], shown)
        grid.set_cells(1, R_STATUS, line[:COLS - 2], C_HEAD, C_BG)
        state["status_text"] = line
        return
    if state["mode"] == "confirm":
        line = "%s  (y/n)" % state["yn"]["label"]
        grid.set_cells(1, R_STATUS, line[:COLS - 2], C_WARN, C_BG)
        state["status_text"] = line
        return
    if msg_live():
        state["status_text"] = state["msg"]
        grid.set_cells(1, R_STATUS, state["msg"][:COLS - 2],
                       C_WARN if state["warn"] else C_OK, C_BG)
        return
    state["msg"] = ""
    state["status_text"] = LEGEND
    grid.set_cells(1, R_STATUS, LEGEND[:COLS - 2], C_DIM, C_BG)


def draw_all():
    draw_title()
    draw_heads()
    draw_listing()
    draw_info()
    draw_buttons()
    draw_status()


# ------------------------------------------------------------- questions
def ask(label, text, on_ok, mask=False):
    # `mask` stars the ECHO only — the real string is kept, so backspace
    # and the length still behave. A password typed on a machine whose
    # screen is the size of a book cover is worth not printing.
    state["ask"] = {"label": label, "text": text, "ok": on_ok, "mask": mask}
    state["mode"] = "prompt"
    dirty()


def confirm(label, on_yes):
    state["yn"] = {"label": label, "ok": on_yes}
    state["mode"] = "confirm"
    dirty()


def answer(yes):
    """Close whatever is open. The callback runs AFTER the mode is back to
    browse, so an op that puts up a second question (an overwrite, on top
    of a delete) is not answering the one it replaces."""
    mode = state["mode"]
    a = state["ask"] if mode == "prompt" else state["yn"]
    state["ask"] = state["yn"] = None
    state["mode"] = "browse"
    dirty()
    if a is None:
        return
    if not yes:
        say("cancelled")
        return
    if mode == "prompt":
        a["ok"](a["text"].strip())
    else:
        a["ok"]()


# ------------------------------------------------------------ operations
def done(what, ok, errs):
    """One sentence for a batch. The FIRST error is quoted, because "3
    failed" with no reason is a report you cannot act on."""
    fs.sync()
    refill_both()
    if errs:
        say("%s %d, %d failed: %s" % (what, ok, len(errs), errs[0]), True)
    else:
        say("%s %d item%s" % (what, ok, "" if ok == 1 else "s"))


def do_copy(move=False):
    src, dst = pan(), other()
    rows = targets(src)
    if not rows:
        say("nothing to %s" % ("move" if move else "copy"), True)
        return
    # ACROSS MACHINES IS A TRANSFER, and it is the same button. That is
    # the whole design of this feature: you do not learn a second verb to
    # put a file on a server, you put the server in the other panel and
    # press copy.
    if remote(src) != remote(dst):
        return run_transfer(rows, src, dst, move)
    if remote(src) and remote(dst):
        say("both panels are on the server — copy through here instead",
            True)
        return
    if src["path"].rstrip("/") == dst["path"].rstrip("/"):
        say("both panels are in the same folder", True)
        return
    clashes = [r[0] for r in rows if exists(join(dst["path"], r[0]))]
    if clashes:
        confirm("%s already there — overwrite %d?"
                % (clashes[0], len(clashes)),
                lambda: run_copy(rows, src, dst, move))
        return
    run_copy(rows, src, dst, move)


def run_transfer(rows, src, dst, move):
    """scp, one file at a time, reported as it goes.

    **FOLDERS ARE REFUSED RATHER THAN FLATTENED.** scp's own protocol has
    a D/E pair for recursing and `sshclient` deliberately does not
    implement it: a half-copied directory tree that reports success is a
    worse answer than a sentence saying to go into it. Marking the files
    inside works and is one keypress away.
    """
    import sshclient
    files = [r for r in rows if not r[1]]
    skipped = len(rows) - len(files)
    if not files:
        say("only folders selected — go in and mark the files", True)
        return
    up = remote(dst)
    c = dst["conn"] if up else src["conn"]
    if c is None or c.state != "ready":
        say("not connected", True)
        return

    queue = list(files)
    tally = {"ok": 0, "errs": []}

    def next_one():
        if not queue:
            n = tally["ok"]
            errs = tally["errs"]
            if errs:
                say("%s %d, failed %d: %s" %
                    ("sent" if up else "fetched", n, len(errs), errs[0]),
                    True)
            else:
                extra = ("  (%d folder%s skipped)" %
                         (skipped, "" if skipped == 1 else "s")) if skipped \
                    else ""
                say("%s %d file%s%s" % ("sent" if up else "fetched", n,
                                        "" if n == 1 else "s", extra))
            # Only the LOCAL side can be re-read for free; the remote one
            # costs a round trip, so both are refreshed but only because
            # the listing genuinely changed.
            fs.sync()
            refill_both()
            dirty()
            return
        name, _is_dir, _size = queue.pop(0)
        s = join(src["path"], name)
        d = join(dst["path"], name)

        def landed(err, n, name=name):
            if err is None:
                tally["ok"] += 1
                if move:
                    # A move is a copy that then removes the original,
                    # and the removal only happens once the far end has
                    # acknowledged every byte.
                    try:
                        if remote(src):
                            rrun(src, "rm -f %s" % _sq(s), "")
                        else:
                            rm_tree(s)
                    except OSError as e:
                        tally["errs"].append("%s: %s" % (name, e))
            else:
                tally["errs"].append("%s: %s" % (name, err))
            next_one()

        say("%s %s ..." % ("sending" if up else "fetching", name))
        if up:
            c.spawn(sshclient.put(c, s, d, landed))
        else:
            c.spawn(sshclient.get(c, s, d, landed))

    next_one()


def run_copy(rows, src, dst, move):
    ok, errs = 0, []
    for name, is_dir, _size in rows:
        s = join(src["path"], name)
        d = join(dst["path"], name)
        try:
            if is_dir and under(d, s):
                raise OSError("%s is inside itself" % name)
            if exists(d):
                rm_tree(d)
            if move:
                try:
                    os.rename(s, d)
                except OSError:
                    # A rename across filesystems fails, and the web build
                    # genuinely has two (MEMFS under IDBFS). Copy and
                    # delete is what a move IS in that case.
                    copy_tree(s, d)
                    rm_tree(s)
            else:
                copy_tree(s, d)
            ok += 1
        except OSError as e:
            errs.append("%s: %s" % (name, e))
    done("moved" if move else "copied", ok, errs)


def do_connect():
    """Put a server in the panel you are standing in.

    Typing a NUMBER picks a saved profile and typing `user@host` connects
    to something that has never been saved — the second is what makes
    this usable the first time, before there is a list to choose from,
    and it is what "accepts an IP address" has to mean at a prompt with
    no keyboard guaranteed.
    """
    import sshclient
    pn = pan()
    if remote(pn):
        confirm("disconnect from %s?" % rlabel(pn), lambda: disconnect(pn))
        return
    if not sshclient.supported():
        say("a browser tab has no sockets — ssh needs the desktop or a "
            "board", True)
        return
    import servers
    rows = servers.all()
    if rows:
        say("  ".join("%d=%s" % (i + 1, p["name"])
                      for i, p in enumerate(rows[:8])))
    ask("connect to (number, or user@host)", "",
        lambda v: _chose(pn, v, rows))


def _chose(pn, text, rows):
    import servers
    text = text.strip()
    if not text:
        return
    if text.isdigit():
        i = int(text) - 1
        if not (0 <= i < len(rows)):
            say("no server %s" % text, True)
            return
        p = rows[i]
    else:
        user, _, host = text.rpartition("@")
        if not host:
            say("need user@host", True)
            return
        host, _, port = host.partition(":")
        p = servers.blank(host)
        p["host"] = host
        p["user"] = user or "root"
        p["port"] = int(port) if port.isdigit() else 22
    if servers.needs_password(p):
        ask("password for %s" % servers.label(p), "",
            lambda v: _open(pn, p, v), mask=True)
    else:
        _open(pn, p, None)


def _open(pn, p, password):
    import servers
    try:
        c = servers.connect(p, password)
    except Exception as e:                              # noqa: BLE001
        say("%s" % e, True)
        return
    pn["last_local"] = pn["path"]       # to come back to on disconnect
    _conns.append(c)
    pn["conn"] = c
    pn["host"] = servers.label(p)
    pn["rows"] = []
    pn["sel"] = pn["top"] = 0
    pn["marks"] = {}
    pn["pending"] = True
    pn["path"] = p.get("dir") or ""
    # Remembered so the landing directory can be asked for once the
    # handshake finishes — `pwd` is the only way to know where a login
    # actually puts you, and it needs a channel that does not exist yet.
    pn["_profile"] = p
    say("connecting to %s ..." % servers.label(p))
    dirty()


def poll_conns():
    """Once a frame, for every connection either panel holds."""
    import sshclient
    for c in list(_conns):
        try:
            c.poll()
        except Exception as e:                          # noqa: BLE001
            say("%s" % e, True)
        if c.state in ("failed", "closed"):
            for pn in state["pans"]:
                if pn.get("conn") is c:
                    err = c.error
                    if isinstance(err, sshclient.HostKeyChanged):
                        say("HOST KEY CHANGED for %s — refusing. "
                            "sshclient.forget_host(\"%s\") if you trust it"
                            % (err.host, err.host), True)
                    elif err:
                        say("%s" % err, True)
                    else:
                        say("disconnected from %s" % rlabel(pn))
                    pn["conn"] = None
                    pn["host"] = ""
                    pn["pending"] = False
                    pn["path"] = "/"
                    pn["rows"] = []
                    dirty()
            _conns.remove(c)
            continue
        # Just became ready: find out where the login landed, then list.
        for pn in state["pans"]:
            if pn.get("conn") is c and pn.get("_profile") is not None \
                    and c.state == "ready":
                p = pn.pop("_profile")
                if p.get("dir"):
                    pn["path"] = p["dir"]
                    refill(pn, None)
                else:
                    _land(pn, c)
                say("connected to %s" % rlabel(pn))
                dirty()


def _land(pn, c):
    import sshclient

    def got(err, out, errout, status):
        home = (out or b"").decode("utf-8", "replace").strip()
        pn["path"] = home or "/"
        refill(pn, None)
        dirty()
    c.spawn(sshclient.run(c, "pwd", got))


def do_delete():
    pn = pan()
    rows = targets(pn)
    if not rows:
        say("nothing to delete", True)
        return
    what = rows[0][0] if len(rows) == 1 else "%d items" % len(rows)
    confirm("delete %s?" % what, lambda: run_delete(rows, pn))


def run_delete(rows, pn):
    if remote(pn):
        # One command for the lot: a round trip per file would make
        # deleting ten things ten times slower than deleting one, and
        # `rm -rf --` takes a list precisely so it does not have to be.
        args = " ".join(_sq(join(pn["path"], r[0])) for r in rows)
        return rrun(pn, "rm -rf -- %s" % args, "deleted %d" % len(rows))
    ok, errs = 0, []
    for name, _is_dir, _size in rows:
        try:
            rm_tree(join(pn["path"], name))
            ok += 1
        except OSError as e:
            errs.append("%s: %s" % (name, e))
    done("deleted", ok, errs)


def do_mkdir():
    ask("new folder", "", make_dir)


def make_dir(name):
    if not ok_name(name):
        return
    pn = pan()
    path = join(pn["path"], name)
    if remote(pn):
        return rrun(pn, "mkdir -- %s" % _sq(path), "made %s" % name)
    if exists(path):
        say("%s is already there" % name, True)
        return
    try:
        os.mkdir(path)
    except OSError as e:
        say("could not make %s: %s" % (name, e), True)
        return
    fs.sync()
    refill_both()
    for i, r in enumerate(pn["rows"]):
        if r[0] == name:
            pn["sel"] = i
            clamp(pn)
    say("made %s" % name)


def do_rename():
    row = entry(pan())
    if row is None or is_up(row):
        say("nothing to rename", True)
        return
    ask("rename %s to" % row[0], row[0], lambda s: rename_to(row[0], s))


def rename_to(old, new):
    if not ok_name(new):
        return
    if new == old:
        say("cancelled")
        return
    pn = pan()
    dst = join(pn["path"], new)
    if remote(pn):
        # -n so the server refuses rather than silently replacing: the
        # local branch below checks `exists` first, and a remote rename
        # that quietly ate a file would be the same operation behaving
        # differently on the two halves of one screen.
        return rrun(pn, "mv -n -- %s %s" % (_sq(join(pn["path"], old)),
                                            _sq(dst)),
                    "renamed to %s" % new)
    if exists(dst):
        say("%s is already there" % new, True)
        return
    try:
        os.rename(join(pn["path"], old), dst)
    except OSError as e:
        say("could not rename: %s" % e, True)
        return
    fs.sync()
    refill_both()
    refill(pn, new)          # ...and land on it under its NEW name
    say("renamed to %s" % new)


def ok_name(name):
    """A name has to be one COMPONENT. `../x` typed into New Folder is a
    write outside the panel you are looking at, which is the same thing
    worldnet's untar refuses and for the same reason — the destination is
    the machine's decision, not the string's."""
    if not name:
        say("no name given", True)
        return False
    if "/" in name or name == "." or name == "..":
        say("a name, not a path", True)
        return False
    return True


def mark_here():
    pn = pan()
    row = entry(pn)
    if row is not None and not is_up(row):
        if row[0] in pn["marks"]:
            del pn["marks"][row[0]]
        else:
            pn["marks"][row[0]] = True
    move_sel(1)


def mark_all():
    pn = pan()
    if pn["marks"]:
        pn["marks"] = {}
    else:
        for r in pn["rows"]:
            if not is_up(r):
                pn["marks"][r[0]] = True
    dirty()


# --------------------------------------------------------------- opening
def do_open():
    """Go into a folder, or hand a file to whatever app owns it.

    Called from `frame()` and never from a handler: both branches build
    another screen, and `edit()` presents one — from inside surfer's
    touch dispatch that is a tree being rebuilt while it is walked."""
    pn = pan()
    row = entry(pn)
    if row is None:
        return
    name, is_dir, _size = row
    if name == "..":
        here = pn["path"].rstrip("/")
        go(pn, parent(pn["path"]), here[here.rfind("/") + 1:])
        return
    path = join(pn["path"], name)
    if is_dir:
        go(pn, path)
        return
    if remote(pn):
        # There is no remote `edit()`: pye reads a FILE, and a file on
        # somebody else's computer is not one until it is here. Copying
        # it over and then opening it would be two surprises in one
        # keystroke — where did it go, and which copy am I editing — so
        # this says what to do instead.
        say("copy it here first, then open it", True)
        return
    app = opener(name)
    if app is None and runnable(pn):
        say("%s is a program: press run to start it" % name)
        return
    if app is None:
        say("nothing here opens %s" % (ext_of(name) or "that"), True)
        return
    try:
        if app == "edit":
            import edit
            edit.edit(path)
            say("opened %s in the editor" % name)
        else:
            # pixie takes its file through appdata, which is the handshake
            # it already has with atlas: two screens with two lifetimes,
            # and a file is the thing both can read in either order.
            # pixie is MULTI now, so start() opens a fresh copy that
            # reads this file in its build — a pixie already holding a
            # picture keeps it, in its own slot.
            import appdata
            appdata.save("pixie", {"file": path})
            ui.start("pixie")
            say("opened %s in pixie" % name)
    except ui.TooManyApps:
        say("too many apps are running — quit one first", True)
    except Exception as e:                       # noqa: BLE001
        say("could not open %s: %s: %s" % (name, type(e).__name__, e), True)


# --------------------------------------------------------------- running
def do_run():
    """Start the app or .tx that is highlighted. From `frame()` only, for
    do_open's reason — and a .tx takes the whole machine until it ends."""
    pn = pan()
    if not runnable(pn):
        say("that is not an app or a .tx", True)
        return
    name = entry(pn)[0]
    path = join(pn["path"], name)
    if not entry(pn)[1]:
        ui.start(path)            # says for itself why it would not run
        return
    # An app starts by NAME, looked for in the working directory and then
    # along sys.path, so a folder anywhere else is not found, or a
    # namesake is. Standing beside it for the length of the launch makes
    # it the one that is; the drawer's own apps are found as they are.
    cwd = None
    try:
        if ui.app_folder(name) != path:
            cwd = os.getcwd()
            os.chdir(pn["path"])
        if ui.start(name) is not None:
            say("started %s" % name)
    except ui.TooManyApps:
        say("too many apps are running — quit one first", True)
    except Exception as e:                       # noqa: BLE001
        say("%s did not start: %s: %s" % (name, type(e).__name__, e), True)
    finally:
        if cwd is not None:
            os.chdir(cwd)


# ------------------------------------------------------------------ move
def move_sel(d):
    pn = pan()
    pn["sel"] += d
    clamp(pn)
    dirty()


def move_to(i):
    pn = pan()
    pn["sel"] = i
    clamp(pn)
    dirty()


def switch_panel():
    state["act"] = 1 - state["act"]
    remember()
    dirty()


def remember():
    """Both paths, so opening this app puts you back where you were. It is
    saved on every move rather than only on the way out, because an app
    that is quitted by the red x still runs `closing` but one that goes
    down with the machine does not."""
    scr = _screen[0]
    if scr is None:
        return
    # A REMOTE path is not saved, and the panel's last local one goes
    # back instead. `/home/brian/src` restored into a local panel next
    # boot is a directory that does not exist here, so the app would
    # open on an error — and the connection it meant is gone anyway.
    def keep(pn):
        return pn.get("last_local") or "/" if remote(pn) else pn["path"]
    scr.ui.save_data({"left": keep(state["pans"][0]),
                      "right": keep(state["pans"][1]),
                      "act": state["act"]})


# ------------------------------------------------------------------ keys
def key_browse(kind, txt, _shift):
    if kind == surfer.KEY_UP:
        move_sel(-1)
    elif kind == surfer.KEY_DOWN:
        move_sel(1)
    elif kind == surfer.KEY_PGUP:
        move_sel(-VIS)
    elif kind == surfer.KEY_PGDN:
        move_sel(VIS)
    elif kind == surfer.KEY_HOME:
        move_to(0)
    elif kind == surfer.KEY_END:
        move_to(len(pan()["rows"]) - 1)
    elif kind in (surfer.KEY_LEFT, surfer.KEY_RIGHT):
        want = 0 if kind == surfer.KEY_LEFT else 1
        if want != state["act"]:
            switch_panel()
    elif kind == surfer.KEY_ENTER:
        state["want"] = "open"
    elif kind == surfer.KEY_BACKSPACE:
        pn = pan()
        here = pn["path"].rstrip("/")
        go(pn, parent(pn["path"]), here[here.rfind("/") + 1:])
    elif kind == surfer.KEY_DELETE:
        do_delete()
    elif kind == surfer.KEY_TEXT and txt:
        key_letter(txt)


def key_letter(txt):
    if txt == "\t":
        switch_panel()
    elif txt == " ":
        mark_here()
    elif txt in ("n", "N"):
        do_mkdir()
    elif txt in ("r", "R"):
        do_rename()
    elif txt in ("c", "C"):
        do_copy(False)
    elif txt in ("m", "M"):
        do_copy(True)
    elif txt in ("d", "D"):
        do_delete()
    elif txt in ("g", "G"):
        refill_both()
        say("reloaded")
    elif txt in ("x", "X"):
        state["want"] = "run"
    elif txt in ("a", "A"):
        mark_all()
    elif txt in ("s", "S"):
        # `s` for server: `c` was copy long before any of this existed,
        # and moving it would retrain a habit to buy a mnemonic.
        do_connect()


def key_prompt(kind, txt, _shift):
    a = state["ask"]
    if kind == surfer.KEY_ENTER:
        answer(True)
    elif kind == surfer.KEY_ESC:
        answer(False)
    elif kind == surfer.KEY_BACKSPACE:
        a["text"] = a["text"][:-1]
        dirty()
    elif kind == surfer.KEY_TEXT and txt:
        # ^Q is the only other Cancel there is here: Esc may not reach a
        # keyboard-less machine at all, and the app holds ^Q for exactly
        # as long as a question is open.
        if txt == ui.QUIT_KEY:
            answer(False)
        elif " " <= txt <= "~":
            a["text"] += txt
            dirty()


def key_confirm(kind, txt, _shift):
    if kind == surfer.KEY_ESC:
        answer(False)
    elif kind == surfer.KEY_ENTER:
        answer(True)
    elif kind == surfer.KEY_TEXT and txt:
        if txt in ("y", "Y"):
            answer(True)
        elif txt in ("n", "N") or txt == ui.QUIT_KEY:
            answer(False)


def keys():
    for kind, txt, shift, _ctrl in surfer.keys():
        mode = state["mode"]
        if mode == "prompt":
            key_prompt(kind, txt, shift)
        elif mode == "confirm":
            key_confirm(kind, txt, shift)
        else:
            key_browse(kind, txt, shift)


# ----------------------------------------------------------------- touch
def press(action):
    if action == "yes":
        answer(True)
    elif action == "no":
        answer(False)
    elif action == "open":
        state["want"] = "open"
    elif action == "run":
        state["want"] = "run"
    elif action == "mkdir":
        do_mkdir()
    elif action == "rename":
        do_rename()
    elif action == "copy":
        do_copy(False)
    elif action == "move":
        do_copy(True)
    elif action == "delete":
        do_delete()
    elif action == "reload":
        refill_both()
        say("reloaded")
    elif action == "connect":
        do_connect()


def touch(phase, x, y):
    """A tap on the grid. Cells and buttons are ARITHMETIC on the cell
    size — surfer cannot hit-test a textgrid per cell, and a machine that
    may have no keyboard plugged in still has to drive all of this."""
    if phase != surfer.TOUCH_UP:
        return
    col = (x - GX) // CW
    row = (y - GY) // CH
    if row == R_BTN:
        for x0, x1, action in _btn_hits:
            if x0 <= col < x1:
                press(action)
                return
        return
    if state["mode"] != "browse":
        # Everything else is behind the question. The two answers are on
        # the button row above, which is where the eye already is.
        return
    p = 0 if col < PW else 1
    if row == R_HEAD:
        if p != state["act"]:
            switch_panel()
        return
    if not R_FIRST <= row < R_FIRST + VIS:
        return
    pn = state["pans"][p]
    i = pn["top"] + (row - R_FIRST)
    if i >= len(pn["rows"]):
        return
    # A TAP CHOOSES; A SECOND TAP OPENS. The row that is already
    # highlighted in the panel that already has focus is the only one a
    # tap acts on — every destructive button works off this highlight, so
    # a listing you can arm with one careless tap is one you can delete
    # with two.
    if p == state["act"] and i == pn["sel"]:
        state["want"] = "open"
        return
    if p != state["act"]:
        state["act"] = p
        remember()
    pn["sel"] = i
    clamp(pn)
    dirty()


# ------------------------------------------------------------------- app
_screen = [None]


class Files(ui.App):
    def __init__(self):
        # Two panels are a VIEW, and more than one view of a filesystem
        # is normal — multi, with the active panel's folder on the bar's
        # second line (set where the heads are drawn).
        super().__init__(multi=True)

    def build(self):
        global grid
        scr = self.ui
        _screen[0] = self
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        grid = surfer.textgrid(COLS, GROWS, C_INK, C_BG, ui.FONT_MONO)
        grid.x_pos, grid.y_pos = GX, GY
        scr.add(grid)
        grid.on_touch = touch

        # Where we were last time, if those places still exist — a saved
        # path is a promise about a filesystem that may have been
        # reformatted, or a browser whose IndexedDB was cleared.
        here = os.getcwd()
        saved = self.ui.load_data({}) or {}
        left = saved.get("left") or here
        right = saved.get("right") or here
        state["pans"][0]["path"] = left if isdir(left) else here
        state["pans"][1]["path"] = right if isdir(right) else here
        state["act"] = 1 if saved.get("act") else 0
        refill_both()
        say("tap a row to pick it, tap it again to open it")

        # ^Q is the only Cancel a question here has that every machine can
        # send, so hold it while one is open — the editor's bargain with
        # pye's prompts, and for the editor's reason.
        scr.holds_quit_key = lambda: state["mode"] != "browse"

        # surfer nodes cannot be walked from Python, so say what was
        # drawn: taskbar.layout()'s answer to the same problem, and what
        # `make test-files` asserts against.
        self.grid = grid
        self.state = state
        self.pans = state["pans"]
        self.buttons = _btn_hits

        draw_all()

    def frame(self):
        keys()
        # Before anything else: a connection only advances because
        # somebody polls it, and a listing that landed this frame has to
        # be on screen this frame or the panel sits on `...` for as long
        # as nothing else marks the app dirty.
        if _conns:
            poll_conns()
        want = state["want"]
        if want is not None:
            state["want"] = None
            if want == "open":
                do_open()
            elif want == "run":
                do_run()
        if state["dirty"]:
            state["dirty"] = False
            draw_all()
        elif state["msg"] and not msg_live():
            # one row, not the screen: the legend coming back is not a
            # reason to repaint two hundred cells
            draw_status()
        return True

    def activate(self):
        # Somebody else may have written a file while we were in the
        # background — friend writes an app, pixie saves a sprite, a
        # browser tab takes a drop. A listing that is stale the moment it
        # comes back to the front is worse than no listing.
        refill_both()

    def closing(self):
        remember()
        # A socket does not close itself when the Python holding it goes
        # away — the same rule as an AMY voice or a surfer Image, one
        # layer out. Quitting with a server in a panel would otherwise
        # leave the connection up with nothing polling it.
        for c in list(_conns):
            try:
                c.close()
            except Exception:                           # noqa: BLE001
                pass
        del _conns[:]
        for pn in state["pans"]:
            pn["conn"] = None
        _screen[0] = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
screen = Files()
screen.present()
if __name__ == "__main__":
    ui.run_standalone()
