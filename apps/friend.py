"""friend — a code-writing helper, as if it had shipped in 1990.

    friend            at the REPL, the way you would type `claude`
    friend("apps")    ...somewhere else; it cds there first
    import friend     the launcher's route, same app

The joke is real: this is the CLI coding assistant everybody now runs in
a terminal, except the terminal is a Tulip and the year is 1990. So it
looks like Workbench — blue screen, white gadgets, a title bar naming the
drawer you are in — and it works like the tool it is imitating: a
transcript that grows upward, a box along the bottom you type into, and a
status line under that saying what the keys do.

WHAT IT DOES TODAY IS ECHO. Nothing is wired to a model yet: whatever you
send comes back as "You said...". That is deliberate, and the whole UI is
built to be honest about it — the header says stub, and `/help` says it
again — because the thing worth getting right first is the SHAPE of the
screen, and a fake reply is a perfectly good way to fill a transcript
while you look at it. The model goes behind `reply()`, which is the one
function that has to change (and `net.py`'s non-blocking fetch is what it
will change into, since an app may not sit and wait for a socket).

ALL TEXTGRID, LIKE THE TRACKER, and for the tracker's reason: a chat is
a column of text and no amount of chrome improves on it. One grid node
and one backing rect, whatever the transcript grows to — the widget-free
shape that costs surfer's 4096-node pool almost nothing. The input box is
drawn, not a `textinput`: it is three rows of `+---+` and `|`, which is
what a string gadget looked like anyway, and it means the caret, the
horizontal scroll and the history are ours rather than the widget's.

THE LAYOUT IS COMPUTED FROM THE CELL, never written down, because the
house mono face is a user preference (settings can move it from mono16 to
mono24) — mono16 gives 102x24 and mono24 gives 73x16, and the chat area
is simply whatever is left between the header and the box.

IT IS A TOUCHSCREEN. A machine with no keyboard plugged in still has to
be able to read back: dragging the transcript scrolls it one line per
cell of travel (the contract every other full-window scroll here
honours), and tapping in the box puts the caret where you pointed. Both
are arithmetic on the cell size — surfer cannot hit-test a textgrid per
cell and does not need to.

KEYS

    Enter        send            ^Q     quit (the task bar's x, too)
    PgUp/PgDn    scroll          ^L     clear the transcript
    Up/Down      what you sent before
    Home/End     ...and the usual line editing in the box

    /help /clear /quit /pwd  — typed into the box, the way it will want
                               slash commands later
"""
import os

import surfer

import ui

W, H = ui.W, ui.APP_H

# ------------------------------------------------------------- palette
#
# Workbench 1.3's four colours, because that is the joke and because they
# happen to be a good terminal: blue paper, white ink, black for the
# outlines, orange for the one thing on screen you are meant to look at.
C_BG = surfer.rgb(0, 85, 170)
C_INK = surfer.rgb(255, 255, 255)
C_DIM = surfer.rgb(158, 194, 232)
C_ORANGE = surfer.rgb(255, 136, 0)
C_BLACK = surfer.rgb(0, 0, 0)
# ...plus the logo's own three, which are the only colours here that are
# not the Amiga's. They are the tulip's, so they do not get to change.
C_RED = surfer.rgb(228, 62, 42)
C_PURPLE = surfer.rgb(232, 168, 246)
C_YELLOW = surfer.rgb(247, 226, 20)

