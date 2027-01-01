/* A beat tracker, as many as are wanted: c_amy.beat() has one on the audio
 * input (audio_tap.h) and c_bus.beat() one per tapped app (bus_tap.c).
 *
 * The caller gives a block's samples to bt_hear(), 1.0 being full scale,
 * and what they add up to to bt_block() on the audio thread, once a block.
 * Three stages:
 *
 *   ONSETS   blocks are summed into ~9 ms FRAMES (441 samples' worth);
 *            each frame's loudness against the last, in dB and in the
 *            treble as well as the whole, gives a half-wave rectified
 *            onset strength (the ODF), and an onset is an ODF
 *            value well above its own running mean, at least 100 ms
 *            after the previous one.
 *   TEMPO    every ~half second the last ~5.6 s of ODF is autocorrelated
 *            over lags from 250 ms to 1.5 s (40-240 BPM), each lag's
 *            score weighted by a prior centred on 120 BPM an octave
 *            wide, and the best lag is the period -- measured again over
 *            several beats, since a frame is 2% of one -- blended into the
 *            standing one when it agrees within a tenth. A different one
 *            has to keep winning for three seconds first: a quiet bar of
 *            any song looks like another tempo. A FEW LAGS A FRAME, over
 *            a copy of the ODF: all of them at once is longer than a block.
 *   FIT      which is good to a third of a percent, and a third of a
 *            percent is a drum machine a sixteenth out in half a minute.
 *            So each half second is also kept as where in the beat its
 *            onsets fell (a phasor, and two harmonics), up to 71 s of them,
 *            and the tempo is the one that lines them all up: good to
 *            0.02 BPM on a record. When the latest stop agreeing with the rest
 *            the rest is dropped, so a drummer who speeds up is followed.
 *   PHASE    a beat grid at that period, running free. Every frame's ODF
 *            is added to a histogram of where in the beat it fell, with a
 *            memory of BT_MEMORY_S, and the grid is kept on its peak: the
 *            kick and not the hats between (the bass counts for more), and the beat and not the stab
 *            before it. It creeps with the peak; it jumps only to one
 *            that has been clearly stronger for BT_JUMP passes. (Nudging
 *            it with each onset was right for a drum loop, and on a real
 *            song had it all over the bar, 2026-12-27.)
 *            Beats are emitted from the GRID, not from onsets, so a
 *            light keeps time through a quiet bar and a drum scheduled
 *            for the next grid point lands ahead of the transient.
 *   BAR      which of four beats is the ONE. Each beat's onsets, the bass
 *            counting double, are added to one of four sums with a memory
 *            of BT_BAR_S, and the one is the beat with the most: a kick, a
 *            bass note that changes, a crash. It is a GUESS. Four kicks to
 *            the bar say nothing, and a kick on one and three leaves it two
 *            beats out as often as not, so bt_bar() says how far ahead the
 *            winner is and whoever uses it wants a way to be told otherwise
 *            (rack has a button). It changes its mind only for a beat that
 *            has been clearly ahead for two bars.
 *
 * next_ms is that next grid point in amy's own clock (amy_sysclock,
 * milliseconds), so an app converts it to sequencer ticks and writes
 * the drum there. Confidence is the autocorrelation peak against the
 * lag-0 energy; it goes after four seconds without an onset, which is
 * also when the grid stops.
 *
 * IT RUNS WHILE SOMEBODY IS ASKING. bt_ask() starts it and every call
 * keeps it going; BT_IDLE_MS without one stops it, from the audio thread. */
#ifndef TULIP_BEAT_TRACK_H
#define TULIP_BEAT_TRACK_H

#include <math.h>
#include <string.h>

#include "amy.h"
#include "lazy_mem.h"
#include "py/obj.h"
#include "py/runtime.h"

