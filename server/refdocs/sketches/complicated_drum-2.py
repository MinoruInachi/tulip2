# AMYboard Sketch
# DESCRIPTION: Complicated drum pattern in 9/4 time with a syncopated arpeggio bass line locked to the same 72-step grid at 108 BPM.
import amy, sequencer

sequencer.tempo(108)

# GM drum kit on synth 10
amy.send(synth=10, num_voices=8, synth_flags=3, patch=258)

# Bass synth on synth 2: Juno patch, monophonic, portamento for smooth slides
amy.send(synth=2, patch=38, num_voices=1, grab_midi_notes=0)
amy.send(synth=2, portamento=40, amp=2.2, filter_freq=800, filter_type=amy.FILTER_LPF24, resonance=1.4)

amy.send(reverb="0.4,0.4,0.08")

# GM drum note numbers
KICK        = 36
SNARE       = 38
CLOSED_HAT  = 42
OPEN_HAT    = 46
RIDE        = 51
LOW_TOM     = 45
MID_TOM     = 47
HIGH_TOM    = 50
CRASH       = 49

# 9/4 time: 9 quarter notes per bar
# loop() fires every 32nd note; 1 quarter = 8 thirty-second notes
# 9 beats * 8 = 72 steps per bar
BAR = 72

def S(beat, sub=0):
    return beat * 8 + sub

kick_hits = [
    (S(0, 0), 1.0),
    (S(0, 6), 0.7),
    (S(2, 0), 1.0),
    (S(3, 0), 0.85),
    (S(3, 4), 0.65),
    (S(5, 0), 1.0),
    (S(6, 4), 0.7),
    (S(7, 0), 1.0),
    (S(8, 0), 0.85),
    (S(8, 4), 0.6),
]

snare_hits = [
    (S(2, 0), 1.0),
    (S(5, 0), 1.0),
    (S(1, 4), 0.45),
    (S(3, 6), 0.4),
    (S(4, 2), 0.35),
    (S(7, 2), 0.4),
    (S(8, 6), 0.45),
]

open_hat_steps = set([S(1, 4), S(4, 4), S(7, 4)])

hat_hits = []
for _beat in range(9):
    for _sub in [0, 2, 4, 6]:
        _s = S(_beat, _sub)
        if _s not in open_hat_steps:
            hat_hits.append((_s, 0.55))

hat_hits += [
    (S(0, 1), 0.3),
    (S(2, 3), 0.25),
    (S(5, 1), 0.3),
    (S(8, 3), 0.25),
]

open_hat_hits = [(s, 0.65) for s in open_hat_steps]

ride_hits = [
    (S(0, 0), 0.5),
    (S(3, 0), 0.45),
    (S(6, 0), 0.45),
]

tom_hits_odd = [
    (S(8, 0), 0.85),
    (S(8, 2), 0.75),
    (S(8, 4), 0.80),
    (S(8, 6), 0.90),
]
TOM_SEQ = [HIGH_TOM, MID_TOM, LOW_TOM, KICK]

def build_lookup(hits):
    d = {}
    for (s, v) in hits:
        idx = s % BAR
        if idx not in d:
            d[idx] = []
        d[idx].append(v)
    return d

kick_map  = build_lookup(kick_hits)
snare_map = build_lookup(snare_hits)
hat_map   = build_lookup(hat_hits)
ohat_map  = build_lookup(open_hat_hits)
ride_map  = build_lookup(ride_hits)

tom_map_odd = {}
for (_s, _v) in tom_hits_odd:
    _idx = _s % BAR
    if _idx not in tom_map_odd:
        tom_map_odd[_idx] = []
    tom_map_odd[_idx].append(_v)

# ---------------------------------------------------------------------------
# Arpeggio bass line in A minor pentatonic, locked to the same 72-step grid.
# One arp note per 8th note (every 4 steps) = 18 slots per bar.
# Each note lasts 3 steps for articulation.
# ---------------------------------------------------------------------------

A1 = 33
C2 = 36
D2 = 38
E2 = 40
G2 = 43
A2 = 45
C3 = 48
E3 = 52

ARP_PATTERN = [
    A1,  A1,  C2,  None,
    E2,  D2,  E2,  G2,
    A2,  None, G2, E2,
    D2,  E2,  None, A1,
    C2,  E2,
]

NOTE_DURATION = 3

ARP_NOTE_ON  = {}
ARP_NOTE_OFF = {}

for _i, _note in enumerate(ARP_PATTERN):
    _on_step  = (_i * 4) % BAR
    _off_step = (_on_step + NOTE_DURATION) % BAR
    if _note is not None:
        ARP_NOTE_ON[_on_step] = _note
        ARP_NOTE_OFF[_off_step] = True

# ---------------------------------------------------------------------------

step = 0
bar_count = 0

def loop():
    global step, bar_count
    s = step % BAR

    if s == 0 and bar_count % 4 == 0:
        amy.send(synth=10, note=CRASH, vel=0.9)

    for v in kick_map.get(s, []):
        amy.send(synth=10, note=KICK, vel=v)

    for v in snare_map.get(s, []):
        amy.send(synth=10, note=SNARE, vel=v)

    for v in hat_map.get(s, []):
        amy.send(synth=10, note=CLOSED_HAT, vel=v)

    for v in ohat_map.get(s, []):
        amy.send(synth=10, note=OPEN_HAT, vel=v)

    for v in ride_map.get(s, []):
        amy.send(synth=10, note=RIDE, vel=v)

    if bar_count % 2 == 1:
        tom_vels = tom_map_odd.get(s, [])
        for i, v in enumerate(tom_vels):
            drum = TOM_SEQ[i % len(TOM_SEQ)]
            amy.send(synth=10, note=drum, vel=v)

    if s in ARP_NOTE_ON:
        amy.send(synth=2, note=ARP_NOTE_ON[s], vel=0.75)

    if s in ARP_NOTE_OFF:
        amy.send(synth=2, vel=0)

    step += 1
    if step % BAR == 0:
        bar_count += 1