/* samples.c -- an exclusive app that makes and hears its own samples.
 *
 *     python3 tools/mktx.py tools/tx/samples.c -o samples.tx
 *
 * The drone is a string of numbers this program computes and hands to
 * audio_write(); AMY plays it, filters it and puts it through an echo.
 * The bass note under it is AMY's own. The white trace is the audio
 * input, read back with audio_read(): whatever is plugged into line in,
 * or the microphone where one is open.
 *
 * Left and right move the filter, A turns the echo on and off, B turns
 * the input into part of the sound. ctrl-Q leaves.
 */
#include "tulip_bios.h"
TULIP_TX_SCALE(2);

#define LEAD  2048                      /* frames to keep queued: ~45 ms */
#define CHUNK 512

static int16_t out[CHUNK * 2];
static int16_t in[CHUNK * 2];
static int16_t held[CHUNK * 2];         /* input waiting to be mixed in */
static int nheld;
static int16_t trace[1024];
static int trace_at;

/* "<head><n><tail>" -- there is no printf in here */
static void amy_n(const tulip_bios_t *b, const char *head, int n, const char *tail)
{
    char m[64], num[12];
    int k = 0, j = 0;
    while (*head) m[k++] = *head++;
    do { num[j++] = (char)('0' + n % 10); n /= 10; } while (n);
    while (j) m[k++] = num[--j];
    while (*tail) m[k++] = *tail++;
    m[k] = 0;
    b->amy(m);
}

static void filter(const tulip_bios_t *b, int hz)
{
    amy_n(b, "v1000G4R2F", hz, "");
    amy_n(b, "v1001G4R2F", hz, "");
}

int tx_main(const tulip_bios_t *b)
{
    uint32_t p0 = 0, p1 = 0, lfo = 0;   /* phases: a cycle is 2^32 */
    int hz = 1200, echo = 0, mix = 0, last_hz = 0;
    uint32_t was = 0;

    if (b->size < sizeof(*b)) {         /* a Tulip older than these calls */
        b->log("samples: this Tulip is too old");
        return 1;
    }
    /* one cycle a second, as a phase step: the rate is not the same on
     * every Tulip, so pitches are worked out from it here */
    const uint32_t hz1 = 0xffffffffu / (uint32_t)b->audio_rate();

    b->amy("v0w3n33l0.4");              /* AMY's own, on the shared bus */

    while (!b->should_exit()) {
        tulip_pad_t pad;
        b->pad(0, &pad);
        uint32_t down = pad.buttons & ~was;
        was = pad.buttons;
        if ((pad.buttons & TULIP_PAD_LEFT) && hz > 150) hz -= hz / 24;
        if ((pad.buttons & TULIP_PAD_RIGHT) && hz < 9000) hz += hz / 24;
        if (down & TULIP_PAD_B) mix = !mix;

        /* ---- in: everything that has arrived ---- */
        int n;
        while ((n = b->audio_read(in, CHUNK)) > 0) {
            for (int i = 0; i < n; i++) {
                trace[trace_at] = in[i * 2];
                trace_at = (trace_at + 1) & 1023;
                if (nheld < CHUNK) {
                    held[nheld * 2] = in[i * 2];
                    held[nheld * 2 + 1] = in[i * 2 + 1];
                    nheld++;
                }
            }
        }

        /* ---- out: keep the queue topped up ---- */
        while (b->audio_queued() < LEAD) {
            for (int i = 0; i < CHUNK; i++) {
                p0 += hz1 * 110;        /* 110 Hz */
                p1 += hz1 * 110 + hz1 / 2;  /* and a little over */
                lfo += hz1 / 4;         /* a quarter of a cycle a second */
                int l = (int)(int32_t)p0 >> 18, r = (int)(int32_t)p1 >> 18;
                int depth = (int)(lfo >> 24);
                if (depth > 127) depth = 255 - depth;
                l = l * (64 + depth) >> 8;
                r = r * (192 - depth) >> 8;
                if (mix && i < nheld) {
                    l += held[i * 2] / 2;
                    r += held[i * 2 + 1] / 2;
                }
                out[i * 2] = (int16_t)l;
                out[i * 2 + 1] = (int16_t)r;
            }
            nheld = 0;
            if (b->audio_write(out, CHUNK) == 0)
                break;
        }
        /* after the first write, which is what starts oscillator 1000 */
        if (hz != last_hz) {
            filter(b, hz);
            last_hz = hz;
        }
        if (down & TULIP_PAD_A) {
            echo = !echo;
            b->amy(echo ? "y1M0.6,300,,0.5" : "y1M0");
        }

        /* ---- the picture ---- */
        for (int y = 0; y < b->height; y++) {
            uint16_t *row = (uint16_t *)((uint8_t *)b->fb + y * b->stride);
            uint16_t c = (uint16_t)(0x0841 + (echo ? 0x0010 : 0) + (mix ? 0x0100 : 0));
            for (int x = 0; x < b->width; x++)
                row[x] = c;
        }
        for (int x = 0; x < b->width; x++) {
            int y = b->height / 2 - trace[(trace_at + x) & 1023] * b->height / 65536;
            if (y >= 0 && y < b->height)
                ((uint16_t *)((uint8_t *)b->fb + y * b->stride))[x] = 0xffff;
        }
        int bar = hz * b->width / 9500;
        for (int y = b->height - 12; y < b->height - 4; y++)
            for (int x = 0; x < bar && x < b->width; x++)
                ((uint16_t *)((uint8_t *)b->fb + y * b->stride))[x] = 0xfd20;
        b->present();
    }
    return 0;
}
