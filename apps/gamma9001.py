# Gamma 9001 — Tulip 2's real drum machine. Grown from surfer's UI demo:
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
# from the channel knobs, on a sequencer slot at tick phase+step*12
# (+swing) of 192 — the phase is where play said "the bar starts now".
# The synth and slot NUMBERS come from synth.py, not from this file.
# Transport = amy sequencer_run; playhead = synth.seq_tick() minus phase.
# Web (no AMY at all): the UI runs silent, same as the old demo —
# synth.py drops the sends, so there is only one code path here.
import math
import os
import time
import sys

import surfer

import beatexport
import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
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

# tulip2's UI faces, surfer built-ins by name (see tulip.py): Adobe X11
# Helvetica, a real bitmap face at each designed size.
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG
NUM_CH = 8
NUM_STEPS = 16
NUM_PATTERNS = 16
ROW_H = F(92)

TICK = 12                    # 48 PPQ -> a 16th is 12 ticks
LOOP = NUM_STEPS * TICK      # the 16-step loop; a short pattern loops
                             # at cur_len() * TICK instead

# Pad column geometry — one source for the rows AND the length strip
# above them, or the strip's taps drift off the columns they name.
PAD_X = F(396)
PAD_PITCH = F(38)
PAD_W = F(34)
LEN_Y = F(52)                # the strip: between the top bar and the rows
LEN_H = F(30)
LEN_W = (NUM_STEPS - 1) * PAD_PITCH + PAD_W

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

# ---- KIT MODE (A/B prototype) --------------------------------------
# The same eight channels played through ONE synth holding a GENERATED
# drum kit: a patch string in exactly the shape of amy's kit 384 — per
# channel an osc config (v<ch>w7p<preset>) and an `io` note-command
# install mapping note KIT_NOTE0+ch to that channel's osc. Flip LIVE at
# the prompt, mid-playback:
#
#     import gamma9001; gamma9001.use_kit(True)   # ...and (False) back
#
# Per-hit expression is unchanged — amy's kit path copies the incoming
# event UNDER the drum's template, so vel/pan/filter land on that hit's
# own osc — with two translations, both calibrated against the pinned
# amy (BENCH.md):
#   * Pit rides as freq = 440 * 2^(Pit/12). With the template carrying
#     the sample's own root note, a per-hit freq multiplies against a
#     440 Hz reference, so the knob is root-independent here.
#   * vel crosses amy's MIDI detour as 7 bits scaled by the mapping's
#     max, so an event carries vel/VEL_MAX against a mapping max of
#     VEL_MAX — Vol's 1.2 ceiling times the 1.5 accent. Freq is stated
#     on EVERY hit (like pan) because voice state is sticky: a param
#     the next hit does not restate is a param it inherits.
KIT_NOTE0 = 36                 # channel ch answers note KIT_NOTE0 + ch
VEL_MAX = 1.8                  # Vol max 1.2 * accent 1.5
kitsyn = None                  # allocated on first use_kit(True)


def kit_string():
    """The kit patch, generated from the channels' CURRENT samples."""
    parts = []
    for ch in range(NUM_CH):
        _n, preset, root, _h = SOUNDS[state["channels"][ch]["sample"]]
        parts.append("v%dw7p%dZ" % (ch, preset))
        parts.append("io%d,0,0,%.2f,0,v%dn%dl%%vi%%iZZ"
                     % (KIT_NOTE0 + ch, VEL_MAX, ch, root))
    return "".join(parts)


