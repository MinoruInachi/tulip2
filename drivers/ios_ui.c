/* c_ios — the iOS host's chrome, from Python.
 *
 * The bar itself is UIKit and lives in ios_bar.m; this is the thin part
 * MicroPython can see, and it is a SEPARATE .c FILE for the build's
 * reason rather than a design one: MP's build compiles .c only and the
 * QSTR scan walks usermod SOURCES, so a module that lives in a .m is a
 * module whose names never reach the firmware (amy's macos_midi.m and
 * miniaudio ride the same split).
 *
 * Two functions, and both exist because a button in UIKit cannot reach
 * Python by itself:
 *   c_ios.tick()      let the bar re-place itself (the keyboard moved,
 *                     the device rotated) — tulip.py calls it per frame
 *   c_ios.pad_taps()  how many times the pad button was pressed since
 *                     the last ask. vpad.py is Python, so the button
 *                     counts and Python acts, which is also what makes
 *                     the press survive a frame the VM was busy in.
 */
#include "py/obj.h"
#include "py/runtime.h"

void tulip_ios_bar_tick(void);
extern int tulip_ios_pad_taps;

static mp_obj_t c_ios_tick(void)
{
    tulip_ios_bar_tick();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_tick_obj, c_ios_tick);

static mp_obj_t c_ios_pad_taps(void)
{
    int n = tulip_ios_pad_taps;
    tulip_ios_pad_taps = 0;
    return MP_OBJ_NEW_SMALL_INT(n);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_pad_taps_obj, c_ios_pad_taps);

static const mp_rom_map_elem_t c_ios_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_ios)},
    {MP_ROM_QSTR(MP_QSTR_tick), MP_ROM_PTR(&c_ios_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_pad_taps), MP_ROM_PTR(&c_ios_pad_taps_obj)},
};
static MP_DEFINE_CONST_DICT(c_ios_module_globals, c_ios_globals_table);

const mp_obj_module_t c_ios_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_ios_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_ios, c_ios_module);
