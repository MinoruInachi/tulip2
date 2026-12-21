/* exec_demo.c -- the first exclusive app (docs/exec_design.md).
 *
 * It includes ONE header, tulip_bios.h, and calls nothing but the table
 * it is handed, so it is written exactly as a program built outside the
 * firmware would be, and it is both: compiled in as
 * `tulip.exclusive("demo")`, and built as a file with
 * `python3 tools/mktx.py drivers/exec_demo.c -o demo.tx`.
 *
 * What it does is the three things the BIOS exists for, at once:
 *
 *   - every pixel of the screen is written every frame, from its own
 *     loop, with no compositor in between;
 *   - AMY plays a bass line the program times itself, and a note
 *     whenever a ball hits a wall or you press a button;
 *   - the ship follows pad 0 -- a joypad, or the arrow keys, since the
 *     keyboard is already merged into that pad -- and a finger.
 *
 * A fires, B changes the colours, ctrl-Q leaves.
 */
#include "tulip_bios.h"

#define BALLS 10

static inline uint16_t rgb(int r, int g, int b)
{
    return (uint16_t)(((r & 0xf8) << 8) | ((g & 0xfc) << 3) | (b >> 3));
}

/* a triangle wave in 0..255 from any integer: cheap, and no libm */
static inline int tri(int x)
{
    x &= 511;
    return x < 256 ? x : 511 - x;
}

static void rect(const tulip_bios_t *b, int x, int y, int w, int h, uint16_t c)
{
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > b->width) w = b->width - x;
    if (y + h > b->height) h = b->height - y;
    if (w <= 0 || h <= 0)
        return;
    for (int j = 0; j < h; j++) {
        uint16_t *row = (uint16_t *)((uint8_t *)b->fb + (y + j) * b->stride) + x;
        for (int i = 0; i < w; i++)
            row[i] = c;
    }
}

/* 5x7, columns, bit 0 at the top: space, 0-9, A-Z, then - . : */
static const uint8_t font[][5] = {
    {0x00,0x00,0x00,0x00,0x00},
    {0x3e,0x51,0x49,0x45,0x3e}, {0x00,0x42,0x7f,0x40,0x00},
    {0x42,0x61,0x51,0x49,0x46}, {0x21,0x41,0x45,0x4b,0x31},
    {0x18,0x14,0x12,0x7f,0x10}, {0x27,0x45,0x45,0x45,0x39},
    {0x3c,0x4a,0x49,0x49,0x30}, {0x01,0x71,0x09,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36}, {0x06,0x49,0x49,0x29,0x1e},
    {0x7e,0x11,0x11,0x11,0x7e}, {0x7f,0x49,0x49,0x49,0x36},
    {0x3e,0x41,0x41,0x41,0x22}, {0x7f,0x41,0x41,0x22,0x1c},
    {0x7f,0x49,0x49,0x49,0x41}, {0x7f,0x09,0x09,0x09,0x01},
    {0x3e,0x41,0x49,0x49,0x7a}, {0x7f,0x08,0x08,0x08,0x7f},
    {0x00,0x41,0x7f,0x41,0x00}, {0x20,0x40,0x41,0x3f,0x01},
    {0x7f,0x08,0x14,0x22,0x41}, {0x7f,0x40,0x40,0x40,0x40},
    {0x7f,0x02,0x0c,0x02,0x7f}, {0x7f,0x04,0x08,0x10,0x7f},
    {0x3e,0x41,0x41,0x41,0x3e}, {0x7f,0x09,0x09,0x09,0x06},
    {0x3e,0x41,0x51,0x21,0x5e}, {0x7f,0x09,0x19,0x29,0x46},
    {0x46,0x49,0x49,0x49,0x31}, {0x01,0x01,0x7f,0x01,0x01},
    {0x3f,0x40,0x40,0x40,0x3f}, {0x1f,0x20,0x40,0x20,0x1f},
    {0x3f,0x40,0x38,0x40,0x3f}, {0x63,0x14,0x08,0x14,0x63},
    {0x07,0x08,0x70,0x08,0x07}, {0x61,0x51,0x49,0x45,0x43},
    {0x08,0x08,0x08,0x08,0x08}, {0x00,0x60,0x60,0x00,0x00},
    {0x00,0x36,0x36,0x00,0x00},
};

static int glyph(char ch)
{
    if (ch >= '0' && ch <= '9') return 1 + ch - '0';
    if (ch >= 'A' && ch <= 'Z') return 11 + ch - 'A';
    if (ch >= 'a' && ch <= 'z') return 11 + ch - 'a';
    if (ch == '-') return 37;
    if (ch == '.') return 38;
    if (ch == ':') return 39;
    return 0;
}

