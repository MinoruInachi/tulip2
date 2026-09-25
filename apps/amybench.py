# amybench: AMY polyphony ramp on Tulip 2. `import amybench` from the
# on-screen REPL (or serial). Holds an n-note chord of patch 0 (Juno)
# at each step and reports AMY's render load next to per-core CPU.
#
# amy caps a single synth at MAX_VOICES_PER_INSTRUMENT (32) — and
# ASKING for more abort()s the whole board (amy-side bug, found the
# hard way) — so the chord is spread round-robin across up to 4 synths.
# The osc/voice pools behind it are sized in drivers/amy_p4.c
# (1024 oscs / 128 voices on the P4; amy's S3-sized defaults ran out at
# ~22 Juno voices while the cores sat half idle).
#
# The load number is amy_get_render_load(): render time of the last
# audio block over the block budget (128 samples @ 44100 = 2.9 ms; the
# block is BLOCK_SIZE_BITS in the build, and c_amy.limits()["block"]
# reports what this firmware got).
# 1.00 means the renderer no longer keeps up. AMY's overload failsafe
# (reset at sustained >= 0.98) is disabled during the ramp, restored
# after. Device-only: needs c_amy.
import time

import amy
import c_amy
import surfer

SYNTH_BASE = 12           # synths 12..15; boot defaults live on 1 and 10
PER_SYNTH_MAX = 32        # amy's MAX_VOICES_PER_INSTRUMENT — never exceed
VEL = 0.2                 # sustained chords: keep the bench polite


def _spread(n):
    """n voices -> [(synth, voices)] over as few synths as needed."""
    k = (n + PER_SYNTH_MAX - 1) // PER_SYNTH_MAX
    per = (n + k - 1) // k
    out = []
    left = n
    for i in range(k):
        take = min(per, left)
        out.append((SYNTH_BASE + i, take))
        left -= take
    return out


def run(patch=0, start=4, step=4, max_voices=128, hold_ms=1500):
    if not c_amy.start():
        print("amybench: amy not running")
        return []
    c_amy.set_render_load_threshold(0.0)     # 0 = failsafe off (restored below)
    print("amybench: patch %d, %d..%d voices (chords at vel %.2f)"
          % (patch, start, max_voices, VEL))
    print("voices  synths   load avg   load max   cpu")
    results = []
    prev = {}
    try:
        n = start
        while n <= max_voices:
            plan = _spread(n)
            for synth, v in plan:
                if prev.get(synth) != v:
                    amy.send(synth=synth, patch=patch, num_voices=v)
                    prev[synth] = v
            time.sleep_ms(250)
            note = 0
            for synth, v in plan:
                for i in range(v):
                    # stacked fourths from C1 across the whole chord
                    amy.send(synth=synth, note=24 + (note * 5) % 72, vel=VEL)
                    note += 1
            time.sleep_ms(300)               # past the attack transient
            surfer.cpu()                     # reset the measurement window
            loads = []
            t0 = time.ticks_ms()
            while time.ticks_diff(time.ticks_ms(), t0) < hold_ms:
                loads.append(c_amy.render_load())
                time.sleep_ms(50)
            cpu = surfer.cpu()
            avg = sum(loads) / len(loads)
            peak = max(loads)
            print("  %4d    %d       %5.2f      %5.2f   %s"
                  % (n, len(plan), avg, peak,
                     " / ".join("%2.0f%%" % c for c in cpu)))
            results.append((n, avg, peak, cpu))
            note = 0
            for synth, v in plan:
                for i in range(v):
                    amy.send(synth=synth, note=24 + (note * 5) % 72, vel=0)
                    note += 1
            time.sleep_ms(400)               # release tails
            if avg >= 1.0:
                print("amybench: saturated at %d voices" % n)
                break
            n += step
    finally:
        c_amy.set_render_load_threshold(0.98)   # the shipped default
        for synth in prev:
            amy.send(synth=synth, num_voices=0)  # free the bench synths
    return results


run()
