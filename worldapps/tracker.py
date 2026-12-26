"""tracker — four channels of pattern, and all of it is text.

    import tracker

A Soundtracker, on one surfer TEXTGRID. Four columns of note/velocity,
64 rows to a pattern, 8 patterns; each channel is one AMY instrument, so
a column can be a Juno-6 patch, a DX7 patch or a whole drum kit. Type
notes on the keyboard the way a tracker does — `z s x d c v...` is the
lower octave, `q 2 w 3 e...` the one above — press space, and the C
sequencer plays it.

WHY ONE TEXTGRID AND NO WIDGETS. A tracker's screen IS a grid of text:
the reason the format won is that four columns of `C-4 7f` tell you the
whole arrangement at a glance, and no amount of chrome improves on that.
So there is not a knob, button or slider in this app — the panel is
`grid.set_cells` and nothing else, which is also why it costs the node
pool almost nothing (one grid node and a backing rect) no matter how big
the pattern gets.

It is still a TOUCHSCREEN, so the grid takes taps: one on a cell moves
the cursor there, one on the word row along the bottom presses that
"button". Both are arithmetic on the cell size rather than nodes — a
textgrid cannot be hit-tested per cell by surfer, and does not need to
be.

THE LAYOUT IS COMPUTED, NOT WRITTEN DOWN. Everything derives from
`surfer.font(ui.FONT_MONO).cell_w/cell_h`, because the house mono face is
a user PREFERENCE (settings can move it from mono16 to any of the twelve
fixed-width faces) and the
panel wants a bigger face than the desktop does. mono16 gives 102x24 —
19 pattern rows visible — while cordata16x26 gives 64x21, or 8 rows, and
portfolio6x8 gives 170x68, with the channel columns narrowing to suit. A hardcoded column table would have
been wrong on the glass the first time somebody changed the font.

PLAYBACK LIVES IN AMY'S C SEQUENCER, which is not an optimisation but
the only shape that obeys this repo's rule: a music app does not stop
when you switch away from it. A backgrounded app's `frame()` is never
called, so anything scheduling notes from Python would fall silent the
moment you went to the REPL. The whole pattern goes into a `synth.Seq`
and loops in C; `frame()` only moves the playhead on screen.

That has one hard consequence, and it is the design's real constraint:

  A SLOT PER EVENT, AND THERE ARE 256 SLOTS ON THE MACHINE. AMY's
  sequencer's tags are shared by every app on it. This asks for 256 —
  CHANNELS * ROWS, every cell in the pattern, so nothing you can type
  can be dropped — and falls back down a ladder when something got there
  first, the same way the console asks for its scrollback. It used to
  ask for 128 and fill half the grid, because the machine had 256 tags
  in total and gamma9001 alone wants 128; tulip2 asks AMY for 1024 now
  (drivers/amy_p4.c), so a full tracker and a full drum machine fit at
  once. The header says `ev 79/256` at all times and the status line
  complains the moment a note is dropped, because a note you typed that
  does not sound with no explanation is the worst thing a sequencer can
  do.

  A NOTE SOUNDS UNTIL THE NEXT ONE IN ITS CHANNEL, which is what a
  tracker does: each melodic note carries a let-go of whatever the
  channel was holding, in the SAME slot (`Seq.set_many`), so it costs no
  extra tag. It did not at first, and every channel filled to its three
  voices and kept all three sounding for as long as the song ran: 70% of
  the P4's render, which left the screen two frames a second. `1` writes
  an explicit `===` cut when you want the silence. A cut is one event and
  costs one slot like anything else.

REBUILDING THE PATTERN IS ONE REBUILD, not one per keystroke. `Seq.set()`
writes straight through when the block is live, so an edit would send on
every character. Muting the block first puts it in record-only mode;
every `set()` then just builds its wire string, and `unmute()` writes
them back. So an edit while playing costs a wipe and a write and nothing
else — which is what makes typing notes into a running pattern feel like
typing rather than like waiting.

The wipe and the write used to be ONE `send_raw` each and are now one per
event, because a scheduling message owns the rest of its string (see
synth.py's `_schedules`). That is N extra binding calls at 11.8 us each
on the P4X — about a millisecond for a full block, measured — and nothing
more, since the wire strings are still cached. The caching and the
coalescing above are what actually keep a held key from costing a rebuild
a character.

Worth revisiting here specifically: amy 1.2.111 lets ONE tag carry
several messages, and a row is up to four channels firing on one tick.
That is a 4x saving on the slot budget above — four tags per row today,
one if `synth.Seq` grows a way to write a whole row at once.

A CHANNEL IS A `synth.Synth` — AND A DRUM CHANNEL IS A `DrumSynth`.
Patches 0..127 are the Juno-6, 128..255 the DX7 and 384.. the Gamma9001
drum kits. A kit could not live on an allocated number for a long time —
its notes route back through amy's MIDI machinery to pick up the
note->drum table, and that path was capped at the 16 MIDI channels, so
every kit column shared the machine's channel 10 and changing the kit
on one changed it for all. amy passes the synth number through now
(shorepine/amy#1073), and `synth.DrumSynth` holds a kit on this
column's OWN number — stating the kit flags a bare `patch=` load would
lose (see its docstring). So kit columns are independent: kick on one
column and hats on another can hold different kits, and re-kitting one
disturbs nobody.

Melodic channels get 3 voices, which is what lets a note's release ring
on under the one that follows instead of being cut off by it.

STARTING THE TRANSPORT NEVER TOUCHES THE MACHINE'S CLOCK. "Press play,
hear row 0" is the whole contract of a pattern editor, and it used to be
bought with `reset=RESET_TIMEBASE` when nothing else held sequencer
slots — machine-wide, and, worse, a thread race in amy once the clock
has been up a few seconds (see synth.send's docstring). The bar starts
now by PHASE instead: every event is written at
`state["phase"] + row * spd`, the phase taken from `seq_tick()` when
play is pressed, so row 0 fires now on a clock nobody moved and a
gamma9001 running alongside never feels it. The playhead subtracts the
same phase.

KEYS

    z s x d c v g b h n j m , l .   notes, from the current octave
    q 2 w 3 e r 5 t 6 y 7 u i 9 o 0 p   ...and the octave above
    0-9 a-f      velocity, in the two hex digits beside the note
    1            === , a note cut
    del / bksp   clear the cell
    space        play / stop
    enter        pick this channel's instrument
    tab          next channel        arrows/pgup/pgdn/home/end  move
    - =          octave              [ ]   how far the cursor drops
    ; '          tempo               : "   speed (ticks to a row)
    ^K mute this channel   ^F follow the playhead   ^N/^P pattern
    ^S save                ^O load                  ^X clear pattern

SAVING is a Python literal — `eval` on the way back in, `repr` on the
way out — because that is what prefs.py already does with settings and
for the same reason: this machine has an editor and a REPL, so a format
you can open with `edit("song.trk")` and read out loud beats one that
needs a parser. Only the non-empty cells are written, so a sketch is a
few hundred bytes.
"""
import os
import time