#define BT_IDLE_MS       3000
#define BT_FRAME_BLOCKS  ((441 / AMY_BLOCK_SIZE) > 0 ? (441 / AMY_BLOCK_SIZE) : 1)
#define BT_FRAME_MS      ((float)(BT_FRAME_BLOCKS * AMY_BLOCK_SIZE) / (AMY_SAMPLE_RATE / 1000.0f))
#define BT_FRAMES        640                 /* ~5.6 s of ODF at 8.7 ms */
#define BT_TEMPO_EVERY   64                  /* frames between tempo passes */
#define BT_LAGS_A_FRAME  4                   /* ...so a pass is over in time */
#define BT_LAGS          256
#define BT_BINS          64                  /* places in a beat */
#define BT_MEMORY_S      20.0f
#define BT_BASS          0.5f                /* against the rest, in which is the beat */
#define BT_JUMP          10                  /* passes, half a second each */
#define BT_CHUNKS        128                 /* half seconds kept for the fit */
#define BT_TRIES         BT_TEMPO_EVERY      /* tempos tried, one a frame */
#define BT_STEP          0.0005f             /* ...this far apart, beats a chunk */
#define BT_MOVED         0.002f              /* beats a chunk: a fifth of a percent */
#define BT_SPANS         4                   /* the last 16, 32, 64, 128 of them */
#define BT_CHUNK_MS      (BT_TEMPO_EVERY * BT_FRAME_MS)
#define BT_BAR_S         30.0f               /* what the bar sums remember */
#define BT_BAR_NEAR      0.125f              /* of a beat: what counts as on it */
#define BT_BAR_AHEAD     1.15f               /* another beat, to take over */
#define BT_BAR_BEATS     8                   /* ...and for how many beats */

/* What a block is told by: its squares, those of each sample less the one
 * before (mostly the treble), and those under about 120 Hz. */
typedef struct { float all, top, low; } bt_sum;
typedef struct { float prev, lp, lp2; } bt_ear;     /* one for each source */

static inline void bt_hear(bt_sum *s, bt_ear *e, float x)
{
    float d = x - e->prev;
    e->prev = x;
    e->lp += (6.2831853f * 120.0f / AMY_SAMPLE_RATE) * (x - e->lp);
    e->lp2 += (6.2831853f * 120.0f / AMY_SAMPLE_RATE) * (e->lp - e->lp2);
    s->all += x * x;
    s->top += d * d;
    s->low += e->lp2 * e->lp2;
}

typedef struct {
    float odf[BT_FRAMES];                    /* the ring */
    float beat[BT_FRAMES];                   /* the same with the bass in it */
    float lin[BT_FRAMES];                    /* ...oldest first, mean off */
    float ac[BT_LAGS];
    float hist[BT_BINS];
    float roll[BT_BINS];
    float ph[BT_CHUNKS][6];                  /* re, im of harmonics 1, 2, 4 */
    float fit[BT_SPANS][BT_TRIES];
} bt_mem;

typedef struct {
    bt_mem *m;                               /* made at the first ask */
    volatile bool     on;
    volatile uint32_t asked_ms;              /* amy_sysclock() at the last ask */
    uint16_t w;                              /* next ODF slot */
    bt_sum   acc;                            /* this frame's */
    uint8_t  blk;                            /* blocks into this frame */
    float    prev[3];                        /* the last one's, as loudness */
    float    odf_mean;
    uint32_t frames;
    int      lag, lmin, lmax;                /* the pass; lag > lmax, none */
    float    e0;
    uint8_t  jump;                           /* passes another place has won */
    uint8_t  rival;                          /* passes another tempo has won */
    uint8_t  agreed;                         /* passes that agreed, up to 20 */
    float    rival_ms;
    float    ref_ms;                         /* the period the phasors are at */
    uint32_t ref_at;                         /* ...counted from here */
    uint16_t chunks, cw;                     /* how many, and the next one */
    float    sum[6];                         /* the one being made */
    float    fit_ms;                         /* what they say, 0 for nothing yet */
    float    mid_c, mid_s;                   /* bt_middle()'s */
    uint8_t  lost;                           /* passes with no best tempo */
    int8_t   unlike;                         /* passes the latest were to one side */
    int8_t   off;                            /* sure passes to one side of us */
    uint32_t shift_ms;                       /* when the grid last crept */
    uint32_t last_onset_ms;
    float    bar[4];                         /* what each beat of four has had */
    uint8_t  bar_rival;                      /* beats another has been ahead */
    volatile uint8_t one;                    /* beats % 4 of a bar's first */
    volatile float bar_conf;
    float    period_ms;                      /* 0 = no tempo yet */
    volatile float next_ms;                  /* the next grid point */
    volatile uint32_t onsets, beats, last_beat_ms;
    volatile float bpm, conf, level;
} bt_t;

