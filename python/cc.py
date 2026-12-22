"""cc -- C you edit and compile ON THE MACHINE, for the loops Python cannot run.

    import cc
    p = cc.load("shader.c")            # ValueError: shader.c: line 12: ...
    p.call("shade", img, w, h, img.stride, t, params)

    cc.effect("effect.c")              # onto AMY bus 0, on the audio thread
    cc.effect_off()

    cc.osc("osc.c")                    # an AMY oscillator written in C...
    v = cc.voice()                     # ...and a Synth that plays it
    v.send(note=60, vel=1)

`c_cc` (drivers/cc.c) is the compiler and this is the part that knows about
FILES: where a program's source lives, the starter programs, the examples/
folder it leaves in the drawer, and the one
audio effect the machine holds. docs/c_cc.md is the language.

**The compiled code is RV32 everywhere.** On the P4 it runs as machine code;
on a laptop and in a browser c_cc interprets the same instructions, bounds
checked. `cc.native()` says which.

**An effect's program has to stay REFERENCED.** A Program frees its code
when it is collected, and takes its effect off first so the audio thread
never runs freed memory -- which means `cc.effect()` must hold the object
for as long as it should sound. It does, here; a caller of `c_cc.effect`
directly owes the same.
"""

import os

import c_cc

native = c_cc.native
helpers = c_cc.helpers
params = c_cc.params
compile = c_cc.compile

_fx = None      # the Program behind the running effect, held so it lives
_oscs = {}      # slot -> the Program behind that oscillator, likewise


SHADER = """\
// shader.c -- a picture, one pixel at a time. Edit it, save it, and the
// shaders app ("your C", at the foot of its list) compiles it again.
//
//   px      the image: RGB565 pixels, `stride` BYTES to a row
//   t       milliseconds since the app started
//   p[0..3] the four knobs, 0..1000      p[4] the tint, RGB565
//
// Integers only. isin(phase) is a sine: 65536 is one cycle, the answer is
// -32767..32767. fxmul(a, b, shift) is (a * b) >> shift without overflow.
int shade(short *px, int w, int h, int stride, int t, int *p) {
    int zoom = 150 + p[0] * 2;
    int warp = p[1] * 40;
    int tr = (p[4] >> 11) & 31;
    int tg = (p[4] >> 5) & 63;
    int tb = p[4] & 31;
    for (int y = 0; y < h; y++) {
        short *row = (short *)((char *)px + y * stride);
        int wy = isin(y * zoom + t * 9);
        for (int x = 0; x < w; x++) {
            int v = isin(x * zoom + t * 13 + fxmul(wy, warp, 15))
                  + isin((x + y) * zoom / 2 - t * 7) + wy;
            int k = (isin(v / 3 + t * 5) + 32768) >> 8;      // 0..255
            row[x] = (((tr * k) >> 8) << 11) | (((tg * k) >> 8) << 5)
                   | ((tb * k) >> 8);
        }
    }
    return 0;
}
"""

EFFECT = """\
// effect.c -- an audio effect: cc.effect("effect.c") puts it on AMY bus 0
// and it runs on every block; cc.effect_off() takes it away.
//
//   buf     `chans` blocks of `frames` samples, one block after the other
//   a sample is S8.23 fixed point: 1.0 is 1 << 23
//
// A `static` keeps its value between calls -- that is where an effect's
// state lives (a phase, a delay line: static int line[4096];).
int process(int *buf, int frames, int chans) {
    static int phase;
    for (int c = 0; c < chans; c++) {
        int ph = phase;
        for (int i = 0; i < frames; i++) {
            int s = buf[c * frames + i];
            s = (s >> 17) << 17;                      // crush to 7 bits
            s = fxmul(s, 20000 + isin(ph) / 3, 15);   // and wobble
            buf[c * frames + i] = s;
            ph += 40;                                 // ~27 Hz at 44.1k
        }
    }
    phase += frames * 40;
    return 0;
}
"""

