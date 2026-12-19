# pattern — a four-voice piano-roll pattern sequencer. gamma9001's
# sibling: the same transport, the same two pages (patterns 1..16 + the
# FX rack), the same C-sequencer audio path — but where gamma's grid is
# eight drum rows of taps, this is a PIANO ROLL you draw on: 64 steps
# (4 bars of 1/16th notes) and a drag along a key line makes a note. A
# note is a note-on at its start and a note-off at its end; a tap is a
# single 16th.
#
# THE VIEW IS A WINDOW, panned on both axes and ZOOMED on both axes.
# Zoom snaps to level tables whose entries divide the canvas exactly
# (ZX_LEVELS x ZY_LEVELS), so there is never a partial cell: x runs 16
# steps on screen up to all 64, y runs 6 rows up to 66 of the C1..C8
# range (MIDI 24..108). At the small end the cells are under any touch
# floor — accepted for now; the pinch is how you got there and how you
# get back.
#
# ROLL INPUT IS POLLED, NOT DISPATCHED — pixie's architecture, for
# pixie's reason: `on_touch` hands an app ONE stream with no contact
# id, and a pinch is two fingers. `gest()` takes the CONTACT LIST
# (testable — a function of a list is a function a test can hand a
# list), owns a contact by its FIRST sample (one that starts on the
# minimap or the top bar never draws), runs the one-finger tool machine
# on transitions it derives itself, and reads two fingers as a pinch:
# per-axis spread against the spread at anchor picks the zoom level,
# the grid point under the centre stays under it, and a second finger
# CANCELS an uncommitted stroke rather than drawing with it. A pinch
# cannot happen on the desktop (surfer's SDL hal feeds touches() from
# DIRECT devices only), so the WHEEL is the laptop's pinch — a notch
# zooms both axes about the pointer — and +/-/0 at the keyboard zoom
# about the centre.
#
# Three tools on a rounded PILL floating bottom-right of the roll
# (move / pen / trash, icons, two dividers): move drags the window, pen
# draws, trash deletes. The pill is drawn INTO the roll's canvas rather
# than floated as an alpha sprite — img.fill carries no alpha — and the
# polled machine routes its taps first. The key gutter is IN THE CANVAS
# too (the row count changes with zoom, and a node per row would churn
# the pool); eight label nodes mark the Cs and hide below 12px rows. A
# MINIMAP in the top right, wearing a light purple ring so it reads as
# a control, shows all 4 bars over the whole pitch range (2px a step,
# 1px a semitone — C1..C8 maps exactly) with a white rect for the
# window; dragging it centres the view.
#
# Four VOICES, each a bright colour and an AMY patch (Juno 0..127,
# DX7 128..255), each a synth.Synth allocated through synth.py — the
# numbers are nobody's to pick. The whole pattern rides AMY's C
# sequencer at ONE SLOT PER STEP: every voice hitting a tick, note-offs
# included, is set_many() payload on that step's tag, so a full pattern
# costs 64 of the machine's 1024 slots and zero per-frame Python.
# WHERE VOICES SHARE A CELL the row's lane SPLITS into up to four
# colours side by side; a note's start cell wears a 2px dark onset
# mark. The pen resizes only the SELECTED voice's notes, so drawing
# yellow onto a red cell adds the yellow instead of grabbing the red.
#
# The roll is ONE IMAGE and one sprite: notes, grid, gutter, pill and
# all are img.fill()s redrawn at EDIT/PAN/ZOOM rate, never at frame
# rate, and the playhead is a separate 2px rect that moves. Slides off
# the key line are still deliberately not here.
import os
import time

import surfer

import beatexport
import synth
import ui
import patches as patchlib

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG

NUM_STEPS = 64               # 4 bars of 1/16th notes
NUM_PATTERNS = 16
NUM_VOICES = 4
TICK = 12                    # 48 PPQ -> a 16th is 12 ticks
LOOP = NUM_STEPS * TICK

