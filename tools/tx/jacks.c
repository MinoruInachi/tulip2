/* jacks.c -- a MIDI to CV converter, and a clock, as an exclusive app.
 *
 * Play a MIDI keyboard into any port: the note goes to CV 1 at a volt an
 * octave (note 36, C, is 0 V), its velocity to CV 2 as 0 to 5 V, and the
 * gate follows the keys, last note first. With nothing held, the gate
 * out ticks at the tempo instead, booked ahead so that it keeps time
 * whatever the screen is doing. Notes are passed on out of the ports they
 * did not come in on.
 * The screen shows it all, with what CV in and gate in are doing.
 *
 *     python3 tools/mktx.py tools/tx/jacks.c -o jacks.tx
 */
#include "tulip_bios.h"
#include "font5x7.h"

TULIP_TX_SCALE(2);

#define BEAT 500                        /* ms: 120 a minute */

static const tulip_bios_t *b;
static uint8_t held[16];
static int nheld;

static void rect(int x, int y, int w, int h, uint16_t c)
{
    for (int j = y < 0 ? 0 : y; j < y + h && j < b->height; j++)
        for (int i = x < 0 ? 0 : x; i < x + w && i < b->width; i++)
            *(uint16_t *)((char *)b->fb + j * b->stride + i * 2) = c;
}

static int text(int x, int y, const char *s, int size, uint16_t c)
{
    for (; *s; s++, x += 6 * size)
        for (int i = 0; i < 5; i++)
            for (int j = 0; j < 7; j++)
                if (font[glyph(*s)][i] >> j & 1)
                    rect(x + i * size, y + j * size, size, size, c);
    return x;
}

static int number(int x, int y, int n, int size, uint16_t c)
{
    char d[14];
    int k = 13;
    unsigned v = n < 0 ? 0u - (unsigned)n : (unsigned)n;
    d[k] = 0;
    do { d[--k] = (char)('0' + v % 10); v /= 10; } while (v);
    if (n < 0) d[--k] = '-';
    return text(x, y, d + k, size, c);
}

/* a level from -10 to 10 V, as a bar from the middle */
static void meter(int y, const char *name, int mv, uint16_t c)
{
    text(16, y, name, 2, 0x9cf3);
    rect(120, y, 300, 14, 0x2104);
    int w = mv * 150 / 10000;
    rect(w < 0 ? 270 + w : 270, y, w < 0 ? -w : w + 1, 14, c);
    if (mv != TULIP_NO_JACK_CV) number(436, y + 3, mv, 1, 0xffff);
}

static void play(void)
{
    b->cv_out(0, ((int)held[nheld - 1] - 36) * 1000 / 12, 0);
    b->gate_out(1, 0);
}

int tx_main(const tulip_bios_t *bios)
{
    b = bios;
    int have = b->jacks(), last = 0, count = 0, vel = 0, pitch = 0;
    uint32_t next = b->amy_ms() + 100;

    while (!b->should_exit()) {
        tulip_midi_t m;
        while (b->midi_read(&m)) {
            int kind = m.bytes[0] & 0xf0, note = m.bytes[1];
            if (kind != 0x80 && kind != 0x90) continue;
            count++;
            last = note;
            /* on to the other ports, and never back where it came from:
             * a wire that loops would play one note for ever */
            for (int p = TULIP_MIDI_TRS; p <= TULIP_MIDI_BLE; p++)
                if (p != m.port && have & TULIP_HAS_MIDI(p))
                    b->midi_write(m.bytes, m.n, p);
            int k = 0;
            for (int i = 0; i < nheld; i++)
                if (held[i] != note) held[k++] = held[i];
            nheld = k;
            if (kind == 0x90 && m.bytes[2]) {
                if (nheld == 16) nheld = 15;
                held[nheld++] = (uint8_t)note;
                vel = m.bytes[2] * 5000 / 127;
                b->cv_out(1, vel, 0);
            }
            if (nheld) play(); else b->gate_out(0, 0);
            pitch = nheld ? ((int)held[nheld - 1] - 36) * 1000 / 12 : pitch;
        }

        /* the clock, booked before it is due. Two frames ahead and no
         * more: a booking cannot be taken back, so a key pressed in the
         * meantime would have its gate cut by the beat's end */
        while ((int32_t)(next - b->amy_ms()) < 40) {
            if (!nheld && (int32_t)(next - b->amy_ms()) > 0) {
                b->gate_out(1, next);
                b->gate_out(0, next + 20);
            }
            next += BEAT;
        }

        rect(0, 0, b->width, b->height, 0x0841);
        text(16, 14, "MIDI TO CV", 3, 0xffff);
        text(16, 46, have & TULIP_HAS_CV_OUT ? "PLAY A MIDI KEYBOARD"
                     : "MIDI ONLY: NO CV OR GATE ON THIS TULIP", 1, 0x9cf3);
        number(text(16, 70, "NOTE ", 2, 0x9cf3), 70, last, 2, 0xffe0);
        number(text(200, 70, "MESSAGES ", 2, 0x9cf3), 70, count, 2, 0xffe0);
        meter(110, "OUT 1", pitch, 0x5edf);
        meter(134, "OUT 2", vel, 0x5edf);
        meter(170, "IN 1", b->cv_in(0), 0x97ea);
        meter(194, "IN 2", b->cv_in(1), 0x97ea);
        tulip_gate_t g;
        int on = b->gate_in(&g);
        text(16, 230, "GATE IN", 2, 0x9cf3);
        rect(120, 230, 14, 14, on > 0 ? 0xffe0 : 0x2104);
        number(150, 230, (int)g.rises, 2, 0xffff);
        text(16, 280, "CTRL-Q LEAVES", 1, 0x630c);
        b->present();
    }
    return 0;
}
