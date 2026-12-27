/* A beat tracker, as many as are wanted: c_amy.beat() has one on the audio
 * input (audio_tap.h) and c_bus.beat() one per tapped app (bus_tap.c).
 *
 * The caller adds up the squares of a block's samples, 1.0 being full
 * scale, and hands them to bt_block() on the audio thread, once a block.
 * Three stages:
 *
 *   ONSETS   blocks are summed into ~9 ms FRAMES (441 samples' worth);
 *            each frame's RMS against the last gives a half-wave
 *            rectified onset strength (the ODF), and an onset is an ODF
 *            value well above its own running mean, at least 100 ms
 *            after the previous one.
 *   TEMPO    every ~half second the last ~5.6 s of ODF is autocorrelated
 *            over lags from 250 ms to 1.5 s (40-240 BPM), each lag's
 *            score weighted by a prior centred on 120 BPM an octave
 *            wide, and the best lag is the period -- measured again over
 *            several beats, since a frame is 2% of one -- blended into the
 *            standing one when it agrees within a tenth, replacing it
 *            when it is more confident. A FEW LAGS A FRAME, over a copy
 *            of the ODF: all of them at once is longer than a block.
 *   PHASE    a beat grid at that period. Where it sits is found with
 *            the tempo: the ODF added up a beat apart, for each place in
 *            the beat, and the strongest place is the beat -- the kick
 *            and not the hats between, which an anchor on whatever came
 *            first got wrong half the time. In between, an onset within
 *            an eighth of a grid point NUDGES it.
 *            Beats are emitted from the GRID, not from onsets, so a
 *            light keeps time through a quiet bar and a drum scheduled
 *            for the next grid point lands ahead of the transient.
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

typedef struct {
    float odf[BT_FRAMES];                    /* the ring */
    float lin[BT_FRAMES];                    /* ...oldest first, mean off */
    float ac[BT_LAGS];
} bt_mem;

typedef struct {
    bt_mem *m;                               /* made at the first ask */
    volatile bool     on;
    volatile uint32_t asked_ms;              /* amy_sysclock() at the last ask */
    uint16_t w;                              /* next ODF slot */
    float    acc;                            /* sum of squares this frame */
    uint8_t  blk;                            /* blocks into this frame */
    float    rms_prev, odf_mean;
    uint32_t frames;
    int      lag, lmin, lmax;                /* the pass; lag > lmax, none */
    float    e0;
    uint32_t pass_ms;                        /* when the copy was taken */
    uint8_t  moved;                          /* passes that put the beat elsewhere */
    uint32_t last_onset_ms;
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
    for (int i = 0; i < BT_FRAMES; i++) {
        float d = m->odf[(b->w + i) % BT_FRAMES] - mean;
        m->lin[i] = d;
        e0 += d * d;
    }
    if (e0 < 1e-9f)
        return;
    b->e0 = e0;
    b->pass_ms = amy_sysclock();
    b->lmin = (int)(250.0f / BT_FRAME_MS);
    b->lmax = (int)(1500.0f / BT_FRAME_MS);
    if (b->lmax > BT_LAGS - 1)
        b->lmax = BT_LAGS - 1;
    b->lag = b->lmin;
}

