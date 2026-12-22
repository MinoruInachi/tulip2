/* strings.c -- twelve strings to strum, over a band AMY plays.
 *
 *     python3 tools/mktx.py tools/tx/strings.c -o strings.tx
 *
 * THE STRINGS ARE THIS PROGRAM'S OWN SAMPLES. Each is a loop of noise
 * going round a delay line a little duller every time (Karplus and
 * Strong's plucked string), worked out here in integers and handed over
 * with audio_write(). THE BASS AND THE CHORDS ARE AMY'S, sent as wire
 * messages. AMY mixes the two, and the echo on the strings is AMY's too:
 * what a program writes is an AMY oscillator pair on a bus of its own.
 *
 * Drag a finger across the strings. A or space strums them all, B turns
 * the echo off and on, left and right close and open AMY's filter over
 * the strings. Left alone it plays by itself. ctrl-Q leaves.
 */
#include "tulip_bios.h"
#include "font5x7.h"
TULIP_TX_SCALE(2);

#define STRINGS 12
#define LINE    1024                    /* samples round a string, at most */
#define LEAD    2560                    /* frames kept queued: ~55 ms */
#define CHUNK   256
#define BEAT    230                     /* ms: an eighth note */

static int16_t line[STRINGS][LINE];
static int len8[STRINGS];               /* the loop's length, << 8 */
static int at[STRINGS], last[STRINGS], loud[STRINGS];
static int16_t out[CHUNK * 2];
static int16_t trace[512];
static int trace_at;

/* A minor, F, C, G: the bass note, the chord AMY holds, the strings */
static const uint8_t bass[4] = {33, 29, 36, 31};
static const uint8_t pad_n[4][3] = {{57,60,64}, {57,60,65}, {55,60,64}, {55,59,62}};
static const uint8_t tune[4][STRINGS] = {
    {45,52,57,60,64,69,72,76,81,84,88,93}, {41,48,53,57,60,65,69,72,77,81,84,89},
    {48,52,55,60,64,67,72,76,79,84,88,91}, {43,50,55,59,62,67,71,74,79,83,86,91},
};
static const uint16_t hue[4] = {0x5edf, 0xfd8b, 0x97ea, 0xf4b8};

static uint32_t rng = 0x2545f491u;
static int rnd(int n)
{
    rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
    return (int)(rng % (uint32_t)n);
}

/* "<head><n><tail>": there is no printf in here */
static void amy_n(const tulip_bios_t *b, const char *head, int n, const char *tail)
{
    char m[80], num[12];
    int k = 0, j = 0;
    while (*head) m[k++] = *head++;
    do { num[j++] = (char)('0' + n % 10); n /= 10; } while (n);
    while (j) m[k++] = num[--j];
    while (*tail) m[k++] = *tail++;
    m[k] = 0;
    b->amy(m);
}

static void pluck(int s, int midi, int level, int rate)
{
    /* the octave from C1, in thousandths of a hertz */
    static const uint16_t oct[12] = {32703, 34648, 36708, 38891, 41203, 43654,
                                     46249, 48999, 51913, 55000, 58270, 61735};
    uint32_t mhz = (uint32_t)oct[midi % 12] << (midi / 12 - 2);
    /* rate * 256000 / mhz, scaled to stay in 32 bits: a .tx has no 64-bit
     * divide. The averaging in play() is the half sample taken off. */
    int n8 = (int)((uint32_t)rate * 32000u / (mhz / 8)) - 128;
    if (n8 > (LINE - 4) << 8) n8 = (LINE - 4) << 8;
    len8[s] = n8;
    /* a burst of noise, softened a little so it is not all pick */
    int p = 0;
    for (int i = 0; i < (n8 >> 8) + 2; i++) {
        int v = rnd(2 * level) - level;
        p = (p + v) / 2;
        line[s][(at[s] - 1 - i) & (LINE - 1)] = (int16_t)p;
    }
    loud[s] = level;
}