static void text(const tulip_bios_t *b, int x, int y, const char *s, int scale,
                 uint16_t c)
{
    for (; *s; s++, x += 6 * scale) {
        const uint8_t *g = font[glyph(*s)];
        for (int col = 0; col < 5; col++)
            for (int row = 0; row < 7; row++)
                if (g[col] & (1 << row))
                    rect(b, x + col * scale, y + row * scale, scale, scale, c);
    }
}

/* a decimal number into `out`, which must hold 12 bytes */
static void number(char *out, uint32_t n)
{
    char tmp[12];
    int k = 0;
    do {
        tmp[k++] = (char)('0' + n % 10);
        n /= 10;
    } while (n);
    while (k)
        *out++ = tmp[--k];
    *out = 0;
}

/* "v<osc>n<note>l<vel>" without a printf */
static void note(const tulip_bios_t *b, int osc, int midi, int vel10)
{
    char m[32], num[12];
    char *p = m;
    *p++ = 'v'; number(num, (uint32_t)osc);  for (char *q = num; *q;) *p++ = *q++;
    *p++ = 'n'; number(num, (uint32_t)midi); for (char *q = num; *q;) *p++ = *q++;
    *p++ = 'l'; *p++ = '0'; *p++ = '.'; *p++ = (char)('0' + vel10);
    *p = 0;
    b->amy(m);
}

static uint32_t rng = 0x2545f491u;
static int rnd(int n)
{
    rng ^= rng << 13;
    rng ^= rng >> 17;
    rng ^= rng << 5;
    return (int)(rng % (uint32_t)n);
}

/* Compiled into the firmware it is tx_demo_main; built as a file by
 * tools/mktx.py, which passes -DTX_MAIN=tx_main, it is the entry point. */
#ifndef TX_MAIN
#define TX_MAIN tx_demo_main
#endif

