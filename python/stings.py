"""The startup sting: what Tulip 2 plays as it comes up.

A SHORT RISING FIGURE WITH A LONG TAIL -- the Windows 95 sound's shape
(Eno's: three and a quarter seconds, a bell-like arpeggio climbing
through a chord into a wash of reverb) -- built from friend's own
palette: the Juno chime and bell patches its wait music is made of,
over a soft pad, through a reverb the tail can live in.

This module is PURE. It knows nothing about amy, surfer or the
machine: a sting is a dict of parameters, `plan()` turns one into a
list of timed note events plus the length they span, and `fx()` says
what to put on the bus. Two callers read it and neither may import the
other --

    apps/sting.py          the designer: knobs over every parameter,
                           a play button, the presets as buttons
    tools/sting_render.py  the same presets rendered to WAV through
                           the CPython amy package, so a candidate can
                           be listened to off the machine

-- and tulip.py is the third, once a winner is chosen: the boot plays
`PRESETS[STARTUP]` through synth.py where the C `startup_bleep` sits
today. Keeping the plan here rather than in the app is what lets the
boot play exactly what the designer auditioned.

Every parameter is in its own units (a MIDI note, milliseconds, a
level), never a knob position: the designer maps knobs onto RANGES and
back, the renderer never sees a knob at all.
"""

# Chord shapes, as semitones above the root. A figure longer than the
# shape climbs on through the next octave, so every shape rises for as
# many notes as it is asked for; none has a wrong order, which is what
# lets `count` be a knob rather than a per-shape list.
SHAPES = (
    ("maj9", (0, 4, 7, 11, 14)),
    ("quartal", (0, 5, 9)),            # friend's flourish: 76 81 85 88 93
    ("lydian", (0, 2, 4, 6, 7, 9, 11)),
    ("penta", (0, 2, 4, 7, 9)),
    ("sus", (0, 2, 7, 9)),
    ("min9", (0, 3, 7, 10, 14)),
    ("fifths", (0, 7)),
    ("octaves", (0,)),
)

# The palette. Juno patch numbers, friend's three first (its pad, its
# beep and its stab), then the bells and chimes beside them in the bank.
# Every entry was rendered and HEARD TO SOUND through the CPython amy
# (tools/sting_render.py's probe, 2026-10-04): High Bells (116), Toy
# Rhodes (109) and Orchestral Pad (74) came out as exact silence there
# and are left out rather than offered as a choice that plays nothing.
# Space Chimes and Pluck Bell are quiet patches (a tenth of Ping Bell's
# peak), which is what the level knob's range above 1 is for.
BELLS = (
    (118, "Ping Bell"),         # friend's beep
    (72, "Space Chimes"),       # friend's pad
    (52, "Pluck Bell"),         # friend's stab, and its flourish
    (76, "Organ Bell"),
    (95, "Chorused Bell"),
    (102, "Chorus Bell 2"),
    (13, "Celeste"),
    (16, "Clock Chimes"),
    (66, "Chorus Vibes"),
    (70, "Perc. Pluck"),
)
PADS = (
    (None, "none"),
    (72, "Space Chimes"),
    (101, "Ethereal"),
    (64, "Strings"),
    (47, "Synth Pad"),
    (90, "Dark Ensemble"),
    (6, "Choir"),
    (21, "String III"),
    (94, "Phase Ensemble"),
)

# (low, high) for every numeric parameter: the designer's knob travel
# and random()'s dice. The indices into the three tables above are
# bounded by the tables.
RANGES = {
    "root": (48, 79),          # MIDI note the figure starts on
    "count": (2, 9),           # notes in the figure
    "gap": (40, 600),          # ms between the first two onsets
    "curve": (-1.0, 1.0),      # <0 accelerando, 0 even, >0 ritardando
    "hold": (0, 3000),         # ms the last note (and the pad) is held
    "vel0": (0.0, 1.0),        # velocity of the first note...
    "vel1": (0.0, 1.0),        # ...and of the last; a ramp between
    "pan": (0.0, 1.0),         # how far the figure sweeps left to right
    "pad_level": (0.0, 1.0),
    "pad_delay": (0, 2000),    # ms after the first note the pad comes in
    "level": (0.0, 3.0),       # the sting's bus volume (amy takes >1)
    "reverb": (0.0, 3.0),
    "live": (0.0, 0.99),       # reverb liveness: the tail's length
    "damp": (0.0, 1.0),
    "chorus": (0.0, 1.0),
    "echo": (0.0, 1.0),
    "echo_ms": (20, 743),
    "echo_fb": (0.0, 0.95),
}
INTS = ("root", "count", "gap", "hold", "pad_delay", "echo_ms")

