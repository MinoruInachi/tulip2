# Gamma 9001 — TULIP5's real drum machine. Grown from surfer's UI demo:
# same layout bones (8 channels x 16 steps, ganged knobs, two pages) but
# now it PLAYS — the pattern lives in AMY's C sequencer (one tagged
# periodic event per lit step, zero per-frame Python in the audio path),
# drum sounds come from the Gamma9001 PCM banks (TR-808 kit baked in the
# firmware, 136 more samples mmapped from the drums flash partition),
# and every channel name opens a scrolling chooser over all 155 sounds.
# Skin: the Koblo purple of the web gamma9001 (amy/docs/gamma9001).
#
# Sound mapping: one SYNTH per channel, patched to that channel's PCM
# sample, and per lit step an event of note=root+pitch with pan/vel/filter
# from the channel knobs, on a sequencer slot at tick step*12 (+swing) of
# 192. The synth and slot NUMBERS come from synth.py, not from this file.
# Transport = amy sequencer_run; playhead = synth.seq_tick().
# Web (no AMY at all): the UI runs silent, same as the old demo —
# synth.py drops the sends, so there is only one code path here.
import math
import time
import sys

import surfer

import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
# The rows run to the bottom of the app's screen. They used to stop 36px
# short, on a static black strip, because tulip's `apps` button then
# FLOATED OVER the app at y 566..594 and a button sitting on a
# fast_scroll view is repaired at scroll rate (surf_damage_above).
#
# The task bar replaced that floating chrome, and replacing it is the
# reason the task bar exists: it is a RESERVED strip below APP_H, a
# sibling of the app's group rather than something on top of it, so
# nothing overlaps the view any more and there is nothing to repair. The
# strip was protecting a button that no longer exists, and left 36px of
# black above the bar for its trouble.
ROWS_BOT = H

# tulip5's UI faces, surfer built-ins by name (see tulip.py): Adobe X11
# Helvetica, a real bitmap face at each designed size.
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG
NUM_CH = 8
NUM_STEPS = 16
NUM_PATTERNS = 16
ROW_H = 92

TICK = 12                    # 48 PPQ -> a 16th is 12 ticks
LOOP = NUM_STEPS * TICK

# The AMY numbers this app plays on are ALLOCATED, not picked. One synth
# per channel and one sequencer slot per pad — 128 of them, which is
# half the machine's slots, and when they were written in by hand as
# "tags 0..127" they overlapped parallax's song (tags 100+) exactly. Two
# apps can be alive at once here; that is the whole point of the app
# model, and it means the numbers cannot be a constant in either file.
#
# A CHANNEL IS A SYNTH WHOSE PATCH IS ITS SAMPLE. `patch_string` takes
# the same wire code a baked patch is written in, and one PCM osc of it
# is `v0w7p<preset>Z` — which is, letter for letter, what one drum of
# amy's own kit patches (384..390) is made of. So a channel holds its
# sound the way any instrument holds a patch, and eight channels are
# eight instruments playing eight different banks at once.
#
# WHY NOT THE KIT PATCHES THEMSELVES: a kit exposes only the presets
# somebody wrote a note command for — 96 of these 155 sounds, with two
# whole banks (Extras, Acoustic Percussion) having no kit at all — and
# in a kit the NOTE picks the drum, which is the one thing the Pit knob
# (±24 semitones off the sample's own root) needs it not to do.
#
# WHY polyphony=1: a repeated note-on for the same note re-uses its
# voice, so more voices buy a drum machine nothing — measured, four hits
# 60 ms apart render identically at 1 voice and at 4. A hi-hat chokes
# itself here exactly as it did on one osc, which is what an 808 does.
#
# NOTE there is no mute here at all: gamma9001 deliberately keeps playing
# while you are in another app (that is what "backgrounded apps are fully
# suspended, but anything in C carries on" buys you), so it has no
# deactivate hook — only quit, which releases.
amy = synth.amy              # constants (PCM, FILTER_LPF); sends go below
SND = synth.live()
snd = synth.Group("gamma9001")
seq = snd.Seq(NUM_CH * NUM_STEPS)


