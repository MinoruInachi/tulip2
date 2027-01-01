/* c_bus -- one app's sound as another app's input.
 *
 *   tap(slot, mask)  take these AMY buses out of the mix, for whoever reads
 *                    the slot. SLOTS of them, so several apps can each be
 *                    taken to a different place at once.
 *   base(bus, v)     what the bus's volume has been multiplied by, on top of
 *                    its own: the master and its app's level. A reader hears
 *                    the bus without it, and has its own.
 *   beat(slot)       the slot's own beat tracker (beat_track.h): (beats, bpm,
 *                    confidence, last_ms, next_ms, onsets, level, now_ms).
 *                    It listens; the slot need not be read.
 *   meter(mask, before=False)  (left, right), how loud these buses are together: the
 *                    peak since the last call, after their effects and
 *                    volumes, where 1 is the most AMY can play. `before`
 *                    is ahead of the taking, for the app's own buses
 *                    alone, whatever is being done to them. One meter
 *                    for the machine, and a new mask starts it again.
 *   stats()          (a mask of the slots being read, blocks taken)
 *
 * AMY has no way to send one bus into another. This is one: the bus
 * postprocess hook, which sees each bus finished and about to be mixed,
 * adds the ones in the mask together here and silences them, and an
 * oscillator with wave=CUSTOM and preset=PRESET + 2 * slot (left, and one
 * more for right) plays the sum on the next block, 64 samples later. It is an ordinary oscillator, so
 * it has a filter, a pan and a bus with effects. synth.tap() is the API,
 * and what works out which buses are an app's.
 *
 * NOTHING IS TAKEN UNLESS IT IS BEING READ. The hook looks at whether one
 * of a slot's oscillators rendered this block; if not, its buses are mixed as
 * they always were. So a reader that is muted, crashed or quit gives the
 * sound back with nobody having to say so.
 *
 * AMY renders every oscillator before it mixes, on whichever cores, so the
 * hook and the readers are never at the block at the same time. */
#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"

#include "amy.h"
#include "beat_track.h"

#define TAP_PRESET 100          /* cc.c has 0..3 */
#define TAP_SLOTS  8            /* half a KB each at a 64-sample block */
#define TAP_BUSES  32

extern bool tulip_custom_install(void);         /* cc.c */

static SAMPLE tap_block[TAP_SLOTS][AMY_BLOCK_SIZE * AMY_NCHANS];
static volatile uint32_t tap_mask[TAP_SLOTS];
static volatile bool tap_read[TAP_SLOTS];   /* somebody rendered this block */
static uint32_t tap_on;                     /* ...as of the start of the mix */
static uint32_t tap_blocks;
static bt_t tap_beat[TAP_SLOTS];
static bool tap_hooked;
/* Per bus: where it is going, how much of it (0 or 1, or on its way) and at
 * what gain. */
static uint8_t tap_slot[TAP_BUSES];
static float tap_base[TAP_BUSES];   /* 0 until it is told: 1 */
static bt_sum tap_heard[TAP_SLOTS]; /* this block's */
static bt_ear tap_ear[TAP_BUSES];
static float tap_mix[TAP_BUSES], tap_gain[TAP_BUSES];
static volatile uint32_t meter_mask;
static volatile bool meter_before;
static float meter_sum[AMY_NCHANS][AMY_BLOCK_SIZE];     /* this block */
static volatile float meter_peak[AMY_NCHANS];
static void (*tap_prev)(uint16_t, SAMPLE *, uint16_t);

/* cc.c's CUSTOM render hands over presets that are ours. */
bool tulip_tap_render(SAMPLE *buf, uint16_t osc, SAMPLE *max)
{
    int c = synth[osc]->preset - TAP_PRESET;
    if (c < 0 || c >= 2 * TAP_SLOTS)
        return false;
    int slot = c >> 1;
    c &= 1;
    *max = 0;
    if (AMY_IS_SET(synth[osc]->note_off_clock))
        return true;                    /* let go of: silent, so it ends */
    if (c >= AMY_NCHANS)
        c = 0;
    const SAMPLE *in = tap_block[slot] + c * AMY_BLOCK_SIZE;
    /* SMULR7 keeps every bit; the MULn_SS family drops to 12 of them */
    SAMPLE a = F2S(msynth[osc]->amp);
    for (int i = 0; i < AMY_BLOCK_SIZE; i++)
        buf[i] = SMULR7(a, in[i]);
    tap_read[slot] = true;
    *max = F2S(1.0f);                   /* never reaped for being quiet */
    return true;
}

