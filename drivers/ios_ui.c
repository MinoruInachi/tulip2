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
#include <stdlib.h>

#include "py/obj.h"
#include "py/runtime.h"

void tulip_ios_bar_tick(void);
void tulip_ios_screen(int *w, int *h);
extern int tulip_ios_pad_taps;
extern int tulip_ios_reboot_asked;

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

/* c_ios.reboot_asked() -> True once, after the bar's reboot key was
 * pressed. A LATCH read and cleared here rather than a callback, for
 * pad_taps' reason: UIKit cannot reach Python, and a press during a
 * frame the VM was busy in should still arrive. */
static mp_obj_t c_ios_reboot_asked(void)
{
    int n = tulip_ios_reboot_asked;
    tulip_ios_reboot_asked = 0;
    return mp_obj_new_bool(n);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_reboot_asked_obj, c_ios_reboot_asked);

/* c_ios.quit() — end the process, which on iOS is the only reboot there
 * is. SDL DELIBERATELY does not exit when the machine's main returns
 * ("we don't actually exit to support applications that do setup in
 * their main function", SDL_uikitappdelegate.m), so returning leaves a
 * live app with a dead machine on the glass — which is what a black
 * screen after a fed REPL turned out to be. And restarting the VM in
 * place cannot work either: surfer's re-init reuses the hal it already
 * has (modsurfer.c's `if (inited)` branch), so the framebuffer would
 * keep the shape it was allocated with and composing the new one into
 * it would write past its end. Ending the process is what is left; iOS
 * puts the user on the home screen and the next tap boots the machine
 * the other way up. */
static mp_obj_t c_ios_quit(void)
{
    exit(0);
    return mp_const_none;       /* unreachable */
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_ios_quit_obj, c_ios_quit);

static const mp_rom_map_elem_t c_ios_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_ios)},
    {MP_ROM_QSTR(MP_QSTR_tick), MP_ROM_PTR(&c_ios_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_screen), MP_ROM_PTR(&c_ios_screen_obj)},
    {MP_ROM_QSTR(MP_QSTR_pad_taps), MP_ROM_PTR(&c_ios_pad_taps_obj)},
    {MP_ROM_QSTR(MP_QSTR_reboot_asked), MP_ROM_PTR(&c_ios_reboot_asked_obj)},
    {MP_ROM_QSTR(MP_QSTR_quit), MP_ROM_PTR(&c_ios_quit_obj)},
};
static MP_DEFINE_CONST_DICT(c_ios_module_globals, c_ios_globals_table);

const mp_obj_module_t c_ios_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_ios_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_ios, c_ios_module);
