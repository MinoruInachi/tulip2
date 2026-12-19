/* A tap on AMY's OUTPUT: the last rendered block, its running peaks, and
 * an FFT of it — c_amy.scope() / levels() / spectrum().
 *
 * ONE copy, included by all three drivers, for midi_q.h's reason: two
 * pieces of code that agree only by accident are the shape of bug this
 * repo has already paid for.
 *
 * WHERE THE SAMPLES COME FROM. amy keeps `amy_out_block`, a pointer to
 * the int16 interleaved block it last filled (AMY_BLOCK_SIZE * 2 of
 * them, 256*2 here). Reading it is a memcpy of 1 KB and needs no
 * cooperation from the render path at all.
 *
 * THE HOOK IS THE OTHER HALF, and it is only for the PEAKS.
 * `amy_external_block_done_hook` fires once per rendered block — 172
 * times a second at 44.1 kHz — while a frame loop looks 60 times a
 * second, so a UI that only sampled at frame rate would miss two blocks
 * in three and with them the transient that made the waveform
 * interesting. The hook accumulates a peak per channel between reads;
 * `levels()` takes it and resets. Everything else (the trace, the
 * spectrum) is a snapshot and does not care.
 *
 * NOTHING HERE MAY TOUCH THE VM. The hook runs on the audio thread — a
 * FreeRTOS task on the P4, miniaudio's callback on the desktop — and
 * MicroPython is not reentrant. It does arithmetic on a static buffer
 * and returns, which is the same bargain midi_q.h makes.
 *
 * ...and on WEB it never runs: amy's __EMSCRIPTEN__ branch calls a JS
 * hook instead of this one. So every accessor REFRESHES from
 * amy_out_block itself, and the hook is a bonus that improves the peaks
 * where it exists rather than a thing the tap depends on.
 */
#ifndef TULIP_AUDIO_TAP_H
#define TULIP_AUDIO_TAP_H

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "amy.h"
#include "lazy_mem.h"
#include "py/obj.h"
#include "py/runtime.h"

/* THE TAP IS A 256-SAMPLE WINDOW, NOT A BLOCK. It used to be one block
 * (`TAP_N (AMY_BLOCK_SIZE)`), which was the same number right up until
 * the block went to 128 (BLOCK_SIZE_BITS=7, the build): a scope with
 * half the points, a 64-bin spectrum with twice the bin width, and
 * audioview asking scope(256) and drawing 128 answers across half its
 * pane. The window is the display's number -- 5.8 ms is what a trace
 * reads as, 128 bins is what 64 columns average down from -- so it is
 * fixed here and the block slides through it: the newest block lands at
 * the end and the rest shifts up (a kilobyte memmove per block, on the
 * audio thread, beside the 512 compares already there). A block bigger
 * than the window is refused at compile time rather than truncated. */
#define TAP_N 256                       /* samples per channel in the window */
#if AMY_BLOCK_SIZE > TAP_N || (TAP_N % AMY_BLOCK_SIZE) != 0
#error "audio_tap: the tap window must be a whole number of AMY blocks"
#endif
#define TAP_KEEP ((TAP_N - AMY_BLOCK_SIZE) * AMY_NCHANS) /* int16s that survive a grab */

static int16_t tap_buf[TAP_N * AMY_NCHANS];
static uint32_t tap_grab_ms;            /* amy_sysclock() at the last grab */
/* WHICH BLOCK we look at: 0 = what amy rendered, 1 = what came IN.
 * amy keeps both — amy_out_block is the mix on its way to the DAC,
 * amy_in_block is the ADC's, where the build has audio in at all. The
 * views do not change; only the bytes under them do, which is the point
 * of a switch rather than a second app. */
static volatile uint8_t tap_src;
static volatile uint32_t tap_peak[2];   /* since the last levels() call */
static volatile uint32_t tap_blocks;    /* hook-seen blocks; diagnostics */
static volatile bool tap_hooked;        /* has the hook ever fired? */
static void (*tap_prev_hook)(void);

/* Append the block amy last filled to the window, and fold its peaks in.
 * Cheap enough to call from either side: a memmove, a block's memcpy
 * and one compare per sample of the block. */