# ---------------------------------------------------------- the tulip
#
# The mark, at eighteen cells by five. Two grids: what to draw and what
# colour each cell is, one character per cell — the same paint-by-numbers
# shape rally's card icons use, and for the same reason. An ASCII logo is
# a picture, and a picture is easier to edit as a picture than as a list
# of runs. Keep the two blocks the same size; ART is what says how big it
# is.
#
# IT IS DRAWN WIDE ON PURPOSE. A mono cell is about half as wide as it is
# tall (mono16 is 10x22), so art laid out as though the cells were square
# comes out squeezed to a third of its width — the first cut of this was
# ten cells across and read as three small brackets rather than as a
# flower. Roughly two cells per "pixel" of width is what puts it back.
#
# ASCII ONLY. Every face here is a bitmap or an AA bake of the printable
# range, so a box-drawing character would come out as a hole.
ART = ("  /\\    /\\    /\\  ",
       " /##\\  /##\\  /##\\ ",
       "|####\\/####\\/####|",
       " \\##############/ ",
       "  \\____________/  ")
# k outline   p left petal   r the centre drop   y right petal
# The tips take their petal's colour rather than the outline's: two
# cells of dark up there read as a gap, not as an edge.
INK = ("kkppkkkkrrkkkkyykk",
       "kkppkkkkrrkkkkyykk",
       "kppppkkrrrrkkyyyyk",
       "kkpppprrrrrryyyykk",
       "kkkkkkkkkkkkkkkkkk")
PAINT = {"k": C_BLACK, "p": C_PURPLE, "r": C_RED, "y": C_YELLOW}
LOGO_H = len(ART)
LOGO_W = len(ART[0])

TITLE = "T U L I P   F R I E N D"
BLURB = "a code-writing helper, on the machine it writes for"
STUB = "stub: it echoes you back - no model is wired up yet"

PROMPT = "> "
YOU = "> "          # how your own lines are marked in the transcript
THEM = "* "         # ...and its

BANNER = ("Hello. I am Friend, and I am pretending very hard.",
          "Type something and I will say it back to you. /help for the "
          "rest, which is not much yet.")

HELP = ("/help    this",
        "/clear   empty the transcript  (^L does it too)",
        "/pwd     the drawer I am working in",
        "/quit    close me down  (^Q does it too)",
        "",
        "Nothing else is real yet. When it is, this is where the model "
        "answers - the screen will not have to change for it.")

# how many lines of transcript are kept. A chat is the one thing here
# that grows without bound, and a Tulip's heap is not large; 400 wrapped
# lines is ~16 screens at mono16 and a few tens of KB.
SCROLLBACK = 400

# -------------------------------------------------------------- layout
#
# Everything below derives from the cell, so the house mono face can
# change under it and the screen still adds up.
_cell = surfer.font(ui.FONT_MONO)
CW, CH = _cell.cell_w, _cell.cell_h
COLS = W // CW
GROWS = H // CH
GX = (W - COLS * CW) // 2
GY = (H - GROWS * CH) // 2

MARGIN = 1
LOGO_X = MARGIN
TEXT_X = LOGO_X + LOGO_W + 3         # the header's type, beside the mark

R_BAR = LOGO_H                        # the Workbench title bar
R_CHAT = R_BAR + 1
R_STATUS = GROWS - 1
R_BOXB = GROWS - 2                    # the input box: three rows,
R_INPUT = GROWS - 3                   # a border, the line, a border
R_BOXT = GROWS - 4
CHAT_H = R_BOXT - R_CHAT
CHAT_X = MARGIN + 1
CHAT_W = COLS - 2 * CHAT_X

BOX_X = MARGIN
BOX_W = COLS - 2 * MARGIN
# what is left inside the border and its one space of padding
INNER = BOX_W - 4
TEXT_W = INNER - len(PROMPT)          # room for the line you are typing

BLANK = " " * COLS

# ---------------------------------------------------------- the state
#
# One dict rather than globals, so `scr.state` can hand the whole thing
# to a test — surfer nodes cannot be walked from Python, so what an app
# drew is only knowable if it says so.
state = {
    "lines": [],        # the transcript, WRAPPED: (text, fg, mark_fg)
    "line": "",         # what is in the box
    "cursor": 0,
    "off": 0,           # the box scrolls sideways on a long line
    "scroll": 0,        # rows back from live; 0 is the bottom
    "hist": [],         # what you have sent, for Up/Down
    "hist_i": 0,
    "root": "",         # the drawer we were started in
    "dirty": True,
    "blink": 0,
    "drag": None,       # (y at touch-down, scroll at touch-down)
    "sent": 0,
    "quit": False,      # /quit, answered by the next frame
}

