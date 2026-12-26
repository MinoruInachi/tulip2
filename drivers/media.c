/* c_media -- a sound file into AMY's external input, decoded as it plays.
 *
 * python/audiofile.py is the half that knows about files: it opens one,
 * reads its header and hands over raw bytes. This is the half that has to
 * be C: MP3 frames or PCM of any width in, stereo int16 at AMY's own rate
 * out, into a ring the audio thread takes a block from.
 *
 *   open(fmt, rate, chans, skip, limit)  a new file; fmt is below
 *   feed(buf, n)                         raw bytes; -> how many it took
 *   eof()                                there are no more bytes
 *   step(us)                             decode for that long; -> NEED,
 *                                        FULL, MORE or DONE
 *   again(skip, limit)                   the same file from the top, with
 *                                        what is queued left to play (a loop)
 *   flush(skip, limit)                   ...and with it dropped (a seek)
 *   run(on)  take(buf)  close()  stats()
 *
 * NO THREAD. The host's tick calls step() for a few milliseconds and keeps
 * the ring seconds ahead, so a slow frame or an app loading is not heard.
 * What would be is the main loop stopping for longer than the ring.
 *
 * THE TRIGGER IS THE BUS POSTPROCESS HOOK, exec_audio.h's and for its
 * reason: once a block, on every target, after the render has read the
 * external block and before the next one starts. An exclusive program that
 * is playing has the input first; the file waits where it was. */
#include <math.h>
#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"
#include "py/mphal.h"

#include "amy.h"
#include "lazy_mem.h"
#include "dr_mp3/mp3dec.h"

/* 2.7 s at 48 kHz, 512 KB of the P4's 32 MB of PSRAM; made at the first
 * play and freed by close(). */
#define MED_RING   131072u
#define MED_MASK   (MED_RING - 1u)
/* Raw bytes in hand. minimp3 wants ten frames to be sure it has found the
 * first one, 14 KB at the highest rate there is. */
#define MED_STAGE  32768
#define MED_SYNC   16384

#define MED_TAPS   16
#define MED_PHASES 128

enum { FMT_MP3 = 0, FMT_S8, FMT_U8, FMT_S16LE, FMT_S16BE, FMT_S24LE,
       FMT_S24BE, FMT_S32LE, FMT_S32BE, FMT_F32LE, FMT_F32BE, FMT_LAST };
static const uint8_t med_width[FMT_LAST] = {0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 4};

enum { STEP_NEED = 0, STEP_FULL, STEP_MORE, STEP_DONE };

#define MED_IN 1152                         /* input frames handled at once */

typedef struct {
    /* the file */
    int fmt, chans, rate;
    uint32_t skip, limit;                   /* input frames; see open() */
    bool eof, done;
    uint8_t stage[MED_STAGE];
    int head, tail;
    /* the decoder */
    mp3dec dec;
    mp3dec_scratch scratch;
    int16_t pcm[MED_IN * 2];
    /* the resampler: the last MED_TAPS frames of input, twice over so a
     * window is always contiguous, and where between them we are */
    float hist[2][MED_TAPS * 2];
    int hpos;
    uint32_t phase, incr;                   /* 16.16 input frames */
    uint32_t frac;                          /* the bits 16.16 drops */
    uint32_t frac_add;
    float tab[MED_PHASES + 1][MED_TAPS];
    int tab_rate;
    /* made, in output frames, since the last open/again/flush */
    uint32_t made;
    int bad;                                /* bytes that were not MP3 */
    int16_t ring[MED_RING * 2];
} media_t;

static media_t *M;
static volatile uint32_t med_w, med_r;      /* frames: ours, the hook's */
static volatile int med_on;                 /* play, says the main loop */
/* The external input is a file's: nes_audio.h keeps out of it while so. */
volatile int tulip_media_on;
static volatile bool med_busy;
static volatile bool med_ended;
static uint32_t med_dry;
static bool med_hooked;
static volatile bool med_was;               /* the last block was sound */
static void (*med_prev)(uint16_t, SAMPLE *, uint16_t);
extern volatile int tulip_exec_audio_on;