static void tap_grab(void)
{
    const int16_t *src = tap_src ? amy_in_block : amy_out_block;
    if (src == NULL)
        return;
    int16_t *tail = tap_buf + TAP_KEEP;
    if (TAP_KEEP)
        memmove(tap_buf, tap_buf + AMY_BLOCK_SIZE * AMY_NCHANS,
                TAP_KEEP * sizeof(int16_t));
    memcpy(tail, src, AMY_BLOCK_SIZE * AMY_NCHANS * sizeof(int16_t));
    tap_grab_ms = amy_sysclock();
    uint32_t pl = 0, pr = 0;
    for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
        int32_t l = tail[i * 2], r = tail[i * 2 + 1];
        if (l < 0) l = -l;
        if (r < 0) r = -r;
        if ((uint32_t)l > pl) pl = (uint32_t)l;
        if ((uint32_t)r > pr) pr = (uint32_t)r;
    }
    if (pl > tap_peak[0]) tap_peak[0] = pl;
    if (pr > tap_peak[1]) tap_peak[1] = pr;
    tap_blocks++;
}

/* ---- a beat tracker on the INPUT --------------------------------------
 *
 * Runs on the audio thread, once per block, over amy_in_block -- the
 * ADC's samples on a board with one, the computer's USB playback on a
 * board without (usb_gadget.c), the microphone on a desktop. Written to
 * show what a 64-sample block buys: an onset lands in the tracker
 * 1.45 ms after it lands in the input, and the beat clock below is
 * what an app flashes a light and schedules a drum from.
 *
 * Three stages, all cheap enough for the audio thread:
 *
 *   ONSETS   blocks are summed into ~9 ms FRAMES (441 samples' worth);
 *            each frame's RMS against the last gives a half-wave
 *            rectified onset strength (the ODF), and an onset is an ODF
 *            value well above its own running mean, at least 100 ms
 *            after the previous one.
 *   TEMPO    every ~half second the last ~5.6 s of ODF is autocorrelated
 *            over lags from 250 ms to 1.5 s (40-240 BPM), each lag's
 *            score weighted by a prior centred on 120 BPM an octave
 *            wide, and the best lag is the period -- blended into the
 *            standing one when it agrees within a tenth, replacing it
 *            when it is more confident.
 *   PHASE    a beat grid at that period, anchored on an onset and
 *            NUDGED by each onset that lands within a quarter period
 *            of a grid point (a phase-locked loop with a gain of 0.4).
 *            Beats are emitted from the GRID, not from onsets, so the
 *            light keeps time through a quiet bar and a drum scheduled
 *            for the next grid point lands ahead of the transient.
 *
 * bt_next_ms is that next grid point in amy's own clock (amy_sysclock,
 * milliseconds), so an app converts it to sequencer ticks and writes
 * the drum there. Confidence is the autocorrelation peak against the
 * lag-0 energy; it decays to nothing after four seconds without an
 * onset, which is also when the grid stops.
 *
 * IT RUNS WHILE SOMEBODY IS ASKING. c_amy.beat() starts it and every call
 * keeps it going; BT_IDLE_MS without one stops it, from the audio thread.
 * It used to analyse every block from boot for the one app that reads it. */
#define BT_IDLE_MS       3000
#define BT_FRAME_BLOCKS  ((441 / AMY_BLOCK_SIZE) > 0 ? (441 / AMY_BLOCK_SIZE) : 1)
#define BT_FRAME_MS      ((float)(BT_FRAME_BLOCKS * AMY_BLOCK_SIZE) / (AMY_SAMPLE_RATE / 1000.0f))
#define BT_FRAMES        640                 /* ~5.6 s of ODF at 8.7 ms */
#define BT_TEMPO_EVERY   64                  /* frames between tempo passes */