static void tap_take(uint16_t bus, SAMPLE *buf)
{
    if (bus == 0) {
        /* the readers are done with the last block: start this one */
        tap_on = 0;
        for (int s = 0; s < TAP_SLOTS; s++) {
            if (tap_read[s])
                tap_on |= 1u << s;
            tap_read[s] = false;
        }
        memset(tap_block, 0, sizeof(tap_block));
        if (tap_on)
            tap_blocks++;
    }
    if (bus >= TAP_BUSES)
        return;
    int want = -1, hear = -1;
    for (int s = 0; s < TAP_SLOTS && want < 0; s++)
        if (tap_mask[s] >> bus & 1) {
            if (tap_beat[s].on)
                hear = s;
            if (tap_on >> s & 1)
                want = s;
        }
    /* The bus's own volume, its fades and all. */
    float base = tap_base[bus] > 0.0f ? tap_base[bus] : 1.0f;
    float g1 = amy_global.volume[bus] / base;
    if (g1 > 100.0f)
        g1 = 100.0f;
    if (hear >= 0) {
        /* as loud as it would be in the mix, where a bus is a tenth */
        float g = 0.05f * g1;
        for (int i = 0; i < AMY_BLOCK_SIZE; i++)
            bt_hear(&tap_heard[hear], &tap_ear[bus],
                    g * (S2F(buf[i]) + S2F(buf[i + (AMY_NCHANS - 1) * AMY_BLOCK_SIZE])));
    }
    if (bus == amy_global.highest_bus)
        for (int s = 0; s < TAP_SLOTS; s++) {
            if (tap_beat[s].on)
                bt_block(&tap_beat[s], &tap_heard[s]);
            memset(&tap_heard[s], 0, sizeof tap_heard[s]);
        }
    float m0 = tap_mix[bus], m1 = want >= 0 ? 1.0f : 0.0f;
    if (m0 == 0.0f && m1 == 0.0f)
        return;
    float g0 = m0 > 0.0f ? tap_gain[bus] : g1;
    if (m0 == 0.0f)
        tap_slot[bus] = (uint8_t)want;
    else if (want != tap_slot[bus])
        m1 = 0.0f;                  /* out of the old one before the new */
    tap_mix[bus] = m1;
    tap_gain[bus] = g1;
    /* across a block, so neither end is a click */
    SAMPLE *to = tap_block[tap_slot[bus]];
    SAMPLE out = F2S(m0 * g0), left = F2S(1.0f - m0);
    SAMPLE dout = (F2S(m1 * g1) - out) / AMY_BLOCK_SIZE;
    SAMPLE dleft = (F2S(1.0f - m1) - left) / AMY_BLOCK_SIZE;
    bool same = m0 == m1;
    for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
        out += dout;
        left += dleft;
        for (int c = 0; c < AMY_NCHANS; c++) {
            SAMPLE *s = &buf[i + c * AMY_BLOCK_SIZE];
            to[i + c * AMY_BLOCK_SIZE] += SMULR7(out, *s);
            *s = same ? 0 : SMULR7(left, *s);
        }
    }
}

/* After the taking, so a bus somebody has taken is silent here and the one
 * it comes out of is not: a mask of both is what is heard. */
static void meter_block(uint16_t bus, const SAMPLE *buf)
{
    if (bus == 0)
        memset(meter_sum, 0, sizeof(meter_sum));
    if (bus < TAP_BUSES && (meter_mask >> bus & 1)) {
        float g = 0.1f * amy_global.volume[bus];
        for (int c = 0; c < AMY_NCHANS; c++)
            for (int i = 0; i < AMY_BLOCK_SIZE; i++)
                meter_sum[c][i] += g * S2F(buf[i + c * AMY_BLOCK_SIZE]);
    }
    if (bus == amy_global.highest_bus)
        for (int c = 0; c < AMY_NCHANS; c++) {
            float p = meter_peak[c];
            for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
                float v = meter_sum[c][i] < 0 ? -meter_sum[c][i] : meter_sum[c][i];
                if (v > p)
                    p = v;
            }
            meter_peak[c] = p;
        }
}

static void tap_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    if (tap_prev)
        tap_prev(bus, buf, len);
    bool before = meter_before;
    if (meter_mask && before)
        meter_block(bus, buf);
    tap_take(bus, buf);
    if (meter_mask && !before)
        meter_block(bus, buf);
}

