# C on the machine

Python runs the app; it cannot run a loop over every pixel or every audio
sample. For that there is a small C compiler on the Tulip itself: write a
`.c` file in the editor, and the machine compiles it in milliseconds and
runs it.

(For a new sound, check [what AMY already
makes](tulip2_api.md#making-a-sound-of-your-own) before writing an
oscillator.)

```python
import cc

p = cc.load("shader.c")                 # ValueError: shader.c: line 12: ...
p.call("shade", img, w, h, img.stride, t, params)

cc.effect("effect.c")                   # an effect on AMY bus 0
cc.effect_off()

cc.osc("osc.c")                         # an AMY oscillator written in C
v = cc.voice()                          # a polyphonic Synth that plays it
v.send(note=60, vel=1)
```

Three places already use it:

- **The shaders app's last row, "your C".** It compiles `shader.c` from
  your drawer (and writes a starter there the first time) and calls its
  `shade()` every frame. `edit("shader.c")`, save, switch back: it compiles
  again on its own. A file that will not compile leaves the last good
  program drawing and shows the line and the reason under the picture.
- **`cc.effect("effect.c")` at the prompt.** It compiles `effect.c` (again
  writing a starter if there is none) and runs its `process()` on every
  audio block of AMY bus 0, on the audio thread. Play something and you
  hear it; `cc.effect_off()` removes it.
- **`cc.osc("osc.c")` at the prompt.** It compiles `osc.c` (starter
  written if missing) and makes its `render()` the sound of every AMY
  oscillator whose wave is `CUSTOM`. `cc.voice()` hands back a four-voice
  `synth.Synth` of them. Change `osc.c` and call `cc.osc()` again: notes
  already sounding carry on with the new code.

## Examples in your drawer

The machine writes an `examples/` folder into your drawer the first time
it boots without one:

| | |
|---|---|
| `examples/osc.c` | a voice that sings vowels, a formant oscillator. The **oscdemo** app (Demos) plays it as a choir; edit the file, switch back and press `r` |
| `examples/shader.c` | the shader the shaders app starts you with |
| `examples/effect.c` | the effect `cc.effect()` starts you with |

They are yours to change. A file you delete stays deleted; delete the
whole folder and the set comes back at the next boot.

## The API

| | |
|---|---|
| `cc.load(path)` | compile a file, return a Program. `ValueError` names the file, the line and the reason |
| `cc.compile(source)` | the same from a string |
| `p.call(name, *args)` | call a function. Each argument is an int or a buffer (`bytearray`, `array`, `memoryview`, a surfer Image); a buffer arrives as a pointer to its first byte. At most six. Returns the function's int |
| `p.symbols()` | the functions the program defines |
| `p.size()` | `(code bytes, static data bytes, whole image)` |
| `p.close()` | free it now (it is also freed when collected) |
| `cc.effect(path, bus=0, name="process")` | compile and run on an AMY bus; replaces the running effect |
| `cc.effect_off()` / `cc.effect_stats()` | remove it / `(running, blocks processed, fault)` |
| `cc.osc(path, slot=0, name="render")` | compile and install as an oscillator; returns the Program. Four slots, 0..3 |
| `cc.osc_off(slot=0)` / `cc.osc_stats(slot=0)` | remove it / `(running, blocks rendered, fault)` |
| `cc.patch(slot=0, **kw)` | the AMY patch string for one oscillator playing that slot; extra keywords are AMY's (`bp0`, `filter_freq`, `filter_type`, `resonance`) |
| `cc.voice(polyphony=4, slot=0, **kw)` | a `synth.Synth` on that patch |
| `cc.native()` | True where the code runs as machine code (see below) |
| `cc.helpers()` | the functions a program may call that it did not define |
| `cc.params()` | the names of what an oscillator can read, in order |

## The C you can write

It is a small C. Everything is a 32-bit signed integer.

**There is:** `int`, `char` (an unsigned byte) and `short` (`int16_t`)
pointers and arrays; functions and recursion; `if`/`else`, `while`, `for`;
`+ - * / % & | ^ << >> ~ !`, comparisons, `?:`; `+=` and the other
compound assignments; `x++` and `x--` as statements, `++x` anywhere; casts;
`enum { N = 64 };` for constants; globals; `static` locals; `//` and
`/* */` comments.

**There is not:** floats; structs; `break`, `continue`, `switch`;
`unsigned`; `#define` or any preprocessor; initialised globals (they start
at zero).

Three things that differ from the C you know:

- **Pointer arithmetic is in bytes.** `p + 1` adds one byte whatever `p`
  points at. Index instead: `p[i]` scales by the element size.
- **A `short` or `char` scalar is an int.** The narrow types matter for
  what a pointer or array holds, which is what decides the load and store.
- **`>>` is arithmetic**, and `char` reads are unsigned, `short` reads
  signed.

State between calls lives in `static` locals and globals, which start at
zero when the program is compiled:

```c
int process(int *buf, int frames, int chans) {
    static int line[8192];     // a delay line
    static int pos;
    ...
}
```

## What a program may call

Anything it defines, plus these. A call to any other name fails the compile
with `undefined function: name`.

| | |
|---|---|
| `isin(phase)`, `icos(phase)` | sine and cosine. One cycle is 65536; the result is -32767..32767 |
| `fxmul(a, b, shift)` | `(a * b) >> shift` through 64 bits, for fixed-point multiplies that overflow 32 |
| `isqrt(x)` | integer square root |
| `irand()` | a random int, 0..0x7fffffff |

## The three shapes

A shader, as the shaders app calls it:

```c
// px: RGB565 pixels, `stride` BYTES per row.  t: milliseconds.
// p[0..3]: the four knobs, 0..1000.  p[4]: the tint, RGB565.
int shade(short *px, int w, int h, int stride, int t, int *p) {
    for (int y = 0; y < h; y++) {
        short *row = (short *)((char *)px + y * stride);
        for (int x = 0; x < w; x++)
            row[x] = ((x & 31) << 11) | ((y & 63) << 5) | ((t >> 4) & 31);
    }
    return 0;
}
```

An effect, as AMY calls it:

```c
// buf: `chans` blocks of `frames` samples, one block after the other.
// A sample is S8.23 fixed point: 1.0 is 1 << 23.
int process(int *buf, int frames, int chans) {
    for (int i = 0; i < frames * chans; i++)
        buf[i] = (buf[i] >> 17) << 17;       // crush to 7 bits
    return 0;
}
```

An oscillator, as AMY calls it, once a block for each sounding note:

```c
// buf: one block of mono samples to FILL. 1.0 is 1 << 23.
// p:   what AMY knows about this note (below).
int render(int *buf, int frames, int *p) {
    int ph = p[P_PHASE];
    int amp = p[P_AMP0];
    for (int i = 0; i < frames; i++) {
        buf[i] = fxmul(isin(ph >> 16), amp, 15);   // a sine at the note's pitch
        ph += p[P_STEP];
        amp += p[P_AMP_INC];
    }
    return 0;
}
```

## An oscillator's view of AMY

A C oscillator is a real AMY oscillator: `wave=CUSTOM`, with `preset`
choosing the slot. It gets a patch, voices, an envelope, pitch bend,
portamento, AMY's filter and distortion after it, pan and a bus like any
other. `cc.voice()` is the short way; by hand it is

```python
cc.osc("osc.c")
amy.send(synth=1, patch_string=cc.patch(filter_type=amy.FILTER_LPF24,
                                         filter_freq="800,0,0,0,3"))
```

and a MIDI keyboard on channel 1 now plays your C through AMY's filter.

`p` is rebuilt from AMY's state for that oscillator on every block. The
names are built into the compiler; `cc.params()` lists them.

| | |
|---|---|
| `P_STEP` | phase to add per sample. A cycle is 2^32, so an `int` wraps for free and `isin(phase >> 16)` is its sine. Bend and portamento are already in it |
| `P_PHASE` | the phase this block starts at. AMY keeps it for you and advances it by `P_STEP` a sample; zero at note-on |
| `P_AMP0`, `P_AMP`, `P_AMP_INC` | the envelope level (velocity included) as the block starts and ends, and the per-sample step between them. 1.0 is `1 << 23` |
| `P_FREQ` | Hz `<< 16` |
| `P_NOTE`, `P_VEL` | MIDI note `<< 8` (-1 if the note was given as a frequency); velocity, 1.0 is 32768 |
| `P_NOTE_ON`, `P_RELEASED`, `P_T` | 1 on a note's first block; 1 after its note-off; samples since it began |
| `P_DUTY`, `P_FEEDBACK`, `P_PAN` | 1.0 is 32768 |
| `P_FILTER_FREQ`, `P_RESONANCE` | Hz; resonance `<< 8` |
| `P_OSC`, `P_PRESET`, `P_BUS`, `P_SR` | AMY's oscillator number, the slot, the bus, the sample rate |
| `p[P_STATE]` .. `p[P_STATE + 7]` | yours. Kept for this note between blocks, zero when it starts. This is where a second phase or a filter's memory goes, so each voice has its own |

Two rules:

- **Multiply by the amp.** It is the envelope, and AMY ends a released
  note when its block goes quiet. An oscillator that ignores it never
  frees its voice.
- **Per-note state goes in `p[P_STATE..]`, not in a `static`.** A static
  is shared by every voice playing the program.

## An oscillator in an app

Keep the `.c` file in the app's folder, beside `main.py`. A bare file name
is looked for in the current directory, which is not that folder, so build
the path:

```python
path = __file__.rsplit("/", 1)[0] + "/voice.c"
self.prog = cc.osc(path, slot=1)
self.voice = snd.Synth(polyphony=6, patch_string=cc.patch(1, bp0="60,1,400,0.8,350,0"))
```

Making the synth with your own `snd.Synth` (rather than `cc.voice()`) puts
it on your app's bus, with its effects and its volume. The slots are shared
by every app, so use one other than 0, where `cc.osc()` at the prompt and
the oscdemo app go, and call `cc.osc_off(1)` in `closing`.

**To change the sound while it plays, call the program.** `cc.osc()` hands
it back, and its globals are shared with the oscillator that is sounding:

```c
int want1;
int mouth(int f1) { want1 = f1; return 0; }     // render() reads want1
```

```python
self.prog.call("mouth", 730)
```

Every note hears it, on its next block. Glide toward the new value inside
`render()` rather than jumping to it, or it clicks.

[`docs/formant`](formant/main.py) is a complete app built this way: a
singing voice whose vowel you change by dragging. Copy the folder into your
user directory and type `run("formant")`.

## Native on the board, interpreted elsewhere

The compiler always produces RISC-V machine code. On the Tulip board that
is the CPU, so the program runs directly. On the desktop and web builds the
same instructions are run by an interpreter, which is slower but checked:
a write outside the buffers a call was handed, or a loop that never ends,
raises `RuntimeError` instead of taking the machine down.

On the board there is no such net. A bad pointer in a shader or an effect
is a crash, as it would be in any C. Try a new program on the desktop
first if it does anything clever with pointers.

The compiler keeps the variables a function uses most in registers, loops
first, so a loop over a dozen or so `int`s rarely touches memory. A
variable whose address you take with `&` stays in memory, and a value kept
in a global is read and written every time: copy it to a local for the
loop. It does not move work out of loops or reuse a repeated
subexpression, so do that yourself. Render shaders small and let the
sprite scale them up.

[`docs/mandel`](mandel/mandel.c) is one mandelbrot run both ways: as a
shader compiled here, and as an exclusive app compiled by GCC on a
computer. On the hardware, averaged over the same 64 frames:

| | shader | exclusive app |
|---|---|---|
| 128x68 | 18.4 fps, 22 ms of C a frame | 47.9 fps, 14 ms |
| 256x136 | 8.5 fps, 85 ms | 15.7 fps, 56 ms |