static float   *bt_odf;                      /* BT_FRAMES, at the first beat() */
static volatile bool     bt_on;
static volatile uint32_t bt_asked_ms;        /* amy_sysclock() at the last beat() */
static uint16_t bt_w;                        /* next ODF slot */
static float    bt_acc;                      /* sum of squares this frame */
static uint8_t  bt_blk;                      /* blocks into this frame */
static float    bt_rms_prev, bt_odf_mean;
static uint32_t bt_frames;
static uint32_t bt_last_onset_ms;
static float    bt_period_ms;                /* 0 = no tempo yet */
static float    bt_next_ms;                  /* the next grid point */
static volatile uint32_t bt_onsets, bt_beats;
static volatile float bt_bpm, bt_conf, bt_level;
static volatile uint32_t bt_last_beat_ms;

static void bt_reset(void)
{
    if (bt_odf)
        memset(bt_odf, 0, BT_FRAMES * sizeof *bt_odf);
    bt_w = 0; bt_acc = 0; bt_blk = 0; bt_rms_prev = 0; bt_odf_mean = 0;
    bt_frames = 0; bt_last_onset_ms = 0; bt_period_ms = 0; bt_next_ms = 0;
    bt_onsets = bt_beats = 0; bt_bpm = bt_conf = bt_level = 0; bt_last_beat_ms = 0;
}

static void bt_tempo(void)
{
    /* mean-removed autocorrelation of the ODF ring over the tempo lags */
    float mean = 0;
    for (int i = 0; i < BT_FRAMES; i++) mean += bt_odf[i];
    mean /= BT_FRAMES;
    float e0 = 0;
    for (int i = 0; i < BT_FRAMES; i++) {
        float d = bt_odf[i] - mean;
        e0 += d * d;
    }
    if (e0 < 1e-9f)
        return;
    int lmin = (int)(250.0f / BT_FRAME_MS), lmax = (int)(1500.0f / BT_FRAME_MS);
    if (lmax > BT_FRAMES / 2) lmax = BT_FRAMES / 2;
    float best = 0, best_ac = 0;
    int best_l = 0;
    for (int L = lmin; L <= lmax; L++) {
        float ac = 0;
        for (int i = 0; i < BT_FRAMES - L; i++)
            ac += (bt_odf[i] - mean) * (bt_odf[(i + L) % BT_FRAMES] - mean);
        ac /= e0;
        /* the prior: a gaussian in log-BPM about 120, an octave wide */
        float bpm = 60000.0f / (L * BT_FRAME_MS);
        float x = logf(bpm / 120.0f) / logf(2.0f);
        float score = ac * expf(-0.5f * x * x);
        if (score > best) { best = score; best_l = L; best_ac = ac; }
    }
    if (best_l == 0 || best_ac < 0.05f)
        return;
    float period = best_l * BT_FRAME_MS;
    if (bt_period_ms > 0 && fabsf(period - bt_period_ms) < 0.1f * bt_period_ms)
        bt_period_ms = 0.7f * bt_period_ms + 0.3f * period;   /* agrees: settle */
    else if (bt_period_ms == 0 || best_ac > bt_conf)
        bt_period_ms = period;                                 /* new, or surer */
    bt_conf = best_ac;
    bt_bpm = 60000.0f / bt_period_ms;
}

