"""audiofile.py and drivers/media.c: MP3, WAV and AIFF.

The first half decodes and MEASURES: a file of 440 Hz on the left and
660 on the right in every format, its length to the sample and each tone
fitted for level and for what is left when it is taken away. A wrong byte
order, a swapped channel, a rate conversion that is out or an MP3's padding
left in all sound like "it plays".

The second half plays for real, through AMY. That needs an audio device;
without one (c_amy.blocks() standing still) it says so and skips.
"""
import array
import math
import os
import struct
import sys
import time

import surfer
import ui

surfer.init(ui.W, ui.H)

import audiofile
import c_amy
import c_media
import synth

HERE = os.getenv("TEST_DATA")
RATE = c_media.stats()[5]
bad = [0]


def check(what, ok, why=""):
    print("%s %s%s" % ("ok  " if ok else "FAIL", what,
                       "" if ok else ": %s" % (why,)))
    if not ok:
        bad[0] += 1


# ------------------------------------------------------------ the files
def tone(rate, secs):
    n = int(rate * secs)
    a, b = 2 * math.pi * 440 / rate, 2 * math.pi * 660 / rate
    return [(0.5 * math.sin(a * i), 0.5 * math.sin(b * i)) for i in range(n)]


def pack(frames, code, scale, bias=0):
    out = bytearray()
    for lr in frames:
        for v in lr:
            v = v * scale
            if code[-1] != "f":
                v = int(v + 0.5 if v > 0 else v - 0.5) + bias
            if code == "<3":
                out += struct.pack("<i", v)[:3]
            elif code == ">3":
                out += struct.pack(">i", v)[1:]
            else:
                out += struct.pack(code, v)
    return bytes(out)


def wav(name, rate, frames, code, bits, scale, tag=1, bias=0, ext=False):
    d = pack(frames, code, scale, bias)
    fb = 2 * bits // 8
    fmt = struct.pack("<HHIIHH", 0xFFFE if ext else tag, 2, rate, rate * fb,
                      fb, bits)
    if ext:
        fmt += struct.pack("<HHIH", 22, bits, 3, tag) + b"\0" * 14
    # a chunk nobody asked for in front, and one of an odd size
    body = (b"WAVE" + b"LIST" + struct.pack("<I", 3) + b"abc\0"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"data" + struct.pack("<I", len(d)) + d)
    write(name, b"RIFF" + struct.pack("<I", len(body)) + body)


def aiff(name, rate, frames, code, bits, scale, how=None):
    d = pack(frames, code, scale)
    e = 0
    while rate << e < 0x80000000:
        e += 1
    comm = (struct.pack(">hIh", 2, len(frames), bits)
            + struct.pack(">HII", 16383 + 31 - e, rate << e, 0))
    if how:
        comm += how + b"\0\0"
    body = ((b"AIFC" if how else b"AIFF")
            + b"COMM" + struct.pack(">I", len(comm)) + comm
            + b"SSND" + struct.pack(">I", len(d) + 8) + b"\0" * 8 + d)
    write(name, b"FORM" + struct.pack(">I", len(body)) + body)


def write(name, data):
    with open(name, "wb") as f:
        f.write(data)


# --------------------------------------------------------- the measuring
def decode(name, at=0):
    t = audiofile.Track(name, at=at)
    out = array.array("h")
    b = array.array("h", [0] * 16384)
    while True:
        t._fill(50000)
        n = c_media.take(b)
        if not n:
            break
        out.extend(b[:n * 2])
    t.stop()
    return out, t.duration