/* one chunk of all the strings into out[] */
static void play(void)
{
    for (int i = 0; i < CHUNK * 2; i++)
        out[i] = 0;
    for (int s = 0; s < STRINGS; s++) {
        if (loud[s] == 0)
            continue;
        int n = len8[s] >> 8, fr = len8[s] & 255, w = at[s], l = last[s], peak = 0;
        int right = 40 + s * 176 / (STRINGS - 1), left = 256 - right;
        for (int i = 0; i < CHUNK; i++) {
            int v = (line[s][(w - n) & (LINE - 1)] * (256 - fr)
                     + line[s][(w - n - 1) & (LINE - 1)] * fr) / 256;
            int y = (v + l) * 511 / 1024;       /* duller, and a hair quieter */
            l = v;
            line[s][w & (LINE - 1)] = (int16_t)y;
            w++;
            if (y > peak) peak = y;
            int a = out[i * 2] + y * left / 256, c = out[i * 2 + 1] + y * right / 256;
            out[i * 2] = (int16_t)(a > 32767 ? 32767 : a < -32768 ? -32768 : a);
            out[i * 2 + 1] = (int16_t)(c > 32767 ? 32767 : c < -32768 ? -32768 : c);
        }
        at[s] = w & (LINE - 1);
        last[s] = l;
        loud[s] = peak < 8 ? 0 : peak;
    }
    for (int i = 0; i < CHUNK; i += 4) {
        trace[trace_at] = out[i * 2];
        trace_at = (trace_at + 1) & 511;
    }
}

static void dot(const tulip_bios_t *b, int x, int y, int w, int h, uint16_t c)
{
    for (int j = y < 0 ? 0 : y; j < y + h && j < b->height; j++)
        for (int i = x < 0 ? 0 : x; i < x + w && i < b->width; i++)
            ((uint16_t *)((uint8_t *)b->fb + j * b->stride))[i] = c;
}

static void text(const tulip_bios_t *b, int x, int y, const char *s, int k, uint16_t c)
{
    for (; *s; s++, x += 6 * k)
        for (int col = 0; col < 5; col++)
            for (int row = 0; row < 7; row++)
                if (font[glyph(*s)][col] & (1 << row))
                    dot(b, x + col * k, y + row * k, k, k, c);
}

static void filter(const tulip_bios_t *b, int hz)
{
    amy_n(b, "v1000G4R1F", hz, "");
    amy_n(b, "v1001G4R1F", hz, "");
}