int TX_MAIN(const tulip_bios_t *b)
{
    const int W = b->width, H = b->height;
    static const int bass[16] = {36, 36, 48, 36, 39, 39, 51, 39,
                                 34, 34, 46, 34, 41, 41, 53, 43};
    static const int scale[8] = {72, 75, 77, 79, 82, 84, 87, 89};
    struct { int x, y, dx, dy, size; uint16_t c; } ball[BALLS];
    int px = W / 2, py = H * 2 / 3;         /* the ship, in pixels */
    int palette = 0, flash = 0, step = 0;
    uint32_t frames = 0, fps = 0, fps_frames = 0;
    /* the lettering is sized for a 1024-wide screen; halve it on a
     * smaller one so the same words still fit */
    const int big = W >= 800 ? 4 : 2, mid = W >= 800 ? 3 : 2, small = W >= 800 ? 2 : 1;
    const uint32_t t_start = b->millis();

    rng ^= b->micros();
    for (int i = 0; i < BALLS; i++) {
        ball[i].size = 18 + rnd(30);
        ball[i].x = rnd(W - 64);
        ball[i].y = rnd(H - 64);
        ball[i].dx = (2 + rnd(5)) * (rnd(2) ? 1 : -1);
        ball[i].dy = (2 + rnd(4)) * (rnd(2) ? 1 : -1);
        ball[i].c = rgb(128 + rnd(128), 128 + rnd(128), 128 + rnd(128));
    }

    /* osc 0: a bass, saw through a low-pass that its own envelope opens.
     * osc 1: a bell for the walls. osc 2: a square for the fire button.
     * The messages are the text amy.send() would have built. */
    b->amy("v0w2F250,0,0,0,4R2.5G4A0,1,180,0.3,120,0B0,1,160,0,0,0");
    b->amy("v1w0A0,1,400,0,0,0");
    b->amy("v2w1d0.3A0,1,90,0,0,0");

    uint32_t t_next = b->millis();          /* the bass line's own clock */
    uint32_t t_fps = t_next;

    while (!b->should_exit()) {
        /* ---- input, as of the present() that ended the last frame ---- */
        tulip_key_t k;
        while (b->key(&k)) {
            if (k.code == TULIP_KEY_ESC)
                b->exit(0);
        }
        tulip_pad_t pad;
        b->pad(0, &pad);
        static uint32_t was;
        uint32_t down = pad.buttons & ~was;
        was = pad.buttons;
        int speed = 7;
        if (pad.buttons & TULIP_PAD_LEFT)  px -= speed;
        if (pad.buttons & TULIP_PAD_RIGHT) px += speed;
        if (pad.buttons & TULIP_PAD_UP)    py -= speed;
        if (pad.buttons & TULIP_PAD_DOWN)  py += speed;
        px += pad.lx * speed / 32768;
        py += pad.ly * speed / 32768;
        tulip_touch_t finger[2];
        if (b->touches(finger, 2) > 0) {
            px = finger[0].x;
            py = finger[0].y;
        }
        if (px < 20) px = 20;
        if (px > W - 20) px = W - 20;
        if (py < 20) py = 20;
        if (py > H - 20) py = H - 20;
        if (down & TULIP_PAD_A) {
            note(b, 2, scale[rnd(8)], 4);
            flash = 12;
        }
        if (down & TULIP_PAD_B)
            palette = (palette + 1) % 3;

        /* ---- sound: sixteenths at 125 bpm, timed off the BIOS clock,
         * never off the frame, so it keeps time whatever the frame
         * rate turns out to be ---- */
        uint32_t now = b->millis();
        if ((int32_t)(now - t_next) >= 0) {
            note(b, 0, bass[step & 15], 5);
            step++;
            t_next += 120;
            if ((int32_t)(now - t_next) > 500)
                t_next = now;                   /* we were away; no burst */
        }

        /* ---- the whole screen: a row at a time, three moving bands ---- */
        int t = (int)frames;
        for (int y = 0; y < H; y++) {
            int a = tri(y + t * 2), c = tri(y * 2 - t * 3), d = tri(y / 2 + t);
            uint16_t col;
            if (palette == 0)      col = rgb(a / 3, c / 4, 40 + d / 2);
            else if (palette == 1) col = rgb(40 + a / 2, d / 4, c / 3);
            else                   col = rgb(d / 4, 30 + a / 2, c / 2);
            if (flash)
                col |= rgb(flash * 12, flash * 12, flash * 12);
            uint16_t *row = (uint16_t *)((uint8_t *)b->fb + y * b->stride);
            /* a slant, so the bands are not flat stripes: each row is
             * the same colour shifted by a little checker of its own */
            uint16_t alt = (uint16_t)(col + 0x0841);
            int phase = (y + t) >> 4;
            for (int x = 0; x < W; x++)
                row[x] = (((x >> 4) + phase) & 1) ? alt : col;
        }
        if (flash)
            flash--;

        /* ---- the balls ---- */
        for (int i = 0; i < BALLS; i++) {
            int hit = 0;
            ball[i].x += ball[i].dx;
            ball[i].y += ball[i].dy;
            if (ball[i].x < 0) { ball[i].x = 0; ball[i].dx = -ball[i].dx; hit = 1; }
            if (ball[i].y < 0) { ball[i].y = 0; ball[i].dy = -ball[i].dy; hit = 1; }
            if (ball[i].x > W - ball[i].size) {
                ball[i].x = W - ball[i].size; ball[i].dx = -ball[i].dx; hit = 1;
            }
            if (ball[i].y > H - ball[i].size) {
                ball[i].y = H - ball[i].size; ball[i].dy = -ball[i].dy; hit = 1;
            }
            if (hit)
                note(b, 1, scale[i & 7] + 12, 2);
            rect(b, ball[i].x + 4, ball[i].y + 4, ball[i].size, ball[i].size, 0);
            rect(b, ball[i].x, ball[i].y, ball[i].size, ball[i].size, ball[i].c);
        }

        /* ---- the ship ---- */
        for (int j = 0; j < 20; j++)
            rect(b, px - j, py - 20 + j * 2, j * 2 + 1, 2, 0xffff);
        rect(b, px - 3, py + 20, 7, 4 + (t & 7), rgb(255, 160, 0));

        /* ---- words ---- */
        char line[24] = "FPS ";
        number(line + 4, fps);
        text(b, 5 * big + big / 2, 5 * big + big / 2, "TULIP 2 EXCLUSIVE", big, 0);
        text(b, 5 * big, 5 * big, "TULIP 2 EXCLUSIVE", big, 0xffff);
        text(b, 5 * big, 15 * big, line, mid, 0xffff);
        text(b, 10 * small, H - 17 * small,
             "ARROWS OR PAD MOVE   A FIRES   B COLOURS   CTRL-Q LEAVES",
             small, 0xffff);

        b->present();

        frames++;
        fps_frames++;
        now = b->millis();
        if (now - t_fps >= 1000) {
            fps = fps_frames * 1000 / (now - t_fps);
            fps_frames = 0;
            t_fps = now;
        }
    }
    b->amy("v0l0");
    {
        /* the whole run's average, for whoever is measuring */
        /* copied by hand: an initialised array this size is a call
         * to memset, and a .tx links no C library */
        static const char head[] = "demo: frames per second ";
        char m[48];
        int k = 0;
        for (; head[k]; k++)
            m[k] = head[k];
        uint32_t ms = b->millis() - t_start;
        number(m + k, ms ? frames * 1000u / ms : 0);
        b->log(m);
    }
    return 0;
}
