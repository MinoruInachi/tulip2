# AMYboard Sketch
# DESCRIPTION: Turing machine generative sequencer  with four-on-the-floor kick drum. Encoder selects patch, key, scale, randomness, tempo, turing start/stop, drum start/stop, clock divisor, transpose, range, and length. Display shows all 11 parameters. Turing machine runs on synth channel 3, drums on synth channel 10.
# Performance patch on bus 0 with echo, Turing machine on bus 1 with reverb and delay, Drum on bus 2 NoFX
# Clock to midi out currently disabled - seems to only work if connected to USB
# TODO Fix clock, Enable all presets, possibly include editor.

import amyboard, amy, sequencer, random, tulip
from patches import patches as PATCH_NAMES

# ------------------------------------------------------------------
# Tempo / clock-divisor setup
# loop() is called every 32nd note by the sequencer.
# NOTE_TRIGGER_PERIOD is how many 32nd-note ticks between note events.
# ------------------------------------------------------------------
BPM = 100
sequencer.tempo(BPM)

# Divisor options: (display label, period in 32nd-note ticks)
DIVISOR_OPTIONS = [
    ("1/1",    32),
    ("1/1.",   48),
    ("1/2",    16),
    ("1/2.",   24),
    ("1/2t",   11),
    ("1/4",     8),
    ("1/4.",   12),
    ("1/4t",    5),
    ("1/8",     4),
    ("1/8.",    6),
    ("1/8t",    3),
    ("1/16",    2),
    ("1/16.",   3),
    ("1/16t",   1),
    ("1/32",    1),
]
DIVISOR_IDX = 8   # default: eighth note

NOTE_TRIGGER_PERIOD = DIVISOR_OPTIONS[DIVISOR_IDX][1]

BPM_MIN = 40
BPM_MAX = 240

PATCH_LIST = [
    (0,   "Brass Set"),
    (7,   "Piano I"),
    (14,  "Flutes"),
    (22,  "Nylon Gtr"),
    (32,  "Lead I"),
    (48,  "Synth Pad"),
    (55,  "Sustainer"),
    (64,  "Strings"),
    (71,  "Piccolo"),
    (80,  "Low Strings"),
    (128, "DX E.Piano"),
    (134, "DX Brass"),
    (140, "DX Strings"),
    (150, "DX Lead"),
    (160, "DX Bass"),
    (180, "DX Bell"),
    (200, "DX Organ"),
    (220, "DX Pad"),
    (256, "GrandPiano"),
]

KEY_NAMES = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B']
KEY_IDX = 0

SCALE_DEFS = [
    ("Major",      [0,2,4,5,7,9,11]),
    ("NaturalMin", [0,2,3,5,7,8,10]),
    ("Dorian",     [0,2,3,5,7,9,10]),
    ("Mixolydian", [0,2,4,5,7,9,10]),
    ("Phrygian",   [0,1,3,5,7,8,10]),
    ("Pentatonic", [0,2,4,7,9]),
    ("PentMinor",  [0,3,5,7,10]),
    ("Blues",      [0,3,5,6,7,10]),
    ("WholeTone",  [0,2,4,6,8,10]),
    ("Chromatic",  [0,1,2,3,4,5,6,7,8,9,10,11]),
]
SCALE_IDX = 1

RAND_MAX = 15
rand_level = 5

PATCH_IDX = 0
PARAM_IDX = 0
# Parameters:
#  0=Patch, 1=Key, 2=Scale, 3=Rand, 4=BPM,
#  5=TuringRun, 6=DrumRun,
#  7=Div, 8=Trans, 9=Range, 10=Length
NUM_PARAMS = 11

# --- Start/stop flags (both start as running) ---
TURING_RUNNING = True
DRUM_RUNNING = True

# --- Other parameters ---
TRANSPOSE_OCT = 1
TRANSPOSE_MIN = -3
TRANSPOSE_MAX = 3

RANGE_OCTS = 3
RANGE_MIN = 1
RANGE_MAX = 4

SEQ_LENGTH = 16
SEQ_LENGTH_MIN = 2
SEQ_LENGTH_MAX = 32

REGISTER_LEN = 16
register = [random.randint(0, 1) for _ in range(REGISTER_LEN)]
reg_ptr = 0

OCTAVE_BASE = 4
last_note = -1

notes_played = 0

# Turing machine synth channel
SYNTH_CH = 3

# Drum synth channel
DRUM_CH = 10
KICK = 36