static void bt_block(void)
{
    if (!bt_on || amy_in_block == NULL)
        return;
    /* signed: the other thread may have stamped it a moment after our now */
    if ((int32_t)(amy_sysclock() - bt_asked_ms) > BT_IDLE_MS) {
        bt_on = false;
        return;
    }
    const int16_t *in = amy_in_block;
    float acc = 0;
    for (int i = 0; i < AMY_BLOCK_SIZE * AMY_NCHANS; i++) {
        float v = (float)in[i] * (1.0f / 32768.0f);
        acc += v * v;
    }
    bt_acc += acc;
    if (++bt_blk < BT_FRAME_BLOCKS)
        goto grid;
    /* a frame is complete */
    float rms = sqrtf(bt_acc / (float)(BT_FRAME_BLOCKS * AMY_BLOCK_SIZE * AMY_NCHANS));
    bt_acc = 0; bt_blk = 0;
    bt_level = rms;
    float odf = rms - bt_rms_prev;
    if (odf < 0) odf = 0;
    bt_rms_prev = rms;
    bt_odf[bt_w] = odf;
    bt_w = (bt_w + 1) % BT_FRAMES;
    bt_frames++;
    bt_odf_mean = 0.98f * bt_odf_mean + 0.02f * odf;
    uint32_t now = amy_sysclock();
    /* an onset: a rise well above the running mean, and not on the heels
     * of the last one */
    if (odf > 3.0f * bt_odf_mean && odf > 0.004f && now - bt_last_onset_ms > 100) {
        bt_last_onset_ms = now;
        bt_onsets++;
        if (bt_period_ms > 0) {
            if (bt_next_ms == 0) {
                bt_next_ms = (float)now + bt_period_ms;     /* anchor the grid */
            } else {
                /* nudge the grid toward an onset near a grid point */
                float err = (float)now - bt_next_ms;
                while (err > bt_period_ms / 2) err -= bt_period_ms;
                while (err < -bt_period_ms / 2) err += bt_period_ms;
                if (fabsf(err) < 0.25f * bt_period_ms)
                    bt_next_ms += 0.4f * err;
            }
        }
    }
    if (bt_frames % BT_TEMPO_EVERY == 0)
        bt_tempo();
    /* four quiet seconds: the tempo is stale, the grid stops */
    if (bt_period_ms > 0 && now - bt_last_onset_ms > 4000) {
        bt_period_ms = 0; bt_next_ms = 0; bt_bpm = 0; bt_conf = 0;
    }
grid:
    if (bt_period_ms > 0 && bt_next_ms > 0) {
        uint32_t now2 = amy_sysclock();
        if ((float)now2 >= bt_next_ms) {
            bt_beats++;
            bt_last_beat_ms = (uint32_t)bt_next_ms;
            bt_next_ms += bt_period_ms;
            /* a grid that fell far behind (a stall) re-anchors rather
             * than firing a burst to catch up */
            if ((float)now2 - bt_next_ms > bt_period_ms)
                bt_next_ms = (float)now2 + bt_period_ms;
        }
    }
}

static void tap_block_done(void)
{
    tap_hooked = true;
    tap_grab();
    bt_block();
    if (tap_prev_hook)
        tap_prev_hook();
}

/* Refresh only where the hook is NOT feeding us. On the device and the
 * desktop the block was already copied when it was rendered, at most one
 * block ago; grabbing it again per accessor was measured at 2.17 ms a
 * call ON THE PANEL — copying a kilobyte out of PSRAM and walking it,
 * three times a frame, for data that was already here. On web the hook
 * never fires, so there it still has to -- ONCE PER BLOCK: now that a
 * grab APPENDS, three accessors in one frame would otherwise stack the
 * same block three times into the window, and amy's clock is the one
 * thing that says whether a new block exists. It advances 2-3 ms a
 * block at 44100/128, so equal means "the same block". */
static void tap_refresh(void)
{
    if (!tap_hooked && (tap_blocks == 0 || amy_sysclock() != tap_grab_ms))
        tap_grab();
}

/* ---- the overload failsafe, reported --------------------------------
 *
 * amy's CPU-overload failsafe (api.c, a smoothed render load at or
 * above 0.98 for 250 ms) frees every oscillator, forgets every
 * instrument, clears every bus and wipes the sequencer, then plays a
 * descending doot -- and until this, that was ALL anybody was told:
 * the line goes to stderr, which on the board is the serial port. Every
 * app's Seq still remembered its pattern and every Synth its patch,
 * playing into a synth that no longer held either. The hook runs on the
 * RENDER thread, so it counts and returns; synth.overload_poll() reads
 * the count from the host tick and rebuilds everything the registry
 * knows. Chained, like the block-done hook, since a slot amy owns may
 * already be spoken for. */
static volatile uint32_t tap_overloads;         /* trips since boot */
static volatile float    tap_overload_load;     /* the load that tripped the last one */
static void (*tap_prev_overload)(float);

static void tap_overload(float load)
{
    tap_overload_load = load;
    tap_overloads++;
    if (tap_prev_overload)
        tap_prev_overload(load);
}

/* Called from the driver's start(), AFTER amy_start() — amy's own
 * startup overwrites hook slots, which midi_q.h documents at length. */