/* ---- the audio thread ---- */

static void med_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    if (med_prev)
        med_prev(bus, buf, len);
    if (bus != 0 || tulip_exec_audio_on)
        return;
    __atomic_store_n(&med_busy, true, __ATOMIC_SEQ_CST);  /* before `on` */
    int on = __atomic_load_n(&med_on, __ATOMIC_SEQ_CST);
    media_t *m = __atomic_load_n(&M, __ATOMIC_SEQ_CST);
    if (m != NULL && (on || med_was)) {
        /* the first block fades up and the one after the last fades out,
         * so starting and stopping in mid-wave is not a click */
        static output_sample_type blk[AMY_BLOCK_SIZE * AMY_NCHANS];
        bool in = !med_was;
        uint32_t r = med_r;
        uint32_t have = __atomic_load_n(&med_w, __ATOMIC_ACQUIRE) - r;
        if (have > AMY_BLOCK_SIZE)
            have = AMY_BLOCK_SIZE;
        if (on && have < AMY_BLOCK_SIZE && !med_ended)
            med_dry++;
        for (uint32_t i = 0; i < AMY_BLOCK_SIZE; i++) {
            int g = !on ? (int)(AMY_BLOCK_SIZE - 1 - i)
                  : in ? (int)i : AMY_BLOCK_SIZE;
            if (i >= have)
                g = 0;
            const int16_t *s = &m->ring[((r + i) & MED_MASK) * 2];
            blk[i * AMY_NCHANS] = (output_sample_type)(s[0] * g / AMY_BLOCK_SIZE);
            blk[i * AMY_NCHANS + 1] = (output_sample_type)(s[1] * g / AMY_BLOCK_SIZE);
        }
        amy_set_external_input_buffer(blk);
        med_was = on;
        __atomic_store_n(&med_r, r + have, __ATOMIC_RELEASE);
    } else if (tulip_media_on && !on) {
        /* AMY plays the external block again and again until somebody
         * changes it, so the silence after the fade is written too */
        static output_sample_type quiet[AMY_BLOCK_SIZE * AMY_NCHANS];
        amy_set_external_input_buffer(quiet);
        med_was = false;
        tulip_media_on = 0;
    }
    __atomic_store_n(&med_busy, false, __ATOMIC_SEQ_CST);
}

/* xa_install's rule: an empty slot is the one safe sign that it was taken
 * from us, since somebody may have chained over us and be calling us. */
static void med_install(void)
{
    if (med_hooked && amy_global.config.amy_external_bus_postprocess_hook != NULL)
        return;
    med_prev = amy_global.config.amy_external_bus_postprocess_hook;
    amy_global.config.amy_external_bus_postprocess_hook = med_hook;
    med_hooked = true;
}

/* Off, and the audio thread out of the ring. On web both ends are one
 * thread, so there is nobody to wait for (and waiting would be for ever). */
static void med_quiet(void)
{
    __atomic_store_n(&med_on, 0, __ATOMIC_SEQ_CST);
#ifndef __EMSCRIPTEN__
    for (int i = 0; i < 12 && med_was; i++)
        mp_hal_delay_ms(1);             /* let the fade out be heard */
#endif
}

/* ...and certain to stay out, for whoever is about to empty or free it */
static void med_idle(void)
{
    med_quiet();
    __atomic_store_n(&med_was, false, __ATOMIC_SEQ_CST);
    while (__atomic_load_n(&med_busy, __ATOMIC_SEQ_CST))
        ;
    __atomic_store_n(&med_was, false, __ATOMIC_SEQ_CST);
}

/* ---- the resampler ---- */

/* A windowed sinc, cut under whichever rate is the lower. Unity gain at
 * every phase, or a steady tone would carry the table's ripple. */