def use_kit(on):
    """A/B: True plays the pattern through the one kit synth, False
    through the eight per-channel instruments. Live — the events are
    rewritten in place and the mode being left rings out its decays."""
    global kitsyn
    on = bool(on)
    if on and kitsyn is None:
        # flags 3 = NOTES_VIA_MIDI (the kit path) + IGNORE_NOTE_OFFS,
        # kit 384's own header; synth.py ORs in the no-note-warn bit.
        kitsyn = snd.Synth(polyphony=1, patch_string=kit_string(),
                           synth_flags=3)
    if state["kit"] == on:
        return
    state["kit"] = on
    snd_pattern()
    print("gamma9001: %s" % (
        "KIT synth %d, notes %d..%d" % (kitsyn.number, KIT_NOTE0,
                                        KIT_NOTE0 + NUM_CH - 1)
        if on else "per-channel instruments"))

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
C_SEL = surfer.rgb(255, 214, 64)           # #ffd640 — the SELECTED ring:
# the mark rect sits 2px proud of its button on every side, so its
# colour IS the outline, and the old panel-adjacent purple read as no
# selection at all
# Steps past the pattern's length: DIMMED, NOT CLEARED — the state keeps,
# so lengthening again is non-destructive. A lit pad out there still
# shows which of hit/accent it is holding, just quieter about it.
C_PAD_OVER = [surfer.rgb(26, 19, 44),      # off, out of the loop
              surfer.rgb(122, 72, 22),     # a kept hit
              surfer.rgb(122, 58, 44)]     # a kept accent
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
    "kit": False,      # play through the ONE generated kit synth — use_kit()
    "bpm": 120, "shuffle": 0.0, "master": 1.0, "playing": False,
    "fx": {"reverb": 0.0, "liveness": 0.85, "chorus": 0.0, "echo": 0.0,
           "echoDelay": 250, "echoFb": 0.3, "echoSync": None,
           "eqL": 0.0, "eqM": 0.0, "eqH": 0.0},
    "pattern": 0, "step": 0,
    "phase": 0,        # absolute tick of step 0 — set by the play button
    "patterns": [[[0] * NUM_STEPS for _ in range(NUM_CH)]
                 for _ in range(NUM_PATTERNS)],
    # per PATTERN, because a 7-long pattern 1 beside a 15-long pattern 2
    # is the point; 16 is the default and the maximum
    "lengths": [NUM_STEPS] * NUM_PATTERNS,
    "channels": [dict([(d[0], d[3]) for d in CH_KNOB_DEFS],
                      sample=DEFAULT_KIT[c]) for c in range(NUM_CH)],
}


# ------------------------------------------------------------------ sound
def cur_len():
    """The CURRENT pattern's length in steps, 1..16."""
    return state["lengths"][state["pattern"]]


def snd_step(ch, step):
    """(Re)write the sequencer event for one step of one channel; a step
    that's off — or past the pattern's length — deletes its tag. This is
    the whole audio path: the C sequencer replays these on its own
    clock, and a short pattern loops because every kept event's period
    IS the length, not because any Python counts."""
    slot = _slot(ch, step)
    v = state["patterns"][state["pattern"]][ch][step]
    if not v or step >= cur_len():
        seq.clear(slot)
        return
    c = state["channels"][ch]
    name, preset, root, _ = SOUNDS[c["sample"]]
    tick = state["phase"] + step * TICK
    if step % 2 == 1:
        tick += int(TICK * 0.5 * state["shuffle"])
    cut = 2 ** c["Cut"]
    vel = c["Vol"] * (1.5 if v == 2 else 1.0)
    if state["kit"]:
        # One synth, the note picks the channel's drum, and Pit rides as
        # freq against the kit path's 440 Hz reference (see KIT MODE).
        kw = {"synth": kitsyn.number,
              "note": KIT_NOTE0 + ch,
              "vel": min(1.0, vel / VEL_MAX),
              "freq": 440.0 * 2 ** (int(round(c["Pit"])) / 12),
              "pan": c["Pan"]}
    else:
        # The sample is the channel's PATCH, so an event carries no wave
        # and no preset — only how to strike it. `note` is still the
        # sample's own root plus the Pit knob, which is why a channel
        # that changes sample rewrites its steps: the root moved, even
        # though the patch is what holds it.
        kw = {"synth": chans[ch].number,
              "note": root + int(round(c["Pit"])),
              "vel": vel,
              "pan": c["Pan"]}
    if cut < 15800:
        kw["filter_type"] = amy.FILTER_LPF
        kw["filter_freq"] = int(cut)
        kw["resonance"] = c["Res"]
    seq.set(slot, tick=tick, period=cur_len() * TICK, **kw)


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
    if kitsyn is not None:
        # The kit synth mirrors the channels whenever it exists, so an
        # A/B flip mid-session plays what the chooser now shows. A
        # re-store REPLACES the slot and the note mappings (amy's
        # midi_store_mapping frees the old one per code).
        kitsyn.send(patch_string=kit_string(), synth_flags=3)


