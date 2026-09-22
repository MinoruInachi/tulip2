#!/usr/bin/env python3
"""How far apart the same note lands on the modular and on the Tulip's
own audio: record both on ONE clock and compare their onsets.

    build/coreaudio_aggregate create "Studio 1824c" "Tulip 5 Audio"
    .venv-bench/bin/python tools/cv_audio_bench.py --seconds 20
    .venv-bench/bin/python tools/cv_audio_bench.py --analyze build/cvbench.npz
    build/coreaudio_aggregate destroy

The board runs `cvnote`: a Juno note through AMY and, from the same
note-on, a gate and a 1V/oct pitch on the jacks (amy's note_output).
The rack's audio comes into the Studio 1824c on inputs 1 and 2; the
Juno comes to the Mac as the Tulip's USB capture. Recorded through the
aggregate those are sample-aligned (tools/coreaudio_aggregate.m), so
the offset between an onset on one and the same note's onset on the
other is a measurement, not two clocks compared.

An ONSET here is the point where a note's envelope, rising from the
local minimum before its peak, crosses a fraction of the way up. It is
reported at 10% and 50% because the two paths have different attacks
-- Juno patch 0 opens over 30 ms, the rack's envelope is whatever it
is -- and the spread between the two thresholds says how much of any
offset is attack shape rather than timing.

POSITIVE means the Tulip's audio arrived LATER than the rack's.
"""
import argparse
import sys
import time

import numpy as np
import sounddevice as sd

RATE = 44100


CELL = RATE // 1000          # 1 ms cells: every time below is in ms


def envelope(x, hold_ms=15):
    """Per-millisecond peak, then a CAUSAL running max over hold_ms.

    A rectified-and-averaged envelope wobbles at the tone's own period
    -- the rack's VCO sat near 50 Hz and a 2 ms average of it went up
    and down every 10 ms, which read as an onset every 96 ms. A running
    MAX has no ripple and delays nothing at a rise: the first loud
    millisecond lifts it in that same cell."""
    n = len(x) // CELL
    cells = np.abs(x[:n * CELL].astype(np.float32)).reshape(n, CELL).max(axis=1)
    out = cells.copy()
    for k in range(1, hold_ms):
        out[k:] = np.maximum(out[k:], cells[:-k])
    return out


def onsets(env, min_gap_ms=120, fracs=(0.1, 0.5)):
    """Peaks at least min_gap_ms apart, each with the cell (ms) where
    the envelope crossed each fraction of the rise from the minimum
    before it. Returns [(peak_ms, {frac: onset_ms})...]."""
    floor = env.max() * 0.15
    peaks = []
    i, n = 0, len(env)
    while i < n:
        if env[i] > floor:
            j = min(n, i + min_gap_ms)
            k = i + int(np.argmax(env[i:j]))
            peaks.append(k)
            i = k + min_gap_ms
        else:
            i += 1
    out = []
    for p in peaks:
        lo = max(0, p - min_gap_ms)
        m = lo + int(np.argmin(env[lo:p + 1]))
        base, top = env[m], env[p]
        d = {}
        for f in fracs:
            d[f] = m + int(np.argmax(env[m:p + 1] >= base + f * (top - base)))
        out.append((p, d))
    return out


def analyze(data, mod_ch, tul_ch, fracs=(0.1, 0.5)):
    mod = np.max(np.abs(data[:, mod_ch].astype(np.int32)), axis=1)
    tul = np.max(np.abs(data[:, tul_ch].astype(np.int32)), axis=1)
    print("peak int16: rack %d, tulip %d" % (mod.max(), tul.max()))
    if mod.max() < 500 or tul.max() < 500:
        print("one side is near silent -- is the rack patched, is cvnote running?")
    em, et = envelope(mod), envelope(tul)
    om, ot = onsets(em, fracs=fracs), onsets(et, fracs=fracs)
    print("onsets: rack %d, tulip %d" % (len(om), len(ot)))
    if len(om) > 1:
        sp = np.diff([p for p, _ in om]).astype(np.float32)
        print("rack note spacing: median %.1f ms (min %.1f max %.1f)" % (np.median(sp), sp.min(), sp.max()))
    for f in fracs:
        offs = []
        for pt, dt in ot:
            best = None
            for pm, dm in om:
                d = float(dt[f] - dm[f])
                if abs(d) < 120 and (best is None or abs(d) < abs(best)):
                    best = d
            if best is not None:
                offs.append(best)
        if not offs:
            print("%2d%% onset: no matched pairs" % (f * 100))
            continue
        offs = np.array(offs)
        print("%2d%% onset: tulip audio - rack audio = median %+.1f ms  (min %+.1f, max %+.1f, sd %.1f, n=%d)"
              % (f * 100, np.median(offs), offs.min(), offs.max(), offs.std(), len(offs)))
        print("          per note: " + " ".join("%+.0f" % o for o in offs[:24]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--device", default="tulip5 bench agg")
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--mod-ch", type=int, nargs=2, default=(0, 1), help="rack channels in the aggregate")
    ap.add_argument("--tulip-ch", type=int, nargs=2, default=(18, 19), help="Tulip channels in the aggregate")
    ap.add_argument("--save", default="build/cvbench.npz")
    ap.add_argument("--analyze", default=None, help="skip recording; analyze this .npz")
    a = ap.parse_args()
    if a.analyze:
        data = np.load(a.analyze)["data"]
    else:
        dev = None
        for i, d in enumerate(sd.query_devices()):
            if a.device.lower() in d["name"].lower():
                dev = i
        if dev is None:
            sys.exit("no device %r -- run coreaudio_aggregate create first" % a.device)
        nch = sd.query_devices(dev)["max_input_channels"]   # ALL of them: one recording serves every comparison
        print("recording %.0f s from %s, %d channels..." % (a.seconds, sd.query_devices(dev)["name"], nch))
        data = sd.rec(int(a.seconds * RATE), samplerate=RATE, channels=nch,
                      dtype="int16", device=dev, blocking=True)
        np.savez_compressed(a.save, data=data, rate=RATE)
        print("saved %s" % a.save)
    analyze(data, list(a.mod_ch), list(a.tulip_ch))


if __name__ == "__main__":
    main()