static void med_table(int rate)
{
    if (M->tab_rate == rate)
        return;
    const float pi = 3.14159265f;
    float cut = rate > AMY_SAMPLE_RATE ? (float)AMY_SAMPLE_RATE / (float)rate : 1.0f;
    cut *= 0.94f;
    for (int p = 0; p <= MED_PHASES; p++) {
        float sum = 0.0f;
        for (int t = 0; t < MED_TAPS; t++) {
            float x = (float)(t - (MED_TAPS / 2 - 1)) - (float)p / MED_PHASES;
            float a = pi * x * cut, w = x / (MED_TAPS / 2);
            float s = fabsf(a) < 1e-5f ? 1.0f : sinf(a) / a;
            w = fabsf(w) >= 1.0f ? 0.0f
                : 0.42f + 0.5f * cosf(pi * w) + 0.08f * cosf(2.0f * pi * w);
            sum += M->tab[p][t] = s * w;
        }
        for (int t = 0; t < MED_TAPS; t++)
            M->tab[p][t] /= sum;
    }
    M->tab_rate = rate;
}

static inline int16_t med_clip(float v)
{
    return v >= 32767.0f ? 32767 : v <= -32768.0f ? -32768
        : (int16_t)(v < 0 ? v - 0.5f : v + 0.5f);
}

static void med_out(const int16_t *in, int n)       /* n stereo frames */
{
    uint32_t w = med_w;
    if (M->rate == AMY_SAMPLE_RATE) {
        for (int i = 0; i < n; i++, w++)
            memcpy(&M->ring[(w & MED_MASK) * 2], in + i * 2, 4);
        M->made += n;
    } else {
        for (int i = 0; i < n; i++) {
            int h = M->hpos;
            for (int c = 0; c < 2; c++)
                M->hist[c][h] = M->hist[c][h + MED_TAPS] = (float)in[i * 2 + c];
            M->hpos = h = (h + 1) % MED_TAPS;
            const float *l = &M->hist[0][h], *r = &M->hist[1][h];
            while (M->phase < 65536u) {
                uint32_t at = M->phase * MED_PHASES;
                float f = (float)(at & 0xffff) / 65536.0f;
                const float *a = M->tab[at >> 16], *b = M->tab[(at >> 16) + 1];
                float sl = 0.0f, sr = 0.0f;
                for (int t = 0; t < MED_TAPS; t++) {
                    float k = a[t] + (b[t] - a[t]) * f;
                    sl += k * l[t];
                    sr += k * r[t];
                }
                int16_t *o = &M->ring[(w & MED_MASK) * 2];
                o[0] = med_clip(sl);
                o[1] = med_clip(sr);
                w++;
                M->made++;
                M->phase += M->incr;
                /* carry what 16.16 cannot hold, or a long file drifts */
                M->frac += M->frac_add;
                if (M->frac >= (uint32_t)AMY_SAMPLE_RATE) {
                    M->frac -= (uint32_t)AMY_SAMPLE_RATE;
                    M->phase++;
                }
            }
            M->phase -= 65536u;
        }
    }
    __atomic_store_n(&med_w, w, __ATOMIC_RELEASE);
}

/* the encoder's padding off the front, and nothing past the file's end */
static void med_emit(const int16_t *in, int n)
{
    uint32_t s = M->skip < (uint32_t)n ? M->skip : (uint32_t)n;
    M->skip -= s;
    in += s * 2;
    n -= (int)s;
    if ((uint32_t)n > M->limit)
        n = (int)M->limit;
    M->limit -= (uint32_t)n;
    if (n > 0)
        med_out(in, n);
    if (M->limit == 0)
        M->done = true;
}

/* ---- decoding ---- */

static inline int med_sample(const uint8_t *p, int fmt)
{
    uint32_t u;
    float f;
    switch (fmt) {
    case FMT_S8: return (int)(int8_t)p[0] * 256;
    case FMT_U8: return ((int)p[0] - 128) * 256;
    case FMT_S16LE: return (int16_t)(p[0] | p[1] << 8);
    case FMT_S16BE: return (int16_t)(p[1] | p[0] << 8);
    case FMT_S24LE: return (int16_t)(p[1] | p[2] << 8);
    case FMT_S24BE: return (int16_t)(p[1] | p[0] << 8);
    case FMT_S32LE: return (int16_t)(p[2] | p[3] << 8);
    case FMT_S32BE: return (int16_t)(p[1] | p[0] << 8);
    case FMT_F32LE: u = (uint32_t)p[0] | (uint32_t)p[1] << 8
                        | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; break;
    default:        u = (uint32_t)p[3] | (uint32_t)p[2] << 8
                        | (uint32_t)p[1] << 16 | (uint32_t)p[0] << 24; break;
    }
    memcpy(&f, &u, 4);
    return f == f ? med_clip(f * 32767.0f) : 0;     /* a NaN is silence */
}

