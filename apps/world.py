"""world -- TULIP WORLD: the file board, the games, and the room.

Three tabs. **Files** is what people have uploaded; tapping one opens a
detail view with the description and a Download button. **Leaderboard**
(the games tab, everywhere in the code) is
every app keeping a `high_scores` shelf on the kv drawer that is still
up on the board — or built into the machine — the
leaderboard app folded in as a tab, because a board of games IS this
board's business and a second app meant a second place to sign in, a
second chat idiom and a hardcoded list of games. **Chat** is one room,
a textgrid, polled. `python/worldnet.py` is the protocol and this file
is only the drawing — which is why `world.files()` and
`world.download(3)` work at the prompt with this app never opened.

**THE GAMES LIST IS THE SCORE SHELVES INTERSECTED WITH THE BOARD.**
`worldnet.kv_all` is the dashboard's public route: every kv key with
the `ts` the server stamped on its last write, newest first. Keeping
only the `high_scores` rows keeps that order, and the ts of a game's
score table IS "when the last score arrived" — so active games sort to
the top with no clock arithmetic here and no new route there. But a kv
row OUTLIVES its board item by design (the server deletes nothing on
the shelf), so the board listing fetched beside it is the other half
of the answer: only games still ON the board are shown — or BUILT IN
(GAMES_BUILTIN, read off the launcher's own Games folder), which are
never on the board and on every Tulip — or a deleted game keeps a slot
full of scores nobody can download, run, or see the point of, which is
exactly how it was reported. The old leaderboard app instead carried a
hardcoded tuple of six games and a kv_get per game per visit.

**A GAME'S CHAT IS ITS `comments` KEY**, the leaderboard app's shape
kept intact so nothing already written is orphaned: a list of
`{who, text, ts}`, oldest first, capped at COMMENT_MAX, read-modify-
write with the last writer winning the whole list — a hobby board's
race, priced in lost comments and not in corruption. It is per-game
where the chat tab's room is machine-wide, which is why it lives in the
game's modal rather than being a fourth tab.

**EVERY ROW HAS A PICTURE, AND AN APP'S OWN ONE WINS.** A folder that
uploaded an `icon.png` shows it; everything else gets the machine's
generic folder or page, the same two `ui.pick` draws. There is no
"upload a picture" step any more and no picture that is not an icon: the
board and the launcher read one file, `<app>/icon.png`, so they cannot
disagree about what an app looks like. The icons for a screenful arrive
in ONE request (`worldnet.icons`), which is atlas's rule.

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
import sys
import time

import appicon
import appshot
import surfer
import ui
import worldnet

W, H = ui.W, ui.APP_H

# LIGHT, deliberately: it came back from the bench as "hard to see
# there's two tabs" in the old dark scheme, where the selected face and
# the dim face were four counts of grey apart. Dark ink on light paper,
# and the two tab states two OBVIOUS shades: the selected tab wears the
# page's own near-white (the join disappears -- the widget's design) and
# the unselected ones a clearly darker grey.
C_BG = surfer.rgb(235, 238, 244)
C_PANEL = surfer.rgb(120, 128, 148)
C_ROW = surfer.rgb(250, 251, 253)
C_ROW2 = surfer.rgb(238, 241, 246)
C_INK = surfer.rgb(24, 28, 40)
C_DIM = surfer.rgb(98, 106, 126)
C_OK = surfer.rgb(22, 128, 62)
C_WARN = surfer.rgb(186, 74, 40)
C_TAB = surfer.rgb(176, 182, 196)
# EACH TAB'S PAGE HAS ITS OWN PAPER now — files keeps the house grey,
# the room is a light blue, the games a light green — so which third of
# the app you are in reads from the whole screen and not only from the
# strip. All three sit at the same luminance as C_BG, because the ink,
# the rows and the fields on top of them were picked against that.
#
# AND SO DOES EACH TAB, both states, set per tab at build
# (`tabs.set_face(i, c)` / `set_dim(i, c)` — surfer grew the per-tab
# pair for exactly this): the bright face is the tab's own page
# background, so tab and page join seamlessly on every page without
# anything following the selection around; the dim face is a darker
# shade OF THE SAME COLOUR — the same ~2/9 drop C_BG takes to C_TAB —
# so an unselected tab still says which page it opens while clearly
# saying "not this one", the two-OBVIOUS-shades lesson the strip was
# built on.
C_BG_CHAT = surfer.rgb(214, 228, 246)    # the room
C_BG_GAMES = surfer.rgb(214, 240, 220)   # the games
PAGE_BG = (C_BG, C_BG_CHAT, C_BG_GAMES)  # indexed by tab: files, chat, games
PAGE_DIM = (C_TAB,
            surfer.rgb(160, 178, 200),   # the room's blue, dimmed
            surfer.rgb(160, 190, 172))   # the games' green, dimmed
# THE `app` PILL, and it has to be a RECT with a label on it: a label's
# colour is baked when the node is made and `set_color` is a silent
# no-op on one (rally's rule), so the tag's colour lives in the plate
# and the word stays paper-white on top of it.
C_PILL = surfer.rgb(22, 128, 62)
# ...and an EXCLUSIVE APP's, a .tx file (docs/tulip2_api.md): a compiled
# program that takes the whole machine. A different colour because it is
# a different promise: it has no source to read.
C_PILL_TX = surfer.rgb(196, 84, 20)
C_PILL_INK = surfer.rgb(255, 255, 255)
C_FIELD = surfer.rgb(255, 255, 255)
C_FIELD_ON = surfer.rgb(214, 226, 252)   # a focused field, visibly so
# THE CHAT'S THREE COLUMNS, so the eye can find a name and a time
# without reading them. Both are DARK, because the transcript sits on
# this app's near-white paper and the only thing that separates a
# column from the prose beside it is contrast against the page — a
# bright purple on white is decoration, a dark one is a column.
C_WHO = surfer.rgb(96, 48, 140)     # dark purple: who said it
C_AGE = surfer.rgb(176, 84, 16)     # dark orange: how long ago

FIELD_H = 30

# TALLER THAN A BUTTON, on purpose: these are the two halves of the app
# and the strip is the only thing saying which one you are in. 56px is
# 8.4 mm on the panel, past every thumb guideline there is.
TAB_H = 56
PAGE_Y = TAB_H
PAGE_H = H - TAB_H - 4

ROW_H = 46                     # 6.9 mm on the panel -- the touch floor
ROW_ICON = 26                  # the folder mark, inside a row
ROWS_SHOWN = 8

PILL_W, PILL_H = 38, 18        # "app", and nothing longer will go in it

# HOW STILL A FINGER HAS TO BE FOR A RELEASE TO COUNT AS A TAP. Under
# surfer's own 8 px steal, deliberately — the launcher's lesson: a
# gesture the scrollview has already taken must never also read as a
# tap, or scrolling past a name opens that person's card.
TAP_SLOP = 6

# THE ROW WHERE THE SD TOGGLE WOULD BE, on hardware with no card in.
NO_SD = "Please use an SD card to store programs"

# WHAT A SCREENSHOT ASKS THE DETAIL PANEL FOR. The panel's bottom half —
# the note, the sd toggle, the button row — is laid out from `y0 + dh`,
# so growing `dh` opens a band between the description and the note and
# moves nothing else.
#
# ASKED FOR, NOT TAKEN: `_panel` clamps to the screen, so the band is
# MEASURED off the panel that was actually granted (`SHOT_TOP` to
# `dh - SHOT_FOOT`) rather than assumed to be this number. A constant
# band on a clamped panel draws the picture straight through the note
# and the buttons under it, which is what the first cut did on a 546-row
# app area.
SHOT_BAND = 280
SHOT_TOP = 140      # under a two-line description
SHOT_FOOT = 126     # ...and clear of the note at dh - 120

POLL_FRAMES = 90               # ~1.5 s between chat polls at 60 fps


# NARROW IS A SCREEN THIS APP CANNOT LAY OUT IN ONE ROW, and the number
# is what the toolbar actually needs: two buttons, the search box, `go`,
# and the sign-in door at the right. Under it the toolbar goes to two
# rows and the list rows drop their right-hand columns. A phone held
# upright is 402.
NARROW = W < 640
TOOL_ROWS = 2 if NARROW else 1
TOOL_H = 42 * TOOL_ROWS          # what the toolbar takes off the list

# HOW FAR BACK THE ROOM GOES, in screenfuls. The REPL keeps ten; a chat
# is a conversation rather than a log and four is what you scroll back
# through to catch up, so the rest is memory spent on something nobody
# reads.
CHAT_SCREENS = 4
# The age column, on the right of a message's FIRST line. It costs the
# text those columns, which is why a narrow screen does not have one —
# the same call the list rows make about owner and download count, and
# for the same reason: on a phone that space is the message.
CHAT_AGE_W = 0 if NARROW else 15

# THE CHAT GRID IS MEASURED, tracker's rule: a textgrid sizes its cell
# from the house mono face, which is a PREFERENCE, and a hardcoded 92x16
# is right for one screen and one font. mono16 gives 92 columns at 1024
# and 37 on a phone.
_cell = surfer.font(ui.FONT_MONO)
CHAT_COLS = max(20, (W - 24) // max(1, _cell.cell_w))
CHAT_ROWS = max(4, (PAGE_H - 80) // max(1, _cell.cell_h))

# THE GAMES TAB IS THE THIRD, not the middle, and that is an address
# rather than a ranking: the chat tab has been index 1 since the app was
# two tabs, `frame()` reads that number for the unread badge and the
# test driver taps it by value — so the new tab takes the new index and
# nothing that already worked has to move.
TAB_CHAT = 1
TAB_GAMES = 2

# The games list: two columns of game cells (one on a phone, where two
# would be 190 px each and the score table would not fit its own line),
# each cell an icon, the name, when the last score landed, and the top
# GAME_TOP scores. The cell's height is DERIVED from the mono face the
# score lines are drawn in — a preference, not a number — plus the
# 44 px icon-and-name band and a little ground.
GAME_COLS = 1 if NARROW else 2
GAME_TOP = 3
GAME_ROW_H = 44 + GAME_TOP * _cell.cell_h + 10
GAME_ICON = 32                 # appicon's own size; drawn as baked

# The per-game chat, the leaderboard app's shelf shape verbatim so
# comments already posted survive the move: key `comments` beside
# `high_scores` on the game's own kv drawer.
SCORES_KEY = "high_scores"
COMMENT_KEY = "comments"
COMMENT_MAX = 30
GM_CROW = 20                   # a comment row's pitch, FONT_SMALL + air

# THE BUILT-IN GAMES SHOW BESIDE THE BOARD'S — solitaire, rally,
# parallax, the NES — read off the launcher's own Games folder rather
# than retyped here, the colour-words rule: a game added to that policy
# table joins this tab with no edit in this file.
GAMES_BUILTIN = dict(ui.LAUNCHER_GROUPS).get("Games", ())


def _panel(want_w, want_h):
    """A centred modal box that FITS. Returns (x, y, w, h).

    Every panel here used to be arithmetic on 1024 — `W - 400` wide,
    `(W - 600) // 2` from the left — which on a 402-wide screen is a
    box two pixels across and a field of NEGATIVE width. surfer refuses
    to build one of those and the app died on the way up, taking the
    launcher tap with it: `RuntimeError: node pool exhausted`, which is
    what the binding says for any node it could not make.

    The margin is 8 and the box never exceeds the screen, so the worst
    case is a panel as wide as the machine rather than one nobody can
    see."""
    w = min(want_w, W - 16)
    h = min(want_h, H - 16)
    return (W - w) // 2, max(8, (H - h) // 3), w, h


def _fit(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 2] + ".."


def _fit_px(s, room, x, y, color):
    """A FONT_SMALL label of `s` no wider than `room` pixels, cut with
    ".." when it has to be. Measured, since a label carries the width of
    its own text: one guess from the ratio, then a character at a time."""
    s = " ".join(str(s).split())            # a description may hold newlines
    lab = surfer.label(s, x, y, color, ui.FONT_SMALL)
    if lab.w <= room or len(s) < 4:
        return lab
    n = max(1, len(s) * room // lab.w)
    while n > 1:
        lab.set_text(s[:n].rstrip() + "..")
        if lab.w <= room:
            break
        n -= 1
    return lab


def _tab(emoji, word):
    """A tab's legend: the picture and the word, or the word alone on a
    build whose emoji set does not carry it. Never a placeholder -- a
    name that is not in the set drawing SOMETHING is the one failure
    nothing downstream could detect."""
    ch = surfer.emoji(emoji)
    return ("%s %s" % (ch, word)) if ch else word


def _is_tx(it):
    """Is this board item an exclusive app: a single .tx file?"""
    return (it.get("kind") == "file"
            and str(it.get("name", "")).lower().endswith(".tx"))


def _size(n):
    if n < 1024:
        return "%d B" % n
    if n < 1024 * 1024:
        return "%.1f K" % (n / 1024.0)
    return "%.1f M" % (n / 1048576.0)


def _of(got, total):
    """"1.2 of 9.1 MB": how far a download is, in the total's own unit."""
    if total < 1024 * 1024:
        return "%d of %d KB" % (got // 1024, (total + 1023) // 1024)
    return "%.1f of %.1f MB" % (got / 1048576.0, total / 1048576.0)


# What a popup may not do while its download is in the air.
DL_HOLDS = ("detail", "game", "close_detail", "close_game", "download", "download_run",
            "delete", "who", "game_download", "game_run")

# MicroPython's epoch is 2000 on the device and Unix on the desktop and
# web; the server's timestamps are Unix ms. One probe settles it.
_EPOCH_OFF = 946684800 if time.gmtime(0)[0] == 2000 else 0


def _ago(ts_ms):
    """`3 min ago`, in the biggest unit that reads. A machine whose
    clock is not set (a device before NTP lands) says nothing rather
    than lying -- every age it could compute would be nonsense."""
    if not ts_ms or time.gmtime()[0] < 2022:
        return ""
    s = int(time.time()) + _EPOCH_OFF - ts_ms // 1000
    if s < 0:
        s = 0
    if s < 5:
        return "just now"
    if s < 60:
        return "%d seconds ago" % s
    if s < 3600:
        n = s // 60
        return "%d minute%s ago" % (n, "" if n == 1 else "s")
    if s < 86400:
        n = s // 3600
        return "%d hour%s ago" % (n, "" if n == 1 else "s")
    n = s // 86400
    return "%d day%s ago" % (n, "" if n == 1 else "s")


class World(ui.App):

    # ------------------------------------------------------------ build
    def build(self):
        self.todo = None           # what the next frame should do
        # the text fields and which one has the keyboard: ui.Fields,
        # which also walks them on Tab (see _field)
        self.ring = ui.Fields(on=C_FIELD_ON, off=C_FIELD)
        self.items = []
        self.rows = []
        self.detail_id = None
        self.pending = None        # an in-flight request we are showing
        self.chat_last = 0
        self.chat_req = None
        self.chat_msgs = []        # what was SAID; the lines are rendered
        self.chat_lines = []       # ...what was drawn, for the tests
        self.chat_ages = []        # ...and how many columns the age took
        self.chat_whos = []        # ...and whose name each line carries
        self.who_open = False      # the who-is-this popup
        self.who_name = ""
        self.chat_scroll = 0       # rows back from live; 0 is the bottom
        self._drag_y = None
        self._drag_x = 0
        self._drag_from = 0
        self.unread = 0            # messages landed while chat was not up
        self.tick = 0
        self.pick_dirs_ok = True
        self.upload_path = None
        self.u_size, self.u_files = 0, 0
        self.u_weigh = None        # a folder waiting to be measured
        self.confirm_cb = None
        self.c_text_text = ""
        self._dl = None            # the download in the air, see _start_dl
        self.icons = {}            # item id -> Image, from one batch call
        self.icons_req = None
        self.shots = {}            # item id -> Image, one per opened detail
        self.shot_req = None
        self.shot_note = ""        # what the picture area is saying
        self.u_tx = False          # ...or an exclusive app, a .tx
        self.u_app = False         # does the folder being sent look like one
        self.u_shot = None         # ...and the PNG we took of it running
        # --- the games tab
        self.games = []            # [{app, ts, scores, top}], freshest first
        self.games_all = []        # ...every score shelf, before the board cut
        self.game_rows = []        # the cells drawn
        self.games_req = None      # the kv_all in flight, one at a time
        self.board_req = None      # ...and the board listing beside it
        self.game_board = {}       # board item name -> item, for download/run
        self._on_games = False     # the tab edge, for refresh-on-entry
        # --- the game modal
        self.game_open = False
        self.game_app = None       # which game the modal is showing
        self.game_item = None      # ...and its board item, or None
        self.game_comments = []    # the list last read off the kv shelf

        self.ui.add(surfer.rect(0, 0, W, H, C_BG))

        # THE PICTURE IS IN THE TAB'S OWN LABEL, which is what deleted
        # `_tab_icons` and its arithmetic. It used to be a sprite out of
        # the machine's folder/page pair plus a speech bubble built from
        # five rects -- two ways of drawing one kind of thing -- each
        # placed at an offset measured off a probe label, because the
        # widget centres its text and an icon beside it has to guess
        # where that lands. An emoji is a surfer FALLBACK FACE, so it is
        # just a character: the widget measures and centres the whole
        # legend, and there is nothing left to line up.
        #
        # WHAT IT COSTS IS SIZE, worth knowing before reaching for this
        # again: emoji are baked at 12 and 16px (a 24 existed and came
        # out on flash pressure), and a face takes the largest set that
        # fits its line -- so 16px is the ceiling against the 28px sprite
        # this replaced. A label cannot scale and an emoji is not an
        # Image, so that is a fact rather than a number to tune.
        # The last two args are the legend colours — surfer's defaults
        # are white-on-dark and vanish on this light face.
        # The strip says "leaderboard" — what the page IS — while the
        # code keeps saying games (TAB_GAMES, refresh_games, ...): the
        # label is for a person choosing a tab, the names are addresses.
        tabs = surfer.tabs(0, 0, W, H - 4,
                           (_tab("folder", "files"), _tab("speech", "chat"),
                            _tab("trophy", "leaderboard")),
                           TAB_H, C_BG, C_TAB, C_DIM, C_INK)
        self.ui.add(tabs)
        self.tabs = tabs
        # EACH TAB IN ITS PAGE'S OWN TWO COLOURS, once, here — see
        # PAGE_BG/PAGE_DIM. Nothing follows the selection: the widget
        # already swaps each tab between its own bright and dim faces.
        for i in range(len(PAGE_BG)):
            tabs.set_face(i, PAGE_BG[i])
            tabs.set_dim(i, PAGE_DIM[i])
        files_p, chat_p = tabs.page(0), tabs.page(TAB_CHAT)
        games_p = tabs.page(TAB_GAMES)

        self._build_files(files_p)
        self._build_chat(chat_p)
        self._build_games(games_p)
        self._build_detail()
        self._build_confirm()
        self._build_upload()
        self._build_who()
        self._build_game()

        self._who()
        self.refresh()

    # ------------------------------------------------------------ files
    def _build_files(self, page):
        page.add(surfer.rect(0, 0, W, PAGE_H, C_BG))

        # THE TOOLBAR IS ONE ROW OR TWO, decided by the room there is.
        # Everything here used to sit at a written-down x — the search
        # box at 278, `go` at 530, the sign-in door at W-116 — which on
        # a phone put four controls in the space of two and drew the
        # search field underneath the button that signs you out.
        up = surfer.button(10, 8, 100, 32, "upload")
        up.callback = lambda _v: self._ask("upload")
        page.add(up)

        rf = surfer.button(118, 8, 90, 32, "refresh")
        rf.callback = lambda _v: self._ask("refresh")
        page.add(rf)

        if NARROW:
            # A row of its own, and the box takes what the `go` button
            # leaves.
            qy, qx, gw = 50, 10, 66
            qw = W - qx - gw - 20
            gx = W - gw - 10
        else:
            # Unchanged: the wide row has a named place for each of
            # these, and the sign-in door sits at W-116 with the
            # signed-in-as line before it. Deriving the box's width from
            # W here put `go` underneath that door.
            qy, qx, qw, gx, gw = 8, 278, 248, 530, 70
            page.add(surfer.label("search", 224, 15, C_DIM, ui.FONT_SMALL))
        self.q = self._field(page, qx, qy, qw, submit="refresh",
                             live=lambda: self.tabs.value == 0
                             and not self._modal())
        go = surfer.button(gx, qy, gw, 32, "go")
        go.callback = lambda _v: self._ask("refresh")
        page.add(go)

        # Who I am, and the way in and out. It is on the FILES page rather
        # than floating over both because the task bar owns the top of the
        # screen and a second always-there strip would cost a row of list.
        #
        # SIGNING IN LIVES IN SETTINGS NOW (its World tab), where the
        # machine's other credentials live — so the button here is a door
        # rather than a dialog: signed out it reads "sign in" and goes
        # there (ui.world_login), signed in it reads "sign out" and does
        # it in place. The label IS the state, updated by _who().
        # Between the buttons and the door on a narrow screen, where the
        # `search` label is not.
        self.who_l = surfer.label("", 216 if NARROW else 620, 15, C_DIM,
                                  ui.FONT_SMALL)
        page.add(self.who_l)
        self.sign_b = surfer.button(W - 116, 8, 106, 32, "sign in")
        self.sign_b.callback = lambda _v: self._ask(
            "logout" if worldnet.signed_in() else "signin")
        page.add(self.sign_b)

        # AS MANY ROWS AS THERE IS ROOM FOR, under whichever toolbar
        # this screen got. ROWS_SHOWN was the 1024x600 answer and is the
        # ceiling now; a phone is taller and fits more.
        ly = 8 + TOOL_H
        rows = max(3, min(ROWS_SHOWN * 2, (PAGE_H - ly - 44) // ROW_H))
        self.list = surfer.scrollview(10, ly, W - 20, rows * ROW_H)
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
        self._fetch_icons()

    def _fill_rows(self):
        # DESTROY, not detach: a detached node keeps its slot in the
        # machine's 4096-node pool, and this runs on EVERY listing
        # refresh — a session of browsing leaked a screenful of row
        # groups per refresh until the pool ran dry (reported as
        # "node pool exhausted" opening a detail panel, hours later
        # and nowhere near the leak). destroy() frees the subtree;
        # legal here because a net callback runs in the host tick,
        # never inside surfer's touch dispatch.
        for n in self.rows:
            n.destroy()
        del self.rows[:]
        for i, it in enumerate(self.items):
            row = surfer.group(0, i * ROW_H)
            row.set_clip(W - 40, ROW_H - 4)
            row.add(surfer.rect(0, 0, W - 40, ROW_H - 4,
                                C_ROW if i % 2 else C_ROW2))
            # EVERY ROW GETS A PICTURE, and an app's OWN one wins.
            #
            # A picture per row is the whole reason a listing is
            # readable: a wall of near-identical strings has nothing for
            # the eye to land on, and "which of these is the app I
            # wrote" should not be a question you answer by reading.
            # So, in order: the item's own icon.png if it uploaded one,
            # then the machine's generic folder or page — the SAME two
            # `ui.pick` draws, because two pictures meaning "folder" on
            # one machine is worse than none.
            #
            # An emoji is not an option here: surfer's faces are
            # Latin-1/CP437 and carry no emoji at all, which is what the
            # `[]` this replaced actually was.
            ic = self._row_icon(it, 8, (ROW_H - 4 - ROW_ICON) // 2)
            nx = 10
            if ic is not None:
                row.add(ic)
                nx = 8 + ROW_ICON + 8
            # THE RIGHT-HAND COLUMNS ARE THE FIRST THING A NARROW ROW
            # LOSES. Size, age, owner and the download count sat at
            # W-240 and W-160, which on a phone is on top of the name
            # and the description — four columns of grey over the two
            # things that say what the item IS. Size stays, because it
            # is what decides whether you want it; the rest are in the
            # detail panel a tap away.
            wide = not NARROW
            row.add(surfer.label(_fit(it["name"], 30 if wide else 20),
                                 nx, 5, C_INK, ui.FONT_SMALL))
            # THE DESCRIPTION RUNS TO THE PILL'S COLUMN, measured. It was
            # cut at 46 characters, a number from before the right-hand
            # columns moved, and a proportional face makes a character
            # count the wrong unit anyway: most of the row sat empty
            # beside a description ending in "..". The room is from here
            # to where an `app` pill would start, pill or no pill, so
            # the cut lands in one column down the list.
            room = ((W - 300 if wide else W - 108) - PILL_W - 12) - 14 - nx
            row.add(_fit_px(it["descr"] or "-", room, nx, 25, C_DIM))
            # W-300, NOT W-240: the age used to be "just now" and is
            # "13 minutes ago" since the room learned to say seconds and
            # minutes, which is 90 px of type where 50 was budgeted. It
            # ran straight into the owner column beside it — two greys
            # overlapping, reported by the eye rather than by any test,
            # since both labels drew perfectly and simply sat on each
            # other.
            sx = W - 300 if wide else W - 108
            # THE `app` PILL, immediately left of the size column, which
            # is the one place free on BOTH shapes: the right-hand
            # columns are what a narrow row drops, and the name and
            # description are already cut to fit what is left. A fixed
            # column rather than a tag trailing the name, or its
            # position would jitter down the list with every name
            # length and stop being something the eye can scan.
            tag = self._row_tag(it)
            if tag:
                # MEASURED, BOTH WAYS. The word was placed by arithmetic
                # — the plate's top plus 3 — and sat visibly low in it,
                # because 3 is a guess about a face whose line height is
                # a PREFERENCE. A label carries the size of its own text
                # once built (`n.w`, `n.h`), so the plate is drawn round
                # the word rather than the word dropped into the plate.
                # This repo's own rule, learned on tb303's silkscreen
                # and gamma9001's wordmark; the vertical half of it is
                # new here.
                #
                # Built BEFORE the plate and added AFTER, because nodes
                # draw in the order they were added and the plate would
                # otherwise cover the word — atlas's caption bug.
                lab = surfer.label(tag, 0, 0, C_PILL_INK, ui.FONT_SMALL)
                pw = max(PILL_W, lab.w + 16)
                ph = max(PILL_H, lab.h + 6)
                px = sx - pw - 12
                py = (ROW_H - 4 - ph) // 2
                row.add(surfer.rect(px, py, pw, ph,
                                    C_PILL_TX if tag == "tx" else C_PILL))
                lab.x_pos = px + (pw - lab.w) // 2
                lab.y_pos = py + (ph - lab.h) // 2
                row.add(lab)
            row.add(surfer.label(_size(it["bytes"]), sx, 5, C_DIM,
                                 ui.FONT_SMALL))
            row.add(surfer.label(_ago(it.get("ts", 0)), sx, 25, C_DIM,
                                 ui.FONT_SMALL))
            if wide:
                # THE OWNER'S NAME IS ITS OWN BUTTON — a GROUP with the
                # handler on it, added over the row's, because a hit
                # walks UP from the topmost node: the row's own handler
                # is this group's ancestor, so a tap that misses the
                # name still opens the item. That is the rally badge's
                # arrangement and the settings font list's rule, and it
                # is what makes "tap a name" work without stealing the
                # row.
                # THE WHOLE COLUMN IS THE TARGET, both of its lines.
                # It was the name's own 20 rows, which is 3 mm on the
                # panel — under every thumb guideline there is, and the
                # test tapped the middle of the row and missed it
                # entirely. The download count lives inside it now, so
                # what you can hit is the column rather than one line
                # of type: the task bar's rule.
                og = surfer.group(W - 164, 0)
                og.set_clip(120, ROW_H - 4)
                og.add(surfer.label(_fit(it["owner"], 14), 4, 5, C_WHO,
                                    ui.FONT_SMALL))
                if it["gets"]:
                    og.add(surfer.label("%d get%s"
                                        % (it["gets"],
                                           "" if it["gets"] == 1 else "s"),
                                        4, 25, C_DIM, ui.FONT_SMALL))

                og.on_touch = self._tap("who", it["owner"])
                row.add(og)

            # ON THE GROUP. A handler on the background rect leaves every
            # label above it dead and only the gaps tappable.
            row.on_touch = self._tap("detail", i)
            self.list.add(row)
            self.rows.append(row)

    def _row_tag(self, it):
        """The pill's word for this row, or None for no pill.

        Split out from the two nodes that draw it for `_icon_image`'s
        reason: a surfer node is write-only from Python, so a test could
        otherwise only assert that SOMETHING was added to the row.
        `taskbar.layout()`'s contract, one app along.

        One word today, and the shape is a word rather than a boolean
        because the board is going to want to filter on this and
        "apps / everything else" is not the last cut anybody will ask
        for.
        """
        if _is_tx(it):
            return "tx"
        return "app" if it.get("app") else None

    def detail_shot(self):
        """What the detail panel's picture area is showing: `(item_id or
        None, note)`. The band draws a picture, a "loading" line or a
        failure, and all three are nodes nobody can read back."""
        return self.d_shot_drawn, self.shot_note

    def _icon_image(self, it):
        """WHICH picture this row draws — the app's own if it has one.

        Split out from the sprite it goes in because a sprite cannot be
        asked what it is showing: a surfer node is write-only from
        Python, so `make test-world` could otherwise only assert that
        SOMETHING was drawn, which every one of the three answers here
        satisfies. Same reason `taskbar.layout()` exists.

        A sprite is an image plus a rectangle, so the two generic ones
        cost NOTHING per row beyond the node — `ui.file_icons()` decodes
        them once for the session and every picker on the machine draws
        from that same pair. An uploaded icon is its own Image, held in
        `self.icons` for exactly the reason `appicon` holds its own: a
        surfer Image is not freed when Python drops it, so decoding one
        per refresh would leak a screenful at a time.
        """
        own = self.icons.get(it["id"])
        if own is not None:
            return own
        folder, page = ui.file_icons()
        return folder if it["kind"] == "folder" else page

    def _row_icon(self, it, x, y):
        """...and that picture as a sprite, ready to add, or None."""
        img = self._icon_image(it)
        if img is None:
            return None
        sp = surfer.sprite(img, x, y)
        if img.w and img.w != ROW_ICON:
            sp.scale = float(ROW_ICON) / img.w
        return sp

    def _fetch_icons(self):
        """The icons for what is on screen, in ONE request.

        Only for items that SAY they have one (`it["icon"]` comes back
        in the listing) and only for ones not already held, so a refresh
        of the same board asks for nothing at all. atlas's rule: a
        request per row fills a list in over ten seconds on a hotspot.
        """
        want = [it["id"] for it in self.items
                if it.get("icon") and it["id"] not in self.icons]
        if not want:
            return
        self.icons_req = worldnet.icons(want, done=self._icons_landed)

    def _icons_landed(self, r):
        import binascii
        self.icons_req = None
        got = ((worldnet._json(r) or {}).get("icons") or {}) if r.ok else {}
        for k, b64 in got.items():
            try:
                self.icons[int(k)] = surfer.image(binascii.a2b_base64(b64))
            except Exception:
                pass          # a bad icon costs that row its picture
        if got:
            # The rows were drawn before these landed, which is the
            # point of not blocking — so draw them again now there is
            # something new to draw.
            self._fill_rows()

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

    def unote(self, s):
        self.u_note_text = s
        self.u_note.set_text(_fit(s, 60))


    # ------------------------------------------------------------ fields
    def _field(self, parent, x, y, w, submit=None, mask=None, live=None):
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

        `live` says when the field is on screen -- its tab, or its
        dialog -- which is what keeps Tab (ui.Fields) inside the page
        you are looking at.
        """
        # A FLOOR, because surfer REFUSES a textinput of zero width or
        # less and the binding reports that as `node pool exhausted` —
        # so one panel laid out for a wider screen took the whole app
        # down with an error about something else entirely. A field too
        # narrow to type in is a bad layout; a field that cannot be
        # built is a bad app.
        w = max(48, w)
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
        # ON BOTH NODES: the textinput's own C handler (tap places the
        # caret) catches a tap on the text row before the group below is
        # ever walked, and the binding chains a Python on_touch after
        # the caret move. Group-only left the middle of the plate moving
        # the caret WITHOUT moving focus — keys kept landing in the last
        # field. Settings hit the same thing; this is the same fix.
        ti.on_touch = hit
        g.on_touch = hit
        parent.add(g)
        self.ring.add(ti, plate=bg, where=g, live=live,
                      on_enter=(lambda s=submit: self._ask(s))
                      if submit else None)
        return ti

    @property
    def focused(self):
        return self.ring.focused

    def _focus(self, ti):
        """One field at a time, and it SHOWS. Nothing else here can tell
        you where your typing is going."""
        self.ring.focus(ti)

    def _modal(self):
        """A dialog is up, so the tab pages' fields are not reachable.
        A `hidden` node cannot be asked, so this reads the app's own
        record of what is open; ui.pick answers for itself -- it is the
        machine's modal rather than one of this app's dialogs."""
        return self.upload_open or self.game_open or ui.pick_open()

    # ----------------------------------------------------------- detail
    def _build_detail(self, with_shot=False):
        """The item panel, in one of its TWO heights.

        **AN ITEM WITH A SCREENSHOT NEEDS A TALLER PANEL, AND ONE
        WITHOUT MUST NOT HAVE IT.** Everything else here is built once
        and shown (midicontrol's rule, and this file's own `_build_*`
        habit), which works because those dialogs hold the same things
        every time. This one does not: a folder app carries a picture of
        itself running and a song carries nothing at all, and a single
        panel sized for the picture is a 200-pixel hole in every row
        that is not an app — on a machine where the whole app area is
        546 rows.

        So it is rebuilt when the SHAPE changes, and only then:
        `open_detail` compares what it needs against what is up. That
        is legal here for the same reason everything else in this file
        is — a tap only ever sets `self.todo`, so the destroy happens in
        `frame()` rather than inside the touch dispatch that is walking
        the tree being freed.
        """
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None      # modal: swallow the misses
        # Sized to what it HOLDS -- a name, a meta line, four lines of
        # description and one row of buttons -- not to the screen. The
        # old W-160 x 420 panel was mostly empty air.
        # 330 tall, not 290: the sd toggle has its own row above the
        # buttons — its first placement shared the button row and sat
        # exactly under `close`
        x0, y0, dw, dh = _panel(640, 330 + (SHOT_BAND if with_shot else 0))
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.d_name = surfer.label("", x0 + 16, y0 + 14, C_INK, ui.FONT_BIG)
        g.add(self.d_name)
        self.d_meta = surfer.label("", x0 + 16, y0 + 54, C_DIM, ui.FONT_SMALL)
        # Mirrored for the reason every line in this app is: a label is
        # write-only from Python. This one leads with `app` or `folder`,
        # which is the item's KIND as the panel states it.
        self.d_meta_text = ""
        g.add(self.d_meta)
        # FEWER LINES WHEN THERE IS A PICTURE, because the two are
        # competing for the same rows and the picture is the thing
        # somebody opened this for. Four lines of description with no
        # picture, two with — and the descriptions on this board are a
        # phrase ("problabably", "a game"), so what is lost is slack.
        self.d_desc = []
        for i in range(2 if with_shot else 4):
            l = surfer.label("", x0 + 16, y0 + 100 + i * 20, C_INK,
                             ui.FONT_SMALL)
            g.add(l)
            self.d_desc.append(l)
        # THE PICTURE OF IT RUNNING, in the band the extra height made.
        # A GROUP rather than a sprite kept in a field, because what
        # goes in it changes three times per open — nothing, then a
        # "loading" line, then the picture — and a group is the one
        # thing here that can be emptied. Its own clip is what stops a
        # picture that came back bigger than expected from drawing over
        # the buttons: a sprite is scaled to fit, but the fit is
        # arithmetic and the clip is a guarantee.
        # MEASURED OFF THE PANEL THAT WAS GRANTED, never off SHOT_BAND.
        # `_panel` clamps to the screen, so on a 546-row app area the
        # 610 asked for above comes back as 530 — and a band drawn at
        # its full nominal height would run straight through the note
        # and the buttons under it.
        self.d_shot_box = (x0 + 16, y0 + SHOT_TOP, dw - 32,
                           (dh - SHOT_TOP - SHOT_FOOT) if with_shot else 0)
        sg = surfer.group(self.d_shot_box[0], self.d_shot_box[1])
        sg.set_clip(max(1, self.d_shot_box[2]), max(1, self.d_shot_box[3]))
        g.add(sg)
        self.d_shot = sg
        self.d_shot_kids = []
        self.d_shot_drawn = None    # the item id whose picture is up
        self.detail_has_shot = with_shot

        self.d_note = surfer.label("", x0 + 16, y0 + dh - 120, C_OK,
                                   ui.FONT_SMALL)
        self.d_note_text = ""
        g.add(self.d_note)
        # MADE ON A NEWER TULIP THAN THIS ONE — the `built_on` tag
        # against this build's own VERSION, ui.version_tuple both
        # sides. Its own label above the note rather than a dnote(),
        # because the note is green and gets overwritten by the first
        # download status, and this is a warning that should stand
        # while you decide. Absent tags stay silent (version_tuple's
        # contract): a board full of warnings about old uploads is
        # noise, and a wrong warning teaches people to ignore the
        # real one.
        self.d_newer = surfer.label("", x0 + 16, y0 + dh - 140, C_WARN,
                                    ui.FONT_SMALL)
        self.d_newer_text = ""
        g.add(self.d_newer)

        dl = surfer.button(x0 + 16, y0 + dh - 56, 130, 38, "download")
        dl.callback = lambda _v: self._ask("download")
        g.add(dl)
        self.d_dl = dl
        # THE COMMON CASE, ONE TAP. Almost everything on this board is an
        # app, and downloading one and then going to find it in the
        # launcher is two acts for one intention. It is the same download
        # — the overwrite question included — with a `run` on the end.
        self.d_run = surfer.button(x0 + 156, y0 + dh - 56, 180, 38,
                                   "download and run")
        self.d_run.callback = lambda _v: self._ask("download_run")
        g.add(self.d_run)
        self.d_del = surfer.button(x0 + 346, y0 + dh - 56, 110, 38, "delete")
        self.d_del.callback = lambda _v: self._ask("delete")
        g.add(self.d_del)
        cl = surfer.button(x0 + dw - 116, y0 + dh - 56, 100, 38, "close")
        cl.callback = lambda _v: self._ask("close_detail")
        g.add(cl)
        self.d_close = cl
        # ...AND THE OWNER'S NAME HERE TOO, in its own colour and its
        # own hit box. The meta line is ONE label — a name inside a
        # sentence cannot be hit-tested — so this is a second, coloured
        # copy sitting after it, which is also the only way the name can
        # be a different colour at all: a label's colour is baked when
        # the node is made (rally's rule).
        self.d_by = surfer.group(x0 + 16, y0 + 74)
        self.d_by.set_clip(220, 22)
        self.d_by_label = surfer.label("", 0, 3, C_WHO, ui.FONT_SMALL)
        self.d_by.add(self.d_by_label)
        self.d_by.on_touch = lambda ph, _x, _y: (
            self._ask("who", self.d_by_name) if ph == surfer.TOUCH_DOWN
            else None)
        self.d_by_name = ""
        g.add(self.d_by)

        # WHERE it lands: internal flash is small on real Tulip
        # hardware and is kept for settings, so a mounted card gets a
        # "to sd card" toggle on its own row above the buttons — the
        # button row is full, and the first placement put this exactly
        # under `close`. ON by default on hardware (`_sd_on`), and
        # remembered through appdata once somebody changes it. With no
        # card the row is a WARNING instead, on hardware only: a control
        # that can only do nothing is worse than no control, but a board
        # filling its settings flash with programs deserves a sentence.
        # Both are built and one is shown per open (`_sd_row`), because
        # a card can come and go (`share`) while the panel exists.
        self.dl_sd = surfer.checkbox(x0 + 16, y0 + dh - 92)
        self.dl_sd.value = self._sd_on()
        self.dl_sd.callback = self._sd_toggled
        g.add(self.dl_sd)
        self.dl_sd_label = surfer.label("download to sd card", x0 + 52,
                                        y0 + dh - 88, C_DIM, ui.FONT_SMALL)
        g.add(self.dl_sd_label)
        self.d_nosd = surfer.label(NO_SD, x0 + 16, y0 + dh - 88, C_WARN,
                                   ui.FONT_SMALL)
        g.add(self.d_nosd)
        self.d_nosd_text = ""       # what the warning row says, for tests
        self._sd_row()

        g.hidden = True
        self.detail = g
        self.detail_open = False
        self.ui.add(g)

    def _sd_row(self):
        """The toggle when a card is mounted; the no-card warning on
        hardware when none is; nothing on a desktop with no card."""
        card = bool(self._sd())
        self.dl_sd.node.hidden = not card
        self.dl_sd_label.hidden = not card
        self.d_nosd_text = NO_SD if (not card and worldnet.HARDWARE) else ""
        self.d_nosd.hidden = not self.d_nosd_text
        if card:
            self.dl_sd.value = self._sd_on()

    def open_detail(self, i):
        if not 0 <= i < len(self.items):
            return
        it = self.items[i]
        # THE PANEL'S SHAPE FIRST, because everything below writes into
        # the nodes it makes. Only when the answer CHANGES: opening two
        # apps in a row rebuilds nothing.
        want = bool(it.get("shot"))
        if want != self.detail_has_shot:
            self.detail.destroy()
            self._build_detail(with_shot=want)
        self._sd_row()
        self.detail_id = it["id"]
        self.d_name.set_text(_fit(it["name"], 34))
        ago = _ago(it.get("ts", 0))
        # `app` goes FIRST in the meta line, where `kind` was, because it
        # is the more useful of the two: "folder" says how it is stored
        # and "app" says what it IS.
        self.d_meta_text = ("%s  -  %s  -  %d download%s%s"
                            % ("exclusive app" if _is_tx(it)
                               else "app" if it.get("app") else it["kind"],
                               _size(it["bytes"]),
                               it["gets"], "" if it["gets"] == 1 else "s",
                               ("  -  " + ago) if ago else ""))
        self.d_meta.set_text(self.d_meta_text)
        self.d_by_name = it["owner"]
        self.d_by_label.set_text("by %s" % _fit(it["owner"], 20))
        self._show_shot(it)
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
        # Strictly newer, both sides parseable, or nothing. Comparing
        # tuples, never the strings — ui.version_tuple's whole point.
        mine = ui.version_tuple(worldnet.built_on())
        theirs = ui.version_tuple(it.get("built_on"))
        self.d_newer_text = (
            "made on a newer Tulip - yours may be out of date"
            if mine is not None and theirs is not None and theirs > mine
            else "")
        self.d_newer.set_text(self.d_newer_text)
        self.dnote("")
        self.detail.hidden = False
        self.detail_open = True

    def close_detail(self):
        self.detail.hidden = True
        self.detail_open = False

    # ------------------------------------------------- the app's picture
    # HOW MANY SCREENSHOTS TO KEEP. A surfer Image is not freed when
    # Python drops it, so an unbounded cache is a leak with a nice name —
    # and a shot is a real picture rather than a 26px mark, so the
    # icons' "keep them all for the session" bargain does not carry
    # over. Four is enough that going back to one you just looked at is
    # instant, and the evicted one is DESTROYED, which is the half that
    # makes it a cache instead of a slow leak.
    SHOT_CACHE = 4

    def _show_shot(self, it):
        """Put the item's screenshot in the band, or say why there isn't one.

        Three states and they arrive in this order: nothing (the item
        has none), "loading" (it has one and it is in the air), and the
        picture. The middle one has to exist — `net.py` does not block,
        so an empty band and a band whose picture has not landed yet
        look identical, and this app's whole idiom is to say which of
        the two it is.
        """
        for n in self.d_shot_kids:
            n.destroy()             # freed, not parked: _fill_rows' rule
        del self.d_shot_kids[:]
        self.d_shot_drawn = None
        self.shot_note = ""
        if not it.get("shot") or not self.detail_has_shot:
            return
        img = self.shots.get(it["id"])
        if img is None:
            self.shot_note = "loading the picture ..."
            self._add_shot_kid(surfer.label(self.shot_note, 0, 6, C_DIM,
                                            ui.FONT_SMALL))
            # ONE IN FLIGHT. Tapping down a list of apps starts a
            # request per row otherwise, and the answers come back in
            # whatever order the network felt like — the last to land
            # wins the band, which may not be the row you are looking
            # at. `_shot_landed` checks the id it was asked for anyway;
            # this stops the requests being made at all.
            if self.shot_req is not None:
                self.shot_req.cancel()
            want = it["id"]
            self.shot_req = worldnet.shot(
                want, done=lambda r, i=want: self._shot_landed(r, i))
            return
        self._draw_shot(it["id"], img)

    def _add_shot_kid(self, n):
        self.d_shot.add(n)
        self.d_shot_kids.append(n)

    def _draw_shot(self, item_id, img):
        _bx, _by, bw, bh = self.d_shot_box
        if not img.w or not img.h or bw <= 0 or bh <= 0:
            return
        # FIT, NEVER FILL, and never bigger than life. The capture was
        # already scaled to a ceiling on the machine that took it
        # (appshot.MAX_W/MAX_H), so on a wide screen this is usually 1.0
        # and the picture is shown at the size it was made — which is
        # the only size it is sharp at.
        k = min(1.0, float(bw) / img.w, float(bh) / img.h)
        sp = surfer.sprite(img, int((bw - img.w * k) // 2),
                           int((bh - img.h * k) // 2))
        if k != 1.0:
            sp.scale = k
        self._add_shot_kid(sp)
        self.d_shot_drawn = item_id
        self.shot_note = "picture"

    def _shot_landed(self, r, item_id):
        self.shot_req = None
        if not r.ok:
            # The item is still perfectly downloadable; only its picture
            # is missing, so this is a line rather than an error.
            if self.detail_id == item_id:
                for n in self.d_shot_kids:
                    n.destroy()
                del self.d_shot_kids[:]
                self.shot_note = "no picture: %s" % worldnet.why(r)
                self._add_shot_kid(surfer.label(_fit(self.shot_note, 60),
                                                0, 6, C_DIM, ui.FONT_SMALL))
            return
        try:
            img = surfer.image(r.data)
        except Exception:      # noqa: BLE001 — a bad PNG costs one picture
            return
        # EVICT BEFORE INSERTING, and destroy what goes. An Image whose
        # SPRITE is still in the tree draws from freed memory and exits
        # with status 0 and no traceback anywhere, so the one currently
        # on screen is never a candidate.
        while len(self.shots) >= self.SHOT_CACHE:
            for k in self.shots:
                if k != self.d_shot_drawn:
                    self.shots.pop(k).destroy()
                    break
            else:
                break
        self.shots[item_id] = img
        if self.detail_id == item_id and self.detail_open:
            for n in self.d_shot_kids:
                n.destroy()
            del self.d_shot_kids[:]
            self._draw_shot(item_id, img)

    # --------------------------------------------------------- download
    def do_download(self, replace=False, run=False):
        if self.detail_id is None:
            return
        it = self._item(self.detail_id)
        if it is None:
            return
        name = worldnet.safe_name(it["name"])
        dest = self._dest()
        target = (dest.rstrip("/") + "/" + name) if dest else name
        if not replace and self._exists(target):
            # The intent has to survive the question, or answering
            # "replace" downloads it and forgets you asked it to run.
            return self.ask_confirm(
                "%s is already there. Replace it?" % _fit(name, 40),
                lambda: self.do_download(True, run))
        self._start_dl(it, run, replace, dest, self.dnote,
                       [self.d_dl, self.d_run, self.d_del, self.d_close], "run")

    def _start_dl(self, it, run, replace, dest, note, buttons, job):
        """Fetch `it` into the popup that asked, which stays up until the
        bytes are on the disk.

        `note` writes that popup's status line and `buttons` are the ones
        put away meanwhile, close included; `frame()` drops their jobs too
        (DL_HOLDS). A failure brings them back, and net.py gives up on a
        silent server after a minute, so a popup cannot be held for good.

        `dest` is the toggle as it stood when the download was asked for,
        not wherever it moves while the bytes are in the air."""
        d = {"it": it, "run": run, "replace": replace, "dest": dest,
             "note": note, "buttons": buttons, "job": job, "req": None,
             "landed": None, "wait": 0, "shown": None}
        self._dl = d
        for b in buttons:
            b.node.hidden = True
        self._dl_show(d)
        # fetch can refuse on the spot, through `done`, before it returns
        d["req"] = worldnet.fetch(it["id"], dest=dest, size=it.get("bytes"),
                                  kind=it["kind"],
                                  done=lambda r: self._dl_landed(r, d))

    def _dl_show(self, d):
        """The status line, rewritten only when it would read differently."""
        got, total = d["req"].progress() if d["req"] else (0, None)
        total = total or d["it"].get("bytes") or 0
        if got and total:
            s = "downloading " + _of(min(got, total), total)
        elif total >= 1024 * 1024:
            # nothing yet; and all a browser can say until it has the lot
            s = "downloading %s ..." % worldnet._mb(total)
        else:
            s = "downloading ..."
        if d["run"]:
            s += "  (then run)"
        if s != d["shown"]:
            d["shown"] = s
            d["note"](s)

    def _dl_landed(self, r, d):
        """The body is here, or is not coming. A net callback."""
        if d is not self._dl:
            worldnet._discard(r)    # the app is on its way out
            return
        if not r.ok:
            return self._dl_done(d, "could not: %s" % worldnet.why(r))
        d["landed"] = r
        # Unpacking a big folder stops the frame for seconds, so the line
        # that says so has to be on the glass first: `frame()` saves it
        # two frames from now. Behind another app there is no frame.
        d["note"]("unpacking ..." if d["it"]["kind"] == "folder"
                  else "saving ...")
        d["wait"] = 2
        if ui.current() is not self.ui:
            self._dl_save(d)

    def _dl_save(self, d):
        it = d["it"]
        try:
            ok, msg = worldnet.save(d["landed"], it["name"], it["kind"],
                                    d["replace"], dest=d["dest"])
        except OSError as e:
            ok, msg = False, "could not write it: %s" % e
        self._dl_done(d, msg)
        # RUN ON THE NEXT FRAME, never from here: starting an app presents
        # a screen over the one this app is drawing into -- the launcher's
        # rule, which every other handler in this file already obeys.
        if ok and d["run"]:
            name = worldnet.safe_name(it["name"])
            if _is_tx(it) and d["dest"]:
                # a .tx is run by its PATH, and the card is not the cwd
                name = d["dest"].rstrip("/") + "/" + name
            self.todo = (d["job"], name)

    def _dl_done(self, d, msg):
        self._dl = None
        for b in d["buttons"]:
            b.node.hidden = False
        if self.d_del in d["buttons"]:
            self.d_del.node.hidden = d["it"]["owner"] != worldnet.whoami()
        d["note"](msg)

    def _dl_tick(self):
        d = self._dl
        if d is None:
            return
        if d["landed"] is None:
            self._dl_show(d)
        elif d["wait"]:
            d["wait"] -= 1
        else:
            self._dl_save(d)

    def closing(self):
        """Quitting mid-download gives it up, and its temp with it."""
        d, self._dl = self._dl, None
        if d is None:
            return
        if d["landed"] is not None:
            worldnet._discard(d["landed"])
        elif d["req"] is not None:
            d["req"].cancel()

    def do_run_tx(self, path, report):
        """Run a downloaded exclusive app. It takes the whole machine
        until it exits, so this call does not return until then; that is
        legal here because `do_run` is only ever reached from `frame()`.

        Through the HOST's `exclusive` where there is one (it keeps the
        radio and Bluetooth polled while the program runs), and never
        `import tulip`, which boots a second machine."""
        try:
            import exclusive
            if not exclusive.supported():
                return report("downloaded - this Tulip cannot run "
                              "exclusive apps")
            host = sys.modules.get("tulip")
            run = getattr(host, "exclusive", None) or exclusive.run
            code = run(path)
            if code is None and exclusive.live():
                # a browser: started, and the host runs it from here on
                return report("running %s"
                              % _fit(path.rsplit("/", 1)[-1], 24))
        except Exception as e:
            return report("downloaded, but it will not run: %s" % e)
        report("%s finished (%s)" % (_fit(path.rsplit("/", 1)[-1], 24), code))

    def do_run(self, name, report=None):
        """Start what was just downloaded, by name. `report` is where
        the outcome is written — the detail panel's line by default, the
        game modal's when the run came from there.

        `ui.start` is the launcher's own route: it focuses an app that is
        already running and imports one that is not, which is exactly
        right for a thing you may have downloaded twice.

        **CHECKED FIRST, BECAUSE THE FAILURE IS SILENT.** A folder with
        no `main.py` is not an app, and `__import__` on a directory with
        no `__init__.py` SUCCEEDS QUIETLY in MicroPython -- it imports
        nothing, runs nothing and raises nothing (ui.app_folder's own
        docstring says so, and it is why that function exists). So a
        `try` around `ui.start` catches everything except the case this
        button will actually meet: somebody tapping it on a song, a ROM
        or a folder of pictures, and getting no app and no complaint.
        """
        report = report or self.dnote
        if name.lower().endswith(".tx"):
            return self.do_run_tx(ui.tx_path(name), report)
        if not self._runnable(name):
            return report("downloaded - but %s is not an app, so there "
                          "is nothing to run" % _fit(name, 30))
        try:
            ui.start(name)
        except Exception as e:
            report("downloaded, but it will not run: %s: %s"
                   % (type(e).__name__, e))

    # ----------------------------------------------------------- delete
    def do_delete(self):
        """Take it off the board.

        **THIS WAS THE TAIL OF `do_run`, AND IT ATE PEOPLE'S UPLOADS.**
        `download and run` ended by calling `worldnet.remove()` on the
        item it had just run, so downloading your own app DELETED IT
        FROM THE BOARD — and the button that was supposed to do this
        called `self.do_delete()`, which did not exist at all. A
        mis-merge, and the two halves hid each other: the delete button
        raised AttributeError (which the host catches, so the app simply
        vanished), and the deleting was happening somewhere nobody would
        look for it.

        The reason it went unnoticed for so long is that it FAILS SAFE on
        anything you do not own — the server checks, so downloading
        somebody else's app 401s on the way out and their item survives.
        It only destroys YOUR OWN, which is the half nobody else can
        see. In the log: `DELETE /api/world/item/6 -> 401` for another
        person's folder, `DELETE /api/world/item/9 -> 200` for the
        uploader's own, one line after downloading it.

        It ASKS first, like every other destructive thing here. The
        server is the real guard — an item is deleted by its owner or
        not at all — but a board is a thing other people are reading,
        and one tap should not be the whole of taking something off it.
        """
        if self.detail_id is None:
            return
        it = self._item(self.detail_id)
        if it is None:
            return
        # NAMED, NOT "THE BOARD". Reported from a Tulip: "What is the
        # 'Board'? My tulip board or the bulletin board?" — and it is a
        # fair question on a machine that IS a board, in an app whose
        # own word for itself is TULIP WORLD. It also says WHOSE copy
        # goes, which is the fact that makes this irreversible: this is
        # a public place and deleting takes it away from everybody, not
        # off this Tulip.
        #
        # ...AND THE BUTTONS SAY WHAT THEY DO. This call did not pass a
        # pair, so it inherited `ask_confirm`'s default — the OVERWRITE
        # pair — and asked "Take probably off the board? This cannot be
        # undone." over buttons reading `replace` and `keep`. Reported
        # in the same breath, and rightly: `replace` is not one of the
        # answers to that question, and a wrong verb on a destructive
        # button is the worst place in the app to have one.
        self.ask_confirm("Delete %s from TULIP WORLD? It goes for "
                         "everybody, and this cannot be undone."
                         % _fit(it["name"], 34), self._really_delete,
                         yes="delete", no="cancel")

    def _really_delete(self):
        if self.detail_id is None:
            return

        def landed(r):
            if r.ok:
                # ONE JOB, and it has to be one: `todo` is a single slot,
                # so the `_ask("close_detail"); _ask("refresh")` this
                # came from threw the close away and kept the refresh.
                # And closing does NOT refresh by itself, so the board
                # would otherwise still be showing the row that has just
                # gone.
                self._ask("deleted")
            else:
                self.dnote("could not: %s" % worldnet.why(r))
        self.dnote("deleting ...")
        worldnet.remove(self.detail_id, done=landed)

    # ----------------------------------------------------------- signin
    #
    # THERE IS NO SIGN-IN DIALOG HERE ANY MORE. Accounts live on the
    # settings app's World tab — the machine's credential beside the
    # wifi password, which is where the token already was — and this app
    # offers the trip instead of a form: `ui.world_login()` starts (or
    # focuses) settings on that tab. The offer is a confirm, because the
    # taps that land here meant "upload" or "say", not "sign in", and a
    # machine that changes apps under a finger without asking is a
    # machine that lost somebody's half-typed message.

    def _who(self):
        me = worldnet.whoami()
        # THE NAME ALONE WHERE THERE IS NO ROOM FOR THE SENTENCE. On a
        # narrow screen this label lives in the gap between `refresh`
        # and the sign-out button, which is about eight characters — and
        # "signed in as" spends all of them saying what the button next
        # to it already says.
        if me:
            self.who_l.set_text(_fit(me, 8) if NARROW
                                else "signed in as %s" % _fit(me, 16))
        else:
            self.who_l.set_text("" if NARROW else "not signed in")
        # The one button is the way in AND the way out; the label is the
        # only thing saying which it will do.
        self.sign_b.label = "sign out" if me else "sign in"

    def offer_login(self, doing):
        """'Sign in to <do the thing>?' — sure goes to settings, nah
        stays put."""
        self.ask_confirm("sign in to tulip world to %s?" % doing,
                         ui.world_login, yes="sure", no="nah")

    def do_logout(self):
        worldnet.logout()
        self._who()
        self.note("signed out")

    # ----------------------------------------------------------- picker
    def open_picker(self, title, cb, dirs_ok=True, only=None):
        """Choose a file OR a folder to send.

        This was a dialog of its own — atlas's Save dialog widened, by
        its own docstring — and it is `ui.pick` now. The one thing that
        was genuinely different survives as an argument: this is the
        caller that can answer with EITHER, so `dirs=dirs_ok`.

        A tap on a file used to send it there and then, with no confirm.
        It selects now and the button commits, which is the machine's
        answer everywhere — and here it is a real improvement, because
        what you are about to hand to a file board other people read is
        worth seeing named on the button first.
        """
        # TWO LEGENDS, because the button does two things. Standing in a
        # folder with nothing picked it sends the FOLDER; with a file
        # picked it sends the FILE, and one word for both is how somebody
        # uploads their whole drawer meaning to send one song. Tapping
        # the picked file again unpicks it, which is what makes "back to
        # the folder" reachable at all.
        #
        # `root_ok=False`: at home, "send this folder" would be every app
        # and song on the machine. atlas keeps the default — it is
        # choosing somewhere to SAVE, and home is a fine place to save.
        ui.pick(cb, title=title,
                ok=("send this folder", "send this file"),
                dirs=dirs_ok, root_ok=False,
                exts=None if only is None else (only,),
                # START HERE, BUT THE FLOOR IS THE DRAWER — two
                # different questions, which the previous version of
                # this line answered with one `os.getcwd()`.
                #
                # The cwd is not a fixed place: `fs.setup()` only puts
                # you at the drawer to begin with, and `cd("brick_em")`
                # at the prompt moves it. Pinning the floor to it made
                # the floor wherever you happened to be standing — so
                # opening this from inside an app folder offered no `..`
                # at all (cwd == floor) AND `root_ok` read that folder
                # as "the whole drawer" and killed `send this folder`
                # with it. Reported exactly that way: inside brick_em,
                # no way up and nothing uploadable.
                #
                # Leaving `floor` alone takes ui.pick's default,
                # `fs.root()`, which is the thing `root_ok` is actually
                # protecting — sending the drawer means sending every
                # app and song on the machine. An app folder is not
                # that; it is the likeliest thing anybody opens this for.
                start=self._home())

    # ----------------------------------------------------------- upload
    def _build_upload(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = _panel(624, 330)
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        g.add(surfer.label("about this upload", x0 + 16, y0 + 12, C_INK,
                           ui.FONT_MID))
        self.u_what = surfer.label("", x0 + 16, y0 + 44, C_OK, ui.FONT_SMALL)
        g.add(self.u_what)
        g.add(surfer.label("what is it?", x0 + 16, y0 + 78, C_DIM,
                           ui.FONT_SMALL))
        self.u_desc = self._field(g, x0 + 12, y0 + 96, dw - 24,
                                  submit="send",
                                  live=lambda: self.upload_open)
        # NO `picture...` BUTTON. It used to be here, taking any PNG at
        # all — and the app never drew the result anywhere, so what it
        # actually did was ask somebody for a file and put it in a
        # drawer. A folder's picture is its own `icon.png` now, sent by
        # `worldnet.upload` without anybody being asked; this line says
        # so, because a folder that arrives without one should look like
        # a thing you can fix rather than a thing that went wrong.
        self.u_img = surfer.label("", x0 + 16, y0 + 146, C_DIM,
                                  ui.FONT_SMALL)
        # MIRRORED, like every other line this app draws. A surfer label
        # is write-only from Python, and this one now carries real news
        # — "it will be run once for a picture" — so a test that could
        # only check that SOMETHING was written would not be checking
        # the sentence anybody reads.
        self.u_img_text = ""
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
            return self.offer_login("upload")
        self.open_picker("what would you like to send?", self._chose_upload)

    def _chose_upload(self, path):
        # SHOW IT FIRST, MEASURE IT AFTER. Weighing a folder is a stat
        # per file over the whole tree, and doing it here put that walk
        # in the very frame that opens the dialog -- so on anything
        # slower than a laptop the panel appeared and then sat there
        # ignoring taps until the walk finished. Reported as ten seconds
        # before the description field would take focus, which is what a
        # frozen frame loop looks like from the outside: nothing is
        # broken, nothing is running either.
        #
        # `frame()` does it on the next pass and fills the line in. The
        # size is only needed when Send is pressed, and a human typing a
        # description is several hundred frames of head start.
        self.upload_path = path
        self.u_size, self.u_files = 0, 0
        self.u_weigh = path
        # READ, NOT RUN, and that is why it is safe to do here. This
        # reads one main.py and looks for the marker — the launcher's
        # own test. RUNNING it is `do_send`'s job, on a frame somebody
        # asked for, because starting an app takes over the screen and
        # nobody pressed anything yet.
        self.u_app = appshot.looks_like_app(path)
        self.u_tx = appshot.looks_like_tx(path)
        self.u_shot = None
        self.u_what.set_text("%s   (sizing ...)" % _fit(path, 44))
        # Say which of the two it will be BEFORE it is sent. Whether a
        # folder has an icon is knowable here and invisible afterwards,
        # and "no icon.png in it" is something you can go and fix.
        self.u_img_text = self._icon_line(path)
        self.u_img.set_text(self.u_img_text)
        self.unote("")
        self.upload.hidden = False
        self.upload_open = True
        # ...AND IT TAKES THE KEYBOARD ON ITS OWN. A dialog you have to
        # tap before you can type is a dialog that looks broken for the
        # first second -- sign-in has said so in a comment since it was
        # written, and this panel simply never did it.
        self._focus(self.u_desc)

    # WHAT IT WILL COST, counted BEFORE anything is sent. A folder is
    # tarred into memory whole (net.py has no streaming body), so the
    # ceiling is the client's heap long before it is the server's disk —
    # and finding out by watching a 6 MB upload fail is the worst way to
    # learn it. The number is deliberately modest; raise it when the
    # sending path stops holding the whole thing at once.
    MAX_SEND = 1024 * 1024

    def _weigh(self, path):
        """(bytes, files) for a file or a whole folder tree."""
        if not worldnet._isdir(path):
            try:
                return os.stat(path)[6], 1
            except OSError:
                return 0, 0
        total = n = 0
        for _rel, full in worldnet._walk(path):
            try:
                total += os.stat(full)[6]
                n += 1
            except OSError:
                pass
        return total, n

    def _icon_line(self, path):
        """The one line under the description saying what will be sent.

        **THE APP ANSWER WINS OVER THE ICON ONE**, because it is the
        bigger news and there is one line. A folder with a main.py that
        declares a UIScreen is going up TAGGED and is going to be RUN
        first, and being told that before you press send is the whole
        point of saying anything here — the run takes over the screen
        for a moment, and a machine that does that unannounced looks
        like it has gone wrong.
        """
        if not worldnet._isdir(path):
            if self.u_tx:
                return ("an exclusive app -- it will be run for a moment "
                        "for a picture" + ("" if worldnet._icon_bytes(path)
                                           else ". No icon in it"))
            return "a file -- TULIP WORLD shows these with a page icon"
        if self.u_app:
            return ("a Tulip app -- it will be run once for a picture, "
                    "then tagged `app` on TULIP WORLD")
        if worldnet._icon_bytes(path) is not None:
            return "icon.png found -- it will show on TULIP WORLD"
        return "no icon.png in it -- add one and it gets a picture"

    def do_send(self):
        if not self.upload_path:
            return
        # REFUSED HERE, not by the server. The bytes have to be read and
        # tarred into memory before a single one goes out, so a folder
        # over the ceiling fails on THIS machine — and it fails after the
        # wait, which reads as a broken upload rather than a full one.
        if self.u_size > self.MAX_SEND:
            return self.unote("that is %s and the limit is %s - send a "
                              "smaller folder"
                              % (_size(self.u_size), _size(self.MAX_SEND)))
        # ASK BEFORE YOU REPLACE. Uploading the same folder twice used to
        # make a second one; it replaces now (worldstore.add_item), which
        # is right and is exactly the sort of thing that must not happen
        # silently — the board is the only copy some of this has.
        #
        # The server is asked rather than `self.items` searched: the
        # listing is one page of a filtered view, so a name that is not
        # on screen is not the same as a name you do not have, and
        # guessing wrong here replaces somebody's work without asking.
        name = self.upload_path.rstrip("/").split("/")[-1]
        # ...and refused before the round trip, the confirm and the
        # screenshot run — worldnet.upload would refuse it anyway
        # (bad_name, mirroring the server), but by then the machine has
        # asked the board, put up a dialog and taken the screen away to
        # photograph an app whose upload was doomed at the name.
        bad = worldnet.bad_name(name)
        if bad:
            return self.unote("%s - rename the folder first" % bad)
        self.unote("checking ...")

        def known(r):
            it = (worldnet._json(r) or {}).get("item") if r.ok else None
            if it:
                self.unote("")
                # `cancel`, not the default `keep`: you are half way
                # through sending something, and "keep" names the copy
                # already up there rather than the act you are in the
                # middle of — which is the same fault the delete
                # dialog had, one button along.
                self.ask_confirm("This will replace your %s (%s) on "
                                 "TULIP WORLD."
                                 % (it["name"], _size(it["bytes"])),
                                 self._send_now, no="cancel")
            else:
                # A LOOKUP THAT FAILED IS NOT A NO. It means we do not
                # know, and the upload is the thing that was asked for —
                # so it goes ahead and the server's own replace stands.
                #
                # Through `todo` rather than straight: this is a net
                # callback and `_send_now` may present an app.
                self._ask("send_now")
        worldnet.mine(name, done=known)

    def _send_now(self):
        if not self.upload_path:
            return
        # RUN IT, THEN SEND IT. This is the only moment the app can be
        # photographed: it has to be on screen and composed, which means
        # taking the screen away from this one for a few frames —
        # legal here and nowhere else in the send path, because
        # `frame()` is the one place in this file that may present.
        #
        # A FAILURE IS NOT A FAILED UPLOAD. `shoot` catches everything
        # and answers with a sentence; the folder still goes, still
        # tagged, because a broken app is an app and a board that
        # quietly demoted it would hide the one thing worth telling
        # somebody about it.
        if self.u_app and self.u_shot is None:
            self.unote("running it for a picture ...")
            self.u_shot, note = appshot.shoot(self.upload_path)
            if self.u_shot is None:
                self.unote(note)
        elif self.u_tx and self.u_shot is None:
            self.u_shot, note = appshot.shoot_tx(self.upload_path)
            if self.u_shot is None:
                self.unote(note)
        self.unote("sending ...")

        def landed(r):
            if not r.ok:
                return self.unote(worldnet.why(r))
            self._ask("uploaded")
        try:
            worldnet.upload(self.upload_path, self.u_desc.text or "",
                            done=landed, is_app=self.u_app,
                            shot=self.u_shot)
        except OSError as e:
            self.unote("could not read it: %s" % e)

    # ------------------------------------------------------- who is this
    def _build_who(self):
        """The card behind a tapped name: who they are, and the sentence
        they wrote about themselves.

        **NEVER AN E-MAIL.** The server has exactly one route that
        returns one and it is gated on your own token; this reads
        `/person/{name}`, which names its columns rather than handing
        back a row, so it cannot start carrying one by accident.
        Somebody who wants their address known puts it in `about` —
        theirs to write and theirs to delete.
        """
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = _panel(600, 360)
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.k_name = surfer.label("", x0 + 16, y0 + 14, C_WHO, ui.FONT_BIG)
        g.add(self.k_name)
        # THE COUNT IS A BUTTON: "7 things up here" is a question
        # somebody is already asking by reading it, and the answer is a
        # search this app can run. A GROUP with the handler on it, this
        # file's rule everywhere — a handler on the label would be dead
        # on the gaps between words and identical in a screenshot.
        self.k_meta_g = surfer.group(x0 + 16, y0 + 48)
        self.k_meta_g.set_clip(dw - 32, 26)
        self.k_meta = surfer.label("", 0, 6, C_WHO, ui.FONT_SMALL)
        self.k_meta_text = ""
        self.k_meta_g.add(self.k_meta)
        self.k_meta_g.on_touch = lambda ph, _x, _y: (
            self._ask("from") if ph == surfer.TOUCH_DOWN else None)
        g.add(self.k_meta_g)
        # A `surfer.textarea` rather than a row of labels: a blurb is up
        # to 2048 characters, far more than any panel can show, so it
        # has to wrap AND scroll under a finger. The same widget settings
        # types it into — one wrap, one scroll, and no second opinion
        # about where a long word breaks.
        #
        # READ-ONLY BY OMISSION, which is enough here and is why the
        # widget has no flag for it: a textarea has no keyboard of its
        # own (surfer's rule for every text node), so a field nothing
        # feeds cannot be typed into. This app routes keys to its own
        # fields by name and this one is not among them.
        line_h = surfer.font(ui.FONT_SMALL).cell_h or 16
        rows = max(3, (dh - 200) // line_h)
        self.k_about = surfer.textarea(x0 + 16, y0 + 84, dw - 32, rows,
                                       C_INK, ui.FONT_SMALL)
        g.add(self.k_about)
        self.k_about_text = ""
        cl = surfer.button(x0 + dw - 116, y0 + dh - 56, 100, 38, "close")
        cl.callback = lambda _v: self._ask("close_who")
        g.add(cl)
        g.hidden = True
        self.who = g
        self.ui.add(g)

    def open_who(self, name):
        if not name:
            return
        self.who_name = name
        self.k_name.set_text(_fit(name, 28))
        self.k_meta_text = "looking ..."
        self.k_meta.set_text(self.k_meta_text)
        self.k_about.text = ""
        self.k_about_text = ""
        # ON TOP OF WHATEVER ASKED IT — a name is tappable from the
        # detail panel too, so this is re-added rather than merely
        # unhidden: nodes draw in the order they were ADDED and `hidden`
        # does not change that. The confirm learned this one the hard
        # way, coming up behind the dialog that asked for it.
        self.who.detach()
        self.ui.add(self.who)
        self.who.hidden = False
        self.who_open = True
        worldnet.person(name, done=lambda r, n=name: self._who_landed(r, n))

    def _who_landed(self, r, name):
        if self.who_name != name or not self.who_open:
            return                    # they tapped somebody else meanwhile
        d = (worldnet._json(r) or {}).get("person") if r.ok else None
        if not d:
            self.k_meta_text = ("no such person" if r.ok
                                else worldnet.why(r))
            self.k_meta.set_text(self.k_meta_text)
            return
        joined = _ago(d.get("since", 0))
        n = d.get("items", 0)
        self.k_meta_text = "%d thing%s up here%s" % (
            n, "" if n == 1 else "s",
            ("  -  here since " + joined) if joined else "")
        # ...and it is TAPPABLE, which a line of grey type does not say
        # on its own. It is drawn in the name's own colour for that
        # reason (a label's colour is baked at birth, so this one was
        # made C_WHO), and the arrow is the rest of the sentence.
        if n:
            self.k_meta_text += "   >"
        self.k_meta.set_text(self.k_meta_text)
        self.k_about_text = d.get("about") or ""
        self.k_about.text = (self.k_about_text
                             or "(they have not written anything here yet)")

    def close_who(self):
        self.who.hidden = True
        self.who_open = False

    def show_from(self):
        """Everything this person put up — as a SEARCH, in the box.

        `from:pokey` goes into the search field and the field is run,
        rather than the list being filtered behind the app's back. That
        is the whole reason it is a query term: what you get is a search
        you can READ, edit (`from:pokey drums`), clear, or re-run, and
        the board says why it is showing what it is showing. A hidden
        filter mode is the same list with no way back out of it and
        nothing on screen admitting it is on.
        """
        if not self.who_name:
            return
        self.close_who()
        self.close_detail()
        self.tabs.value = 0
        self.q.text = "from:%s" % self.who_name
        self._focus(self.q)
        self.refresh()

    # ---------------------------------------------------------- confirm
    def _build_confirm(self):
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None
        x0, y0, dw, dh = _panel(504, 176)
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        # TWO LINES, because one was a CEILING ON WHAT COULD BE ASKED.
        # The question was a single label cut at 60 characters, so a
        # confirm could not afford to name the thing it was about AND
        # say what would happen — and the one that most needed both was
        # the delete, which got "Take x off the board?" and left "the
        # board" doing the whole job of saying that this is a public
        # place and everybody loses it.
        self.c_lines = []
        for i in range(2):
            l = surfer.label("", x0 + 16, y0 + 20 + i * 22, C_INK,
                             ui.FONT_SMALL)
            g.add(l)
            self.c_lines.append(l)
        self.c_text = self.c_lines[0]      # the first line, for `set_text`
        self.c_yes = surfer.button(x0 + 16, y0 + dh - 54, 120, 38, "replace")
        self.c_yes.callback = lambda _v: self._ask("confirm_yes")
        g.add(self.c_yes)
        self.c_no = surfer.button(x0 + dw - 106, y0 + dh - 54, 90, 38, "keep")
        self.c_no.callback = lambda _v: self._ask("confirm_no")
        g.add(self.c_no)
        g.hidden = True
        self.confirm = g
        self.confirm_open = False
        self.c_labels = ("replace", "keep")
        self.c_lines_text = ["", ""]
        self.ui.add(g)

    def ask_confirm(self, text, cb, yes="replace", no="keep"):
        # MIRRORED, like every other status line here: a surfer label is
        # write-only, so the question somebody is actually being asked
        # cannot be read back off the tree. This one carries the name of
        # the thing about to be replaced, which is the whole point of
        # asking.
        self.c_text_text = text
        # Wrapped by hand into the fixed lines, `open_detail`'s way and
        # for its reason: the panel is a fixed height, so what does not
        # fit is cut rather than allowed to grow the dialog off the
        # screen. Whole words — a question broken mid-word reads as a
        # machine that has run out of something.
        words, lines, cur = text.split(), [], ""
        for wd in words:
            if len(cur) + len(wd) + 1 > 56:
                lines.append(cur)
                cur = wd
            else:
                cur = (cur + " " + wd) if cur else wd
        if cur:
            lines.append(cur)
        # ...and MIRRORED, so a test can ask whether the whole question
        # reached the screen. Cut at the last line rather than wrapped
        # on for ever, and `c_lines_text` is what was actually drawn
        # against `c_text_text`'s what-was-asked — the gap between the
        # two IS the truncation.
        self.c_lines_text = [lines[j] if j < len(lines) else ""
                             for j in range(len(self.c_lines))]
        for j, l in enumerate(self.c_lines):
            l.set_text(_fit(self.c_lines_text[j], 58))
        # The BUTTONS say what the two answers do, per question: the
        # overwrite pair reads replace/keep, the sign-in offer sure/nah.
        # Set every call, or a custom pair lingers into the next confirm.
        # Mirrored like every label here — a button's legend is write-only.
        self.c_yes.label = yes
        self.c_no.label = no
        self.c_labels = (yes, no)
        self.confirm_cb = cb
        # ON TOP OF WHATEVER ASKED IT. Nodes draw in the order they were
        # ADDED and `hidden` does not change that — so the confirm, built
        # before the upload dialog, came up BEHIND it: the question about
        # the upload was covered by the upload. Reported from a Tulip as
        # "the replace-this-upload confirmation pops up behind the edit-
        # this-description popup".
        #
        # Re-adding detaches and appends, which is how the console and
        # the task bar front themselves, and it beats fixing the build
        # order because the confirm is the INNERMOST question there is —
        # it is always asked about whatever is already on screen, so any
        # dialog added after it would break the order again.
        #
        # Safe from here: every caller reaches this from the frame or
        # from a net callback, never from inside surfer's touch dispatch,
        # so nothing is re-parenting the tree a dispatch is walking.
        self.confirm.detach()
        self.ui.add(self.confirm)
        self.confirm.hidden = False
        self.confirm_open = True

    # ------------------------------------------------------------- chat
    def _build_chat(self, page):
        page.add(surfer.rect(0, 0, W, PAGE_H, C_BG_CHAT))
        self.grid = surfer.textgrid(CHAT_COLS, CHAT_ROWS, C_INK, C_BG_CHAT,
                                    ui.FONT_MONO)
        self.grid.x_pos, self.grid.y_pos = 12, 10
        self.grid.on_touch = self._chat_drag
        page.add(self.grid)
        self.say_in = self._field(page, 8, PAGE_H - 56, W - 132,
                                  submit="say",
                                  live=lambda: self.tabs.value == TAB_CHAT
                                  and not self._modal())
        sb = surfer.button(W - 118, PAGE_H - 56, 100, 34, "say")
        sb.callback = lambda _v: self._ask("say")
        page.add(sb)

    def do_say(self):
        text = self.say_in.text or ""
        if not text.strip():
            return
        # SAYING SOMETHING SNAPS TO THE BOTTOM, which is the console's
        # rule (typing there jumps to live) and the only one that makes
        # sense: your own line is about to arrive and reading history
        # is not what you were doing. Scrolling back while OTHER people
        # talk holds its place — that is what the unread badge is for.
        self.chat_scroll = 0
        if not worldnet.signed_in():
            # The line stays in the box: coming back signed in should
            # find the message where it was left, not gone.
            return self.offer_login("chat")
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
        # The room's history arriving on the FIRST poll is not news --
        # only what lands after that counts toward the unread badge.
        first_fill = self.chat_last == 0
        fresh = 0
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
                fresh += 1
                # THE MESSAGE IS KEPT, NOT THE LINE IT DREW. This used
                # to wrap each message into display strings here and
                # append those, which is why the room could not say how
                # long ago anything was said: an age rendered once is an
                # age frozen for ever, so a chat left open would read
                # "just now" against every line in it. Rendering moved
                # to `_chat_render`, which runs on every draw — and a
                # draw happens on every poll, so the ages tick.
                self.chat_msgs.append(m)
            self.chat_msgs = self.chat_msgs[-200:]
        else:
            # Nothing new: the room's own high-water mark is safe to adopt
            # and keeps `since` honest if messages were pruned.
            self.chat_last = max(self.chat_last, d.get("last", 0))
        # THE BADGE IS THE BAR'S SECOND LINE -- the multi-app descriptor
        # slot, carrying "3 new messages" while you are off in the files
        # tab or another app. Cleared by frame() the moment the chat tab
        # is actually looked at, which is the only honest meaning of
        # "read".
        if fresh and not first_fill and self.tabs.value != TAB_CHAT:
            self.unread += fresh
            self.ui.retitle("%d new message%s"
                            % (self.unread, "" if self.unread == 1 else "s"))
        self._draw_chat()

    def _chat_render(self):
        """The room as display lines, ages and all, computed NOW.

        Every line is built on every draw rather than kept from when the
        message arrived, because the age is the part that changes when
        nothing else does. It is cheap — a few dozen messages of string
        work, on a poll that already went to the network — and it is the
        only way "3 minutes ago" can ever become "4 minutes ago".
        """
        out, ages, whos = [], [], []
        for m in self.chat_msgs:
            who = _fit(m["who"], 12)
            age = _ago(m.get("ts", 0)) if CHAT_AGE_W else ""
            body = m["text"]
            first = True
            # The body wraps to what is left after the name column and
            # the age column, with the continuation indented under the
            # name — a chat line that runs off the right edge is the one
            # thing a fixed grid must not do.
            room = max(8, CHAT_COLS - 15 - CHAT_AGE_W)
            while body:
                cut = body[:room]
                if len(body) > room and " " in cut:
                    cut = cut[:cut.rindex(" ")]
                line = (("%-13s %s" % (who, cut)) if first
                        else ("%13s %s" % ("", cut)))
                if first and age:
                    # RIGHT-ALIGNED, and only on the message's own first
                    # line: an age repeated down a wrapped paragraph
                    # reads as several messages that happen to share a
                    # time.
                    pad = CHAT_COLS - len(line) - len(age)
                    if pad >= 1:
                        line = line + " " * pad + age
                out.append(line)
                # HOW MANY COLUMNS THE AGE TOOK, per line, so the draw
                # can paint it its own colour. Reported rather than
                # re-derived: the age is right-aligned and only on a
                # first line, so anything downstream trying to find it
                # again would be guessing at where it starts.
                ages.append(len(age) if (first and age) else 0)
                # WHOSE LINE THIS IS, on every row of the message and
                # not only its first: the name column is blank on a
                # continuation, but a finger landing there is still
                # pointing at that person, and a tap that works on one
                # row of a wrapped message and not the next is the kind
                # of dead patch nobody reports as a bug — they just
                # decide it does not work.
                whos.append(m["who"])
                body = body[len(cut):].lstrip()
                first = False
        # ...AND ONLY THE LAST FEW SCREENS OF IT. See CHAT_SCREENS.
        keep = CHAT_ROWS * CHAT_SCREENS
        return out[-keep:], ages[-keep:], whos[-keep:]

    # The name column's width, and it is the ONE number the render and
    # the draw have to agree on: `"%-13s %s"` writes it and the paint
    # below colours it.
    CHAT_NAME_W = 13

    def _draw_chat(self):
        self.chat_lines, self.chat_ages, self.chat_whos = self._chat_render()
        # THE VIEW IS ROWS BACK FROM LIVE, the console's own model
        # (`grid.view()`), and clamped HERE rather than where it is set:
        # the list shrinks as old messages are dropped, so an offset
        # that was legal when the finger let go can be past the end a
        # minute later.
        back = max(0, min(self.chat_scroll,
                          max(0, len(self.chat_lines) - CHAT_ROWS)))
        self.chat_scroll = back
        end = len(self.chat_lines) - back
        shown = self.chat_lines[max(0, end - CHAT_ROWS):end]
        shown_ages = self.chat_ages[max(0, end - CHAT_ROWS):end]
        nw = self.CHAT_NAME_W
        for y in range(CHAT_ROWS):
            line = shown[y] if y < len(shown) else ""
            # MicroPython's `str` has NO `ljust` -- the same family of gap
            # as the missing `isalnum` that once spun the editor until the
            # OOM killer arrived. Pad by hand.
            line = (line[:CHAT_COLS] + " " * CHAT_COLS)[:CHAT_COLS]
            # THREE RUNS, because `set_cells` takes ONE colour for what
            # it writes: the name, the message, and the age. A row is
            # still three binding calls rather than one per cell — the
            # shape tulip's own console uses, and the reason vt.py could
            # not (it keeps a per-cell shadow; this keeps none).
            alen = shown_ages[y] if y < len(shown_ages) else 0
            mid = CHAT_COLS - alen
            self.grid.set_cells(0, y, line[:nw], C_WHO, C_BG_CHAT)
            self.grid.set_cells(nw, y, line[nw:mid], C_INK, C_BG_CHAT)
            if alen:
                self.grid.set_cells(mid, y, line[mid:], C_AGE, C_BG_CHAT)

    def _chat_drag(self, phase, x, y):
        """A finger on the transcript scrolls it, one line per cell.

        **NOT the grid's own scrollback ring**, which is what the REPL
        uses, and the reason is the ages: the ring holds rows that have
        already been WRITTEN, and a row that scrolled off cannot be
        rewritten — so every age in the history would be frozen at the
        moment it was drawn. Keeping the messages and re-rendering the
        window costs one list of strings and buys a transcript whose
        times stay true however long you leave it open.

        One line per cell of travel is the contract every other
        full-window scroll on this machine honours (the editor's drag
        says so in as many words), and the travel truncates toward ZERO
        rather than by `//`, or 50 px is 4 lines one way and 5 the
        other — an asymmetry a finger feels and cannot name.
        """
        if phase == surfer.TOUCH_DOWN:
            self._drag_y = y
            self._drag_x = x
            self._drag_from = self.chat_scroll
            return
        if self._drag_y is None:
            return
        dy = y - self._drag_y
        step = int(dy / _cell.cell_h) if dy >= 0 else -int(-dy / _cell.cell_h)
        self.chat_scroll = max(0, self._drag_from + step)
        self._draw_chat()
        if phase == surfer.TOUCH_UP:
            # A TAP IN THE NAME COLUMN ASKS WHO THAT IS, and a tap is a
            # release that went nowhere — the editor's own rule, and the
            # reason it is measured rather than assumed: this handler is
            # already a scroll, so "tap" has to mean "not that".
            moved = abs(y - self._drag_y) + abs(x - self._drag_x)
            self._drag_y = None
            # SCREEN COORDINATES, so the grid's own origin comes off
            # first. `on_touch` is handed the touch's x/y as the machine
            # sees them — `x_pos` is relative to the PARENT and nothing
            # in Python can walk up to add the rest — so a handler that
            # treated them as node-local would read the name column at
            # whatever x the page happens to start at.
            gx, gy = 12, PAGE_Y + 10
            if (moved <= TAP_SLOP
                    and x - gx < _cell.cell_w * self.CHAT_NAME_W):
                self._ask("who", self._who_at(y - gy))

    def _who_at(self, y):
        """Whose message is drawn at this height, or None.

        Reported off the same window `_draw_chat` painted, rather than
        recomputed: the view moves, the list is trimmed, and a second
        piece of arithmetic that agreed with the first only most of the
        time would open a stranger's card once in a while."""
        row = int(y) // max(1, _cell.cell_h)
        if not 0 <= row < CHAT_ROWS:
            return None
        back = self.chat_scroll
        end = len(self.chat_lines) - back
        i = max(0, end - CHAT_ROWS) + row
        if 0 <= i < len(self.chat_whos) and i < end:
            return self.chat_whos[i]
        return None

    # ------------------------------------------------------------ games
    def _build_games(self, page):
        page.add(surfer.rect(0, 0, W, PAGE_H, C_BG_GAMES))
        # No header line: the tab already says leaderboard, and the row
        # the sentence took is another half-cell of games.
        self.game_list = surfer.scrollview(10, 8, W - 20, PAGE_H - 8 - 32)
        page.add(self.game_list)
        self.g_note_text = ""
        self.g_note = surfer.label("", 10, PAGE_H - 26, C_DIM, ui.FONT_SMALL)
        page.add(self.g_note)

    def gnote(self, s):
        self.g_note_text = s
        self.g_note.set_text(_fit(s, 96))

    def refresh_games(self):
        """The list, in TWO requests: the kv shelf (which games, what
        scores, what order) and the board (which of them can be
        downloaded, and their icons). Either landing without the other
        still draws — the kv answer is the list, the board only makes
        it richer — so neither waits on the other."""
        if self.games_req is not None and not self.games_req.done():
            return
        self.gnote("looking ...")
        self.games_req = worldnet.kv_all(done=self._games_landed)
        if self.board_req is None or self.board_req.done():
            # THE WHOLE BOARD, not the default first page: this listing
            # decides which games exist at all now, and a game on page
            # two of a 60-row page would silently vanish from the tab.
            # 200 is the server's own clamp (worldstore.items).
            self.board_req = worldnet.files(q="", limit=200,
                                            done=self._board_landed)

    def _games_landed(self, rows, err):
        self.games_req = None
        if err:
            return self.gnote("could not reach TULIP WORLD (%s)" % err)
        games = []
        for row in rows:
            # ONLY THE SCORE ROWS, in the order they arrived: kv_all is
            # newest-write-first over every key, so the surviving rows
            # are already "last score received first" — the whole reason
            # the tab needs no sort of its own.
            if row.get("k") != SCORES_KEY:
                continue
            v = row.get("value")
            scores = v if isinstance(v, dict) else {}
            # The machine-wide schema is name -> best score; anything a
            # bug wrote (a string, a nested dict) costs that entry and
            # not the row.
            pairs = [(nm, sc) for nm, sc in scores.items()
                     if isinstance(sc, (int, float))]
            pairs.sort(key=lambda p: -p[1])
            games.append({"app": row.get("app", ""), "ts": row.get("ts", 0),
                          "scores": scores, "top": pairs[:GAME_TOP]})
        self.games_all = games
        self._games_ready()

    def _board_landed(self, r):
        """The board listing, kept as a name -> item map. It is how a
        game cell finds its icon, how the modal's download and run
        buttons find something to fetch — and, since the list is the kv
        rows INTERSECTED with it, the thing that decides which games
        show at all. So a failure here is the LIST failing, and says
        so, where it used to quietly cost only the extras."""
        self.board_req = None
        d = worldnet._json(r) or {}
        if not r.ok:
            return self.gnote("could not reach TULIP WORLD (%s)"
                              % worldnet.why(r))
        self.game_board = {}
        for it in (d.get("items") or []):
            # first of a name wins; the board replaces same-name uploads
            # per owner, so two of a name is two owners and either icon
            # is as right as this client can decide
            self.game_board.setdefault(it["name"], it)
        self._games_ready()
        self._fetch_game_icons()

    def _games_ready(self):
        """The list, recomputed: the score shelves cut to games that
        are ON THE BOARD or BUILT IN. A kv row outlives its board item
        by design — the server deletes nothing on the shelf — so a game
        taken off TULIP WORLD kept its slot here, scores for a thing
        nobody could download, run, or see the point of; reported
        exactly that way after deleting one. The built-ins
        (GAMES_BUILTIN) are the other legitimate scorekeepers: never on
        the board, on every Tulip.

        Runs after EITHER request lands and filters with whatever both
        have said so far — the two are in the air together — and the
        note only settles once neither is; until then the "looking ..."
        stands rather than a count about to change."""
        self.games = [g for g in self.games_all
                      if g["app"] in self.game_board
                      or g["app"] in GAMES_BUILTIN]
        self._fill_games()
        if ((self.games_req is not None and not self.games_req.done())
                or (self.board_req is not None and not self.board_req.done())):
            return
        # NO COUNT LINE — a list is its own count. The note only says
        # what the list cannot: looking, failing, and empty.
        self.gnote("" if self.games else "no games keeping scores yet")

    def _fetch_game_icons(self):
        """Board icons for games with no LOCAL picture, one batch —
        `_fetch_icons`'s rule, into the same `self.icons` cache (one id
        space, one leak discipline)."""
        want = []
        for g in self.games:
            it = self.game_board.get(g["app"])
            if (it is not None and it.get("icon")
                    and it["id"] not in self.icons
                    and not appicon.have(g["app"])):
                want.append(it["id"])
        if not want:
            return
        worldnet.icons(want, done=self._game_icons_landed)

    def _game_icons_landed(self, r):
        import binascii
        got = ((worldnet._json(r) or {}).get("icons") or {}) if r.ok else {}
        for k, b64 in got.items():
            try:
                self.icons[int(k)] = surfer.image(binascii.a2b_base64(b64))
            except Exception:
                pass          # a bad icon costs that cell its picture
        if got:
            self._fill_games()

    def _game_icon(self, app, x, y):
        """The game's picture, in order: the app's own icon on THIS
        machine (`appicon` — shipped atlas or a downloaded folder's
        icon.png, which also covers games the board has never heard
        of), then its board icon, then the machine's generic folder.
        Split from the fill for `_icon_image`'s reason: a sprite cannot
        be asked what it is showing."""
        sp = appicon.node(app, x, y)
        if sp is not None:
            return sp
        it = self.game_board.get(app)
        img = self.icons.get(it["id"]) if it is not None else None
        if img is None:
            img, _page = ui.file_icons()
        if img is None:
            return None
        sp = surfer.sprite(img, x, y)
        if img.w and img.w != GAME_ICON:
            sp.scale = float(GAME_ICON) / img.w
        return sp

    def _fill_games(self):
        for n in self.game_rows:
            n.destroy()             # freed, not parked: _fill_rows' rule
        del self.game_rows[:]
        cw = (W - 20 - 8 * (GAME_COLS - 1)) // GAME_COLS
        for i, g in enumerate(self.games):
            col, rw = i % GAME_COLS, i // GAME_COLS
            cell = surfer.group(col * (cw + 8), rw * GAME_ROW_H)
            cell.set_clip(cw, GAME_ROW_H - 6)
            cell.add(surfer.rect(0, 0, cw, GAME_ROW_H - 6,
                                 C_ROW if (rw + col) % 2 else C_ROW2))
            ic = self._game_icon(g["app"], 10, 6)
            if ic is not None:
                cell.add(ic)
            cell.add(surfer.label(_fit(g["app"], 22), 52, 4, C_INK,
                                  ui.FONT_MID))
            age = _ago(g["ts"])
            if age:
                cell.add(surfer.label("last score " + age, 52, 26, C_DIM,
                                      ui.FONT_SMALL))
            y = 44
            if not g["top"]:
                cell.add(surfer.label("no scores yet -- be the first",
                                      20, y + 2, C_DIM, ui.FONT_SMALL))
            for j, (nm, sc) in enumerate(g["top"]):
                # THE MONO FACE, the leaderboard app's own lesson: the
                # hand-spaced columns only land in columns under a face
                # whose cells agree.
                cell.add(surfer.label("%2d. %-12s %8d"
                                      % (j + 1, _fit(nm, 12), int(sc)),
                                      20, y, C_INK, ui.FONT_MONO))
                y += _cell.cell_h

            # ON THE GROUP — this file's rule everywhere.
            cell.on_touch = self._tap("game", i)
            self.game_list.add(cell)
            self.game_rows.append(cell)

    # ------------------------------------------------------- game modal
    def _build_game(self):
        """The tap-a-game panel: the per-game chat, and the two ways to
        have the game — download, and run. Built once and shown,
        midicontrol's rule; what changes per open is text, the icon and
        the transcript, all of which can be emptied."""
        g = surfer.group(0, 0)
        g.set_clip(W, H)
        g.on_touch = lambda ph, x, y: None      # modal: swallow the misses
        x0, y0, dw, dh = _panel(640, 440)
        g.add(surfer.rect(x0, y0, dw, dh, C_PANEL))
        g.add(surfer.rect(x0 + 2, y0 + 2, dw - 4, dh - 4, C_BG))
        self.gm_root = g
        self.gm_box = (x0, y0, dw, dh)
        self.gm_icon = None        # the title icon, swapped per open
        self.gm_name = surfer.label("", x0 + 60, y0 + 14, C_INK, ui.FONT_BIG)
        g.add(self.gm_name)
        self.gm_name_text = ""
        self.gm_meta = surfer.label("", x0 + 60, y0 + 48, C_DIM,
                                    ui.FONT_SMALL)
        self.gm_meta_text = ""
        g.add(self.gm_meta)
        # THE TRANSCRIPT: a scrollview of labels, newest first — the
        # fresh comment is the one you came to read, and a modal has no
        # room for the room's whole textgrid machinery. The status label
        # sits UNDER the (transparent) scrollview, so "loading" and "no
        # comments yet" show exactly while there are no rows to cover
        # them.
        self.gm_cnote = surfer.label("", x0 + 16, y0 + 78, C_DIM,
                                     ui.FONT_SMALL)
        self.gm_cnote_text = ""
        g.add(self.gm_cnote)
        self.gm_chat_w = dw - 32
        self.gm_list = surfer.scrollview(x0 + 16, y0 + 76, dw - 32,
                                         dh - 204)
        g.add(self.gm_list)
        self.gm_rows = []
        self.gm_lines = []         # "who: text", what was drawn, for tests
        fy = y0 + dh - 120
        self.gm_in = self._field(g, x0 + 12, fy, dw - 24 - 104,
                                 submit="game_post",
                                 live=lambda: self.game_open)
        post = surfer.button(x0 + dw - 104, fy, 92, FIELD_H, "post")
        post.callback = lambda _v: self._ask("game_post")
        g.add(post)
        self.gm_note = surfer.label("", x0 + 16, y0 + dh - 78, C_OK,
                                    ui.FONT_SMALL)
        self.gm_note_text = ""
        g.add(self.gm_note)
        dl = surfer.button(x0 + 16, y0 + dh - 56, 130, 38, "download")
        dl.callback = lambda _v: self._ask("game_download")
        g.add(dl)
        self.gm_buttons = [dl]
        run = surfer.button(x0 + 156, y0 + dh - 56, 100, 38, "run")
        run.callback = lambda _v: self._ask("game_run")
        g.add(run)
        self.gm_buttons.append(run)
        cl = surfer.button(x0 + dw - 116, y0 + dh - 56, 100, 38, "close")
        cl.callback = lambda _v: self._ask("close_game")
        g.add(cl)
        self.gm_buttons.append(cl)
        g.hidden = True
        self.game = g
        self.ui.add(g)

    def gmnote(self, s):
        self.gm_note_text = s
        self.gm_note.set_text(_fit(s, 60))

    def _gm_cnote_set(self, s):
        self.gm_cnote_text = s
        self.gm_cnote.set_text(_fit(s, 60))

    def open_game(self, i):
        if not 0 <= i < len(self.games):
            return
        g = self.games[i]
        app = g["app"]
        self.game_app = app
        self.game_item = self.game_board.get(app)
        self.gm_name_text = app
        self.gm_name.set_text(_fit(app, 24))
        age = _ago(g["ts"])
        self.gm_meta_text = ("last score " + age) if age else ""
        self.gm_meta.set_text(self.gm_meta_text)
        # the title icon: swapped, not accumulated
        if self.gm_icon is not None:
            self.gm_icon.destroy()      # the sprite only; the image is
            #                             the icon cache's and lives on
        self.gm_icon = self._game_icon(app, self.gm_box[0] + 16,
                                       self.gm_box[1] + 14)
        if self.gm_icon is not None:
            self.gm_root.add(self.gm_icon)
        # NO CLAIM ABOUT THE BOARD HERE: the listing may still be in the
        # air, and "not on the board" said a beat too early is the wrong
        # kind of wrong. The download and run buttons check when pressed
        # and say so then.
        self.gmnote("")
        self.game_comments = []
        self._fill_game_chat()
        self._gm_cnote_set("loading comments ...")
        # ON TOP OF WHATEVER ASKED IT — the who card's rule.
        self.game.detach()
        self.ui.add(self.game)
        self.game.hidden = False
        self.game_open = True
        self._focus(self.gm_in)
        worldnet.kv_get(app, COMMENT_KEY,
                        lambda v, e, a=app: self._game_comments_landed(
                            v, e, a))

    def close_game(self):
        self.game.hidden = True
        self.game_open = False

    def _game_comments_landed(self, value, err, app):
        if self.game_app != app or not self.game_open:
            return                # they tapped another game meanwhile
        if err:
            return self._gm_cnote_set("comments: %s" % err)
        self.game_comments = value if isinstance(value, list) else []
        self._fill_game_chat()

    def _fill_game_chat(self):
        for n in self.gm_rows:
            n.destroy()             # freed, not parked: _fill_rows' rule
        del self.gm_rows[:]
        del self.gm_lines[:]
        got = self.game_comments
        if not got:
            if self.game_open:
                self._gm_cnote_set("no comments yet -- say something")
            return
        self._gm_cnote_set("")
        for i, c in enumerate(reversed(got)):
            who = _fit(c.get("who", "?"), 12)
            text = str(c.get("text", ""))
            y = i * GM_CROW + 2
            # TWO LABELS, because a label has one colour (rally's rule)
            # and the name should read as the chat tab's name column
            # does. The text starts where the name MEASURED to, and is
            # cut to the pixels left at ~7 px a SMALL glyph — the same
            # guess open_detail's wrap makes.
            wl = surfer.label(who, 4, y, C_WHO, ui.FONT_SMALL)
            self.gm_list.add(wl)
            self.gm_rows.append(wl)
            left = max(8, (self.gm_chat_w - wl.w - 20) // 7)
            tl = surfer.label(_fit(text, left), 4 + wl.w + 10, y, C_INK,
                              ui.FONT_SMALL)
            self.gm_list.add(tl)
            self.gm_rows.append(tl)
            self.gm_lines.append("%s: %s" % (who, text))

    def do_game_post(self):
        app = self.game_app
        text = (self.gm_in.text or "").strip()
        if not app or not text:
            return
        if not worldnet.signed_in():
            # The line stays in the box — the chat tab's rule: coming
            # back signed in should find the comment where it was left.
            return self.offer_login("comment")
        me = worldnet.whoami()
        self._gm_cnote_set("posting ...")

        def wrote(err, a=app):
            if self.game_app != a or not self.game_open:
                return
            if err:
                return self._gm_cnote_set("could not post: %s" % err)
            self.gm_in.text = ""
            worldnet.kv_get(a, COMMENT_KEY,
                            lambda v, e, a=a: self._game_comments_landed(
                                v, e, a))

        def landed(value, err, a=app):
            # read-modify-write against the freshest list, not the one
            # on screen — somebody else may have posted since we looked.
            # Last writer wins the whole list; see the header.
            got = value if isinstance(value, list) else []
            got.append({"who": me, "text": text[:200],
                        "ts": int((time.time() + _EPOCH_OFF) * 1000)})
            worldnet.kv_set(a, COMMENT_KEY, got[-COMMENT_MAX:], wrote)
        worldnet.kv_get(app, COMMENT_KEY, landed)

    def _game_download(self, replace=False, run=False):
        # RESOLVED AT PRESS TIME, not at open: the board listing lands
        # on its own schedule, and a modal opened a beat before it
        # should not remember the gap.
        it = self.game_item = self.game_board.get(self.game_app)
        if it is None:
            # a built-in has nothing to fetch and that is not a fault
            if self.game_app in GAMES_BUILTIN:
                return self.gmnote("built into every Tulip - "
                                   "nothing to download")
            return self.gmnote("%s is not on TULIP WORLD's board"
                               % _fit(self.game_app, 24))
        name = worldnet.safe_name(it["name"])
        dest = self._dest()
        target = (dest.rstrip("/") + "/" + name) if dest else name
        if not replace and self._exists(target):
            if run:
                # already here — running it is what was asked for
                return self.do_run(name, report=self.gmnote)
            return self.ask_confirm(
                "%s is already there. Replace it?" % _fit(name, 40),
                lambda: self._game_download(True, False))
        self._start_dl(it, run, replace, dest, self.gmnote,
                       self.gm_buttons, "game_run_named")

    def do_game_run(self):
        """The modal's run button: start it if this Tulip has it, fetch
        it first if only the board does."""
        app = self.game_app
        if not app:
            return
        if self._runnable(app):
            return self.do_run(app, report=self.gmnote)
        if self.game_board.get(app) is not None:
            return self._game_download(run=True)
        self.gmnote("%s is not on this Tulip or the board"
                    % _fit(app, 24))

    def _runnable(self, name):
        """Would `ui.start(name)` find an app? A folder or a loose .py
        in the drawer, or a shipped/frozen module the launcher lists —
        the last is what `do_run`'s own check misses, and a games tab
        full of shipped games (rally, solitaire) is exactly where it
        matters."""
        if ui.is_tx(name):               # an exclusive app keeping scores
            return self._exists(ui.tx_path(name))
        if ui.app_folder(name) is not None or self._exists(name + ".py"):
            return True
        try:
            return name in ui.modules()
        except Exception:
            return False

    # ------------------------------------------------------------ hooks
    def _tap(self, *ask):
        """A touch handler for something INSIDE A SCROLLVIEW: asks for
        `ask` on a release that went nowhere, and never on the press.

        The rows used to act on TOUCH_DOWN, so every drag to scroll the
        list opened the row it started on -- with a mouse, every time.
        A press cannot know whether it is the start of a scroll. A
        release can: when the scrollview takes a drag over it hands the
        row an UP at wherever the finger has got to, which is more than
        TAP_SLOP from where it went down and so is not a tap."""
        down = [None]

        def handler(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                down[0] = (x, y)
            elif phase == surfer.TOUCH_UP:
                at, down[0] = down[0], None
                if at is not None and \
                        abs(x - at[0]) + abs(y - at[1]) <= TAP_SLOP:
                    self._ask(*ask)
        return handler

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
            # Tab, shift+Tab and Enter are the ring's (see ui.Fields);
            # Down moves on too here, which a one-line field refuses.
            if (not self.ring.key(k) and k[0] == surfer.KEY_DOWN
                    and self.ring.focused is not None):
                self.ring.step(1)

    def frame(self):
        self._keys()
        # The deferred weigh, one frame after the dialog went up so the
        # panel is already on screen and taking taps while it runs.
        if self.u_weigh is not None:
            path, self.u_weigh = self.u_weigh, None
            self.u_size, self.u_files = self._weigh(path)
            self.u_what.set_text("%s   (%s%s)"
                                 % (_fit(path, 44), _size(self.u_size),
                                    ", %d files" % self.u_files
                                    if self.u_files > 1 else ""))
        job, arg = self.todo if self.todo else (None, None)
        self.todo = None
        self._dl_tick()
        if self._dl is not None and job in DL_HOLDS:
            job = None
        if job == "refresh":
            self.refresh()
        elif job == "detail":
            self.open_detail(arg)
        elif job == "close_detail":
            self.close_detail()
        elif job == "who":
            self.open_who(arg)
        elif job == "close_who":
            self.close_who()
        elif job == "from":
            self.show_from()
        elif job == "deleted":
            # BOTH, from one job. The row is gone on the server, so the
            # panel showing it has to go and the list under it has to be
            # asked again.
            self.close_detail()
            self.refresh()
        elif job == "download":
            self.do_download()
        elif job == "download_run":
            self.do_download(run=True)
        elif job == "run":
            self.do_run(arg)
        elif job == "delete":
            self.do_delete()
        elif job == "focus":
            self._focus(arg)
        elif job == "signin":
            # The door, not a dialog: settings' World tab, deferred by
            # world_login itself so the same call is legal from a button.
            ui.world_login()
        elif job == "logout":
            self.do_logout()
        elif job == "upload":
            self.start_upload()
        elif job == "close_upload":
            self.upload.hidden = True
            self.upload_open = False
            self.u_app, self.u_tx, self.u_shot = False, False, None
        elif job == "send":
            self.do_send()
        elif job == "send_now":
            # Its own job because the "is one of mine called this?"
            # lookup answers from a NET CALLBACK, and `_send_now` runs
            # the app to photograph it — which presents a screen over
            # the one this app is drawing into. Same rule as
            # `_dl_save`'s deferred run, and the same reason.
            self._send_now()
        elif job == "uploaded":
            self.upload.hidden = True
            self.upload_open = False
            self.upload_path = None
            # ...AND THE PICTURE GOES WITH IT. `u_shot` is a whole PNG
            # and holding one until the next upload is a screenful of
            # heap kept for nothing; it also has to be cleared or the
            # NEXT folder would be sent with this one's picture.
            self.u_app, self.u_tx, self.u_shot = False, False, None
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
        elif job == "game":
            self.open_game(arg)
        elif job == "close_game":
            self.close_game()
        elif job == "game_post":
            self.do_game_post()
        elif job == "game_download":
            self._game_download()
        elif job == "game_run":
            self.do_game_run()
        elif job == "game_run_named":
            # a download-then-run landing — `_dl_save` may have run from
            # a net callback, so the run is a frame job
            self.do_run(arg, report=self.gmnote)

        # The room, on its own cadence. ANCHORED to a counter rather than
        # to a clock, so a slow frame does not turn into a burst of polls.
        self.tick += 1
        if self.tick % POLL_FRAMES == 0:
            self.poll_chat()
        # Looking at the chat tab IS reading it: the badge comes down.
        # frame() only runs while this app is on screen, so the check is
        # exactly "the room is in front of the person".
        if self.unread and self.tabs.value == TAB_CHAT:
            self.unread = 0
            self.ui.retitle("")
        # ARRIVING ON THE GAMES TAB REFRESHES IT — the edge, not the
        # state, or this would be a request per frame. Fetch-on-entry is
        # the leaderboard app's own activate rule: a score somebody set
        # while you were off playing should be here when you look.
        on_games = self.tabs.value == TAB_GAMES
        if on_games and not self._on_games:
            self.refresh_games()
        self._on_games = on_games
        return True

    def activate(self):
        self._who()
        self.poll_chat()
        # Coming BACK with the games tab already in front: the frame's
        # edge trigger cannot fire (the tab never changed), and a score
        # somebody set while you were off playing is the whole point.
        if self.tabs.value == TAB_GAMES:
            self.refresh_games()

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

    # ------------------------------------------------------------ sd
    def _sd(self):
        """The card's directory, or None. sd.path() covers the real
        slot and the desktop's TULIP_SD stand-in alike."""
        try:
            import sd
            return sd.path()
        except ImportError:
            return None

    def _sd_on(self):
        """Does a download go to the card when there is one? What the
        toggle last said; untouched, yes on hardware (the flash is for
        settings) and no elsewhere."""
        return bool(self.ui.load_data({}).get("dl_sd", worldnet.HARDWARE))

    def _dest(self):
        """Where a download lands: the card when there is one and the
        toggle says so, else None for the working directory. Read from
        the saved answer rather than the checkbox, so the games tab's
        downloads land where the detail panel's do."""
        card = self._sd()
        return card if card and self._sd_on() else None

    def _sd_toggled(self, v):
        d = self.ui.load_data({})
        d["dl_sd"] = bool(v)
        self.ui.save_data(d)


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)

# bound, not anonymous, so a test (or the REPL) can reach the running
# instance — recycle's idiom
app = World()
app.present()
