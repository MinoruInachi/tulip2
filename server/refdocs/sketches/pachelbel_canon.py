# AMYboard Sketch
# DESCRIPTION: Pachelbel Canon-style 4-voice polyphonic drone sequence in D major with randomized pitches.
import amy, sequencer, random

sequencer.tempo(72)

# Pachelbel Canon bass ostinato in D major
# D A B F# G D G A (MIDI octave 2-3 range)
CANON_BASS = [50, 45, 47, 42, 43, 50, 43, 45]

# Chord tones per bass chord for randomized melody
CHORD_TONES = [
    [62, 66, 69, 74],
    [57, 61, 64, 69],
    [59, 62, 66, 71],
    [54, 59, 62, 66],
    [55, 59, 62, 67],
    [62, 66, 69, 74],
    [55, 59, 62, 67],
    [57, 61, 64, 69],
]

WHOLE = 32
HALF  = 16
VOICE_OFFSET = WHOLE * 8  # 256 steps per canon entry delay

# Bass synth: moving strings patch
amy.send(synth=1, patch=4, num_voices=1)
amy.send(synth=1, grab_midi_notes=0)

# 4 melodic canonic voices
for s in range(2, 6):
    amy.send(synth=s, patch=4, num_voices=4)
    amy.send(synth=s, grab_midi_notes=0)

amy.send(reverb="0.85,0.88,0.08")
amy.send(chorus="0.4,3,0.25")

def gen_melody():
    seq = []
    for chord_idx in range(8):
        tones = CHORD_TONES[chord_idx]
        n1 = random.choice(tones)
        n2 = random.choice(tones)
        seq.append((n1, n2))
    return seq

voice_melodies = [gen_melody() for _ in range(4)]

step = 0
last_bass_chord = -1
last_bass_note = None
last_melody_half = [None, None, None, None]

def loop():
    global step, last_bass_chord, last_bass_note, voice_melodies, last_melody_half

    bar = step % (WHOLE * 8)
    bass_chord_idx = bar // WHOLE

    if bass_chord_idx != last_bass_chord:
        if last_bass_note is not None:
            amy.send(synth=1, note=last_bass_note, vel=0)
        bass_note = CANON_BASS[bass_chord_idx]
        amy.send(synth=1, note=bass_note, vel=0.75)
        last_bass_note = bass_note
        last_bass_chord = bass_chord_idx
        if bass_chord_idx == 0 and step > 0:
            voice_melodies = [gen_melody() for _ in range(4)]

    for vi in range(4):
        v_step = step - vi * VOICE_OFFSET
        if v_step < 0:
            continue
        v_bar = v_step % (WHOLE * 8)
        v_chord_idx = v_bar // WHOLE
        v_half = (v_bar % WHOLE) // HALF
        half_key = (v_chord_idx, v_half)
        if last_melody_half[vi] != half_key:
            last_melody_half[vi] = half_key
            note_pair = voice_melodies[vi][v_chord_idx]
            mel_note = note_pair[v_half]
            amy.send(synth=vi + 2, vel=0)
            vel = random.uniform(0.45, 0.70)
            amy.send(synth=vi + 2, note=mel_note, vel=vel)

    step += 1