static int med_one(void)            /* one lump; -> a STEP_ code */
{
    if (M->done)
        return STEP_DONE;
    uint32_t room = MED_RING - (med_w - __atomic_load_n(&med_r, __ATOMIC_ACQUIRE));
    if (room < (uint32_t)((uint64_t)MED_IN * AMY_SAMPLE_RATE / M->rate) + 4)
        return STEP_FULL;
    int have = M->tail - M->head;

    if (M->fmt != FMT_MP3) {
        int w = med_width[M->fmt], fb = w * M->chans, n = have / fb;
        if (n == 0) {
            if (!M->eof)
                return STEP_NEED;
            M->done = true;
            return STEP_DONE;
        }
        if (n > MED_IN)
            n = MED_IN;
        const uint8_t *p = M->stage + M->head;
        for (int i = 0; i < n; i++, p += fb) {
            int l = med_sample(p, M->fmt);
            M->pcm[i * 2] = (int16_t)l;
            M->pcm[i * 2 + 1] = M->chans > 1 ? (int16_t)med_sample(p + w, M->fmt)
                                             : (int16_t)l;
        }
        M->head += n * fb;
        med_emit(M->pcm, n);
        return M->done ? STEP_DONE : STEP_MORE;
    }

    if (have < MED_SYNC && !M->eof)
        return STEP_NEED;
    mp3dec_frame_info info = {0};
    int n = have > 0 ? mp3dec_decode_frame(&M->dec, M->stage + M->head, have,
                                           M->pcm, &info, &M->scratch) : 0;
    if (info.frame_bytes <= 0 || have <= 0) {
        if (M->eof) {
            M->done = true;
            return STEP_DONE;
        }
        return STEP_NEED;
    }
    M->head += info.frame_bytes;
    if (n == 0)
        M->bad += info.frame_bytes;
    /* a frame at another rate than the file's is not this file's sound */
    if (n > 0 && info.hz == M->rate) {
        if (info.channels == 1)
            for (int i = n - 1; i >= 0; i--)
                M->pcm[i * 2] = M->pcm[i * 2 + 1] = M->pcm[i];
        med_emit(M->pcm, n);
    }
    return M->done ? STEP_DONE : STEP_MORE;
}

/* ---- the module ---- */

static void med_need(void)
{
    if (M == NULL)
        mp_raise_ValueError(MP_ERROR_TEXT("no file open"));
}

static uint32_t med_u32(mp_obj_t o)         /* -1 is "no end" */
{
    return (uint32_t)mp_obj_get_int_truncated(o);
}

static void med_top(mp_obj_t skip, mp_obj_t limit)
{
    M->head = M->tail = 0;
    M->eof = M->done = false;
    M->skip = med_u32(skip);
    M->limit = med_u32(limit);
    M->made = 0;
    memset(&M->dec, 0, sizeof M->dec);
    mp3dec_init(&M->dec);
    med_ended = false;
}

static void med_drop(void)
{
    med_idle();
    med_r = med_w = 0;
    memset(M->hist, 0, sizeof M->hist);
    M->phase = M->frac = 0;
}