# ---- roll geometry. The canvas is fixed; the CELLS zoom. Every level
# divides its axis exactly, so the window always holds whole cells.
NOTE_MIN = 24                # C1
NOTE_MAX = 108               # C8
ROLL_Y = F(140)              # the top quarter above is the voice strip
ROLL_H = F(396) // 12 * 12   # 396; scaled, a height with divisors
KEY_W = F(64)                # the piano-key gutter on the left
GW = W - KEY_W               # 960 of grid
ZX_LEVELS = (15, 16, 20, 24, 30, 32, 40, 48, 60)   # divisors of 960
ZY_LEVELS = (6, 9, 12, 18, 22, 33, 44, 66)         # divisors of 396
if ui.FIT != 1.0:
    # Off the 1024 design GW is no multiple of 960, so x takes the
    # scaled levels, the smallest one showing all 64 steps -- the last
    # column may then be a partial cell, which draw_roll knows -- and y
    # snaps each scaled level to the nearest divisor of the roll's
    # height, so rows stay whole
    ZX_LEVELS = tuple(sorted({max(F(z), -(-GW // NUM_STEPS))
                              for z in ZX_LEVELS}))
    _divs = [d for d in range(4, ROLL_H + 1) if ROLL_H % d == 0]
    ZY_LEVELS = tuple(sorted({
        min(_divs, key=lambda d, t=z * ui.FIT: (abs(d - t), -d))
        for z in ZY_LEVELS}))
ZX_DEF = min(ZX_LEVELS, key=lambda z: abs(z - 30 * ui.FIT))  # 32 steps
ZY_DEF = min(ZY_LEVELS, key=lambda z: abs(z - 33 * ui.FIT))  # 12 rows

# the tool pill, in CANVAS coordinates (it is drawn into the image)
TOOLS = ("move", "pen", "trash")
PILL_W = F(168)
PILL_H = F(44)
PILL_X = W - PILL_W - F(12)
PILL_Y = ROLL_H - PILL_H - F(12)

# ---- CONTROL MODE: a one-segment pill (bar-graph icon) left of the
# tools. Selected, the roll's bottom half becomes a per-tick control
# lane — a full-height bar graph, 0..127, for the SELECTED VOICE's
# selected parameter. Zoom is horizontal-only down there (the value
# axis is always the full half), the same pen draws, the same trash
# deletes, and the hand pans both halves at once. A tick's default is
# NOT SET — nothing is sent — never 0.
CPILL_W = F(56)
CPILL_X = PILL_X - CPILL_W - F(10)
PIANO_SPLIT = ROLL_H // 2                    # piano above, graph below
GRAPH_H = ROLL_H - PIANO_SPLIT

# The five parameters, mapped 0..127 exactly the way amyboard's knob
# and `ic` CC tables map them — the same curve() law, the same ranges
# (VCF freq log 20..8000, resonance log 0.5..16, the VCA's shifted log
# 0..9.9), so a curve drawn here means what the same knob means there.
# (log, lo, hi, offset). AMP IS NOT VELOCITY: velocity is the strike,
# fixed at each note-on; amp is the instrument's running gain
# (synth_level, amyboard's VCA slider), applied at render without
# retriggering anything — a swell ACROSS a held note is amp's job and
# impossible with velocity. Its curve puts true zero at the floor and
# about unity at mid-throw.
PARAMS = ("Velocity", "Cutoff", "Resonance", "Pan", "Amp")
PARAM_MAP = ((False, 0.0, 1.0, 0.0),
             (True, 20.0, 8000.0, 0.0),
             (True, 0.5, 16.0, 0.0),
             (False, 0.0, 1.0, 0.0),
             (True, 0.0, 9.9, 0.1))

# ---- CHORD MODE: three pills top-right of the roll, PEN ONLY — a
# piano-emoji toggle, and (while it is on) two rounded dropdowns to its
# left for the root and the chord type. A pen tap on empty then adds
# the whole chord: the root lands on the chosen pitch-class CLOSEST to
# the tapped key (ties go up — tap B3 with C chosen and the chord
# starts at C4, nothing lands on B3) and the intervals go up from
# there. The drag stretches every note of it at once; trash and a
# resize of an existing note stay one note at a time.
CH_W = F(56)
CH_Y = F(12)
CH_X = W - F(12) - CH_W
TYPE_W = F(100)
TYPE_X = CH_X - F(10) - TYPE_W
ROOT_W = F(70)
ROOT_X = TYPE_X - F(10) - ROOT_W
CPOP_ROW = F(27)             # 12 roots at 27px squeeze inside the roll
CPOP_Y = CH_Y + PILL_H + F(4)
TPOP_ROW = F(30)
CHORD_TYPES = (("Major", (0, 4, 7)), ("Minor", (0, 3, 7)),
               ("7th", (0, 4, 7, 10)), ("Maj7", (0, 4, 7, 11)),
               ("Min7", (0, 3, 7, 10)), ("Dim", (0, 3, 6)),
               ("Aug", (0, 4, 8)), ("Sus4", (0, 5, 7)))

# ...and a PROGRESSION group beside it. The KEY is whatever root was
# last picked BY HAND in the dropdown, and its MODE is the quality of
# the type picked by hand (Minor/Min7/Dim = a minor key); the arrows
# walk the degrees and retune the chord selector to that step, leaving
# the key where it is. A degree is (semitones up from the key,
# CHORD_TYPES index), and THE MODE PICKS THE TABLE: in C minor the
# same "I-V-vi-IV" walk is i, V, VI, iv — Cm, G, G#, Fm — because the
# minor scale's degrees sit elsewhere (VI is a major chord a minor
# sixth up, not the relative minor), with the harmonic-minor V kept
# major, common-practice style. Without the split, walking home from
# a C minor progression landed on C MAJOR.
_DEG_MAJ = {"I": (0, 0), "ii": (2, 1), "iii": (4, 1), "IV": (5, 0),
            "V": (7, 0), "vi": (9, 1), "vii": (11, 5)}
_DEG_MIN = {"I": (0, 1), "ii": (2, 5), "iii": (3, 0), "IV": (5, 1),
            "V": (7, 0), "vi": (8, 0), "vii": (10, 0)}
_MINORISH = (1, 4, 5)          # Minor, Min7, Dim: a minor-key tonic
PROGS = (("I-IV-V", ("I", "IV", "V")),
         ("I-V-vi-IV", ("I", "V", "vi", "IV")),
         ("ii-V-I", ("ii", "V", "I")),
         ("I-vi-IV-V", ("I", "vi", "IV", "V")),
         ("vi-IV-I-V", ("vi", "IV", "I", "V")),
         ("I-IV-vi-V", ("I", "IV", "vi", "V")),
         ("12-bar", ("I", "I", "I", "I", "IV", "IV", "I", "I",
                     "V", "IV", "I", "V")))
# ...one line, left to right: [<-] [progression] [->] [root] [type]
# [chord pill] — the whole chord row reads as a sentence
PMIN_W = F(44)
PDD_W = F(108)
PPLUS_X = ROOT_X - F(10) - PMIN_W
PDD_X = PPLUS_X - F(8) - PDD_W
PMIN_X = PDD_X - F(8) - PMIN_W
PPOP_ROW = F(30)

# the param chooser: a plate above the pills, a popup of four rows —
# drawn in the canvas and routed by the polled machine, so no widget
# fights the roll's gesture ownership
PBTN_W = F(150)
PBTN_H = F(30)
PBTN_X = PILL_X + PILL_W - PBTN_W
PBTN_Y = PILL_Y - PBTN_H - F(8)
POP_ROW = F(30)
POP_H = len(PARAMS) * POP_ROW + F(6)
POP_Y = PBTN_Y - POP_H - F(4)


def ctrl_value(prm, val):
    """A lane's 0..127 to the AMY value it stands for — amyboard's
    curve(), verbatim in law."""
    lg, lo, hi, off = PARAM_MAP[prm]
    v = val / 127.0
    if not lg:
        return lo + (hi - lo) * v
    a = lo + off
    b = hi + off
    return a * ((b / a) ** v) - off

# the minimap: 2px a step, 1px a semitone — C1..C8 is exactly 85 rows
MAP_W = NUM_STEPS * 2
MAP_H = NOTE_MAX - NOTE_MIN + 1
# ...drawn at its native size (the 2px arithmetic), centred in the
# design's slot (an offset that is 0 at 1024x600)
MAP_X = F(894) + (F(MAP_W) - MAP_W) // 2
MAP_Y = F(52) + (F(MAP_H) - MAP_H) // 2

# the pattern-length stepper: [<-] [n steps] [->] beside the minimap,
# whose cyan end line it drives. Not gamma's capsule strip — this
# roll's columns pan and zoom, so a fixed-scale strip could never sit
# over the space it names; the cyan line in the roll and on the map is
# where the loop actually is.
LEN_X = F(894) - F(2) - F(166)
LEN_Y = F(104)
LEN_H = F(30)

_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_BLACK = (1, 3, 6, 8, 10)


def note_name(p):
    return _NAMES[p % 12] + str(p // 12 - 1)


def iround(v):
    return int(v + 0.5) if v >= 0 else int(v - 0.5)


def snap_level(levels, target):
    best = levels[0]
    for lv in levels:
        if abs(lv - target) < abs(best - target):
            best = lv
    return best


def level_step(levels, cur, step):
    i = levels.index(cur) + step
    return levels[min(len(levels) - 1, max(0, i))]


# ---- skin: dark slate, distinct from gamma's Koblo purple
C_BG = surfer.rgb(15, 17, 24)
C_TOP = surfer.rgb(40, 44, 60)
C_PANEL = surfer.rgb(32, 36, 50)
C_TEXT = surfer.rgb(232, 234, 242)
C_DIM = surfer.rgb(158, 164, 184)
C_TITLE = surfer.rgb(120, 205, 255)
C_VAL = surfer.rgb(160, 220, 255)
C_ROWW = surfer.rgb(46, 50, 66)              # a white key's lane
C_ROWB = surfer.rgb(33, 36, 49)              # a black key's lane
C_SEP = surfer.rgb(20, 22, 31)               # the seam between rows
C_CELL = surfer.rgb(54, 58, 76)              # 16th line
C_BEAT = surfer.rgb(66, 72, 94)              # beat line (4 steps)
C_BAR = surfer.rgb(96, 104, 132)             # bar line (16 steps)
C_PLAY = surfer.rgb(255, 255, 255)
C_KEYW = surfer.rgb(212, 216, 226)
C_KEYB = surfer.rgb(38, 40, 52)
C_KEYW_INK = surfer.rgb(40, 44, 58)
C_LIST = surfer.rgb(23, 26, 38)
C_MARK = surfer.rgb(110, 118, 150)
C_SEL = surfer.rgb(255, 214, 64)             # selected-pattern ring — see
                                             # gamma9001's C_SEL note
C_PILL = surfer.rgb(24, 26, 36)
C_PILL_ON = surfer.rgb(96, 104, 132)
C_PILL_DIV = surfer.rgb(70, 76, 98)
C_MAP_BG = surfer.rgb(22, 25, 34)
C_MAP_BAR = surfer.rgb(46, 51, 68)
C_MAP_RING = surfer.rgb(184, 158, 224)       # light purple: "I am a control"
C_MAP_OUT = surfer.rgb(14, 16, 22)           # minimap past the length
# steps past the pattern's length: DIMMED, NOT CLEARED — the state
# keeps, so lengthening again is non-destructive (gamma9001's rule)
C_ROWW_OUT = surfer.rgb(35, 38, 50)
C_ROWB_OUT = surfer.rgb(26, 28, 38)

# Four bright voice colours — bright on purpose: they sit on the roll's
# dark lanes and they ARE the voice's identity everywhere (chip, notes,
# minimap).
VOICE_COL = (surfer.rgb(255, 92, 64),        # coral
             surfer.rgb(64, 224, 120),       # green
             surfer.rgb(72, 160, 255),       # blue
             surfer.rgb(255, 208, 56))       # yellow
# the dark shade each note's onset mark wears
VOICE_DIM = (surfer.rgb(127, 46, 32), surfer.rgb(32, 112, 60),
             surfer.rgb(36, 80, 127), surfer.rgb(127, 104, 28))

VEL = 0.85

# Patch names: a flat 0..256 — Juno is 0..127, DX7 128..255, dpwe Piano
# at 256 (patches.py's own layout). A build without the generated table
# answers [], so the fallback keeps the chooser honest about numbers.
PNAMES = patchlib.patches or ["patch %d" % i for i in range(257)]
DEFAULT_PATCHES = (7, 4, 17, 134)            # Piano, Strings, and two more


def patch_line(n):
    """'Juno 7' / 'DX7 6' — the bank half of a chip's label."""
    if n >= 256:
        return "extra"
    if n >= 128:
        return "DX7 %d" % (n - 128)
    return "Juno %d" % n


# ---- the AMY numbers are ALLOCATED, never picked (synth.py's rule).
# One Synth per voice holding its patch, and 64 sequencer slots — one
# per STEP, every voice on that tick riding one tag as set_many payload,
# which is the case that API was added for.
amy = synth.amy
SND = synth.live()
snd = synth.Group("pattern")
seq = snd.Seq(NUM_STEPS)
vsyn = [snd.Synth(polyphony=5, patch=DEFAULT_PATCHES[v])
        for v in range(NUM_VOICES)]

# The DOCUMENT: module-level, REPL-pokeable (the house rule for data
# with indices). A note is [voice, pitch, start_step, length_steps] —
# a list, so the roll can resize it in place mid-drag. view_x is the
# leftmost visible step, view_top the highest visible pitch, zx/zy the
# cell size in px (always a ZX_LEVELS/ZY_LEVELS entry).
state = {
    "bpm": 120, "master": 1.0, "playing": False,
    "phase": 0,        # absolute tick of step 0 — set by the play button
    "pattern": 0, "voice": 0, "tool": "pen",
    "ctrl": False, "param": 0,
    "chord": False, "root": 0, "ctype": 0,
    "key": 0, "kmode": 0, "prog": 0, "pstep": -1,   # -1: not stepped yet
    "view_x": 0, "view_top": 65, "zx": ZX_DEF, "zy": ZY_DEF,
    "patterns": [[] for _ in range(NUM_PATTERNS)],
    # control lanes, per pattern: (voice, param) -> {step: 0..127}.
    # Sparse on purpose — an unset tick SENDS NOTHING, which is the
    # whole difference between "not set" and 0
    "controls": [{} for _ in range(NUM_PATTERNS)],
    # per PATTERN, because a 24-long pattern 1 beside a 64-long
    # pattern 2 is the point; 64 is the default and the maximum
    "lengths": [NUM_STEPS] * NUM_PATTERNS,
    "voices": [{"patch": DEFAULT_PATCHES[v]} for v in range(NUM_VOICES)],
    "fx": {"reverb": 0.0, "liveness": 0.85, "chorus": 0.0, "echo": 0.0,
           "echoDelay": 250, "echoFb": 0.3, "echoSync": None,
           "eqL": 0.0, "eqM": 0.0, "eqH": 0.0},
}


def cur_pat():
    return state["patterns"][state["pattern"]]


def cur_len():
    """The CURRENT pattern's length in steps, 1..64."""
    return state["lengths"][state["pattern"]]


def cur_ctrl():
    """The CURRENT pattern's control lanes."""
    return state["controls"][state["pattern"]]


def piano_h():
    """The piano's share of the roll: all of it, or the top half with
    the control graph under it."""
    return PIANO_SPLIT if state["ctrl"] else ROLL_H


def vis_steps():
    return GW // state["zx"]


def vis_rows():
    return piano_h() // state["zy"]


def vis_cols():
    """The columns DRAWN: vis_steps(), plus a partial cell at the right
    where the zoom level does not divide the grid (never at 1024x600)."""
    return (GW + state["zx"] - 1) // state["zx"]


# ------------------------------------------------------------------ sound
def snd_pattern():
    """Rewrite the whole pattern into the C sequencer: per step, every
    note-OFF landing there (a note's end is start+len, mod the loop so a
    note running to the edge releases at the top) then every note-ON.
    Offs first, so a note ending where its neighbour begins on the same
    pitch releases before the retrigger. This is the entire audio path —
    the sequencer replays these on its own clock, backgrounded included."""
    L = cur_len()
    loop = L * TICK
    ons = {}
    offs = {}
    for v, p, s, ln in cur_pat():
        if s >= L:
            continue           # kept, dimmed, silent past the length
        ons.setdefault(s, []).append((v, p))
        offs.setdefault((s + ln) % L, []).append((v, p))
    # Control lanes: an unset tick sends NOTHING (the whole difference
    # between "not set" and 0). Velocity shapes the note-ons at its
    # tick; cutoff, resonance and pan go out as one synth-level message
    # per voice per tick, ordered before the ons so a note starting on
    # the tick is struck through the new value.
    vel_at = {}                # (voice, step) -> velocity value
    ctl = {}                   # (step, voice) -> merged control kwargs
    for (v, prm), lane in cur_ctrl().items():
        for st, val in lane.items():
            if st >= L:
                continue
            if prm == 0:
                vel_at[(v, st)] = round(ctrl_value(0, val), 3)
                continue
            kw = ctl.setdefault((st, v), {"synth": vsyn[v].number})
            if prm == 1:
                kw["filter_type"] = amy.FILTER_LPF
                kw["filter_freq"] = int(ctrl_value(1, val))
            elif prm == 2:
                kw["resonance"] = round(ctrl_value(2, val), 3)
            elif prm == 3:
                kw["pan"] = round(ctrl_value(3, val), 3)
            else:
                kw["synth_level"] = round(ctrl_value(4, val), 3)
    ph = state["phase"]        # step 0 is on the machine's shared downbeat
    for st in range(NUM_STEPS):
        if st >= L:
            seq.clear(st)      # a short pattern loops because every kept
            continue           # event's period IS the length
        msgs = [dict(synth=vsyn[v].number, note=p, vel=0)
                for v, p in offs.get(st, ())]
        msgs += [ctl[(st, v)] for v in range(NUM_VOICES)
                 if (st, v) in ctl]
        msgs += [dict(synth=vsyn[v].number, note=p,
                      vel=vel_at.get((v, st), VEL))
                 for v, p in ons.get(st, ())]
        if msgs:
            seq.set_many(st, msgs, tick=ph + st * TICK, period=loop)
        else:
            seq.clear(st)


def snd_patch(v):
    """Re-patch one voice. Every sequencer event already written keeps
    playing — an event names the synth, not the sound."""
    vsyn[v].send(patch=state["voices"][v]["patch"])


def snd_fx():
    # THIS APP'S BUS, not the machine: the rack colours pattern's four
    # voices and nothing else — gamma next door keeps its own reverb.
    x = state["fx"]
    snd.fx(reverb=[x["reverb"], x["liveness"], 0.5, 3000])
    snd.fx(chorus=[x["chorus"]])
    snd.fx(echo=[x["echo"], x["echoDelay"], 743, x["echoFb"], 0])
    snd.fx(eq=[x["eqL"], x["eqM"], x["eqH"]])


def snd_panic():
    """All notes off, NO TAILS — this app's bus only. A note-off alone
    starts the releases and a Juno tail rings for seconds, so the
    voices are freed and rebuilt instead: freeing the oscs is the hard
    cut, and the rebuild (patch + bus, synth.py's chaser) leaves every
    synth ready for the next sequenced note. Nothing machine-wide is
    touched — the neighbours keep playing."""
    for v in range(NUM_VOICES):
        vsyn[v].send(vel=0)
        vsyn[v].send(num_voices=0)
        vsyn[v].send(num_voices=vsyn[v].polyphony,
                     patch=state["voices"][v]["patch"])


def snd_transport(on):
    """Play/stop owns OUR slots, not the machine's clock — gamma9001's
    rule: sequencer_run=0 would stop every other app on the transport."""
    if on:
        seq.unmute()
        synth.send(sequencer_run=1)
    else:
        seq.mute()
        for s in vsyn:
            s.all_off()


def snd_stop_all():
    """Quit: hand everything back, leave the global transport running —
    whatever else is on the clock did not ask to stop."""
    snd.release()
    synth.send(sequencer_run=1)


# ------------------------------------------- export: a song is a .py
# The piano roll as a MODULE somebody else's app imports — gamma9001's
# export button, the same shared runtime (beatexport), the same API:
# `import tune; tune.start()` and the song plays from AMY's C sequencer
# with no per-frame call, on its own bus, starting on the machine's
# shared downbeat. Only voices a note actually uses ride out, remapped
# compact — an importer should not pay five Juno voices for a melody
# that never leaves voice 0.

# The app says what it drew — surfer nodes cannot be walked from Python,
# so the export panel reports itself here: taskbar.layout()'s answer.
export_view = {"open": False, "dir": None, "armed": False, "note": "",
               "name_ti": None, "layout": {}}


def export_text(name, full=False):
    """The exported module's source, or None with no notes anywhere.
    Pattern keys are the UI's 1-based buttons, so what the chooser page
    shows is what a game passes to pattern().

    `full` is the QUIT-SAVE's mode — the same format carrying the whole
    session: every voice (no compact remap), the FX rack and the level,
    and it never bails on empty, because patches picked before a single
    note is drawn are still worth coming back to. import reads either
    shape; a game importing a full file just holds four synths."""
    pats = [p for p in range(NUM_PATTERNS) if state["patterns"][p]]
    if not pats and not full:
        return None
    if full:
        used = list(range(NUM_VOICES))
    else:
        used = []
        for p in pats:
            for n in state["patterns"][p]:
                if n[0] not in used:
                    used.append(n[0])
        used.sort()
    vmap = {v: i for i, v in enumerate(used)}
    first = state["pattern"] + 1 if full else pats[0] + 1
    out = [
        '"""%s -- a pattern piano-roll song, exported from Tulip 2.' % name,
        "",
        "Self-contained: it allocates its own synths, sequencer slots and",
        "an FX bus through synth.py, so it plays beside whatever else is",
        "running and its volume and effects are its own.",
        "",
    ]
    out += beatexport.api_lines(name, first)
    out += [
        '"""',
        "import synth",
        "",
        "BPM = %d" % state["bpm"],
        "STEPS = %d" % NUM_STEPS,
        "VEL = %s" % repr(VEL),
        "",
        "# one AMY patch per voice: Juno 0..127, DX7 128..255",
        "VOICES = %s" % str([state["voices"][v]["patch"] for v in used]),
        "",
        "# pattern (the UI's 1-based buttons) ->",
        "# [voice, pitch, start_step, length_steps] per note",
        "PATTERNS = {",
    ]
    for p in pats:
        out.append("    %d: [" % (p + 1))
        for n in state["patterns"][p]:
            out.append("        [%d, %d, %d, %d],"
                       % (vmap[n[0]], n[1], n[2], n[3]))
        out.append("    ],")
    out.append("}")
    out.append("")
    out.append("# pattern -> its length in steps; %d (the maximum) where"
               % NUM_STEPS)
    out.append("# unlisted. The app keeps notes past the length (dimmed,")
    out.append("# non-destructive); only steps inside the loop play.")
    out.append("LENGTHS = {%s}" % ", ".join(
        "%d: %d" % (p + 1, state["lengths"][p])
        for p in pats if state["lengths"][p] != NUM_STEPS))
    out.append("")
    out.append("# per-tick control lanes: {pattern: [[voice, param,")
    out.append("# step, value 0..127], ...]}. Params: 0 velocity,")
    out.append("# 1 filter cutoff, 2 resonance, 3 pan, 4 amp (the")
    out.append("# running synth level) — mapped on amyboard's curve")
    out.append("# law by the runtime below. An unlisted tick sends")
    out.append("# nothing.")
    out.append("CONTROLS = {")
    for p in pats:
        rows = []
        for (v, prm), lane in state["controls"][p].items():
            if v not in vmap:
                continue
            for st in sorted(lane):
                rows.append([st, vmap[v], prm, lane[st]])
        if rows:
            rows.sort()
            out.append("    %d: %s," % (
                p + 1, [[r[1], r[2], r[0], r[3]] for r in rows]))
    out.append("}")
    if full:
        out.append("")
        out.append("# session state, read back by import — harmless")
        out.append("# extras to a game that only start()s this file")
        out.append("FX = %s" % repr(state["fx"]))
        out.append("MASTER = %s" % repr(round(state["master"], 3)))
    out.append("")
    out.append("_current = %d" % first)
    out.append(beatexport.PRELUDE.rstrip())
    out.append(beatexport.ROLL_BODY.rstrip())
    out.append(beatexport.TAIL.rstrip())
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ edits
def note_at(col, pitch, voice=None):
    """The topmost note covering (col, pitch) — last in the list draws
    last, so walk backwards to find what the finger sees. With `voice`,
    only that voice's notes count — and BOTH the pen and the trash
    filter on the SELECTED voice: drawing yellow onto a red cell adds
    the yellow instead of grabbing the red, and trashing a shared cell
    takes only the picked colour. Sharing a cell is the point."""
    pat = cur_pat()
    for i in range(len(pat) - 1, -1, -1):
        n = pat[i]
        if n[1] == pitch and n[2] <= col < n[2] + n[3] \
                and (voice is None or n[0] == voice):
            return n
    return None


def drop_note(n):
    """Remove by IDENTITY, not equality — two taps can make two
    equal-valued notes, and remove() would take whichever comes first."""
    pat = cur_pat()
    for i, e in enumerate(pat):
        if e is n:
            pat.pop(i)
            return


def resolve_overlaps(keep):
    """After a draw or a resize, a same-voice same-pitch note underneath
    the edited one is a duplicate you can hear but not see — remove
    anything of that voice and pitch the kept note now covers."""
    pat = cur_pat()
    lo, hi = keep[2], keep[2] + keep[3]
    for i in range(len(pat) - 1, -1, -1):
        n = pat[i]
        if n is not keep and n[0] == keep[0] and n[1] == keep[1] \
                and n[2] < hi and n[2] + n[3] > lo:
            pat.pop(i)


# ------------------------------------------------------------------ ui
def tappable(node, fn):
    """Call fn() on a tap (release near the press)."""
    down = [0, 0]

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
        elif phase == surfer.TOUCH_UP:
            dx, dy = x - down[0], y - down[1]
            if dx * dx + dy * dy < 36:
                fn()
    node.on_touch = touch


class GKnob:
    """Ganged knob: dial + name + live readout (gamma9001's)."""

    def __init__(self, parent, x, y, label, lo, hi, default, fmt, on=None):
        self.lo, self.hi, self.default = lo, hi, default
        self.fmt = fmt
        self.on = on
        # the knob art is 40 px whatever the screen: centred in its
        # scaled slot (an offset that is 0 at 1024x600)
        ko = (F(40) - 40) // 2
        self.k = surfer.knob(x + ko, y + ko, 40)
        parent.add(self.k)
        self.name = surfer.label(label, x - F(8), y + F(42), C_DIM,
                                 FONT_SMALL)
        self.name.set_wrap(F(56))
        self.name.set_align(surfer.ALIGN_CENTER)
        parent.add(self.name)
        self.val = surfer.label("", x - F(8), y + F(58), C_VAL, FONT_SMALL)
        self.val.set_wrap(F(56))
        self.val.set_align(surfer.ALIGN_CENTER)
        parent.add(self.val)
        tappable(self.val, self.reset)
        self.k.callback = self._turned
        self.set(default, fire=False)

    def _turned(self, frac):
        v = self.lo + frac * (self.hi - self.lo)
        self.val.set_text(self.fmt(v))
        if self.on:
            self.on(v)

    def set(self, v, fire=True):
        v = min(self.hi, max(self.lo, v))
        self.k.value = (v - self.lo) / (self.hi - self.lo)
        self.val.set_text(self.fmt(v))
        if fire and self.on:
            self.on(v)

    def reset(self):
        self.set(self.default)


class Pattern(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))

        # ---------------- top bar (gamma9001's, retitled)
        root.add(surfer.rect(0, 0, W, F(48), C_TOP))
        root.add(surfer.label("pattern", F(16), F(8), C_TITLE, FONT_BIG))
        # the line heights the labels below are centred by
        sm_h = surfer.font(FONT_SMALL).cell_h
        mid_h = surfer.font(ui.FONT_MID).cell_h

        # on the title's own line: the measure counter used to sit 6px
        # lower than everything else and read as a typo
        pos_lbl = surfer.label("1.1", F(420), F(8), C_TEXT, FONT_BIG)
        root.add(pos_lbl)

        play = surfer.button(F(230), F(9), F(48), F(30),
                             surfer.emoji("play"))
        stop = surfer.button(F(282), F(9), F(48), F(30),
                             surfer.emoji("stop_button"))
        root.add(play)
        root.add(stop)
        # the panic: silence THIS app dead, tails included
        panic = surfer.button(F(724), F(9), F(120), F(30), "all notes off")
        root.add(panic)
        panic.callback = lambda _v: snd_panic()

        def bpm_changed(v):
            state["bpm"] = int(v)
            synth.tempo(state["bpm"])
            try:
                refresh_echo_sync()
            except NameError:
                pass                      # the knob fires once during build

        bpm = GKnob(root, F(530), F(3), "", 60, 240, 120,
                    lambda v: "bpm %d" % int(v), bpm_changed)
        bpm.val.x_pos = F(578)
        bpm.val.y_pos = F(16)
        bpm.val.set_wrap(F(90))
        bpm.val.set_align(surfer.ALIGN_LEFT)

        page_btn = surfer.button(F(852), F(9), F(128), F(30), "controls >")
        root.add(page_btn)

        # ---------------- page 1: the voice strip + the roll
        page1 = surfer.group(0, 0)
        root.add(page1)

        # ---- voice strip: a chip per voice (tap = draw with this
        # voice), its patch beside it (tap = chooser), the MINIMAP at
        # the right. Every tap target is a GROUP with the handler on
        # the group — a handler on a background rect leaves the labels
        # on top of it dead (the settings-font-list bug).
        rings = []
        bank_lbls = []
        name_lbls = []

        def select_voice(v):
            state["voice"] = v
            for i, r in enumerate(rings):
                r.set_color(C_TEXT if i == v else C_BG)
            if state["ctrl"]:
                draw_roll()        # the graph shows THIS voice's lane

        for v in range(NUM_VOICES):
            cx = F(12) + v * F(222)
            chip = surfer.group(cx, F(56))
            ring = surfer.rect(0, 0, F(48), F(48), C_BG)
            chip.add(ring)
            rings.append(ring)
            chip.add(surfer.rect(F(4), F(4), F(40), F(40), VOICE_COL[v]))
            chip.set_clip(F(48), F(48))
            tappable(chip, lambda vv=v: select_voice(vv))
            page1.add(chip)

            pg = surfer.group(cx + F(56), F(56))
            bl = surfer.label("", 0, F(2), C_DIM, FONT_SMALL)
            pg.add(bl)
            bank_lbls.append(bl)
            nl = surfer.label("", 0, F(22), C_TEXT, FONT_SMALL)
            nl.set_wrap(F(158))
            pg.add(nl)
            name_lbls.append(nl)
            pg.set_clip(F(158), F(48))
            tappable(pg, lambda vv=v: open_chooser(vv))
            page1.add(pg)

        def show_patch(v):
            n = state["voices"][v]["patch"]
            bank_lbls[v].set_text(patch_line(n))
            name_lbls[v].set_text(PNAMES[n][:24] if n < len(PNAMES) else "")

        for v in range(NUM_VOICES):
            show_patch(v)
        select_voice(0)

        # ---- the minimap: the whole pattern at 2px a step, 1px a
        # semitone, with a white rect for the window and a light purple
        # RING around the lot — without one it read as a stray picture
        # rather than a control. Dragging it centres the view — the
        # move tool's long-throw twin.
        mgroup = surfer.group(MAP_X - 2, MAP_Y - 2)
        mgroup.add(surfer.rect(0, 0, MAP_W + 4, MAP_H + 4, C_MAP_RING))
        mimg = surfer.image_new(MAP_W, MAP_H)
        mspr = surfer.sprite(mimg, 2, 2)
        mgroup.add(mspr)
        self.map_spr, self.map_img = mspr, mimg       # for closing()
        page1.add(mgroup)

        def draw_map():
            L = cur_len()
            mimg.fill(C_MAP_BG, 0, 0, MAP_W, MAP_H)
            if L < NUM_STEPS:
                mimg.fill(C_MAP_OUT, L * 2, 0, MAP_W - L * 2, MAP_H)
            for b in range(1, 4):
                mimg.fill(C_MAP_BAR, b * 32, 0, 1, MAP_H)
            for v, p, s, ln in cur_pat():
                # bright inside the loop, dim past it — the kept tail
                e = s + ln
                my = NOTE_MAX - p
                if s < L:
                    mimg.fill(VOICE_COL[v], s * 2, my,
                              (min(e, L) - s) * 2, 1)
                if e > L:
                    mimg.fill(VOICE_DIM[v], max(s, L) * 2, my,
                              (e - max(s, L)) * 2, 1)
            if L < NUM_STEPS:
                # the loop's end, the same cyan line the roll draws
                mimg.fill(C_TITLE, L * 2 - 1, 0, 1, MAP_H)
            x0 = state["view_x"] * 2
            y0 = NOTE_MAX - state["view_top"]
            w = min(MAP_W, vis_steps() * 2)
            h = min(MAP_H, vis_rows())
            mimg.fill(C_PLAY, x0, y0, w, 1)
            mimg.fill(C_PLAY, x0, y0 + h - 1, w, 1)
            mimg.fill(C_PLAY, x0, y0, 1, h)
            mimg.fill(C_PLAY, x0 + w - 1, y0, 1, h)
            mspr.damage()

        def map_touch(phase, x, y):
            if phase not in (surfer.TOUCH_DOWN, surfer.TOUCH_MOVE):
                return
            mx = x - MAP_X
            my = y - MAP_Y
            set_view(mx // 2 - vis_steps() // 2,
                     NOTE_MAX - my + vis_rows() // 2)
        mgroup.set_clip(MAP_W + 4, MAP_H + 4)
        mgroup.on_touch = map_touch

        # ---- pattern length: [<] [n steps] [>], in the band under the
        # chips. gamma's capsule strip made sense over pads it aligned
        # with; this roll's columns pan and zoom, so a fixed-scale strip
        # could never sit over the space it named and read as a stray
        # slider. The steppers say the number, and the CYAN END LINE in
        # the roll (at zoom precision) and on the minimap is where the
        # loop actually falls.
        len_dec = surfer.button(LEN_X, LEN_Y + F(2), F(40), LEN_H,
                                surfer.emoji("arrow_left"))
        page1.add(len_dec)
        len_lbl = surfer.label("", 0, LEN_Y + F(9), C_DIM, FONT_SMALL)
        page1.add(len_lbl)
        len_inc = surfer.button(LEN_X + F(118), LEN_Y + F(2), F(40), LEN_H,
                                surfer.emoji("arrow_right"))
        page1.add(len_inc)

        def len_redraw():
            len_lbl.set_text("%d steps" % cur_len())
            # centred between the arrows, by measuring (the house rule)
            len_lbl.x_pos = LEN_X + F(79) - len_lbl.w // 2

        def set_length(n):
            n = min(NUM_STEPS, max(1, n))
            if n == cur_len():
                return
            state["lengths"][state["pattern"]] = n
            len_redraw()
            draw_roll()
            draw_map()
            snd_pattern()      # every kept event's period is the length

        len_dec.callback = lambda _v: set_length(cur_len() - 1)
        len_inc.callback = lambda _v: set_length(cur_len() + 1)

        # ---- the roll: one full-width image canvas for gutter + grid
        # + notes + the tool pill (edit/pan/zoom-rate redraws), eight
        # C-mark labels over the gutter, and the playhead as its own
        # 2px rect moved per step.
        roll = surfer.group(0, ROLL_Y)
        img = surfer.image_new(W, ROLL_H)
        spr = surfer.sprite(img, 0, 0)
        roll.add(spr)
        self.roll_spr, self.roll_img = spr, img       # for closing()
        key_lbls = []
        for _ in range(8):                # at most 8 Cs in C1..C8
            kl = surfer.label("", F(8), 0, C_KEYW_INK, FONT_SMALL)
            kl.hidden = True
            roll.add(kl)
            key_lbls.append(kl)
        ph = surfer.rect(KEY_W, 0, F(2), ROLL_H, C_PLAY)
        ph.hidden = True
        roll.add(ph)
        # control-mode chrome text: the param button's name and the
        # popup's four rows. Labels are NODES over the canvas (a canvas
        # cannot set type); plates and hit-routing are the canvas's.
        ctrlui = {"pop": False}
        # The pill icons are EMOJI — real pictures from surfer's colour
        # fallback set, drawn UNSCALED: 16px is the largest set the
        # build carries (the 24px set was cut for P4X flash), and a MID
        # face wears it as-is. Labels over the canvas, centred by
        # MEASURING (the house rule): the canvas draws the plates, the
        # nodes draw the pictures.
        sw_seg = PILL_W // 3
        for ename, ecx in (("bar_chart", CPILL_X + CPILL_W // 2),
                           ("wave", PILL_X + sw_seg // 2),
                           ("pencil", PILL_X + sw_seg + sw_seg // 2),
                           ("trash", PILL_X + 2 * sw_seg + sw_seg // 2)):
            el = surfer.label(surfer.emoji(ename), 0,
                              PILL_Y + (PILL_H - mid_h) // 2,
                              C_TEXT, ui.FONT_MID)
            el.x_pos = ecx - el.w // 2
            roll.add(el)
        param_lbl = surfer.label("", PBTN_X + F(14), PBTN_Y + F(7),
                                 C_TEXT, FONT_SMALL)
        param_lbl.hidden = True
        roll.add(param_lbl)
        pop_lbls = []
        for i in range(len(PARAMS)):
            pl = surfer.label(PARAMS[i], PBTN_X + F(14),
                              POP_Y + F(4) + i * POP_ROW + F(7),
                              C_TEXT, FONT_SMALL)
            pl.hidden = True
            roll.add(pl)
            pop_lbls.append(pl)

        def sync_ctrl_labels():
            on = state["ctrl"]
            param_lbl.hidden = not on
            if on:
                param_lbl.set_text(PARAMS[state["param"]])
            show_pop = on and ctrlui["pop"]
            for pl in pop_lbls:
                pl.hidden = not show_pop

        # chord mode's text: the piano emoji on its pill, the two
        # dropdowns' current values, and their popup rows
        chordui = {"pop": None}            # None | "root" | "type"
        chp_lbl = surfer.label(surfer.emoji("piano"), 0,
                               CH_Y + (PILL_H - mid_h) // 2, C_TEXT,
                               ui.FONT_MID)
        chp_lbl.x_pos = CH_X + CH_W // 2 - chp_lbl.w // 2
        roll.add(chp_lbl)
        root_lbl = surfer.label("", ROOT_X + F(14),
                                CH_Y + (PILL_H - sm_h) // 2, C_TEXT,
                                FONT_SMALL)
        roll.add(root_lbl)
        type_lbl = surfer.label("", TYPE_X + F(14),
                                CH_Y + (PILL_H - sm_h) // 2, C_TEXT,
                                FONT_SMALL)
        roll.add(type_lbl)
        rootpop_lbls = []
        for i in range(12):
            rl = surfer.label(_NAMES[i], ROOT_X + F(14),
                              CPOP_Y + F(3) + i * CPOP_ROW + F(5), C_TEXT,
                              FONT_SMALL)
            rl.hidden = True
            roll.add(rl)
            rootpop_lbls.append(rl)
        typepop_lbls = []
        for i in range(len(CHORD_TYPES)):
            tl = surfer.label(CHORD_TYPES[i][0], TYPE_X + F(14),
                              CPOP_Y + F(3) + i * TPOP_ROW + F(7), C_TEXT,
                              FONT_SMALL)
            tl.hidden = True
            roll.add(tl)
            typepop_lbls.append(tl)
        prog_lbl = surfer.label("", PDD_X + F(12),
                                CH_Y + (PILL_H - sm_h) // 2, C_TEXT,
                                FONT_SMALL)
        roll.add(prog_lbl)
        larrow_lbl = surfer.label(surfer.emoji("arrow_left"), 0,
                                  CH_Y + (PILL_H - mid_h) // 2, C_TEXT,
                                  ui.FONT_MID)
        larrow_lbl.x_pos = PMIN_X + PMIN_W // 2 - larrow_lbl.w // 2
        roll.add(larrow_lbl)
        rarrow_lbl = surfer.label(surfer.emoji("arrow_right"), 0,
                                  CH_Y + (PILL_H - mid_h) // 2, C_TEXT,
                                  ui.FONT_MID)
        rarrow_lbl.x_pos = PPLUS_X + PMIN_W // 2 - rarrow_lbl.w // 2
        roll.add(rarrow_lbl)
        progpop_lbls = []
        for i in range(len(PROGS)):
            pgl = surfer.label(PROGS[i][0], PDD_X + F(12),
                               CPOP_Y + F(3) + i * PPOP_ROW + F(7), C_TEXT,
                               FONT_SMALL)
            pgl.hidden = True
            roll.add(pgl)
            progpop_lbls.append(pgl)

        def sync_chord_labels():
            pen = state["tool"] == "pen"
            on = pen and state["chord"]
            chp_lbl.hidden = not pen
            root_lbl.hidden = not on
            type_lbl.hidden = not on
            prog_lbl.hidden = not on
            larrow_lbl.hidden = not on
            rarrow_lbl.hidden = not on
            if on:
                root_lbl.set_text(_NAMES[state["root"]])
                type_lbl.set_text(CHORD_TYPES[state["ctype"]][0])
                nm, seq_ = PROGS[state["prog"]]
                # fresh reads 1/N: the chord YOU set by hand is the
                # first position, so the first -> goes to 2/N
                step = state["pstep"] if state["pstep"] >= 0 else 0
                prog_lbl.set_text("%s %d/%d" % (nm, step + 1, len(seq_)))
            for rl in rootpop_lbls:
                rl.hidden = chordui["pop"] != "root"
            for tl in typepop_lbls:
                tl.hidden = chordui["pop"] != "type"
            for pgl in progpop_lbls:
                pgl.hidden = chordui["pop"] != "prog"
        page1.add(roll)

        def refresh_keys():
            """Place the C labels on their rows — the gutter itself is
            drawn in the canvas now (the row count changes with zoom),
            and a C is always a white key, so one dark ink serves. Under
            12px rows the text is bigger than the row: hidden."""
            zy = state["zy"]
            li = 0
            if zy >= F(12):
                for r in range(vis_rows()):
                    p = state["view_top"] - r
                    if p % 12:
                        continue
                    if li >= len(key_lbls):
                        break
                    kl = key_lbls[li]
                    li += 1
                    kl.set_text(note_name(p))
                    kl.y_pos = r * zy + max(0, (zy - sm_h) // 2)
                    kl.hidden = False
            for j in range(li, len(key_lbls)):
                key_lbls[j].hidden = True

        def draw_pill():
            rr = PILL_H // 2
            cy = PILL_Y + rr
            img.circle(PILL_X + rr, cy, rr, C_PILL)
            img.circle(PILL_X + PILL_W - rr, cy, rr, C_PILL)
            img.fill(C_PILL, PILL_X + rr, PILL_Y, PILL_W - 2 * rr, PILL_H)
            seg = TOOLS.index(state["tool"])
            sw = PILL_W // 3
            sx = PILL_X + seg * sw
            if seg == 0:
                img.circle(PILL_X + rr, cy, rr - F(3), C_PILL_ON)
                img.fill(C_PILL_ON, PILL_X + rr, PILL_Y + F(3),
                         sw - rr, PILL_H - F(6))
            elif seg == 2:
                img.circle(PILL_X + PILL_W - rr, cy, rr - F(3), C_PILL_ON)
                img.fill(C_PILL_ON, sx, PILL_Y + F(3),
                         sw - rr, PILL_H - F(6))
            else:
                img.fill(C_PILL_ON, sx + F(2), PILL_Y + F(3), sw - F(4),
                         PILL_H - F(6))
            img.fill(C_PILL_DIV, PILL_X + sw, PILL_Y + F(8), 1,
                     PILL_H - F(16))
            img.fill(C_PILL_DIV, PILL_X + 2 * sw, PILL_Y + F(8), 1,
                     PILL_H - F(16))
        def rpill(x, w, on):
            """One rounded pill plate at the chord row."""
            rr = PILL_H // 2
            cy = CH_Y + rr
            img.circle(x + rr, cy, rr, C_PILL)
            img.circle(x + w - rr, cy, rr, C_PILL)
            img.fill(C_PILL, x + rr, CH_Y, w - 2 * rr, PILL_H)
            if on:
                img.circle(x + rr, cy, rr - F(3), C_PILL_ON)
                img.circle(x + w - rr, cy, rr - F(3), C_PILL_ON)
                img.fill(C_PILL_ON, x + rr, CH_Y + F(3), w - 2 * rr,
                         PILL_H - F(6))

        def draw_chord_chrome():
            """PEN ONLY: the chord toggle, and while it is on the two
            dropdowns and whichever popup is open."""
            if state["tool"] != "pen":
                return
            rpill(CH_X, CH_W, state["chord"])
            if not state["chord"]:
                return
            # ...all on ONE row: [<-] [progression] [->] [root] [type]
            rpill(PMIN_X, PMIN_W, False)
            rpill(PDD_X, PDD_W, False)
            rpill(PPLUS_X, PMIN_W, False)
            rpill(ROOT_X, ROOT_W, False)
            rpill(TYPE_X, TYPE_W, False)
            for cx_ in (PDD_X + PDD_W - F(18), ROOT_X + ROOT_W - F(20),
                        TYPE_X + TYPE_W - F(20)):       # the carets
                img.fill(C_TEXT, cx_, CH_Y + F(21), F(8), F(2))
            if chordui["pop"] == "prog":
                img.fill(C_PILL, PDD_X, CPOP_Y, PDD_W,
                         len(PROGS) * PPOP_ROW + F(6))
                img.fill(C_PILL_ON, PDD_X + F(2),
                         CPOP_Y + F(3) + state["prog"] * PPOP_ROW,
                         PDD_W - F(4), PPOP_ROW - F(2))
            if chordui["pop"] == "root":
                img.fill(C_PILL, ROOT_X, CPOP_Y, ROOT_W,
                         12 * CPOP_ROW + F(6))
                img.fill(C_PILL_ON, ROOT_X + F(2),
                         CPOP_Y + F(3) + state["root"] * CPOP_ROW,
                         ROOT_W - F(4), CPOP_ROW - F(2))
            elif chordui["pop"] == "type":
                img.fill(C_PILL, TYPE_X, CPOP_Y, TYPE_W,
                         len(CHORD_TYPES) * TPOP_ROW + F(6))
                img.fill(C_PILL_ON, TYPE_X + F(2),
                         CPOP_Y + F(3) + state["ctype"] * TPOP_ROW,
                         TYPE_W - F(4), TPOP_ROW - F(2))

        def draw_ctrl_chrome():
            """The control pill (one segment, selected = control mode),
            and in control mode the param button above the pills plus
            its popup — all canvas, routed by the polled machine."""
            rr = PILL_H // 2
            cy = PILL_Y + rr
            on = state["ctrl"]
            img.circle(CPILL_X + rr, cy, rr, C_PILL)
            img.circle(CPILL_X + CPILL_W - rr, cy, rr, C_PILL)
            img.fill(C_PILL, CPILL_X + rr, PILL_Y, CPILL_W - 2 * rr,
                     PILL_H)
            if on:
                img.circle(CPILL_X + rr, cy, rr - F(3), C_PILL_ON)
                img.circle(CPILL_X + CPILL_W - rr, cy, rr - F(3),
                           C_PILL_ON)
                img.fill(C_PILL_ON, CPILL_X + rr, PILL_Y + F(3),
                         CPILL_W - 2 * rr, PILL_H - F(6))
            if not on:
                return
            img.fill(C_PILL, PBTN_X, PBTN_Y, PBTN_W, PBTN_H)
            img.fill(VOICE_COL[state["voice"]], PBTN_X, PBTN_Y, F(4),
                     PBTN_H)                       # whose lane this is
            img.fill(C_TEXT, PBTN_X + PBTN_W - F(18), PBTN_Y + F(13),
                     F(8), F(2))
            if ctrlui["pop"]:
                img.fill(C_PILL, PBTN_X, POP_Y, PBTN_W, POP_H)
                for i in range(len(PARAMS)):
                    if i == state["param"]:
                        img.fill(C_PILL_ON, PBTN_X + F(2),
                                 POP_Y + F(3) + i * POP_ROW, PBTN_W - F(4),
                                 POP_ROW - F(2))

        def draw_roll():
            vx = state["view_x"]
            vt = state["view_top"]
            zx = state["zx"]
            zy = state["zy"]
            L = cur_len()
            ph_px = piano_h()
            # rows split at the length: normal lanes inside the loop,
            # dimmed past it (kept, not played — gamma9001's rule)
            w_in = min(max(L - vx, 0), vis_steps()) * zx
            if L - vx > vis_steps():
                w_in = GW          # ...through a partial last cell too
            img.fill(C_SEP, 0, 0, W, ROLL_H)
            for r in range(vis_rows()):
                # a partial row at the split draws its visible sliver
                rh = min(zy - 1, ph_px - r * zy)
                if rh <= 0:
                    break
                black = (vt - r) % 12 in _BLACK
                img.fill(C_KEYB if black else C_KEYW,
                         0, r * zy, KEY_W - F(2), rh)
                if w_in:
                    img.fill(C_ROWB if black else C_ROWW,
                             KEY_W, r * zy, w_in, rh)
                if w_in < GW:
                    img.fill(C_ROWB_OUT if black else C_ROWW_OUT,
                             KEY_W + w_in, r * zy, GW - w_in, rh)
            if state["ctrl"]:
                # the control graph: the bottom half, ALWAYS full height
                # — zoom is horizontal-only down here. 0 at the floor,
                # 127 at the split, quarter guides for the eye.
                img.fill(C_KEYB, 0, PIANO_SPLIT, KEY_W - F(2), GRAPH_H)
                if w_in:
                    img.fill(C_MAP_BG, KEY_W, PIANO_SPLIT, w_in, GRAPH_H)
                if w_in < GW:
                    img.fill(C_MAP_OUT, KEY_W + w_in, PIANO_SPLIT,
                             GW - w_in, GRAPH_H)
            for i in range(1, vis_cols()):
                s = vx + i
                if s % 16 == 0:
                    c = C_BAR
                elif s % 4 == 0:
                    c = C_BEAT
                else:
                    c = C_CELL
                img.fill(c, KEY_W + i * zx, 0, 1, ROLL_H)
            if state["ctrl"]:
                for q in (1, 2, 3):        # 32 / 64 / 96 guides
                    img.fill(C_CELL, KEY_W,
                             ROLL_H - 1 - (GRAPH_H - 2) * q // 4, GW, 1)
                img.fill(C_MARK, 0, PIANO_SPLIT - F(2), W, F(2))  # split
            if 0 < w_in < GW and L < NUM_STEPS:
                # the loop point, at the roll's own zoom — the strip's
                # capsule end tied to the columns it names
                img.fill(C_TITLE, KEY_W + w_in - 1, 0, 1, ROLL_H)
            # Notes, per visible CELL: voices sharing a cell split the
            # row's inner height into a lane each (up to four), so
            # overlapping colours sit side by side instead of the last
            # drawn hiding the rest. Cells fill the full step width, so
            # a note still reads as one continuous line; the 2px dark
            # onset mark on its start cell is what separates two
            # adjacent notes from one long one. The inner inset shrinks
            # with the row, and when the lanes would be under 2px they
            # collapse to overpainting — at that size you are looking
            # at shape, not voices.
            if zy >= F(24):
                pad = F(3)
            elif zy >= F(14):
                pad = F(2)
            else:
                pad = 1
            ih = zy - 1 - 2 * pad
            occ = {}
            for v, p, s, ln in cur_pat():
                r = vt - p
                if r < 0 or r >= vis_rows():
                    continue
                for cidx in range(max(s, vx), min(s + ln, vx + vis_cols())):
                    occ.setdefault((r, cidx), []).append((v, cidx == s))
            for (r, cidx), vs in occ.items():
                vs.sort()
                n = len(vs)
                lh = ih // n
                split = lh >= 2
                bx = KEY_W + (cidx - vx) * zx
                y0 = r * zy + pad
                bright = cidx < L
                for i, (v, is_start) in enumerate(vs):
                    ly = y0 + i * lh if split else y0
                    hh = max(1, lh - 1) if split else ih
                    hh = min(hh, ph_px - ly)   # clip at the graph split
                    if hh <= 0:
                        continue
                    img.fill(VOICE_COL[v] if bright else VOICE_DIM[v],
                             bx, ly, zx, hh)
                    if is_start:
                        img.fill(VOICE_DIM[v] if bright else C_SEP,
                                 bx, ly, F(2), hh)
            if state["ctrl"]:
                # the selected voice's selected lane, a bar per set tick
                # — an unset tick draws nothing, which is the point
                lane = cur_ctrl().get((state["voice"], state["param"]))
                if lane:
                    vsel = state["voice"]
                    for st, val in lane.items():
                        if st < vx or st >= vx + vis_cols():
                            continue
                        bh = F(2) + (GRAPH_H - F(4)) * val // 127
                        img.fill(VOICE_COL[vsel] if st < L
                                 else VOICE_DIM[vsel],
                                 KEY_W + (st - vx) * zx,
                                 ROLL_H - bh, zx - 1, bh)
            draw_pill()
            draw_ctrl_chrome()
            draw_chord_chrome()
            spr.damage()

        def set_view(vx, vt, force=False):
            vx = min(NUM_STEPS - vis_steps(), max(0, vx))
            vt = min(NOTE_MAX, max(NOTE_MIN + vis_rows() - 1, vt))
            if not force and vx == state["view_x"] and \
                    vt == state["view_top"]:
                return
            state["view_x"] = vx
            state["view_top"] = vt
            draw_roll()
            refresh_keys()
            draw_map()

        def set_zoom(zx, zy, fs, fp, cx, cy):
            """Change cell size keeping grid point (fs, fp) — fractional
            step and pitch — under screen point (cx, cy)."""
            force = zx != state["zx"] or zy != state["zy"]
            state["zx"] = zx
            state["zy"] = zy
            set_view(iround(fs - (cx - KEY_W) / zx),
                     iround(fp + (cy - ROLL_Y) / zy), force)

        # ---- the polled gesture machine (pixie's architecture — see
        # the module comment). One finger runs the tool; two pinch.
        drag = {"mode": None, "note": None, "notes": None, "ax": 0,
                "ay": 0, "avx": 0, "avt": 0}
        own = []
        skip = []
        pinch = [None]

        def set_tool(t):
            if t != state["tool"]:
                state["tool"] = t
                chordui["pop"] = None      # the chord row is pen-only
                sync_chord_labels()
                draw_roll()

        def ctrl_apply(x, y, erase):
            """One sample of pen or trash in the graph: the finger's
            column is the tick, its height is the value (top of the
            half = 127, floor = 0). Dragging keeps applying, so a
            sweep draws a curve and a sweep with trash clears one."""
            col = state["view_x"] + (x - KEY_W) // state["zx"]
            col = min(NUM_STEPS - 1, max(0, col))
            key = (state["voice"], state["param"])
            lane = cur_ctrl().get(key)
            if erase:
                if lane and col in lane:
                    del lane[col]
                    if not lane:
                        del cur_ctrl()[key]
                    draw_roll()
                return
            gy = y - ROLL_Y
            val = (ROLL_H - gy) * 127 // GRAPH_H
            val = min(127, max(0, val))
            if lane is None:
                lane = {}
                cur_ctrl()[key] = lane
            if lane.get(col) != val:
                lane[col] = val
                draw_roll()

        def press(x, y):
            gy = y - ROLL_Y
            row = gy // state["zy"]
            # the param popup is modal-first: a tap picks or dismisses
            if ctrlui["pop"]:
                drag["mode"] = "pill"
                if PBTN_X <= x < PBTN_X + PBTN_W and \
                        POP_Y + F(3) <= gy < POP_Y + F(3) + \
                        len(PARAMS) * POP_ROW:
                    state["param"] = (gy - POP_Y - F(3)) // POP_ROW
                ctrlui["pop"] = False
                sync_ctrl_labels()
                draw_roll()
                return
            # the chord popups are modal-first too
            if chordui["pop"] is not None:
                drag["mode"] = "pill"
                if chordui["pop"] == "root" and \
                        ROOT_X <= x < ROOT_X + ROOT_W and \
                        CPOP_Y + F(3) <= gy < CPOP_Y + F(3) + \
                        12 * CPOP_ROW:
                    state["root"] = (gy - CPOP_Y - F(3)) // CPOP_ROW
                    # a HAND-picked root is also the progression's KEY
                    state["key"] = state["root"]
                    state["pstep"] = -1
                elif chordui["pop"] == "type" and \
                        TYPE_X <= x < TYPE_X + TYPE_W and \
                        CPOP_Y + F(3) <= gy < CPOP_Y + F(3) + \
                        len(CHORD_TYPES) * TPOP_ROW:
                    state["ctype"] = (gy - CPOP_Y - F(3)) // TPOP_ROW
                    # a HAND-picked quality is also the key's MODE: C
                    # Minor here means the progression walks C minor
                    state["kmode"] = 1 if state["ctype"] in _MINORISH \
                        else 0
                    state["pstep"] = -1
                elif chordui["pop"] == "prog" and \
                        PDD_X <= x < PDD_X + PDD_W and \
                        CPOP_Y + F(3) <= gy < CPOP_Y + F(3) + \
                        len(PROGS) * PPOP_ROW:
                    state["prog"] = (gy - CPOP_Y - F(3)) // PPOP_ROW
                    state["pstep"] = -1     # a fresh walk; -> starts it
                chordui["pop"] = None
                sync_chord_labels()
                draw_roll()
                return

            def prog_step(d):
                """- and + walk the degrees; the chord selector above
                retunes to that step of the progression, in the KEY the
                root dropdown last set by hand."""
                seq_ = PROGS[state["prog"]][1]
                if state["pstep"] < 0:
                    # fresh IS position 1 — the chord set by hand — so
                    # the first -> lands on 2/N and the first <- wraps
                    # to the end
                    state["pstep"] = 1 % len(seq_) if d > 0 \
                        else len(seq_) - 1
                else:
                    state["pstep"] = (state["pstep"] + d) % len(seq_)
                deg = _DEG_MIN if state["kmode"] else _DEG_MAJ
                offset, quality = deg[seq_[state["pstep"]]]
                state["root"] = (state["key"] + offset) % 12
                state["ctype"] = quality
                drag["mode"] = "pill"
                sync_chord_labels()
                draw_roll()

            if state["tool"] == "pen" and CH_Y <= gy < CH_Y + PILL_H:
                if CH_X <= x < CH_X + CH_W:
                    state["chord"] = not state["chord"]
                    drag["mode"] = "pill"
                    sync_chord_labels()
                    draw_roll()
                    return
                if state["chord"] and ROOT_X <= x < ROOT_X + ROOT_W:
                    chordui["pop"] = "root"
                    drag["mode"] = "pill"
                    sync_chord_labels()
                    draw_roll()
                    return
                if state["chord"] and TYPE_X <= x < TYPE_X + TYPE_W:
                    chordui["pop"] = "type"
                    drag["mode"] = "pill"
                    sync_chord_labels()
                    draw_roll()
                    return
                if state["chord"] and PMIN_X <= x < PMIN_X + PMIN_W:
                    prog_step(-1)
                    return
                if state["chord"] and PPLUS_X <= x < PPLUS_X + PMIN_W:
                    prog_step(1)
                    return
                if state["chord"] and PDD_X <= x < PDD_X + PDD_W:
                    chordui["pop"] = "prog"
                    drag["mode"] = "pill"
                    sync_chord_labels()
                    draw_roll()
                    return
            if CPILL_X <= x < CPILL_X + CPILL_W and \
                    PILL_Y <= gy < PILL_Y + PILL_H:
                # toggling halves (or doubles) the piano: re-clamp the
                # view and redraw everything through set_view's force
                state["ctrl"] = not state["ctrl"]
                drag["mode"] = "pill"
                ctrlui["pop"] = False
                sync_ctrl_labels()
                set_view(state["view_x"], state["view_top"], True)
                return
            if state["ctrl"] and PBTN_X <= x < PBTN_X + PBTN_W and \
                    PBTN_Y <= gy < PBTN_Y + PBTN_H:
                ctrlui["pop"] = True
                drag["mode"] = "pill"
                sync_ctrl_labels()
                draw_roll()
                return
            if PILL_X <= x < PILL_X + PILL_W and \
                    PILL_Y <= gy < PILL_Y + PILL_H:
                set_tool(TOOLS[(x - PILL_X) * 3 // PILL_W])
                drag["mode"] = "pill"
                return
            if x < KEY_W:                  # the gutter: audition the key
                if 0 <= row < vis_rows():
                    p = state["view_top"] - row
                    drag["mode"], drag["note"] = "key", p
                    vsyn[state["voice"]].send(note=p, vel=VEL)
                return
            if state["tool"] == "move":    # the hand pans BOTH halves
                drag["mode"] = "pan"
                drag["ax"], drag["ay"] = x, y
                drag["avx"] = state["view_x"]
                drag["avt"] = state["view_top"]
                return
            if state["ctrl"] and gy >= PIANO_SPLIT:
                drag["mode"] = "cerase" if state["tool"] == "trash" \
                    else "cdraw"
                ctrl_apply(x, y, drag["mode"] == "cerase")
                return
            if row < 0 or row >= vis_rows():
                return
            p = state["view_top"] - row
            col = state["view_x"] + (x - KEY_W) // state["zx"]
            if col >= NUM_STEPS:           # a partial cell past the end
                return
            if state["tool"] == "trash":
                # the SELECTED voice's note only: on a shared cell,
                # trash with blue picked takes the blue and leaves the
                # red exactly where it was
                n = note_at(col, p, state["voice"])
                if n:
                    drop_note(n)
                    snd_pattern()
                    draw_roll()
                    draw_map()
                return
            n = note_at(col, p, state["voice"])
            if n:
                # a resize grabs ONE note, chord mode or not
                drag["mode"], drag["note"] = "size", n
            elif state["chord"]:
                # the whole chord: root on the chosen pitch-class
                # CLOSEST to the tapped key (ties go up), intervals up
                # from there — the tapped key itself gets nothing
                # unless it IS a chord tone
                base = p - ((p - state["root"]) % 12)
                root = base + 12 if base + 12 - p <= p - base else base
                notes = []
                for iv in CHORD_TYPES[state["ctype"]][1]:
                    cp = root + iv
                    if NOTE_MIN <= cp <= NOTE_MAX:
                        nn = [state["voice"], cp, col, 1]
                        cur_pat().append(nn)
                        notes.append(nn)
                if not notes:
                    return
                drag["mode"], drag["notes"] = "chord", notes
                draw_roll()
            else:
                # No audition: the pen is silent, and only the SEQUENCED
                # pattern sounds. The gutter keys are the place to hear
                # a pitch by hand.
                n = [state["voice"], p, col, 1]
                cur_pat().append(n)
                drag["mode"], drag["note"] = "new", n
                draw_roll()

        def move(x, y):
            if drag["mode"] == "pan":
                # truncating toward zero — the editor's rule: equal
                # travel is equal cells in both directions
                set_view(drag["avx"] - int((x - drag["ax"]) / state["zx"]),
                         drag["avt"] + int((y - drag["ay"]) / state["zy"]))
                return
            if drag["mode"] in ("cdraw", "cerase"):
                ctrl_apply(x, y, drag["mode"] == "cerase")
                return
            if drag["mode"] == "chord" and drag["notes"]:
                # every note of the chord stretches together
                col = state["view_x"] + (x - KEY_W) // state["zx"]
                col = min(NUM_STEPS - 1, max(0, col))
                s0 = drag["notes"][0][2]
                ln = min(NUM_STEPS - s0, max(1, col - s0 + 1))
                if ln != drag["notes"][0][3]:
                    for nn in drag["notes"]:
                        nn[3] = ln
                    draw_roll()
                return
            n = drag["note"]
            if drag["mode"] in ("new", "size") and n is not None:
                col = state["view_x"] + (x - KEY_W) // state["zx"]
                col = min(NUM_STEPS - 1, max(0, col))
                ln = min(NUM_STEPS - n[2], max(1, col - n[2] + 1))
                if ln != n[3]:
                    n[3] = ln
                    draw_roll()

        def release():
            m, n, ns_ = drag["mode"], drag["note"], drag["notes"]
            drag["mode"], drag["note"], drag["notes"] = None, None, None
            if m == "key":
                vsyn[state["voice"]].send(note=n, vel=0)
            elif m in ("cdraw", "cerase"):
                snd_pattern()      # the curve lands in the sequencer once
            elif m == "chord" and ns_:
                for nn in ns_:
                    resolve_overlaps(nn)
                snd_pattern()
                draw_roll()
                draw_map()
            elif m in ("new", "size") and n is not None:
                resolve_overlaps(n)
                snd_pattern()
                draw_roll()
                draw_map()

        def cancel_drag():
            """A second finger is a pinch, not a note (pixie's rule): an
            uncommitted stroke vanishes; a resize keeps what it dragged."""
            m, n, ns_ = drag["mode"], drag["note"], drag["notes"]
            drag["mode"], drag["note"], drag["notes"] = None, None, None
            if m == "key":
                vsyn[state["voice"]].send(note=n, vel=0)
            elif m in ("cdraw", "cerase"):
                snd_pattern()      # keep what the finger already drew
            elif m == "chord" and ns_:
                for nn in ns_:     # the uncommitted chord vanishes whole
                    drop_note(nn)
                draw_roll()
            elif m == "new" and n is not None:
                drop_note(n)
                draw_roll()
            elif m == "size" and n is not None:
                resolve_overlaps(n)
                snd_pattern()
                draw_roll()
                draw_map()

        def gest(pts):
            """The roll's whole input, as a function of the contact
            list. Ownership by FIRST sample: a drag that starts on the
            minimap or the bar never draws here, and vice versa."""
            seen = []
            mine = []
            for t in pts:
                tid, x, y = t[0], t[1], t[2]
                seen.append(tid)
                if tid not in own and tid not in skip:
                    if ROLL_Y <= y < ROLL_Y + ROLL_H:
                        own.append(tid)
                    else:
                        skip.append(tid)
                if tid in own:
                    mine.append((x, y))
            own[:] = [i for i in own if i in seen]
            skip[:] = [i for i in skip if i in seen]
            if len(mine) >= 2:
                if drag["mode"] is not None:
                    cancel_drag()
                (ax, ay), (bx, by) = mine[0], mine[1]
                dx = abs(ax - bx)
                dy = abs(ay - by)
                cx = (ax + bx) / 2.0
                cy = (ay + by) / 2.0
                if pinch[0] is None:
                    # Anchor on the SPREAD and the zoom it started from
                    # (a ratio against the start does not drift), plus
                    # the grid point under the centre, which the zoom
                    # keeps under it. An axis with under 40px of spread
                    # is locked — fingers stacked vertically must not
                    # blow up the x ratio.
                    pinch[0] = (max(dx, 40.0), max(dy, 40.0),
                                state["zx"], state["zy"],
                                state["view_x"] +
                                (cx - KEY_W) / state["zx"],
                                state["view_top"] -
                                (cy - ROLL_Y) / state["zy"],
                                dx >= 40, dy >= 40)
                    return
                d0x, d0y, zx0, zy0, fs, fp, zoomx, zoomy = pinch[0]
                zx = snap_level(ZX_LEVELS, zx0 * dx / d0x) \
                    if zoomx else state["zx"]
                zy = snap_level(ZY_LEVELS, zy0 * dy / d0y) \
                    if zoomy else state["zy"]
                set_zoom(zx, zy, fs, fp, cx, cy)
            elif len(mine) == 1:
                pinch[0] = None
                x, y = mine[0]
                if drag["mode"] is None:
                    press(x, y)
                else:
                    move(x, y)
            else:
                pinch[0] = None
                if drag["mode"] is not None:
                    release()
        self.gest = gest                   # a test can hand it a list

        def wheeled(evs):
            """THE WHEEL IS THE LAPTOP'S PINCH (pixie's rule — a mac
            trackpad can never be two contacts, and what SDL sends for
            two fingers there is a wheel). A notch zooms both axes one
            level, about the pointer."""
            for x, y, _dx, dy in evs:
                if not (ROLL_Y <= y < ROLL_Y + ROLL_H) or not dy:
                    continue
                stp = 1 if dy < 0 else -1
                zoom_about(stp, x, y)

        def zoom_about(stp, x, y):
            fs = state["view_x"] + (x - KEY_W) / state["zx"]
            fp = state["view_top"] - (y - ROLL_Y) / state["zy"]
            set_zoom(level_step(ZX_LEVELS, state["zx"], stp),
                     level_step(ZY_LEVELS, state["zy"], stp),
                     fs, fp, x, y)

        refresh_keys()
        sync_chord_labels()
        draw_roll()
        draw_map()
        len_redraw()
        snd_fx()
        snd_transport(False)      # armed, silent until play — our slots only

        # ---------------- patch chooser overlay (gamma's sound chooser,
        # holding all 257 patches under Juno / DX7 headers). Lazy: ~520
        # nodes it should not hold at boot.
        chooser = surfer.group(0, 0)
        chooser_up = [False]
        chooser_for = [0]
        chooser_title = [None]
        chooser_bar = [None, 0]
        ROWH = F(30)

        def build_chooser():
            cx = (W - F(704)) // 2        # 160 on the 1024 design
            chooser.add(surfer.rect(cx, F(30), F(704), F(508), C_PANEL))
            title = surfer.label("pick a patch", cx + F(20), F(42), C_TITLE,
                                 FONT_BIG)
            chooser.add(title)
            close = surfer.button(cx + F(610), F(40), F(80), F(30), "close")
            chooser.add(close)
            close.callback = lambda _v: close_chooser()
            lsv = surfer.scrollview(cx + F(10), F(118), F(684), F(410))
            chooser.add(lsv)
            lbar = surfer.scrollbar(cx + F(686), F(118), F(410))
            chooser.add(lbar)
            lbar.callback = lambda pos: lsv.scroll_to(0, int(pos))
            chooser_bar[0] = (lbar, lsv)
            y = 0
            banks = []
            for idx in range(len(PNAMES)):
                if idx == 0 or idx == 128 or idx == 256:
                    hdr = ("Juno", "DX7", "extras")[
                        0 if idx == 0 else (1 if idx == 128 else 2)]
                    banks.append((hdr, y))
                    lsv.add(surfer.label(hdr, F(16), y + F(8), C_TITLE,
                                         FONT_SMALL))
                    y += ROWH
                r = surfer.rect(F(8), y + F(2), F(650), ROWH - F(4), C_LIST)
                lsv.add(r)
                lb = surfer.label(patch_line(idx) + "  " + PNAMES[idx],
                                  F(20), y + F(8), C_TEXT, FONT_SMALL)
                lsv.add(lb)

                def pick(i=idx):
                    v = chooser_for[0]
                    state["voices"][v]["patch"] = i
                    show_patch(v)
                    snd_patch(v)
                    # a short preview through the app's own timer, so
                    # the note-off cannot be forgotten
                    vsyn[v].send(note=60, vel=0.7)
                    self.ui.after(400, lambda vv=v: vsyn[vv].send(
                        note=60, vel=0))
                tappable(r, pick)
                tappable(lb, pick)    # the label eats the hit otherwise
                y += ROWH
            chooser_bar[1] = y
            bw = F(684) // max(1, len(banks))
            for i, (bname, by) in enumerate(banks):
                b = surfer.button(cx + F(10) + i * bw, F(82), bw - F(6),
                                  F(28), bname)
                chooser.add(b)
                b.callback = lambda _v, yy=by: lsv.scroll_to(0, yy)
            return title

        def open_chooser(v):
            if chooser_title[0] is None:
                chooser_title[0] = build_chooser()
            chooser_for[0] = v
            chooser_title[0].set_text("voice %d: pick a patch" % (v + 1))
            chooser_up[0] = True
            root.add(chooser)

        def close_chooser():
            chooser_up[0] = False
            chooser.detach()

        # ---------------- page 2: patterns + fx (gamma9001's layout)
        page2 = surfer.group(0, F(52))

        def panel(x, w, title):
            page2.add(surfer.rect(x, 0, w, H - F(60), C_PANEL))
            page2.add(surfer.label(title, x + F(10), F(8), C_TITLE,
                                   FONT_SMALL))
            return x

        px = panel(F(8), F(300), "pattern")
        pat_mark = surfer.rect(px + F(8), F(38), F(54), F(32), C_SEL)
        page2.add(pat_mark)

        def select_pattern(idx):
            state["pattern"] = idx
            pat_mark.x_pos = px + F(8) + (idx % 4) * F(56)
            pat_mark.y_pos = F(38) + (idx // 4) * F(36)
            len_redraw()           # the length is the pattern's own
            draw_roll()
            draw_map()
            snd_pattern()

        for i in range(NUM_PATTERNS):
            b = surfer.button(px + F(10) + (i % 4) * F(56),
                              F(40) + (i // 4) * F(36), F(50), F(28),
                              str(i + 1))
            page2.add(b)
            b.callback = lambda _v, idx=i: select_pattern(idx)

        copy_b = surfer.button(px + F(10), F(196), F(62), F(26), "copy")
        paste_b = surfer.button(px + F(78), F(196), F(62), F(26), "paste")
        clear_b = surfer.button(px + F(146), F(196), F(62), F(26), "clear")
        for b in (copy_b, paste_b, clear_b):
            page2.add(b)
        clipboard = [[]]

        clip_len = [NUM_STEPS]
        clip_ctrl = [{}]

        def copy_cb(_v):
            clipboard[0] = [list(n) for n in cur_pat()]
            clip_len[0] = cur_len()    # the length is part of the pattern
            clip_ctrl[0] = {k: dict(lane)      # ...and so are the lanes
                            for k, lane in cur_ctrl().items()}

        def paste_cb(_v):
            state["patterns"][state["pattern"]] = [list(n)
                                                  for n in clipboard[0]]
            state["lengths"][state["pattern"]] = clip_len[0]
            state["controls"][state["pattern"]] = {
                k: dict(lane) for k, lane in clip_ctrl[0].items()}
            len_redraw()
            draw_roll()
            draw_map()
            snd_pattern()

        def clear_cb(_v):
            state["patterns"][state["pattern"]] = []
            state["lengths"][state["pattern"]] = NUM_STEPS   # a fresh one
            state["controls"][state["pattern"]] = {}
            len_redraw()
            draw_roll()
            draw_map()
            snd_pattern()
        copy_b.callback = copy_cb
        paste_b.callback = paste_cb
        clear_b.callback = clear_cb

        # ---------------- export: the song as a .py module
        # gamma9001's panel, verbatim in shape: a name (a textinput fed
        # from frame() — it has no keyboard of its own) and a folder
        # through ui.pick(dirs=True), the overwrite ARMED rather than
        # refused or silently taken. Built lazily, opened and closed by
        # add/detach.
        exp_parts = []
        exp_where = [None]
        exp_note = [None]

        def exp_say(s):
            # a label cannot be read back, so the reporter keeps the text
            export_view["note"] = s
            if exp_note[0] is not None:
                exp_note[0].set_text(s)

        def set_export_dir(path):
            """ui.pick's answer — absolute, the picker's contract."""
            export_view["dir"] = path
            export_view["armed"] = False
            if exp_where[0] is not None:
                exp_where[0].set_text(path)

        def close_export():
            export_view["open"] = False
            for n in exp_parts:
                n.detach()

        def export_go():
            nm = (export_view["name_ti"].text or "").strip()
            if nm.endswith(".py"):
                nm = nm[:-3]
            if not beatexport.name_ok(nm):
                exp_say("a module name: letters, digits, _")
                return
            text = export_text(nm)
            if text is None:
                exp_say("nothing to export - no notes anywhere")
                return
            path = (export_view["dir"] or ".").rstrip("/") + "/" + nm + ".py"
            exists = False
            try:
                os.stat(path)
                exists = True
            except OSError:
                pass
            if exists and not export_view["armed"]:
                # the settings reboot button's two-tap shape: any edit to
                # the name or a new folder disarms it
                export_view["armed"] = True
                exp_say("%s.py exists - export again to replace it" % nm)
                return
            try:
                f = open(path, "w")
                f.write(text)
                f.close()
            except OSError as e:
                exp_say("could not write: %s" % e)
                return
            try:
                import fs
                fs.sync()    # IndexedDB on web: durable before a close
            except ImportError:
                pass
            export_view["armed"] = False
            exp_say("exported - import %s; %s.start()" % (nm, nm))

        def build_export():
            pw, ph = F(560), F(250)
            exx = (W - pw) // 2
            exy = (H - ph) // 2
            scrim = surfer.group(0, 0)
            scrim.set_clip(W, H)

            def scrim_touch(phase, _x, _y):
                if phase == surfer.TOUCH_UP:
                    close_export()
            scrim.on_touch = scrim_touch
            g = surfer.group(exx, exy)
            g.add(surfer.rect(0, 0, pw, ph, C_TOP))
            g.add(surfer.rect(F(2), F(2), pw - F(4), ph - F(4), C_PANEL))
            g.add(surfer.label("export the song as python", F(14), F(10),
                               C_TITLE, FONT_BIG))
            g.add(surfer.label("name", F(14), F(64), C_DIM, FONT_SMALL))
            g.add(surfer.rect(F(84), F(56), pw - F(98), F(34), C_LIST))
            ti = surfer.textinput(F(92), F(62), pw - F(114), C_TEXT,
                                  ui.FONT_MID)
            ti.text = "tune"
            g.add(ti)
            export_view["name_ti"] = ti
            g.add(surfer.label("into", F(14), F(120), C_DIM, FONT_SMALL))
            exp_where[0] = surfer.label("", F(84), F(120), C_DIM,
                                        FONT_SMALL)
            g.add(exp_where[0])
            fold = surfer.button(F(84), F(146), F(150), F(36), "folder...")
            fold.callback = lambda _v: ui.pick(
                set_export_dir, title="Export into which folder?",
                ok="Export here", exts=(), dirs=True,
                start=export_view["dir"])
            g.add(fold)
            exp_note[0] = surfer.label("", F(14), ph - F(44), C_VAL,
                                       FONT_SMALL)
            g.add(exp_note[0])
            go = surfer.button(pw - F(244), ph - F(48), F(110), F(36),
                               "export")
            go.callback = lambda _v: export_go()
            g.add(go)
            cn = surfer.button(pw - F(124), ph - F(48), F(110), F(36),
                               "close")
            cn.callback = lambda _v: close_export()
            g.add(cn)
            export_view["layout"].update({
                "name": (exx + F(84), exy + F(56), pw - F(98), F(34)),
                "folder": (exx + F(84), exy + F(146), F(150), F(36)),
                "export": (exx + pw - F(244), exy + ph - F(48), F(110),
                           F(36)),
                "close": (exx + pw - F(124), exy + ph - F(48), F(110),
                          F(36))})
            exp_parts.append(scrim)
            exp_parts.append(g)

        def open_export():
            if export_view["open"]:
                return
            if not exp_parts:
                build_export()
            if not export_view["dir"]:
                try:
                    export_view["dir"] = os.getcwd()
                except OSError:
                    export_view["dir"] = "."
            exp_where[0].set_text(export_view["dir"])
            exp_say("")
            export_view["armed"] = False
            export_view["open"] = True
            export_view["name_ti"].focus(True)
            for n in exp_parts:
                root.add(n)

        exp_b = surfer.button(px + F(214), F(196), F(62), F(26), "export")
        page2.add(exp_b)
        exp_b.callback = lambda _v: open_export()
        export_view["layout"]["button"] = (px + F(214), F(52) + F(196),
                                           F(62), F(26))
        # import: the other direction of the same file, through the one
        # picker. load_song is defined by the time a finger gets here.
        imp_b = surfer.button(px + F(10), F(228), F(62), F(26), "import")
        page2.add(imp_b)
        imp_b.callback = lambda _v: ui.pick(
            load_song, title="Import a song", ok="Import", exts=(".py",))
        # ^Q while the panel is up cancels the panel, not the app — the
        # editor's bargain with pye's prompts, one field wide
        root.holds_quit_key = lambda: export_view["open"]

        px = panel(F(320), F(560), "effects")
        fx_defs = [
            ("Reverb", "reverb", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Livens", "liveness", 0.0, 1.0, 0.85, lambda v: "%.2f" % v),
            ("Chorus", "chorus", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Echo", "echo", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Time", "echoDelay", 20.0, 743.0, 250.0,
             lambda v: "%dms" % int(v)),
            ("Feedbk", "echoFb", 0.0, 0.95, 0.3, lambda v: "%.2f" % v),
            ("EQ Lo", "eqL", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
            ("EQ Mid", "eqM", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
            ("EQ Hi", "eqH", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
        ]
        fx_knobs = {}

        def fx_changed(key, v):
            state["fx"][key] = int(v) if key == "echoDelay" else v
            if key == "echoDelay":
                set_echo_sync(None, from_knob=True)
            snd_fx()

        for i, (name, key, lo, hi, dv, fmt) in enumerate(fx_defs):
            kx = px + F(44) + (i % 5) * F(104)
            ky = F(40) + (i // 5) * F(104)
            fx_knobs[key] = GKnob(page2, kx, ky, name, lo, hi, dv, fmt,
                                  lambda v, k=key: fx_changed(k, v))

        ECHO_SYNCS = [("1/4", 1), ("1/8", 2), ("1/16", 4), ("1/32", 8)]
        sync_mark = surfer.rect(px + F(40), F(252), F(62), F(30), C_MARK)
        sync_mark.hidden = True
        page2.add(sync_mark)
        page2.add(surfer.label("echo sync", px + F(320), F(260), C_DIM,
                               FONT_SMALL))

        def echo_sync_ms(div):
            return min(743, int(60000 / state["bpm"] / div))

        def set_echo_sync(div, from_knob=False):
            state["fx"]["echoSync"] = div
            if div is None:
                sync_mark.hidden = True
                return
            for i, (_lbl, d) in enumerate(ECHO_SYNCS):
                if d == div:
                    sync_mark.x_pos = px + F(40) + i * F(70)
                    sync_mark.hidden = False
            state["fx"]["echoDelay"] = echo_sync_ms(div)
            fx_knobs["echoDelay"].set(state["fx"]["echoDelay"], fire=False)
            snd_fx()

        def refresh_echo_sync():
            if state["fx"]["echoSync"] is not None:
                set_echo_sync(state["fx"]["echoSync"])

        for i, (lbl, div) in enumerate(ECHO_SYNCS):
            b = surfer.button(px + F(42) + i * F(70), F(254), F(58), F(26),
                              lbl)
            page2.add(b)
            b.callback = lambda _v, d=div: set_echo_sync(
                None if state["fx"]["echoSync"] == d else d)

        px = panel(F(900), F(116), "global")

        def master_changed(v):
            # pattern's own level in the mix — its bus, not the
            # machine's master, so the rest of the machine is untouched
            state["master"] = v
            snd.volume(v)
        vol_knob = GKnob(page2, px + F(40), F(44), "Volume", 0.0, 10.0, 1.0,
                         lambda v: "%.1f" % v, master_changed)

        # ---------------- import: a song .py read back in
        # The exported module IS the document format, both directions —
        # so import reads the export button's own product, an autosave,
        # or a file World handed over. Everything is validated and
        # clamped: these are constants out of a file somebody may have
        # edited by hand, and a bad note should cost that note.
        def load_song(path, quiet=False):
            ns, err = beatexport.read_song(path)
            if ns is None:
                if quiet:
                    print("pattern: %s" % err)
                else:
                    ui.alert("import: " + err)
                return False
            for i, patch in enumerate(ns.get("VOICES", ())):
                if i >= NUM_VOICES:
                    break
                try:
                    patch = int(patch)
                except (TypeError, ValueError):
                    continue
                if 0 <= patch < len(PNAMES):
                    state["voices"][i]["patch"] = patch
                    show_patch(i)
                    snd_patch(i)
            state["patterns"] = [[] for _ in range(NUM_PATTERNS)]
            state["lengths"] = [NUM_STEPS] * NUM_PATTERNS
            for k, notes in ns["PATTERNS"].items():
                try:
                    idx = int(k) - 1
                except (TypeError, ValueError):
                    continue
                if not 0 <= idx < NUM_PATTERNS:
                    continue
                pat = []
                for n in notes:
                    try:
                        v, p, s, ln = (int(n[0]), int(n[1]),
                                       int(n[2]), int(n[3]))
                    except (TypeError, ValueError, IndexError, KeyError):
                        continue
                    if not (0 <= v < NUM_VOICES
                            and NOTE_MIN <= p <= NOTE_MAX):
                        continue
                    s = min(NUM_STEPS - 1, max(0, s))
                    pat.append([v, p, s,
                                min(NUM_STEPS - s, max(1, ln))])
                state["patterns"][idx] = pat
            for k, L in ns.get("LENGTHS", {}).items():
                try:
                    idx = int(k) - 1
                    L = int(L)
                except (TypeError, ValueError):
                    continue
                if 0 <= idx < NUM_PATTERNS:
                    state["lengths"][idx] = min(NUM_STEPS, max(1, L))
            state["controls"] = [{} for _ in range(NUM_PATTERNS)]
            ctl_in = ns.get("CONTROLS", {})
            if isinstance(ctl_in, dict):
                for k, rows in ctl_in.items():
                    try:
                        idx = int(k) - 1
                    except (TypeError, ValueError):
                        continue
                    if not 0 <= idx < NUM_PATTERNS:
                        continue
                    for r in rows:
                        try:
                            v, prm, st, val = (int(r[0]), int(r[1]),
                                               int(r[2]), int(r[3]))
                        except (TypeError, ValueError, IndexError,
                                KeyError):
                            continue
                        if not (0 <= v < NUM_VOICES
                                and 0 <= prm < len(PARAMS)
                                and 0 <= st < NUM_STEPS):
                            continue
                        state["controls"][idx].setdefault(
                            (v, prm), {})[st] = min(127, max(0, val))
            if "BPM" in ns:
                try:
                    # firing: a song's tempo is intent, the bpm knob's
                    # own semantics (the frame loop adopts drift anyway)
                    bpm.set(min(240, max(60, int(ns["BPM"]))))
                except (TypeError, ValueError):
                    pass
            fx = ns.get("FX")
            if isinstance(fx, dict):
                for k in state["fx"]:
                    if k in fx:
                        state["fx"][k] = fx[k]
                for k, kn in fx_knobs.items():
                    kn.set(state["fx"][k], fire=False)
                set_echo_sync(state["fx"]["echoSync"])
                snd_fx()
            if "MASTER" in ns:
                try:
                    vol_knob.set(min(10.0, max(0.0, float(ns["MASTER"]))))
                except (TypeError, ValueError):
                    pass
            try:
                idx = int(ns.get("_current", 1)) - 1
            except (TypeError, ValueError):
                idx = 0
            select_pattern(idx if 0 <= idx < NUM_PATTERNS else 0)
            return True

        # ---------------- page switching
        current = ["roll"]

        def show_page(which):
            current[0] = which
            if which == "roll":
                page2.detach()
                root.add(page1)
                page_btn.label = "controls >"
            else:
                page1.detach()
                root.add(page2)
                page_btn.label = "< pattern"

        page_btn.callback = lambda _v: show_page(
            "controls" if current[0] == "roll" else "roll")

        # ---------------- transport + playhead
        def play_cb(_v):
            state["playing"] = True
            # Step 0 goes on the machine's SHARED DOWNBEAT, never
            # RESET_TIMEBASE (a render-thread race in amy, and it
            # restarted the bar for every other app besides — see
            # synth.send's docstring). Alone, downbeat() is "the bar
            # starts now"; beside music already playing it adopts that
            # music's anchor, so this pattern comes in wherever the
            # shared bar currently is. The rewrite is what moves the
            # events onto the new phase.
            state["phase"] = synth.downbeat()
            snd_pattern()
            snd_transport(True)
            state["_next"] = time.ticks_ms()
            state["_step"] = 0

        def stop_cb(_v):
            state["playing"] = False
            snd_transport(False)
            ph.hidden = True
            pos_lbl.set_text("1.1")
        play.callback = play_cb
        stop.callback = stop_cb

        last_ph = [-1, -1, -1]            # (col, view_x, zx) last drawn

        def set_playhead(col):
            vx = state["view_x"]
            zx = state["zx"]
            if col == last_ph[0] and vx == last_ph[1] and zx == last_ph[2]:
                return
            last_ph[0], last_ph[1], last_ph[2] = col, vx, zx
            if vx <= col < vx + vis_cols():
                ph.x_pos = KEY_W + (col - vx) * zx
                ph.hidden = False
            else:
                ph.hidden = True
            pos_lbl.set_text("%d.%d" % (col // 16 + 1, (col % 16) // 4 + 1))

        def _step():
            # The polled inputs. The wheel queue is DRAINED always
            # (pixie's rule — no scrim can stop a poll) and only acted
            # on while the roll is the page in front and no chooser is
            # over it; gest() with an empty list is how an in-flight
            # drag ends cleanly when the chooser opens mid-hold.
            # The chooser is ours; the launcher, a pick or an alert are
            # the MACHINE's chrome over us — and touches() reports the
            # raw finger through all of them, so a tap on a launcher row
            # would draw a note on the roll underneath. Drain (gest with
            # an empty list ends any in-flight drag cleanly) rather than
            # act while any of them owns the glass.
            live = current[0] == "roll" and not chooser_up[0] \
                and not ui.chrome_grabbing()
            evs = surfer.wheel()
            if live:
                wheeled(evs)
                gest(surfer.touches())
            else:
                gest(())
            for k in surfer.keys():
                # the export panel's name field has no keyboard of its
                # own (midicontrol's bargain), so the app feeds it —
                # and never while the folder picker is over the top
                if export_view["open"] and not ui.pick_open():
                    if k[0] == surfer.KEY_ESC or (
                            k[0] == surfer.KEY_TEXT and k[1] == ui.QUIT_KEY):
                        close_export()
                    elif k[0] == surfer.KEY_ENTER:
                        export_go()
                    elif export_view["name_ti"].key(k):
                        # an edit disarms the overwrite question: it is
                        # about the name it was asked about
                        export_view["armed"] = False
                    continue
                if live and k[0] == surfer.KEY_TEXT:
                    if k[1] in ("+", "="):
                        zoom_about(1, KEY_W + GW // 2,
                                   ROLL_Y + ROLL_H // 2)
                    elif k[1] in ("-", "_"):
                        zoom_about(-1, KEY_W + GW // 2,
                                   ROLL_Y + ROLL_H // 2)
            # ONE tempo on the machine: adopt what another app set
            if int(synth.tempo() + 0.5) != state["bpm"]:
                state["bpm"] = int(synth.tempo() + 0.5)
                bpm.set(state["bpm"], fire=False)
            if chooser_bar[0] is not None and chooser_title[0] is not None:
                cbar, csv = chooser_bar[0]
                cbar.set_range(chooser_bar[1], F(410), csv.scroll_offset()[1])
            if state["playing"]:
                # the loop is the pattern's LENGTH, not 64: the events
                # were written with that period, so the playhead has to
                # wrap where they do
                if SND:
                    t = synth.seq_tick() - state["phase"]
                    lp = cur_len() * TICK
                    set_playhead(0 if t < 0 else (t % lp) // TICK)
                else:                      # silent UI fallback playhead
                    now = time.ticks_ms()
                    if time.ticks_diff(now, state["_next"]) >= 0:
                        set_playhead(state["_step"] % cur_len())
                        state["_next"] = time.ticks_add(
                            state["_next"], 60000 // state["bpm"] // 4)
                        state["_step"] = (state["_step"] + 1) % cur_len()
            return True

        self.run_frame = _step

        # ---- the quit-save, read back: the last session's song, in
        # the same module format everything else here speaks. Loaded
        # LAST, so every widget it refreshes exists; quiet, because a
        # missing or broken autosave is a fresh start, not an error.
        try:
            os.stat(beatexport.autosave_path("pattern"))
        except OSError:
            pass
        else:
            load_song(beatexport.autosave_path("pattern"), quiet=True)

    def frame(self):
        return self.run_frame()

    # our sequencer tags outlive the UI unless somebody deletes them
    def closing(self):
        # the session rides out as a song module in the appdata drawer,
        # and comes back on the next launch
        beatexport.autosave("pattern", export_text("pattern_song",
                                                   full=True))
        snd_stop_all()
        # sprites FIRST, then images (pixie's closing order)
        try:
            self.roll_spr.destroy()
            self.roll_img.destroy()
            self.map_spr.destroy()
            self.map_img.destroy()
        except AttributeError:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Pattern().present()
if __name__ == "__main__":
    ui.run_standalone()
