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
bigblue12) — mono16 gives 102x24 and bigblue12 gives 128x45, and the chat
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
import json
import os
import sys

import surfer

import fs
import net
import synth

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
# ...plus the logo's own colours, which are the only ones here that are
# not the Amiga's. The petals are the tulip mark's; the centre wears
# friend's own blue now — the app icon's recolour, worn in both places
# so the bar and the header agree about what friend looks like. Red
# stays for the error banner.
C_RED = surfer.rgb(228, 62, 42)
C_PURPLE = surfer.rgb(232, 168, 246)
C_YELLOW = surfer.rgb(247, 226, 20)
C_BLUE = surfer.rgb(58, 108, 216)    # the icon's body blue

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
# FOUR ROWS, not five. The stem row (`\____________/`) is the widest and
# the emptiest, and at a 10x22 cell it read as a horizontal rule under
# the flower rather than as part of it — so the header is one row
# shorter and the type beside it has room to breathe.
# THE SHAPE IS WRITTEN IN ASCII AND DRAWN IN BLOCKS. CP437 carries the
# block glyphs and the mono faces bake them, but `make lint` refuses a
# non-Latin-1 LITERAL in a string — rightly, since a string can be drawn
# in any face and only the fixed-width ones have these. This app is the
# exception the lint's own comment anticipates (it is all textgrid, and
# surfer refuses a proportional face for one), so the characters arrive
# through `chr()` and the source still shows the picture.
#
#   #  full block      _  lower half      ^  upper half
# ...and the FACE, which is the app icon's, in characters: o is the
# CP437 white circle (0x09 there, U+25CB here, and 9675 is in the mono
# bake's CP437 range) for an eye, and \--/ is the smile — ASCII, since
# CP437 has circles and no mouth. A face cell is not a block: it shows
# its BACKGROUND with the glyph inked over it, which is why PAINT
# carries a background per colour code now.
BLOCK = {"#": chr(0x2588), "_": chr(0x2584), "^": chr(0x2580), " ": " ",
         "o": chr(0x25CB), "\\": "\\", "-": "_", "/": "/"}
# A CUP WITH THREE BUMPS, not three shapes side by side. The first cut
# kept the old outline's three separate petals and filled them in, and
# solid blocks turn that into three crosses with gaps between them —
# strokes can suggest a join that fill has to actually make. Only row 0
# is allowed to be three things; everything under it is one flower.
_ART = ("  ___  ____  ___  ",
        "#######o##o#######",
        " ######\\--/###### ",
        "   ^^^^^^^^^^^^   ")
ART = tuple("".join(BLOCK[c] for c in row) for row in _ART)
# p left petal   b the centre (friend blue)   y right petal, plus the
# face: w an eye (white on the blue), m the smile (ink on the blue).
# NO OUTLINE COLOUR: an outline is what you draw when the shape is made
# of strokes, and a solid block has an edge already. The three petals
# keep their columns all the way down so the head reads as three petals
# merged rather than as one lump.
INK = ("ppppppbbbbbbyyyyyy",
       "ppppppbwbbwbyyyyyy",
       "ppppppbmmmmbyyyyyy",
       "ppppppbbbbbbyyyyyy")
PAINT = {"p": (C_PURPLE, C_BG), "b": (C_BLUE, C_BG),
         "y": (C_YELLOW, C_BG), "w": (C_INK, C_BLUE),
         "m": (C_BLACK, C_BLUE)}
LOGO_H = len(ART)
LOGO_W = len(ART[0])

# Row 0 blank, the title on 1, one line of what it does on 2, row 3
# blank. Two lines of explanation under a wordmark is a leaflet; one is
# a caption, and the blank rows are what make the mark and the type read
# as one block rather than as a wall.
TITLE = "T U L I P   F R I E N D"
# ...and the caption wears the flower too. It is defined after
# TULIP, below, because `_e` needs surfer to have answered first.
BLURB = "i can help you write tulip apps!"

# ---------------------------------------------------------- emoji
#
# AN EMOJI OWNS TWO CELLS AND `set_cells` DOES NOT KNOW IT. That advance
# is `set_row`'s business, deliberately — a caller using set_cells keeps
# its own columns and a hidden extra step would desync it — and this app
# is such a caller everywhere. So `put()` below counts, exactly as
# `files` does; it is the same problem and this is the same answer,
# written twice rather than shared because a chat and a file listing
# have no other line of code in common.
#
# What is WIDE is read off surfer's set rather than guessed at from the
# codepoint: the question is which FACE answered, and only surfer knows.


def _e(name):
    """One emoji character, or "" where the build's set lacks it.

    Never a placeholder. A name that is not in the set drawing SOMETHING
    is the one failure nothing downstream can detect, so it draws
    nothing and the line has a gap where a picture would be."""
    return surfer.emoji(name) or ""


WIDE = {}
for _n in surfer.emoji():
    _c = surfer.emoji(_n)
    if _c:
        WIDE[_c] = True


def dwidth(s):
    """How many CELLS a string occupies, which is not its length."""
    n = 0
    for ch in s:
        n += 2 if ch in WIDE else 1
    return n


def put(x, y, s, fg, bg):
    """set_cells, counting the two cells an emoji owns. -> next column.

    The cell under a picture's right half is BLANKED, for set_row's
    reason: the paint loop skips a cell owned by the wide glyph to its
    left, so anything left there is invisible right up until the glyph
    becomes something narrow and a stale character appears from nowhere.
    """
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


TULIP = _e("tulip")
if TULIP:
    BLURB = TULIP + " " + BLURB

PROMPT = "> "
YOU = "> "          # how your own lines are marked in the transcript
# ...and ITS mark is the flower, which is the app's whole face. It falls
# back to `*` on a build with no emoji set, and everything that lays out
# around it measures with `dwidth` rather than `len`, so the hanging
# indent lines up either way.
THEM = (TULIP + " ") if TULIP else "* "

# IT ASKS BEFORE IT LISTENS, and that is the one bit of ceremony here.
# Everything you type is a change to an app, so which app has to be
# settled first — otherwise the very first sentence somebody types is a
# rewrite of whatever happened to be open.
BANNER = ("Hello! I can help you write Tulip apps. What shall we work on?",
          "`/new <name>` for a fresh one, `/open <name>` to carry on "
          "with one of yours, or `/copy parallax` to take a shipped app "
          "and make it yours. /apps lists them.")

HELP = ("make me an app that ...   what this is for",
        "change the ... to ...     once something is open",
        "",
        "/new <name>      a fresh app in a folder of its own",
        "/open <name>     carry on with one of yours",
        "/copy <app> [as] a modifiable copy of an app that ships",
        "/apps            what there is, yours and shipped",
        "/run             run what we just made  (it opens beside me)",
        "/fix             it crashed - hand me the traceback",
        "/revert          put back what was there before my last write",
        "/edit            open the app's code in the editor",
        "/clear           empty the transcript  (^L does it too)",
        "/pwd             the drawer I am working in",
        "/art <words>     find Kenney art, then name the path you want",
        "/ping            can I reach the server at all?",
        "/server [url]    which server I ask (or point me at another)",
        "/quit            close me down  (^Q does it too)",
        "",
        "I am not a chat. Ask for an app, or for a change to one; I "
        "will not ask you questions back.")

# how many lines of transcript are kept. A chat is the one thing here
# that grows without bound, and a Tulip's heap is not large; 400 wrapped
# lines is ~16 screens at mono16 and a few tens of KB.
SCROLLBACK = 400

# How many frames the check after a write runs the app for. See smoke().
#
# IT WAS FIVE, AND FIVE IS AN EIGHTH OF A SECOND. That catches the app
# that breaks on its first frame and nothing else — and the app that
# broke in practice was a fireworks display, which is exactly the shape
# five frames cannot reach: it comes up, sits there, and throws when the
# first rocket SPAWNS, several frames in. friend said "it starts" and
# then `/run` crashed, which is worse than not having checked, because
# it is a check that reported success.
#
# Half a second is enough for anything on a spawn timer that a person
# would call immediate, and it is spent ONCE, straight after a
# generation that took twenty to seventy seconds.
SMOKE_FRAMES = 30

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
# The input box is FOUR rows now: a border, two lines of typing, a
# border. A request is a sentence and a sentence does not fit in 100
# columns as often as you would think — and a line that scrolls
# sideways hides the beginning of what you are writing, which is
# exactly the part you re-read before pressing Enter.
BOX_ROWS = 2
R_BOXB = GROWS - 2
R_INPUT = GROWS - 2 - BOX_ROWS        # the FIRST of the typing rows
R_BOXT = R_INPUT - 1
CHAT_H = R_BOXT - R_CHAT
CHAT_X = MARGIN + 1
CHAT_W = COLS - 2 * CHAT_X

BOX_X = MARGIN
BOX_W = COLS - 2 * MARGIN
# what is left inside the border and its one space of padding
INNER = BOX_W - 4
TEXT_W = INNER - len(PROMPT)          # room for the line you are typing
# WHAT THE BOX HOLDS AT ONCE. The first row is indented past the prompt
# and the rest are not, so this is not BOX_ROWS * INNER — and every
# other number here is derived from it rather than recomputed, because
# the three places that used to do their own arithmetic disagreed.
ROOM = TEXT_W + INNER * (BOX_ROWS - 1)

BLANK = " " * COLS

# ---------------------------------------------------------- the state
#
# One dict rather than globals, so `app.state` can hand the whole thing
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
    # THE WORKBENCH. `app` is the folder being worked on, and until one
    # is chosen every line you type is read as the ANSWER to "what do
    # you want to work on" rather than as a request. That is the whole
    # of the mode: a machine that starts by asking what you are opening
    # is a machine you cannot accidentally ask to rewrite the wrong app.
    "app": None,        # the folder name, once chosen
    "busy": None,       # the in-flight net.Request, or None
    "gated": False,     # no net or no TULIP WORLD account: see _gate_ok
    "reqid": None,      # ...and its name, so Esc can call it off
    "asked": 0,         # a counter, so two requests a millisecond apart
                        # cannot share an id (synth.ticks_ms() advances
                        # as AMY renders, and stands still with no sound)
    "think": None,      # transcript line the dance is being drawn on
    "beat": 0,          # which frame of the dance
    "sinceq": 0,        # frames since the request went out, for the dots
    "run": False,       # "run it" asked for; the next frame does it
    "smoke": False,     # ...and the same, for the check after a write
    "fixme": None,      # (app, traceback) from `fix` at the prompt
    "seen_crash": 0,    # which ui.last_crash() we have already reported
    "fixing": False,    # a repair is in flight; only ever one in a row
    "broke": None,      # the traceback to report with the next request
    "scr": None,
    # the wait music: three voices, a step counter, and the flourish
    "music": {"on": False, "step": 0, "i": 0, "done": -1,
              "fade": 0.0, "fade_to": 1.0,
              "snd": None, "pad": None, "beep": None, "stab": None},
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
        # MEASURED IN CELLS, not characters. A tulip is one character and
        # two columns, so a line carrying one is a column wider than its
        # length says and would run past the chat into the margin.
        if dwidth(para) <= width:
            out.append(para)
            continue
        line = ""
        for word in para.split(" "):
            if not word:
                continue
            while True:
                sep = " " if line else ""
                if dwidth(line) + len(sep) + dwidth(word) <= width:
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
    # ...and the hang is the mark's WIDTH in cells, so a two-cell flower
    # is followed by text that lines up with the first word under it.
    pad = " " * dwidth(prefix)
    for i, s in enumerate(wrap(text, CHAT_W - dwidth(prefix))):
        lines.append(((prefix if i == 0 else pad) + s, fg,
                      mark if i == 0 else None))
    if len(lines) > SCROLLBACK:
        del lines[:len(lines) - SCROLLBACK]
    state["scroll"] = 0          # anything new snaps you back to live
    state["dirty"] = True