static void audio_tap_install(void)
{
    if (amy_global.config.amy_external_overload_hook != tap_overload) {
        tap_prev_overload = amy_global.config.amy_external_overload_hook;
        amy_global.config.amy_external_overload_hook = tap_overload;
    }
    if (amy_global.config.amy_external_block_done_hook == tap_block_done)
        return;
    tap_prev_hook = amy_global.config.amy_external_block_done_hook;
    amy_global.config.amy_external_block_done_hook = tap_block_done;
}

/* ---- a scope trace, drawn here ----------------------------------------
 *
 * c_amy.scope_draw(img, ch, gain, fg, bg, grid) -> the window's peak
 *
 * One channel of the window across an RGB565 image, as one vertical run
 * of pixels per column, erasing the trace it drew there last time.
 * surfer's img.lines() is a polygon rasterizer and its cost goes with
 * how often the trace crosses a row: a quiet sine is 26 ms on the P4 and
 * a full-scale one that moves is half a SECOND, which made audioview 1.2
 * s a frame the first time music went into it (2026-12-10). This is a
 * few thousand pixels whatever the signal. `gain` is pixels per full
 * scale; the peak is 0..32768. The caller damages whatever shows it. */
/* the widest screen any target has (the 8.8" strip): the Tab5's 1280
 * stopped its trace at 1024. 2 x 2 x 1920 x 2 bytes, 15 KB, at first use. */
#define SCOPE_W 1920
static uint16_t (*scope_lo)[SCOPE_W], (*scope_hi)[SCOPE_W];   /* [2], at first use */

static mp_obj_t c_amy_scope_draw(size_t n_args, const mp_obj_t *args)
{
    (void)n_args;
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_WRITE);
    int w = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_w));
    int h = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_h));
    int stride = mp_obj_get_int(mp_load_attr(args[0], MP_QSTR_stride));
    int ch = mp_obj_get_int(args[1]) ? 1 : 0;
    float gain = (float)mp_obj_get_float(args[2]) / 32768.0f;
    uint16_t fg = (uint16_t)mp_obj_get_int(args[3]);
    uint16_t bg = (uint16_t)mp_obj_get_int(args[4]);
    uint16_t grid = (uint16_t)mp_obj_get_int(args[5]);
    if (w > SCOPE_W) w = SCOPE_W;
    if (w < 2 || h < 2 || stride < w * 2 || buf.len < (size_t)stride * (size_t)h)
        mp_raise_ValueError(MP_ERROR_TEXT("scope_draw: not an RGB565 image"));
    if (scope_lo == NULL) {
        scope_lo = tulip_ext_calloc(4 * sizeof *scope_lo);
        if (scope_lo == NULL)
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the scope"));
        scope_hi = scope_lo + 2;
    }
    tap_refresh();
    static int16_t s[TAP_N];    /* the window slides under us; look once */
    int peak = 0;
    for (int i = 0; i < TAP_N; i++) {
        s[i] = tap_buf[i * AMY_NCHANS + (AMY_NCHANS > 1 ? ch : 0)];
        int a = s[i] < 0 ? -s[i] : s[i];
        if (a > peak) peak = a;
    }
    uint8_t *px = buf.buf;
    int mid = h / 2, prev = -1;
#define SCOPE_PX(x, y) (*(uint16_t *)(void *)(px + (size_t)(y) * (size_t)stride + (size_t)(x) * 2))
    for (int x = 0; x < w; x++) {
        int lo = scope_lo[ch][x], hi = scope_hi[ch][x];
        if (hi >= h) hi = h - 1;
        for (int y = lo; y <= hi; y++)
            SCOPE_PX(x, y) = bg;
        SCOPE_PX(x, mid) = grid;
        /* between samples, a straight line */
        int f = x * (TAP_N - 1) * 256 / (w - 1), i = f >> 8, r = f & 255;
        int v = s[i];
        if (r) v += (s[i + 1] - v) * r / 256;
        int y = mid - (int)((float)v * gain);
        if (y < 0) y = 0;
        if (y >= h) y = h - 1;
        if (prev < 0) prev = y;
        lo = y < prev ? y : prev;
        hi = y < prev ? prev : y;
        if (hi == lo && hi < h - 1) hi++;    /* two pixels, to be seen flat */
        prev = y;
        for (y = lo; y <= hi; y++)
            SCOPE_PX(x, y) = fg;
        scope_lo[ch][x] = (uint16_t)lo;
        scope_hi[ch][x] = (uint16_t)hi;
    }