/* media.c's rule: only an empty slot means it was taken from us */
static void tap_hook_in(void)
{
    if (!tap_hooked || amy_global.config.amy_external_bus_postprocess_hook == NULL) {
        tap_hooked = true;
        tap_prev = amy_global.config.amy_external_bus_postprocess_hook;
        amy_global.config.amy_external_bus_postprocess_hook = tap_hook;
    }
}

static mp_obj_t c_bus_meter(size_t n_args, const mp_obj_t *args)
{
    uint32_t m = (uint32_t)mp_obj_get_int_truncated(args[0]);
    bool before = n_args > 1 && mp_obj_is_true(args[1]);
    if (m)
        tap_hook_in();
    float l = meter_peak[0], r = meter_peak[AMY_NCHANS - 1];
    for (int c = 0; c < AMY_NCHANS; c++)
        meter_peak[c] = 0;
    if (m != meter_mask || before != meter_before) {
        meter_mask = m;
        meter_before = before;
        l = r = 0;
    }
    mp_obj_t t[2] = {mp_obj_new_float((mp_float_t)l), mp_obj_new_float((mp_float_t)r)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_bus_meter_obj, 1, 2, c_bus_meter);

static mp_obj_t c_bus_tap(mp_obj_t slot, mp_obj_t mask)
{
    int s = mp_obj_get_int(slot);
    if (s < 0 || s >= TAP_SLOTS)
        mp_raise_ValueError(MP_ERROR_TEXT("slot out of range"));
    uint32_t m = (uint32_t)mp_obj_get_int_truncated(mask);
    if (m && !tulip_custom_install())
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("AMY's custom oscillator is taken"));
    if (m)
        tap_hook_in();
    tap_mask[s] = m;
    if (!m)
        tap_beat[s].on = false;     /* the next app starts afresh */
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_bus_tap_obj, c_bus_tap);

static mp_obj_t c_bus_base(mp_obj_t bus, mp_obj_t v)
{
    int b = mp_obj_get_int(bus);
    if (b < 0 || b >= TAP_BUSES)
        mp_raise_ValueError(MP_ERROR_TEXT("bus out of range"));
    tap_base[b] = (float)mp_obj_get_float(v);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_bus_base_obj, c_bus_base);

static mp_obj_t c_bus_beat(mp_obj_t slot)
{
    int s = mp_obj_get_int(slot);
    if (s < 0 || s >= TAP_SLOTS)
        mp_raise_ValueError(MP_ERROR_TEXT("slot out of range"));
    return bt_ask(&tap_beat[s]);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_bus_beat_obj, c_bus_beat);

static mp_obj_t c_bus_bar(mp_obj_t slot)
{
    int s = mp_obj_get_int(slot);
    if (s < 0 || s >= TAP_SLOTS)
        mp_raise_ValueError(MP_ERROR_TEXT("slot out of range"));
    return bt_bar(&tap_beat[s]);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_bus_bar_obj, c_bus_bar);

static mp_obj_t c_bus_stats(void)
{
    mp_obj_t t[2] = {mp_obj_new_int_from_uint(tap_on),
                     mp_obj_new_int_from_uint(tap_blocks)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_bus_stats_obj, c_bus_stats);

static const mp_rom_map_elem_t c_bus_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_bus)},
    {MP_ROM_QSTR(MP_QSTR_tap),      MP_ROM_PTR(&c_bus_tap_obj)},
    {MP_ROM_QSTR(MP_QSTR_base),     MP_ROM_PTR(&c_bus_base_obj)},
    {MP_ROM_QSTR(MP_QSTR_beat),     MP_ROM_PTR(&c_bus_beat_obj)},
    {MP_ROM_QSTR(MP_QSTR_bar),      MP_ROM_PTR(&c_bus_bar_obj)},
    {MP_ROM_QSTR(MP_QSTR_meter),    MP_ROM_PTR(&c_bus_meter_obj)},
    {MP_ROM_QSTR(MP_QSTR_stats),    MP_ROM_PTR(&c_bus_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_PRESET),   MP_ROM_INT(TAP_PRESET)},
    {MP_ROM_QSTR(MP_QSTR_SLOTS),    MP_ROM_INT(TAP_SLOTS)},
};
static MP_DEFINE_CONST_DICT(c_bus_globals, c_bus_globals_table);

const mp_obj_module_t c_bus_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_bus_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_bus, c_bus_module);
