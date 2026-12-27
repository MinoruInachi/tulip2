/* c_bus -- one app's sound as another app's input.
 *
 *   tap(mask)    take these AMY buses out of the mix, for whoever reads them
 *   stats()      (being read, blocks taken)
 *
 * AMY has no way to send one bus into another. This is one: the bus
 * postprocess hook, which sees each bus finished and about to be mixed,
 * adds the ones in the mask together here and silences them, and an
 * oscillator with wave=CUSTOM and preset=TAP_LEFT or TAP_RIGHT plays the
 * sum on the next block, 64 samples later. It is an ordinary oscillator, so
 * it has a filter, a pan and a bus with effects. synth.tap() is the API,
 * and what works out which buses are an app's.
 *
 * NOTHING IS TAKEN UNLESS IT IS BEING READ. The hook looks at whether one
 * of those oscillators rendered this block; if not, the buses are mixed as
 * they always were. So a reader that is muted, crashed or quit gives the
 * sound back with nobody having to say so.
 *
 * AMY renders every oscillator before it mixes, on whichever cores, so the
 * hook and the readers are never at the block at the same time. */
#include <string.h>

#include "py/obj.h"
#include "py/runtime.h"

#include "amy.h"

#define TAP_PRESET 100          /* left; right is the next. cc.c has 0..3 */

extern bool tulip_custom_install(void);         /* cc.c */

static SAMPLE tap_block[AMY_BLOCK_SIZE * AMY_NCHANS];
static SAMPLE tap_sum[AMY_BLOCK_SIZE * AMY_NCHANS];
static volatile uint32_t tap_mask;
static volatile bool tap_read;          /* somebody rendered this block */
static bool tap_on;                     /* ...as of the start of the mix */
static uint32_t tap_blocks;
static bool tap_hooked;
/* Per bus, how much is taken (0 or 1, or on its way) and at what gain. */
static float tap_mix[32], tap_gain[32];
static void (*tap_prev)(uint16_t, SAMPLE *, uint16_t);

/* cc.c's CUSTOM render hands over presets that are ours. */
bool tulip_tap_render(SAMPLE *buf, uint16_t osc, SAMPLE *max)
{
    int c = synth[osc]->preset - TAP_PRESET;
    if (c < 0 || c > 1)
        return false;
    *max = 0;
    if (AMY_IS_SET(synth[osc]->note_off_clock))
        return true;                    /* let go of: silent, so it ends */
    if (c >= AMY_NCHANS)
        c = 0;
    const SAMPLE *in = tap_block + c * AMY_BLOCK_SIZE;
    /* SMULR7 keeps every bit; the MULn_SS family drops to 12 of them */
    SAMPLE a = F2S(msynth[osc]->amp);
    for (int i = 0; i < AMY_BLOCK_SIZE; i++)
        buf[i] = SMULR7(a, in[i]);
    tap_read = true;
    *max = F2S(1.0f);                   /* never reaped for being quiet */
    return true;
}

static void tap_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    if (tap_prev)
        tap_prev(bus, buf, len);
    if (bus == 0) {
        tap_on = tap_read;
        tap_read = false;
        if (tap_on) {
            memset(tap_sum, 0, sizeof(tap_sum));
            tap_blocks++;
        }
    }
    if (bus < 32) {
        /* The gain is the bus's own volume without the master in it: the
         * reader's bus has the master on it already. */
        float master = amy_global.volume[0];
        float g1 = master > 0.0f ? amy_global.volume[bus] / master : 0.0f;
        if (g1 > 100.0f)
            g1 = 100.0f;
        float m1 = (tap_on && (tap_mask >> bus & 1)) ? 1.0f : 0.0f;
        float m0 = tap_mix[bus], g0 = m0 > 0.0f ? tap_gain[bus] : g1;
        tap_mix[bus] = m1;
        tap_gain[bus] = g1;
        if (m0 > 0.0f || m1 > 0.0f) {
            /* across a block, so neither end is a click */
            SAMPLE out = F2S(m0 * g0), left = F2S(1.0f - m0);
            SAMPLE dout = (F2S(m1 * g1) - out) / AMY_BLOCK_SIZE;
            SAMPLE dleft = (F2S(1.0f - m1) - left) / AMY_BLOCK_SIZE;
            bool same = m0 == m1;
            for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
                out += dout;
                left += dleft;
                for (int c = 0; c < AMY_NCHANS; c++) {
                    SAMPLE *s = &buf[i + c * AMY_BLOCK_SIZE];
                    tap_sum[i + c * AMY_BLOCK_SIZE] += SMULR7(out, *s);
                    *s = same ? 0 : SMULR7(left, *s);
                }
            }
        }
    }
    if (bus == amy_global.highest_bus && tap_on)
        memcpy(tap_block, tap_sum, sizeof(tap_block));
    else if (bus == amy_global.highest_bus)
        memset(tap_block, 0, sizeof(tap_block));
}

static mp_obj_t c_bus_tap(mp_obj_t mask)
{
    uint32_t m = (uint32_t)mp_obj_get_int_truncated(mask);
    if (m && !tulip_custom_install())
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("AMY's custom oscillator is taken"));
    /* media.c's rule: only an empty slot means it was taken from us */
    if (m && (!tap_hooked || amy_global.config.amy_external_bus_postprocess_hook == NULL)) {
        tap_hooked = true;
        tap_prev = amy_global.config.amy_external_bus_postprocess_hook;
        amy_global.config.amy_external_bus_postprocess_hook = tap_hook;
    }
    tap_mask = m;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_bus_tap_obj, c_bus_tap);

static mp_obj_t c_bus_stats(void)
{
    mp_obj_t t[2] = {mp_obj_new_bool(tap_on && tap_mask),
                     mp_obj_new_int_from_uint(tap_blocks)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_bus_stats_obj, c_bus_stats);

static const mp_rom_map_elem_t c_bus_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_bus)},
    {MP_ROM_QSTR(MP_QSTR_tap),      MP_ROM_PTR(&c_bus_tap_obj)},
    {MP_ROM_QSTR(MP_QSTR_stats),    MP_ROM_PTR(&c_bus_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_TAP_LEFT),  MP_ROM_INT(TAP_PRESET)},
    {MP_ROM_QSTR(MP_QSTR_TAP_RIGHT), MP_ROM_INT(TAP_PRESET + 1)},
};
static MP_DEFINE_CONST_DICT(c_bus_globals, c_bus_globals_table);

const mp_obj_module_t c_bus_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_bus_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_bus, c_bus_module);
