# pattern — a four-voice piano-roll pattern sequencer. gamma9001's
# sibling: the same transport, the same two pages (patterns 1..16 + the
# FX rack), the same C-sequencer audio path — but where gamma's grid is
# eight drum rows of taps, this is a PIANO ROLL you draw on: 32 steps
# (4 bars of 1/8th notes) across the bottom three quarters of the
# screen, and a drag along a key line makes a note. A note is a note-on
# at its start and a note-off at its end; a tap is a single step.
#
# Four VOICES, each a bright colour and an AMY patch (Juno 0..127,
# DX7 128..255), each a synth.Synth allocated through synth.py — the
# numbers are nobody's to pick. The whole pattern rides AMY's C
# sequencer at ONE SLOT PER STEP: every voice hitting a tick, note-offs
# included, is set_many() payload on that step's tag, so a full pattern
# costs 32 of the machine's 1024 slots and zero per-frame Python.
#
# The roll is ONE IMAGE and one sprite (pixie's shape): notes, grid and
# all are img.fill()s redrawn at EDIT rate, never at frame rate, and the
# playhead is a separate 2px rect that moves. The octave range is set by
# the touch floor — ROW_H is 40px, 6.0mm on the 169dpi panel, which is
# what a full-width row can afford — so ten semitones fit the 400px the
# roll gets, centred on middle C. Pinch-to-zoom on both axes is the
# planned way out of that box; not yet. Slides (a note leaving its key
# line) are also deliberately not here yet: a note stays on the row the
# drag started on.
import time

import surfer

import synth
import ui
import patches as patchlib

W, H = ui.W, ui.APP_H
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG

NUM_STEPS = 32               # 4 bars of 1/8th notes
NUM_PATTERNS = 16
NUM_VOICES = 4
TICK = 24                    # 48 PPQ -> an 8th is 24 ticks
LOOP = NUM_STEPS * TICK

# ---- roll geometry. ROW_H is the touch floor speaking: 40px is 6.0mm
# on the 169dpi panel (the task bar's own arithmetic — the SDL window at
# 110dpi always reads more generous than the glass), and the octave
# range is whatever that leaves of the bottom 3/4. Ten rows, centred on
# middle C: G3..E4.
ROLL_Y = 140                 # the top quarter above is the voice strip
ROW_H = 40
NROWS = (H - ROLL_Y - 6) // ROW_H            # 10
ROLL_H = NROWS * ROW_H
KEY_W = 64                   # the piano-key gutter on the left
STEP_W = (W - KEY_W) // NUM_STEPS            # 30
GW = NUM_STEPS * STEP_W
NOTE_HIGH = 60 + (NROWS - 1) // 2            # row 0, top: E4 -> G3, C4 mid
NOTE_LOW = NOTE_HIGH - NROWS + 1

_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_BLACK = (1, 3, 6, 8, 10)


def pitch_of_row(r):
    return NOTE_HIGH - r


def row_of_pitch(p):
    return NOTE_HIGH - p


