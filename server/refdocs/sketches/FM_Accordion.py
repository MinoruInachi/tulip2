# AMYboard Sketch
# DESCRIPTION: FM Accordion with bass, chord and melody splits
#
# *** tested only on the simulator - notes seem to spill even with "grab_midi_notes=0" ?!? ***
#
# - octave-stacking "stops" on melody part (controlled by CC#1: 0=8', 1=16'+8', 2=8'+4', 3=16'+4')
# - minimal "Stradella Bass System", with one octave bass and one octave (mostly) diatonic chords.
# - assuming a 61-key keyboard set to generate notes 36..96, split in 36..47, 48..59, 60..96 zones.

import amy, midi

# Patch 180 is the DX7 FM ACCORDION patch
ACCORDION_PATCH = 180

# Target base offsets - change +/- 12 to adjust each section's octaves
MLDY_OFFSET = 48
BASS_OFFSET = 36
# While melody and chords may overlap, bass and chords should be two contiguos octaves
MLDY_ULIMIT = MLDY_OFFSET + 36
CHRD_OFFSET = BASS_OFFSET + 12

amy.reset()

# Synth 1: melody (60..96 -> 48..84)
amy.send(synth=1, patch=ACCORDION_PATCH, num_voices=4, grab_midi_notes=0)

# Synth 2: bass (24..47 folded -> 36..47) + chords (48..59 each gen a triad -> 48..59)
amy.send(synth=2, patch=ACCORDION_PATCH, num_voices=4, grab_midi_notes=0)

# Diatonic chord map: key offset from 48 -> list of chord note offsets from CHRD_OFFSET
# white keys produce triads from the diatonic scale: CM, Dm, Em, FM, GM, Am, Bd
# black keys add some useful extras (7 or M variant of the white key on the right)
CHORD_MAP = {
    0:  [ 0,  4,  7],   # C  -> CM    C   E   G  (C)
    1:  [ 2,  6,  9],   # C# -> DM    D   F#  A  (D)
    2:  [ 2,  5,  9],   # D  -> Dm    D   F   A  (D)
    3:  [ 8, 11,  2],   # D# -> E7    E   G# (B)  D
    4:  [ 4,  7, 11],   # E  -> Em    E   G   B  (E)
    5:  [ 5,  9,  0],   # F  -> FM    F   A   C  (F)
    6:  [11,  2,  5],   # F# -> G7    G   B  (D)  F
    7:  [ 7, 11,  2],   # G  -> GM    G   B   D  (G)
    8:  [ 9,  1,  4],   # G# -> AM    A   C#  E  (A)
    9:  [ 9, 12,  4],   # A  -> Am    A   C   E  (A)
    10: [ 3,  6,  9],   # A# -> B7    B   D# (F#) A
    11: [ 2,  5,  8],   # B  -> Bd    B   D  (F)  G#
}

# Track active notes so we can release them on note-off
active_s1_mldy = {}
active_s2_bass = {}
active_s2_chrd = {}

# Octave stop mode (0-3), controlled by CC#1 (value // 32)
# 0 ->     8'   (passthru: just the note as-is)
# 1 -> 16' + 8' (note-12 and note)
# 2 ->  8' + 4' (note and note+12)
# 3 -> 16' + 4' (note-12 and note+12, omit original)
# NOTE: 0 has poly of 4, but 1..3 will reduce effective right hand polyphony to 2!
stop_mode = 0