int tx_main(const tulip_bios_t *b)
{
    const int W = b->width, H = b->height, rate = b->audio_rate();
    const int top = 58, foot = H - 62;
    int hz = 6000, was_hz = 0, echo = 1, was_echo = 0, chord = 0, step = 0;
    int fx[8], held[8];                 /* each finger's last x, by its id */
    uint32_t was = 0, t_next = b->millis(), t_hand = t_next - 10000, frame = 0;

    for (int i = 0; i < 8; i++) held[i] = fx[i] = -1;
    rng ^= b->micros() | 1;

    /* AMY's half: a plucked bass, and three soft triangles for a chord */
    b->amy("v0w2F180,0,0,0,3R1.5G4A4,1,500,0.35,300,0B0,1,350,0,0,0");
    for (int i = 0; i < 3; i++)
        amy_n(b, "v", i + 1, "w3A500,1,2600,0.4,600,0");

    while (!b->should_exit()) {
        uint32_t now = b->millis();
        tulip_key_t k;
        while (b->key(&k))
            if (k.code == TULIP_KEY_ESC)
                return 0;
        tulip_pad_t pad;
        b->pad(0, &pad);
        uint32_t down = pad.buttons & ~was;
        was = pad.buttons;
        if ((pad.buttons & TULIP_PAD_LEFT) && hz > 200) hz -= hz / 20;
        if ((pad.buttons & TULIP_PAD_RIGHT) && hz < 12000) hz += hz / 20;
        if (down & TULIP_PAD_B) echo = !echo;
        if (down & TULIP_PAD_A) {
            for (int s = 0; s < STRINGS; s++)
                pluck(s, tune[chord][s], 7000, rate);
            t_hand = now;
        }

        /* ---- fingers: every string between where it was and where it is */
        tulip_touch_t f[8];
        int n = b->touches(f, 8), seen = 0;
        for (int i = 0; i < n; i++) {
            int id = f[i].id & 7, x = f[i].x;
            int from = held[id] >= 0 ? fx[id] : x - 14, to = held[id] >= 0 ? x : x + 14;
            if (from > to) { int t = from; from = to; to = t; }
            for (int s = 0; s < STRINGS; s++) {
                int sx = (2 * s + 1) * W / (2 * STRINGS);
                if (sx > from && sx <= to)
                    pluck(s, tune[chord][s], 11000, rate);
            }
            fx[id] = x;
            held[id] = 1;
            seen |= 1 << id;
            t_hand = now;
        }
        for (int i = 0; i < 8; i++)
            if (!(seen & (1 << i))) held[i] = -1;

        /* ---- the band, off the clock and never off the frame ---- */
        if ((int32_t)(now - t_next) >= 0) {
            t_next += BEAT;
            if ((int32_t)(now - t_next) > 500) t_next = now;
            int in_bar = step & 15;
            if (in_bar == 0) {
                chord = (step >> 4) & 3;
                amy_n(b, "v1n", pad_n[chord][0], "l0.12");
                amy_n(b, "v2n", pad_n[chord][1], "l0.12");
                amy_n(b, "v3n", pad_n[chord][2], "l0.12");
            }
            if (in_bar == 0 || in_bar == 6 || in_bar == 8 || in_bar == 14)
                amy_n(b, "v0n", bass[chord] + (in_bar == 14 ? 12 : 0), "l0.6");
            if (now - t_hand > 3000 && (in_bar % 4 != 3 || rnd(2))) {
                int s = in_bar < 8 ? in_bar + 2 : 17 - in_bar;
                pluck(s, tune[chord][s], 8000, rate);
            }
            step++;
        }

        /* ---- our half of the sound ---- */
        while (b->audio_queued() < LEAD) {
            play();
            if (b->audio_write(out, CHUNK) == 0)
                break;
        }
        /* after the first write: that is what starts 1000 and 1001 */
        if (hz != was_hz) filter(b, was_hz = hz);
        if (echo != was_echo) {
            b->amy(echo ? "y1M0.35,345,,0.45" : "y1M0");
            was_echo = echo;
        }

        /* ---- the picture ---- */
        for (int y = 0; y < H; y++) {
            uint16_t *row = (uint16_t *)((uint8_t *)b->fb + y * b->stride);
            uint16_t c = (y < top - 6 || y > foot + 6) ? 0x0861 : 0x10a4;
            for (int x = 0; x < W; x++) row[x] = c;
        }
        for (int s = 0; s < STRINGS; s++) {
            int sx = (2 * s + 1) * W / (2 * STRINGS);
            int bend = loud[s] / 700, h = foot - top;
            if (bend > 11) bend = 11;
            if ((frame + (uint32_t)s) & 1) bend = -bend;
            uint16_t c = loud[s] > 60 ? hue[chord] : 0x7bcf;
            for (int y = 0; y < h; y++) {
                int d = bend * 4 * y / h * (h - y) / h;
                dot(b, sx + d, top + y, s < 4 ? 3 : s < 8 ? 2 : 1, 1, c);
            }
            dot(b, sx - 3, top - 4, 8, 4, 0xbdf7);
            dot(b, sx - 3, foot, 8, 4, 0xbdf7);
        }
        for (int x = 0; x < W; x++)
            dot(b, x, H - 34 - trace[(trace_at + x) & 511] / 900, 1, 2, hue[chord]);
        text(b, 10, 8, "STRINGS", 2, 0xffff);
        text(b, 108, 8, "THE STRINGS: SAMPLES THIS PROGRAM MAKES", 1, hue[chord]);
        text(b, 108, 20, "THE BASS AND CHORDS: PLAYED BY AMY", 1, 0xbdf7);
        text(b, 10, 36, "DRAG TO STRUM   A STRUMS ALL   B ECHO   LEFT RIGHT FILTER   CTRL-Q LEAVES", 1, 0x7bcf);
        b->present();
        frame++;
    }
    return 0;
}
