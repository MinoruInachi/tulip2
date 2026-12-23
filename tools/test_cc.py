"""make test-cc -- the on-machine C compiler, c_cc.

Runs under the real MicroPython. On the desktop the compiled RV32 code is
executed by c_cc's interpreter, so this checks the CODE THE DEVICE WILL RUN,
instruction for instruction -- the compiler has one backend. What it cannot
check is the device's own half: executable memory and the jump into it.
"""

import sys
import struct

import c_cc

fails = []


def check(what, got, want):
    if got != want:
        fails.append(what)
        print("FAIL %s: got %r, want %r" % (what, got, want))


def run(src, name, *args):
    p = c_cc.compile(src)
    try:
        return p.call(name, *args)
    finally:
        p.close()


def bad(what, src, needle):
    try:
        c_cc.compile(src).close()
    except ValueError as e:
        if needle not in str(e):
            fails.append(what)
            print("FAIL %s: message %r lacks %r" % (what, str(e), needle))
        return
    fails.append(what)
    print("FAIL %s: compiled, should not have" % what)


# ---- expressions -----------------------------------------------------------

OPS = """
int ops(int a, int b, int which) {
    if (which == 0) return a + b;
    if (which == 1) return a - b;
    if (which == 2) return a * b;
    if (which == 3) return a / b;
    if (which == 4) return a % b;
    if (which == 5) return a & b;
    if (which == 6) return a | b;
    if (which == 7) return a ^ b;
    if (which == 8) return a << b;
    if (which == 9) return a >> b;
    if (which == 10) return a < b;
    if (which == 11) return a >= b;
    if (which == 12) return a == b;
    if (which == 13) return a != b;
    if (which == 14) return a && b;
    if (which == 15) return a || b;
    if (which == 16) return -a + ~b + !a;
    if (which == 17) return a > b ? a : b;
    return 0x7fffffff;
}
"""
p = c_cc.compile(OPS)
check("symbols", p.symbols(), ("ops",))
want = [100 + 7, 100 - 7, 700, 14, 2, 100 & 7, 100 | 7, 100 ^ 7, 100 << 7,
        100 >> 7, 0, 1, 0, 1, 1, 1, -100 + ~7 + 0, 100, 0x7fffffff]
for i, w in enumerate(want):
    check("op %d" % i, p.call("ops", 100, 7, i), w)
check("negative shift is arithmetic", p.call("ops", -64, 2, 9), -16)
check("negative divide", p.call("ops", -7, 2, 3), -3)
check("big constant", p.call("ops", 0x12345678, 0, 0), 0x12345678)
code, bss, size = p.size()
check("code is there", code > 100 and size >= code, True)
p.close()
try:
    p.call("ops", 1, 2, 0)
    fails.append("closed program still ran")
except ValueError:
    pass

# ---- the additions: for, op=, ++, static, short, casts, comments ------------

check("for + +=", run("""
int sum(int n) {
    int s = 0;
    for (int i = 1; i <= n; i++) s += i;   /* a comment */
    return s;
}""", "sum", 100), 5050)

check("nested for, no init/step", run("""
int f(int n) {
    int c = 0; int i = 0;
    for (; i < n;) {
        for (int j = 0; j < n; ++j) { c++; }
        i += 1;
    }
    return c;
}""", "f", 12), 144)

