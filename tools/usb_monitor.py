#!/usr/bin/env python3
"""Hear the Tulip's USB capture on this Mac's speakers, through a buffer
you chose and can READ.

    .venv-bench/bin/python tools/usb_monitor.py            # Tulip -> default output, 64-frame block
    .venv-bench/bin/python tools/usb_monitor.py --block 128 --latency high
    .venv-bench/bin/python tools/usb_monitor.py --out "Studio 1824c"
    .venv-bench/bin/python tools/usb_monitor.py --list

One duplex PortAudio stream, the capture device in and the speakers
out, the callback copying one to the other. It exists because a
monitoring app publishes no buffer size, so "the Mac hop is X ms" is a
guess; PortAudio reports the latency CoreAudio actually granted for
the stream it opened, and that is printed at start beside the block.
What is left after this is the input device's own driver buffer,
which no app can go under.

Every callback that arrived late or found no input is counted on the
status line -- a block too small for this machine shows up there as a
number rather than as a crackle you have to be in the room for -- and
the input's peak is printed too, so "no sound" separates into "nothing
arriving" and "arriving and not heard".

ASK IN SECONDS, NOT 'low'. On this Mac PortAudio's CoreAudio backend
reported a Tulip input stream opened with latency='low' as 103 ms and
one opened with latency=0.002 as 10.3 ms -- and the same 103 for the
Studio 1824c, so that number is PortAudio's own arithmetic and not the
device's. CoreAudio itself (tools/coreaudio_latency.m) puts the Tulip
input at 68 + 68 frames, 3.1 ms, the same as the 1824c; the buffer
this tool asks for is on top of that, and the OUTPUT device's own
latency (the Studio Display speakers are 970 frames, 22 ms) is the
part nothing here can shorten.

Needs sounddevice and numpy: `python3 -m venv .venv-bench &&
.venv-bench/bin/pip install sounddevice numpy` (gitignored). A bench
tool, not a build dependency.
"""
import argparse
import sys
import time

try:
    import numpy as np
    import sounddevice as sd
except ImportError as e:
    sys.exit("%s -- python3 -m venv .venv-bench && "
             ".venv-bench/bin/pip install sounddevice numpy" % e)

RATE = 44100
CHANS = 2


def find(name, kind):
    """The first device whose name contains `name` with 2+ channels
    that way; an index typed as a number is taken as one."""
    devs = sd.query_devices()
    if name.isdigit():
        return int(name)
    for i, d in enumerate(devs):
        if name.lower() in d["name"].lower() and d["max_%s_channels" % kind] >= CHANS:
            return i
    sys.exit("no %s device matching %r -- --list shows them" % (kind, name))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--in", dest="inp", default="Tulip 5 Audio",
                    help="capture device, by name substring or index")
    ap.add_argument("--out", default=None,
                    help="playback device (default: the system output)")
    ap.add_argument("--block", type=int, default=64,
                    help="frames per callback (default 64 = 1.45 ms)")
    ap.add_argument("--latency", default="0.002",
                    help="seconds asked of CoreAudio, or 'low'/'high' (default 0.002; see below)")
    ap.add_argument("--seconds", type=float, default=0,
                    help="run this long (default: until ^C)")
    ap.add_argument("--list", action="store_true", help="list devices and exit")
    a = ap.parse_args()

    if a.list:
        print(sd.query_devices())
        return

    i_in = find(a.inp, "input")
    i_out = find(a.out, "output") if a.out else sd.default.device[1]
    try:
        latency = float(a.latency)
    except ValueError:
        latency = a.latency

    n = {"cb": 0, "late": 0, "peak": 0}

    def cb(indata, outdata, frames, t, status):
        outdata[:] = indata
        n["cb"] += 1
        if status:
            n["late"] += 1
        p = int(np.abs(indata).max())
        if p > n["peak"]:
            n["peak"] = p

    with sd.Stream(samplerate=RATE, blocksize=a.block, dtype="int16",
                   channels=CHANS, device=(i_in, i_out),
                   latency=latency, callback=cb) as s:
        l_in, l_out = s.latency
        print("in : %s" % sd.query_devices(i_in)["name"])
        print("out: %s" % sd.query_devices(i_out)["name"])
        print("block %d frames = %.2f ms; granted latency in %.1f ms + out %.1f ms = %.1f ms"
              % (a.block, 1000.0 * a.block / RATE, 1000 * l_in, 1000 * l_out,
                 1000 * (l_in + l_out)))
        print("^C stops.  Every 2 s: callbacks, late/underrun callbacks, input peak (int16)")
        t0 = time.time()
        try:
            while not a.seconds or time.time() - t0 < a.seconds:
                time.sleep(2)
                print("  %6.0fs  cb %-8d late %-6d peak %d"
                      % (time.time() - t0, n["cb"], n["late"], n["peak"]))
                n["peak"] = 0
        except KeyboardInterrupt:
            pass
    print("done: %d callbacks, %d late" % (n["cb"], n["late"]))


if __name__ == "__main__":
    main()
