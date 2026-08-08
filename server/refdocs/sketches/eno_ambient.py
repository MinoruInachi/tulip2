# AMYboard Sketch
# DESCRIPTION: Brian Eno-style ambient texture: sparse random notes, slow attack pads, bell tones, and deep reverb.

import amy, sequencer, random

sequencer.tempo(72)

# --- Synth 1: Slow-attack DX7 pad (patch 178 = "SHIMMER" area, lush strings) ---
amy.send(synth=1, patch=1, num_voices=8)
amy.send(synth=1, grab_midi_notes=0)

# --- Synth 2: DX7 bell/chime voice for sparse high notes ---
amy.send(synth=2, patch=7, num_voices=6)
amy.send(synth=2, grab_midi_notes=0)

# --- Synth 3: Slow evolving Juno-6 pad (patch 68 = "Synth Pad") ---
amy.send(synth=3, patch=47, num_voices=4)
amy.send(synth=3, grab_midi_notes=0)

# --- Global effects: deep reverb, gentle echo, light chorus ---
amy.send(reverb="0.9,0.92,0.08,3000")
amy.send(echo="0.35,480,720,0.4")
amy.send(chorus="0.5,2,0.25")

# --- Pentatonic scale in C (Db major pentatonic = classic Eno territory) ---
# C D E G A  across octaves 3, 4, 5
PENTATONIC = [
    48, 50, 52, 55, 57,   # octave 3
    60, 62, 64, 67, 69,   # octave 4
    72, 74, 76, 79, 81,   # octave 5
]

# Weighted note pool: middle octave more likely
NOTE_POOL = (
    PENTATONIC[2:8] * 4 +   # octave 3-4 center, common
    PENTATONIC[5:10] * 6 +  # octave 4, most common
    PENTATONIC[9:14] * 2    # octave 5, rare highs
)

# --- State ---
step = 0

# How many 32nd notes between potential note events
# 32 steps = 1 bar at 32nd-note resolution
# Eno-style: notes happen roughly every 2-8 bars
PAD_MIN_GAP = 32    # 1 bar minimum between pad notes
BELL_MIN_GAP = 48   # 1.5 bars minimum between bell notes

last_pad_step = -PAD_MIN_GAP
last_bell_step = -BELL_MIN_GAP
last_drone_step = -256

# Active notes tracking for note-offs
# (note, off_step, synth)
pending_offs = []

def loop():
    global step, last_pad_step, last_bell_step, last_drone_step, pending_offs

    # Process pending note-offs
    still_pending = []
    for (note, off_step, synth_n) in pending_offs:
        if step >= off_step:
            amy.send(synth=synth_n, note=note, vel=0)
        else:
            still_pending.append((note, off_step, synth_n))
    pending_offs = still_pending

    # --- Sparse pad note ---
    if step - last_pad_step >= PAD_MIN_GAP:
        if random.random() < 0.18:  # ~18% chance each eligible step
            note = random.choice(NOTE_POOL[:15])  # prefer mid-low notes
            vel = random.uniform(0.25, 0.55)
            # Long hold: 4-12 bars (128-384 steps)
            hold = random.randint(128, 384)
            amy.send(synth=1, note=note, vel=vel)
            pending_offs.append((note, step + hold, 1))
            last_pad_step = step

    # --- Sparse bell / chime note ---
    if step - last_bell_step >= BELL_MIN_GAP:
        if random.random() < 0.12:
            note = random.choice(NOTE_POOL[5:])  # mid to high
            vel = random.uniform(0.2, 0.45)
            # Shorter decay — bells ring out naturally
            hold = random.randint(64, 192)
            amy.send(synth=2, note=note, vel=vel)
            pending_offs.append((note, step + hold, 2))
            last_bell_step = step

    # --- Very occasional low drone / pad note on synth 3 ---
    if step - last_drone_step >= 256:
        if random.random() < 0.25:
            note = random.choice(PENTATONIC[:6])  # low octave only
            vel = random.uniform(0.15, 0.35)
            hold = random.randint(256, 512)
            amy.send(synth=3, note=note, vel=vel)
            pending_offs.append((note, step + hold, 3))
            last_drone_step = step

    step += 1

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """
i1ic255Z
i1iv8in6Z
i1v0w20a0.591F300.230,0.661,,2.252R1.015c2L1G4A,,83561,0.299,310,0.000B0,1.000,,,,0.000Z
i1v1w4a,,0.000f0.609A148,,10000,Z
i1v2w1a0.000,,0.000,0.000d0.720c3L1Z
i1v3w3a,,0.000,0.000c4L1Z
i1v4w1a0.551,,0.000,0.000f220.000c5L1Z
i1v5w5a0.000,,0.000,0.000L1Z
i1V1.000x7.000,-3.000,-3.000M1.362,1365.312,1365.333,0.400,0.000k0.000,2.000,0.250,0.500h0.000,0.920,0.080,3000.000Z
i1ic7,1,0.001,7.000,0.100,i%iv0a%vZ
i1ic71,1,0.500,16.000,0.000,i%iv0R%vZ
i1ic72,1,0.000,8000.000,50.000,i%iv0A,1,,,%v,0Z
i1ic73,0,0.000,1000.000,0.000,i%iv0A%v,1,,,,0Z
i1ic74,1,20.000,8000.000,0.000,i%iv0F%vZ
i1ic75,1,0.000,2000.000,50.000,i%iv0A,1,%v,,,0Z
i1ic76,1,0.100,20.000,0.000,i%iv1f%vZ
i1ic77,1,0.000,4.000,0.001,i%iv2f,,,,,%vZi%iv3f,,,,,%vZ
i1ic79,0,0.000,1.000,0.000,i%iv0A,1,,%v,,0Z
i1ic91,1,0.000,1.000,0.100,h%vZ
i1ic93,1,0.000,1.000,0.100,k%vZ
i1ic94,0,0.000,2.000,0.000,M%vZ
i2ic255Z
i2iv6in6Z
i2v0w20a0.811F993.850,0.213,,0.866R0.910c2L1G4A6,,3827,,206,0.000Z
i2v1w4a,,0.000f0.945A156,,10000,Z
i2v2w1a,,0.000,0.000d0.815c3L1Z
i2v3w3a0.000,,0.000,0.000c4L1Z
i2v4w1a0.677,,0.000,0.000f220.000c5L1Z
i2v5w5a0.000,,0.000,0.000L1Z
i3ic255Z
i3iv4in6Z
i3v0w20a0.402F242.370,1.000,,7.276c2L1G4A6,,11888,0.591,1123,0.000Z
i3v1w4a,,0.000f2.734A5,,10000,Z
i3v2w1a,,0.000,0.000f,,,,,0.001d,,,,,0.169c3L1Z
i3v3w3a0.000,,0.000,0.000f,,,,,0.001c4L1Z
i3v4w1a0.291,,0.000,0.000f220.000,,,,,0.001c5L1Z
i3v5w5a0.000,,0.000,0.000L1Z
"""