static inline void bt_reset(bt_t *b)
{
    bt_mem *m = b->m;
    bool on = b->on;
    uint32_t asked = b->asked_ms;
    memset(b, 0, sizeof *b);
    b->m = m;
    b->on = on;
    b->asked_ms = asked;
    b->lag = 1;
    if (m)
        memset(m, 0, sizeof *m);
}

static inline float bt_corr(const bt_t *b, int L)
{
    float ac = 0;
    const float *x = b->m->lin;
    for (int i = 0; i < BT_FRAMES - L; i++)
        ac += x[i] * x[i + L];
    return ac / b->e0;
}

/* The top of the parabola through three points round a peak, -0.5..0.5. */
static inline float bt_top(float a, float p, float c)
{
    float d = a - 2.0f * p + c;
    if (d >= 0.0f)
        return 0.0f;
    float x = 0.5f * (a - c) / d;
    return x < -0.5f ? -0.5f : x > 0.5f ? 0.5f : x;
}

static inline void bt_pass_start(bt_t *b)
{
    bt_mem *m = b->m;
    float mean = 0, e0 = 0;
    for (int i = 0; i < BT_FRAMES; i++)
        mean += m->odf[i];
    mean /= BT_FRAMES;
    /* each with its neighbours: an onset is one frame wide, and a beat that
     * is not a whole number of them would lose to one that is */
    float last = 0, d = m->odf[b->w] - mean;
    for (int i = 0; i < BT_FRAMES; i++) {
        float next = i < BT_FRAMES - 1 ? m->odf[(b->w + i + 1) % BT_FRAMES] - mean : 0;
        m->lin[i] = 0.25f * last + 0.5f * d + 0.25f * next;
        e0 += m->lin[i] * m->lin[i];
        last = d;
        d = next;
    }
    if (e0 < 1e-9f)
        return;
    b->e0 = e0;
    b->lmin = (int)(250.0f / BT_FRAME_MS);
    b->lmax = (int)(1500.0f / BT_FRAME_MS);
    if (b->lmax > BT_LAGS - 1)
        b->lmax = BT_LAGS - 1;
    b->lag = b->lmin;
}

/* The histogram's zero is the grid: move them together, by whole bins. */
static inline void bt_shift(bt_t *b, int bins)
{
    float *h = b->m->hist, *r = b->m->roll;
    memcpy(r, h, sizeof b->m->hist);
    for (int i = 0; i < BT_BINS; i++)
        h[i] = r[(i + bins + BT_BINS) % BT_BINS];
    b->next_ms += b->period_ms * (float)bins / BT_BINS;
}

static inline float bt_bin(const bt_t *b, int i)
{
    const float *h = b->m->hist;
    float a = 6.2831853f * (float)i / BT_BINS;
    float nearness = 0.5f + 0.5f * (cosf(a) * b->mid_c + sinf(a) * b->mid_s);
    return (h[(i + BT_BINS - 1) % BT_BINS] + 2.0f * h[i % BT_BINS]
            + h[(i + 1) % BT_BINS]) * (0.25f + 0.75f * nearness);
}

/* The middle of everything in the beat. A peak near it counts for more: the
 * loudest one can be a stab that is always a sixteenth ahead of the drums. */
static inline void bt_middle(bt_t *b)
{
    float c = 0, s = 0;
    for (int i = 0; i < BT_BINS; i++) {
        float a = 6.2831853f * (float)i / BT_BINS;
        c += b->m->hist[i] * cosf(a);
        s += b->m->hist[i] * sinf(a);
    }
    float r = sqrtf(c * c + s * s);
    b->mid_c = r > 0 ? c / r : 0;
    b->mid_s = r > 0 ? s / r : 0;
}