grid = None


# ----------------------------------------------------------- wrapping
def wrap(text, width):
    """Word-wrap. A word wider than the box is BROKEN rather than
    dropped — that word is usually a path or a URL, which is exactly the
    thing you wanted to read.

    A paragraph that already FITS comes back untouched, spaces and all.
    That is not only a fast path: splitting on " " collapses a run of
    them, and a `/help` whose columns had quietly closed up would be the
    first thing anyone saw."""
    out = []
    for para in text.split("\n"):
        if len(para) <= width:
            out.append(para)
            continue
        line = ""
        for word in para.split(" "):
            if not word:
                continue
            while True:
                sep = " " if line else ""
                if len(line) + len(sep) + len(word) <= width:
                    line += sep + word
                    break
                if line:
                    out.append(line)
                    line = ""
                    continue
                out.append(word[:width])
                word = word[width:]
        out.append(line)
    return out


def add(prefix, text, fg, mark=None):
    """One message into the transcript: a mark, and what was said.

    The PREFIX is separate from the text because it is what the wrap has
    to hang under — every line of a reply lines up with the first word
    rather than with the `*` that says whose reply it is — and because
    the mark is drawn in its own colour.

    Wrapped ON THE WAY IN rather than at draw time, because a chat is
    written once and drawn sixty times a second, and because the scroll
    position counts lines, which only exist once the text has been broken
    to a width. (The cost of that bargain: a font change mid-session does
    not re-wrap what is already there. It applies to the next thing you
    send, which is the right trade for a screen this cheap to fill.)"""
    lines = state["lines"]
    pad = " " * len(prefix)
    for i, s in enumerate(wrap(text, CHAT_W - len(prefix))):
        lines.append(((prefix if i == 0 else pad) + s, fg,
                      mark if i == 0 else None))
    if len(lines) > SCROLLBACK:
        del lines[:len(lines) - SCROLLBACK]
    state["scroll"] = 0          # anything new snaps you back to live
    state["dirty"] = True


def blank():
    state["lines"].append(("", C_DIM, None))


# ------------------------------------------------------------- talking
def say_you(text):
    add(YOU, text, C_ORANGE)
    blank()


def say_friend(text):
    add(THEM, text, C_INK, C_RED)
    blank()


def note(text):
    """The machine talking about itself, not the assistant talking."""
    add("  ", text, C_DIM)
    blank()


def reply(text):
    """WHERE THE MODEL GOES.

    Today it is one line of echo, which is the whole of the stub. When
    there is a model it answers here — and it will have to answer LATER
    than here, because an app may not sit and wait for a socket (the host
    owns the loop). net.py's non-blocking fetch is the shape: send from
    this function, print a "thinking" line, and let a callback add the
    answer whenever it arrives. Nothing else on this screen has to
    change for that."""
    say_friend("You said... " + text)


COMMANDS = ("/help", "/clear", "/pwd", "/quit")


def command(src):
    """A slash command, or False if it was not one.

    They exist now, before there is anything for them to do, because the
    thing being imitated has them and because /clear and /quit are worth
    having on their own. An unknown one says so rather than being sent
    as a message: a typo'd command silently becoming a prompt is how you
    end up asking a model about `/hlep`."""
    if not src.startswith("/"):
        return False
    cmd = src.split(" ")[0].lower()
    if cmd == "/help":
        for line in HELP:
            add("  ", line, C_DIM)
        blank()
    elif cmd == "/clear":
        clear()
    elif cmd == "/pwd":
        note(state["root"])
    elif cmd == "/quit":
        # NOT quit() from here. This runs inside the app's own frame, and
        # quit() destroys the group the frame is drawing into — the same
        # "do not tear down what is running" rule the editor's Quit
        # button follows. Returning False from frame() is the model's own
        # way of saying so, and the host does the teardown.
        state["quit"] = True
    else:
        note("%s? I only know %s" % (cmd, " ".join(COMMANDS)))
    return True


