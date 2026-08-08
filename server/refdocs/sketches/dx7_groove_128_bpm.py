# AMYboard Sketch
# DESCRIPTION: DX7 groove at 128 BPM: FM electric piano chords, FM bass, FM lead arp, and TR-808 drums.
import amy, sequencer, random
from music import Chord, Key

sequencer.tempo(128)

# ---- Voice budget ----
# Synth 10: drums, 1 voice (Juno cost: 1/8)  -> 1/8
# Synth 2:  DX7 bass,   2 voices (DX7 cost: 2/12 = 1/6)
# Synth 3:  DX7 e-piano, 4 voices (DX7 cost: 4/12 = 1/3)
# Synth 4:  DX7 lead,   2 voices (DX7 cost: 2/12 = 1/6)
# Total: 1/8 + 1/6 + 1/3 + 1/6 = 3/24 + 4/24 + 8/24 + 4/24 = 19/24 < 1.0  OK

# TR-808 drums
amy.send(synth=10, patch=384, num_voices=1, synth_flags=3)

# DX7 bass (patch 128 = E PIANO 1 — low register sounds great as bass;
#           patch 151 = BASS 1 on DX7)
amy.send(synth=2, patch=151, num_voices=2, grab_midi_notes=0)
amy.send(synth=2, portamento=30, amp=2.0)

# DX7 electric piano chords (patch 128 = DX7 E PIANO 1)
amy.send(synth=3, patch=128, num_voices=4, grab_midi_notes=0)
amy.send(synth=3, amp=0.8)

# DX7 lead / arp (patch 152 = DX7 brass-ish lead)
amy.send(synth=4, patch=155, num_voices=2, grab_midi_notes=0)
amy.send(synth=4, amp=1.2)

amy.send(reverb="0.5,0.55,0.08")
amy.send(chorus="0.4,2,0.2")

# ---- Music ----
# Key of E minor, 4/4 at 128 BPM
# loop() fires every 32nd note; 1 bar = 32 steps, 1 beat = 8 steps

KEY = Key("E:min")
# Chord progression: Em - C - G - D  (4 bars each chord)
CHORD_ROOTS = [
    (52, "Em"),   # E3
    (48, "C"),    # C3
    (55, "G"),    # G3
    (50, "D"),    # D3
]
# Bass MIDI notes (root and fifth, octave below chord)
# E2=40, B2=47, C2=36, G2=43, G2=43, D2=38, A2=45, D2=38, A2=45
CHORD_BASS = [
    [40, 47],   # Em: E2, B2
    [36, 43],   # C:  C2, G2
    [43, 50],   # G:  G2, D3
    [38, 45],   # D:  D2, A2
]
# Chord tones for e-piano (mid voicing)
CHORD_NOTES = [
    [52, 55, 59],   # Em: E3 G3 B3
    [48, 52, 55],   # C:  C3 E3 G3
    [55, 59, 62],   # G:  G3 B3 D4
    [50, 54, 57],   # D:  D3 F#3 A3
]
# Lead arp notes per chord (pentatonic feel, upper register)
CHORD_ARP = [
    [64, 67, 71, 76, 79],   # Em penta: E4 G4 B4 E5 G5
    [60, 64, 67, 72, 76],   # C penta:  C4 E4 G4 C5 E5
    [67, 71, 74, 79, 83],   # G penta:  G4 B4 D5 G5 B5
    [62, 66, 69, 74, 78],   # D penta:  D4 F#4 A4 D5 F#5
]

NUM_CHORDS = len(CHORD_ROOTS)
BARS_PER_CHORD = 4
STEPS_PER_BAR = 32
STEPS_PER_CHORD = STEPS_PER_BAR * BARS_PER_CHORD
TOTAL_STEPS = STEPS_PER_CHORD * NUM_CHORDS

# Drum note numbers (GM)
KICK        = 36
SNARE       = 38
CLOSED_HAT  = 42
OPEN_HAT    = 46
CLAP        = 39
RIDE        = 51