def snd_preview(ch):
    """One immediate hit with the channel's current settings."""
    c = state["channels"][ch]
    name, preset, root, _ = SOUNDS[c["sample"]]
    if state["kit"]:
        kitsyn.send(note=KIT_NOTE0 + ch,
                    vel=min(1.0, c["Vol"] / VEL_MAX),
                    freq=440.0 * 2 ** (int(round(c["Pit"])) / 12),
                    pan=c["Pan"])
    else:
        chans[ch].send(note=root + int(round(c["Pit"])),
                       vel=c["Vol"], pan=c["Pan"])


# The FX rack and the volume knob are THIS APP'S BUS now (synth.Group
# holds one of AMY's 16), so the rack only colours gamma's own drums —
# a tb303 next door keeps its own reverb. Only the tempo and the
# transport are still machine-wide: one clock.
def snd_fx():
    """Mirror of the web app's applyFx(), same wire values — aimed at
    gamma's own bus rather than at the machine."""
    x = state["fx"]
    snd.fx(reverb=[x["reverb"], x["liveness"], 0.5, 3000])
    snd.fx(chorus=[x["chorus"]])
    snd.fx(echo=[x["echo"], x["echoDelay"], 743, x["echoFb"], 0])
    snd.fx(eq=[x["eqL"], x["eqM"], x["eqH"]])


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


# ------------------------------------------------- export: a beat is a .py
# The pattern as a MODULE somebody else's app imports: drop beats.py in a
# game's folder, `import beats`, `beats.start()` in build and the drums
# play from AMY's C sequencer with no per-frame call — update() exists
# for VISUALS (the current step), not for sound. Self-contained: it
# allocates its own synths and slots through synth.py under its own
# module name, so it runs beside gamma9001 itself, or a tb303, without
# either knowing.
#
# THE RUNTIME IT SPLICES IS beatexport's, shared with pattern's export
# (and with whoever grows the button next), so the one API —
# start/pattern/transpose/volume/fade_out/stop/update/release — cannot
# drift between exporters. What goes out is what the sound needs: bpm
# (start() asserts it, tempo=False opts out) and shuffle travel; the FX
# rack does not — it lives on gamma's own bus now, and the exported
# beat gets a bus of its own to put effects on. Only patterns with a
# lit step are exported, and only the channels those patterns use — an
# importer should not pay eight synths for a kick and a hat. One
# sequencer slot per STEP, not per pad: every channel hitting that tick
# rides one tag as set_many() payload, so a whole beat costs at most 16
# of the machine's 1024 slots.

def export_text(name, full=False):
    """The exported module's source, or None with nothing lit anywhere.
    Pattern keys are the UI's 1-based button numbers, so what you see on
    the pattern page is what a game passes to pattern().

    `full` is the QUIT-SAVE's mode — the same format carrying the whole
    session: every channel (a kit tuned before a pad is lit is worth
    coming back to), the FX rack and the level, and it never bails on
    empty. import reads either shape."""
    pats = [p for p in range(NUM_PATTERNS)
            if any(any(row) for row in state["patterns"][p])]
    if not pats and not full:
        return None
    if full:
        used = list(range(NUM_CH))
        first = state["pattern"] + 1
    else:
        used = [ch for ch in range(NUM_CH)
                if any(state["patterns"][p][ch][st]
                       for p in pats for st in range(NUM_STEPS))]
        first = pats[0] + 1
    out = [
        '"""%s -- a Gamma 9001 pattern, exported from Tulip 2.' % name,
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
        "SHUFFLE = %s" % repr(round(state["shuffle"], 3)),
        "",
        "# (sound, preset, note, vol, pan, cutoff_hz or None, resonance)",
        "CHANNELS = [",
    ]
    for ch in used:
        c = state["channels"][ch]
        snm, preset, root, _hdr = SOUNDS[c["sample"]]
        cut = int(2 ** c["Cut"])
        out.append("    (%r, %d, %d, %s, %s, %s, %s)," % (
            snm, preset, root + int(round(c["Pit"])),
            repr(round(c["Vol"], 3)), repr(round(c["Pan"], 3)),
            "None" if cut >= 15800 else str(cut),
            repr(round(c["Res"], 3))))
    out.append("]")
    out.append("")
    out.append("# pattern (gamma9001's 1-based buttons) -> a row of 16")
    out.append("# steps per channel: 0 off, 1 hit, 2 accent")
    out.append("PATTERNS = {")
    for p in pats:
        out.append("    %d: [" % (p + 1))
        for ch in used:
            out.append("        %s," % str(state["patterns"][p][ch]))
        out.append("    ],")
    out.append("}")
    out.append("")
    out.append("# pattern -> its length in steps; 16 (the maximum) where")
    out.append("# unlisted. The rows above keep all 16 steps of state --")
    out.append("# only the first `length` of them play, gamma9001's own")
    out.append("# non-destructive rule.")
    out.append("LENGTHS = {%s}" % ", ".join(
        "%d: %d" % (p + 1, state["lengths"][p])
        for p in pats if state["lengths"][p] != NUM_STEPS))
    if full:
        out.append("")
        out.append("# session state, read back by import — harmless")
        out.append("# extras to a game that only start()s this file")
        out.append("FX = %s" % repr(state["fx"]))
        out.append("MASTER = %s" % repr(round(state["master"], 3)))
    out.append("")
    out.append("_current = %d" % first)
    out.append(beatexport.PRELUDE.rstrip())
    out.append(beatexport.DRUM_BODY.rstrip())
    out.append(beatexport.TAIL.rstrip())
    return "\n".join(out) + "\n"