def submit(text):
    """Send what is in the box. The one entry point a test wants."""
    text = text.strip()
    if not text:
        return
    state["hist"].append(text)
    state["hist_i"] = len(state["hist"])
    state["sent"] += 1
    say_you(text)
    if not command(text):
        reply(text)


def clear():
    state["lines"] = []
    state["scroll"] = 0
    state["dirty"] = True


# ------------------------------------------------------------ drawing
def draw_header():
    for r in range(LOGO_H):
        art, ink = ART[r], INK[r]
        # A run at a time, per colour: set_cells is ~4x a call per cell,
        # and a logo is mostly runs of the same colour anyway.
        i = 0
        while i < LOGO_W:
            j = i
            while j < LOGO_W and ink[j] == ink[i]:
                j += 1
            grid.set_cells(LOGO_X + i, r, art[i:j], PAINT[ink[i]], C_BG)
            i = j
    grid.set_cells(TEXT_X, 1, TITLE[:COLS - TEXT_X], C_INK, C_BG)
    grid.set_cells(TEXT_X, 2, BLURB[:COLS - TEXT_X], C_DIM, C_BG)
    grid.set_cells(TEXT_X, 3, STUB[:COLS - TEXT_X], C_ORANGE, C_BG)


def shorten(path, width):
    """A path that does not fit loses its FRONT. What you need off a cwd
    is which drawer you are in, and that is the tail."""
    if len(path) <= width:
        return path
    return "..." + path[-(width - 3):]


def draw_bar():
    """The title bar, inverted: white gadget, blue lettering. An Amiga
    window is titled with the drawer it is showing, and so is this — the
    directory you started in is the only thing on screen that says what
    the assistant would be looking at."""
    left = " Friend 1.0  "
    right = "  [stub] "
    room = COLS - len(left) - len(right)
    # MicroPython's str has no ljust, so pad by hand — the same reason
    # the rest of this file formats with %
    where = shorten(state["root"], room)
    text = left + where + " " * (room - len(where)) + right
    grid.set_cells(0, R_BAR, text[:COLS], C_BG, C_INK)


def draw_chat():
    lines = state["lines"]
    # A transcript that FITS is drawn from the top, not floated down to
    # sit on the input box: an almost-empty chat pinned to the bottom
    # reads as a screen that has scrolled away from you. Once it is
    # longer than the window it is bottom-anchored like any terminal,
    # and `scroll` counts rows back from that live end.
    top = max(0, len(lines) - CHAT_H) - state["scroll"]
    for r in range(CHAT_H):
        y = R_CHAT + r
        grid.set_cells(0, y, BLANK, C_INK, C_BG)
        i = top + r
        if i < 0 or i >= len(lines):
            continue
        text, fg, mark = lines[i]
        if not text:
            continue
        grid.set_cells(CHAT_X, y, text[:CHAT_W], fg, C_BG)
        if mark is not None:
            # the bullet in the tulip's red, the words in ink: a label
            # cannot change colour halfway, but a grid cell can
            grid.set_cells(CHAT_X, y, text[:len(THEM)], mark, C_BG)