#undef SCOPE_PX
    mp_obj_t m[2];
    mp_load_method(args[0], MP_QSTR_flush, m);   /* the PPA reads memory */
    mp_call_method_n_kw(0, 0, m);
    return MP_OBJ_NEW_SMALL_INT(peak);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_scope_draw_obj, 6, 6, c_amy_scope_draw);

/* ---- the FFT ---------------------------------------------------------
 *
 * Radix-2, in place, TAP_N (256) points -- the window, not the block --
 * computed here rather than in Python for
 * the obvious reason: it is 2048 butterflies and MicroPython would spend
 * the whole frame on it. The window is Hann — a rectangular window on a
 * signal that does not fit the block exactly smears every partial across
 * the spectrum, which on a spectrogram looks like the synth is noisy.
 */
static float *tap_re, *tap_im;           /* tap_tables() makes all three */

/* The Hann window and the per-stage twiddles, TABLED. They were computed
 * per call, which is 512 cosf a spectrum() (two channels) plus one
 * cos/sin per stage — and on the P4 that was most of the transform. A
 * kilobyte of static float buys it all back; the comment that used to be
 * here said a table was "no measurable gain", which was measured on a
 * laptop and wrong on the board. */
static float *tap_win;

static void tap_tables(void)
{
    if (tap_re)
        return;
    float *p = tulip_ext_calloc(3 * TAP_N * sizeof *p);
    if (p == NULL)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the spectrum"));
    tap_re = p; tap_im = p + TAP_N; tap_win = p + 2 * TAP_N;
    for (int i = 0; i < TAP_N; i++)
        tap_win[i] = 0.5f - 0.5f * cosf(6.2831853f * i / (TAP_N - 1));
}

static void tap_fft(int chan)
{
    tap_tables();
    for (int i = 0; i < TAP_N; i++) {
        tap_re[i] = (float)tap_buf[i * AMY_NCHANS + chan] * tap_win[i]
                    / 32768.0f;
        tap_im[i] = 0.0f;
    }
    /* bit-reversal permutation */
    for (int i = 1, j = 0; i < TAP_N; i++) {
        int bit = TAP_N >> 1;
        for (; j & bit; bit >>= 1)
            j ^= bit;
        j ^= bit;
        if (i < j) {
            float t = tap_re[i]; tap_re[i] = tap_re[j]; tap_re[j] = t;
            t = tap_im[i]; tap_im[i] = tap_im[j]; tap_im[j] = t;
        }
    }
    for (int len = 2; len <= TAP_N; len <<= 1) {
        float ang = -6.2831853f / len;
        float wr = cosf(ang), wi = sinf(ang);
        for (int i = 0; i < TAP_N; i += len) {
            float cr = 1.0f, ci = 0.0f;
            for (int k = 0; k < len / 2; k++) {
                int a = i + k, b = i + k + len / 2;
                float xr = tap_re[b] * cr - tap_im[b] * ci;
                float xi = tap_re[b] * ci + tap_im[b] * cr;
                tap_re[b] = tap_re[a] - xr;
                tap_im[b] = tap_im[a] - xi;
                tap_re[a] += xr;
                tap_im[a] += xi;
                float nr = cr * wr - ci * wi;
                ci = cr * wi + ci * wr;
                cr = nr;
            }
        }
    }
}

/* ---- what Python sees ------------------------------------------------ */

/* c_amy.scope(points) -> (left, right), each `points` ints -32768..32767,
 * decimated from the last block. Decimating in C rather than handing
 * over 512 samples and letting Python skip: the caller wants one point
 * per pixel column and everything else is work nobody uses. */