DEFAULTS = {
    "root": 64, "count": 5, "shape": 0, "gap": 260, "curve": 0.3,
    "hold": 1200, "bell": 0, "vel0": 0.55, "vel1": 0.85, "pan": 0.7,
    "pad": 1, "pad_level": 0.35, "pad_delay": 0, "level": 1.0,
    "reverb": 1.8, "live": 0.92, "damp": 0.45, "chorus": 0.0,
    "echo": 0.0, "echo_ms": 300, "echo_fb": 0.3,
}

# The examples. Each is DEFAULTS with these changed; the designer's
# preset buttons and the render tool read the same table.
PRESETS = (
    ("eno", dict(root=60, count=6, shape=0, gap=330, curve=0.4, hold=1600,
                 bell=0, vel0=0.5, vel1=0.9, pan=0.8, pad=1, pad_level=0.4,
                 pad_delay=0, level=0.4, reverb=2.2, live=0.95, damp=0.4)),
    ("chimes", dict(root=69, count=5, shape=3, gap=180, curve=0.0, hold=900,
                    bell=1, vel0=0.7, vel1=0.9, pan=0.9, pad=0, level=3.0,
                    reverb=1.6, live=0.9, damp=0.5, chorus=0.6)),
    # chimes, up a MINOR NINTH chord instead of the pentatonic: the
    # startup sound, chosen on the bench 2026-10-05
    ("min9 chimes", dict(root=57, count=5, shape=5, gap=180, curve=0.0,
                         hold=900, bell=1, vel0=0.7, vel1=0.9, pan=0.9,
                         pad=0, level=2.4, reverb=1.6, live=0.9, damp=0.5,
                         chorus=0.6)),
    ("pluck", dict(root=64, count=8, shape=2, gap=150, curve=-0.6, hold=800,
                   bell=2, vel0=0.4, vel1=0.95, pan=0.6, pad=2, pad_level=0.3,
                   pad_delay=400, level=1.3, reverb=1.4, live=0.9, damp=0.5,
                   echo=0.35, echo_ms=240, echo_fb=0.4)),
    ("fifths", dict(root=52, count=4, shape=6, gap=420, curve=0.5, hold=2200,
                    bell=3, vel0=0.5, vel1=0.8, pan=0.5, pad=3, pad_level=0.5,
                    pad_delay=0, level=0.45, reverb=2.5, live=0.96, damp=0.3)),
    ("dawn", dict(root=67, count=3, shape=4, gap=520, curve=0.6, hold=2600,
                  bell=4, vel0=0.45, vel1=0.7, pan=0.6, pad=2, pad_level=0.6,
                  pad_delay=0, level=0.4, reverb=2.8, live=0.97, damp=0.35,
                  chorus=0.3)),
    ("friend", dict(root=76, count=5, shape=1, gap=120, curve=0.0, hold=600,
                    bell=2, vel0=0.8, vel1=1.0, pan=0.5, pad=0, level=3.0,
                    reverb=1.8, live=0.9, damp=0.5)),
)

STARTUP = "min9 chimes"   # the one the boot plays

NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_name(n):
    return "%s%d" % (NAMES[n % 12], n // 12 - 1)


def preset(name):
    """DEFAULTS with the named preset's changes over it; the first
    preset for a name nothing matches."""
    for nm, over in PRESETS:
        if nm == name:
            break
    else:
        over = PRESETS[0][1]
    p = dict(DEFAULTS)
    p.update(over)
    return p


def clamp(p):
    """A parameter dict with every value inside its range and every
    index inside its table -- what a saved file or a random throw is
    put through before it is played."""
    out = dict(DEFAULTS)
    for k, v in p.items():
        if k in RANGES:
            lo, hi = RANGES[k]
            v = lo if v < lo else hi if v > hi else v
            out[k] = int(round(v)) if k in INTS else float(v)
        elif k in ("shape", "bell", "pad"):
            n = len(SHAPES if k == "shape" else BELLS if k == "bell" else PADS)
            out[k] = int(v) % n
    return out


def random_params(rnd):
    """A throw of the dice: `rnd` is a module or object with random()
    and randint(), so MicroPython's and CPython's both serve."""
    p = {}
    for k, (lo, hi) in RANGES.items():
        p[k] = rnd.randint(lo, hi) if k in INTS else lo + (hi - lo) * rnd.random()
    p["count"] = rnd.randint(3, 7)
    p["gap"] = rnd.randint(60, 450)
    p["level"] = 0.8
    p["vel1"] = max(p["vel0"], p["vel1"])      # a rise rises
    p["reverb"] = 1.0 + 2.0 * rnd.random()     # the brief says a tail
    p["live"] = 0.85 + 0.14 * rnd.random()
    p["shape"] = rnd.randint(0, len(SHAPES) - 1)
    p["bell"] = rnd.randint(0, len(BELLS) - 1)
    p["pad"] = rnd.randint(0, len(PADS) - 1)
    return clamp(p)


def notes_of(p):
    """The figure's notes, low to high."""
    shape = SHAPES[p["shape"] % len(SHAPES)][1]
    L = len(shape)
    return [p["root"] + shape[i % L] + 12 * (i // L) for i in range(p["count"])]


def plan(p):
    """-> (events, length_ms). Each event is a dict with `at` (ms from
    the start), `voice` ("bell" or "pad"), `note`, `vel` (0 is the
    note-off) and, on a bell, `pan`. Sorted by time."""
    p = clamp(p)
    notes = notes_of(p)
    n = len(notes)
    span = float(p["gap"]) * (n - 1)
    # the onset curve: f**k with k>1 bunches the notes toward the end
    # (an accelerando) and k<1 toward the start (a ritardando), so one
    # knob covers "even", "hurrying" and "landing"
    k = 2.0 ** (-p["curve"] * 1.5)
    ev = []
    last = 0.0
    for i, note in enumerate(notes):
        f = i / float(n - 1) if n > 1 else 1.0
        at = span * (f ** k)
        last = at
        ev.append({"at": at, "voice": "bell", "note": note,
                   "vel": p["vel0"] + (p["vel1"] - p["vel0"]) * f,
                   "pan": 0.5 + p["pan"] * (f - 0.5)})
    end = last + p["hold"]
    for note in notes:
        ev.append({"at": end, "voice": "bell", "note": note, "vel": 0.0})
    if p["pad"] and PADS[p["pad"] % len(PADS)][0] is not None and p["pad_level"] > 0:
        shape = SHAPES[p["shape"] % len(SHAPES)][1]
        chord = [p["root"] - 12 + s for s in shape[:3]]
        for note in chord:
            ev.append({"at": float(p["pad_delay"]), "voice": "pad",
                       "note": note, "vel": p["pad_level"]})
        for note in chord:
            ev.append({"at": max(end, float(p["pad_delay"]) + 200), "voice": "pad",
                       "note": note, "vel": 0.0})
    ev.sort(key=lambda e: e["at"])
    return ev, end


def fx(p):
    """The bus rack for a sting, as amy's own argument shapes: what
    Group.fx() takes, keyword by keyword."""
    p = clamp(p)
    return {
        "reverb": [p["reverb"], p["live"], p["damp"], 3000],
        "chorus": [p["chorus"]],
        "echo": [p["echo"], p["echo_ms"], 743, p["echo_fb"], 0],
    }


def describe(p):
    """One line a person can read: the notes and the timing."""
    p = clamp(p)
    ev, end = plan(p)
    return "%s  %s  %.1f s + tail" % (
        " ".join(note_name(n) for n in notes_of(p)),
        BELLS[p["bell"] % len(BELLS)][1], end / 1000.0)