def note_name(p):
    return _NAMES[p % 12] + str(p // 12 - 1)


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
C_CELL = surfer.rgb(54, 58, 76)              # 8th line
C_BEAT = surfer.rgb(66, 72, 94)              # beat line (2 steps)
C_BAR = surfer.rgb(96, 104, 132)             # bar line (8 steps)
C_PLAY = surfer.rgb(255, 255, 255)
C_KEYW = surfer.rgb(212, 216, 226)
C_KEYB = surfer.rgb(38, 40, 52)
C_KEYW_INK = surfer.rgb(40, 44, 58)
C_KEYB_INK = surfer.rgb(200, 205, 220)
C_LIST = surfer.rgb(23, 26, 38)
C_MARK = surfer.rgb(110, 118, 150)
C_TOOL_ON = surfer.rgb(96, 104, 132)
C_TOOL_OFF = surfer.rgb(40, 44, 60)

# Four bright voice colours — bright on purpose: they sit on the roll's
# dark lanes and they ARE the voice's identity everywhere (chip, notes).
VOICE_COL = (surfer.rgb(255, 92, 64),        # coral
             surfer.rgb(64, 224, 120),       # green
             surfer.rgb(72, 160, 255),       # blue
             surfer.rgb(255, 208, 56))       # yellow
# the 1px border each note wears, so overlapping colours keep an edge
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
# One Synth per voice holding its patch, and 32 sequencer slots — one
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
# a list, so the roll can resize it in place mid-drag.
state = {
    "bpm": 120, "master": 1.0, "playing": False,
    "pattern": 0, "voice": 0, "tool": "pen",
    "patterns": [[] for _ in range(NUM_PATTERNS)],
    "voices": [{"patch": DEFAULT_PATCHES[v]} for v in range(NUM_VOICES)],
    "fx": {"reverb": 0.0, "liveness": 0.85, "chorus": 0.0, "echo": 0.0,
           "echoDelay": 250, "echoFb": 0.3, "echoSync": None,
           "eqL": 0.0, "eqM": 0.0, "eqH": 0.0},
}


def cur_pat():
    return state["patterns"][state["pattern"]]


# ------------------------------------------------------------------ sound
def snd_pattern():
    """Rewrite the whole pattern into the C sequencer: per step, every
    note-OFF landing there (a note's end is start+len, mod the loop so a
    note running to the edge releases at the top) then every note-ON.
    Offs first, so a note ending where its neighbour begins on the same
    pitch releases before the retrigger. This is the entire audio path —
    the sequencer replays these on its own clock, backgrounded included."""
    ons = {}
    offs = {}
    for v, p, s, ln in cur_pat():
        ons.setdefault(s, []).append((v, p))
        offs.setdefault((s + ln) % NUM_STEPS, []).append((v, p))
    for st in range(NUM_STEPS):
        msgs = [dict(synth=vsyn[v].number, note=p, vel=0)
                for v, p in offs.get(st, ())]
        msgs += [dict(synth=vsyn[v].number, note=p, vel=VEL)
                 for v, p in ons.get(st, ())]
        if msgs:
            seq.set_many(st, msgs, tick=st * TICK, period=LOOP)
        else:
            seq.clear(st)


def snd_patch(v):
    """Re-patch one voice. Every sequencer event already written keeps
    playing — an event names the synth, not the sound."""
    vsyn[v].send(patch=state["voices"][v]["patch"])


def snd_fx():
    x = state["fx"]
    synth.send(reverb=[x["reverb"], x["liveness"], 0.5, 3000])
    synth.send(chorus=[x["chorus"]])
    synth.send(echo=[x["echo"], x["echoDelay"], 743, x["echoFb"], 0])
    synth.send(eq=[x["eqL"], x["eqM"], x["eqH"]])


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


# ------------------------------------------------------------------ edits
def note_at(col, row):
    """The topmost note covering (col, row) — last in the list draws
    last, so walk backwards to find what the finger sees."""
    p = pitch_of_row(row)
    pat = cur_pat()
    for i in range(len(pat) - 1, -1, -1):
        n = pat[i]
        if n[1] == p and n[2] <= col < n[2] + n[3]:
            return n
    return None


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
        self.k = surfer.knob(x, y, 40)
        parent.add(self.k)
        self.name = surfer.label(label, x - 8, y + 42, C_DIM, FONT_SMALL)
        self.name.set_wrap(56)
        self.name.set_align(surfer.ALIGN_CENTER)
        parent.add(self.name)
        self.val = surfer.label("", x - 8, y + 58, C_VAL, FONT_SMALL)
        self.val.set_wrap(56)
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
        root.add(surfer.rect(0, 0, W, 48, C_TOP))
        root.add(surfer.label("pattern", 16, 8, C_TITLE, FONT_BIG))

        pos_lbl = surfer.label("1.1", 420, 14, C_TEXT, FONT_BIG)
        root.add(pos_lbl)

        play = surfer.button(230, 9, 48, 30, "play")
        stop = surfer.button(282, 9, 48, 30, "stop")
        root.add(play)
        root.add(stop)

        def bpm_changed(v):
            state["bpm"] = int(v)
            synth.tempo(state["bpm"])
            try:
                refresh_echo_sync()
            except NameError:
                pass                      # the knob fires once during build

        bpm = GKnob(root, 530, 3, "", 60, 240, 120,
                    lambda v: "bpm %d" % int(v), bpm_changed)
        bpm.val.x_pos = 578
        bpm.val.y_pos = 16
        bpm.val.set_wrap(90)
        bpm.val.set_align(surfer.ALIGN_LEFT)

        page_btn = surfer.button(720, 9, 128, 30, "controls >")
        root.add(page_btn)

        # ---------------- page 1: the voice strip + the roll
        page1 = surfer.group(0, 0)
        root.add(page1)

        # ---- voice strip: a chip per voice (tap = draw with this
        # voice), its patch beside it (tap = chooser), pen/trash at the
        # right. Every tap target is a GROUP with the handler on the
        # group — a handler on a background rect leaves the labels on
        # top of it dead (the settings-font-list bug).
        rings = []
        bank_lbls = []
        name_lbls = []

        def select_voice(v):
            state["voice"] = v
            for i, r in enumerate(rings):
                r.set_color(C_TEXT if i == v else C_BG)

        for v in range(NUM_VOICES):
            cx = 12 + v * 222
            chip = surfer.group(cx, 56)
            ring = surfer.rect(0, 0, 48, 48, C_BG)
            chip.add(ring)
            rings.append(ring)
            chip.add(surfer.rect(4, 4, 40, 40, VOICE_COL[v]))
            chip.set_clip(48, 48)
            tappable(chip, lambda vv=v: select_voice(vv))
            page1.add(chip)

            pg = surfer.group(cx + 56, 56)
            bl = surfer.label("", 0, 2, C_DIM, FONT_SMALL)
            pg.add(bl)
            bank_lbls.append(bl)
            nl = surfer.label("", 0, 22, C_TEXT, FONT_SMALL)
            nl.set_wrap(158)
            pg.add(nl)
            name_lbls.append(nl)
            pg.set_clip(158, 48)
            tappable(pg, lambda vv=v: open_chooser(vv))
            page1.add(pg)

        def show_patch(v):
            n = state["voices"][v]["patch"]
            bank_lbls[v].set_text(patch_line(n))
            name_lbls[v].set_text(PNAMES[n][:24] if n < len(PNAMES) else "")

        for v in range(NUM_VOICES):
            show_patch(v)
        select_voice(0)

        # pen / trash: drawn buttons, because a tool has a SELECTED
        # state and surfer's button has not (atlas's rule).
        tool_rects = {}

        def set_tool(t):
            state["tool"] = t
            for name, r in tool_rects.items():
                r.set_color(C_TOOL_ON if name == t else C_TOOL_OFF)

        for i, t in enumerate(("pen", "trash")):
            tg = surfer.group(904 + i * 60, 58)
            r = surfer.rect(0, 0, 54, 40, C_TOOL_OFF)
            tg.add(r)
            tool_rects[t] = r
            lb = surfer.label(t, 27, 12, C_TEXT, FONT_SMALL)
            lb.x_pos = 27 - lb.w // 2      # centred by measuring (house rule)
            tg.add(lb)
            tg.set_clip(54, 40)
            tappable(tg, lambda tt=t: set_tool(tt))
            page1.add(tg)
        set_tool("pen")

        # ---- the roll: one image canvas for grid + notes (edit-rate
        # redraws), key-gutter rects and labels as static nodes, and the
        # playhead as its own 2px rect moved per step.
        roll = surfer.group(0, ROLL_Y)
        img = surfer.image_new(GW, ROLL_H)
        spr = surfer.sprite(img, KEY_W, 0)
        roll.add(spr)
        self.roll_spr, self.roll_img = spr, img       # for closing()
        for r in range(NROWS):
            p = pitch_of_row(r)
            black = p % 12 in _BLACK
            roll.add(surfer.rect(0, r * ROW_H, KEY_W, ROW_H - 1,
                                 C_KEYB if black else C_KEYW))
            roll.add(surfer.label(note_name(p), 8, r * ROW_H + 11,
                                  C_KEYB_INK if black else C_KEYW_INK,
                                  FONT_SMALL))
        ph = surfer.rect(KEY_W, 0, 2, ROLL_H, C_PLAY)
        ph.hidden = True
        roll.add(ph)
        page1.add(roll)

        def draw_roll():
            img.fill(C_SEP, 0, 0, GW, ROLL_H)
            for r in range(NROWS):
                black = pitch_of_row(r) % 12 in _BLACK
                img.fill(C_ROWB if black else C_ROWW,
                         0, r * ROW_H, GW, ROW_H - 1)
            for s in range(1, NUM_STEPS):
                if s % 8 == 0:
                    c = C_BAR
                elif s % 2 == 0:
                    c = C_BEAT
                else:
                    c = C_CELL
                img.fill(c, s * STEP_W, 0, 1, ROLL_H)
            # Notes, in list order — later draws on top. Bars get a hair
            # thinner per voice (31, 26, 21, 16px, centred), so voices
            # overlapping on one cell nest instead of hiding each other:
            # "colours can overlap" has to be visible, not just legal.
            for v, p, s, ln in cur_pat():
                r = row_of_pitch(p)
                if r < 0 or r >= NROWS:
                    continue
                bh = 31 - v * 5
                by = r * ROW_H + (ROW_H - 1 - bh) // 2
                bx = s * STEP_W + 1
                bw = ln * STEP_W - 2
                img.fill(VOICE_DIM[v], bx, by, bw, bh)
                img.fill(VOICE_COL[v], bx + 1, by + 1, bw - 2, bh - 2)
            spr.damage()

        # ---- the drag machine. Pen: DOWN on a note grabs it for a
        # length change (any voice — direct manipulation beats mode
        # rules), DOWN on empty starts a new note of the current voice,
        # locked to the row the drag began on; MOVE quantizes to the
        # grid; UP commits and rewrites the sequencer. Trash: the DOWN
        # deletes. Everything here is image fills and list edits — no
        # node is created or destroyed, so acting inside the dispatch is
        # safe (the launcher's rule is about freeing the tree).
        drag = {"mode": None, "note": None}

        def roll_touch(phase, x, y):
            row = (y - ROLL_Y) // ROW_H
            col = (x - KEY_W) // STEP_W
            if phase == surfer.TOUCH_DOWN:
                if row < 0 or row >= NROWS:
                    return
                if x < KEY_W:              # the gutter: audition the key
                    p = pitch_of_row(row)
                    drag["mode"], drag["note"] = "key", p
                    vsyn[state["voice"]].send(note=p, vel=VEL)
                    return
                if col < 0 or col >= NUM_STEPS:
                    return
                if state["tool"] == "trash":
                    n = note_at(col, row)
                    if n:
                        cur_pat().remove(n)
                        snd_pattern()
                        draw_roll()
                    return
                n = note_at(col, row)
                if n:
                    drag["mode"], drag["note"] = "size", n
                else:
                    p = pitch_of_row(row)
                    n = [state["voice"], p, col, 1]
                    cur_pat().append(n)
                    drag["mode"], drag["note"] = "new", n
                    vsyn[state["voice"]].send(note=p, vel=VEL)
                    draw_roll()
            elif phase == surfer.TOUCH_MOVE:
                n = drag["note"]
                if drag["mode"] in ("new", "size") and n is not None:
                    col = min(NUM_STEPS - 1, max(0, col))
                    ln = min(NUM_STEPS - n[2], max(1, col - n[2] + 1))
                    if ln != n[3]:
                        n[3] = ln
                        draw_roll()
            elif phase == surfer.TOUCH_UP:
                m, n = drag["mode"], drag["note"]
                drag["mode"], drag["note"] = None, None
                if m == "key":
                    vsyn[state["voice"]].send(note=n, vel=0)
                elif m in ("new", "size") and n is not None:
                    if m == "new":
                        vsyn[n[0]].send(note=n[1], vel=0)
                    resolve_overlaps(n)
                    snd_pattern()
                    draw_roll()
        roll.set_clip(W, ROLL_H)
        roll.on_touch = roll_touch
        draw_roll()
        snd_fx()
        snd_transport(False)      # armed, silent until play — our slots only

        # ---------------- patch chooser overlay (gamma's sound chooser,
        # holding all 257 patches under Juno / DX7 headers). Lazy: ~520
        # nodes it should not hold at boot.
        chooser = surfer.group(0, 0)
        chooser_for = [0]
        chooser_title = [None]
        chooser_bar = [None, 0]
        ROWH = 30

        def build_chooser():
            chooser.add(surfer.rect(160, 30, 704, 508, C_PANEL))
            title = surfer.label("pick a patch", 180, 42, C_TITLE, FONT_BIG)
            chooser.add(title)
            close = surfer.button(770, 40, 80, 30, "close")
            chooser.add(close)
            close.callback = lambda _v: close_chooser()
            lsv = surfer.scrollview(170, 118, 684, 410)
            chooser.add(lsv)
            lbar = surfer.scrollbar(846, 118, 410)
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
                    lsv.add(surfer.label(hdr, 16, y + 8, C_TITLE,
                                         FONT_SMALL))
                    y += ROWH
                r = surfer.rect(8, y + 2, 650, ROWH - 4, C_LIST)
                lsv.add(r)
                lb = surfer.label(patch_line(idx) + "  " + PNAMES[idx],
                                  20, y + 8, C_TEXT, FONT_SMALL)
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
            bw = 684 // max(1, len(banks))
            for i, (bname, by) in enumerate(banks):
                b = surfer.button(170 + i * bw, 82, bw - 6, 28, bname)
                chooser.add(b)
                b.callback = lambda _v, yy=by: lsv.scroll_to(0, yy)
            return title

        def open_chooser(v):
            if chooser_title[0] is None:
                chooser_title[0] = build_chooser()
            chooser_for[0] = v
            chooser_title[0].set_text("voice %d: pick a patch" % (v + 1))
            root.add(chooser)

        def close_chooser():
            chooser.detach()

        # ---------------- page 2: patterns + fx (gamma9001's layout)
        page2 = surfer.group(0, 52)

        def panel(x, w, title):
            page2.add(surfer.rect(x, 0, w, H - 60, C_PANEL))
            page2.add(surfer.label(title, x + 10, 8, C_TITLE, FONT_SMALL))
            return x

        px = panel(8, 300, "pattern")
        pat_mark = surfer.rect(px + 8, 38, 54, 32, C_MARK)
        page2.add(pat_mark)

        def select_pattern(idx):
            state["pattern"] = idx
            pat_mark.x_pos = px + 8 + (idx % 4) * 56
            pat_mark.y_pos = 38 + (idx // 4) * 36
            draw_roll()
            snd_pattern()

        for i in range(NUM_PATTERNS):
            b = surfer.button(px + 10 + (i % 4) * 56, 40 + (i // 4) * 36,
                              50, 28, str(i + 1))
            page2.add(b)
            b.callback = lambda _v, idx=i: select_pattern(idx)

        copy_b = surfer.button(px + 10, 196, 62, 26, "copy")
        paste_b = surfer.button(px + 78, 196, 62, 26, "paste")
        clear_b = surfer.button(px + 146, 196, 62, 26, "clear")
        for b in (copy_b, paste_b, clear_b):
            page2.add(b)
        clipboard = [[]]

        def copy_cb(_v):
            clipboard[0] = [list(n) for n in cur_pat()]

        def paste_cb(_v):
            state["patterns"][state["pattern"]] = [list(n)
                                                  for n in clipboard[0]]
            draw_roll()
            snd_pattern()

        def clear_cb(_v):
            state["patterns"][state["pattern"]] = []
            draw_roll()
            snd_pattern()
        copy_b.callback = copy_cb
        paste_b.callback = paste_cb
        clear_b.callback = clear_cb

        px = panel(320, 560, "effects")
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
            kx = px + 44 + (i % 5) * 104
            ky = 40 + (i // 5) * 104
            fx_knobs[key] = GKnob(page2, kx, ky, name, lo, hi, dv, fmt,
                                  lambda v, k=key: fx_changed(k, v))

        ECHO_SYNCS = [("1/4", 1), ("1/8", 2), ("1/16", 4), ("1/32", 8)]
        sync_mark = surfer.rect(px + 40, 252, 62, 30, C_MARK)
        sync_mark.hidden = True
        page2.add(sync_mark)
        page2.add(surfer.label("echo sync", px + 320, 260, C_DIM,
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
                    sync_mark.x_pos = px + 40 + i * 70
                    sync_mark.hidden = False
            state["fx"]["echoDelay"] = echo_sync_ms(div)
            fx_knobs["echoDelay"].set(state["fx"]["echoDelay"], fire=False)
            snd_fx()

        def refresh_echo_sync():
            if state["fx"]["echoSync"] is not None:
                set_echo_sync(state["fx"]["echoSync"])

        for i, (lbl, div) in enumerate(ECHO_SYNCS):
            b = surfer.button(px + 42 + i * 70, 254, 58, 26, lbl)
            page2.add(b)
            b.callback = lambda _v, d=div: set_echo_sync(
                None if state["fx"]["echoSync"] == d else d)

        px = panel(900, 116, "global")

        def master_changed(v):
            state["master"] = v
            synth.send(volume=v)
        GKnob(page2, px + 40, 44, "Volume", 0.0, 10.0, 1.0,
              lambda v: "%.1f" % v, master_changed)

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
            # RESET_TIMEBASE restarts the bar for EVERY app on the
            # clock, so it belongs to a start button and nowhere else
            synth.send(reset=amy.RESET_TIMEBASE)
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

        last_col = [-1]

        def set_playhead(col):
            if col == last_col[0]:
                return
            last_col[0] = col
            ph.hidden = False
            ph.x_pos = KEY_W + col * STEP_W
            pos_lbl.set_text("%d.%d" % (col // 8 + 1, col % 8 + 1))

        def _step():
            for _k in surfer.keys():       # drained; this app types nothing
                pass
            # ONE tempo on the machine: adopt what another app set
            if int(synth.tempo()) != state["bpm"]:
                state["bpm"] = int(synth.tempo())
                bpm.set(state["bpm"], fire=False)
            if chooser_bar[0] is not None and chooser_title[0] is not None:
                cbar, csv = chooser_bar[0]
                cbar.set_range(chooser_bar[1], 410, csv.scroll_offset()[1])
            if state["playing"]:
                if SND:
                    set_playhead((synth.seq_tick() % LOOP) // TICK)
                else:                      # silent UI fallback playhead
                    now = time.ticks_ms()
                    if time.ticks_diff(now, state["_next"]) >= 0:
                        set_playhead(state["_step"] % NUM_STEPS)
                        state["_next"] = time.ticks_add(
                            state["_next"], 60000 // state["bpm"] // 2)
                        state["_step"] = (state["_step"] + 1) % NUM_STEPS
            return True

        self.run_frame = _step

    def frame(self):
        return self.run_frame()

    # our sequencer tags outlive the UI unless somebody deletes them
    def closing(self):
        snd_stop_all()
        # sprite FIRST, then image (pixie's closing order)
        try:
            self.roll_spr.destroy()
            self.roll_img.destroy()
        except AttributeError:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Pattern().present()
if __name__ == "__main__":
    ui.run_standalone()