check("compound ops", run("""
int f(int x) {
    x *= 3; x -= 1; x <<= 2; x >>= 1; x |= 1; x ^= 4; x &= 0xff; x %= 50; x /= 2;
    return x;
}""", "f", 7), ((((((7 * 3 - 1) << 2) >> 1) | 1) ^ 4) & 0xff) % 50 // 2)

STATE = """
int counter(int step) {
    static int n;
    static int hist[4];
    n += step;
    hist[n & 3]++;
    return n * 10 + hist[n & 3];
}
"""
p = c_cc.compile(STATE)
check("static 1", p.call("counter", 1), 11)
check("static 2", p.call("counter", 4), 52)      # n=5, hist[1] is now 2
check("static 3", p.call("counter", 0), 53)
check("bss counted", p.size()[1], 20)
p.close()

check("recursion", run("""
int fib(int n) { if (n < 2) return n; return fib(n - 1) + fib(n - 2); }
""", "fib", 20), 6765)

check("globals and enum", run("""
enum { N = 8, NEG = -3 };
int table[N];
int total;
int fill() { for (int i = 0; i < N; i++) table[i] = i * i; return 0; }
int f() {
    fill();
    for (int i = 0; i < N; i++) total += table[i];
    return total + NEG;
}""", "f"), sum(i * i for i in range(8)) - 3)

# ---- buffers: bytes, shorts, ints ------------------------------------------

buf = bytearray(16)
check("char pointer", run("""
int f(char *b, int n) {
    for (int i = 0; i < n; i++) b[i] = i * 17;
    return b[3] + b[15];
}""", "f", buf, 16), 51 + 255)
check("bytes landed", bytes(buf), bytes((i * 17) & 255 for i in range(16)))

sbuf = bytearray(16)
r = run("""
int f(short *s, int n) {
    for (int i = 0; i < n; i++) s[i] = i * 1000 - 3000;
    s[1] += 5;
    return s[0];
}""", "f", sbuf, 8)
check("short reads back signed", r, -3000)
check("shorts landed", struct.unpack("<8h", sbuf),
      (-3000, -1995, -1000, 0, 1000, 2000, 3000, 4000))

ibuf = bytearray(struct.pack("<4i", 10, -20, 30, 1 << 30))
r = run("""
int f(int *v, int n) {
    int s = 0;
    for (int i = 0; i < n; i++) { v[i] >>= 1; s += v[i]; }
    short *h = (short *)v;      /* a cast changes the element size */
    return s + h[0];
}""", "f", ibuf, 4)
check("int buffer", struct.unpack("<4i", ibuf), (5, -10, 15, 1 << 29))
check("cast to short*", r, 5 - 10 + 15 + (1 << 29) + 5)

check("deref and address", run("""
int set(int *p, int v) { *p = v; *p += 1; return 0; }
int f() { int x = 0; set(&x, 41); return x; }
""", "f"), 42)

# ---- helpers ---------------------------------------------------------------

check("helpers listed", "isin" in c_cc.helpers() and "fxmul" in c_cc.helpers(), True)
check("isin quarter", run("int f() { return isin(16384); }", "f"), 32767)
check("icos zero", run("int f() { return icos(0); }", "f"), 32767)
check("isin half", abs(run("int f() { return isin(32768); }", "f")) < 2, True)
check("fxmul", run("int f() { return fxmul(1 << 23, 3 << 22, 23); }", "f"), 3 << 22)
check("isqrt", run("int f() { return isqrt(1000000); }", "f"), 1000)
check("irand positive", run("int f() { return irand() >= 0; }", "f"), 1)

# ---- errors a person will actually hit --------------------------------------

bad("syntax", "int f() { return 1 }", "line 1")
bad("line number", "int f() {\n  int x = 1;\n  y = 2;\n  return x;\n}", "line 3")
bad("undefined var", "int f() { return nope; }", "nope")
bad("undefined function", "int f() { return printf(1); }", "undefined function: printf")
bad("float", "int f() { float x = 1; return 0; }", "integer only")
bad("preprocessor", "#define N 4\nint f() { return N; }", "enum")
bad("break", "int f() { while (1) { break; } return 0; }", "break")
try:
    run("int f() { return 1; }", "g")
    fails.append("missing function")
except KeyError:
    pass

# ---- a shader and an effect, the two things this is for ---------------------

W, H = 64, 40
img = bytearray(W * H * 2)
SHADER = """
int shade(short *px, int w, int h, int stride, int t) {
    for (int y = 0; y < h; y++) {
        short *row = (short *)((char *)px + y * stride);
        for (int x = 0; x < w; x++) {
            int v = isin(x * 700 + t) + isin(y * 900 - t);
            int r = (v + 65534) >> 12;
            row[x] = (r << 11) | ((x & 63) << 5) | (y & 31);
        }
    }
    return w * h;
}
"""
p = c_cc.compile(SHADER)
check("shader returns", p.call("shade", img, W, H, W * 2, 1234), W * H)
px = struct.unpack("<%dH" % (W * H), img)
check("blue is y", px[5 * W + 9] & 31, 5)
check("green is x", (px[5 * W + 9] >> 5) & 63, 9)
check("red varies", len(set(v >> 11 for v in px)) > 8, True)
p.close()

blk = bytearray(struct.pack("<8i", *(i * 1000003 for i in range(-4, 4))))
EFFECT = """
int process(int *buf, int frames, int chans) {
    for (int i = 0; i < frames * chans; i++) buf[i] = (buf[i] >> 16) << 16;
    return 0;
}
"""
p = c_cc.compile(EFFECT)
p.call("process", blk, 4, 2)
check("crusher", struct.unpack("<8i", blk),
      tuple(((i * 1000003) >> 16) << 16 for i in range(-4, 4)))
# the slot itself: installing and removing must be safe with no audio running
c_cc.effect(p, "process", 0)
check("effect on", c_cc.effect_stats()[0], True)
p.close()                       # closing the program takes its effect off
check("effect off with its program", c_cc.effect_stats()[0], False)
c_cc.effect(None)

# ---- what only the interpreter can promise ---------------------------------

if not c_cc.native():
    small = bytearray(8)
    try:
        run("int f(char *b) { b[8] = 1; return 0; }", "f", small)
        fails.append("out-of-bounds write was allowed")
    except RuntimeError as e:
        check("fault names the fault", "bad memory write" in str(e), True)
    try:
        run("int f(char *b) { return b[0]; }", "f", 0)
        fails.append("null read was allowed")
    except RuntimeError:
        pass
    try:
        run("int f(char *b) { b[0] = 1; return 0; }", "f", b"readonly")
        fails.append("write to a read-only buffer was allowed")
    except RuntimeError:
        pass
    try:
        run("int f() { while (1) { } return 0; }", "f")
        fails.append("endless loop returned")
    except RuntimeError as e:
        check("runaway is named", "too long" in str(e), True)

# ---- the files half: cc.py, and the shaders app's "your C" row -------------
#
# In a scratch drawer (TULIP_HOME): the app WRITES shader.c into the user's
# directory, and a test may not do that to a real one.

import os
import time

import surfer
import ui
import fs
import cc

fs.setup()                      # what boot does: make the drawer, cd into it
check("scratch drawer", "cc_home" in fs.root(), True)
path = fs.root() + "shader.c"
check("starter written", cc.ensure(path, cc.SHADER), True)
check("starter not rewritten", cc.ensure(path, "junk"), False)
p = cc.load(path)
check("starter shader compiles", "shade" in p.symbols(), True)
p.close()
epath = fs.root() + "effect.c"
p = cc.effect(epath)
check("starter effect compiles and installs", cc.effect_stats()[0], True)
cc.effect_off()
check("effect_off", cc.effect_stats()[0], False)
try:
    with open(fs.root() + "broken.c", "w") as f:
        f.write("int f() {\n  return 1 +;\n}\n")
    cc.load(fs.root() + "broken.c")
    fails.append("broken file compiled")
except ValueError as e:
    check("error names file and line", "broken.c: line 2" in str(e), True)

surfer.init(ui.W, ui.H)
made = []
_init = ui.App.__init__


def _spy(self, *a, **k):
    made.append(self)
    _init(self, *a, **k)


ui.App.__init__ = _spy
import shaders
app = made[0]
user = [i for i, d in enumerate(shaders.DEMOS) if d[1] == "user"][0]


def spin(n=4):
    for _ in range(n):
        ui.tick()
        surfer.tick()


def shot():
    return bytes(memoryview(app.img))


def reload_now():
    # the app looks at the file on its half-second status cadence; a test
    # asks directly rather than sleeping
    app._user_load()
    app._draw()
    spin(2)


spin()
app._select(user)
spin()
check("your C compiled", app.user_prog is not None and app.user_err == "", True)
first = shot()
check("your C drew a picture", len(set(first)) > 16, True)
# ...and it reached the SCREEN, not just the image
fb = surfer.fb_read(shaders.VIEW_X + 8, shaders.VIEW_Y + 8, 200, 4)
check("picture reached the framebuffer", len(set(fb)) > 4, True)

with open(path, "w") as f:
    f.write("""
int shade(short *px, int w, int h, int stride, int t, int *p) {
    for (int y = 0; y < h; y++) {
        short *row = (short *)((char *)px + y * stride);
        for (int x = 0; x < w; x++) row[x] = 0x07e0;
    }
    return 0;
}
""")
reload_now()
check("an edit is picked up", set(struct.unpack("<4H", shot()[:8])), {0x07e0})

good = app.user_prog
with open(path, "w") as f:
    f.write("int shade(short *px, int w) {\n  oops;\n}\n")
reload_now()
check("a broken edit says where", "line 2" in app.user_err, True)
check("...and keeps the last good program", app.user_prog is good, True)
check("...which still draws", set(struct.unpack("<4H", shot()[:8])), {0x07e0})

if not c_cc.native():
    with open(path, "w") as f:
        f.write("int shade(short *px, int w, int h) { px[w * h * 9] = 1; return 0; }\n")
    reload_now()
    check("a wild write stops the program", app.user_prog is None
          and "stopped" in app.user_err, True)

app._select(0)
spin()
ui.current().quit()
spin(2)

# ---- an oscillator: C as the sound of an AMY osc ----------------------------
#
# Needs AMY actually rendering, which needs an audio device; a box without
# one is a fact about the box (test-nes's rule), so this part skips itself.

import c_amy
import synth

check("param names", c_cc.params()[:6],
      ("P_OSC", "P_NOTE_ON", "P_RELEASED", "P_T", "P_SR", "P_STEP"))
check("names are built in", run("int f() { return P_STATE - P_STEP; }", "f"), 24 - 5)

try:
    c_amy.start()
except Exception:
    pass
b0 = c_amy.blocks()
time.sleep(0.3)
if c_amy.blocks() == b0:
    print("SKIP oscillator: AMY is not rendering (no audio device?)")
else:
    def wait(sec):
        time.sleep(sec)

    # a spy oscillator: plays a quiet sine and writes down what it was told
    SPY = """
    int seen[32];
    int blocks; int first_blocks; int last_phase; int phase_ok;
    int render(int *buf, int frames, int *p) {
        if (p[P_NOTE_ON]) { first_blocks++; phase_ok = 1; }
        else if (p[P_PHASE] != last_phase) phase_ok = 0;
        last_phase = p[P_PHASE] + p[P_STEP] * frames;
        for (int i = 0; i < 24; i++) seen[i] = p[i];
        seen[24] = p[P_STATE];
        p[P_STATE] += 1;
        int ph = p[P_PHASE]; int amp = p[P_AMP0];
        for (int i = 0; i < frames; i++) {
            buf[i] = fxmul(isin(ph >> 16), amp, 17);
            ph += p[P_STEP]; amp += p[P_AMP_INC];
        }
        blocks++;
        return frames;
    }
    int get(int i) { return seen[i]; }
    int nblocks() { return blocks; }
    int nfirst() { return first_blocks; }
    int steady() { return phase_ok; }
    """
    spy = c_cc.compile(SPY)
    c_cc.osc(spy, "render", 1)
    names = c_cc.params()

    def P(name):
        return spy.call("get", names.index(name))

    v = cc.voice(polyphony=2, slot=1, tag="cctest")
    v.send(note=69, vel=0.5)
    wait(0.35)
    check("C oscillator is being rendered", spy.call("nblocks") > 20, True)
    check("stats count it", c_cc.osc_stats(1)[1] > 20 and c_cc.osc_stats(1)[2] is None, True)
    check("one note-on block", spy.call("nfirst"), 1)
    sr = P("P_SR")
    check("sample rate", sr in (44100, 48000), True)
    want = int(440.0 / sr * 4294967296.0)
    check("P_STEP is A440", abs(P("P_STEP") - want) < want // 500, True)
    check("P_FREQ is A440", abs(P("P_FREQ") - (440 << 16)) < (2 << 16), True)
    check("P_NOTE", P("P_NOTE"), 69 << 8)
    check("P_VEL", P("P_VEL"), 16384)
    check("P_AMP follows the envelope", 0 < P("P_AMP") <= (1 << 23), True)
    check("P_PRESET is the slot", P("P_PRESET"), 1)
    check("P_RELEASED is clear while held", P("P_RELEASED"), 0)
    check("P_T counts samples", P("P_T") > sr // 5, True)
    check("the phase is kept between blocks", spy.call("steady"), 1)
    check("state is kept between blocks", spy.call("get", 24) > 20, True)
    c_amy.levels()
    wait(0.15)
    check("...and it makes a sound", max(c_amy.levels()) > 0.001, True)

    v.send(note=69, vel=0)
    wait(0.1)
    check("P_RELEASED after note-off", P("P_RELEASED"), 1)
    wait(0.8)                   # the release is 400 ms: the voice must END
    n = spy.call("nblocks")
    wait(0.2)
    check("a released note stops being rendered", spy.call("nblocks"), n)

    v.send(note=57, vel=1)
    wait(0.15)
    check("a second note starts fresh", spy.call("nfirst"), 2)
    check("...with its state zeroed", spy.call("get", 24) < 200, True)
    check("...an octave down", abs(P("P_STEP") - want // 2) < want // 500, True)
    v.send(note=57, vel=0)

    # the file half, and swapping the code under a sounding note
    opath = fs.root() + "osc.c"
    op = cc.osc(opath)
    check("starter osc.c compiles", cc.osc_stats(0)[0], True)
    v0 = cc.voice(polyphony=2, tag="cctest")
    v0.send(note=60, vel=1)
    wait(0.3)
    c_amy.levels()
    wait(0.15)
    check("starter oscillator sounds", max(c_amy.levels()) > 0.001, True)
    cc.osc(opath)               # again: the edit loop, mid-note
    wait(0.15)
    check("recompiled under a held note", cc.osc_stats(0)[1] > 5
          and cc.osc_stats(0)[2] is None, True)
    cc.osc_off()
    wait(0.25)                  # the level tap trails the change by a read
    c_amy.levels()
    wait(0.2)
    check("osc_off: the held note is silent, AMY is fine",
          max(c_amy.levels()) < 0.0005 and not cc.osc_stats(0)[0], True)
    v0.send(note=60, vel=0)
    spy.close()                 # closing takes slot 1 off too
    check("closing the program frees its slot", c_cc.osc_stats(1)[0], False)
    synth.release_tag("cctest")

# what the register allocator could get wrong
check("&& stops at a zero", run("int f(int *p) { if (p && p[0]) return 1; return 0; }", "f", 0), 0)
check("x + ++x goes left to right",
      run("int f(int a) { int b = 0; while (++a < 10) b += --a + ++a; return b * 100 + a; }", "f", 0), 8110)
check("& keeps a variable in memory",
      run("void set(int *p, int v) { *p = v; } int f(int a) { int x = 1; int y = a;"
          " set(&x, y + 4); set(&y, x * 2); return x * 100 + y; }", "f", 3), 714)
check("values waiting over calls",
      run("int h(int a, int b, int c, int d, int e, int g) { return a + b * 2 + c * 3 + d * 4 + e * 5 + g * 6; }"
          " int f(int n) { return h(n, h(n, 1, 1, 1, 1, 1), n + 1, isqrt(n * n), -n, h(1, 2, 3, 4, 5, 6))"
          " * (n + isqrt(81)); }", "f", 5), 8596)
check("a loop too long for a branch",
      run("int g[9]; int f(int n) { int c = 0; for (int k = 0; k < n; k++) { if (k & 1) { "
          + "g[k & 7] = g[k & 7] * 3001 + 5000; " * 300 + "} else c++; } return c * 10 + (g[3] != 0); }", "f", 7), 41)

# the C in what Tulip Friend is taught (server/c_guidance.md)
with open(__file__.rsplit("/", 2)[0] + "/server/c_guidance.md") as f:
    doc = f.read().split('"""')
progs = [d for d in doc if d.startswith("\nint ")]
check("friend's guidance has its three programs", len(progs), 3)
for src in progs:
    c_cc.compile(src).close()

print("native" if c_cc.native() else "interpreted")
if fails:
    print("test_cc: %d FAILED" % len(fails))
    sys.exit(1)
print("test_cc: ok")