def pcm_patch(preset):
    """The wire code for one PCM osc — a single drum out of a kit."""
    return "v0w7p%dZ" % preset


def _slot(ch, step):
    return (ch << 4) | step


try:
    from gamma_sounds import SOUNDS      # (name, preset, root, bank_hdr)
except ImportError:
    SOUNDS = [("909 Kick", 19, 60, None), ("909 Snare", 20, 60, None),
              ("909 Clap", 21, 60, None), ("Conga", 3, 60, None),
              ("909 CH", 22, 60, None), ("909 OH", 23, 60, None),
              ("Cowbell", 8, 60, None), ("909 Ride", 24, 60, None)]

# default kit: the web app's (909 core + 808 color), by manifest name
_DEF_NAMES = ["909BD", "909SD", "909CLAP", "TR-808 Conga Mid",
              "909HH", "909OH", "TR-808 Cowbell", "909RIDE"]
_FIRST_REAL = next(i for i, s_ in enumerate(SOUNDS) if s_[0])


def _find_sound(frag):
    for i, (name, _p, _r, hdr) in enumerate(SOUNDS):
        if name and frag.lower() in name.lower():
            return i
    return _FIRST_REAL       # never a bank-header row


DEFAULT_KIT = [_find_sound(n) for n in _DEF_NAMES]

# The eight channel instruments, each patched to the sample it starts on.
# Allocated at import beside `seq` above rather than in build(), because
# a channel's synth NUMBER is part of the sound path — every sequencer
# event names it — and snd_preview() can be reached before build() has
# finished laying the panel out.
chans = [snd.Synth(polyphony=1, patch_string=pcm_patch(SOUNDS[s][1]))
         for s in DEFAULT_KIT]

# ---- the Koblo purple (amy/docs/gamma9001/style.css) ----
C_BG = surfer.rgb(26, 18, 38)              # #1a1226
C_ROW = [surfer.rgb(50, 37, 81), surfer.rgb(61, 47, 99)]   # #322551/#3d2f63
C_PANEL = surfer.rgb(45, 33, 74)
C_TOP = surfer.rgb(68, 52, 101)            # #443465
C_TEXT = surfer.rgb(232, 224, 244)         # #e8e0f4
C_DIM = surfer.rgb(202, 191, 228)          # #cabfe4
C_TITLE = surfer.rgb(255, 177, 77)         # #ffb14d (the 9001 orange)
C_VAL = surfer.rgb(255, 206, 138)          # #ffce8a
C_PAD = [surfer.rgb(36, 26, 62),           # off  #241a3e
         surfer.rgb(255, 140, 26),         # hit  #ff8c1a
         surfer.rgb(255, 106, 77)]         # accent #ff6a4d
C_PAD_BEAT = surfer.rgb(44, 32, 80)        # #2c2050
C_PAD_PLAY = surfer.rgb(160, 140, 200)     # #a08cc8 playhead
C_MARK = surfer.rgb(122, 107, 163)         # #7a6ba3
C_LIST = surfer.rgb(23, 16, 43)            # #17102b chooser rows
C_LIST_SEL = surfer.rgb(85, 68, 127)       # #55447f

LOG_CUT_MIN = math.log(50, 2)
LOG_CUT_MAX = math.log(16000, 2)


def fmt_hz(v):
    hz = int(2 ** v)
    if hz >= 15800:
        return "OPEN"
    if hz >= 1000:
        return "%.1fk" % (hz / 1000)
    return str(hz)


# per-channel knob defs: (label, lo, hi, default, fmt) — from the web app
CH_KNOB_DEFS = [
    ("Pit", -24, 24, 0, lambda v: "%+d" % int(round(v))),
    ("Pan", 0.0, 1.0, 0.5, lambda v: "%.2f" % v),
    ("Vol", 0.0, 1.2, 0.8, lambda v: "%.2f" % v),
    ("Cut", LOG_CUT_MIN, LOG_CUT_MAX, LOG_CUT_MAX, fmt_hz),
    ("Res", 0.1, 8.0, 0.7, lambda v: "%.2f" % v),
]