static inline int bt_peak(bt_t *b)
{
    bt_middle(b);
    int top = 0;
    for (int i = 1; i < BT_BINS; i++)
        if (bt_bin(b, i) > bt_bin(b, top))
            top = i;
    return top > BT_BINS / 2 ? top - BT_BINS : top;
}

/* One frame's onset strength, `at` being the middle of the frame. */
static inline void bt_note(bt_t *b, float at, float v)
{
    float p = fmodf(at - b->next_ms, b->period_ms) / b->period_ms;
    if (p < 0)
        p += 1.0f;
    b->m->hist[(int)(p * BT_BINS + 0.5f) % BT_BINS] += v;
}

static inline void bt_fit_from(bt_t *b, uint32_t now)
{
    b->ref_ms = b->period_ms;
    b->ref_at = now;
    b->chunks = b->cw = 0;
    b->unlike = b->lost = 0;
    b->fit_ms = 0;
    memset(b->sum, 0, sizeof b->sum);
    memset(b->m->fit, 0, sizeof b->m->fit);
}

/* One frame's onset into the half second being made. */
static inline void bt_fit_note(bt_t *b, uint32_t now, float v)
{
    float p = fmodf((float)(now - b->ref_at) - 0.5f * BT_FRAME_MS, b->ref_ms) / b->ref_ms;
    float c = cosf(6.2831853f * p), s = sinf(6.2831853f * p);
    for (int h = 0; h < 3; h++) {
        b->sum[2 * h] += v * c;
        b->sum[2 * h + 1] += v * s;
        float c2 = c * c - s * s;           /* the angle doubled */
        s = 2.0f * c * s;
        c = c2;
    }
}

/* One tempo tried on everything kept, newest first. */
static inline void bt_fit_try(bt_t *b, int i)
{
    /* a faster song's beats come earlier in ours the later they are, so
     * going back in time they come later: turn them the other way */
    float a = -6.2831853f * BT_STEP * (float)(i - BT_TRIES / 2);
    float dc[3], ds[3], c[3] = {1, 1, 1}, s[3] = {0, 0, 0}, sum[6] = {0};
    for (int h = 0; h < 3; h++) {
        dc[h] = cosf(a * (float)(1 << h));
        ds[h] = sinf(a * (float)(1 << h));
    }
    int span = 0;
    for (int n = 0; n < b->chunks; n++) {
        const float *p = b->m->ph[(b->cw + BT_CHUNKS - 1 - n) % BT_CHUNKS];
        for (int h = 0; h < 3; h++) {
            sum[2 * h] += p[2 * h] * c[h] - p[2 * h + 1] * s[h];
            sum[2 * h + 1] += p[2 * h] * s[h] + p[2 * h + 1] * c[h];
            float c1 = c[h] * dc[h] - s[h] * ds[h];
            s[h] = c[h] * ds[h] + s[h] * dc[h];
            c[h] = c1;
        }
        if (n + 1 == 16 << span) {
            float t = 0;
            for (int h = 0; h < 3; h++)
                t += sqrtf(sum[2 * h] * sum[2 * h] + sum[2 * h + 1] * sum[2 * h + 1]);
            b->m->fit[span++][i] = t;
        }
    }
}

/* What a span says, in beats a chunk off the reference. False if its best is
 * at the end of what was tried, or there is none. */
static inline bool bt_fit_top(const bt_t *b, int k, float *x)
{
    const float *f = b->m->fit[k];
    int top = 0;
    for (int i = 1; i < BT_TRIES; i++)
        if (f[i] > f[top])
            top = i;
    if (f[top] <= 0 || top == 0 || top == BT_TRIES - 1)
        return false;
    *x = BT_STEP * ((float)(top - BT_TRIES / 2) + bt_top(f[top - 1], f[top], f[top + 1]));
    return true;
}