static mp_obj_t med_open(size_t n_args, const mp_obj_t *a)
{
    (void)n_args;
    int fmt = mp_obj_get_int(a[0]), rate = mp_obj_get_int(a[1]);
    int chans = mp_obj_get_int(a[2]);
    if (fmt < 0 || fmt >= FMT_LAST || rate < 4000 || rate > 384000
        || chans < 1 || chans > 32)
        mp_raise_ValueError(MP_ERROR_TEXT("cannot play that format"));
    if (M == NULL && (M = tulip_ext_calloc(sizeof(media_t))) == NULL)
        mp_raise_msg(&mp_type_MemoryError, NULL);
    med_drop();
    M->fmt = fmt;
    M->rate = rate;
    M->chans = chans;
    M->bad = 0;
    med_dry = 0;
    med_top(a[3], a[4]);
    if (rate != AMY_SAMPLE_RATE) {
        med_table(rate);
        uint64_t step = (uint64_t)rate << 16;
        M->incr = (uint32_t)(step / AMY_SAMPLE_RATE);
        M->frac_add = (uint32_t)(step % AMY_SAMPLE_RATE);
    }
    med_install();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(med_open_obj, 5, 5, med_open);

static mp_obj_t med_again(mp_obj_t skip, mp_obj_t limit)
{
    med_need();
    med_top(skip, limit);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(med_again_obj, med_again);

static mp_obj_t med_flush(mp_obj_t skip, mp_obj_t limit)
{
    med_need();
    med_drop();
    med_top(skip, limit);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(med_flush_obj, med_flush);

static mp_obj_t med_feed(mp_obj_t buf_in, mp_obj_t n_in)
{
    med_need();
    mp_buffer_info_t b;
    mp_get_buffer_raise(buf_in, &b, MP_BUFFER_READ);
    int n = mp_obj_get_int(n_in);
    if (n > (int)b.len)
        n = (int)b.len;
    if (M->head > 0) {
        memmove(M->stage, M->stage + M->head, M->tail - M->head);
        M->tail -= M->head;
        M->head = 0;
    }
    if (n > MED_STAGE - M->tail)
        n = MED_STAGE - M->tail;
    if (n < 0)
        n = 0;
    memcpy(M->stage + M->tail, b.buf, n);
    M->tail += n;
    return MP_OBJ_NEW_SMALL_INT(n);
}
static MP_DEFINE_CONST_FUN_OBJ_2(med_feed_obj, med_feed);

static mp_obj_t med_eof(void)
{
    med_need();
    M->eof = true;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(med_eof_obj, med_eof);

static mp_obj_t med_step(mp_obj_t us_in)
{
    med_need();
    mp_uint_t us = (mp_uint_t)mp_obj_get_int(us_in), t0 = mp_hal_ticks_us();
    int r;
    do {
        r = med_one();
    } while (r == STEP_MORE && (mp_uint_t)(mp_hal_ticks_us() - t0) < us);
    return MP_OBJ_NEW_SMALL_INT(r);
}
static MP_DEFINE_CONST_FUN_OBJ_1(med_step_obj, med_step);

static mp_obj_t med_run(mp_obj_t on_in)
{
    med_need();
    if (mp_obj_is_true(on_in)) {
        tulip_media_on = 1;
        __atomic_store_n(&med_on, 1, __ATOMIC_SEQ_CST);
    } else {
        med_quiet();
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(med_run_obj, med_run);

/* take(buf) -> frames: the decoded sound itself, stereo int16 at AMY's
 * rate, for a caller that wants the samples and not to hear them. Only
 * while it is not playing, since the ring has one reader. */
static mp_obj_t med_take(mp_obj_t buf_in)
{
    med_need();
    if (med_on || med_was)
        mp_raise_ValueError(MP_ERROR_TEXT("it is playing"));
    mp_buffer_info_t b;
    mp_get_buffer_raise(buf_in, &b, MP_BUFFER_WRITE);
    uint32_t r = med_r, n = med_w - r, most = (uint32_t)(b.len / 4);
    if (n > most)
        n = most;
    for (uint32_t i = 0; i < n; i++)
        memcpy((uint8_t *)b.buf + i * 4, &M->ring[((r + i) & MED_MASK) * 2], 4);
    __atomic_store_n(&med_r, r + n, __ATOMIC_RELEASE);
    return mp_obj_new_int_from_uint(n);
}
static MP_DEFINE_CONST_FUN_OBJ_1(med_take_obj, med_take);

/* the last of it is queued: running dry from here on is the end */
static mp_obj_t med_last(void)
{
    med_ended = true;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(med_last_obj, med_last);

static mp_obj_t med_close(void)
{
    med_idle();
    media_t *m = M;
    M = NULL;
    med_r = med_w = 0;
    free(m);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(med_close_obj, med_close);

/* (queued, played, made, dry blocks, bytes that were not sound, rate):
 * the first three in frames at that rate */
static mp_obj_t med_stats(void)
{
    uint32_t r = __atomic_load_n(&med_r, __ATOMIC_ACQUIRE);
    mp_obj_t t[6] = {
        mp_obj_new_int_from_uint(med_w - r),
        mp_obj_new_int_from_uint(r),
        mp_obj_new_int_from_uint(M ? M->made : 0),
        mp_obj_new_int_from_uint(med_dry),
        mp_obj_new_int(M ? M->bad : 0),
        mp_obj_new_int(AMY_SAMPLE_RATE),
    };
    return mp_obj_new_tuple(6, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(med_stats_obj, med_stats);

static const mp_rom_map_elem_t med_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_media)},
    {MP_ROM_QSTR(MP_QSTR_open), MP_ROM_PTR(&med_open_obj)},
    {MP_ROM_QSTR(MP_QSTR_again), MP_ROM_PTR(&med_again_obj)},
    {MP_ROM_QSTR(MP_QSTR_flush), MP_ROM_PTR(&med_flush_obj)},
    {MP_ROM_QSTR(MP_QSTR_feed), MP_ROM_PTR(&med_feed_obj)},
    {MP_ROM_QSTR(MP_QSTR_eof), MP_ROM_PTR(&med_eof_obj)},
    {MP_ROM_QSTR(MP_QSTR_step), MP_ROM_PTR(&med_step_obj)},
    {MP_ROM_QSTR(MP_QSTR_run), MP_ROM_PTR(&med_run_obj)},
    {MP_ROM_QSTR(MP_QSTR_take), MP_ROM_PTR(&med_take_obj)},
    {MP_ROM_QSTR(MP_QSTR_last), MP_ROM_PTR(&med_last_obj)},
    {MP_ROM_QSTR(MP_QSTR_close), MP_ROM_PTR(&med_close_obj)},
    {MP_ROM_QSTR(MP_QSTR_stats), MP_ROM_PTR(&med_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_MP3), MP_ROM_INT(FMT_MP3)},
    {MP_ROM_QSTR(MP_QSTR_S8), MP_ROM_INT(FMT_S8)},
    {MP_ROM_QSTR(MP_QSTR_U8), MP_ROM_INT(FMT_U8)},
    {MP_ROM_QSTR(MP_QSTR_S16LE), MP_ROM_INT(FMT_S16LE)},
    {MP_ROM_QSTR(MP_QSTR_S16BE), MP_ROM_INT(FMT_S16BE)},
    {MP_ROM_QSTR(MP_QSTR_S24LE), MP_ROM_INT(FMT_S24LE)},
    {MP_ROM_QSTR(MP_QSTR_S24BE), MP_ROM_INT(FMT_S24BE)},
    {MP_ROM_QSTR(MP_QSTR_S32LE), MP_ROM_INT(FMT_S32LE)},
    {MP_ROM_QSTR(MP_QSTR_S32BE), MP_ROM_INT(FMT_S32BE)},
    {MP_ROM_QSTR(MP_QSTR_F32LE), MP_ROM_INT(FMT_F32LE)},
    {MP_ROM_QSTR(MP_QSTR_F32BE), MP_ROM_INT(FMT_F32BE)},
    {MP_ROM_QSTR(MP_QSTR_NEED), MP_ROM_INT(STEP_NEED)},
    {MP_ROM_QSTR(MP_QSTR_FULL), MP_ROM_INT(STEP_FULL)},
    {MP_ROM_QSTR(MP_QSTR_MORE), MP_ROM_INT(STEP_MORE)},
    {MP_ROM_QSTR(MP_QSTR_DONE), MP_ROM_INT(STEP_DONE)},
};
static MP_DEFINE_CONST_DICT(med_globals, med_globals_table);

const mp_obj_module_t c_media_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&med_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_media, c_media_module);