import surfer

import fs
import synth
import ui

W, H = ui.W, ui.APP_H

CHANNELS = 4
ROWS = 64                     # rows in a pattern
PATTERNS = 8

# What we ask AMY's sequencer for, and what we will settle for. The
# ladder is the console's scrollback trick — ask for the good number,
# take what there is, say so.
#
# 256 is CHANNELS * ROWS: every cell in the pattern, so nothing you can
# type can be dropped. It used to top out at 128 because the machine only
# had 256 slots in total and gamma9001 wants 128 of them — half a grid was
# the honest share. tulip2 asks AMY for 1024 now (drivers/amy_p4.c), so a
# full tracker and a full drum machine and a tb303 all fit at once, and
# the ladder still steps down rather than failing if something else got
# there first.
SLOT_LADDER = (256, 192, 128, 96, 64)

# AMY runs at 48 PPQ, so 12 ticks is a sixteenth note: the default row.
# `speed` is that number, and it is the tracker knob that turns a
# straight sixteenth into a triplet or a half-time crawl.
SPEED_DEFAULT = 12
SPEED_MIN, SPEED_MAX = 3, 32

POLY = 3                      # voices per melodic channel: enough to let a
                              # note's release ring under the next one
# The banks, as the instrument picker offers them: (title, first, count).
# 256..258 are AMY's odds and ends (a piano, amyboard's default, the MIDI
# drum map) and are deliberately not on the menu — they are not a bank.
KITS = ("TR-808", "TR-909", "Linn 9000", "MR-12", "Tokyo Synthetics",
        "Power", "Percussion")
KIT_BASE = 384
BANKS = (("Juno-6", 0, 128), ("DX7", 128, 128), ("Drums", KIT_BASE, len(KITS)))

try:
    from voices_patches import PATCHES     # generated from amy's patches.h
except ImportError:
    PATCHES = ["patch %d" % i for i in range(256)]


def patch_name(p):
    if 0 <= p < len(PATCHES):
        return PATCHES[p]
    if KIT_BASE <= p < KIT_BASE + len(KITS):
        return "Kit %s" % KITS[p - KIT_BASE]
    return "patch %d" % p


def is_kit(p):
    return p >= KIT_BASE or p == 258


# ------------------------------------------------------------- palette
C_BG = surfer.rgb(9, 11, 18)
C_ROW = surfer.rgb(17, 20, 31)          # an ordinary row
C_BEAT = surfer.rgb(26, 31, 47)         # every fourth: the beat
C_BARROW = surfer.rgb(38, 45, 68)       # every sixteenth: the bar
C_PLAY = surfer.rgb(20, 74, 66)         # the row that is sounding
C_CUR = surfer.rgb(214, 152, 42)        # the field under the cursor
C_CURINK = surfer.rgb(16, 14, 8)
C_NOTE = surfer.rgb(158, 234, 205)
C_VEL = surfer.rgb(126, 176, 240)
C_OFF = surfer.rgb(232, 132, 116)       # the === of a note cut
C_EMPTY = surfer.rgb(52, 60, 80)
C_NUM = surfer.rgb(112, 124, 152)
C_NUMHI = surfer.rgb(196, 208, 236)
C_SEP = surfer.rgb(44, 52, 72)
C_INK = surfer.rgb(226, 231, 242)
C_DIM = surfer.rgb(124, 133, 156)
C_HEAD = surfer.rgb(244, 204, 122)
C_WARN = surfer.rgb(246, 138, 108)
C_MUTE = surfer.rgb(150, 92, 92)
C_BTN = surfer.rgb(30, 36, 52)
C_BTNINK = surfer.rgb(206, 214, 232)
C_SEL = surfer.rgb(52, 92, 148)         # the picker's chosen row

# -------------------------------------------------------------- layout
#
# Everything below is derived from the cell, so the house mono face can
# change under it (settings) and the screen still adds up.
_cell = surfer.font(ui.FONT_MONO)
CW, CH = _cell.cell_w, _cell.cell_h
COLS = W // CW
GROWS = H // CH
GX = (W - COLS * CW) // 2
GY = (H - GROWS * CH) // 2

R_TITLE = 0
R_CHAN = 1
R_RULE = 2
R_FIRST = 3
R_BTN = GROWS - 2
R_STATUS = GROWS - 1
VIS = R_BTN - R_FIRST                   # pattern rows on screen at once