def fit(pcm, ch, hz):
    """(level, dB of everything that is not that tone) over 0.2 s of it."""
    n = RATE // 5
    x = [pcm[(RATE // 4 + i) * 2 + ch] for i in range(n)]
    w = 2 * math.pi * hz / RATE
    s = c = 0
    for i, v in enumerate(x):
        s += v * math.sin(w * i)
        c += v * math.cos(w * i)
    s, c = s * 2 / n, c * 2 / n
    p = e = 1e-9
    for i, v in enumerate(x):
        r = v - s * math.sin(w * i) - c * math.cos(w * i)
        e += r * r
        p += v * v
    return math.sqrt(s * s + c * c), 10 * math.log10(p / e)


def measure(name, floor):
    pcm, secs = decode(name)
    n = len(pcm) // 2
    check("%s is a second long" % name,
          abs(n - RATE) <= 2 and abs(secs - 1) < 0.001, (n, secs))
    for ch, hz in ((0, 440), (1, 660)):
        lev, db = fit(pcm, ch, hz)
        check("%s has %d Hz on the %s" % (name, hz, "left" if not ch else "right"),
              15000 < lev < 17000 and db > floor, (lev, db))


a, b = tone(44100, 1), tone(48000, 1)
wav("s16.wav", 44100, a, "<h", 16, 32767)
wav("s16_48.wav", 48000, b, "<h", 16, 32767, ext=True)
wav("s24.wav", 48000, b, "<3", 24, 8388607)
wav("s32.wav", 44100, a, "<i", 32, 2147483000)
wav("f32.wav", 44100, a, "<f", 32, 1.0, tag=3)
wav("u8.wav", 44100, a, "B", 8, 127, bias=128)
aiff("s16.aiff", 44100, a, ">h", 16, 32767)
aiff("s24.aiff", 48000, b, ">3", 24, 8388607)
aiff("s8.aiff", 44100, a, "b", 8, 127)
aiff("sowt.aifc", 44100, a, "<h", 16, 32767, how=b"sowt")
aiff("fl32.aifc", 44100, a, ">f", 32, 1.0, how=b"fl32")
del a, b
for name in ("s16.wav", "s16_48.wav", "s24.wav", "s32.wav", "f32.wav",
             "s16.aiff", "s24.aiff", "sowt.aifc", "fl32.aifc"):
    measure(name, 65)
for name in ("u8.wav", "s8.aiff"):
    measure(name, 30)

with open(HERE + "/tones.mp3", "rb") as f:
    mp3 = f.read()
write("tones.mp3", mp3)
measure("tones.mp3", 40)
# ...and behind a tag with something like a frame header in it, art's shape
write("tagged.mp3", b"ID3\x03\0\0\0\0\x07\x68" + b"\xff\xfb\x90\x64" * 250 + mp3)
measure("tagged.mp3", 40)

n = len(decode("s16.wav", at=0.75)[0]) // 2
check("a seek in a WAV is exact", abs(n - RATE // 4) <= 2, n)
n = len(decode("tones.mp3", at=0.5)[0]) // 2
check("a seek in an MP3 is close", abs(n - RATE // 2) < RATE // 5, n)

# what will not play says so, and does not stop what is playing
write("x.ogg", b"OggS" + b"\0" * 100)
write("x.txt", b"hello " * 500)
write("empty.wav", b"")
write("cut.wav", open("s16.wav", "rb").read()[:40])
for name in ("x.ogg", "x.txt", "empty.wav", "cut.wav"):
    try:
        audiofile.play(name)
        check("%s is refused" % name, False)
    except audiofile.AudioFileError as e:
        check("%s is refused: %s" % (name, e), audiofile.current() is None)
write("half.mp3", mp3[:len(mp3) // 2])
check("half an MP3 plays the half there is",
      0.2 < len(decode("half.mp3")[0]) / 2 / RATE < 0.8)


# --------------------------------------------------------------- playing
def pump(secs):
    peak = 0
    t0 = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), t0) < secs * 1000:
        audiofile.poll()
        peak = max(peak, max(c_amy.levels()))
        time.sleep_ms(5)
    return peak


if not c_amy.blocks():
    c_amy.start()
    time.sleep_ms(300)
k = c_amy.blocks()
time.sleep_ms(300)
if c_amy.blocks() - k < 20:
    print("skip  playing: this machine has no audio device running")
else:
    over = []
    t = audiofile.play("s16.wav", done=lambda: over.append(1))
    peak = pump(0.5)
    check("it is heard", peak > 0.05, peak)
    check("position follows it", 0.3 < t.position < 0.7, t.position)
    t.pause()
    pump(0.3)
    where = t.position
    peak = pump(0.2)
    check("pause is silence, and stays put", peak < 0.002
          and t.position == where, (peak, where, t.position))
    t.resume()
    pump(0.9)
    check("it ends, says so and gives everything back",
          over == [1] and audiofile.current() is None and not t.live
          and not synth.owned("audiofile"), (over, synth.owned("audiofile")))
    check("...with nothing left sounding", pump(0.2) < 0.002)

    t = audiofile.play("tones.mp3", loop=True, volume=0.5)
    pump(2.5)
    check("a loop goes round", t.playing and t.position < 1.0, t.position)
    check("...without a gap", audiofile.stats()["gaps"] == 0, audiofile.stats())
    lo = pump(0.3)
    t.volume(1.5)
    pump(0.2)
    hi = pump(0.3)
    check("volume is volume", 2.4 < hi / lo < 3.6, (lo, hi))
    t2 = audiofile.play("s16.aiff", loop=True)
    check("a second one takes over", not t.live and t2.playing)
    t2.seek(0.5)
    check("seek while playing", 0.45 < t2.position < 0.6 and t2.playing,
          t2.position)
    try:
        audiofile.play("nothere.mp3")
    except OSError:
        pass
    check("a typo leaves the music on", t2.playing and t2.live)
    t2.stop()

    prev = synth.owner("game")
    t = audiofile.play("s16.wav", loop=True)
    synth._owner[0] = None
    pump(0.1)
    synth.release_app("game")
    pump(0.1)
    check("an app's file stops when the app quits",
          not t.live and audiofile.current() is None)

for name in os.listdir("."):
    if name.split(".")[-1] in ("wav", "aiff", "aifc", "mp3", "ogg", "txt"):
        os.remove(name)
print("audiofile: %s" % ("PASS" if not bad[0] else "%d FAILED" % bad[0]))
sys.exit(1 if bad[0] else 0)