def blank():
    state["lines"].append(("", C_DIM, None))


def last_said():
    """Index of the line `add()` just wrote — what dance() rewrites."""
    return len(state["lines"]) - 2 if len(state["lines"]) >= 2 else None


def redance():
    """Put the next frame of the dance on the thinking line."""
    i = state["think"]
    if i is None or i >= len(state["lines"]):
        return
    text, fg, mark = state["lines"][i]
    head = text.split(THINKING)[0] + THINKING if THINKING in text else text
    state["lines"][i] = (head + " " + dance(state["beat"]), fg, mark)
    state["dirty"] = True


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


# ------------------------------------------------------------- the gate
#
# friend's whole job is a server round trip billed to an account, so
# being online and signed in to TULIP WORLD are PRECONDITIONS, not
# errors to discover a minute into a request. The message is orange,
# the whole transcript is the button while it stands (a machine with no
# keyboard has to be able to tap its way out), and coming back from
# settings greets you by name.
GATE_MSG = ("Hey! I want to help you but you have to be online and "
            "logged into Tulip World to work with me. Tap here to fix "
            "that and then come back!")


def _gate_ok():
    """Online (as far as the machine can know without a round trip —
    worldnet's own rule: only a device with its radio down can answer
    no) and signed in."""
    try:
        import wifi
        if wifi.supported() and not wifi.connected():
            return False
    except ImportError:
        pass
    import worldnet
    return worldnet.signed_in()


def gate_show():
    state["gated"] = True
    add(THEM, GATE_MSG, C_ORANGE, C_ORANGE)
    blank()


def ungate_greet():
    state["gated"] = False
    say_friend("Hey %s, nice to see you! %s"
               % (ui.world_user() or "there", _e("smiley") or ":)"))


# ------------------------------------------------------------- waiting
#
# A generation is twenty to seventy seconds and the screen can only say
# so much. So it plays while it thinks: quiet arpeggios, beeps panned
# across the stereo field, the occasional small stab, no drums, and
# enough reverb to smear the lot into one wash. When the answer lands, a
# quick rising figure and silence.
#
# **IT IS DRIVEN FROM frame(), NOT THE SEQUENCER**, and that is the
# right way round for this. AMY's sequencer is machine-wide and shared
# with whatever else is running; a music app belongs in it because its
# pattern must keep playing when you switch away. This is the opposite:
# the moment you leave Friend, the thing you were waiting for is not on
# your screen and its music has no business following you around. A
# backgrounded app's frame() never runs, so leaving stops it for free.
#
# The notes are chosen rather than random. An arpeggio that wanders is
# an arpeggio you notice, and this is meant to be noticed once and then
# forgotten about.
# ♪ and ♫, written as chr() rather than as literals ON PURPOSE: `make
# lint` refuses a character outside Latin-1 in a string, because a string
# can be drawn in any face and only the fixed-width ones carry CP437.
# That rule is right and this is its one real exception — the transcript
# is a TEXTGRID, and surfer refuses to build one from a proportional
# face, so the mono set is guaranteed here. The escape says so out loud
# instead of quietly widening the lint for everybody.
# EMOJI NOTES, not CP437's. These are a fallback FACE, so they draw in
# any face at whatever size it is and need no `chr()` to get past the
# lint — the set is part of what is drawable now. They fall back to
# CP437's own notes where the build has no emoji, which is the one place
# `chr()` is still right: a mono face is guaranteed here.
NOTE_A = _e("music_note") or chr(0x266A)
NOTE_B = _e("music_notes") or chr(0x266B)
THINKING = "thinking..."
DANCE_W = 12            # how far the notes travel before they wrap
DANCE_EVERY = 6         # frames a step: ~10 a second, a walk not a blur