/* Where in the beat the beat is, and the grid put there. */
static inline void bt_phase(bt_t *b, uint32_t now)
{
    const float *x = b->m->lin;
    float *sum = b->m->ac;                   /* finished with */
    float per = b->period_ms / BT_FRAME_MS;
    int n = (int)per, top = 0;
    for (int p = 0; p < n; p++) {
        float s = 0, w = 1.0f;
        for (float at = (float)(BT_FRAMES - 2 - p); at >= 0; at -= per) {
            int i = (int)at;
            float f = at - (float)i;
            s += w * (x[i] * (1.0f - f) + x[i + 1] * f);
            w *= 0.93f;                      /* the latest bars count most */
        }
        sum[p] = s;
        if (s > sum[top])
            top = p;
    }
    float p = (float)top + bt_top(sum[(top + n - 1) % n], sum[top], sum[(top + 1) % n]);
    /* an onset is in its frame somewhere: the middle, on average */
    float beat = (float)b->pass_ms - (p + 1.5f) * BT_FRAME_MS;
    if (b->next_ms > 0) {
        float err = fmodf(beat - b->next_ms, b->period_ms);
        if (err > b->period_ms / 2) err -= b->period_ms;
        if (err < -b->period_ms / 2) err += b->period_ms;
        if (fabsf(err) < 0.15f * b->period_ms) {
            b->next_ms += 0.5f * err;
            b->moved = 0;
            return;
        }
        /* Somewhere else -- but only for a place clearly stronger than
         * this one, or a song with a kick on every half would have it
         * going back and forth. Twice, since once may be a fill. */
        int q = ((int)((p * BT_FRAME_MS + err) / BT_FRAME_MS + 0.5f) % n + n) % n;
        float here = sum[q];
        for (int d = -2; d <= 2; d++) {
            float v = sum[(q + d + n) % n];
            if (v > here)
                here = v;
        }
        if (sum[top] < 1.3f * here) {
            b->moved = 0;
            return;
        }
        if (++b->moved < 2)
            return;
    }
    b->moved = 0;
    while (beat <= (float)now)
        beat += b->period_ms;
    b->next_ms = beat;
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
    if (b->period_ms > 0 && fabsf(period - b->period_ms) < 0.1f * b->period_ms)
        b->period_ms = 0.7f * b->period_ms + 0.3f * period;    /* agrees: settle */
    else if (b->period_ms == 0 || ac[l] > b->conf)
        b->period_ms = period;                                 /* new, or surer */
    b->conf = ac[l];
    b->bpm = 60000.0f / b->period_ms;
    bt_phase(b, now);
}

/* `sum` is the squares of the block's AMY_BLOCK_SIZE * AMY_NCHANS samples. */
static inline void bt_block(bt_t *b, float sum)
{
    uint32_t now = amy_sysclock();
    /* signed: the other thread may have stamped it a moment after our now */
    if ((int32_t)(now - b->asked_ms) > BT_IDLE_MS) {
        b->on = false;
        return;
    }
    b->acc += sum;
    if (++b->blk >= BT_FRAME_BLOCKS) {
        /* a frame is complete */
        float rms = sqrtf(b->acc / (float)(BT_FRAME_BLOCKS * AMY_BLOCK_SIZE * AMY_NCHANS));
        b->acc = 0; b->blk = 0;
        b->level = rms;
        float odf = rms - b->rms_prev;
        if (odf < 0) odf = 0;
        b->rms_prev = rms;
        b->m->odf[b->w] = odf;
        b->w = (b->w + 1) % BT_FRAMES;
        b->frames++;
        b->odf_mean = 0.98f * b->odf_mean + 0.02f * odf;
        /* an onset: a rise well above the running mean, and not on the
         * heels of the last one */
        if (odf > 3.0f * b->odf_mean && odf > 0.004f && now - b->last_onset_ms > 100) {
            b->last_onset_ms = now;
            b->onsets++;
            if (b->period_ms > 0 && b->next_ms > 0) {
                /* nudge the grid toward an onset near a grid point */
                float err = (float)now - 0.5f * BT_FRAME_MS - b->next_ms;
                while (err > b->period_ms / 2) err -= b->period_ms;
                while (err < -b->period_ms / 2) err += b->period_ms;
                if (fabsf(err) < 0.125f * b->period_ms)
                    b->next_ms += 0.2f * err;
            }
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
        }
    }
    if (b->period_ms > 0 && b->next_ms > 0 && (float)now >= b->next_ms) {
        b->beats++;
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

#endif /* TULIP_BEAT_TRACK_H */