/* Once all are tried: the period that lines up everything kept. The last 16
 * seconds have to say much the same; five seconds of their being faster, or
 * slower, is a tempo that is moving, and it starts again from there. So it
 * does when the tempo has gone further than what is tried. */
static inline void bt_fit_done(bt_t *b, uint32_t now)
{
    int k = BT_SPANS - 1;
    float x, y;
    while (k > 0 && b->chunks < 16 << k)
        k--;
    if (b->chunks < 32)
        return;
    if (!bt_fit_top(b, k, &x)) {
        if (++b->lost >= 5)
            bt_fit_from(b, now);
        return;
    }
    b->lost = 0;
    if (k > 1 && bt_fit_top(b, 1, &y)) {
        if (fabsf(y - x) < BT_MOVED)
            b->unlike = 0;
        else if ((y > x) != (b->unlike > 0))
            b->unlike = y > x ? 1 : -1;
        else
            b->unlike += y > x ? 1 : -1;
        if (b->unlike >= 10 || b->unlike <= -10) {
            b->period_ms = BT_CHUNK_MS / (BT_CHUNK_MS / b->ref_ms + y);
            bt_fit_from(b, now);
            return;
        }
    }
    b->fit_ms = BT_CHUNK_MS / (BT_CHUNK_MS / b->ref_ms + x);
}

/* One frame's onset, for the beat of four it is on, if it is on one. The
 * next grid point is beat number `beats`, counting from none. */
static inline void bt_bar_note(bt_t *b, float at, float v)
{
    float d = (at - b->next_ms) / b->period_ms;
    float k = floorf(d + 0.5f);
    if (fabsf(d - k) < BT_BAR_NEAR)
        b->bar[((int)b->beats + (int)k) & 3] += v;
}

/* Once a beat: which of the four has the most. */
static inline void bt_bar_beat(bt_t *b)
{
    int top = 0;
    for (int i = 1; i < 4; i++)
        if (b->bar[i] > b->bar[top])
            top = i;
    int one = b->one;
    if (top == one || b->bar[top] < BT_BAR_AHEAD * b->bar[one])
        b->bar_rival = 0;
    else if (++b->bar_rival >= BT_BAR_BEATS) {
        b->bar_rival = 0;
        b->one = (uint8_t)(one = top);
    }
    float next = 0;
    for (int i = 0; i < 4; i++)
        if (i != one && b->bar[i] > next)
            next = b->bar[i];
    b->bar_conf = b->bar[one] > next ? (b->bar[one] - next) / b->bar[one] : 0.0f;
}

/* A new tempo: a new grid, from what is in the window. */
static inline void bt_new_grid(bt_t *b, uint32_t now)
{
    memset(b->m->hist, 0, sizeof b->m->hist);
    memset(b->bar, 0, sizeof b->bar);
    b->bar_rival = 0;
    b->bar_conf = 0;
    b->jump = 0;
    b->next_ms = (float)now + b->period_ms;
    float mean = 0;
    for (int i = 0; i < BT_FRAMES; i++)
        mean += b->m->beat[i] / BT_FRAMES;
    for (int i = 0; i < BT_FRAMES; i++) {
        float v = b->m->beat[(b->w + i) % BT_FRAMES] - mean;
        if (v > 0)
            bt_note(b, (float)now - ((float)(BT_FRAMES - 1 - i) + 0.5f) * BT_FRAME_MS,
                    v / (b->odf_mean + 0.02f));
    }
    bt_shift(b, bt_peak(b));
    bt_fit_from(b, now);
    while (b->next_ms <= (float)now)
        b->next_ms += b->period_ms;
}

