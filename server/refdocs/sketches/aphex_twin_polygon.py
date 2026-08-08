# AMYboard Sketch
# DESCRIPTION: Aphex Twin / Polygon Window style IDM beat: glitchy drums, FM acid leads, detuned sine pads, and LFO-surfed sinewaves
import amy, sequencer, random

amy.reset()
sequencer.tempo(148)  # Polygon Window tempo: fast and twitchy

# ─── DRUMS: synth 10, GM PCM map ──────────────────────────────────────────────
amy.send(synth=10, num_voices=6, synth_flags=3, patch=258)

KICK   = 36
SNARE  = 38
CLAP   = 39
CHAT   = 42  # closed hi-hat
OHAT   = 46  # open hi-hat
RIM    = 37
TOM_LO = 45

# ─── ACID / FM LEAD: DX7 patch 134 (rubbery metallic) on synth 2 ─────────────
amy.send(synth=2, patch=134, num_voices=2)
amy.send(synth=2, portamento=30)

# ─── SINE-SURFING PAD: custom synth with detuned sines + slow LFO ─────────────
# 4 voices, 2 oscs per voice: osc0 = carrier sine, osc1 = ultra-slow LFO
amy.send(synth=3, num_voices=4, oscs_per_voice=2)
# Carrier: sine with slowly evolving filter, tracks MIDI note
amy.send(synth=3, osc=0, wave=amy.SINE,
         freq='440,1,0,0,0,0.018,1',   # note-track + tiny mod depth for pitch drift
         mod_source=1,
         filter_type=amy.FILTER_LPF,
         filter_freq={'const': 600, 'mod': 0.4},
         resonance=2.5,
         bp0='80,1,4000,0.7,2000,0')
# LFO: very slow sine, no vel so it stays silent
amy.send(synth=3, osc=1, wave=amy.SINE, freq=0.07, amp=1)

# ─── SUB-BASS SINE: synth 4, deep resonant sine ───────────────────────────────
amy.send(synth=4, num_voices=1, oscs_per_voice=1)
amy.send(synth=4, osc=0, wave=amy.SINE,
         freq='440,1',
         filter_type=amy.FILTER_LPF,
         filter_freq=180,
         resonance=1.2,
         bp0='5,1,600,0.6,300,0')

# ─── GLOBAL EFFECTS ───────────────────────────────────────────────────────────
amy.send(reverb="0.55,0.82,0.12")
amy.send(chorus="0.4,2,0.25")
amy.send(echo="0.25,220,0.3,0.3")

# ─── MUSIC DATA ──────────────────────────────────────────────────────────────
# Pentatonic minor root pool (Aphex loves D minor / A minor areas)
ROOTS = [38, 41, 45, 50]   # D2, F2, A2, D3

# Scale: D minor pentatonic offsets from root (spread across octaves)
SCALE = [0, 3, 7, 10, 12, 15, 19, 22, 24]

# Pad chord MIDI notes (A minor / D minor flavours)
PAD_CHORDS = [
    [45, 52, 57, 60],  # Am
    [38, 45, 50, 53],  # Dm
    [43, 50, 55, 58],  # Gm
    [40, 47, 52, 55],  # Em
]

# ─── IDM DRUM PATTERNS (16-step) ─────────────────────────────────────────────
KICK_PATTERNS = [
    [1,0,0,0, 0,0,1,0, 0,1,0,0, 0,0,0,0],
    [1,0,0,1, 0,0,0,0, 1,0,0,0, 1,0,0,0],
    [1,0,0,0, 0,0,0,1, 1,0,0,1, 0,0,0,0],
    [1,0,0,0, 1,0,0,0, 0,0,1,0, 1,0,1,0],
]
SNARE_PATTERNS = [
    [0,0,0,0, 1,0,0,0, 0,0,0,0, 1,0,0,0],
    [0,0,0,0, 1,0,0,1, 0,0,0,0, 1,0,0,0],
    [0,0,0,0, 1,0,0,0, 0,1,0,0, 1,0,0,1],
    [0,0,1,0, 0,0,1,0, 0,0,0,0, 1,0,1,0],
]
HAT_PATTERNS = [
    [1,0,1,0, 1,0,1,0, 1,0,1,0, 1,0,1,0],
    [1,1,0,1, 1,0,1,1, 0,1,1,0, 1,1,0,1],
    [1,0,1,1, 0,1,0,1, 1,0,1,0, 0,1,1,0],
    [0,1,1,0, 1,0,0,1, 1,1,0,1, 0,1,0,1],
]