def midi_cb(m):
    global stop_mode
    if not m or len(m) < 3:
        return
    status = m[0] & 0xF0
    note = m[1]
    ivel = m[2]
    fvel = ivel / 127.0

    print( "MIDI RX:" + " 0x%02X" % status + " 0x%02X" % note + " 0x%02X" % ivel )

    # CC#1 -> stop mode (value // 32 gives 0..3)
    if status == 0xB0 and note == 1:
        stop_mode = (ivel // 32) % 4
        print("STOPS = %d" % stop_mode)
        print("")
        return

    if status == 0x90 and ivel > 0:
        # Range 1: bass 24..47 -> fold to [BASS_OFFSET+0..BASS_OFFSET+11] on synth 2
        if note < 36 or note > 96:
            return
        elif 36 <= note <= 47:
            n = BASS_OFFSET + (note % 12)
            active_s2_bass[note] = [n]
            print("[2] BASS: %03d" % n)
            amy.send(synth=2, note=n, vel=fvel, pan=0.37)
        # Range 2: chord triggers 48..59 -> synth 2 notes 36..47
        elif 48 <= note <= 59:
            offset = note % 12
            if offset in CHORD_MAP:
                chord_notes = [CHRD_OFFSET + i for i in CHORD_MAP[offset]]
                active_s2_chrd[note] = chord_notes
                for n in chord_notes:
                    print("[2] CHRD: %03d" % n)
                    amy.send(synth=2, note=n, vel=fvel, pan=0.43)
        # Range 3: melody 60..96 -> synth 1 notes 48..84, with stop stacking
        elif 60 <= note <= 96:
            base = MLDY_OFFSET + note - 60
            if   stop_mode == 0:
                n = base
                active_s1_mldy[note] = [n]
                print("[1] M(010): %03d" % n)
                amy.send(synth=1, note=n, vel=fvel, pan=0.60)
            elif stop_mode == 1:
                n = base
                active_s1_mldy[note] = [n]
                print("[1] M(110): %03d" % n)
                amy.send(synth=1, note=n, vel=fvel, pan=0.60)
                n = base - 12
                if n >= MLDY_OFFSET:
                    active_s1_mldy[note].append(n)
                    print("[1] M(110): %03d" % n)
                    amy.send(synth=1, note=n, vel=fvel, pan=0.60)
            elif stop_mode == 2:
                n = base
                print("[1] M(011): %03d" % n)
                active_s1_mldy[note] = [n]
                amy.send(synth=1, note=n, vel=fvel, pan=0.60)
                n = base + 12
                if n <= MLDY_ULIMIT:
                    active_s1_mldy[note].append(n)
                    print("[1] M(011): %03d" % n)
                    amy.send(synth=1, note=n, vel=fvel, pan=0.60)
            else:   # mode == 3:
                n = base - 12
                if n < MLDY_OFFSET:
                    n = base
                active_s1_mldy[note] = [n]
                print("[1] M(101): %03d" % n)
                amy.send(synth=1, note=n, vel=fvel, pan=0.60)
                n = base + 12
                if n > MLDY_ULIMIT:
                    n = base
                active_s1_mldy[note].append(n)
                print("[1] M(101): %03d" % n)
                amy.send(synth=1, note=n, vel=fvel, pan=0.60)
        else:
            return

    elif status == 0x80 or (status == 0x90 and ivel == 0):
        for n in active_s1_mldy.pop(note, []):
            amy.send(synth=1, note=n, vel=0)
        for n in active_s2_bass.pop(note, []):
            amy.send(synth=2, note=n, vel=0)
        for n in active_s2_chrd.pop(note, []):
            amy.send(synth=2, note=n, vel=0)

midi.add_callback(midi_cb)

def loop():
    pass

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """
i1ic255Z
i1iv4in8Z
i1v0w8a,,,0.000f,,,1.000Q0.600b0.160L1o3O2,3,4,5,6,7A,,,1.000,0,1.000,0,1.000,731,1.000T2X3Z
i1v1a,,0.000f5.833Q0.600P0.250Z
i1v2a0.149,,0.000Q0.600P0.250I6.008L1A,0.000,,0.459,286,0.545,11497,0.068,420,0.000T2Z
i1v3a0.250,,0.000Q0.600P0.250I0.999L1A,0.000,20,1.000,2103,0.545,11497,0.068,666,0.000T2Z
i1v4a0.917,,0.000Q0.600P0.250I2.000L1A,0.000,51,1.000,2103,0.545,2439,1.000,68,0.000T2Z
i1v5a0.048,,0.000Q0.600P0.250I3.007L1A,0.000,1,1.000,2103,0.545,10060,0.088,695,0.000T2Z
i1v6a,,0.000Q0.600P0.250I0.501L1A,0.000,,1.000,2103,0.545,10060,0.088,43,0.000T2Z
i1v7a0.707,,0.000Q0.600P0.250I1.000L1A,0.000,51,1.000,2103,0.545,4790,0.229,25,0.000T2Z
i1V1.000x0.000,0.000,0.000M0.000,500.000,1365.333,0.000,0.000k0.000,320.000,0.500,0.500h0.000,0.850,0.500,3000.000Z
i2ic255Z
i2iv4in8Z
i2v0w8a,,,0.000f,,,1.000Q0.430b0.160L1o3O2,3,4,5,6,7A,,,1.000,0,1.000,0,1.000,731,1.000T2X3Z
i2v1a,,0.000f5.833Q0.430P0.250Z
i2v2a0.149,,0.000Q0.430P0.250I6.008L1A,0.000,,0.459,286,0.545,11497,0.068,420,0.000T2Z
i2v3a0.250,,0.000Q0.430P0.250I0.999L1A,0.000,20,1.000,2103,0.545,11497,0.068,666,0.000T2Z
i2v4a0.917,,0.000Q0.430P0.250I2.000L1A,0.000,51,1.000,2103,0.545,2439,1.000,68,0.000T2Z
i2v5a0.048,,0.000Q0.430P0.250I3.007L1A,0.000,1,1.000,2103,0.545,10060,0.088,695,0.000T2Z
i2v6a,,0.000Q0.430P0.250I0.501L1A,0.000,,1.000,2103,0.545,10060,0.088,43,0.000T2Z
i2v7a0.707,,0.000Q0.430P0.250I1.000L1A,0.000,51,1.000,2103,0.545,4790,0.229,25,0.000T2Z
"""