/* ...and keeping the one there is on the peak, a bin at a time. */
static inline void bt_keep_grid(bt_t *b, bool fitted)
{
    int top = bt_peak(b);
    float here = 0;
    for (int d = -4; d <= 4; d++) {
        float v = bt_bin(b, d + BT_BINS);
        if (v > here)
            here = v;
    }
    if (top >= -4 && top <= 4) {
        b->jump = 0;
        if (top) {
            /* a grid that has to be moved is running fast or slow */
            uint32_t now = amy_sysclock();
            float ran = (float)(now - b->shift_ms);
            float by = 0.3f * (b->period_ms / BT_BINS) / (ran > 1000.0f ? ran : 1000.0f);
            if (by > 0.0005f)
                by = 0.0005f;
            b->shift_ms = now;
            if (!fitted)
                b->period_ms *= 1.0f + (top > 0 ? by : -by);
            bt_shift(b, top > 0 ? 1 : -1);
        }
    } else if (bt_bin(b, top + BT_BINS) < 1.3f * here) {
        b->jump = 0;
    } else if (++b->jump >= BT_JUMP) {
        b->jump = 0;
        bt_shift(b, top);
    }
}

static inline void bt_pass_end(bt_t *b, uint32_t now)
{
    const float *ac = b->m->ac;
    float best = 0;
    int l = 0;
    for (int L = b->lmin; L <= b->lmax; L++) {
        /* the prior: a gaussian in log-BPM about 120, an octave wide */
        float bpm = 60000.0f / (L * BT_FRAME_MS);
        float x = logf(bpm / 120.0f) / logf(2.0f);
        float score = ac[L] * expf(-0.5f * x * x);
        if (score > best) { best = score; l = L; }
    }
    if (l == 0 || ac[l] < 0.05f)
        return;
    float lag = (float)l;
    if (l > b->lmin && l < b->lmax)
        lag += bt_top(ac[l - 1], ac[l], ac[l + 1]);
    /* the same peak two beats on, and four: twice and four times as
     * exact, while there is enough of the window left to see it in */
    for (int k = 2; k <= 4; k *= 2) {
        int c = (int)(lag * k + 0.5f);
        if (c + 3 > BT_FRAMES * 2 / 3)
            break;
        float v[7], top = 0;
        int at = 0;
        for (int i = 0; i < 7; i++) {
            v[i] = bt_corr(b, c - 3 + i);
            if (v[i] > top) { top = v[i]; at = i; }
        }
        if (at == 0 || at == 6 || top < 0.3f * ac[l])
            break;
        lag = (c - 3 + at + bt_top(v[at - 1], v[at], v[at + 1])) / k;
    }
    float period = lag * BT_FRAME_MS;
    float conf = b->m->ac[l];
    float fit = b->fit_ms;
    if (b->period_ms > 0 && fabsf(period - b->period_ms) < 0.05f * b->period_ms) {
        /* agrees: settle, and the more slowly the longer it has */
        float k = b->agreed < 4 ? 0.3f : b->agreed < 20 ? 0.1f : 0.03f;
        /* ...and by how sure it is: a quiet stretch has a guess to make
         * too, and seconds of them would bend a tempo known for minutes */
        float w = conf / 0.5f;
        if (b->agreed >= 4 && w < 1.0f)
            k *= w * w * w;
        /* Sure readings, all to one side: it is ours that is wrong. */
        float dev = period / b->period_ms - 1.0f;
        if (conf < 0.4f || fabsf(dev) < (fit > 0 ? 0.012f : 0.004f))
            b->off = 0;
        else if ((dev > 0) != (b->off > 0))
            b->off = dev > 0 ? 1 : -1;
        else
            b->off += dev > 0 ? 1 : -1;
        if (b->off >= 5 || b->off <= -5) {
            if (fit > 0) {              /* the song has changed: fit it anew */
                b->period_ms = period;
                bt_new_grid(b, now);
                fit = 0;
            }
            k = 0.5f;
            b->agreed = 4;
            b->off = 0;
        }
        if (fit > 0)
            b->period_ms += 0.3f * (fit - b->period_ms);
        else
            b->period_ms += k * (period - b->period_ms);
        if (b->agreed < 20)
            b->agreed++;
        b->rival = 0;
        bt_keep_grid(b, fit > 0);
    } else {
        if (b->rival && fabsf(period - b->rival_ms) < 0.05f * b->rival_ms)
            b->rival++;
        else
            b->rival = 1;
        b->rival_ms = period;
        /* nothing yet, or hardly: take it. Otherwise it has to last, and
         * longer when it is not sure of itself. */
        int last = b->agreed < 4 ? 2 : conf > 0.3f ? 6 : 20;
        /* twice as fast, or half, or by threes, is the same song with other
         * drums in */
        float times = b->period_ms > 0 ? period / b->period_ms : 1.0f;
        if (b->agreed >= 20 && (fabsf(times - 2.0f) < 0.06f || fabsf(times - 0.5f) < 0.015f
                                || fabsf(times - 1.5f) < 0.045f || fabsf(times - 0.6667f) < 0.02f))
            last = 120;
        if (b->period_ms > 0 && b->rival < last) {
            if (fit > 0) {
                b->period_ms += 0.3f * (fit - b->period_ms);
                b->bpm = 60000.0f / b->period_ms;
            }
            bt_keep_grid(b, fit > 0);
            return;
        }
        b->period_ms = period;
        b->agreed = b->rival = 0;
        bt_new_grid(b, now);
    }
    b->conf = conf;
    b->bpm = 60000.0f / b->period_ms;
}