def dance(beat):
    """One frame of two notes moving right, one bobbing against the
    other so it reads as dancing rather than as a progress bar."""
    i = beat % DANCE_W
    row = [" "] * (DANCE_W + 2)
    row[i] = NOTE_A if beat % 2 else NOTE_B
    j = (i + DANCE_W // 2) % DANCE_W
    row[j] = NOTE_B if beat % 2 else NOTE_A
    return "".join(row)


PATCH_PAD = 72          # Juno B21 Space Chimes
PATCH_BEEP = 118        # Juno B77 Ping Bell
PATCH_STAB = 52         # Juno A75 Pluck Bell

# Amaj9 over two octaves, which is four notes that cannot be played in a
# wrong order — every rotation of it is consonant, so the arpeggio can
# start anywhere and stop anywhere.
ARP = (57, 61, 64, 68, 71, 76, 68, 64)
# ...and the beeps sit ABOVE it, on the same chord, so a beep landing on
# top of an arpeggio note is a chord and not a clash.
BEEPS = (85, 88, 90, 92, 97)
STABS = ((76, 81), (71, 76), (81, 85))

ARP_EVERY = 34          # frames between arpeggio notes: ~1.8 a second
BEEP_EVERY = 97         # a prime, so beeps drift against the arpeggio
STAB_EVERY = 271        #    rather than landing on it every time
ARP_VEL = 0.16          # quiet. This is background, and it is competing
BEEP_VEL = 0.11         # with somebody thinking about what to type next
STAB_VEL = 0.13

# The flourish when it lands: up, fast, and over before you look up.
# LOUDER THAN THE MUSIC, and by a lot. The first version played it at
# roughly the same velocity and it was inaudible — measured 0.059 peak
# against the music's 0.19, because it was arriving into the reverb tail
# of the very wash it was supposed to end. So the pad and the beeps are
# released the instant it starts, and it rings out alone.
DONE = (76, 81, 85, 88, 93)
DONE_EVERY = 7          # ~120 ms apart: quick, but each note gets heard
DONE_VEL = 0.80

# FADES, in frames. Coming in, because the music starting the instant
# you press Enter reads as a fault rather than as an answer — you are
# still looking at the key you just hit. Going out, because a flourish
# whose last note is cut off mid-ring sounds like the machine was
# interrupted, which is the opposite of what it is there to say.
FADE_IN = 34            # ~0.6 s
FADE_OUT = 150          # ~2.5 s, and it starts AFTER the last note
FADE_EVERY = 3          # frames between level messages: 3 synths a step,
                        # so this is 60 messages a second at worst and 20
                        # in practice. A ramp nobody can hear the steps in
                        # does not need to be sample-accurate.


def music_start(resume=False):
    """Begin the wait music. Cheap to call twice.

    `resume` keeps the arpeggio's PLACE — switching back to a friend
    that is still thinking picks the tune up where it left off, rather
    than starting it over as though the wait had just begun. The fade
    still comes up from silence either way: it is the arrival that
    should be gentle, wherever the tune is."""
    m = state["music"]
    if m["on"] or m["snd"] is None:
        return
    m["on"] = True
    if not resume:
        m["step"] = 0
        m["i"] = 0
    m["done"] = -1
    m["fade"] = 0.0         # ...and up from silence, not straight in
    m["fade_to"] = 1.0
    m["snd"].unmute()
    _level(m, 0.0)
    # REVERB IS MACHINE-WIDE — there is one — so what was there before is
    # remembered and put back when the music stops. An app that changes
    # a global owns putting it back; this one borrows it for a minute.
    synth.send(reverb=[1.8, 0.9, 0.5, 3000])


def music_stop(flourish=False):
    m = state["music"]
    if not m["on"] or m["snd"] is None:
        return
    if flourish:
        # THE WASH STOPS FIRST. Releasing the pad and the beeps here
        # rather than at the end is what makes the flourish audible —
        # and it is the right shape musically too: the thinking stops,
        # then the answer arrives.
        for sy in (m["pad"], m["beep"]):
            if sy is not None and sy.configured:
                sy.all_off()
        m["fade"] = m["fade_to"] = 1.0     # the answer is not a fade-in
        _level(m, 1.0)
        m["done"] = 0        # the frame loop plays it, then calls back here
        return
    m["on"] = False
    m["done"] = -1
    # MUTE, NOT all_off(). `all_off` is note 0 velocity 0, which is a
    # note-OFF — it starts a RELEASE, and a chime patch's release plus a
    # reverb tank at 0.9 liveness rings on for ever at about 2% of full
    # scale. Measured: it decayed to 0.019 and then simply stayed there.
    # `mute()` does the all-off AND drops synth_level to 0, which is the
    # difference between asking the notes to stop and being quiet.
    m["snd"].mute()
    synth.send(reverb=[0.0, 0.85, 0.5, 3000])


def _level(m, v):
    """Set all three voices' level at once, cheaply."""
    for sy in (m["pad"], m["beep"], m["stab"]):
        if sy is not None and sy.configured:
            sy.set_level(v)


def _fade(m):
    """Move toward the target level. True while still moving."""
    now, want = m["fade"], m["fade_to"]
    if now == want:
        return False
    if m["step"] % FADE_EVERY:
        return True
    span = FADE_IN if want > now else FADE_OUT
    stepped = FADE_EVERY / float(span)
    if want > now:
        now = min(want, now + stepped)
    else:
        now = max(want, now - stepped)
    m["fade"] = now
    # SQUARED, because loudness is not linear: a straight ramp on the
    # level spends most of its time sounding like it has already arrived,
    # and the fade-out disappears in the first half second.
    _level(m, now * now)
    return True


def music_frame():
    """One frame of it. Called from frame() while a request is out."""
    m = state["music"]
    if not m["on"]:
        return
    fading = _fade(m)
    # THE TAIL IS PART OF THE FLOURISH. Muting on the last note cut it
    # off mid-ring, which sounds like the machine was interrupted —
    # the opposite of what the sound is there to say. So the fade-out
    # runs to zero first and the mute happens when it gets there.
    if m["done"] == -2:
        m["step"] += 1
        if not fading:
            music_stop()
        return
    # THE FLOURISH, and it is what actually ends the music: four notes
    # up, then silence. Played from here rather than from landed()
    # because landed() runs inside net's callback and this needs frames.
    if m["done"] >= 0:
        if m["done"] % DONE_EVERY == 0:
            i = m["done"] // DONE_EVERY
            if i < len(DONE):
                # rising in pitch AND in loudness, which is what makes
                # four notes read as "here you go" rather than as a
                # sequence that happens to go up
                m["stab"].send(note=DONE[i], vel=min(1.0, DONE_VEL + 0.05 * i),
                               pan=0.5)
            else:
                m["done"] = -2          # ring out, then stop
                m["fade_to"] = 0.0
                return
        m["done"] += 1
        return
    step = m["step"]
    m["step"] = step + 1
    if step % ARP_EVERY == 0:
        n = ARP[m["i"] % len(ARP)]
        m["i"] += 1
        # a slow drift across the middle of the field, never hard over:
        # the arpeggio is the floor and the beeps are what move
        m["pad"].send(note=n, vel=ARP_VEL,
                      pan=0.5 + 0.18 * _sine(m["i"] * 0.35))
    if step % BEEP_EVERY == 0:
        k = (step // BEEP_EVERY)
        # HARD across, alternating, which is the whole character of the
        # thing being imitated: a beep that is only ever centred is a
        # notification, and one that crosses the room is weather.
        m["beep"].send(note=BEEPS[k % len(BEEPS)], vel=BEEP_VEL,
                       pan=0.02 if k % 2 else 0.98)
    if step % STAB_EVERY == 0:
        pair = STABS[(step // STAB_EVERY) % len(STABS)]
        for j, n in enumerate(pair):
            m["stab"].send(note=n, vel=STAB_VEL, pan=0.35 + 0.3 * j)


def _sine(x):
    """A cheap sine for panning: within a couple of percent over the
    range that matters, and no import of math for one call."""
    x = x % 6.2832
    if x > 3.1416:
        return -_sine(x - 3.1416)
    return 4 * x * (3.1416 - x) / (9.8696 - x * (3.1416 - x))


# ------------------------------------------------------- the workbench
#
# An app is a FOLDER — `ball/main.py`, plus `ball/ship.png` and any other
# pictures it uses, which the app draws with `art.node("ship.png")`. That
# is the shape an app somebody else wrote has always been going to be:
# several modules, its data and its art in one place, which is also
# exactly what World sends and what an `icon.png` sits in.
#
# Running one puts its folder on sys.path and imports `main`, dropping
# the module first so a second run picks up the new code — `ui.start()`
# does exactly this for the same reason. Two generated apps both define
# a module called `main`, which is fine because only one is live at a
# time, and the folder name is what the screen and the task bar are
# called.
SERVER = "https://tulip-friend-production.up.railway.app"
# The files this client will WRITE from an answer. Reading is wider:
# read_app() sends every .py in the folder, because a module somebody
# dropped beside main.py is one the model has to SEE to call — but only
# main.py ever comes back, so a hostile or confused answer cannot touch
# a companion. Pictures are PNGs beside them and are not in this list:
# they arrive base64'd in `binaries` and are written as bytes, never
# read back as source. `assets.py` was here when baked art was a module
# of byte literals; nothing writes one now.
FILES = ("main.py",)


def folders():
    """Every app folder in the drawer: one with a main.py in it."""
    out = []
    try:
        for name in sorted(os.listdir(state["root"])):
            try:
                os.stat("%s/%s/main.py" % (state["root"], name))
            except OSError:
                continue
            out.append(name)
    except OSError:
        pass
    return out


def _is_copy(text):
    """Is this companion a spare copy of an app rather than a library?

    `main_backup.py` and `main_before.py` beside a main.py are what
    somebody's own undo looks like, and read_app used to send them —
    which is worse than wasteful, because `frame_request` names every
    companion as a MODULE TO IMPORT AND CALL: three copies of one drum
    machine went up, described as an API to build on, and
    `folder_modules()` would have let `import main_backup` past the
    validator. A second app in the folder is a copy; the test is the
    launcher's own, through the same `_code_only` so there is one
    predicate rather than a second one to keep in step.
    """
    try:
        src = ui._code_only(text)
    except Exception:             # noqa: BLE001
        return False
    return "ui.UIScreen(" in src or "(ui.App)" in src


def read_app(name):
    """What is in the folder now, to send as the thing to CHANGE.

    EVERY .py in the folder goes up, not just main.py. A module dropped
    beside it — gamma9001's exported beats.py is the case that found
    this — is the pizza-sprite lesson in code: "music is in beats.py"
    with the file never sent had the model writing its own drum machine
    from scratch, because it cannot call an API it has never seen.
    `assets.py` stays home — the byte-literal art module of the old era
    is kilobytes of b'\\x89PNG' with nothing in it to read, and main.py's
    own `import assets` is what keeps that import allowed server-side.

    **EVERY FILE GOES WHOLE.** Companions used to be cut at 24000, which
    is a HALF-SEEN library — this function's own bug with a subtler
    symptom, since a model that reads an API with no end calls a second
    half it never saw or reinvents it. And the number was never about
    source: it is the server's `reference.MAX_READ_CHARS`, the cap on
    the model reading DOCS through a tool, copied onto a file that is
    sent once. What bounds a request now is a refusal that names its
    number — `MAX_FILE_CHARS` per file, `MAX_FOLDER_CHARS` over the
    folder — because a person can act on "too big to send" and cannot
    act on an app that came back short.

    **READ "rb" AND MEND**, so a byte that is not UTF-8 costs that
    character and not the file — which is what it used to cost, and the
    whole of it: unreadable meant NOT SENT, and a change request with no
    source in it is one `frame_request` correctly reads as "the user is
    making a NEW app". Reprint after reprint from scratch of the file
    somebody was asking for one line of, each long enough that the proxy
    answered `upstream error` rather than the model. The mend is
    `ui.utf8_text`, shared with the launcher and the editor, and the
    answer coming back whole is what REPAIRS the file on disk.
    """
    out = {}
    try:
        entries = sorted(os.listdir("%s/%s" % (state["root"], name)))
    except OSError:
        entries = []
    for fn in entries:
        if not fn.endswith(".py") or fn == "assets.py":
            continue
        # A DOT FILE IS NOT A COMPANION MODULE. macOS leaves `._main.py`
        # beside main.py the moment a folder crosses a filesystem with no
        # xattrs, and it ends in .py, so it went up as source — 163 bytes
        # of AppleDouble, named to the model as a module to import and
        # call, and eight bytes of it are not UTF-8, so every request
        # also carried three lines complaining about files nobody wrote.
        # Reported exactly that way. ui.hidden_name is the one predicate.
        if ui.hidden_name(fn):
            continue
        try:
            with open("%s/%s/%s" % (state["root"], name, fn), "rb") as f:
                data = f.read()
        except OSError:
            continue
        except Exception as e:    # noqa: BLE001
            # A READ THAT FAILS MUST NOT TAKE THE SESSION DOWN — it used
            # to throw out through reply(), submit() and the key handler
            # and kill friend mid-sentence. Nothing here decodes any
            # more, so what is left is a real failure of the filesystem
            # or a file too big for the heap; either way it is SAID OUT
            # LOUD rather than skipped quietly, because a companion the
            # model never sees is one it cannot call.
            note("%s not sent (%s)" % (fn, type(e).__name__))
            continue
        text, bad, line = ui.utf8_text(data)
        if bad:
            note("%s: %d byte%s that %s not UTF-8, first on line %d - sent "
                 "with ? there" % (fn, bad, "" if bad == 1 else "s",
                                   "is" if bad == 1 else "are", line))
        if fn != "main.py" and _is_copy(text):
            continue              # somebody's own backup, not a library
        out[fn] = text
    # WHAT ART IS THERE, BY NAME, and none of the bytes. A picture is a
    # file in the folder now, so this is a plain listing — it used to be
    # the manifest comments scraped back out of a generated assets.py,
    # which existed because that file was REPLACED by each answer and the
    # model had to be told to re-declare every line or delete somebody's
    # art. Nothing is replaced now; this is here so the model reuses the
    # ship it already has instead of asking for a second copy of it.
    art = art_files(name)
    if art:
        out["assets"] = "\n".join(art)
    return out


def art_files(name):
    """The app's own art: `<name>.png` and `<name>.glb` in its folder,
    sorted. A model is art the same way a picture is — the server's
    "code opens X but nothing has it" check reads this list, so a model
    the folder already holds must be in it or an update that draws it
    is refused over a file sitting right there.

    Dot files are not pictures — `._ship.png` is macOS's AppleDouble and
    would be offered to the model as art it already has, which is a
    picture it would then draw and `art.node` could not decode."""
    out = []
    try:
        for e in os.listdir("%s/%s" % (state["root"], name)):
            if ((e.endswith(".png") or e.endswith(".glb"))
                    and not ui.hidden_name(e)):
                out.append(e)
    except OSError:
        pass
    out.sort()
    return out


def write_app(name, files):
    """-> the names written. Makes the folder if it is not there."""
    try:
        os.mkdir("%s/%s" % (state["root"], name))
    except OSError:
        pass                      # already there, which is the usual case
    # ...and the drawer goes on the path, so `run("myapp")` at the PROMPT
    # finds what Friend just wrote. Normally the drawer is already the
    # working directory and this changes nothing; it matters the moment
    # somebody cds, and it costs one list entry.
    if state["root"] not in sys.path:
        sys.path.insert(0, state["root"])
    wrote = []
    for fn, text in files.items():
        if fn not in FILES:
            continue              # only what this client knows how to write
        with open("%s/%s/%s" % (state["root"], name, fn), "w") as f:
            f.write(text)
        wrote.append(fn)
    fs.sync()                     # web's filesystem is not durable until this
    return wrote


def copy_folder(src_dir, name):
    """Copy a whole app folder into `name`. -> the names written.

    BYTES, NOT TEXT, for `_snapshot`'s reason: a folder holds pictures,
    and a PNG through a text-mode read is a UnicodeError on some targets
    and silent corruption on the rest. It also means a main.py with a
    stray latin-1 byte in it copies exactly rather than being mended —
    which is right here, because this is a COPY and not an edit.

    Dot files are skipped (`ui.hidden_name`): AppleDouble's `._main.py`
    rides along in any folder that has crossed a filesystem without
    xattrs, and copying somebody's resource forks into a new app is how
    `._main` ends up being offered to the model as a companion module.
    """
    dst = "%s/%s" % (state["root"], name)
    try:
        os.mkdir(dst)
    except OSError:
        pass
    if state["root"] not in sys.path:
        sys.path.insert(0, state["root"])
    wrote = []
    for fn in os.listdir(src_dir):
        if ui.hidden_name(fn):
            continue
        try:
            with open("%s/%s" % (src_dir, fn), "rb") as f:
                data = f.read()
        except OSError:
            continue              # a subdirectory, or unreadable: skip it
        with open("%s/%s" % (dst, fn), "wb") as f:
            f.write(data)
        wrote.append(fn)
    fs.sync()                     # web's filesystem is not durable until this
    return sorted(wrote)


def write_art(name, binaries):
    """The app's pictures, base64'd by the server. -> the names written.

    **"wb", AND THE NAME IS CHECKED HERE TOO.** These are bytes off the
    network being written into somebody's filesystem, so a name with a
    slash in it is a write outside the folder. The server refuses one
    already (`assets._NAME`), which is where it should be refused —
    this is the second lock on the same door, and it is the one on the
    machine that actually holds the files.
    """
    import binascii
    wrote = []
    for fn, b64 in (binaries or {}).items():
        if not _art_name_ok(fn):
            note("ignored a picture with an odd name: %s" % fn[:40])
            continue
        try:
            data = binascii.a2b_base64(b64)
        except Exception:
            note("could not decode %s" % fn)
            continue
        with open("%s/%s/%s" % (state["root"], name, fn), "wb") as f:
            f.write(data)
        wrote.append(fn)
    if wrote:
        fs.sync()
    return wrote


def _art_name_ok(fn):
    # The leading-dot half is `ui.hidden_name` — the same statement the
    # READ side makes about `._ship.png`, spelled once. The rest is path
    # traversal: these are bytes off the network being written into
    # somebody's filesystem. `.glb` rides the same door: a 3D model is
    # one self-contained file the server bakes exactly as it bakes a
    # PNG, and `art.mesh()` is the line that opens it.
    return ((fn.endswith(".png") or fn.endswith(".glb"))
            and "/" not in fn and "\\" not in fn
            and ".." not in fn and not ui.hidden_name(fn))


# tools/assetid's alphabet: digits 2-9 and A-Z without I or O, five
# characters, and EVERY id carries a digit by construction — which is
# what makes this test exact rather than a heuristic. It is spelled here
# a second time because the client cannot import a build tool, and it is
# the safety catch on the prune below: an id names a picture the library
# can always hand back, so deleting one loses nothing, where `ship.png`
# might be the only copy of something somebody drew.
_ID_ALPHA = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def _asset_id(s):
    if len(s) != 5:
        return False
    up = s.upper()
    ok = True
    digit = False
    for c in up:
        if c not in _ID_ALPHA:
            ok = False
        if c.isdigit():
            digit = True
    return ok and digit


def prune_art(name, old_main, wrote):
    """Downloaded art this turn moved OFF goes to `.bak`. -> the names.

    A generation that swaps `Z35B6.png` for real emoji leaves the PNG in
    the folder, because nothing in the protocol deletes a file — and the
    NEXT request then advertises it back to the model as art the folder
    already has, described as a smiley, under a framing that says USE
    THESE. That is how generation 671 un-did 670: the model was told the
    leftovers were the point of the app. Once a turn has deliberately
    stopped drawing a picture, the picture goes.

    The rule is the TRANSITION, not bare disuse: a file is pruned only
    when the main.py this answer replaced drew it and nothing in the
    folder draws it now. Art somebody saved out of atlas for later is
    referenced by no code and is never touched; `icon.png` and any
    hand-named file are never touched either, because only an id-shaped
    name (`_asset_id`) is a picture the library can re-supply.

    It is a rename to `.bak`, not a delete, so `/revert` — which already
    restores every `<art>.png.bak` by the same predicates — puts the
    picture back beside the main.py that drew it.
    """
    if not old_main:
        return []
    folder = "%s/%s" % (state["root"], name)
    try:
        old_code = ui._code_only(old_main)
        # What the folder's code references NOW: the new main.py plus
        # every companion. A failure to read any of them prunes nothing —
        # a companion we could not read might be the thing drawing it.
        new_code = []
        for e in os.listdir(folder):
            if e.endswith(".py") and not ui.hidden_name(e):
                with open("%s/%s" % (folder, e)) as f:
                    new_code.append(ui._code_only(f.read()))
        new_code = "\n".join(new_code)
    except Exception:
        return []
    out = []
    for fn in art_files(name):
        if fn in wrote or not _asset_id(fn[:-4]):
            continue
        if fn in old_code and fn not in new_code:
            try:
                with open("%s/%s" % (folder, fn), "rb") as f:
                    data = f.read()
                with open("%s/%s%s" % (folder, fn, BAK), "wb") as f:
                    f.write(data)
                os.remove("%s/%s" % (folder, fn))
            except OSError:
                continue
            out.append(fn)
    if out:
        fs.sync()
    return out


# What a saved copy is called. Deliberately NOT a `.py`: `read_app` sends
# every `.py` in the folder as a companion module and `folder_modules()`
# lets the validator import one by name, so a `main.py.bak` — which ends
# in `.bak` — is invisible to both. It is invisible to `ui.modules()` and
# the launcher for the same reason.
BAK = ".bak"


def backup_app(name, files, binaries):
    """Copy whatever is about to be OVERWRITTEN to `<file>.bak`.

    **THE FILE IS WRITTEN BEFORE ANYTHING CHECKS IT, and that ordering
    cannot be helped.** The server cannot tell whether an app runs, and
    `smoke()` cannot run it until it is on disk — so by the time the
    check says "it did not start", the version that DID start is
    already gone. Reported from a Tulip as friend cutting the end off a
    working app and then repairing the amputee, because the next
    request sends the file on disk back up as the base.

    So the copy is taken here, one call before `write_app`, and
    `/revert` puts it back.

    **BYTES, NOT TEXT.** A `.bak` is a byte-for-byte copy of whatever
    was there, so it is read `"rb"` and written `"wb"` — a file that is
    not valid UTF-8 is exactly the case that must survive being backed
    up, and decoding it to copy it is how you lose it.

    **ONLY WHAT EXISTS**, and nothing is ever deleted by the revert that
    follows. A first generation has nothing to go back to, and the
    honest answer there is to say so — inventing an empty file to
    restore, or deleting what was written, are both worse than "this
    app is new."

    ONE LEVEL, overwritten each time. `ui.note_crash`'s rule: the
    question anybody asks is "put back what you just did", and a stack
    of these is an undo history nobody asked for.
    """
    # DERIVED FROM THE SAME PREDICATES the writers use, so the set backed
    # up cannot drift from the set overwritten.
    names = [fn for fn in (files or {}) if fn in FILES]
    names += [fn for fn in (binaries or {}) if _art_name_ok(fn)]
    saved = []
    for fn in names:
        p = "%s/%s/%s" % (state["root"], name, fn)
        try:
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            continue              # not there yet: nothing to go back to
        try:
            with open(p + BAK, "wb") as f:
                f.write(data)
            saved.append(fn)
        except OSError as e:
            # A COPY THAT FAILS MUST NOT STOP THE WRITE. Losing the
            # safety net is worse than not having one, but refusing to
            # write the app somebody asked for because a spare copy
            # would not fit is worse still — say so and carry on.
            note("could not save a copy of %s: %s" % (fn, e))
    return saved


def _has_backup(name):
    """Is there anything for `/revert` to put back? Cheap enough to ask
    before offering it — an offer that cannot be kept is worse than no
    offer (ui.repairable()'s rule)."""
    try:
        return any(fn.endswith(BAK)
                   for fn in os.listdir("%s/%s" % (state["root"], name)))
    except OSError:
        return False


def revert_app(name):
    """Put the `.bak` copies back. -> the names restored.

    The stem is checked against the same two predicates `backup_app`
    used, so a stray `.bak` somebody dropped in the folder cannot be
    used to write a file friend would never have written. Second lock
    on the same door as `_art_name_ok`, and for its reason.
    """
    folder = "%s/%s" % (state["root"], name)
    try:
        here = os.listdir(folder)
    except OSError:
        return []
    out = []
    for bak in sorted(here):
        if not bak.endswith(BAK):
            continue
        fn = bak[:-len(BAK)]
        if fn not in FILES and not _art_name_ok(fn):
            continue
        try:
            with open("%s/%s" % (folder, bak), "rb") as f:
                data = f.read()
            with open("%s/%s" % (folder, fn), "wb") as f:
                f.write(data)
        except OSError as e:
            note("could not put %s back: %s" % (fn, e))
            continue
        out.append(fn)
    if out:
        fs.sync()                 # web's filesystem is not durable until this
    # THE `.bak` STAYS. Reverting twice then restores the same bytes,
    # which is a no-op rather than a second, different answer — and the
    # next write takes a fresh copy over it anyway.
    return out


def reloaded(app, wrote):
    """Ask any open editor to re-read the files we just wrote."""
    try:
        import edit
    except ImportError:
        return ()               # a build without the editor
    out = []
    for fn in wrote:
        try:
            out += edit.reload("%s/%s/%s" % (state["root"], app, fn))
        except Exception as e:  # noqa: BLE001 — never fail a write over this
            print("friend: reload %s: %r" % (fn, e))
    return out


def traceback_of(e):
    """The whole traceback as text, not just the message.

    `str(e)` is "can't convert tuple to int" — true, and it does not say
    WHICH line, which is the difference between a fix and a guess. It
    lives in `ui` now rather than here, because the HOST's crash handler
    needs the identical text for the crashes friend never sees (see
    `fix_now`) and two spellings of one traceback is how the two halves
    of a repair start disagreeing about what broke.
    """
    return ui.tb_text(e)


def run_app(name):
    """Import the folder's main.py as a running app.

    A FAILED RUN MUST LEAVE NOTHING BEHIND. A UIScreen registers itself
    when it is CONSTRUCTED, and an app that throws halfway through
    building — which is the normal way a generated app fails — has
    already made one. It never presents, so nothing quits it, and it
    sits in the task bar as a slot that does nothing; the next attempt
    is then `broken 2`, because the bar de-duplicates. Measured exactly
    that on the first repair.
    """
    before = list(ui.apps())
    try:
        # ui knows how to launch a folder now — `run("myapp")` at the
        # prompt has to do the same thing this does, so it is one
        # implementation rather than two that drift.
        ui._launch(name)
    except Exception:
        for scr in ui.apps():
            if scr not in before and scr is not ui.current():
                try:
                    scr.quit()
                except Exception:
                    pass          # tearing down a half-built app may throw
        raise


def smoke(name, frames=SMOKE_FRAMES):
    """Start the app, run a few frames, and put it away again.

    THE SERVER CANNOT CHECK THAT AN APP RUNS. It checks that the code
    parses, that it is a UIScreen and that it imports nothing missing —
    and a `TypeError: can't convert tuple to int` on line 33 of
    `frame()` sails past every one of those. The only thing that finds
    it is running it, so friend runs it, on the frame after it writes
    it, before saying "wrote it and it starts".

    **THE RUNNER ITSELF IS `ui.smoke` NOW**, because world wants the
    identical thing before an upload — start it, drive it, sweep away
    everything the launch made — and this teardown is far too delicate
    to keep two of. What is left here is the one piece that is friend's:
    the news must not arrive TWICE. A launch that failed is recorded by
    ui for the benefit of whoever was not watching, and friend WAS
    watching — it is about to report the exception itself. Without
    `_seen`, presenting friend fires its activate hook, which says "it
    crashed while it was running" one line before "it did not start".
    Hence `done=`, which ui runs after the sweep and before friend is
    put back in front.

    friend deliberately does NOT compose (`ui.smoke`'s `compose`
    argument): the question here is "does it throw", not "what does it
    look like", so nothing reaches the glass and nothing flickers.
    Touch handlers are not exercised either, since nobody is touching
    it — a crash that needs a finger still arrives the long way round,
    through the host's handler and `ui.last_crash()`.
    """
    ui.smoke(name, frames=frames, done=_seen)


def _seen():
    """Mark the machine's last crash as already reported in here."""
    crash = ui.last_crash()
    if crash is not None:
        state["seen_crash"] = crash["n"]


def ask_repair(tb, why="It does not run.", force=False):
    """Hand a traceback back to the model and ask for a repair.

    ONCE, unless somebody asked out loud. A second failure means the fix
    did not work, and a machine that keeps trying is one that burns
    somebody's quota on a loop nobody is watching. `force` is what the
    person typing `/fix` gets, because a person typing it IS watching —
    which is the whole difference between the two callers.
    """
    _seen()
    if state["fixing"] and not force:
        note("still broken - tell me what it should do differently, "
             "or /edit it yourself")
        state["fixing"] = False
        return False
    state["fixing"] = True
    state["broke"] = tb
    reply(why + " Fix this and change nothing else:\n" + tb)
    return True


def fix_now(app, tb):
    """`fix` at the prompt: repair the app that just died.

    The entry point tulip.py's `fix` word calls once it has started
    friend. Friend never hears about a crash inside an app's own frame —
    by then friend is backgrounded, and the host has quit the app and
    gone back to the REPL — so the machine keeps the traceback
    (`ui.last_crash`) and this is the door back in.

    IT DEFERS, like everything else here that changes what is on screen:
    this runs from the REPL's exec, and opening a folder retitles the
    task bar. The next frame does the work.
    """
    state["fixme"] = (app, tb)
    return True


def crash_notice():
    """Say so if the app we are holding died while we were away.

    Called when friend comes back to the screen. The crash happened in
    another app's frame, was printed at the prompt and quit there; this
    is the same news arriving where the code was written. It ASKS
    rather than acting — a repair the machine started on its own while
    you were reading something else is a generation nobody asked for,
    and this is the one place the offer has to be a question.
    """
    crash = ui.last_crash()
    if crash is None or crash["n"] == state["seen_crash"]:
        return False
    if crash["app"] != state["app"]:
        return False
    state["seen_crash"] = crash["n"]
    # The LAST line of a traceback is the error itself, which is the
    # part worth putting in a sentence. The rest was printed at the
    # prompt, and goes to the model whole if you say yes.
    last = [ln for ln in crash["tb"].strip().split("\n") if ln.strip()]
    note("%s crashed while it was running: %s"
         % (crash["app"], last[-1].strip() if last else "no traceback"))
    note("say `/fix` and I will try to repair it, or `/edit` to look at "
         "it yourself")
    return True


# ------------------------------------------------------------- asking
def reply(text):
    """Send the request. The ANSWER arrives frames later, or never.

    An app may not sit and wait for a socket — the host owns the loop —
    so this posts and returns, and `landed()` runs from net.poll() when
    the reply comes in. That is not politeness: a blocking fetch of this
    size is twenty-three frames of a picture that does not move on the
    P4X, and a generation takes twenty SECONDS.
    """
    if state["busy"] is not None:
        note("still writing the last one - one at a time")
        return
    if state["app"] is None:
        note("pick something to work on first: `new <name>`")
        return
    # NOTHING GOES TO THE SERVER WITHOUT A LIVE SIGN-IN, and the check is
    # HERE because this is the one place every request passes through.
    # Checking it in submit() alone was not enough twice over:
    #
    # - `ask_repair` calls this DIRECTLY (the automatic crash repair, and
    #   `/fix`), so a request nobody typed skipped the gate entirely.
    # - the gate itself was a cached FLAG. Sign out while friend is open
    #   and `state["gated"]` stays False, because activate only ever
    #   turned it OFF — so friend went on working after a logout and the
    #   server logged the generation against no account at all. Reported
    #   from a Tulip exactly that way.
    #
    # A flag is a fact about the last time somebody looked; `_gate_ok()`
    # is a fact about now, and it costs a pref read.
    if not _gate_ok():
        gate_show()
        return
    state["reqid"] = "%s-%d-%d" % (state["app"], synth.ticks_ms(),
                                   state["asked"])
    state["asked"] += 1
    body = {"request": text, "app": state["app"], "id": state["reqid"]}
    if state.get("broke"):
        # TELL THE SERVER IT BROKE, separately from the sentence. The
        # traceback is already in `request`; naming it as well is what
        # lets the server see that an app it wrote did not run. Without
        # it every failure dies in one session and nothing downstream
        # ever learns — which is the difference between a machine that
        # fixes your app and one that stops writing the bug.
        body["error"] = state["broke"]
        state["broke"] = None
    # WHAT IS IN THE FOLDER — code AND art, and the gate used to be only
    # the first. `main.py` having content meant "modify this", and
    # anything else was sent as nothing at all; so the commonest way a
    # project actually starts did not work. You browse atlas, save a
    # sprite into a fresh folder, and say "I downloaded this pizza thing,
    # can you make it bounce" — no main.py, so the listing never left the
    # machine, and the model wrote a new app with no idea a pizza was
    # sitting in the folder it was writing into.
    #
    # The two questions are separate on the server too (`frame_request`
    # decides new-vs-modify from the CODE), so sending art alone is not
    # mistaken for "modify this app".
    #
    # NAMES ONLY, NEVER BYTES. A picture is `<ID>.png` now, so this is
    # five characters each and the server fills in what they are from
    # its own index — see assets.describe_art.
    # ALWAYS SENT, EVEN EMPTY, and that is the point rather than tidiness.
    # The server uses this to decide whether a picture the code opens
    # really is missing — and an ABSENT `files` and an EMPTY one are two
    # different facts it cannot otherwise tell apart: "the folder has
    # nothing in it" against "this client never told me". It assumed the
    # first and refused apps whose art was sitting on the disk.
    body["files"] = read_app(state["app"])
    # ...AND AN APP THAT EXISTS MAY NEVER GO UP AS A NEW ONE. The server
    # decides new-vs-modify from the CODE (`frame_request`), so a main.py
    # that is on the disk and missing from this dict is not a smaller
    # request — it is a different one, and the answer to it is a whole
    # app written over the top of the one somebody asked for a change to.
    # That is what a single non-UTF-8 byte used to buy (see `_utf8_text`,
    # which is why this is now unreachable by that route); the guard
    # stays because the invariant is worth more than the one cause of it,
    # and a minute of the model's time and somebody's quota is the price
    # of finding out the hard way.
    if "main.py" not in body["files"]:
        try:
            os.stat("%s/%s/main.py" % (state["root"], state["app"]))
        except OSError:
            pass                  # genuinely a new app: nothing to lose
        else:
            note("there is a main.py in %s and I could not read it - I am "
                 "not sending this, because a change to an app I cannot "
                 "see comes back as a new one written over the top of it"
                 % state["app"])
            state["reqid"] = None
            return
    # THINKING, and it dances. What was here said "writing it..." /
    # "changing it..." once and then sat still for the forty seconds that
    # follow, which reads as a machine that has stopped rather than one
    # that is working. The line stays in the transcript where the eye
    # already is, and the notes move.
    say_friend(THINKING)
    state["think"] = last_said()
    state["beat"] = 0
    music_start()
    state["sinceq"] = 0
    # THE WORLD TOKEN RIDES ALONG, in the header worldnet already uses.
    #
    # The gate above is client-side and always was: it reads a pref on
    # this machine, so "friend requires a sign-in" was a convention
    # rather than a fact, and the service had no idea who anybody was —
    # its only handle on a person was an IP it deliberately blanks after
    # a month. Sending the token lets it ask TULIP WORLD who this is, so
    # a request belongs to an ACCOUNT: the quota follows the person
    # rather than the router, and the lineage of somebody's `ball`
    # follows them from a hotspot to their own wifi.
    #
    # In a HEADER and never in the body: it is a credential, `_auth()`
    # is where worldnet puts one, and the body is the thing this service
    # logs verbatim.
    import worldnet
    _head = {"Content-Type": "application/json"}
    _tok = worldnet.token()
    if _tok:
        _head["X-World-Token"] = _tok
    state["busy"] = net.post(SERVER + "/api/friend/generate",
                             body=json.dumps(body),
                             headers=_head,
                             # WRITING AN APP IS NOT FETCHING A PAGE.
                             # Measured across a batch: 13 s at best, 41
                             # s mean, 100 s worst — against net.py's
                             # 15 s default, which aborted the very
                             # first real request before the server had
                             # finished thinking, and then against 120
                             # s, which the worst case still reached.
                             # The server's work is BOUNDED (tool turns
                             # and max_tokens), so this is a backstop
                             # for a dead link and not a budget for the
                             # model: set it past anything the server
                             # can legitimately take. 240 s was not
                             # past it — a six-tool-turn change on a
                             # 650-line app finished in 243.2 s and the
                             # client had already hung up, an abort with
                             # no 502 anywhere to explain it.
                             timeout_ms=360000,
                             done=landed)


def cancel():
    """Esc while waiting: stop the server, and forget the answer.

    Both halves matter. Dropping it here alone leaves the server working
    on something nobody will read, which is somebody's money and a rate
    limit; stopping the server alone leaves the in-flight request to land
    and print an error about a thing you meant to cancel."""
    r, state["busy"] = state["busy"], None
    if r is not None:
        r.cancel()               # landed() drops it: see the guard there
    rid = state.get("reqid")
    if rid:
        # Fire and forget, with a short timeout: this is a courtesy to
        # the server, and if it does not arrive the generation simply
        # finishes into a client that is not listening.
        net.post(SERVER + "/api/friend/stop",
                 body=json.dumps({"id": rid}),
                 headers={"Content-Type": "application/json"},
                 timeout_ms=5000, done=lambda _r: None)
    state["reqid"] = None
    music_stop(flourish=False)
    i = state["think"]
    if i is not None and i < len(state["lines"]):
        # the dancing line becomes what happened to it
        _t, fg, mark = state["lines"][i]
        state["lines"][i] = (THEM + "stopped.", fg, mark)
    state["think"] = None
    state["dirty"] = True


def landed(r):
    """The reply, whatever it turned out to be."""
    # A REPLY WE NO LONGER WANT IS DROPPED, and this is the only place
    # that can tell: cancel() clears state["busy"] and then cancels the
    # request, which calls straight back in here with error="cancelled".
    # Without the guard that arrives as "no luck: cancelled" printed
    # under the line that already says `stopped.`
    if r is not state["busy"]:
        return
    state["busy"] = None
    state["reqid"] = None
    # the dance stops wherever it got to; the answer replaces it
    if state["think"] is not None:
        i = state["think"]
        if i < len(state["lines"]):
            _t, fg, mark = state["lines"][i]
            state["lines"][i] = (THEM + THINKING, fg, mark)
        state["think"] = None
    # UP AND OUT: the flourish plays whether it worked or not. What
    # ended is the waiting, and that is the thing the music was about.
    music_stop(flourish=True)
    if not r.ok:
        # The server says why in words a person can act on ("it sits in
        # `while surfer.tick()`"), so show THAT rather than a status.
        why = ""
        try:
            d = r.json() or {}
            why = d.get("detail", "")
            if d.get("declined") and why:
                say_friend(why)      # an answer, not a failure
                return
        except Exception:
            why = r.text[:120] if r.text else ""
        if why == "timed out":
            why = ("gave up waiting after %d seconds - the server may be "
                   "having a hard time with that one; try asking for "
                   "something simpler" % (240000 // 1000))
        if not why:
            # NO STATUS AT ALL means it never got an answer — a dead
            # link, or a timeout. "status None" is a true thing to print
            # and a useless one; this is the same failure in words.
            why = r.error or ("no answer from the server"
                              if r.status is None else "status %s" % r.status)
        note("no luck: %s" % why)
        return
    try:
        d = r.json()
    except Exception:
        note("the server said something I could not read")
        return
    files = d.get("files") or {}
    if not files:
        note("nothing came back")
        return
    # WHAT THE OLD main.py DREW, read before the write takes it away:
    # prune_art compares it against what the folder draws afterwards, and
    # the difference is the art this answer deliberately moved off. Any
    # trouble reading it (a bad byte, no file yet) means no pruning,
    # which is the safe direction.
    old_main = ""
    try:
        with open("%s/%s/main.py" % (state["root"], state["app"])) as f:
            old_main = f.read()
    except Exception:
        pass
    # A COPY FIRST, and this line has to be above the write rather than
    # anywhere near the check that follows it: `smoke()` cannot run the
    # app until it is on disk, so the working version is already gone by
    # the time anything says the new one is broken. See backup_app.
    backup_app(state["app"], files, d.get("binaries"))
    wrote = write_app(state["app"], files)
    # THE PICTURES, into the same folder. Their own field because `files`
    # is text and these are bytes -- see the server's `generate`. They go
    # in BEFORE the editor is told and before the note below, so `/run`
    # on the next line finds a folder that is complete.
    wrote += write_art(state["app"], d.get("binaries"))
    # ...AND THE ONES THIS ANSWER STOPPED DRAWING GO. Left in place they
    # are advertised to the model on every later turn as art the folder
    # already has, which is how a swapped-out picture comes back
    # uninvited. See prune_art for the rule and its safety catches.
    for fn in prune_art(state["app"], old_main, wrote):
        note("removed %s - nothing draws it now (/revert puts it back)"
             % fn)
    # ...AND TELL THE EDITOR. Open a file in the editor, ask friend to
    # change it, and without this the editor is still showing what it
    # read before — with a save button that would put the old version
    # back over the new one. A dirty buffer is never clobbered; it is
    # named instead, because unsaved typing beats staying in step.
    for name, what in reloaded(state["app"], wrote):
        note("%s: %s" % (name, "reloaded" if what == "reloaded"
                         else "has unsaved changes — save or reopen it "
                              "to see the new version"))
    say_friend(d.get("note") or "done")
    # REPORT WHAT LANDED, not what the server said it was sending. These
    # are two different facts and they came apart the first time they
    # could: an older server answers with an `assets` list and no
    # `binaries` field, so friend announced every picture by name and
    # wrote none of them -- "friend said it did" for a folder with no
    # art in it. `wrote` is the filesystem's answer.
    for got in d.get("assets") or ():
        name = got.get("name", "?")
        if name not in wrote:
            continue
        # SAY WHEN IT MOVES. An animation is the one asset whose name
        # does not tell you what it is, and "walk.png, 5 frames" is the
        # difference between a picture that looks broken and one you can
        # see is a filmstrip.
        n = got.get("frames") or 1
        note("art: %s -> %s (%d px%s)"
             % (got.get("path", "?"), name, got.get("size", 0),
                ", %d frames" % n if n > 1 else ""))
    # ...and if art was promised and none of it arrived, SAY SO. Silence
    # here reads as an app that simply did not want pictures, which is
    # the one thing it is not.
    if (d.get("assets") and not d.get("binaries")):
        note("...but no pictures came with it - the server is older than "
             "this app and still bakes an assets.py. It needs a redeploy.")
    for problem in d.get("problems") or ():
        note("...but: %s" % problem)
    note("wrote %s/%s - checking that it starts..."
         % (state["app"], ", ".join(wrote)))
    # ...AND RUN IT, BRIEFLY. See smoke(): the server cannot tell whether
    # an app runs, only whether it parses, so the first thing friend does
    # with what it just wrote is start it, drive a few frames and put it
    # away. A first-frame TypeError is then something friend finds and
    # repairs before anybody is told it is finished, rather than
    # something you find by running it and landing back at the prompt.
    #
    # NOT FROM HERE. This is net.poll()'s callback inside the host tick,
    # and starting an app presents it over the group this is writing
    # into. The next frame does it, exactly as `/run` does.
    state["smoke"] = True


def copied(r, name, src_name):
    """The shipped app arrived from the server; finish opening it."""
    if not r.ok:
        if r.status == 404:
            note("there is no app called %s - /apps lists them" % src_name)
        else:
            note("could not fetch %s: %s"
                 % (src_name, r.error or "status %s" % r.status))
        return
    try:
        files = (r.json() or {}).get("files") or {}
    except Exception:
        note("could not read %s" % src_name)
        return
    if not files.get("main.py"):
        note("%s came back empty" % src_name)
        return
    write_app(name, {"main.py": files["main.py"]})
    state["app"] = name
    if state["scr"] is not None:
        state["scr"].retitle(name)
    note("copied %s into %s/ - it is yours to change" % (src_name, name))
    note("working on %s/" % name)


def _q(s):
    """Percent-encode a query. MicroPython has no urllib."""
    safe = ("abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.~")
    out = []
    for ch in s:
        out.append(ch if ch in safe else "%%%02X" % ord(ch))
    return "".join(out)


def arted(r):
    if not r.ok:
        note("could not search: %s" % (r.error or "status %s" % r.status))
        return
    try:
        found = (r.json() or {}).get("found", "")
    except Exception:
        note("could not read the answer")
        return
    for line in found.splitlines()[:14]:
        note(line)
    note("say: use <that path> - naming it is the only way to be sure "
         "which picture you get")


def pinged(r):
    if r.ok:
        note("the server is up: %s" % (r.text or "")[:160])
    else:
        note("ping failed: %s" % (r.error or "status %s" % r.status))


# -------------------------------------------------------- what to open
def _name_ok(name):
    return bool(name) and name[0].isalpha() and all(
        c.isalpha() or c.isdigit() or c == "_" for c in name)


def open_app(name, copy_from=None):
    """Choose the folder to work on, making it if it is new."""
    if not _name_ok(name):
        note("a name is letters, digits and _, starting with a letter")
        return
    if copy_from is not None:
        # A FOLDER APP IS COPIED WHOLE, and this case did not exist.
        # `shipped_source` looks for `<name>.py` on sys.path, which is
        # what a SHIPPED app is — and every app somebody downloads from
        # World, and every app friend itself writes, is a FOLDER
        # (`<name>/main.py`). So `copy fades` searched for a `fades.py`
        # nobody has, fell through to the server, and answered "there is
        # no app named fades" about an app `/apps` was listing two lines
        # above. Reported exactly that way.
        #
        # AND MAIN.PY ALONE IS NOT THE COPY. The folder is the app: take
        # only its source and `art.node("parrot.png")` raises on the
        # first frame of the thing you just made. Every file goes, bytes
        # for bytes, so a picture survives being copied.
        src_dir = ui.app_folder(copy_from)
        if src_dir:
            wrote = copy_folder(src_dir, name)
            if not wrote:
                note("%s is empty - nothing to copy" % copy_from)
                return
            note("copied %s into %s/ (%s) - it is yours to change"
                 % (copy_from, name, ", ".join(wrote)))
            src = None            # done; fall through to the common tail
        else:
            src = shipped_source(copy_from)
        if src_dir is None and src is None:
            # Not on this machine's filesystem — which on the device is
            # every app, since they are frozen into the firmware. The
            # server has the same commit, so ask it and finish in the
            # callback.
            if not _gate_ok():
                gate_show()
                return
            note("fetching %s ..." % copy_from)
            net.get("%s/api/friend/apps/%s" % (SERVER, copy_from),
                    timeout_ms=30000,
                    done=lambda r: copied(r, name, copy_from))
            return
        if src is not None:
            write_app(name, {"main.py": src})
            note("copied %s into %s/ - it is yours to change"
                 % (copy_from, name))
    was = state["app"]
    state["app"] = name
    # A NEW FOLDER IS A CLEAN SLATE, including the repair latch: a
    # traceback from the app you just left is not a fact about this one.
    state["fixing"] = False
    state["broke"] = None
    if state["scr"] is not None:
        state["scr"].retitle(name)
    if was and was != name:
        note("left %s/ - it is still there, `/open %s` to go back"
             % (was, was))
    note("working on %s/" % name)
    if state["app"] not in folders():
        note("nothing in it yet. Tell me what to make.")


def shipped_source(name):
    """A shipped app's source from THIS machine, or None.

    Walks `sys.path`, which is where the apps directory actually is —
    the first version opened `apps/<name>.py` relative to the working
    directory, and the working directory is the USER's drawer (fs.setup
    chdirs there at boot). So it never found anything on any target, and
    `copy paint` answered "there is no app called paint" about an app
    sitting right there in the launcher.

    None is not "no such app": on the device every app is FROZEN and has
    no file at all, so the caller asks the server, which is reading the
    same commit.
    """
    for base in sys.path:
        if not base or base.startswith("."):
            continue                      # "" is the cwd, ".frozen" has no files
        try:
            with open("%s/%s.py" % (base, name)) as f:
                return f.read()
        except OSError:
            continue
        except Exception:
            return None      # found it and cannot read it: not "no such app"
    return None


COMMANDS = ("/help", "/clear", "/pwd", "/quit", "/run", "/fix", "/apps",
            "/open", "/new", "/copy", "/edit", "/ping", "/server", "/art",
            "/revert")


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
    arg = src.split(" ", 1)[1].strip() if " " in src else ""
    if cmd == "/help":
        for line in HELP:
            add("  ", line, C_DIM)
        blank()
    elif cmd == "/clear":
        clear()
    elif cmd == "/pwd":
        note(state["root"])
    elif cmd in ("/new", "/open"):
        open_app(arg)
    elif cmd == "/copy":
        # `/copy parallax myship` — the second word is optional and the
        # app's own name is the obvious default, except that overwriting
        # the shipped one is the thing to prevent, so it is `<name>2`.
        parts = arg.split()
        if not parts:
            note("/copy <shipped app> [<your name for it>]")
        else:
            src = parts[0]
            dst = parts[1] if len(parts) > 1 else src + "2"
            open_app(dst, copy_from=src)
    elif cmd == "/art":
        # "USE ART" IS A WISH; A PATH IS AN INSTRUCTION. The generator
        # searches the same index, but it chooses — and when you want a
        # particular picture the only way to be sure is to name it. So
        # this is the search, on the glass, and what it prints can be
        # pasted straight into the next sentence.
        if not arg:
            note("/art <words> - e.g. /art space ship, /art tree, /art coin")
        elif not _gate_ok():
            gate_show()
        else:
            note("looking for %r ..." % arg)
            net.get("%s/api/friend/art?q=%s&limit=12"
                    % (SERVER, _q(arg)), timeout_ms=30000, done=arted)
    elif cmd == "/ping":
        # THE SMALLEST POSSIBLE REQUEST, so a failure means the link and
        # not the model. /health is a GET with no body and no
        # Content-Type, which is also the one shape that needs no CORS
        # preflight — so a /ping that works while a generate does not
        # says the preflight is what is being refused, and a /ping that
        # fails says the server cannot be reached at all. Two very
        # different problems, told apart from the glass, with no
        # devtools.
        note("pinging %s ..." % SERVER)
        net.get(SERVER + "/health", timeout_ms=20000, done=pinged)
    elif cmd == "/server":
        if arg:
            globals()["SERVER"] = arg.rstrip("/")
            note("server is now %s" % SERVER)
        else:
            note(SERVER)
    elif cmd == "/apps":
        mine = folders()
        note("yours: %s" % (", ".join(mine) if mine else "(none yet)"))
        shipped = [n for n in ui.modules() if ui.is_app(n)]
        note("to copy: %s" % ", ".join(shipped))
    elif cmd == "/run":
        if state["app"] is None:
            note("nothing open - `/new <name>` or `/open <name>`")
        else:
            # NOT from here: this runs inside the app's own frame, and a
            # new app presents itself over the top of the group this
            # function is drawing into. The next frame does it.
            state["run"] = True
    elif cmd == "/revert":
        # UNDO THE LAST WRITE. The copy was taken one line before the
        # write that replaced it (backup_app), so this is exact rather
        # than a re-generation — asking the model to put it back is how
        # you get a third version of the file, not the first one.
        if not state["app"]:
            note("open an app first - /open <name>")
        else:
            back = revert_app(state["app"])
            if not back:
                note("nothing to go back to - I have not written to %s "
                     "yet, or this app is new." % state["app"])
            else:
                note("put back: %s" % ", ".join(back))
                # ...AND TELL THE EDITOR, for the reason the write path
                # tells it: a buffer still holding what friend wrote has
                # a save button that would put it straight back.
                for nm, what in reloaded(state["app"], back):
                    note("%s: %s" % (nm, "reloaded" if what == "reloaded"
                                     else "has unsaved changes - save or "
                                          "reopen it to see the old "
                                          "version"))
                # THE RUNNING APP IS STILL THE BROKEN ONE. Reverting the
                # file does not reach an app already imported, and
                # `ui.start` drops it from sys.modules, so `/run` is
                # what makes the revert visible.
                note("`/run` restarts it with the old code.")
    elif cmd == "/fix":
        # THE TRACEBACK IS ALREADY IN HAND, wherever it came from: the
        # app broke on the way up (`/run` kept it in `broke`), or it
        # broke later in its own frame and the HOST caught it and left
        # it in `ui.last_crash()`. Preferring the machine's is what
        # makes "run it, watch it die, come back and say /fix" work,
        # which is the whole complaint this answers.
        crash = ui.last_crash()
        tb = None
        if crash is not None and crash["app"] == state["app"]:
            tb = crash["tb"]
            state["seen_crash"] = crash["n"]
        elif state["broke"]:
            tb = state["broke"]
        if state["app"] is None:
            note("nothing open - `/new <name>` or `/open <name>`")
        elif tb is None:
            note("nothing has broken that I know of - `/run` it and I "
                 "will see what happens")
        else:
            # FORCED, because a person typing this is watching. The
            # once-only latch exists to stop an unattended loop, and
            # this is the opposite of unattended.
            ask_repair(tb, force=True)
    elif cmd == "/edit":
        # `edit` is bound in the REPL's NAMESPACE, not on the tulip
        # module — `sys.modules["tulip"].edit` is an AttributeError, and
        # was, silently turning /edit into a crash report. The module
        # that defines it is the thing to import.
        if state["app"] is None:
            note("nothing open - `/new <name>` or `/open <name>`")
        else:
            path = "%s/%s/main.py" % (state["root"], state["app"])
            try:
                import edit as _edit
                _edit.edit(path)
                note("opened %s/main.py in the editor - ^S saves, ^Q "
                     "closes it, and I am still here" % state["app"])
            except Exception as e:
                note("could not open the editor: %s: %s"
                     % (type(e).__name__, e))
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
    if state["gated"]:
        if _gate_ok():
            ungate_greet()       # fixed since: straight through
        else:
            add(THEM, GATE_MSG, C_ORANGE, C_ORANGE)
            blank()
            return
    elif not _gate_ok():
        # SIGNED OUT SINCE THIS SESSION STARTED — from settings, or from
        # `world.logout()` at the prompt without friend ever leaving the
        # screen, which no activate hook can see. `reply()` refuses this
        # too and is the actual guarantee; refusing HERE is what keeps
        # the older rule true: a line typed while gated never reaches
        # `say_you`, so the refusal cannot be mistaken for a request
        # that was sent.
        gate_show()
        return
    state["hist"].append(text)
    state["hist_i"] = len(state["hist"])
    state["sent"] += 1
    say_you(text)
    if command(text):
        return
    state["fixing"] = False          # a sentence of your own is a fresh start
    # A BARE COMMAND WORD IS THE COMMAND. `new pong` runs `/new pong`.
    #
    # This has been all three ways round. First `new X` was a command
    # with nothing open and a REQUEST with something open — the same
    # words meaning two things depending on state, so somebody typed
    # `new X` meaning "start a fresh one" and had their old app
    # rewritten. Then it was neither: both spellings asked "did you mean
    # `/new`?", which is safe, consistent, and makes you type the thing
    # you just typed again.
    #
    # What it is now is the shape of the line deciding, with no state in
    # it: one or two words beginning with a command word, the rest of
    # them valid names, is that command. Nothing is sent to the model,
    # because there is no reading of `new pong` as a sentence about an
    # app — and a wrong guess here is cheap and instant either way,
    # where a wrong guess towards the model costs a minute and a
    # rewritten app.
    #
    # THE WIDTH IS THE WHOLE GUARD. `new thought about the space ship`
    # is five words and goes to the model untouched; `new colours` is
    # two, and is the price — it opens an app called `colours` rather
    # than recolouring anything. That is recoverable in one word
    # (`/open` the old name, which is on screen) and it is not a
    # generation you paid for. `copy` takes its documented second name
    # too, since `copy parallax mine` cannot be read as English when
    # both words are names.
    #
    # A LONE COMMAND WORD IS THAT COMMAND, whichever one it is. This
    # started as new/open/copy only, and `run` — typed by somebody who
    # had just been told to say `/run` — went to the model and sat there
    # thinking. Every word in COMMANDS is here now, because there is no
    # reading of a one-word line as a description of an app.
    #
    # THE ARITY IS WHAT DECIDES THE SECOND WORD, and this is the part
    # worth keeping. `/run`, `/apps`, `/edit` and the rest take no
    # argument, so only ONE word can be them: `run faster` is a perfectly
    # ordinary request, and treating it as `/run` would launch the app
    # and silently throw the word `faster` away. The ones that take an
    # argument accept the second word, since that is their real shape.
    word = text.split()
    head = word[0].lower()
    bare = tuple(c[1:] for c in COMMANDS)
    shaped = (len(word) == 1 and head in bare) or (
        (len(word) == 2 and head in ("new", "open", "copy"))
        or (len(word) == 3 and head == "copy"))
    if shaped and all(_name_ok(w) for w in word[1:]):
        if command("/" + text):
            return
    if state["app"] is None:
        # Not a command and nothing open: there is nowhere for a request
        # to go, so say where things start rather than sending it.
        note("nothing open yet - say `/new <name>` to start one, "
             "`/open <name>` for one of yours, or `/copy <app>`")
        return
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
            fg, bg = PAINT[ink[i]]
            grid.set_cells(LOGO_X + i, r, art[i:j], fg, bg)
            i = j
    grid.set_cells(TEXT_X, 1, TITLE[:COLS - TEXT_X], C_INK, C_BG)
    # THE TAGLINE GOES RATHER THAN GETS CUT. On a phone-shaped screen
    # there are 40 columns and the logo has taken 21 of them, so
    # `i can help you write tulip apps!` arrived as `i can help you
    # write tuli` — which does not read as a screen too narrow for a
    # joke, it reads as a program that has lost its footing. The title
    # above says what this is; the tagline is what you can afford to
    # lose, so it draws whole or not at all.
    if dwidth(BLURB) <= COLS - TEXT_X:
        put(TEXT_X, 2, BLURB, C_ORANGE, C_BG)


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
    # The app being worked on, which is what the title of a workbench
    # should say. Until one is chosen it shows the drawer, because that
    # is then the only true thing about where you are.
    right = ("  %s/ " % state["app"]) if state["app"] else "  (nothing open) "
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
        put(CHAT_X, y, text[:CHAT_W], fg, C_BG)
        if mark is not None:
            # the bullet in the tulip's red, the words in ink: a label
            # cannot change colour halfway, but a grid cell can
            put(CHAT_X, y, text[:len(THEM)], mark, C_BG)


def box_pos(i):
    """Where character `i` of the line sits: (column, row).

    The first row is indented past the prompt and the second is not, so
    they hold different amounts — which is the whole reason this is a
    function and not `divmod`. Getting it wrong puts the caret one cell
    off the text on the second line only, which is the sort of thing you
    stare at for a while.

    **None WHEN IT IS OUTSIDE THE BOX**, which the caller has to handle.
    This used to clamp with `min(BOX_ROWS - 1, ...)`, and a clamp is
    exactly wrong here: the row was pinned to the last one while the
    column kept wrapping, so a third row's worth of text was drawn back
    over the second. Reported as "the 3rd line appears on the second
    line overwriting the existing line".
    """
    if i < 0:
        return None
    if i < TEXT_W:
        return BOX_X + 2 + len(PROMPT) + i, R_INPUT
    i -= TEXT_W
    row = 1 + i // INNER
    if row >= BOX_ROWS:
        return None
    return BOX_X + 2 + (i % INNER), R_INPUT + row


def draw_box():
    """The input gadget: a drawn box, not a widget.

    It WRAPS over two rows rather than scrolling sideways. Sideways
    scrolling keeps the caret on screen at the cost of hiding the start
    of the sentence — and re-reading what you wrote before pressing
    Enter is most of what the box is for. Past two rows it does scroll,
    because a box that grows would move the transcript above it every
    time you typed.
    """
    edge = "+" + "-" * (BOX_W - 2) + "+"
    grid.set_cells(BOX_X, R_BOXT, edge, C_DIM, C_BG)
    grid.set_cells(BOX_X, R_BOXB, edge, C_DIM, C_BG)
    for r in range(BOX_ROWS):
        grid.set_cells(0, R_INPUT + r, BLANK, C_INK, C_BG)
        grid.set_cells(BOX_X, R_INPUT + r, "|", C_DIM, C_BG)
        grid.set_cells(BOX_X + BOX_W - 1, R_INPUT + r, "|", C_DIM, C_BG)

    line, cursor = state["line"], state["cursor"]
    # SCROLL BY A WHOLE ROW, and this is what was broken. The old snap
    # read
    #     off = TEXT_W + ((off - TEXT_W) // INNER) * INNER if off > TEXT_W else 0
    # which sends any `off` at or below TEXT_W — every value the first
    # overflow produces — straight back to 0. So the box never scrolled:
    # it kept showing the first two rows while the caret walked off the
    # end, and box_pos' clamp folded that third row back onto the second.
    #
    # The top row always carries the prompt, so it always holds TEXT_W
    # whatever `off` is, and one row of scroll is exactly TEXT_W
    # characters. Stepping a whole row at a time is what stops the text
    # shuffling sideways under the caret as you type.
    off = state["off"]
    while off > 0 and cursor < off:
        off = max(0, off - TEXT_W)
    while cursor - off > ROOM - 1:
        off += TEXT_W
    state["off"] = off

    grid.set_cells(BOX_X + 2, R_INPUT, PROMPT, C_ORANGE, C_BG)
    # ROW BY ROW, from each row's own capacity. The loop this replaces
    # measured `take` against the BORDER column rather than the last
    # text column, so it drew one character too many on every row —
    # into the padding, and one out of step with box_pos, which put the
    # second row's text a cell to the right of where a tap thought it
    # was.
    shown = line[off:off + ROOM]
    at = 0
    for r in range(BOX_ROWS):
        if at >= len(shown):
            break
        cap = TEXT_W if r == 0 else INNER
        x = BOX_X + 2 + (len(PROMPT) if r == 0 else 0)
        grid.set_cells(x, R_INPUT + r, shown[at:at + cap], C_INK, C_BG)
        at += cap
    draw_caret()


def draw_caret():
    """An inverse block, blinking. Its own function because it is the one
    thing on this screen that changes when nothing has happened, and a
    whole redraw twice a second for a cursor would be silly."""
    at = box_pos(state["cursor"] - state["off"])
    if at is None:
        return          # scrolled out; draw_box puts it back in view
    x, row = at
    i = state["cursor"]
    under = state["line"][i] if i < len(state["line"]) else " "
    on = (state["blink"] // 20) % 2 == 0
    if on:
        grid.set_cell(x, row, under, C_BG, C_ORANGE)
    else:
        grid.set_cell(x, row, under, C_INK, C_BG)


# In the order it is worth losing: the last item goes first. `Enter
# send` is the one thing somebody who has never seen this app needs, and
# `/help for more` is what they reach next; the rest are reminders.
#
# WRITTEN AS ITEMS BECAUSE THE SCREEN IS NOT ONE WIDTH ANY MORE. It was
# a single string cut with `LEGEND[:COLS - MARGIN]`, which on a
# 40-column phone screen cut mid-word AND ran under the `[live]` marker
# drawn at the right of the same row — two truncations that read as one
# corrupt line. Now the row takes whole items while they fit in what
# the marker leaves.
LEGEND = ("Enter send", "PgUp/PgDn scroll", "^L clear", "^Q quit",
          "/help for more")
GAP = "   "


def legend_for(room):
    """As much of the legend as fits in `room` columns, whole items only."""
    out = ""
    for item in LEGEND:
        nxt = item if not out else out + GAP + item
        if len(nxt) > room:
            break
        out = nxt
    return out


def draw_status():
    grid.set_cells(0, R_STATUS, BLANK, C_DIM, C_BG)
    tail_w = len("[live]") + len(GAP)
    grid.set_cells(MARGIN, R_STATUS, legend_for(COLS - MARGIN * 2 - tail_w),
                   C_DIM, C_BG)
    # ...and, on the right, whether you are looking at the live end of
    # the transcript. A scrolled-back chat that then says nothing when a
    # reply arrives is a bug report waiting to happen.
    # WORKING, and it has to be visible: a generation takes twenty
    # seconds, and twenty seconds of a screen that looks idle is a
    # screen somebody types into again. The dots move so it reads as
    # waiting rather than as hung.
    if state["busy"] is not None:
        # The dance in the transcript says it is working; this says how to
        # make it stop. A wait with no way out is the thing that makes
        # somebody pull the power.
        grid.set_cells(MARGIN, R_STATUS, "Stop <Esc>  ", C_YELLOW, C_BG)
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
    elif kind == surfer.KEY_ESC:
        # Esc means CANCEL, and only while there is something to cancel.
        # With nothing in flight it does nothing at all -- deliberately:
        # it used to close the whole desktop window from inside surfer's
        # SDL pump, taking the REPL and every other app with it, which is
        # a lot to hang on a key people press to mean "never mind".
        if state["busy"] is not None:
            cancel()
        return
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
        if state["gated"] and R_CHAT <= row < R_CHAT + CHAT_H:
            # The whole message is the button: off to settings' World
            # tab. world_login defers through task.soon, so it is legal
            # right here in the touch handler.
            ui.world_login()
            return
        if R_CHAT <= row < R_CHAT + CHAT_H:
            state["drag"] = (y, state["scroll"])
        elif R_INPUT <= row < R_INPUT + BOX_ROWS:
            # box_pos' inverse: the first row is indented past the
            # prompt and the rest are not, so a tap on the second line
            # would land len(PROMPT) cells out if this used one formula.
            if row == R_INPUT:
                i = col - (BOX_X + 2 + len(PROMPT))
            else:
                i = TEXT_W + (row - R_INPUT - 1) * INNER + (col - BOX_X - 2)
            i += state["off"]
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
class Friend(ui.App):
    def __init__(self, root=None):
        # The drawer has to be known before build() draws the header, and
        # build() runs inside App.__init__ -- so it is set first.
        state["root"] = root or os.getcwd()
        # Several sessions at once, like the terminal tool it is dressed
        # as: `friend` at the prompt with one already up opens another.
        # The bar's second line already carries the folder being worked
        # on (retitle in open_app), which is what tells them apart.
        ui.App.__init__(self, multi=True)

    def build(self):
        global grid
        scr = self.ui
        # one request, however many lines were copied: Enter is "send"
        scr.on_paste = lambda text: " ".join(text.split("\n")).strip()
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        grid = surfer.textgrid(COLS, GROWS, C_INK, C_BG, ui.FONT_MONO)
        grid.x_pos, grid.y_pos = GX, GY
        scr.add(grid)
        grid.on_touch = touch

        state["scr"] = scr
        # THE VOICES, through synth so the numbers are allocated rather than
        # guessed — several apps are alive at once and AMY's are global.
        # Built here and not on first use: a Synth with no patch reserves the
        # number and sends nothing, and doing it mid-wait would put the
        # allocation inside the frame that is supposed to be playing.
        snd = synth.Group("friend")
        m = state["music"]
        m["snd"] = snd
        m["pad"] = snd.Synth(polyphony=3, patch=PATCH_PAD)
        m["beep"] = snd.Synth(polyphony=2, patch=PATCH_BEEP)
        m["stab"] = snd.Synth(polyphony=4, patch=PATCH_STAB)
        self.snd = snd
        # The drawer goes on the second line of the task-bar slot, the way an
        # editor puts its filename there — which tree it is looking at is the
        # only thing about this app that is not on the tin.
        scr.subtitle = state["root"].split("/")[-1] or "/"

        clear()
        say_friend(BANNER[0])
        for line in BANNER[1:]:
            note(line)
        if not _gate_ok():
            gate_show()

        def frame():
            for kind, text, shift, _ctrl in surfer.keys():
                key(kind, text, shift)
            if state["run"]:
                state["run"] = False
                try:
                    run_app(state["app"])
                    state["fixing"] = False      # it ran: a later break is new
                except Exception as e:
                    # An app that will not run is the one thing the server
                    # CANNOT check — it validates that the code parses, is a
                    # UIScreen and imports nothing missing, and a TypeError
                    # from a call with the wrong arguments sails past all of
                    # that. So the machine reads its own traceback and asks
                    # for a fix, with no question to the person watching:
                    # they asked for a working app, and "it broke, shall I
                    # fix it?" is a worse answer than fixing it.
                    note("it did not start: %s: %s" % (type(e).__name__, e))
                    ask_repair(traceback_of(e))
            if state["smoke"]:
                # THE CHECK AFTER A WRITE. Same handling as `/run` and
                # deliberately so — the difference is only that nobody
                # asked for it, so a pass says one line and moves on.
                state["smoke"] = False
                if state["app"] in ui.running:
                    # ALREADY UP, so starting it again would put a
                    # second instance in the task bar to prove what the
                    # first one is proving by standing there.
                    note("it is already open - `/run` restarts it with "
                         "what I just wrote.")
                else:
                    try:
                        smoke(state["app"])
                        state["fixing"] = False
                        # SAY WHAT WAS ACTUALLY CHECKED. This used to
                        # read "...and it starts", which is a promise
                        # the check cannot make — an app that throws on
                        # its fiftieth frame passes it. A check that
                        # overstates what it proved is worse than no
                        # check, because you stop reading the screen.
                        note("...and it ran for %d frames without "
                             "breaking. `/run` to play with it."
                             % SMOKE_FRAMES)
                    except Exception as e:
                        note("it did not start: %s: %s"
                             % (type(e).__name__, e))
                        # THE OTHER WAY OUT, said where it is needed.
                        # ask_repair() below tries once on its own, and
                        # a repair builds on the file that just failed —
                        # which is right when the write was nearly good
                        # and wrong when it replaced something working.
                        # Only offered when there is actually a copy to
                        # go back to.
                        if _has_backup(state["app"]):
                            note("`/revert` puts back what was there "
                                 "before I wrote.")
                        ask_repair(traceback_of(e))
            if state["fixme"] is not None:
                # `fix` at the prompt. The app named is what DIED, which
                # is not necessarily the one open here — somebody may
                # have run it, watched it break, and typed `fix` a
                # session later.
                app, tb = state["fixme"]
                state["fixme"] = None
                _seen()
                if app != state["app"]:
                    open_app(app)
                if state["app"] == app:
                    note("looking at what %s died of..." % app)
                    ask_repair(tb, force=True)
            if state["quit"]:
                state["quit"] = False        # so a restart does not inherit it
                return False                 # the host tears the app down
            music_frame()
            if state["busy"] is not None:
                # a moving thing is the only proof the machine is still ours
                state["sinceq"] += 1
                if state["sinceq"] % DANCE_EVERY == 0:
                    state["beat"] += 1
                    redance()
                if state["sinceq"] % 20 == 0:
                    draw_status()
            if state["dirty"]:
                state["dirty"] = False
                draw_all()
            else:
                # the caret is the only thing that moves on its own
                state["blink"] += 1
                draw_caret()
            return True

        self.run_frame = frame
        # surfer nodes cannot be walked from Python, so say what was drawn.
        self.grid = grid
        self.state = state
        self.submit = submit
        self.layout = lambda: {"cols": COLS, "rows": GROWS, "bar": R_BAR,
                               "chat": (R_CHAT, CHAT_H), "input": R_INPUT,
                               "status": R_STATUS, "width": CHAT_W}
        draw_all()

    def frame(self):
        return self.run_frame()

    # COMING BACK IS WHEN THE NEWS ARRIVES. An app that throws in its own
    # frame is caught by the HOST, printed at the prompt and quit there —
    # friend is backgrounded by then and hears nothing at all. So the
    # first frame after friend is on screen again asks the machine what
    # died while it was away.
    def activate(self):
        crash_notice()
        # THE GATE GOES BOTH WAYS, and it only went one for a long time.
        # Back from settings with the account sorted: say so, by name.
        # Back from settings having signed OUT: gate again — that is the
        # same trip in the other direction and it was silently missing,
        # so friend stayed open for business with no account behind it.
        if state["gated"]:
            if _gate_ok():
                ungate_greet()
        elif not _gate_ok():
            gate_show()
        # A REQUEST STILL IN FLIGHT gets its music back, where it left
        # off. deactivate stopped it because the thing you were waiting
        # for was not on screen — and now it is again, so the same
        # reasoning runs the other way. Reported as exactly this: tab
        # away while friend thinks, tab back, silence.
        if state["busy"] is not None:
            music_start(resume=True)

    # Going to another window stops the wait music, which is the whole
    # reason it is frame-driven: what you are waiting for is not on screen.
    def deactivate(self):
        music_stop()

    def closing(self):
        music_stop()
        self.snd.release()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)

# Kept, so the REPL and a test have something to drive: the app is where
# `state` and `submit` hang.
screen = Friend()
screen.present()
if __name__ == "__main__":
    ui.run_standalone()
