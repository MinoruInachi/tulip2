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
void tulip_ios_screen(int *w, int *h);
extern int tulip_ios_pad_taps;

static mp_obj_t c_ios_tick(void)
{
    tulip_ios_bar_tick();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_tick_obj, c_ios_tick);

/* c_ios.screen() -> (w, h, dpi), the viewport in UIKit POINTS and what
 * one of them is worth. Asked by ui.py BEFORE surfer.init, which is the
 * whole reason it exists: the machine is sized to the phone rather than
 * the phone being letterboxed around a 1024x600 machine.
 *
 * 163 is Apple's own nominal point — 1/163 inch — and ui.SCALE quantises
 * that to exactly 1.0, so a point here is a pixel and chrome sized in
 * points comes out the size it was designed. An iPad's point is coarser
 * still (132/inch), which makes the same chrome physically bigger, which
 * is right for a screen held further away.
 */
static mp_obj_t c_ios_screen(void)
{
    int w = 0, h = 0;
    tulip_ios_screen(&w, &h);
    mp_obj_t t[3] = {MP_OBJ_NEW_SMALL_INT(w), MP_OBJ_NEW_SMALL_INT(h),
                     MP_OBJ_NEW_SMALL_INT(163)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_screen_obj, c_ios_screen);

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
    {MP_ROM_QSTR(MP_QSTR_screen), MP_ROM_PTR(&c_ios_screen_obj)},
    {MP_ROM_QSTR(MP_QSTR_pad_taps), MP_ROM_PTR(&c_ios_pad_taps_obj)},
};
static MP_DEFINE_CONST_DICT(c_ios_module_globals, c_ios_globals_table);

const mp_obj_module_t c_ios_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_ios_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_ios, c_ios_module);