OSC = """\
// osc.c -- an oscillator. cc.osc("osc.c") makes this the sound of every
// AMY oscillator whose wave is CUSTOM; cc.voice() is a Synth of them.
// AMY calls render() once a block for each note that is sounding.
//
//   buf    one block of mono samples to FILL. 1.0 is 1 << 23
//   p      what AMY knows about this note. The names are built in:
//     P_STEP     phase to add per sample. A cycle is 2^32, so an int
//                wraps for free; isin(phase >> 16) is its sine
//     P_PHASE    the phase this block starts at (AMY keeps it for you)
//     P_AMP0     the envelope level as the block starts, P_AMP as it
//                ends, P_AMP_INC the step per sample between them
//     P_NOTE_ON  1 on a note's first block     P_RELEASED  1 after note-off
//     P_T        samples since the note began  P_FREQ      Hz << 16
//     P_NOTE     MIDI note << 8                P_VEL       1.0 is 32768
//     P_DUTY P_FEEDBACK (1.0 is 32768), P_FILTER_FREQ (Hz), P_RESONANCE
//     p[P_STATE] .. p[P_STATE + 7]   yours: kept for this note between
//                blocks, zero when it starts
//
// MULTIPLY BY THE AMP. It is the envelope, and AMY ends a note when its
// block goes quiet -- a program that ignores it never lets a voice go.
int render(int *buf, int frames, int *p) {
    int ph = p[P_PHASE];
    int step = p[P_STEP];
    int amp = p[P_AMP0];
    int ph2 = p[P_STATE];                  // a second, detuned phase
    int lfo = p[P_STATE + 1];
    for (int i = 0; i < frames; i++) {
        // phase distortion: bend the phase by a sine of itself, by more
        // while the note is loud -- a bright attack and a mellow tail
        int depth = (amp >> 9) + 3000 + (isin(lfo >> 16) >> 4);
        int a = (ph >> 16) + fxmul(isin(ph >> 16), depth, 15);
        int b = (ph2 >> 16) + fxmul(isin(ph2 >> 16), depth, 15);
        buf[i] = fxmul(isin(a) + isin(b), amp, 16);
        ph += step;
        ph2 += step + (step >> 7);         // about 13 cents sharp
        lfo += 500000;                     // ~5 Hz
        amp += p[P_AMP_INC];
    }
    p[P_STATE] = ph2;
    p[P_STATE + 1] = lfo;
    return 0;
}
"""


# examples/osc.c: the oscillator the oscdemo app plays. Unlike OSC above
# (the starter cc.osc() writes for you to change) this one is a finished
# piece, kept whole as something to read.
VOWELS = """\
// osc.c -- a voice that sings vowels.
//
// AMY has no formant oscillator: its waves keep one shape at every pitch,
// so a filter is the only way to a vowel. This makes the vowel in the
// oscillator, the way a throat does it. Each cycle of the note fires two
// short sine bursts, one at each of the vowel's two formant frequencies,
// and lets them die away before the next cycle (VOSIM, or a Casio CZ's
// "resonance" wave). The pitch is how often the bursts come; the vowel is
// what frequency they ring at, and that stays put while the pitch moves,
// which is why it reads as a voice and not as a filter sweep.
//
// It drifts a -> e -> i -> o -> u and round again, each note starting on
// a vowel picked by its pitch, with a vibrato that comes in after the
// attack.
//
//   run("oscdemo") plays it. Or at the prompt:
//   cc.osc("examples/osc.c"); v = cc.voice(); v.send(note=48, vel=1)

enum { VOWELS = 5 };

// first and second formant of vowel k, in Hz (a bass singing)
int f1(int k) {
    if (k == 0) return 730;       // a  "father"
    if (k == 1) return 530;       // e  "bed"
    if (k == 2) return 270;       // i  "see"
    if (k == 3) return 570;       // o  "saw"
    return 300;                   // u  "too"
}

int f2(int k) {
    if (k == 0) return 1090;
    if (k == 1) return 1840;
    if (k == 2) return 2290;
    if (k == 3) return 840;
    return 870;
}

// a formant in Hz as a ratio to the note, 8.8 fixed point, never under 1
int ratio(int hz, int note_hz4) {
    int r = (hz << 12) / note_hz4;
    if (r < 256) r = 256;
    return r;
}

int render(int *buf, int frames, int *p) {
    int ph = p[P_STATE];              // our own phase: the vibrato bends it
    int vib = p[P_STATE + 1];         // vibrato phase
    int pos = p[P_STATE + 2];         // where we are in a-e-i-o-u, 16.16
    int amp = p[P_AMP0];
    int step = p[P_STEP];

    if (p[P_NOTE_ON]) {
        ph = 0;
        vib = 0;
        // a different starting vowel for each note of a chord
        pos = ((((p[P_NOTE] >> 8) & 127) * 3) % VOWELS) << 16;
    }

    // the vowel we are between, and how far across
    int k = pos >> 16;
    int k2 = k + 1;
    if (k2 >= VOWELS) k2 = 0;
    int mix = (pos >> 8) & 255;
    int hz1 = f1(k) + (((f1(k2) - f1(k)) * mix) >> 8);
    int hz2 = f2(k) + (((f2(k2) - f2(k)) * mix) >> 8);

    int note_hz4 = p[P_FREQ] >> 12;   // Hz << 4
    if (note_hz4 < 1) note_hz4 = 1;
    int r1 = ratio(hz1, note_hz4);
    int r2 = ratio(hz2, note_hz4);

    // vibrato depth grows over the first half second, to about 0.6%
    int depth = p[P_T] >> 7;
    if (depth > 180) depth = 180;

    for (int i = 0; i < frames; i++) {
        int m = (ph >> 12) & 0xfffff;         // how far through this cycle, 20 bits
        int w = 65535 - (m >> 4);             // the burst dies away across it
        w = (w * (w >> 1)) >> 15;             // ...squared, so it dies sooner
        int a = isin(fxmul(m, r1, 12));       // the formant restarts each cycle
        int b = isin(fxmul(m, r2, 12));
        int s = fxmul(a + (b >> 1), w, 16);
        buf[i] = fxmul(s, amp, 16);             // a + b/2 peaks at 1.5
        ph += step + fxmul(step >> 8, isin(vib >> 16) * depth, 22);
        vib += 535000;                        // 5.5 Hz
        amp += p[P_AMP_INC];
    }

    pos += (frames * 5) >> 1;                 // a vowel every 0.6 s or so
    if (pos >= (VOWELS << 16)) pos -= (VOWELS << 16);

    p[P_STATE] = ph;
    p[P_STATE + 1] = vib;
    p[P_STATE + 2] = pos;
    return 0;
}
"""

