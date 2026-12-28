/* pcm_mem.h -- samples in AMY's own memory, filled and read from Python.
 *
 * Included by all three c_amy drivers (audio_tap.h's reason: one copy).
 *
 * AMY's own way in is load_sample, base64 over the wire, 94 frames a
 * message. That is right for a sound and wrong for a recording: ninety
 * seconds is forty-two thousand messages, and the caller has to hold all
 * eight megabytes in Python to send them. Here the caller reads its file
 * a buffer at a time straight into the preset, so there is one copy and
 * it is AMY's; the picture and the hit finder read that same copy.
 *
 *   pcm_alloc(preset, frames, rate=44100, note=60)     silent, mono
 *   pcm_write(preset, at, buf, channels=1) -> frames   left channel kept
 *   pcm_slice(preset, src, at, frames)                 part of `src`
 *   pcm_peaks(preset, at, span, out)    out: int16 (low, high) pairs,
 *                                       the left channel of a stereo one
 *
 * Free one the usual way, amy.unload_sample(preset).
 */
#ifndef TULIP_PCM_MEM_H
#define TULIP_PCM_MEM_H

#include <string.h>

/* `chans` NULL insists on mono */
static int16_t *pcm_mem_get(mp_obj_t preset, uint32_t *frames, uint8_t *chans)
{
    uint8_t ch = 0;
    const int16_t *p = pcm_get_memory_preset((uint16_t)mp_obj_get_int(preset),
                                             frames, &ch, NULL, NULL);
    if (p == NULL || (chans == NULL && ch != 1))
        mp_raise_ValueError(MP_ERROR_TEXT("no such sample in memory"));
    if (chans != NULL)
        *chans = ch;
    return (int16_t *)p;
}

static int16_t *pcm_mem_new(int preset, uint32_t frames, uint32_t rate, float note)
{
    /* under the lock: this frees whatever the number held, and the
     * renderer may be half way through playing it */
    amy_grab_render_lock();
    int16_t *p = pcm_load((uint16_t)preset, frames, rate, 1, note, 0, 0);
    amy_release_render_lock();
    if (p == NULL)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no memory for that sample"));
    return p;
}

static uint32_t pcm_mem_len(mp_obj_t o)
{
    mp_int_t n = mp_obj_get_int(o);
    if (n < 1 || n > 0x3fffffff)
        mp_raise_ValueError(MP_ERROR_TEXT("bad sample length"));
    return (uint32_t)n;
}

static mp_obj_t c_amy_pcm_alloc(size_t n, const mp_obj_t *a)
{
    uint32_t frames = pcm_mem_len(a[1]);
    uint32_t rate = n > 2 ? pcm_mem_len(a[2]) : 44100u;
    float note = n > 3 ? (float)mp_obj_get_float(a[3]) : 60.0f;
    memset(pcm_mem_new(mp_obj_get_int(a[0]), frames, rate, note), 0,
           (size_t)frames * 2);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_pcm_alloc_obj, 2, 4, c_amy_pcm_alloc);

static mp_obj_t c_amy_pcm_write(size_t n, const mp_obj_t *a)
{
    uint32_t len;
    int16_t *p = pcm_mem_get(a[0], &len, NULL);
    mp_int_t at = mp_obj_get_int(a[1]);
    mp_buffer_info_t b;
    mp_get_buffer_raise(a[2], &b, MP_BUFFER_READ);
    mp_int_t ch = n > 3 ? mp_obj_get_int(a[3]) : 1;
    if (ch < 1 || at < 0)
        mp_raise_ValueError(NULL);
    size_t frames = b.len / (2 * (size_t)ch);
    if ((uint32_t)at >= len)
        return MP_OBJ_NEW_SMALL_INT(0);
    if (frames > len - (uint32_t)at)
        frames = len - (uint32_t)at;
    if (ch == 1)
        memcpy(p + at, b.buf, frames * 2);
    else
        for (size_t i = 0; i < frames; i++)
            memcpy(p + at + i, (const uint8_t *)b.buf + i * 2 * (size_t)ch, 2);
    return mp_obj_new_int_from_uint((mp_uint_t)frames);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_pcm_write_obj, 3, 4, c_amy_pcm_write);