def build_scale():
    root = KEY_IDX
    intervals = SCALE_DEFS[SCALE_IDX][1]
    notes = []
    base = OCTAVE_BASE + TRANSPOSE_OCT - (RANGE_OCTS // 2)
    for oct in range(RANGE_OCTS):
        for iv in intervals:
            midi = (base + oct) * 12 + root + iv
            if 0 <= midi <= 127:
                notes.append(midi)
    return notes


SCALE_NOTES = build_scale()

amy.send(synth=SYNTH_CH, patch=PATCH_LIST[PATCH_IDX][0], num_voices=4, bus=1)

# Four-on-the-floor kick drum: patch=258 is GM drum kit, synth_flags=3 enables GM note map
amy.send(synth=DRUM_CH, num_voices=1, synth_flags=3, patch=258, amp=5, bus=2)

amy.send(synth=1, amp=2)

amy.send(bus=1, reverb=1)
amy.send(bus=1, reverb="1,0.95,0.01")
amy.send(bus=1, echo="0.1,300,300,0.1,0")
amy.send(bus=0, echo="1,450,450,0.1,0")

amyboard.init_display()

enc = amyboard.encoder()
_last_enc = []
for i in range(max(enc.encoders, 1)):
    _last_enc.append(enc.read(i))
_last_btn = []
for i in range(max(enc.encoders, 1)):
    _last_btn.append(False)


def clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def draw_display():
    d = amyboard.display
    if d is None:
        return
    d.fill(0)
    d.text("TURING SEQ", 0, 0, 200)
    d.hline(0, 10, 128, 120)
    params = [
        ("Patch",   PATCH_LIST[PATCH_IDX][1]),
        ("Key",     KEY_NAMES[KEY_IDX]),
        ("Scale",   SCALE_DEFS[SCALE_IDX][0]),
        ("Rand",    str(rand_level)),
        ("BPM",     str(BPM)),
        ("TurRun",  "RUN" if TURING_RUNNING else "STOP"),
        ("DrmRun",  "RUN" if DRUM_RUNNING  else "STOP"),
        ("Div",     DIVISOR_OPTIONS[DIVISOR_IDX][0]),
        ("Trans",   ("+" + str(TRANSPOSE_OCT) if TRANSPOSE_OCT >= 0 else str(TRANSPOSE_OCT)) + "oct"),
        ("Range",   str(RANGE_OCTS) + "oct"),
        ("Length",  str(SEQ_LENGTH)),
    ]
    view_start = 0
    if PARAM_IDX >= 5:
        view_start = PARAM_IDX - 4
    visible = params[view_start:view_start + 5]
    for row, (label, val) in enumerate(visible):
        real_idx = view_start + row
        y = 14 + row * 18
        if real_idx == PARAM_IDX:
            d.fill_rect(0, y - 1, 128, 16, 40)
            d.text(">" + label + ":", 0, y, 255)
            d.text(val, 64, y, 255)
        else:
            d.text(" " + label + ":", 0, y, 130)
            d.text(val, 64, y, 180)
    y_reg = 112
    cell_w = 7
    for bit_i in range(REGISTER_LEN):
        bx = bit_i * cell_w + 2
        col = 220 if register[bit_i] else 30
        d.fill_rect(bx, y_reg, cell_w - 1, 8, col)
    amyboard.display_refresh()


draw_display()


def reset_sequence():
    """Reset the Turing register and pointer for a fresh sequence."""
    global register, reg_ptr, notes_played
    register = [random.randint(0, 1) for _ in range(REGISTER_LEN)]
    reg_ptr = 0
    notes_played = 0


def turing_step():
    global reg_ptr, last_note, SCALE_NOTES, notes_played
    if notes_played >= SEQ_LENGTH:
        reset_sequence()

    bit = register[reg_ptr]
    flip_prob = rand_level / RAND_MAX if RAND_MAX > 0 else 0.0
    r = random.random()
    if r < flip_prob:
        register[reg_ptr] = 1 - register[reg_ptr]
        bit = register[reg_ptr]
    reg_ptr = (reg_ptr + 1) % REGISTER_LEN
    idx_bits = 0
    for k in range(4):
        idx_bits = (idx_bits << 1) | register[(reg_ptr + k) % REGISTER_LEN]
    if not SCALE_NOTES:
        return
    note_idx = idx_bits % len(SCALE_NOTES)
    midi_note = SCALE_NOTES[note_idx]
    vel = 0.75 if bit else 0.45
    if last_note >= 0:
        amy.send(synth=SYNTH_CH, note=last_note, vel=0, bus=1)
    amy.send(synth=SYNTH_CH, note=midi_note, vel=vel, bus=1)
    last_note = midi_note
    notes_played += 1


step = 0

#def send_clock(tick):
#    tulip.midi_out([0xF8])

#tulip.midi_out([0xFA])
#slot = tulip.seq_add_callback(send_clock, 0, 2)


def loop():
    global step, PATCH_IDX, KEY_IDX, SCALE_IDX, rand_level
    global PARAM_IDX, SCALE_NOTES, _last_enc, _last_btn
    global BPM, DIVISOR_IDX, NOTE_TRIGGER_PERIOD
    global TRANSPOSE_OCT, RANGE_OCTS, SEQ_LENGTH
    global TURING_RUNNING, DRUM_RUNNING, last_note

    step += 1
    redraw = False

    #amy.send(bus=1, reverb="0.5,0.6.0.08")

    # --- Four-on-the-floor kick: every 8 32nd-note steps = one beat ---
    if DRUM_RUNNING and (step % 8 == 0):
        amy.send(synth=DRUM_CH, note=KICK, vel=1, bus=2)

    # --- Turing machine step ---
    if TURING_RUNNING and (step % NOTE_TRIGGER_PERIOD == 0):
        turing_step()

    for i in range(enc.encoders):
        pos = enc.read(i)
        delta = pos - _last_enc[i]
        _last_enc[i] = pos
        btn = enc.button(i)

        if i == 0:
            if delta != 0:
                if PARAM_IDX == 0:
                    PATCH_IDX = clamp(PATCH_IDX + delta, 0, len(PATCH_LIST) - 1)
                    amy.send(synth=SYNTH_CH, patch=PATCH_LIST[PATCH_IDX][0], num_voices=4, bus=1)
                    redraw = True
                elif PARAM_IDX == 1:
                    KEY_IDX = (KEY_IDX + delta) % 12
                    SCALE_NOTES = build_scale()
                    redraw = True
                elif PARAM_IDX == 2:
                    SCALE_IDX = clamp(SCALE_IDX + delta, 0, len(SCALE_DEFS) - 1)
                    SCALE_NOTES = build_scale()
                    redraw = True
                elif PARAM_IDX == 3:
                    rand_level = clamp(rand_level + delta, 0, RAND_MAX)
                    redraw = True
                elif PARAM_IDX == 4:
                    BPM = clamp(BPM + delta, BPM_MIN, BPM_MAX)
                    sequencer.tempo(BPM)
                    redraw = True
                elif PARAM_IDX == 5:
                    # Toggle turing running: any non-zero delta toggles
                    TURING_RUNNING = not TURING_RUNNING
                    if not TURING_RUNNING and last_note >= 0:
                        amy.send(synth=SYNTH_CH, note=last_note, vel=0, bus=1)
                        last_note = -1
                    redraw = True
                elif PARAM_IDX == 6:
                    # Toggle drum running: any non-zero delta toggles
                    DRUM_RUNNING = not DRUM_RUNNING
                    redraw = True
                elif PARAM_IDX == 7:
                    DIVISOR_IDX = clamp(DIVISOR_IDX + delta, 0, len(DIVISOR_OPTIONS) - 1)
                    NOTE_TRIGGER_PERIOD = DIVISOR_OPTIONS[DIVISOR_IDX][1]
                    redraw = True
                elif PARAM_IDX == 8:
                    TRANSPOSE_OCT = clamp(TRANSPOSE_OCT + delta, TRANSPOSE_MIN, TRANSPOSE_MAX)
                    SCALE_NOTES = build_scale()
                    redraw = True
                elif PARAM_IDX == 9:
                    RANGE_OCTS = clamp(RANGE_OCTS + delta, RANGE_MIN, RANGE_MAX)
                    SCALE_NOTES = build_scale()
                    redraw = True
                elif PARAM_IDX == 10:
                    SEQ_LENGTH = clamp(SEQ_LENGTH + delta, SEQ_LENGTH_MIN, SEQ_LENGTH_MAX)
                    redraw = True

            # Button press cycles through parameters
            if btn and not _last_btn[i]:
                PARAM_IDX = (PARAM_IDX + 1) % NUM_PARAMS
                redraw = True
            _last_btn[i] = btn

    if redraw:
        draw_display()

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """
i1v3w3Z
i1v2w2Z
"""