# What the machine leaves in the drawer for people to read and change:
# examples/<name>. effect.c and shader.c are the starters under names
# of their own, so an edit to an example never changes what "your C" or
# cc.effect() is running.
EXAMPLES = (("osc.c", VOWELS), ("shader.c", SHADER), ("effect.c", EFFECT))
EXAMPLES_DIR = "examples"


def ensure(path, text):
    """Write a starter program there unless something already is."""
    try:
        os.stat(path)
        return False
    except OSError:
        pass
    with open(path, "w") as f:
        f.write(text)
    try:
        import fs
        fs.sync()
    except Exception:
        pass
    return True


def _examples_path():
    import fs
    return fs.root() + EXAMPLES_DIR


def examples():
    """Write the example programs into examples/ in the user's drawer,
    ONCE: only when the folder is not there. So somebody who deletes one
    file, or changes it, is left alone, and deleting the folder brings
    the set back at the next boot. Called from boot; returns the folder,
    or None where the drawer could not be written."""
    d = _examples_path()
    try:
        os.stat(d)
        return d
    except OSError:
        pass
    try:
        os.mkdir(d)
        for name, text in EXAMPLES:
            with open(d + "/" + name, "w") as f:
                f.write(text)
        import fs
        fs.sync()
    except Exception:           # a read-only drawer costs the examples
        return None
    return d


def example(name):
    """The path of one example, written back first if it has gone: an
    app that plays an example must find it whatever was deleted."""
    d = _examples_path()
    try:
        os.stat(d)
    except OSError:
        os.mkdir(d)
    path = d + "/" + name
    ensure(path, dict(EXAMPLES)[name])
    return path


def stamp(path):
    """What changes when the file does: (size, mtime), or None if it is
    gone. The shaders app compares this to know when to compile again."""
    try:
        st = os.stat(path)
        return (st[6], st[8])
    except OSError:
        return None


def load(path):
    """Compile a file. The error names the file as well as the line."""
    with open(path) as f:
        src = f.read()
    try:
        return c_cc.compile(src)
    except ValueError as e:
        raise ValueError("%s: %s" % (path, e))


def effect(path="effect.c", bus=0, name="process"):
    """Compile `path` and run its `name` on an AMY bus. Writes the starter
    effect there first if the file does not exist. Replaces the effect
    that was running; returns the Program."""
    global _fx
    ensure(path, EFFECT)
    p = load(path)
    c_cc.effect(p, name, bus)
    old, _fx = _fx, p
    if old is not None:
        old.close()
    return p


def effect_off():
    global _fx
    c_cc.effect(None)
    if _fx is not None:
        _fx.close()
        _fx = None


def effect_stats():
    """(running, blocks processed, fault or None)"""
    return c_cc.effect_stats()


def osc(path="osc.c", slot=0, name="render"):
    """Compile `path` and make its `name` the sound of every AMY oscillator
    with wave=CUSTOM and preset=`slot`. Writes the starter oscillator there
    first if there is no file. Returns the Program.

    Notes already sounding carry on with the new code on their next block,
    so this is also the edit loop: change osc.c, call cc.osc() again."""
    ensure(path, OSC)
    p = load(path)
    c_cc.osc(p, name, slot)
    old = _oscs.get(slot)
    _oscs[slot] = p
    if old is not None:
        old.close()
    return p


def osc_off(slot=0):
    c_cc.osc(None, None, slot)
    old = _oscs.pop(slot, None)
    if old is not None:
        old.close()


def osc_stats(slot=0):
    """(running, blocks rendered, fault or None)"""
    return c_cc.osc_stats(slot)


def patch(slot=0, **kw):
    """The AMY patch string for one oscillator playing slot `slot`. Extra
    keywords are AMY's own for that osc -- bp0, filter_freq, filter_type,
    resonance, pan -- so the C gets AMY's envelope and filter around it."""
    import amy
    import synth
    msg = dict(osc=0, wave=amy.CUSTOM, preset=slot, bp0="5,1,300,0.7,400,0")
    msg.update(kw)
    return synth.patch(msg)


def voice(polyphony=4, slot=0, tag=None, **kw):
    """A synth.Synth whose notes are the C oscillator in `slot`:
    `v = cc.voice(); v.send(note=60, vel=1)`. Allocated through synth.py
    like any other instrument, so release it the same way."""
    import synth
    return synth.Synth(polyphony=polyphony, tag=tag,
                       patch_string=patch(slot, **kw))
