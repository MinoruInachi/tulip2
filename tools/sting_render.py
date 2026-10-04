#!/usr/bin/env python3
"""Render the startup-sting presets to WAV, off the machine.

    python3 tools/sting_render.py                 # every preset -> build/stings/
    python3 tools/sting_render.py eno dawn        # some of them
    python3 tools/sting_render.py --out /tmp/x    # somewhere else
    python3 tools/sting_render.py --one all.wav   # every preset in ONE
                                                  # file, each to the end
                                                  # of its tail, a second
                                                  # of silence between

The same `python/stings.py` the designer app plays from, through the
CPython `amy` package (pip's, the pinned submodule's near relative), so
a candidate can be listened to on a phone from a chat, or lined up in
a DAW, without a Tulip in the room. Each file is the sting plus four
seconds of tail, 16-bit stereo at 44.1 kHz, and the peak and length
are printed so a preset that clips says so here first.

It mirrors apps/sting.py's play(): two instruments on one bus, the
rack from stings.fx(), every note scheduled in ticks from one reading
of the clock. The one thing it cannot share is synth.py -- that module
boots the machine's allocator and wants c_amy -- so the synth numbers
and the bus are picked here, high and out of the default synths' way.
"""
import os
import sys
import wave

try:
    import amy
    import numpy as np
except ImportError as e:
    sys.exit("needs the CPython amy package and numpy: %s" % e)

# AFTER amy: its package does `import tulip` to look for a C API, and
# with python/ on the path first that name is tulip.py, which boots a
# machine (CLAUDE.md, "`import tulip` is a name amy also wants").
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "python"))

import stings  # noqa: E402

BELL, PAD, BUS = 20, 21, 3
TEMPO = 108.0
TAIL_MS = 4000
RATE = 44100


def ms_ticks(ms):
    return max(1, int(ms * TEMPO * 48.0 / 60000.0 + 0.5))


def render(p, tail_ms=TAIL_MS):
    p = stings.clamp(p)
    amy.restart()
    amy.send(synth=BELL, num_voices=10, patch=stings.BELLS[p["bell"]][0], bus=BUS)
    pad = stings.PADS[p["pad"]][0]
    if pad is not None:
        amy.send(synth=PAD, num_voices=4, patch=pad, bus=BUS)
    for k, v in stings.fx(p).items():
        amy.send(bus=BUS, **{k: v})
    amy.send(bus=BUS, volume=p["level"])
    ev, end = stings.plan(p)
    t0 = 2
    for e in ev:
        kw = {"note": e["note"], "vel": e["vel"], "ticks": t0 + ms_ticks(e["at"])}
        if e["voice"] == "bell":
            if "pan" in e:
                kw["pan"] = e["pan"]
            amy.send(synth=BELL, **kw)
        elif pad is not None:
            amy.send(synth=PAD, **kw)
    s = np.asarray(amy.render((end + tail_ms) / 1000.0))
    return s, end


def trim_tail(s, floor=0.001, keep_ms=300):
    """Cut where the tail has fallen under `floor` (-60 dB) for good,
    plus a little room -- so a joined file gives every sting its whole
    reverb and not a fixed guess at it."""
    loud = np.abs(s).max(axis=1) > floor
    idx = np.nonzero(loud)[0]
    last = int(idx[-1]) if len(idx) else 0
    return s[:min(len(s), last + RATE * keep_ms // 1000)]


def render_all(names, gap_ms=1000, tail_ms=12000):
    parts = []
    for name in names:
        s, end = render(stings.preset(name), tail_ms=tail_ms)
        s = trim_tail(s)
        parts.append(s)
        parts.append(np.zeros((RATE * gap_ms // 1000, 2)))
        print("%-8s %5.2f s figure, %5.2f s with tail" % (name, end / 1000.0, len(s) / float(RATE)))
    return np.concatenate(parts[:-1])


def write_wav(path, s):
    clip = np.clip(s, -1.0, 1.0)
    pcm = (clip * 32767.0).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def main(argv):
    out = os.path.join(HERE, "build", "stings")
    names = []
    one = None
    i = 0
    while i < len(argv):
        if argv[i] == "--out":
            out = argv[i + 1]
            i += 2
        elif argv[i] == "--one":
            one = argv[i + 1]
            i += 2
        else:
            names.append(argv[i])
            i += 1
    if not names:
        names = [n for n, _o in stings.PRESETS]
    if one:
        s = render_all(names)
        write_wav(one, s)
        print("%.1f s -> %s" % (len(s) / float(RATE), one))
        return
    os.makedirs(out, exist_ok=True)
    for name in names:
        p = stings.preset(name)
        s, end = render(p)
        peak = float(np.abs(s).max())
        path = os.path.join(out, name + ".wav")
        write_wav(path, s)
        print("%-8s %5.2f s + tail  peak %.2f  %s  -> %s"
              % (name, end / 1000.0, peak, stings.describe(p), path))


if __name__ == "__main__":
    main(sys.argv[1:])