# The app says what it drew — surfer nodes cannot be walked from Python,
# so the export panel reports itself here: taskbar.layout()'s answer.
export_view = {"open": False, "dir": None, "armed": False, "note": "",
               "name_ti": None, "layout": {}}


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


class Pad:
    """One step cell: tap cycles off/hit/accent — and rewrites its
    sequencer event on the spot."""

    def __init__(self, parent, x, y, ch, step):
        self.ch, self.step = ch, step
        self.lit = False
        self.node = surfer.rect(x, y, PAD_W, F(44), C_PAD[0])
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
        over = self.step >= cur_len()      # kept, not played: dim it
        if v:
            c = C_PAD_OVER[v] if over else C_PAD[v]
        elif self.lit:
            c = C_PAD_PLAY
        elif over:
            c = C_PAD_OVER[0]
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
        root.add(surfer.rect(0, 0, W, F(48), C_TOP))
        # two labels, one word: the second is placed from the FIRST's
        # measured width, so the wordmark survives a change of face
        g1 = surfer.label("Gamma", F(16), F(8), C_TEXT, FONT_BIG)
        root.add(g1)
        root.add(surfer.label("9001", F(16) + g1.w + F(8), F(8), C_TITLE,
                              FONT_BIG))

        pos_lbl = surfer.label("1.1", F(420), F(14), C_TEXT, FONT_BIG)
        root.add(pos_lbl)

        play = surfer.button(F(230), F(9), F(48), F(30),
                             surfer.emoji("play"))
        stop = surfer.button(F(282), F(9), F(48), F(30),
                             surfer.emoji("stop_button"))
        root.add(play)
        root.add(stop)

        def bpm_changed(v):
            state["bpm"] = int(v)
            synth.tempo(state["bpm"])
            try:
                refresh_echo_sync()
            except NameError:
                pass                      # bpm knob fires once during build

        bpm = GKnob(root, F(530), F(3), "", 60, 240, 120,
                    lambda v: "bpm %d" % int(v), bpm_changed)
        bpm.val.x_pos = F(578)
        bpm.val.y_pos = F(16)
        bpm.val.set_wrap(F(90))
        bpm.val.set_align(surfer.ALIGN_LEFT)

        # left of the task bar (switch/quit live at the top right now)
        page_btn = surfer.button(F(720), F(9), F(128), F(30), "controls >")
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
        # ...below the LENGTH STRIP, which is FIXED rather than a row of
        # the scroll: it is chrome about the whole pattern, and anything
        # overlapping a fast_scroll view is repaired at scroll rate
        # (surf_damage_above) — above it, nothing intersects the shift.
        rows_top = LEN_Y + LEN_H + F(2)
        sv = surfer.scrollview(0, rows_top, W - F(16), ROWS_BOT - rows_top)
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
        ch_knobs = []      # per channel, by knob name — import sets them
        for ch in range(NUM_CH):
            y = ch * ROW_H
            sv.add(surfer.rect(0, y, W - F(16), ROW_H - F(4),
                               C_ROW[ch % 2]))
            nm = surfer.label(SOUNDS[state["channels"][ch]["sample"]][0][:14],
                              F(10), y + F(36), C_TITLE, FONT_SMALL)
            sv.add(nm)
            name_lbls.append(nm)
            tappable(nm, lambda c=ch: open_chooser(c))
            row_knobs = {}
            for i, (lbl, lo, hi, dv, fmt) in enumerate(CH_KNOB_DEFS):
                kx = F(130) + i * F(50)

                def on_change(v, c=ch, key=CH_KNOB_DEFS[i][0]):
                    state["channels"][c][key] = v
                    snd_channel(c)
                row_knobs[lbl] = GKnob(sv, kx, y + F(2), lbl, lo, hi, dv,
                                       fmt, on_change)
            ch_knobs.append(row_knobs)
            row_pads = []
            for st in range(NUM_STEPS):
                row_pads.append(Pad(sv, PAD_X + st * PAD_PITCH, y + F(22),
                                    ch, st))
            pads.append(row_pads)

        # ---------------- pattern length: an orange line over the pads
        # A capsule on a dim 16-step track, aligned with the columns
        # below: tap a column and the pattern loops there — 7 and 15 are
        # the interesting ones. ONE image redrawn on change (a rect
        # cannot be resized — rally's note, and length changes at tap
        # rate, not frame rate), opaque over C_BG so "rounded" is just
        # drawing the background back (rally's un-draw rule).
        len_strip = surfer.group(0, LEN_Y)
        len_lbl = surfer.label("length 16", F(10), F(7), C_DIM, FONT_SMALL)
        len_strip.add(len_lbl)
        len_img = surfer.image_new(LEN_W, LEN_H)
        len_img.fill(C_BG, 0, 0, LEN_W, LEN_H)
        len_spr = surfer.sprite(len_img, PAD_X, 0)
        len_strip.add(len_spr)
        self.len_spr, self.len_img = len_spr, len_img   # for closing()

        def len_redraw():
            n = cur_len()
            cy = LEN_H // 2
            r = F(6)
            end = (n - 1) * PAD_PITCH + PAD_W
            len_img.fill(C_BG, 0, 0, LEN_W, LEN_H)
            len_img.fill(C_PAD_BEAT, 0, cy - F(2), LEN_W, F(4))  # the track
            len_img.circle(r, cy, r, C_PAD[1])
            len_img.circle(end - r, cy, r, C_PAD[1])
            len_img.fill(C_PAD[1], r, cy - r, end - 2 * r, 2 * r)
            len_spr.damage()
            len_lbl.set_text("length %d" % n)

        def set_length(n):
            if n < 1 or n > NUM_STEPS or n == cur_len():
                return
            state["lengths"][state["pattern"]] = n
            len_redraw()
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()      # every kept event's period is the length

        len_down = [0, 0]

        def len_touch(phase, x, y):
            # tappable()'s slop test, with the coordinate kept: WHERE you
            # tapped is the answer. The group sits at x=0 so the column
            # arithmetic is the same whether x arrives local or global.
            if phase == surfer.TOUCH_DOWN:
                len_down[0], len_down[1] = x, y
            elif phase == surfer.TOUCH_UP:
                dx, dy = x - len_down[0], y - len_down[1]
                if dx * dx + dy * dy < 36 and x >= PAD_X:
                    set_length(min(NUM_STEPS,
                                   (x - PAD_X) // PAD_PITCH + 1))
        len_strip.set_clip(W - F(16), LEN_H)   # a group needs a clip to be hit
        len_strip.on_touch = len_touch
        root.add(len_strip)
        len_redraw()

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
        ROWH = F(30)

        def build_chooser():
            cx = (W - F(704)) // 2        # 160 on the 1024 design
            chooser.add(surfer.rect(cx, F(30), F(704), F(540), C_PANEL))
            title = surfer.label("pick a sound", cx + F(20), F(42), C_TITLE,
                                 FONT_BIG)
            chooser.add(title)
            close = surfer.button(cx + F(610), F(40), F(80), F(30), "close")
            chooser.add(close)
            close.callback = lambda _v: close_chooser()
            lsv = surfer.scrollview(cx + F(10), F(118), F(684), F(442))
            chooser.add(lsv)
            # a bar for the 155-sound list. Same widget the console and the
            # editor use; here the unit is pixels rather than rows or lines,
            # which is the point of it not knowing what it scrolls.
            lbar = surfer.scrollbar(cx + F(686), F(118), F(442))
            chooser.add(lbar)
            lbar.callback = lambda pos: lsv.scroll_to(0, int(pos))
            chooser_bar[0] = (lbar, lsv)
            y = 0
            banks = []                        # (bank name, list y of its header)
            for idx, (name, preset, root_n, hdr) in enumerate(SOUNDS):
                if name is None:
                    banks.append((hdr, y))
                    lsv.add(surfer.label(hdr, F(16), y + F(8), C_TITLE,
                                         FONT_SMALL))
                    y += ROWH
                    continue
                r = surfer.rect(F(8), y + F(2), F(650), ROWH - F(4), C_LIST)
                lsv.add(r)
                lb = surfer.label(name, F(20), y + F(8), C_TEXT, FONT_SMALL)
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
            bw = F(684) // max(1, len(banks))
            for i, (bname, by) in enumerate(banks):
                short = bname.replace("Roland ", "")[:9]
                b = surfer.button(cx + F(10) + i * bw, F(82), bw - F(6),
                                  F(28), short)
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
            for row in pads:
                for p in row:
                    p.refresh()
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
        clipboard = [[0] * NUM_STEPS for _ in range(NUM_CH)]
        clipboard_len = [NUM_STEPS]

        def copy_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                clipboard[c] = list(pat[c])
            clipboard_len[0] = cur_len()   # the length is part of the pattern

        def paste_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                pat[c] = list(clipboard[c])
            state["lengths"][state["pattern"]] = clipboard_len[0]
            len_redraw()
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()

        def clear_cb(_v):
            pat = state["patterns"][state["pattern"]]
            for c in range(NUM_CH):
                for s in range(NUM_STEPS):
                    pat[c][s] = 0
            state["lengths"][state["pattern"]] = NUM_STEPS   # a fresh one
            len_redraw()
            for row in pads:
                for p in row:
                    p.refresh()
            snd_pattern()
        copy_b.callback = copy_cb
        paste_b.callback = paste_cb
        clear_b.callback = clear_cb

        # ---------------- export: the pattern as a .py module
        # The panel is pixie's Save As shape: a name (a textinput fed
        # from frame() — it has no keyboard of its own) and a folder
        # through ui.pick(dirs=True), with the overwrite ARMED rather
        # than refused or silently taken. Built lazily, opened and
        # closed by add/detach — the chooser's idiom, one screen up.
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
                exp_say("nothing to export - no steps are lit")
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
            g.add(surfer.label("export the pattern as python", F(14),
                               F(10), C_TITLE, FONT_BIG))
            g.add(surfer.label("name", F(14), F(64), C_DIM, FONT_SMALL))
            g.add(surfer.rect(F(84), F(56), pw - F(98), F(34), C_LIST))
            ti = surfer.textinput(F(92), F(62), pw - F(114), C_TEXT,
                                  ui.FONT_MID)
            ti.text = "beats"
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
            lambda pth: load_song(pth), title="Import a beat",
            ok="Import", exts=(".py",))
        # ^Q while the panel is up cancels the panel, not the app — the
        # editor's bargain with pye's prompts, one field wide
        root.holds_quit_key = lambda: export_view["open"]

        def shuffle_changed(v):
            state["shuffle"] = v
            snd_pattern()
        shuf_knob = GKnob(page2, px + F(34), F(260), "shuffle", 0.0, 0.6, 0.0,
                          lambda v: "%d%%" % int(v * 100), shuffle_changed)

        px = panel(F(320), F(560), "effects")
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
            kx = px + F(44) + (i % 5) * F(104)
            ky = F(40) + (i // 5) * F(104)
            fx_knobs[key] = GKnob(page2, kx, ky, name, lo, hi, dv, fmt,
                                  lambda v, k=key: fx_changed(k, v))

        # echo tempo sync (the web's 1/4..1/32 buttons): re-tap unsyncs,
        # manual Time knob moves unsync, bpm changes retune a synced delay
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
            # gamma's own level in the mix — its bus, not the machine's
            # master, so cranking a drum machine leaves the rest alone
            state["master"] = v
            snd.volume(v)
        vol_knob = GKnob(page2, px + F(40), F(44), "Volume", 0.0, 10.0, 1.0,
                         lambda v: "%.1f" % v, master_changed)
        page2.add(surfer.label("%d\nsounds" %
                               sum(1 for s_ in SOUNDS if s_[0]),
                               px + F(16), F(160), C_DIM, FONT_SMALL))

        # ---------------- import: a beat .py read back in
        # The exported module IS the document format, both directions —
        # the export button's own product, an autosave, or a file World
        # handed over. Channels come back by PRESET (the name travels
        # for humans; the preset is the identity), the Pit knob by
        # subtracting the sample's own root from the exported note.
        # Everything is validated and clamped: constants out of a file
        # somebody may have edited by hand, and a bad row should cost
        # that row.
        def load_song(path, quiet=False):
            ns, err = beatexport.read_song(path)
            if ns is None:
                if quiet:
                    print("gamma9001: %s" % err)
                else:
                    ui.alert("import: " + err)
                return False
            for i, entry in enumerate(ns.get("CHANNELS", ())):
                if i >= NUM_CH:
                    break
                try:
                    _nm, preset, note, vol, pan, cut, res = entry
                    preset = int(preset)
                    note = int(note)
                except (TypeError, ValueError):
                    continue
                c = state["channels"][i]
                for j, s_ in enumerate(SOUNDS):
                    if s_[0] and s_[1] == preset:
                        c["sample"] = j
                        c["Pit"] = min(24, max(-24, note - s_[2]))
                        name_lbls[i].set_text(s_[0][:14])
                        snd_sample(i)
                        break
                try:
                    c["Vol"] = min(1.2, max(0.0, float(vol)))
                    c["Pan"] = min(1.0, max(0.0, float(pan)))
                    c["Res"] = min(8.0, max(0.1, float(res)))
                    c["Cut"] = LOG_CUT_MAX if cut is None else \
                        min(LOG_CUT_MAX, max(LOG_CUT_MIN,
                                             math.log(float(cut), 2)))
                except (TypeError, ValueError):
                    pass
                for key, kn in ch_knobs[i].items():
                    kn.set(c[key], fire=False)
            state["patterns"] = [[[0] * NUM_STEPS for _ in range(NUM_CH)]
                                 for _ in range(NUM_PATTERNS)]
            state["lengths"] = [NUM_STEPS] * NUM_PATTERNS
            for k, rows in ns["PATTERNS"].items():
                try:
                    idx = int(k) - 1
                except (TypeError, ValueError):
                    continue
                if not 0 <= idx < NUM_PATTERNS:
                    continue
                for ci in range(min(NUM_CH, len(rows))):
                    row = rows[ci]
                    for st in range(min(NUM_STEPS, len(row))):
                        try:
                            v = int(row[st])
                        except (TypeError, ValueError):
                            continue
                        state["patterns"][idx][ci][st] = \
                            v if v in (0, 1, 2) else 1
            for k, ln in ns.get("LENGTHS", {}).items():
                try:
                    idx = int(k) - 1
                    ln = int(ln)
                except (TypeError, ValueError):
                    continue
                if 0 <= idx < NUM_PATTERNS:
                    state["lengths"][idx] = min(NUM_STEPS, max(1, ln))
            if "SHUFFLE" in ns:
                try:
                    state["shuffle"] = min(0.6, max(0.0,
                                                    float(ns["SHUFFLE"])))
                    shuf_knob.set(state["shuffle"], fire=False)
                except (TypeError, ValueError):
                    pass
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
        current = ["pattern"]

        def show_page(which):
            current[0] = which
            if which == "pattern":
                page2.detach()
                root.add(sv)
                root.add(len_strip)
                page_btn.label = "controls >"
            else:
                # the strip goes with the rows it describes, or it peeks
                # through the gaps between the controls page's panels
                sv.detach()
                len_strip.detach()
                root.add(page2)
                page_btn.label = "< pattern"

        page_btn.callback = lambda _v: show_page(
            "controls" if current[0] == "pattern" else "pattern")

        # ---------------- transport + playhead
        def play_cb(_v):
            state["playing"] = True
            # Step 0 goes on the machine's SHARED DOWNBEAT, never
            # RESET_TIMEBASE (a render-thread race in amy — see
            # synth.send's docstring). Alone, downbeat() is "the bar
            # starts now" with 2 ticks of lead; beside music already
            # playing it adopts that music's anchor, so gamma comes in
            # wherever the shared bar currently is instead of asserting
            # a bar of its own.
            state["phase"] = synth.downbeat()
            snd_pattern()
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
            # Drained always; a key only MEANS something while the export
            # panel is up — its name field has no keyboard of its own
            # (midicontrol's bargain), so the app feeds it, and never
            # while the folder picker is over the top of it.
            for k in surfer.keys():
                if not export_view["open"] or ui.pick_open():
                    continue
                if k[0] == surfer.KEY_ESC or (
                        k[0] == surfer.KEY_TEXT and k[1] == ui.QUIT_KEY):
                    close_export()
                elif k[0] == surfer.KEY_ENTER:
                    export_go()
                elif export_view["name_ti"].key(k):
                    # an edit disarms the overwrite question: it is about
                    # the name it was asked about
                    export_view["armed"] = False
            # there is ONE tempo on the machine and another music app may have
            # moved it — adopt rather than fight, so the readout is not a lie
            # about what this pattern is actually running at
            if int(synth.tempo() + 0.5) != state["bpm"]:
                state["bpm"] = int(synth.tempo() + 0.5)
                bpm.set(state["bpm"], fire=False)   # adopting, not setting
            if chooser_bar[0] is not None and chooser_title[0] is not None:
                # NOT `bar, sv = ...`: assigning sv here would make it local to
                # _step and shadow the rows scrollview read just above
                cbar, csv = chooser_bar[0]
                cbar.set_range(chooser_bar[1], F(442), csv.scroll_offset()[1])
            if state["playing"]:
                if SND:
                    # the loop is the pattern's LENGTH, not 16: the events
                    # were written with that period, so the playhead has
                    # to wrap where they do — and it subtracts the phase
                    # the events were written at, clamped for play's
                    # two-tick lead
                    t = synth.seq_tick() - state["phase"]
                    col = 0 if t < 0 else (t % (cur_len() * TICK)) // TICK
                    set_playhead(col)
                    pos_lbl.set_text("%d.%d" % (col // 4 + 1, col % 4 + 1))
                else:                          # silent UI fallback playhead
                    now = time.ticks_ms()
                    if time.ticks_diff(now, state["_next"]) >= 0:
                        step = state["step"] % cur_len()
                        set_playhead(step)
                        pos_lbl.set_text("%d.%d" % (step // 4 + 1, step % 4 + 1))
                        state["_next"] = time.ticks_add(
                            state["_next"], 60000 // state["bpm"] // 4)
                        state["step"] = (step + 1) % cur_len()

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

        # ---- the quit-save, read back: the last session's beat, in
        # the same module format everything else here speaks. Loaded
        # LAST, so every widget it refreshes exists (the starter beat
        # above is the first-run experience; a session overwrites it);
        # quiet, because a missing autosave is a fresh start.
        try:
            os.stat(beatexport.autosave_path("gamma9001"))
        except OSError:
            pass
        else:
            load_song(beatexport.autosave_path("gamma9001"), quiet=True)

    def frame(self):
        return self.run_frame()

    # our sequencer tags outlive the UI unless somebody deletes them, and
    # AMY keeps playing them
    def closing(self):
        # the session rides out as a beat module in the appdata drawer,
        # and comes back on the next launch
        beatexport.autosave("gamma9001", export_text("gamma_song",
                                                     full=True))
        snd_stop_all()
        # the length strip's image is not freed when Python drops it —
        # sprite FIRST, then image (pixie's closing order)
        try:
            self.len_spr.destroy()
            self.len_img.destroy()
        except AttributeError:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Gamma9001().present()
if __name__ == "__main__":
    ui.run_standalone()