static mp_obj_t c_amy_scope(mp_obj_t n_in)
{
    tap_refresh();
    int n = mp_obj_get_int(n_in);
    if (n < 1) n = 1;
    if (n > TAP_N) n = TAP_N;
    mp_obj_t chans[2];
    for (int c = 0; c < 2; c++) {
        mp_obj_t *items = m_new(mp_obj_t, n);
        for (int i = 0; i < n; i++)
            items[i] = MP_OBJ_NEW_SMALL_INT(
                tap_buf[(i * TAP_N / n) * AMY_NCHANS + c]);
        chans[c] = mp_obj_new_list(n, items);
        m_del(mp_obj_t, items, n);
    }
    return mp_obj_new_tuple(2, chans);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_scope_obj, c_amy_scope);

/* c_amy.levels() -> (left, right) as 0..1 floats: the PEAK since the
 * last call, not the peak of one block. See the note at the top — the
 * render runs three times faster than the frame loop, so anything else
 * would drop transients on the floor. */
static mp_obj_t c_amy_levels(void)
{
    tap_refresh();
    mp_obj_t out[2];
    for (int c = 0; c < 2; c++) {
        /* BOTH operands mp_float_t, and that is not pedantry: it is
         * `double` on web and `float` on the device, so a literal that
         * picks either side promotes on the other — which the web
         * build compiles -Werror=double-promotion and refuses. */
        out[c] = mp_obj_new_float((mp_float_t)tap_peak[c]
                                  / (mp_float_t)32768.0);
        tap_peak[c] = 0;
    }
    return mp_obj_new_tuple(2, out);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_levels_obj, c_amy_levels);

/* c_amy.spectrum(bins) -> (left, right), each `bins` ints 0..255.
 *
 * dB, not magnitude, and that is the whole difference between a display
 * you can read and one flat line with an occasional spike: hearing is
 * logarithmic and so is every spectrum display anyone has ever found
 * useful. -80 dB is 0 and full scale is 255. Bins are averaged in
 * groups, which is also what makes 64 columns of a 128-bin transform
 * mean something rather than sample every other bin. */
static mp_obj_t c_amy_spectrum(mp_obj_t bins_in)
{
    tap_refresh();
    int bins = mp_obj_get_int(bins_in);
    if (bins < 1) bins = 1;
    if (bins > TAP_N / 2) bins = TAP_N / 2;
    mp_obj_t chans[2];
    for (int c = 0; c < 2; c++) {
        tap_fft(c);
        mp_obj_t *items = m_new(mp_obj_t, bins);
        int per = (TAP_N / 2) / bins;
        for (int b = 0; b < bins; b++) {
            float acc = 0.0f;
            for (int k = 0; k < per; k++) {
                int i = b * per + k;
                acc += tap_re[i] * tap_re[i] + tap_im[i] * tap_im[i];
            }
            float p = acc / per;
            /* 10*log10(power), floored at -80 dB, scaled to 0..255 */
            float db = p > 1e-12f ? 10.0f * log10f(p) : -120.0f;
            int v = (int)((db + 80.0f) * (255.0f / 80.0f));
            if (v < 0) v = 0;
            if (v > 255) v = 255;
            items[b] = MP_OBJ_NEW_SMALL_INT(v);
        }
        chans[c] = mp_obj_new_list(bins, items);
        m_del(mp_obj_t, items, bins);
    }
    return mp_obj_new_tuple(2, chans);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_spectrum_obj, c_amy_spectrum);

/* c_amy.tap_source(n) -> the source now: 0 = amy's output, 1 = audio in.
 * Returns what it is set to, so a caller can ask without setting.
 *
 * There may be nothing on the input — a build with features.audio_in off
 * never fills that block, and a board with no ADC wired never will.
 * That shows as a flat line rather than an error, which is the honest
 * answer to "what is on the input" in both cases. */
static mp_obj_t c_amy_tap_source(size_t n_args, const mp_obj_t *args)
{
    if (n_args) {
        tap_src = mp_obj_get_int(args[0]) ? 1 : 0;
        tap_grab();                    /* answer with the new source */
    }
    return MP_OBJ_NEW_SMALL_INT(tap_src);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_tap_source_obj, 0, 1,
                                           c_amy_tap_source);

