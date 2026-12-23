/* scores.c -- files and TULIP WORLD from an exclusive app.
 *
 * A ten second game: tap, click or press A as often as you can. It keeps
 * your best on this Tulip in a file, posts it to TULIP WORLD, and shows
 * everybody's. Build and run it:
 *
 *     python3 tools/mktx.py tools/tx/scores.c -o scores.tx
 *     tulip.exclusive("scores.tx")
 *
 * Its file is scores/best.txt, beside the .tx. Its table is the one TULIP
 * WORLD's leaderboard lists under "scores.tx". Without a network or an
 * account it is the same game with your own best alone.
 */
#include "tulip_bios.h"
#include "font5x7.h"

TULIP_TX_SCALE(2);

static char table[1024];
static const char *status = "";

static void text(const tulip_bios_t *b, int x, int y, const char *s, int size, uint16_t c)
{
    for (; *s && *s != '\n'; s++, x += 6 * size) {
        int g = glyph(*s);
        for (int i = 0; i < 5 * size; i++)
            for (int j = 0; j < 7 * size; j++)
                if (font[g][i / size] >> (j / size) & 1) {
                    int px = x + i, py = y + j;
                    if (px >= 0 && px < b->width && py >= 0 && py < b->height)
                        *(uint16_t *)((char *)b->fb + py * b->stride + px * 2) = c;
                }
    }
}

static int number(char *out, int n)
{
    char d[12];
    int k = 0, j = 0;
    do { d[k++] = (char)('0' + n % 10); n /= 10; } while (n);
    while (k) out[j++] = d[--k];
    out[j] = 0;
    return j;
}

/* The best so far, as text, so `cat("scores/best.txt")` reads it. */
static int load_best(const tulip_bios_t *b)
{
    char s[16];
    int v = 0, n = b->file_read("best.txt", s, sizeof(s), 0);
    for (int i = 0; i < n && s[i] >= '0' && s[i] <= '9'; i++)
        v = v * 10 + s[i] - '0';
    return v;
}

int tx_main(const tulip_bios_t *b)
{
    char me[40], num[16];
    int signed_in = b->user(me, sizeof(me)) > 0;
    int best = load_best(b), hits = 0, down = 0, playing = 0, fresh = 0;
    uint32_t end = 0;
    int32_t ticket = b->high_scores(0);         /* 0: only look */
    status = "ASKING TULIP WORLD";

    while (!b->should_exit()) {
        tulip_pad_t p;
        tulip_touch_t t[1];
        b->pad(0, &p);
        int now = (p.buttons & TULIP_PAD_A) || b->touches(t, 1) > 0;
        int press = now && !down;
        down = now;
        if (playing) {
            hits += press;
            if ((int32_t)(b->millis() - end) >= 0) {
                playing = 0;
                fresh = 60;                     /* a second to stop tapping */
                if (hits > best) {
                    best = hits;
                    b->file_write("best.txt", num, number(num, best));
                }
                ticket = b->high_scores(hits);
                status = "POSTING";
            }
        } else if (fresh) {
            fresh--;
        } else if (press) {
            playing = 1;
            hits = 1;
            end = b->millis() + 10000;
        }

        /* asked once a frame, and the frame goes on either way */
        if (ticket > 0) {
            int32_t n = b->poll(ticket, table, sizeof(table));
            if (n != TULIP_PENDING) {
                ticket = 0;
                status = n >= 0 ? (signed_in ? "" : "SIGN IN IN SETTINGS TO POST YOURS")
                       : n == TULIP_OFFLINE ? "NOT CONNECTED: YOUR OWN BEST ONLY"
                       : n == TULIP_SIGNED_OUT ? "SIGN IN IN SETTINGS TO POST YOURS"
                       : "TULIP WORLD SAID NO";
            }
        }

        for (int y = 0; y < b->height; y++) {
            uint16_t *row = (uint16_t *)((char *)b->fb + y * b->stride);
            uint16_t c = playing ? 0x0208 : 0x1082;
            for (int x = 0; x < b->width; x++) row[x] = c;
        }
        text(b, 16, 14, "TEN SECONDS", 3, 0xffff);
        text(b, 16, 44, playing ? "TAP. TAP. TAP." : "TAP OR PRESS A TO START", 1, 0x9cf3);
        number(num, hits);
        text(b, 16, 70, num, 10, playing ? 0xffe0 : 0xfd20);
        text(b, 16, 156, "YOUR BEST", 1, 0x9cf3);
        number(num, best);
        text(b, 80, 152, num, 2, 0xffff);
        text(b, 16, 280, "CTRL-Q LEAVES", 1, 0x630c);
        text(b, 270, 14, "EVERYBODY", 2, 0x5edf);
        const char *l = table;
        for (int i = 0; i < 12 && *l; i++) {
            text(b, 270, 40 + i * 18, l, 2, i ? 0xc618 : 0xffe0);
            while (*l && *l != '\n') l++;
            if (*l) l++;
        }
        text(b, 270, 280, status, 1, 0xfd20);
        b->present();
    }
    return 0;
}