# ---- AMYSequence for tight drum pattern (1 bar, 32nd-note grid) ----
drum_seq = sequencer.AMYSequence(32, 32)

# Four-on-the-floor kick (every 8 steps)
for pos in (0, 8, 16, 24):
    drum_seq.add(pos, amy.send, synth=10, note=KICK, vel=1.0)

# Snare on beats 2 and 4 + ghost
for pos in (8, 24):
    drum_seq.add(pos, amy.send, synth=10, note=SNARE, vel=0.9)
drum_seq.add(6,  amy.send, synth=10, note=SNARE, vel=0.35)
drum_seq.add(20, amy.send, synth=10, note=SNARE, vel=0.3)
drum_seq.add(28, amy.send, synth=10, note=SNARE, vel=0.35)

# Closed hi-hat: 16th notes (every 4 steps)
for pos in range(0, 32, 4):
    drum_seq.add(pos, amy.send, synth=10, note=CLOSED_HAT, vel=0.5)

# Open hat on 8th-note offbeats (steps 4, 12, 20 — skip 28 for clap feel)
for pos in (4, 12, 20):
    drum_seq.add(pos, amy.send, synth=10, note=OPEN_HAT, vel=0.55)

# Clap on beats 2 and 4
for pos in (8, 24):
    drum_seq.add(pos, amy.send, synth=10, note=CLAP, vel=0.7)

# ---- Stepsequencer state ----
step = 0
arp_idx = 0
last_bass_note = None
last_lead_note = None

# Syncopated bass rhythm: on-step offsets within a bar (32nd-note grid)
BASS_RHYTHM = [0, 6, 10, 16, 22, 26]
BASS_RHYTHM_VEL = [1.0, 0.7, 0.65, 0.9, 0.65, 0.6]

# Piano chord stab positions within a bar
PIANO_ON  = [4, 20, 28]
PIANO_OFF = [9, 25, 31]

# Arp fires every 6 steps (dotted-8th feel)
ARP_STEPS = 6

def loop():
    global step, arp_idx, last_bass_note, last_lead_note

    bar_step   = step % STEPS_PER_BAR
    chord_idx  = (step // STEPS_PER_CHORD) % NUM_CHORDS
    bar_in_chord = (step % STEPS_PER_CHORD) // STEPS_PER_BAR

    bass_notes  = CHORD_BASS[chord_idx]
    chord_notes = CHORD_NOTES[chord_idx]
    arp_notes   = CHORD_ARP[chord_idx]

    # ---- Bass line ----
    if bar_step in BASS_RHYTHM:
        i = BASS_RHYTHM.index(bar_step)
        # Alternate root and fifth; accent on root
        bn = bass_notes[i % 2]
        vel = BASS_RHYTHM_VEL[i]
        if last_bass_note is not None and last_bass_note != bn:
            amy.send(synth=2, note=last_bass_note, vel=0)
        amy.send(synth=2, note=bn, vel=vel)
        last_bass_note = bn
    # Gate off before next hit
    if bar_step in [b - 1 for b in BASS_RHYTHM if b > 0]:
        if last_bass_note is not None:
            amy.send(synth=2, note=last_bass_note, vel=0)

    # ---- E-piano chord stabs ----
    if bar_step in PIANO_ON:
        # Vary velocity slightly each bar
        pv = 0.55 + (bar_in_chord * 0.06)
        for n in chord_notes:
            amy.send(synth=3, note=n, vel=pv)

    if bar_step in PIANO_OFF:
        for n in chord_notes:
            amy.send(synth=3, note=n, vel=0)

    # ---- Lead arp (dotted-8th grid) ----
    if step % ARP_STEPS == 0:
        if last_lead_note is not None:
            amy.send(synth=4, note=last_lead_note, vel=0)
        # Walk through arp pattern; vary direction each chord bar
        direction = 1 if bar_in_chord % 2 == 0 else -1
        arp_idx = (arp_idx + direction) % len(arp_notes)
        ln = arp_notes[arp_idx]
        amy.send(synth=4, note=ln, vel=0.75)
        last_lead_note = ln

    step += 1