NUMW = 3                                # "00 "
CHW = min(22, (COLS - NUMW) // CHANNELS)
BLOCK = NUMW + CHW * CHANNELS
X0 = max(0, (COLS - BLOCK) // 2)
CELLW = 6                               # "C-4 7f"
CIN = 1 + max(0, (CHW - 1 - CELLW) // 2)
# where the cursor sits inside a cell, and how wide each field is:
# the note name, then the two hex digits of the velocity
FIELD_X = (0, 4, 5)
FIELD_W = (3, 1, 1)
FIELDS = len(FIELD_X)


def chan_x(c):
    return X0 + NUMW + c * CHW


def cell_x(c):
    return chan_x(c) + CIN


# --------------------------------------------------------------- notes
NAMES = ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#",
         "B-")


def note_str(n):
    """60 -> C-4, the octave every tracker and every DAW prints."""
    return "%s%d" % (NAMES[n % 12], n // 12 - 1)


# The two piano rows, Impulse Tracker's own. The lower row stops at `.`
# rather than running on to `;` and `/`: those last two semitones are
# already on the upper row as `e` and `r`, and the punctuation is worth
# more as the tempo keys.
_LOWER = "zsxdcvgbhnjm,l."
_UPPER = "q2w3er5t6y7ui9o0p"
PIANO = {}
for _i, _k in enumerate(_LOWER):
    PIANO[_k] = _i
for _i, _k in enumerate(_UPPER):
    PIANO[_k] = _i + 12

HEXES = "0123456789abcdef"

# --------------------------------------------------------------- sound
snd = synth.Group("tracker")

seq = None
for _n in SLOT_LADDER:
    try:
        seq = snd.Seq(_n)
        break
    except MemoryError:
        continue
if seq is None:
    # Nothing left at all. Allocating zero would be a lie; better to say
    # so and let the app come up as an editor you cannot hear, which is
    # still useful and still saves.
    seq = snd.Seq(0)


class Chan:
    """One column: an instrument, a patch, and a mute flag.

    TWO instruments, in fact, and which one is live depends on the bank
    the patch came from. A melodic patch plays on this channel's own
    allocated synth; a drum kit plays on this channel's own DrumSynth
    (see the header). Both stay ALLOCATED once made — each is this
    column's number for as long as the app is running, and giving one
    back on every trip through the banks would mean a different number
    coming back, for nothing."""

    def __init__(self, patch):
        # patch=None RESERVES the number and sends nothing: amy given
        # voices but no patch complains and builds no oscillators, so
        # num_voices rides out with the first real patch instead.
        self.melodic = snd.Synth(polyphony=POLY)
        self.drums = None                # allocated on first kit
        self.patch = None
        self.muted = False
        self.set_patch(patch)

    def number(self):
        """The AMY synth a note on this channel should be aimed at."""
        if is_kit(self.patch):
            return self.drums.number
        return self.melodic.number

    def _melodic_off(self):
        """All notes off — but only if AMY has ever heard of this synth.

        A Synth built with no patch RESERVES its number and sends
        nothing, which is the right way to hold one until the UI knows
        what it is playing; a channel that starts life as a drum kit
        never configures its melodic synth at all. Sending an all-notes-
        off to a number amy has not been told about prints `synth 20 not
        defined` three times, which is a complaint about us and not
        about the user's patch."""
        if self.melodic.configured:
            # vel=0 with NO NOTE, said here rather than by all_off():
            # a Tulip older than 2026-12-26 sends note=0, vel=0 there.
            # On a synth with several voices amy takes note=0, vel=0 as
            # "forget the notes": it marks every voice free and lets go
            # of none of them, so they ring for ever and no later
            # note-off can find them. Measured, a held chord 2.5 s on:
            # 0.153 after note=0, vel=0 and 0.000 after this.
            self.melodic.send(vel=0)

    def set_patch(self, p):
        """num_voices rides along EVERY time a melodic patch is set.

        `Synth.send` only volunteers it once, which is right for an app
        that picks an instrument and keeps it — but this one swaps banks
        under the user's finger, and a synth coming back from a spell as
        a drum channel has to be told its voices again. The kit is never
        told: its patch string carries its own `iv1`, so DrumSynth asks
        for nothing."""
        was_kit = self.patch is not None and is_kit(self.patch)
        self.patch = p
        if is_kit(p):
            if self.drums is None:
                self.drums = snd.DrumSynth(kit=p)
            else:
                self.drums.set_kit(p)
            self._melodic_off()          # whatever it was holding, let go
        else:
            if was_kit:
                # ...but do NOT silence the kit on the way out: it is
                # this column's own now and keeps its tail; the number
                # stays held for the next trip through the Drums bank.
                pass
            self.melodic.send(patch=p, num_voices=POLY)

    def play(self, note, vel):
        if is_kit(self.patch):
            self.drums.send(note=note, vel=vel / 127.0)
        else:
            self._melodic_off()          # the note before it lets go
            self.melodic.send(note=note, vel=vel / 127.0)

    def all_off(self):
        # Both, always: a channel that has just changed banks may still
        # be holding a note on the one it left.
        self._melodic_off()
        if self.drums is not None:
            self.drums.all_off()


DEFAULT_PATCHES = (31,      # Juno A48 Synth Bass I (unison)
                   4,       # Juno A15 Moving Strings
                   141,     # DX7 SYN-LEAD 1
                   KIT_BASE)  # TR-808

chans = [Chan(p) for p in DEFAULT_PATCHES]

# ---------------------------------------------------------------- state
#
# A pattern is ROWS lists of CHANNELS cells; a cell is None, or
# (note, vel) with note -1 meaning a cut. Patterns are made on demand,
# because eight of them fully built is 512 lists nobody has typed in yet.
state = {
    "patterns": [None] * PATTERNS,
    "pat": 0,
    "row": 0, "chan": 0, "field": 0,
    "top": 0,
    "oct": 4,
    "vel": 0x60,
    "step": 1,                 # how far the cursor drops after a note
    "spd": SPEED_DEFAULT,
    "playing": False,
    "phase": 0,                # absolute tick of row 0 — set by play
    "follow": True,
    "lit": -1,                 # the pattern row drawn as the playhead
    "events": 0, "over": 0,
    "msg": "", "msg_at": 0,
    "mode": "pattern",         # or "pick", or "prompt"
    "pick": None,
    "prompt": None,
    "_next": 0, "_row": 0,     # the silent fallback clock
    "dirty": True,
    "seq_dirty": False,
    "_warn": False,
}


def pattern(i=None):
    i = state["pat"] if i is None else i
    p = state["patterns"][i]
    if p is None:
        p = [[None] * CHANNELS for _ in range(ROWS)]
        state["patterns"][i] = p
    return p


def loop_ticks():
    return ROWS * state["spd"]


def say(msg, warn=False):
    state["msg"] = msg
    state["msg_at"] = time.ticks_ms()
    state["_warn"] = warn
    draw_status()


def dirty():
    state["dirty"] = True


def need_rebuild():
    """Ask for the sequencer to be rewritten, ONCE, before the next draw.

    Rebuilding costs a wire string per event — ~90 us each in C, so ~7 ms
    for a full pattern on the P4X — and a held key delivers several
    events in one frame. Coalescing here means a burst of typing costs
    one rebuild rather than one per character; `frame()` is what
    actually does it. The paths that cannot wait a frame (starting the
    transport, loading a song) call rebuild() directly."""
    state["seq_dirty"] = True


# ------------------------------------------------------------ sequencer
def rebuild():
    """Write the current pattern into AMY's sequencer.

    Muted first and unmuted after, which is the whole performance story:
    a muted Seq records what it is told without sending, so an edit costs
    one wipe and one write however many cells it touched."""
    state["seq_dirty"] = False
    was_playing = state["playing"]
    seq.mute()
    seq.clear_all()
    spd = state["spd"]
    loop = loop_ticks()
    ph = state["phase"]        # row 0 is HERE, not at the machine's bar
    n = over = 0
    pat = pattern()
    for r in range(ROWS):
        line = pat[r]
        for c in range(CHANNELS):
            cell = line[c]
            if cell is None or chans[c].muted:
                continue
            if n >= seq.count:
                over += 1
                continue
            note, vel = cell
            if note < 0:
                # a cut: all notes off on that instrument, which is what
                # a monophonic tracker channel means by ===
                # (no note, for the reason _melodic_off gives; a kit
                # takes note 0, since its notes go by way of MIDI)
                cut = dict(synth=chans[c].number(), vel=0)
                if is_kit(chans[c].patch):
                    cut["note"] = 0
                seq.set(n, tick=ph + r * spd, period=loop, **cut)
            else:
                hit = dict(synth=chans[c].number(), note=note,
                           vel=vel / 127.0)
                if is_kit(chans[c].patch):
                    seq.set(n, tick=ph + r * spd, period=loop, **hit)
                else:
                    # let go of the note before, then play this one
                    seq.set_many(n, [dict(synth=hit["synth"], vel=0), hit],
                                 tick=ph + r * spd, period=loop)
            n += 1
    state["events"] = n
    state["over"] = over
    if was_playing:
        seq.unmute()
    if over:
        say("%d events past the %d-slot budget: not playing"
            % (over, seq.count), True)


def transport(on):
    state["playing"] = bool(on)
    if on:
        # Row 0 goes on the machine's SHARED DOWNBEAT, never
        # RESET_TIMEBASE (a render-thread race in amy — see synth.send's
        # docstring). Alone, downbeat() is "the bar starts now" with two
        # ticks of lead; beside music already playing it adopts that
        # music's anchor, so the song comes in on the shared bar.
        state["phase"] = synth.downbeat()
        rebuild()
        seq.unmute()
        synth.send(sequencer_run=1)      # idempotent; the clock always runs
    else:
        # NEVER sequencer_run=0: that is the machine's clock, and stopping
        # it would stop every other app's pattern too.
        seq.mute()
        for ch in chans:
            ch.all_off()
    state["lit"] = -1
    state["_row"] = 0
    state["_next"] = time.ticks_ms()
    dirty()


def play_row():
    """Which pattern row is sounding, from AMY's own tick where there is
    one and from a wall clock where there is not (the web build has no
    AMY at all, and an app with one code path is the point of synth.py)."""
    if synth.live():
        t = synth.seq_tick() - state["phase"]
        if t < 0:                        # inside play's two-tick lead
            return 0
        return (t % loop_ticks()) // state["spd"]
    now = time.ticks_ms()
    ms = int(60000.0 / max(1.0, synth.tempo()) * state["spd"] / 48.0)
    if time.ticks_diff(now, state["_next"]) >= 0:
        state["_next"] = now + max(1, ms)
        state["_row"] = (state["_row"] + 1) % ROWS
    return state["_row"]


# ---------------------------------------------------------------- draw
def blank(y, bg=C_BG):
    grid.set_cells(0, y, " " * COLS, C_INK, bg)


def row_bg(r):
    if state["playing"] and r == state["lit"]:
        return C_PLAY
    if r % 16 == 0:
        return C_BARROW
    if r % 4 == 0:
        return C_BEAT
    return C_ROW


def cell_text(cell):
    if cell is None:
        return "--- ..", C_EMPTY, C_EMPTY
    note, vel = cell
    if note < 0:
        return "=== ..", C_OFF, C_EMPTY
    return "%s %02x" % (note_str(note), vel), C_NOTE, C_VEL


def draw_row(sr):
    """One screen row of the pattern area; sr is 0..VIS-1."""
    y = R_FIRST + sr
    r = state["top"] + sr
    if r >= ROWS:
        blank(y)
        return
    bg = row_bg(r)
    blank(y, bg)
    grid.set_cells(X0, y, "%02d " % r,
                   C_NUMHI if r % 4 == 0 else C_NUM, bg)
    for c in range(CHANNELS):
        grid.set_cells(chan_x(c), y, "|", C_SEP, bg)
        text, nfg, vfg = cell_text(pattern()[r][c])
        cx = cell_x(c)
        if chans[c].muted:
            nfg = vfg = C_MUTE
        grid.set_cells(cx, y, text[:3], nfg, bg)
        grid.set_cells(cx + 4, y, text[4:6], vfg, bg)
        if r == state["row"] and c == state["chan"]:
            f = state["field"]
            grid.set_cells(cx + FIELD_X[f], y,
                           text[FIELD_X[f]:FIELD_X[f] + FIELD_W[f]],
                           C_CURINK, C_CUR)


def draw_pattern():
    for sr in range(VIS):
        draw_row(sr)


def draw_title():
    blank(R_TITLE)
    left = "tracker  pat %d/%d  bpm %3d  spd %2d  oct %d  stp %d  ev %d/%d" % (
        state["pat"] + 1, PATTERNS, int(synth.tempo()), state["spd"],
        state["oct"], state["step"], state["events"], seq.count)
    grid.set_cells(X0, R_TITLE, left[:COLS - X0], C_INK, C_BG)
    tag = " PLAY " if state["playing"] else " STOP "
    if state["follow"] and state["playing"]:
        tag = " PLAY>"
    x = X0 + BLOCK - len(tag)
    if x > X0 + len(left) + 1:
        grid.set_cells(x, R_TITLE, tag, C_CURINK if state["playing"] else C_DIM,
                       C_PLAY if state["playing"] else C_BG)


def draw_chans():
    blank(R_CHAN)
    for c in range(CHANNELS):
        ch = chans[c]
        grid.set_cells(chan_x(c), R_CHAN, "|", C_SEP, C_BG)
        head = "%d%s %s" % (c + 1, "-" if ch.muted else ":", patch_name(ch.patch))
        fg = C_MUTE if ch.muted else (C_HEAD if c == state["chan"] else C_DIM)
        grid.set_cells(chan_x(c) + 1, R_CHAN, head[:CHW - 1], fg, C_BG)


def draw_rule():
    blank(R_RULE)
    grid.set_cells(X0, R_RULE, "-" * BLOCK, C_SEP, C_BG)
    for c in range(CHANNELS):
        grid.set_cells(chan_x(c), R_RULE, "+", C_SEP, C_BG)


# The word row along the bottom. Laid out left to right and clipped to
# what fits, so a wider mono face loses the tail rather than wrapping it
# somewhere surprising — and `_btn_hits` records what was actually drawn,
# which is the only honest thing to hit-test against.
BUTTONS = (("play", "play"), ("stop", "stop"), ("inst", "inst"),
           ("mute", "mute"), ("<pat", "prev"), ("pat>", "next"),
           ("bpm-", "bpmdn"), ("bpm+", "bpmup"), ("save", "save"),
           ("load", "load"), ("clr", "clear"), ("all notes off", "panic"))
_btn_hits = []


def draw_buttons():
    blank(R_BTN)
    del _btn_hits[:]
    x = X0
    for label, action in BUTTONS:
        w = len(label) + 2
        if x + w > X0 + BLOCK:
            break
        grid.set_cells(x, R_BTN, " %s " % label, C_BTNINK, C_BTN)
        _btn_hits.append((x, x + w, action))
        x += w + 1


LEGEND = ("space play  enter inst  1 cut  del clear  tab chan  "
          "- = oct  [ ] step  ; ' bpm  ^K mute  ^S save")


def draw_status():
    blank(R_STATUS)
    msg = state["msg"]
    if msg and time.ticks_diff(time.ticks_ms(), state["msg_at"]) < 4000:
        grid.set_cells(X0, R_STATUS, msg[:COLS - X0],
                       C_WARN if state.get("_warn") else C_HEAD, C_BG)
        return
    state["msg"] = ""
    grid.set_cells(X0, R_STATUS, LEGEND[:COLS - X0], C_DIM, C_BG)


def draw_all():
    if state["mode"] == "pick":
        draw_picker()
        return
    draw_title()
    draw_chans()
    draw_rule()
    draw_pattern()
    draw_buttons()
    draw_status()


# --------------------------------------------------------- the picker
#
# The instrument list, drawn into the SAME grid — an app that is all text
# does not get to grow a dialog box. It is modal, and while it is up the
# highlighted patch is applied to the channel as you move, so a piano key
# auditions it. Cancel puts back the one that was there.
def picker_open():
    c = state["chan"]
    p = chans[c].patch
    bank = 0
    for i, (_t, first, count) in enumerate(BANKS):
        if first <= p < first + count:
            bank = i
    state["pick"] = {"chan": c, "bank": bank, "sel": p, "was": p, "top": 0}
    state["mode"] = "pick"
    picker_scroll()
    dirty()


def picker_bank():
    return BANKS[state["pick"]["bank"]]


def picker_scroll():
    pk = state["pick"]
    _t, first, count = picker_bank()
    i = pk["sel"] - first
    if i < 0 or i >= count:
        i = 0
        pk["sel"] = first
    pk["top"] = max(0, min(i - VIS // 2, max(0, count - VIS)))


def picker_apply():
    pk = state["pick"]
    chans[pk["chan"]].set_patch(pk["sel"])


def picker_close(keep):
    pk = state["pick"]
    if not keep:
        chans[pk["chan"]].set_patch(pk["was"])
    else:
        # Every kit column holds its OWN DrumSynth now, so there is no
        # "second column joins the first" to explain: the picker does
        # exactly what it looks like it does.
        say("channel %d: %s" % (pk["chan"] + 1, patch_name(pk["sel"])))
    state["pick"] = None
    state["mode"] = "pattern"
    dirty()


def picker_move(by):
    pk = state["pick"]
    _t, first, count = picker_bank()
    i = max(0, min(pk["sel"] - first + by, count - 1))
    pk["sel"] = first + i
    picker_scroll()
    picker_apply()
    dirty()


def picker_set_bank(b):
    pk = state["pick"]
    pk["bank"] = b % len(BANKS)
    pk["sel"] = BANKS[pk["bank"]][1]
    picker_scroll()
    picker_apply()
    dirty()


def draw_picker():
    pk = state["pick"]
    title, first, count = picker_bank()
    blank(R_TITLE)
    grid.set_cells(X0, R_TITLE,
                   ("instrument for channel %d" % (pk["chan"] + 1))[:COLS - X0],
                   C_HEAD, C_BG)
    blank(R_CHAN)
    x = X0
    for i, (name, _f, _c) in enumerate(BANKS):
        on = i == pk["bank"]
        grid.set_cells(x, R_CHAN, " %s " % name, C_CURINK if on else C_DIM,
                       C_CUR if on else C_BTN)
        x += len(name) + 3
    blank(R_RULE)
    grid.set_cells(X0, R_RULE, "-" * BLOCK, C_SEP, C_BG)
    for sr in range(VIS):
        y = R_FIRST + sr
        i = pk["top"] + sr
        if i >= count:
            blank(y)
            continue
        p = first + i
        on = p == pk["sel"]
        bg = C_SEL if on else C_BG
        blank(y, bg)
        grid.set_cells(X0, y, "%3d  %s" % (p, patch_name(p)[:COLS - X0 - 6]),
                       C_INK if on else C_DIM, bg)
    blank(R_BTN)
    del _btn_hits[:]
    x = X0
    for label, action in (("set", "pickok"), ("cancel", "pickno"),
                          ("bank", "pickbank")):
        grid.set_cells(x, R_BTN, " %s " % label, C_BTNINK, C_BTN)
        _btn_hits.append((x, x + len(label) + 2, action))
        x += len(label) + 3
    blank(R_STATUS)
    grid.set_cells(X0, R_STATUS,
                   "up/down pick   tab bank   enter set   ^Q cancel"[:COLS - X0],
                   C_DIM, C_BG)


# ------------------------------------------------------------- editing
def clamp_cursor():
    state["row"] %= ROWS
    state["chan"] = max(0, min(state["chan"], CHANNELS - 1))
    state["field"] = max(0, min(state["field"], FIELDS - 1))
    state["top"] = max(0, min(state["row"] - VIS // 2, max(0, ROWS - VIS)))


def follow(r):
    """The playhead has reached row r: bring the cursor and the view.

    THE VIEW TURNS A PAGE, it does not scroll. It kept the playhead in
    the middle, which moves every line on the screen at every row: a
    whole repaint eight times a second, 50 ms of drawing and 50 more of
    composing on the P4, for a change of two rows."""
    state["row"] = r
    if not state["top"] <= r < state["top"] + VIS:
        state["top"] = max(0, min(r, ROWS - VIS))
        dirty()


def move_row(by):
    state["row"] = (state["row"] + by) % ROWS
    clamp_cursor()
    dirty()


def move_field(by):
    f = state["field"] + by
    c = state["chan"]
    while f < 0:
        c -= 1
        f += FIELDS
    while f >= FIELDS:
        c += 1
        f -= FIELDS
    if c < 0:
        c, f = 0, 0
    if c >= CHANNELS:
        c, f = CHANNELS - 1, FIELDS - 1
    state["chan"], state["field"] = c, f
    dirty()


def move_chan(by):
    state["chan"] = (state["chan"] + by) % CHANNELS
    state["field"] = 0
    dirty()


def cell():
    return pattern()[state["row"]][state["chan"]]


def set_cell(v):
    pattern()[state["row"]][state["chan"]] = v
    need_rebuild()
    dirty()


def advance():
    if state["step"]:
        state["row"] = (state["row"] + state["step"]) % ROWS
        clamp_cursor()


def put_note(semi):
    n = (state["oct"] + 1) * 12 + semi
    if n < 0 or n > 127:
        say("note %d is off the keyboard" % n, True)
        return
    set_cell((n, state["vel"]))
    chans[state["chan"]].play(n, state["vel"])
    advance()
    dirty()


def put_cut():
    set_cell((-1, 0))
    advance()
    dirty()


def put_hex(d):
    c = cell()
    if c is None or c[0] < 0:
        say("no note here to give a velocity to", True)
        return
    note, vel = c
    if state["field"] == 1:
        vel = (d << 4) | (vel & 0x0f)
    else:
        vel = (vel & 0xf0) | d
    vel = min(127, vel)
    set_cell((note, vel))
    state["vel"] = vel
    dirty()


def clear_cell():
    set_cell(None)
    advance()
    dirty()


def set_pattern(i):
    state["pat"] = i % PATTERNS
    state["lit"] = -1
    need_rebuild()
    dirty()


def all_notes_off():
    """Let go of every note on every channel, right now. The transport
    is left alone: a song that is playing carries on from its next note,
    and the notes it was holding are gone."""
    for ch in chans:
        ch.all_off()
    say("all notes off")


def toggle_mute():
    ch = chans[state["chan"]]
    ch.muted = not ch.muted
    if ch.muted:
        ch.all_off()
    need_rebuild()
    say("channel %d %s" % (state["chan"] + 1, "muted" if ch.muted else "on"))
    dirty()


def nudge_tempo(by):
    synth.tempo(max(40.0, min(240.0, synth.tempo() + by)))
    dirty()


def nudge_speed(by):
    state["spd"] = max(SPEED_MIN, min(SPEED_MAX, state["spd"] + by))
    need_rebuild()
    dirty()


def clear_pattern():
    state["patterns"][state["pat"]] = None
    state["row"] = 0
    clamp_cursor()
    need_rebuild()
    say("pattern %d cleared" % (state["pat"] + 1))
    dirty()


# ---------------------------------------------------------- save / load
#
# A Python literal, because this machine has an editor: `edit("song.trk")`
# opens a song and you can read it. Only non-empty cells are written.
def song_dict():
    pats = []
    for i in range(PATTERNS):
        p = state["patterns"][i]
        evs = []
        if p is not None:
            for r in range(ROWS):
                for c in range(CHANNELS):
                    v = p[r][c]
                    if v is not None:
                        evs.append((r, c, v[0], v[1]))
        pats.append(evs)
    return {"tracker": 1, "bpm": int(synth.tempo()), "spd": state["spd"],
            "patches": [ch.patch for ch in chans],
            "mutes": [ch.muted for ch in chans],
            "patterns": pats}


def save_song(name):
    if not name:
        return
    if name.find(".") < 0:
        name += ".trk"
    try:
        f = open(name, "w")
        try:
            f.write(repr(song_dict()))
        finally:
            f.close()
    except OSError as e:
        say("could not write %s: %s" % (name, e), True)
        return
    fs.sync()                    # web: the write only reaches IndexedDB here
    say("saved %s" % name)


def load_song(name):
    if not name:
        return
    if name.find(".") < 0:
        name += ".trk"
    try:
        f = open(name)
        try:
            d = eval(f.read())
        finally:
            f.close()
    except (OSError, ValueError, SyntaxError) as e:
        say("could not read %s: %s" % (name, e), True)
        return
    if not isinstance(d, dict) or "patterns" not in d:
        say("%s is not a tracker song" % name, True)
        return
    was_playing = state["playing"]
    if was_playing:
        transport(False)
    for i, evs in enumerate(d["patterns"][:PATTERNS]):
        if not evs:
            state["patterns"][i] = None
            continue
        p = [[None] * CHANNELS for _ in range(ROWS)]
        for r, c, n, v in evs:
            if 0 <= r < ROWS and 0 <= c < CHANNELS:
                p[r][c] = (n, v)
        state["patterns"][i] = p
    for i, p in enumerate(d.get("patches", [])[:CHANNELS]):
        chans[i].set_patch(p)
    for i, m in enumerate(d.get("mutes", [])[:CHANNELS]):
        chans[i].muted = bool(m)
    state["spd"] = max(SPEED_MIN, min(SPEED_MAX, d.get("spd", SPEED_DEFAULT)))
    synth.tempo(float(d.get("bpm", 120)))
    state["pat"] = 0
    state["row"] = 0
    clamp_cursor()
    rebuild()
    if was_playing:
        transport(True)
    say("loaded %s" % name)
    dirty()


def songs_here():
    try:
        return [n for n in os.listdir(".") if n.endswith(".trk")]
    except OSError:
        return []


def ask(label, text, on_ok):
    state["prompt"] = {"label": label, "text": text, "ok": on_ok}
    state["mode"] = "prompt"
    dirty()


def prompt_close(commit):
    p = state["prompt"]
    state["prompt"] = None
    state["mode"] = "pattern"
    if commit and p is not None:
        p["ok"](p["text"])
    dirty()


def draw_prompt():
    p = state["prompt"]
    blank(R_STATUS)
    line = "%s: %s_" % (p["label"], p["text"])
    grid.set_cells(X0, R_STATUS, line[:COLS - X0], C_HEAD, C_BG)


# ---------------------------------------------------------------- keys
def key_pattern(kind, txt, shift):
    if kind == surfer.KEY_UP:
        move_row(-1)
    elif kind == surfer.KEY_DOWN:
        move_row(1)
    elif kind == surfer.KEY_LEFT:
        move_field(-1)
    elif kind == surfer.KEY_RIGHT:
        move_field(1)
    elif kind == surfer.KEY_PGUP:
        move_row(-16)
    elif kind == surfer.KEY_PGDN:
        move_row(16)
    elif kind == surfer.KEY_HOME:
        state["row"] = 0
        clamp_cursor()
        dirty()
    elif kind == surfer.KEY_END:
        state["row"] = ROWS - 1
        clamp_cursor()
        dirty()
    elif kind in (surfer.KEY_BACKSPACE, surfer.KEY_DELETE):
        clear_cell()
    elif kind == surfer.KEY_ENTER:
        picker_open()
    elif kind == surfer.KEY_TEXT:
        key_text(txt, shift)


def key_text(t, shift):
    if not t:
        return
    if t == " ":
        transport(not state["playing"])
        return
    if t == "\t":
        move_chan(-1 if shift else 1)
        return
    if t == "\x0b":                      # ^K
        toggle_mute()
        return
    if t == "\x06":                      # ^F
        state["follow"] = not state["follow"]
        say("follow %s" % ("on" if state["follow"] else "off"))
        dirty()
        return
    if t == "\x0e":                      # ^N
        set_pattern(state["pat"] + 1)
        return
    if t == "\x10":                      # ^P
        set_pattern(state["pat"] - 1)
        return
    if t == "\x13":                      # ^S
        ask("save as", "song.trk", save_song)
        return
    if t == "\x0f":                      # ^O
        here = songs_here()
        ask("load%s" % ("  (%s)" % " ".join(here[:6]) if here else ""),
            here[0] if here else "song.trk", load_song)
        return
    if t == "\x18":                      # ^X
        ask("clear pattern %d? type yes" % (state["pat"] + 1), "",
            lambda s: clear_pattern() if s.lower() == "yes" else None)
        return
    if t == "-":
        state["oct"] = max(0, state["oct"] - 1)
        dirty()
        return
    if t == "=":
        state["oct"] = min(8, state["oct"] + 1)
        dirty()
        return
    if t == "[":
        state["step"] = max(0, state["step"] - 1)
        dirty()
        return
    if t == "]":
        state["step"] = min(16, state["step"] + 1)
        dirty()
        return
    if t == ";":
        nudge_tempo(-2)
        return
    if t == "'":
        nudge_tempo(2)
        return
    if t == ":":
        nudge_speed(-1)
        return
    if t == '"':
        nudge_speed(1)
        return
    # ...and only now the two typing rows. Which one a character belongs
    # to depends on WHICH FIELD the cursor is in — `d` is a note in the
    # note column and the hex digit 13 in a velocity column, and `1` is a
    # note cut in one and the digit 1 in the other. That overloading is
    # exactly how a tracker keyboard has always worked, and it is why
    # this test has to come after every command key and not before.
    low = t.lower()
    if state["field"] == 0:
        if low == "1":
            put_cut()
        elif low in PIANO:
            put_note(PIANO[low])
    else:
        i = HEXES.find(low)
        if i >= 0:
            put_hex(i)


def key_pick(kind, txt, _shift):
    if kind == surfer.KEY_UP:
        picker_move(-1)
    elif kind == surfer.KEY_DOWN:
        picker_move(1)
    elif kind == surfer.KEY_PGUP:
        picker_move(-VIS)
    elif kind == surfer.KEY_PGDN:
        picker_move(VIS)
    elif kind == surfer.KEY_HOME:
        picker_move(-9999)
    elif kind == surfer.KEY_END:
        picker_move(9999)
    elif kind == surfer.KEY_ENTER:
        picker_close(True)
    elif kind == surfer.KEY_TEXT:
        if txt == "\t":
            picker_set_bank(state["pick"]["bank"] + 1)
        elif txt == ui.QUIT_KEY:
            picker_close(False)
        elif txt and txt.lower() in PIANO:
            # audition the highlighted patch, which is why it is applied
            # as you move rather than only on the way out
            n = (state["oct"] + 1) * 12 + PIANO[txt.lower()]
            if 0 <= n < 128:
                chans[state["pick"]["chan"]].play(n, state["vel"])


def key_prompt(kind, txt, _shift):
    p = state["prompt"]
    if kind == surfer.KEY_ENTER:
        prompt_close(True)
    elif kind == surfer.KEY_BACKSPACE:
        p["text"] = p["text"][:-1]
        dirty()
    elif kind == surfer.KEY_TEXT and txt:
        if txt == ui.QUIT_KEY:
            prompt_close(False)
        elif " " <= txt <= "~":
            p["text"] += txt
            dirty()


def keys():
    mode = state["mode"]
    for kind, txt, shift, _ctrl in surfer.keys():
        if mode == "pick":
            key_pick(kind, txt, shift)
        elif mode == "prompt":
            key_prompt(kind, txt, shift)
        else:
            key_pattern(kind, txt, shift)
        mode = state["mode"]


# --------------------------------------------------------------- touch
def press(action):
    if action == "play":
        transport(True)
    elif action == "stop":
        transport(False)
    elif action == "inst":
        picker_open()
    elif action == "mute":
        toggle_mute()
    elif action == "panic":
        all_notes_off()
    elif action == "prev":
        set_pattern(state["pat"] - 1)
    elif action == "next":
        set_pattern(state["pat"] + 1)
    elif action == "bpmdn":
        nudge_tempo(-2)
    elif action == "bpmup":
        nudge_tempo(2)
    elif action == "save":
        ask("save as", "song.trk", save_song)
    elif action == "load":
        here = songs_here()
        ask("load", here[0] if here else "song.trk", load_song)
    elif action == "clear":
        ask("clear pattern %d? type yes" % (state["pat"] + 1), "",
            lambda s: clear_pattern() if s.lower() == "yes" else None)
    elif action == "pickok":
        picker_close(True)
    elif action == "pickno":
        picker_close(False)
    elif action == "pickbank":
        picker_set_bank(state["pick"]["bank"] + 1)


def touch(phase, x, y):
    """A tap on the grid. Cells and buttons are ARITHMETIC on the cell
    size — surfer cannot hit-test a textgrid per cell, and a machine that
    may have no keyboard plugged in still has to be able to drive this."""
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
    if state["mode"] != "pattern":
        if state["mode"] == "pick" and R_FIRST <= row < R_FIRST + VIS:
            pk = state["pick"]
            _t, first, count = picker_bank()
            i = pk["top"] + (row - R_FIRST)
            if i < count:
                pk["sel"] = first + i
                picker_apply()
                dirty()
        return
    if R_FIRST <= row < R_FIRST + VIS:
        r = state["top"] + (row - R_FIRST)
        if r >= ROWS:
            return
        state["row"] = r
        for c in range(CHANNELS):
            cx = cell_x(c)
            if cx - CIN <= col < cx - CIN + CHW:
                state["chan"] = c
                state["field"] = 0
                for f in range(FIELDS):
                    if cx + FIELD_X[f] <= col < cx + FIELD_X[f] + FIELD_W[f]:
                        state["field"] = f
        clamp_cursor()
        dirty()
    elif row == R_CHAN:
        for c in range(CHANNELS):
            if chan_x(c) <= col < chan_x(c) + CHW:
                state["chan"] = c
                picker_open()
                return


# ------------------------------------------------------------ the demo
#
# A starter tune, so the machine plays something the moment you press
# space rather than being an empty grid with a manual. Four bars of A
# minor: a 16-row drum motif repeated, a bass under it, one held string
# note a bar, and a lead that arrives in the second half.
_DRUMS = ((0, 36, 110), (2, 42, 60), (4, 38, 100), (6, 42, 60),
          (8, 36, 110), (10, 42, 60), (11, 36, 80), (12, 38, 100),
          (14, 42, 60))
_BASS = ((0, 0, 100), (3, 0, 70), (6, 12, 70), (8, 0, 100),
         (11, 0, 70), (14, 7, 70))
_ROOTS = (45, 45, 41, 43)          # A A F G
_LEAD = ((32, 69, 90), (34, 72, 80), (36, 71, 80), (38, 69, 80),
         (40, 67, 90), (44, 69, 80), (48, 72, 90), (50, 71, 80),
         (52, 69, 80), (56, 64, 90), (60, 67, 80))


def load_demo():
    p = pattern(0)
    for bar in range(4):
        base = bar * 16
        root = _ROOTS[bar]
        for r, n, v in _DRUMS:
            p[base + r][3] = (n, v)
        for r, interval, v in _BASS:
            p[base + r][0] = (root + interval, v)
        p[base][1] = (root + 24, 64)
        p[base + 8][1] = (root + 31, 58)
    for r, n, v in _LEAD:
        p[r][2] = (n, v)


# ---------------------------------------------------------------- app
class Tracker(ui.App):
    def build(self):
        global grid
        scr = self.ui
        scr.add(surfer.rect(0, 0, W, H, C_BG))
        grid = surfer.textgrid(COLS, GROWS, C_INK, C_BG, ui.FONT_MONO)
        grid.x_pos, grid.y_pos = GX, GY
        scr.add(grid)
        grid.on_touch = touch

        load_demo()
        synth.tempo(120.0)
        rebuild()
        if seq.count < SLOT_LADDER[0]:
            say("only %d sequencer slots were free" % seq.count, True)

        def frame():
            keys()
            if state["seq_dirty"]:
                rebuild()
            if state["playing"]:
                r = play_row()
                if r != state["lit"]:
                    old = state["lit"]
                    state["lit"] = r
                    # The playhead is tracked whatever is on screen, so
                    # closing the picker does not leave the highlight a row
                    # behind — but it is only DRAWN over the pattern.
                    if state["mode"] == "pattern":
                        if state["follow"]:
                            follow(r)
                        if not state["dirty"]:
                            # Only the two rows whose background changed, not
                            # the screen: a full repaint eight times a second
                            # is a cost a playhead has no business having.
                            for rr in (old, r):
                                if 0 <= rr - state["top"] < VIS:
                                    draw_row(rr - state["top"])
            if state["dirty"]:
                state["dirty"] = False
                draw_all()
            elif state["msg"] and time.ticks_diff(time.ticks_ms(),
                                                  state["msg_at"]) >= 4000:
                draw_status()
            if state["mode"] == "prompt":
                draw_prompt()
            return True

        def wake():
            # The pattern is in C and never stopped, so there is nothing to
            # restart. Tempo goes the other way round: ADOPT what the machine
            # is on, or switching windows would drag every other app's clock.
            dirty()

        def sleep():
            # A music box keeps playing while you are elsewhere — that is the
            # whole point of several apps at once. Only a note played by HAND
            # is stopped, because no sequencer is coming along to retrigger
            # it and it would drone until you came back.
            #
            # The `live` test is not defensive padding: UIScreen runs the
            # QUIT hook BEFORE deactivate (it has to — a refused quit must
            # not leave the app hidden), so on the way out this runs after
            # `bye` has already handed the synths back, and `all_off` on a
            # released Synth raises. Found by make test-tracker, on the very
            # last line of it.
            if state["playing"]:
                return
            for ch in chans:
                if ch.melodic.live:
                    ch.all_off()

        def bye():
            # Quit means silence AND the numbers back: release() sends all
            # notes off, num_voices=0 and wipes the sequencer block.
            snd.release()
            synth.send(sequencer_run=1)      # the machine's clock stays running

        self.run_frame = frame
        self.wake = wake
        self.sleep = sleep
        self.bye = bye
        # ^Q is the only Cancel a modal here has (Esc closes the surfer
        # window, and ^C is tulip's interrupt), so hold it while one is
        # up -- the same bargain the editor strikes with its prompts.
        scr.holds_quit_key = lambda: state["mode"] != "pattern"

        # surfer nodes cannot be walked from Python, so say what was
        # drawn -- the answer taskbar.layout() gives to the same problem.
        self.grid = grid
        self.state = state
        self.chans = chans
        self.seq = seq
        self.buttons = _btn_hits

        draw_all()

    def frame(self):
        return self.run_frame()

    def activate(self):
        self.wake()

    def deactivate(self):
        self.sleep()

    def closing(self):
        self.bye()


grid = None

if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
# Kept, so the REPL and `make test-tracker` have something to drive: the
# app is where `state`, `buttons` and the channel list hang, and surfer
# nodes cannot be walked from Python.
screen = Tracker()
screen.present()
if __name__ == "__main__":
    ui.run_standalone()