/* One block, bt_hear()d a sample at a time, left and right together. */
static inline void bt_block(bt_t *b, const bt_sum *s)
{
    uint32_t now = amy_sysclock();
    /* signed: the other thread may have stamped it a moment after our now */
    if ((int32_t)(now - b->asked_ms) > BT_IDLE_MS) {
        b->on = false;
        return;
    }
    b->acc.all += s->all;
    b->acc.top += s->top;
    b->acc.low += s->low;
    if (++b->blk >= BT_FRAME_BLOCKS) {
        /* a frame is complete */
        float n = 1.0f / (float)(BT_FRAME_BLOCKS * AMY_BLOCK_SIZE);
        float rms = sqrtf(b->acc.all * n);
        float is[3] = {logf(rms + 0.003f), logf(sqrtf(b->acc.top * n) + 0.001f),
                       logf(sqrtf(b->acc.low * n) + 0.003f)};
        memset(&b->acc, 0, sizeof b->acc);
        b->blk = 0;
        b->level = rms;
        /* how much louder, not how many more: a hat under a guitar is an
         * onset in the treble and nothing at all in the whole */
        float up[3];
        for (int i = 0; i < 3; i++) {
            up[i] = is[i] > b->prev[i] ? is[i] - b->prev[i] : 0;
            b->prev[i] = is[i];
        }
        float odf = up[0] + up[1];
        b->m->odf[b->w] = odf;
        b->m->beat[b->w] = odf + BT_BASS * up[2];
        b->w = (b->w + 1) % BT_FRAMES;
        b->frames++;
        b->odf_mean = 0.98f * b->odf_mean + 0.02f * odf;
        /* an onset: a rise well above the running mean, and not on the
         * heels of the last one */
        if (odf > 3.0f * b->odf_mean && odf > 0.1f && now - b->last_onset_ms > 100) {
            b->last_onset_ms = now;
            b->onsets++;
        }
        if (b->period_ms > 0) {
            float keep = 1.0f - BT_FRAME_MS / (1000.0f * BT_MEMORY_S);
            for (int i = 0; i < BT_BINS; i++)
                b->m->hist[i] *= keep;
            float keep4 = 1.0f - BT_FRAME_MS / (1000.0f * BT_BAR_S);
            for (int i = 0; i < 4; i++)
                b->bar[i] *= keep4;
            /* against the running mean, or the loud bars are all it knows */
            if (b->odf_mean > 1e-6f) {
                float v = 1.0f / (b->odf_mean + 0.02f);
                /* the bass says which of them is the beat: a hat between
                 * two kicks is as sharp as they are */
                bt_note(b, (float)now - 0.5f * BT_FRAME_MS, v * (odf + BT_BASS * up[2]));
                bt_fit_note(b, now, v * odf);
                bt_bar_note(b, (float)now - 0.5f * BT_FRAME_MS, v * (odf + 2.0f * up[2]));
            }
            if (b->frames % BT_TEMPO_EVERY == 0) {
                memcpy(b->m->ph[b->cw], b->sum, sizeof b->sum);
                memset(b->sum, 0, sizeof b->sum);
                b->cw = (b->cw + 1) % BT_CHUNKS;
                if (b->chunks < BT_CHUNKS)
                    b->chunks++;
            }
            bt_fit_try(b, (int)(b->frames % BT_TRIES));
            if (b->frames % BT_TRIES == BT_TRIES - 1)
                bt_fit_done(b, now);
        }
        if (b->frames % BT_TEMPO_EVERY == 0)
            bt_pass_start(b);
        for (int i = 0; i < BT_LAGS_A_FRAME && b->lag <= b->lmax; i++) {
            b->m->ac[b->lag] = bt_corr(b, b->lag);
            if (b->lag++ == b->lmax)
                bt_pass_end(b, now);
        }
        /* four quiet seconds: the tempo is stale, the grid stops */
        if (b->period_ms > 0 && now - b->last_onset_ms > 4000) {
            b->period_ms = 0; b->next_ms = 0; b->bpm = 0; b->conf = 0;
            b->bar_conf = 0;
        }
    }
    if (b->period_ms > 0 && b->next_ms > 0 && (float)now >= b->next_ms) {
        b->beats++;
        bt_bar_beat(b);
        b->last_beat_ms = (uint32_t)b->next_ms;
        b->next_ms += b->period_ms;
        /* a grid that fell far behind (a stall) re-anchors rather
         * than firing a burst to catch up */
        if ((float)now - b->next_ms > b->period_ms)
            b->next_ms = (float)now + b->period_ms;
    }
}