state = {
    "bpm": 120, "shuffle": 0.0, "master": 1.0, "playing": False,
    "fx": {"reverb": 0.0, "liveness": 0.85, "chorus": 0.0, "echo": 0.0,
           "echoDelay": 250, "echoFb": 0.3, "echoSync": None,
           "eqL": 0.0, "eqM": 0.0, "eqH": 0.0},
    "pattern": 0, "step": 0,
    "patterns": [[[0] * NUM_STEPS for _ in range(NUM_CH)]
                 for _ in range(NUM_PATTERNS)],
    "channels": [dict([(d[0], d[3]) for d in CH_KNOB_DEFS],
                      sample=DEFAULT_KIT[c]) for c in range(NUM_CH)],
}


# ------------------------------------------------------------------ sound
def snd_step(ch, step):
    """(Re)write the sequencer event for one step of one channel; a step
    that's off deletes its tag. This is the whole audio path — the C
    sequencer replays these on its own clock."""
    slot = _slot(ch, step)
    v = state["patterns"][state["pattern"]][ch][step]
    if not v:
        seq.clear(slot)
        return
    c = state["channels"][ch]
    name, preset, root, _ = SOUNDS[c["sample"]]
    tick = step * TICK
    if step % 2 == 1:
        tick += int(TICK * 0.5 * state["shuffle"])
    cut = 2 ** c["Cut"]
    # The sample is the channel's PATCH, so an event carries no wave and no
    # preset — only how to strike it. `note` is still the sample's own root
    # plus the Pit knob, which is why a channel that changes sample rewrites
    # its steps: the root moved, even though the patch is what holds it.
    kw = {"synth": chans[ch].number,
          "note": root + int(round(c["Pit"])),
          "vel": c["Vol"] * (1.5 if v == 2 else 1.0),
          "pan": c["Pan"]}
    if cut < 15800:
        kw["filter_type"] = amy.FILTER_LPF
        kw["filter_freq"] = int(cut)
        kw["resonance"] = c["Res"]
    seq.set(slot, tick=tick, period=LOOP, **kw)


def snd_channel(ch):
    for st in range(NUM_STEPS):
        snd_step(ch, st)


def snd_pattern():
    for ch in range(NUM_CH):
        snd_channel(ch)


def snd_sample(ch):
    """Re-patch a channel to the sample it now holds. One send, and every
    sequencer event already written for this channel keeps playing —
    they name the synth, not the sound."""
    c = state["channels"][ch]
    name, preset, root, _ = SOUNDS[c["sample"]]
    chans[ch].send(patch_string=pcm_patch(preset))


def snd_preview(ch):
    """One immediate hit with the channel's current settings."""
    c = state["channels"][ch]
    name, preset, root, _ = SOUNDS[c["sample"]]
    chans[ch].send(note=root + int(round(c["Pit"])),
                   vel=c["Vol"], pan=c["Pan"])


# The FX rack, the tempo and the transport are AMY-wide — one reverb, one
# clock — so they go out unallocated. An app that changes them owns
# putting them back the way it wants them; nobody owns them outright.
def snd_fx():
    """Mirror of the web app's applyFx(), same wire values."""
    x = state["fx"]
    synth.send(reverb=[x["reverb"], x["liveness"], 0.5, 3000])
    synth.send(chorus=[x["chorus"]])
    synth.send(echo=[x["echo"], x["echoDelay"], 743, x["echoFb"], 0])
    synth.send(eq=[x["eqL"], x["eqM"], x["eqH"]])


def snd_transport(on):
    """Play/stop owns OUR SLOTS, not the machine's clock.

    sequencer_run=0 stops every app on the transport, and the whole point
    of leaving this running while you go somewhere else is that it stays
    in step with what is over there. So stopping mutes the Seq — the
    slots go away and are remembered, editing a pad while stopped is
    recorded, and play writes the lot back."""
    if on:
        seq.unmute()
        synth.send(sequencer_run=1)   # idempotent: the clock always runs
    else:
        seq.mute()
        for c in chans:
            c.all_off()


