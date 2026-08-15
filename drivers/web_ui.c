/* c_web — what the PAGE knows and the machine has to be told.
 *
 * One function today: the size of the canvas the machine will be drawn
 * into. It exists because on this target the screen is not a panel with
 * a datasheet, it is whatever browser window somebody opened — a phone
 * held upright, a laptop, half a laptop beside a text editor — and the
 * only thing that knows is the page.
 *
 * THE SPLIT IS THE MIDI MENUS' AND THE DROP HANDLER'S: the page reads
 * the browser, and Python decides what to do about it. index.html sizes
 * the canvas and publishes `__tulip_screen`; ui.py asks for it before
 * surfer.init and sizes the machine to it. The page never lays anything
 * out, and this file never touches the DOM beyond reading that one
 * value.
 *
 * A CSS PIXEL IS A POINT and that is not an approximation being waved
 * through: it is defined as 1/96 inch at arm's length and lands at
 * about 1/160 inch of physical screen on a phone (devicePixelRatio 3),
 * which is exactly what ui.SCALE calls a point. So the answer is
 * reported at 160 dpi and comes back 1.0 — chrome sized in points is
 * chrome sized in canvas pixels here, and the browser does the retina
 * scaling underneath us.
 *
 * EM_JS rather than EM_ASM, for fs_web.c's reason: the webassembly port
 * compiles -std=c99 and EM_ASM is a GNU extension that hard-errors
 * outside -std=gnu*.
 */
#include <emscripten.h>

#include "py/obj.h"
#include "py/runtime.h"

EM_JS(int, tulip_web_screen_w, (void), {
    var s = globalThis.__tulip_screen;
    return (s && s[0]) ? s[0] : 0;
});

EM_JS(int, tulip_web_screen_h, (void), {
    var s = globalThis.__tulip_screen;
    return (s && s[1]) ? s[1] : 0;
});

/* c_web.screen() -> (w, h, dpi) in CSS pixels, or (0, 0, 0) if the page
 * has not published a size — an older index.html, or this module loaded
 * some other way. ui.py reads a zero as "not this target" and moves on
 * to its default, which is the 1024x600 every build had before. */
static mp_obj_t c_web_screen(void)
{
    int w = tulip_web_screen_w();
    int h = tulip_web_screen_h();
    mp_obj_t t[3] = {MP_OBJ_NEW_SMALL_INT(w), MP_OBJ_NEW_SMALL_INT(h),
                     MP_OBJ_NEW_SMALL_INT(w > 0 && h > 0 ? 160 : 0)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_web_screen_obj, c_web_screen);

static const mp_rom_map_elem_t c_web_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_web)},
    {MP_ROM_QSTR(MP_QSTR_screen), MP_ROM_PTR(&c_web_screen_obj)},
};
static MP_DEFINE_CONST_DICT(c_web_module_globals, c_web_globals_table);

const mp_obj_module_t c_web_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_web_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_web, c_web_module);