def make_acid_pattern(root):
    pat = []
    for _ in range(16):
        if random.random() < 0.28:
            pat.append(None)
        else:
            note = root + random.choice(SCALE)
            vel = 0.85 if random.random() < 0.35 else 0.55
            pat.append((note, vel))
    return pat

# ─── STATE ────────────────────────────────────────────────────────────────────
step       = 0
bar        = 0
root       = ROOTS[0]

kick_pat   = KICK_PATTERNS[0]
snare_pat  = SNARE_PATTERNS[0]
hat_pat    = HAT_PATTERNS[0]
acid_pat   = make_acid_pattern(root)
pad_idx    = 0
prev_acid  = None

# Helper: every other loop() call is a 16th note (loop = 32nd)
def is_16th():
    return step % 2 == 0

def s16():
    return (step // 2) % 16

def loop():
    global step, bar, root, kick_pat, snare_pat, hat_pat, acid_pat, prev_acid, pad_idx

    step += 1
    if step < 3:
        return

    # ── 16th-note grid ────────────────────────────────────────────────────────
    if not is_16th():
        return

    s = s16()

    # ── DRUMS ─────────────────────────────────────────────────────────────────
    if kick_pat[s]:
        v = 1.0 if s == 0 else random.uniform(0.75, 1.0)
        amy.send(synth=10, note=KICK, vel=v)

    if snare_pat[s]:
        amy.send(synth=10, note=SNARE, vel=random.uniform(0.65, 0.85))
        # occasional clap layer
        if random.random() < 0.4:
            amy.send(synth=10, note=CLAP, vel=0.5)

    if hat_pat[s]:
        # sparse open hats
        if random.random() < 0.12:
            amy.send(synth=10, note=OHAT, vel=random.uniform(0.3, 0.55))
        else:
            amy.send(synth=10, note=CHAT, vel=random.uniform(0.25, 0.6))

    # occasional rim shot ghost
    if random.random() < 0.07:
        amy.send(synth=10, note=RIM, vel=random.uniform(0.15, 0.35))

    # occasional tom fill near bar end
    if s in [13, 14, 15] and random.random() < 0.08:
        amy.send(synth=10, note=TOM_LO, vel=random.uniform(0.4, 0.7))

    # ── ACID FM LEAD ──────────────────────────────────────────────────────────
    bs = acid_pat[s]
    if bs is None:
        if prev_acid is not None:
            amy.send(synth=2, vel=0)
            prev_acid = None
    else:
        note, vel = bs
        amy.send(synth=2, note=note, vel=vel)
        prev_acid = note

    # ── SUB BASS (root on beat 1 and beat 3) ──────────────────────────────────
    if s == 0:
        amy.send(synth=4, note=root - 12, vel=0.7)
    elif s == 8:
        sub_note = root - 12 + random.choice([0, 3, 5])
        amy.send(synth=4, note=sub_note, vel=0.55)
    elif s in [4, 12]:
        amy.send(synth=4, vel=0)

    # ── PAD CHORD (every 4 bars, trigger on beat 1) ───────────────────────────
    if s == 0 and bar % 4 == 0:
        # Note off old pad
        amy.send(synth=3, vel=0)
        chord = PAD_CHORDS[pad_idx % len(PAD_CHORDS)]
        for n in chord:
            amy.send(synth=3, note=n, vel=0.35)

    # ── BAR BOUNDARY: variation logic ─────────────────────────────────────────
    if s == 0:
        bar += 1

        # Every 2 bars: maybe mutate hat pattern
        if bar % 2 == 0 and random.random() < 0.5:
            hat_pat = random.choice(HAT_PATTERNS)

        # Every 4 bars: rotate main patterns, new acid, maybe shift root
        if bar % 4 == 0:
            kick_pat  = random.choice(KICK_PATTERNS)
            snare_pat = random.choice(SNARE_PATTERNS)
            pad_idx  += 1
            if random.random() < 0.4:
                root = random.choice(ROOTS)
            acid_pat = make_acid_pattern(root)

        # Every 8 bars: glitch burst — briefly ramp echo
        if bar % 8 == 0:
            amy.send(echo="0.5,110,0.6,0.5")
        elif bar % 8 == 1:
            amy.send(echo="0.25,220,0.3,0.3")