def snd_stop_all():
    """Quit: hand the slots and the synths back, and leave the global
    transport running — parallax's song is on the same clock and did not
    ask to be stopped just because the drum machine closed."""
    snd.release()
    synth.send(sequencer_run=1)


# ------------------------------------------------------------------ ui
def tappable(node, fn):
    """Call fn() on a tap (release near the press) — drags stay scrolls."""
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
    """Ganged knob: dial + name + live readout in real units."""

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


class Pad:
    """One step cell: tap cycles off/hit/accent — and rewrites its
    sequencer event on the spot."""

    def __init__(self, parent, x, y, ch, step):
        self.ch, self.step = ch, step
        self.lit = False
        self.node = surfer.rect(x, y, 34, 44, C_PAD[0])
        parent.add(self.node)
        tappable(self.node, self.cycle)
        self.refresh()

    def val(self):
        return state["patterns"][state["pattern"]][self.ch][self.step]

    def cycle(self):
        pat = state["patterns"][state["pattern"]]
        pat[self.ch][self.step] = (pat[self.ch][self.step] + 1) % 3
        snd_step(self.ch, self.step)
        self.refresh()

    def refresh(self):
        v = self.val()
        if v:
            c = C_PAD[v]
        elif self.lit:
            c = C_PAD_PLAY
        elif self.step % 4 == 0:
            c = C_PAD_BEAT
        else:
            c = C_PAD[0]
        self.node.set_color(c)


