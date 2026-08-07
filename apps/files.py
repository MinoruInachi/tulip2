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
         (".nes", "video_game"),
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
def new_panel(path):
    return {"path": path, "rows": [], "sel": 0, "top": 0, "marks": {}}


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
    if not isdir(path):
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
        x = put(x0 + ICON_AT, R_HEAD, _e(ICON_HERE),
                C_HEAD if active else C_DIM, C_BG)
        pn = state["pans"][p]
        head = fit_tail(pn["path"], pan_end(p) - x - 1)
        put(x, R_HEAD, head, C_HEAD if active else C_DIM, C_BG)
    grid.set_cells(COLS - 1, R_HEAD, "|", C_SEP, C_BG)
    grid.set_cells(COLS - 1, R_RULE, "+", C_SEP, C_BG)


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
        state["info_text"] = "%s   folder" % name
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
               ("arrows_cw", "reload", "reload"))
YN_BTNS = (("check", "yes", "yes"), ("cross_mark", "no", "no"))
ASK_BTNS = (("check", "ok", "yes"), ("cross_mark", "cancel", "no"))
_btn_hits = []


def buttons():
    if state["mode"] == "confirm":
        return YN_BTNS
    if state["mode"] == "prompt":
        return ASK_BTNS
    return BROWSE_BTNS


def draw_buttons():
    blank(R_BTN)
    del _btn_hits[:]
    x = 1
    for pic, label, action in buttons():
        # " <pic> label " — MEASURED, because a build whose emoji set is
        # missing that name draws nothing at all there and the box would
        # otherwise be two cells wider than what is in it.
        w = 2 + dwidth(_e(pic)) + len(label)
        if x + w > COLS:
            break
        grid.set_cells(x, R_BTN, " " * w, C_BTNINK, C_BTN)
        cx = put(x + 1, R_BTN, _e(pic), C_BTNINK, C_BTN)
        grid.set_cells(cx, R_BTN, label, C_BTNINK, C_BTN)
        _btn_hits.append((x, x + w, action))
        x += w + 1


LEGEND = ("tab panel  enter open  space mark  n new  r rename  "
          "c copy  m move  d delete  g reload")


def draw_status():
    blank(R_STATUS)
    if state["mode"] == "prompt":
        a = state["ask"]
        line = "%s: %s_" % (a["label"], a["text"])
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
def ask(label, text, on_ok):
    state["ask"] = {"label": label, "text": text, "ok": on_ok}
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


def do_delete():
    pn = pan()
    rows = targets(pn)
    if not rows:
        say("nothing to delete", True)
        return
    what = rows[0][0] if len(rows) == 1 else "%d items" % len(rows)
    confirm("delete %s?" % what, lambda: run_delete(rows, pn))


def run_delete(rows, pn):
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
    app = opener(name)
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
            import appdata
            appdata.save("pixie", {"file": path})
            was = ui.running.get("pixie") is not None
            ui.start("pixie")
            say("pixie was already open — it keeps the picture it has"
                if was else "opened %s in pixie" % name, was)
    except ui.TooManyApps:
        say("too many apps are running — quit one first", True)
    except Exception as e:                       # noqa: BLE001
        say("could not open %s: %s: %s" % (name, type(e).__name__, e), True)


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
    if scr is not None:
        scr.ui.save_data({"left": state["pans"][0]["path"],
                          "right": state["pans"][1]["path"],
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
    elif txt in ("a", "A"):
        mark_all()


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
        want = state["want"]
        if want is not None:
            state["want"] = None
            if want == "open":
                do_open()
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
        _screen[0] = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
screen = Files()
screen.present()
if __name__ == "__main__":
    ui.run_standalone()