def draw_box():
    """The input gadget: a drawn box, not a widget.

    The line scrolls sideways rather than wrapping, because the caret has
    to stay on screen and a box that grows a row would move everything
    above it."""
    edge = "+" + "-" * (BOX_W - 2) + "+"
    grid.set_cells(BOX_X, R_BOXT, edge, C_DIM, C_BG)
    grid.set_cells(BOX_X, R_BOXB, edge, C_DIM, C_BG)
    grid.set_cells(0, R_INPUT, BLANK, C_INK, C_BG)
    grid.set_cells(BOX_X, R_INPUT, "|", C_DIM, C_BG)
    grid.set_cells(BOX_X + BOX_W - 1, R_INPUT, "|", C_DIM, C_BG)

    line, cursor = state["line"], state["cursor"]
    off = state["off"]
    if cursor < off:
        off = cursor
    if cursor - off > TEXT_W - 1:
        off = cursor - TEXT_W + 1
    state["off"] = off
    x = BOX_X + 2
    grid.set_cells(x, R_INPUT, PROMPT, C_ORANGE, C_BG)
    shown = line[off:off + TEXT_W]
    grid.set_cells(x + len(PROMPT), R_INPUT, shown, C_INK, C_BG)
    draw_caret()


def draw_caret():
    """An inverse block, blinking. Its own function because it is the one
    thing on this screen that changes when nothing has happened, and a
    whole redraw twice a second for a cursor would be silly."""
    x = BOX_X + 2 + len(PROMPT) + (state["cursor"] - state["off"])
    i = state["cursor"]
    under = state["line"][i] if i < len(state["line"]) else " "
    on = (state["blink"] // 20) % 2 == 0
    if on:
        grid.set_cell(x, R_INPUT, under, C_BG, C_ORANGE)
    else:
        grid.set_cell(x, R_INPUT, under, C_INK, C_BG)


LEGEND = ("Enter send   PgUp/PgDn scroll   ^L clear   ^Q quit   "
          "/help for more")


def draw_status():
    grid.set_cells(0, R_STATUS, BLANK, C_DIM, C_BG)
    grid.set_cells(MARGIN, R_STATUS, LEGEND[:COLS - MARGIN], C_DIM, C_BG)
    # ...and, on the right, whether you are looking at the live end of
    # the transcript. A scrolled-back chat that then says nothing when a
    # reply arrives is a bug report waiting to happen.
    tail = "[live]" if not state["scroll"] else "[-%d]" % state["scroll"]
    grid.set_cells(COLS - MARGIN - len(tail), R_STATUS, tail,
                   C_ORANGE if state["scroll"] else C_DIM, C_BG)


def draw_all():
    draw_header()
    draw_bar()
    draw_chat()
    draw_box()
    draw_status()


# --------------------------------------------------------------- input
def scroll_by(rows):
    top = max(0, len(state["lines"]) - CHAT_H)
    state["scroll"] = max(0, min(top, state["scroll"] + rows))
    state["dirty"] = True


def key(kind, text, shift):
    line, cursor = state["line"], state["cursor"]
    if kind == surfer.KEY_TEXT:
        # Control characters reach an app as text (surfer's SDL hal and
        # the USB driver both make ctrl+letter into one), and a ^L that
        # typed a glyph into the box would be a mystery. ^Q and ^Tab are
        # taken by the host before we see them.
        if text == "\f":                       # ^L
            clear()
            return
        if text < " ":
            return
        if text == "\t":
            text = "    "
        line = line[:cursor] + text + line[cursor:]
        cursor += len(text)
    elif kind == surfer.KEY_BACKSPACE and cursor > 0:
        line = line[:cursor - 1] + line[cursor:]
        cursor -= 1
    elif kind == surfer.KEY_DELETE:
        line = line[:cursor] + line[cursor + 1:]
    elif kind == surfer.KEY_LEFT and cursor > 0:
        cursor -= 1
    elif kind == surfer.KEY_RIGHT and cursor < len(line):
        cursor += 1
    elif kind == surfer.KEY_HOME:
        cursor = 0
    elif kind == surfer.KEY_END:
        cursor = len(line)
    elif kind == surfer.KEY_UP and state["hist"]:
        state["hist_i"] = max(0, state["hist_i"] - 1)
        line = state["hist"][state["hist_i"]]
        cursor = len(line)
    elif kind == surfer.KEY_DOWN and state["hist"]:
        state["hist_i"] = min(len(state["hist"]), state["hist_i"] + 1)
        i = state["hist_i"]
        line = state["hist"][i] if i < len(state["hist"]) else ""
        cursor = len(line)
    elif kind == surfer.KEY_PGUP:
        scroll_by(CHAT_H - 1)
        return
    elif kind == surfer.KEY_PGDN:
        scroll_by(-(CHAT_H - 1))
        return
    elif kind == surfer.KEY_ENTER:
        state["line"], state["cursor"], state["off"] = "", 0, 0
        submit(line)
        return
    state["line"], state["cursor"] = line, cursor
    state["dirty"] = True


def touch(phase, x, y):
    """A drag on the transcript scrolls it, a tap in the box moves the
    caret. Arithmetic on the cell, the tracker's rule — and the drag is
    ONE LINE PER CELL of travel, which is the contract every other
    full-window scroll on this machine honours."""
    col = (x - GX) // CW
    row = (y - GY) // CH
    if phase == surfer.TOUCH_DOWN:
        if R_CHAT <= row < R_CHAT + CHAT_H:
            state["drag"] = (y, state["scroll"])
        elif row == R_INPUT:
            i = col - (BOX_X + 2 + len(PROMPT)) + state["off"]
            state["cursor"] = max(0, min(len(state["line"]), i))
            state["dirty"] = True
        return
    if state["drag"] is None:
        return
    y0, s0 = state["drag"]
    # truncate toward ZERO rather than floor: `-50 // 12` is -5 where
    # `50 // 12` is 4, and a finger feels that asymmetry without being
    # able to name it
    d = y - y0
    cells = (abs(d) // CH) * (1 if d > 0 else -1)
    top = max(0, len(state["lines"]) - CHAT_H)
    state["scroll"] = max(0, min(top, s0 + cells))
    state["dirty"] = True
    if phase == surfer.TOUCH_UP:
        state["drag"] = None


# ----------------------------------------------------------------- app
def main(root=None):
    global grid
    scr = ui.UIScreen("friend")
    scr.add(surfer.rect(0, 0, W, H, C_BG))
    grid = surfer.textgrid(COLS, GROWS, C_INK, C_BG, ui.FONT_MONO)
    grid.x_pos, grid.y_pos = GX, GY
    scr.add(grid)
    grid.on_touch = touch

    state["root"] = root or os.getcwd()
    # The drawer goes on the second line of the task-bar slot, the way an
    # editor puts its filename there — which tree it is looking at is the
    # only thing about this app that is not on the tin.
    scr.subtitle = state["root"].split("/")[-1] or "/"

    clear()
    say_friend(BANNER[0])
    for line in BANNER[1:]:
        note(line)

    def frame(_s=None):
        for kind, text, shift in surfer.keys():
            key(kind, text, shift)
        if state["quit"]:
            state["quit"] = False        # so a restart does not inherit it
            return False                 # the host tears the app down
        if state["dirty"]:
            state["dirty"] = False
            draw_all()
        else:
            # the caret is the only thing that moves on its own
            state["blink"] += 1
            draw_caret()
        return True

    scr.frame_cb = frame
    # surfer nodes cannot be walked from Python, so say what was drawn.
    scr.grid = grid
    scr.state = state
    scr.submit = submit
    scr.layout = lambda: {"cols": COLS, "rows": GROWS, "bar": R_BAR,
                          "chat": (R_CHAT, CHAT_H), "input": R_INPUT,
                          "status": R_STATUS, "width": CHAT_W}

    draw_all()
    scr.present()
    if __name__ == "__main__":
        ui.run_standalone()
    return scr


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)

# Kept, so the REPL and a test have something to drive: the screen is
# where `scr.state` and `scr.submit` hang.
screen = main()