/* From Python: start it or keep it going, and -> (beats, bpm, confidence,
 * last_beat_ms, next_beat_ms, onsets, level, now_ms), in amy's own
 * milliseconds so next_beat_ms - now_ms is the lead an app has. */
static inline mp_obj_t bt_ask(bt_t *b)
{
    b->asked_ms = amy_sysclock();
    if (!b->on) {
        if (b->m == NULL)
            b->m = tulip_ext_calloc(sizeof *b->m);
        if (b->m == NULL)
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the beat tracker"));
        bt_reset(b);              /* off, so the audio thread is not in it */
        __sync_synchronize();
        b->on = true;
    }
    mp_obj_t t[8] = {
        mp_obj_new_int_from_uint(b->beats),
        mp_obj_new_float((mp_float_t)b->bpm),
        mp_obj_new_float((mp_float_t)b->conf),
        mp_obj_new_int_from_uint(b->last_beat_ms),
        mp_obj_new_int_from_uint((uint32_t)b->next_ms),
        mp_obj_new_int_from_uint(b->onsets),
        mp_obj_new_float((mp_float_t)b->level),
        mp_obj_new_int_from_uint(amy_sysclock()),
    };
    return mp_obj_new_tuple(8, t);
}

/* -> (one, confidence, sums). The beat bt_ask() gives next_ms for is number
 * `beats`, and it is the first of a bar when (beats - one) % 4 is 0.
 * Confidence is how far ahead of the next best that beat is, 0..1: under a
 * tenth or so it is no better than a guess. Sums is what it goes by: what
 * each beat of four has had lately, beat number n's being sums[n % 4]. Does
 * not keep the tracker going; bt_ask() does. */
static inline mp_obj_t bt_bar(const bt_t *b)
{
    mp_obj_t s[4];
    for (int i = 0; i < 4; i++)
        s[i] = mp_obj_new_float((mp_float_t)b->bar[i]);
    mp_obj_t t[3] = {
        mp_obj_new_int(b->one),
        mp_obj_new_float((mp_float_t)(b->period_ms > 0 ? b->bar_conf : 0.0f)),
        mp_obj_new_tuple(4, s),
    };
    return mp_obj_new_tuple(3, t);
}

#endif /* TULIP_BEAT_TRACK_H */