static mp_obj_t c_amy_pcm_slice(size_t n, const mp_obj_t *a)
{
    (void)n;
    uint32_t len, rate = 44100, frames = pcm_mem_len(a[3]);
    float note = 60.0f;
    pcm_mem_get(a[1], &len, NULL);
    mp_int_t at = mp_obj_get_int(a[2]);
    if (at < 0 || (uint32_t)at >= len || mp_obj_get_int(a[0]) == mp_obj_get_int(a[1]))
        mp_raise_ValueError(NULL);
    if (frames > len - (uint32_t)at)
        frames = len - (uint32_t)at;
    const int16_t *src = pcm_get_memory_preset((uint16_t)mp_obj_get_int(a[1]),
                                               NULL, NULL, &rate, &note);
    memcpy(pcm_mem_new(mp_obj_get_int(a[0]), frames, rate, note), src + at,
           (size_t)frames * 2);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_pcm_slice_obj, 4, 4, c_amy_pcm_slice);

/* `span` frames from `at`, divided evenly over the pairs in `out`. Every
 * frame is looked at; past the end is silence. */
static mp_obj_t c_amy_pcm_peaks(size_t n, const mp_obj_t *a)
{
    (void)n;
    uint32_t len;
    uint8_t ch;
    const int16_t *p = pcm_mem_get(a[0], &len, &ch);
    int64_t at = mp_obj_get_int(a[1]), span = mp_obj_get_int(a[2]);
    mp_buffer_info_t b;
    mp_get_buffer_raise(a[3], &b, MP_BUFFER_WRITE);
    int16_t *out = b.buf;
    int64_t cols = (int64_t)(b.len / 4);
    if (((uintptr_t)out & 1) || at < 0 || span < 1)
        mp_raise_ValueError(NULL);
    for (int64_t c = 0; c < cols; c++) {
        int64_t s = at + span * c / cols, e = at + span * (c + 1) / cols;
        if (e <= s) e = s + 1;
        if (e > (int64_t)len) e = len;
        int16_t lo = 0, hi = 0;
        if (s < e) lo = hi = p[s * ch];
        for (int64_t i = s + 1; i < e; i++) {
            int16_t v = p[i * ch];
            if (v < lo) lo = v;
            if (v > hi) hi = v;
        }
        out[2 * c] = lo;
        out[2 * c + 1] = hi;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_pcm_peaks_obj, 4, 4, c_amy_pcm_peaks);

/* AMY's own pair, for the amy package: amy.load_sample() and
 * load_sample_bytes() make a preset and copy PCM into it through these, now
 * that amy takes no sample over the wire. Their arguments are amy's, not the
 * ones above, so they have their own names (amy_pcm_alloc, amy_pcm_write)
 * and synth.py hands them to the package. */
static mp_obj_t c_amy_capi_pcm_alloc(size_t n, const mp_obj_t *a)
{
    uint16_t preset = (uint16_t)mp_obj_get_int(a[0]);
    uint32_t frames = (uint32_t)mp_obj_get_int(a[1]);
    uint32_t rate = n > 2 ? (uint32_t)mp_obj_get_int(a[2]) : 44100u;
    uint8_t channels = n > 3 ? (uint8_t)mp_obj_get_int(a[3]) : 1;
    float note = n > 4 ? (float)mp_obj_get_float(a[4]) : 60.0f;
    uint32_t loopstart = n > 5 ? (uint32_t)mp_obj_get_int(a[5]) : 0;
    uint32_t loopend = n > 6 ? (uint32_t)mp_obj_get_int(a[6]) : 0;
    return mp_obj_new_int(amy_pcm_alloc(preset, frames, rate, channels, note,
                                        loopstart, loopend));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_capi_pcm_alloc_obj, 2, 7, c_amy_capi_pcm_alloc);

static mp_obj_t c_amy_capi_pcm_write(size_t n, const mp_obj_t *a)
{
    mp_buffer_info_t b;
    mp_get_buffer_raise(a[0], &b, MP_BUFFER_READ);
    uint16_t preset = (uint16_t)mp_obj_get_int(a[1]);
    uint32_t at = n > 2 ? (uint32_t)mp_obj_get_int(a[2]) : 0;
    return mp_obj_new_int(amy_pcm_write((const uint8_t *)b.buf, (uint32_t)b.len, preset, at));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_capi_pcm_write_obj, 2, 3, c_amy_capi_pcm_write);

#define PCM_MEM_TABLE_ENTRIES \
    {MP_ROM_QSTR(MP_QSTR_amy_pcm_alloc), MP_ROM_PTR(&c_amy_capi_pcm_alloc_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_amy_pcm_write), MP_ROM_PTR(&c_amy_capi_pcm_write_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_pcm_alloc), MP_ROM_PTR(&c_amy_pcm_alloc_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_pcm_write), MP_ROM_PTR(&c_amy_pcm_write_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_pcm_slice), MP_ROM_PTR(&c_amy_pcm_slice_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_pcm_peaks), MP_ROM_PTR(&c_amy_pcm_peaks_obj)},

#endif /* TULIP_PCM_MEM_H */
