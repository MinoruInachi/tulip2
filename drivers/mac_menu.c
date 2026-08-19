/* c_macmenu — the MicroPython half of the mac Devices menu.
 *
 * The menu itself is drivers/mac_menu.m; this file exists SEPARATELY
 * from it for drivers/nes.c's reason, which is worth restating because
 * getting it wrong fails silently: MicroPython's QSTR scan only walks
 * .c sources, and the Objective-C side reaches the link as a pre-built
 * archive the build never preprocesses. A MP_REGISTER_MODULE over there
 * would compile, link, and leave `import c_macmenu` answering
 * ImportError with nothing anywhere to say why.
 *
 * Everything here is a pass-through. What a choice MEANS is
 * python/audiodev.py's.
 */
#include "py/obj.h"
#include "py/runtime.h"
#include <string.h>

#if defined(MACOS)

#include "mac_menu.h"

/* c_macmenu.install() -> bool — build the menu, once. False where there
 * is no menu bar to join (a headless run), which is not an error. */
static mp_obj_t c_macmenu_install(void)
{
    tulip_menu_install();
    return mp_obj_new_bool(tulip_menu_installed());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_macmenu_install_obj, c_macmenu_install);

/* c_macmenu.taken() -> (kind, index) or None. Polled from the host tick;
 * the ask is what clears it. */
static mp_obj_t c_macmenu_taken(void)
{
    int32_t kind, index;
    if (!tulip_menu_taken(&kind, &index)) return mp_const_none;
    mp_obj_t t[2] = {mp_obj_new_int(kind), mp_obj_new_int(index)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_macmenu_taken_obj, c_macmenu_taken);

/* c_macmenu.rows(kind) -> [(title, checked, enabled), ...]
 *
 * What that submenu really holds, after the same rebuild pulling it down
 * would cause. taskbar.layout()'s contract: the menu is AppKit's, so a
 * test that recomputed the rows would only ever agree with itself. */
static mp_obj_t c_macmenu_rows(mp_obj_t kind_in)
{
    int32_t kind = mp_obj_get_int(kind_in);
    uint32_t n = tulip_menu_row_count(kind);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    char buf[256];
    bool checked, enabled;
    for (uint32_t i = 0; i < n; i++) {
        if (!tulip_menu_row(kind, i, buf, sizeof(buf), &checked, &enabled)) break;
        mp_obj_t row[3] = {mp_obj_new_str(buf, strlen(buf)),
                           mp_obj_new_bool(checked), mp_obj_new_bool(enabled)};
        mp_obj_list_append(list, mp_obj_new_tuple(3, row));
    }
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_macmenu_rows_obj, c_macmenu_rows);

/* c_macmenu.pick(kind, index) — as though the menu had been clicked. */
static mp_obj_t c_macmenu_pick(mp_obj_t kind_in, mp_obj_t index_in)
{
    tulip_menu_pick(mp_obj_get_int(kind_in), mp_obj_get_int(index_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_macmenu_pick_obj, c_macmenu_pick);

static const mp_rom_map_elem_t c_macmenu_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_macmenu)},
    {MP_ROM_QSTR(MP_QSTR_install), MP_ROM_PTR(&c_macmenu_install_obj)},
    {MP_ROM_QSTR(MP_QSTR_taken), MP_ROM_PTR(&c_macmenu_taken_obj)},
    {MP_ROM_QSTR(MP_QSTR_rows), MP_ROM_PTR(&c_macmenu_rows_obj)},
    {MP_ROM_QSTR(MP_QSTR_pick), MP_ROM_PTR(&c_macmenu_pick_obj)},
};
static MP_DEFINE_CONST_DICT(c_macmenu_globals, c_macmenu_globals_table);

const mp_obj_module_t c_macmenu_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_macmenu_globals,
};

MP_REGISTER_MODULE(MP_QSTR_c_macmenu, c_macmenu_module);

#endif /* MACOS */
