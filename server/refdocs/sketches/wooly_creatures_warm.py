# AMYboard Sketch
# DESCRIPTION: Wooly Creatures - a warm, slow-breathing generative pad with thick woolly texture.
# Slow chords drift and evolve like woolly creatures breathing in a misty field.
import amy, sequencer, random
from music import Chord, Key

def rand_perm(n):
    """Random permutation of numbers 0..n-1"""
    values = list(range(n))
    result = []
    for _ in range(n):
        index = random.randrange(len(values))
        result.append(values[index])
        del values[index]
    return result

def shuffle(input):
    return [input[i] for i in rand_perm(len(input))]

sequencer.tempo(60)  # slow and woolly

# --- Synth 1: thick filtered pulse wave with vibrato and detuned subs ---
amy.send(synth=1, num_voices=6, oscs_per_voice=4)
# osc0: carrier - filtered pulse wave
amy.send(synth=1, osc=0, wave=amy.PULSE,
         filter_type=amy.FILTER_LPF24,
         filter_freq='800,0,0.3,0.2,0,0.02',
         resonance=1.8,
         duty={'const': 0.52, 'mod': 0.35},
         mod_source=1,
         bp0='0,0,500,1,8000,0.6,2000,0',
         portamento=400,
         chained_osc=2)
# osc1: slow vibrato LFO (silent)
amy.send(synth=1, osc=1, wave=amy.SINE, freq=0.45, amp=1)
# osc2: detuned saw A (chained from osc0), slightly flat
amy.send(synth=1, osc=2, wave=amy.SAW_DOWN,
         freq='440,1,0,0,0,0,0,-0.012',
         bp0='0,0,600,0.7,8000,0.5,2000,0',
         pan=0.25,
         chained_osc=3)
# osc3: detuned saw B, slightly sharp
amy.send(synth=1, osc=3, wave=amy.SAW_DOWN,
         freq='440,1,0,0,0,0,0,0.014',
         bp0='0,0,600,0.7,8000,0.5,2000,0',
         pan=0.75)

# Global effects - reverb heavy, chorus lush, gentle echo
amy.send(reverb="0.85,0.92,0.18,2000")
amy.send(chorus="0.7,2,0.4,0.5")
amy.send(echo="0.35,620,0.4,0.35")

# --- Music: slow evolving chords in A minor ---
KEY = Key("A:min")
SCALE_NOTES = KEY.notes  # 7 notes of the minor scale

# Minor scale intervals from A (midinotes in octave 4)
A_MIN_SCALE = [57, 59, 60, 62, 64, 65, 67, 69, 71, 72, 74, 76]  # A3..E5 minor scale

# Chord progressions (root midi notes, minor thirds)
CHORD_ROOTS = [57, 60, 64, 62, 55, 59]  # Am, C, Em, Dm, Gm, Bm areas
CHORD_TYPES = ["min", "maj", "min", "min", "min", "min7"]

# Woolly creature voices: 4 slow drifting voices
NUM_VOICES = 4
active_notes = [None] * NUM_VOICES
pan_positions = [0.1, 0.38, 0.62, 0.9]
voice_offsets = [0, 3, 7, 12]  # root, minor3rd, 5th, octave

# State
step = 0
chord_idx = 0
bar = 0
next_chord_notes = []
voice_queue = []  # voices waiting to be triggered (staggered entry)
voice_queue_step = 0

def pick_chord():
    global next_chord_notes, voice_queue, voice_queue_step
    root = CHORD_ROOTS[chord_idx % len(CHORD_ROOTS)]
    ctype = CHORD_TYPES[chord_idx % len(CHORD_TYPES)]
    # Get chord intervals
    try:
        c = Chord(("A:min" if ctype == "min" else "C:maj"))  # just for intervals
        intervals = [0, 3, 7, 12] if "min" in ctype else [0, 4, 7, 12]
    except:
        intervals = [0, 3, 7, 12]
    notes = [root + iv for iv in intervals]
    # Randomise octave slightly for organic feel
    notes = [n + (random.choice([-12, 0, 0, 12]) if i > 0 else 0) for i, n in enumerate(notes)]
    notes = [max(36, min(84, n)) for n in notes]
    next_chord_notes = notes
    # Stagger the voice entries: trigger one voice every ~8 steps (quarter note)
    voice_queue = list(range(NUM_VOICES))
    shuffle(voice_queue)
    voice_queue_step = 0

def release_voice(v):
    if active_notes[v] is not None:
        amy.send(synth=1, note=active_notes[v], vel=0)
        active_notes[v] = None

def trigger_voice(v, note):
    release_voice(v)
    vel = random.uniform(0.45, 0.75)
    amy.send(synth=1, note=note, vel=vel, pan=pan_positions[v])
    active_notes[v] = note

# Kick off first chord
pick_chord()

def loop():
    global step, chord_idx, bar, voice_queue, voice_queue_step

    # Stagger voice entries every 6 steps (~dotted 8th at 32nds)
    if voice_queue and (step % 6 == 0):
        v = voice_queue[0]
        voice_queue = voice_queue[1:]
        note = next_chord_notes[v % len(next_chord_notes)]
        trigger_voice(v, note)

    # Every 64 steps (2 bars at 60bpm) pick a new chord
    if step % 64 == 0 and step > 0:
        chord_idx = (chord_idx + 1) % len(CHORD_ROOTS)
        if random.random() < 0.25:
            chord_idx = random.randint(0, len(CHORD_ROOTS) - 1)
        pick_chord()

    # Occasional random re-trigger of one voice for organic movement
    if step % 24 == 12:
        v = random.randint(0, NUM_VOICES - 1)
        if next_chord_notes:
            note = next_chord_notes[v % len(next_chord_notes)]
            # Small pitch wander: +/- octave sometimes
            wander = random.choice([0, 0, 0, 12, -12])
            note = max(36, min(84, note + wander))
            trigger_voice(v, note)

    step += 1

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """
i1ic255Z
i1iv6in4Z
i1v0w20F1349.000,0.431,,,0.325,3.149R1.272c2L1G4A,,326,0.601,408,0.000B0,1.000,131,0.387,11,0.000Z
i1v1w4a,,0.000f20.000,0.000,,,,,0.000A128,,100,1.000,10000,0.000Z
i1v2w7a0.470,,0.000,0.000f646.186,,,,,0.004d,,,,,0.425c3L1Z
i1v3w4a0.315,,0.000,0.000f542.638,,,,,0.004d0.743,,,,,0.425L1Z
i1V1.000x-0.637,7.185,5.208M2.000,684.354,,0.463,0.000k0.809,320.000,0.848,0.500h0.655,0.748,0.592,3000.000Z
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
"""
