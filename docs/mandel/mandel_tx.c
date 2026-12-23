/* mandel_tx.c -- the same mandelbrot as an exclusive app.
 *
 *     python3 tools/mktx.py docs/mandel/mandel_tx.c -o mandel.tx
 *     tulip.exclusive("mandel.tx")            # scale=2 for finer pixels
 *
 * mandel.c is the shader main.py runs, compiled by GCC instead. It draws the
 * same rows, too: the screen less the 14 a task bar would have.
 */
#include "tulip_bios.h"
#include "../../tools/tx/font5x7.h"
#include "mandel.c"

TULIP_TX_SCALE(4);

static const tulip_bios_t *b;

static int text(int x, const char *s)
{
    for (; *s; s++, x += 6)
        for (int i = 0; i < 5; i++)
            for (int j = 0; j < 7; j++)
                if (font[glyph(*s)][i] >> j & 1)
                    *(uint16_t *)((char *)b->fb + (b->height - 10 + j) * b->stride
                                  + (x + i) * 2) = 0xffff;
    return x;
}

static int tenths(int x, unsigned v)            /* 123 is 12.3 */
{
    char d[12];
    int k = 11;
    d[k] = 0;
    d[--k] = (char)('0' + v % 10);
    d[--k] = '.';
    v /= 10;
    do { d[--k] = (char)('0' + v % 10); v /= 10; } while (v);
    return text(x, d + k);
}

int tx_main(const tulip_bios_t *bios)
{
    b = bios;
    int h = b->height * 546 / 600, t = 0, n = 0;
    unsigned us = 0, fps = 0, ms = 0;
    uint32_t t0 = b->micros();
    while (!b->should_exit()) {
        uint32_t a = b->micros();
        mandel((short *)b->fb, b->width, h, b->stride, t);
        us += b->micros() - a;
        for (int y = h; y < b->height; y++)
            for (int x = 0; x < b->width; x++)
                *(uint16_t *)((char *)b->fb + y * b->stride + x * 2) = 0;
        text(tenths(text(tenths(4, fps), " FPS  "), ms), " MS OF C");
        b->present();
        t += 8;
        if (++n == 60) {
            uint32_t now = b->micros();
            fps = 600000000u / (now - t0);
            ms = us / 6000;
            n = 0;
            us = 0;
            t0 = now;
        }
    }
    return 0;
}