class Gamma9001(ui.App):
    def build(self):
        # Only bring the screen up when we ARE the program. Imported by a
        # host (tulip mode: `import gamma9001` at the REPL) the screen is
        # already live, and surfer.init() on a live scene is the SOFT-RESET
        # path — surf_deinit() then rebuild — which invalidates every node
        # the host still holds. Tulip's console is one of them, so ^C out of
        # the app used to land on a REPL that could no longer draw.
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))

        # ---------------- top bar
        root.add(surfer.rect(0, 0, W, 48, C_TOP))
        # two labels, one word: the second is placed from the FIRST's
        # measured width, so the wordmark survives a change of face
        g1 = surfer.label("Gamma", 16, 8, C_TEXT, FONT_BIG)
        root.add(g1)
        root.add(surfer.label("9001", 16 + g1.w + 8, 8, C_TITLE, FONT_BIG))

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
                pass                      # bpm knob fires once during build

        bpm = GKnob(root, 530, 3, "", 60, 240, 120,
                    lambda v: "bpm %d" % int(v), bpm_changed)
        bpm.val.x_pos = 578
        bpm.val.y_pos = 16
        bpm.val.set_wrap(90)
        bpm.val.set_align(surfer.ALIGN_LEFT)

        # left of the task bar (switch/quit live at the top right now)
        page_btn = surfer.button(720, 9, 128, 30, "controls >")
        root.add(page_btn)

        # ---------------- page 1: channel rows
        #
        # The rows stop short of the bottom, and that is a PERFORMANCE rule,
        # not a layout preference. A fast_scroll view shifts pixels with the
        # hal, and everything painted ABOVE the shifted rect then has to be
        # repaired (surf_damage_above — the fix that stopped tulip's task bar
        # smearing). This view used to run to y=600, which contained tulip's
        # floating `apps` button, so every scrolled frame re-damaged the
        # chrome at scroll rate — the same thing that had parallax at 24 fps.
        # It now ends at APP_H, where the task bar begins: the bar is a
        # sibling BELOW the app rather than an overlay on it, so the shift
        # and the chrome no longer intersect and neither pays for the other.
        # W - 16, not W: the rows already leave a 16px gutter, and the
        # scrollbar lives in it. A fast_scroll view shifts pixels with the
        # hal, and everything painted ABOVE the shifted rect must then be
        # repaired — so a full-width view put the bar over its own shift and
        # repainted it at scroll rate. Measured: 43-67ms/frame full-width,
        # 24-39ms with the gutter, 4.8-7.8ms with no bar at all.
        sv = surfer.scrollview(0, 52, W - 16, ROWS_BOT - 52)
        root.add(sv)
        sv.fast_scroll(True)
        # the rows already leave a 16px gutter on the right (they are W - 16
        # wide); this is what it was for
        # No scrollbar on the rows. It is opt-in (surfer never adds one), and
        # a FULL-HEIGHT bar over a fast_scroll view is the most expensive kind
        # there is: it is repainted every frame the thumb moves, and a
        # stretched 9-patch costs one hal op per source tile. Measured on the
        # P4X, dragging the rows: 43-67ms/frame with it, 4.8-7.8ms without.
        # The rows are eight big obvious things — you can see where you are.
        # The sound chooser keeps its bar: 155 rows, and there the position
        # is genuinely not guessable.

        pads = []
        name_lbls = []
        for ch in range(NUM_CH):
            y = ch * ROW_H
            sv.add(surfer.rect(0, y, W - 16, ROW_H - 4, C_ROW[ch % 2]))
            nm = surfer.label(SOUNDS[state["channels"][ch]["sample"]][0][:14],
                              10, y + 36, C_TITLE, FONT_SMALL)
            sv.add(nm)
            name_lbls.append(nm)
            tappable(nm, lambda c=ch: open_chooser(c))
            for i, (lbl, lo, hi, dv, fmt) in enumerate(CH_KNOB_DEFS):
                kx = 130 + i * 50

                def on_change(v, c=ch, key=CH_KNOB_DEFS[i][0]):
                    state["channels"][c][key] = v
                    snd_channel(c)
                GKnob(sv, kx, y + 2, lbl, lo, hi, dv, fmt, on_change)
            row_pads = []
            for st in range(NUM_STEPS):
                row_pads.append(Pad(sv, 396 + st * 38, y + 22, ch, st))
            pads.append(row_pads)

        # starter beat: four-on-the-floor + snare + hats
        pat0 = state["patterns"][0]
        for st in range(0, 16, 4):
            pat0[0][st] = 2 if st == 0 else 1
        for st in (4, 12):
            pat0[1][st] = 1
        for st in range(0, 16, 2):
            pat0[4][st] = 1
        for row in pads:
            for p in row:
                p.refresh()
        snd_pattern()
        snd_fx()
        snd_transport(False)      # armed, silent until play — mutes OUR slots
                                  # only, so opening this does not stop a
                                  # tb303 that is already running

        # ---------------- sound chooser overlay (scrolling list of all 155)
        chooser = surfer.group(0, 0)
        chooser_for = [0]
        ROWH = 30

        def build_chooser():
            chooser.add(surfer.rect(160, 30, 704, 540, C_PANEL))
            title = surfer.label("pick a sound", 180, 42, C_TITLE,
                                 FONT_BIG)
            chooser.add(title)
            close = surfer.button(770, 40, 80, 30, "close")
            chooser.add(close)
            close.callback = lambda _v: close_chooser()
            lsv = surfer.scrollview(170, 118, 684, 442)
            chooser.add(lsv)
            # a bar for the 155-sound list. Same widget the console and the
            # editor use; here the unit is pixels rather than rows or lines,
            # which is the point of it not knowing what it scrolls.
            lbar = surfer.scrollbar(846, 118, 442)
            chooser.add(lbar)
            lbar.callback = lambda pos: lsv.scroll_to(0, int(pos))
            chooser_bar[0] = (lbar, lsv)
            y = 0
            banks = []                        # (bank name, list y of its header)
            for idx, (name, preset, root_n, hdr) in enumerate(SOUNDS):
                if name is None:
                    banks.append((hdr, y))
                    lsv.add(surfer.label(hdr, 16, y + 8, C_TITLE, FONT_SMALL))
                    y += ROWH
                    continue
                r = surfer.rect(8, y + 2, 650, ROWH - 4, C_LIST)
                lsv.add(r)
                lb = surfer.label(name, 20, y + 8, C_TEXT, FONT_SMALL)
                lsv.add(lb)

                def pick(i=idx, rr=r):
                    ch = chooser_for[0]
                    state["channels"][ch]["sample"] = i
                    name_lbls[ch].set_text(SOUNDS[i][0][:14])
                    snd_sample(ch)      # the channel's PATCH is the sound
                    snd_channel(ch)     # ...its steps only for the new root
                    snd_preview(ch)
                # tap on the text must also pick (sibling label eats the hit)
                tappable(r, pick)
                tappable(lb, pick)
                y += ROWH
            # kit shortcuts: one button per bank, jump the list to its header
            chooser_bar[1] = y                # total list height, in pixels
            bw = 684 // max(1, len(banks))
            for i, (bname, by) in enumerate(banks):
                short = bname.replace("Roland ", "")[:9]
                b = surfer.button(170 + i * bw, 82, bw - 6, 28, short)
                chooser.add(b)
                b.callback = lambda _v, yy=by: lsv.scroll_to(0, yy)
            return title

        # built lazily on first open: ~330 nodes it shouldn't hold at boot
        chooser_title = [None]
        chooser_bar = [None, 0]           # (bar, scrollview), list height

        def open_chooser(ch):
            if chooser_title[0] is None:
                chooser_title[0] = build_chooser()
            chooser_for[0] = ch
            chooser_title[0].set_text("channel %d: pick a sound" % (ch + 1))
            root.add(chooser)

        def close_chooser():
            chooser.detach()

        # ---------------- page 2: patterns + fx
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
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()

        for i in range(NUM_PATTERNS):
            b = surfer.button(px + 10 + (i % 4) * 56, 40 + (i // 4) * 36, 50, 28,
                              str(i + 1))
            page2.add(b)
            b.callback = lambda _v, idx=i: select_pattern(idx)

        copy_b = surfer.button(px + 10, 196, 62, 26, "copy")
        paste_b = surfer.button(px + 78, 196, 62, 26, "paste")
        clear_b = surfer.button(px + 146, 196, 62, 26, "clear")
        for b in (copy_b, paste_b, clear_b):
            page2.add(b)
        clipboard = [[0] * NUM_STEPS for _ in range(NUM_CH)]

        def copy_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                clipboard[c] = list(pat[c])

        def paste_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                pat[c] = list(clipboard[c])
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()

        def clear_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                for s in range(NUM_STEPS):
                    pat[c][s] = 0
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()
        copy_b.callback = copy_cb
        paste_b.callback = paste_cb
        clear_b.callback = clear_cb

        def shuffle_changed(v):
            state["shuffle"] = v
            snd_pattern()
        GKnob(page2, px + 34, 260, "shuffle", 0.0, 0.6, 0.0,
              lambda v: "%d%%" % int(v * 100), shuffle_changed)

        px = panel(320, 560, "effects")
        # (label, fx key, lo, hi, default, fmt) — exactly the web app's defs
        fx_defs = [
            ("Reverb", "reverb", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Livens", "liveness", 0.0, 1.0, 0.85, lambda v: "%.2f" % v),
            ("Chorus", "chorus", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Echo", "echo", 0.0, 1.0, 0.0, lambda v: "%.2f" % v),
            ("Time", "echoDelay", 20.0, 743.0, 250.0, lambda v: "%dms" % int(v)),
            ("Feedbk", "echoFb", 0.0, 0.95, 0.3, lambda v: "%.2f" % v),
            ("EQ Lo", "eqL", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
            ("EQ Mid", "eqM", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
            ("EQ Hi", "eqH", -15.0, 15.0, 0.0, lambda v: "%+.1fdB" % v),
        ]
        fx_knobs = {}

        def fx_changed(key, v):
            state["fx"][key] = int(v) if key == "echoDelay" else v
            if key == "echoDelay":
                set_echo_sync(None, from_knob=True)   # manual move unsyncs
            snd_fx()

        for i, (name, key, lo, hi, dv, fmt) in enumerate(fx_defs):
            kx = px + 44 + (i % 5) * 104
            ky = 40 + (i // 5) * 104
            fx_knobs[key] = GKnob(page2, kx, ky, name, lo, hi, dv, fmt,
                                  lambda v, k=key: fx_changed(k, v))

        # echo tempo sync (the web's 1/4..1/32 buttons): re-tap unsyncs,
        # manual Time knob moves unsync, bpm changes retune a synced delay
        ECHO_SYNCS = [("1/4", 1), ("1/8", 2), ("1/16", 4), ("1/32", 8)]
        sync_mark = surfer.rect(px + 40, 252, 62, 30, C_MARK)
        sync_mark.hidden = True
        page2.add(sync_mark)
        page2.add(surfer.label("echo sync", px + 320, 260, C_DIM, FONT_SMALL))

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
        page2.add(surfer.label("%d\nsounds" %
                               sum(1 for s_ in SOUNDS if s_[0]),
                               px + 16, 160, C_DIM, FONT_SMALL))

        # ---------------- page switching
        current = ["pattern"]

        def show_page(which):
            current[0] = which
            if which == "pattern":
                page2.detach()
                root.add(sv)
                page_btn.label = "controls >"
            else:
                sv.detach()
                root.add(page2)
                page_btn.label = "< pattern"

        page_btn.callback = lambda _v: show_page(
            "controls" if current[0] == "pattern" else "pattern")

        # ---------------- transport + playhead
        def play_cb(_v):
            state["playing"] = True
            # RESET_TIMEBASE restarts the bar for EVERY app on the clock, so
            # it belongs to a start button and nowhere else
            synth.send(reset=amy.RESET_TIMEBASE)
            snd_transport(True)
            state["_next"] = time.ticks_ms()
            state["step"] = 0

        def stop_cb(_v):
            state["playing"] = False
            snd_transport(False)
            set_playhead(-1)
            pos_lbl.set_text("1.1")
        play.callback = play_cb
        stop.callback = stop_cb

        lit_col = [-1]

        def set_playhead(col):
            old = lit_col[0]
            if old == col:
                return
            lit_col[0] = col
            for row in pads:
                if old >= 0:
                    row[old].lit = False
                    row[old].refresh()
                if col >= 0:
                    row[col].lit = True
                    row[col].refresh()

        # ---------------- main loop
        try:
            import os
            shot = os.getenv("SURF_SHOT")
        except (ImportError, AttributeError):
            shot = None
        self.frames = 0

        def _step():
            for k in surfer.keys():
                pass
            # there is ONE tempo on the machine and another music app may have
            # moved it — adopt rather than fight, so the readout is not a lie
            # about what this pattern is actually running at
            if int(synth.tempo()) != state["bpm"]:
                state["bpm"] = int(synth.tempo())
                bpm.set(state["bpm"], fire=False)   # adopting, not setting
            if chooser_bar[0] is not None and chooser_title[0] is not None:
                # NOT `bar, sv = ...`: assigning sv here would make it local to
                # _step and shadow the rows scrollview read just above
                cbar, csv = chooser_bar[0]
                cbar.set_range(chooser_bar[1], 442, csv.scroll_offset()[1])
            if state["playing"]:
                if SND:
                    col = (synth.seq_tick() % LOOP) // TICK
                    set_playhead(col)
                    pos_lbl.set_text("%d.%d" % (col // 4 + 1, col % 4 + 1))
                else:                          # silent UI fallback playhead
                    now = time.ticks_ms()
                    if time.ticks_diff(now, state["_next"]) >= 0:
                        step = state["step"]
                        set_playhead(step)
                        pos_lbl.set_text("%d.%d" % (step // 4 + 1, step % 4 + 1))
                        state["_next"] = time.ticks_add(
                            state["_next"], 60000 // state["bpm"] // 4)
                        state["step"] = (step + 1) % NUM_STEPS

            if shot:
                self.frames += 1
                if self.frames == 2:
                    play_cb(1)
                elif self.frames == 40:
                    surfer.screenshot(shot + "_p1.ppm")
                    show_page("controls")
                elif self.frames == 60:
                    surfer.screenshot(shot + "_p2.ppm")
                    return False
            return True

        self.run_frame = _step

    def frame(self):
        return self.run_frame()

    # our sequencer tags outlive the UI unless somebody deletes them, and
    # AMY keeps playing them
    def closing(self):
        snd_stop_all()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Gamma9001().present()
if __name__ == "__main__":
    ui.run_standalone()