/* c_amy.blocks() -> blocks RENDERED, from amy's own clock rather than
 * from the hook. At 44.1 kHz with a 256-sample block this climbs by 172
 * a second, and a UI that wants a real time base should count these
 * rather than frames.
 *
 * It is amy_sysclock() and not the hook's counter for a reason that cost
 * an afternoon: on WEB the hook never fires (amy calls a JS hook there
 * instead), so the counter only moved when something else called into
 * the tap — and audioview's timeline views only call into the tap when
 * the counter has moved. A perfect little deadlock: the scope and the
 * spectrum worked in a browser and the two scrolling views sat still.
 * The clock has no such circularity, is the same number on all three
 * targets, and advances only as audio is actually rendered — which is
 * exactly what a timeline of audio wants. */
static mp_obj_t c_amy_blocks(void)
{
    uint32_t ms = amy_sysclock();
    return mp_obj_new_int_from_uint((uint32_t)((uint64_t)ms * 1000u
                                               / AMY_BLOCK_US));
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_blocks_obj, c_amy_blocks);

/* c_amy.beat() -> (beats, bpm, confidence, last_beat_ms, next_beat_ms,
 * onsets, level, now_ms): the beat clock above, in amy's own
 * milliseconds so next_beat_ms - now_ms is the lead an app has to
 * schedule a drum into the sequencer. c_amy.beat_reset() forgets it all. */
static mp_obj_t c_amy_beat(void)
{
    bt_asked_ms = amy_sysclock();
    if (!bt_on) {
        if (bt_odf == NULL)
            bt_odf = tulip_ext_calloc(BT_FRAMES * sizeof *bt_odf);
        if (bt_odf == NULL)
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for the beat tracker"));
        bt_reset();              /* off, so the audio thread is not in it */
        __sync_synchronize();
        bt_on = true;
    }
    mp_obj_t t[8] = {
        mp_obj_new_int_from_uint(bt_beats),
        mp_obj_new_float((mp_float_t)bt_bpm),
        mp_obj_new_float((mp_float_t)bt_conf),
        mp_obj_new_int_from_uint(bt_last_beat_ms),
        mp_obj_new_int_from_uint((uint32_t)bt_next_ms),
        mp_obj_new_int_from_uint(bt_onsets),
        mp_obj_new_float((mp_float_t)bt_level),
        mp_obj_new_int_from_uint(amy_sysclock()),
    };
    return mp_obj_new_tuple(8, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_beat_obj, c_amy_beat);

static mp_obj_t c_amy_beat_reset(void)
{
    bt_reset();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_beat_reset_obj, c_amy_beat_reset);

/* c_amy.overloads() -> (trips since boot, the render load that tripped
 * the last one). synth.overload_poll() watches the count. */
static mp_obj_t c_amy_overloads(void)
{
    /* the cast is not decoration: the web build runs -Werror with
     * -Wdouble-promotion, and mp_float_t is a double there */
    mp_obj_t t[2] = {mp_obj_new_int_from_uint(tap_overloads),
                     mp_obj_new_float((mp_float_t)tap_overload_load)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_overloads_obj, c_amy_overloads);

/* The table entries, so a driver adds one line rather than five. */
#define AUDIO_TAP_TABLE_ENTRIES \
    {MP_ROM_QSTR(MP_QSTR_scope), MP_ROM_PTR(&c_amy_scope_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_scope_draw), MP_ROM_PTR(&c_amy_scope_draw_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_levels), MP_ROM_PTR(&c_amy_levels_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_spectrum), MP_ROM_PTR(&c_amy_spectrum_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_blocks), MP_ROM_PTR(&c_amy_blocks_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_overloads), MP_ROM_PTR(&c_amy_overloads_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_beat), MP_ROM_PTR(&c_amy_beat_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_beat_reset), MP_ROM_PTR(&c_amy_beat_reset_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_tap_source), MP_ROM_PTR(&c_amy_tap_source_obj)},

#endif /* TULIP_AUDIO_TAP_H */
