/* The user filesystem in the browser: emscripten's IDBFS, so files
 * survive a reload. This is tulipcc's approach (tulip/web/main.c), moved
 * out of the host's C main and into a module tulip2 can call.
 *
 * The whole thing exists because emscripten's default MEMFS is RAM: a
 * file written at the Tulip prompt is gone on refresh. IDBFS is the same
 * POSIX filesystem backed by IndexedDB, with two explicit sync points —
 * syncfs(true) reads the store into memory, syncfs(false) writes it back.
 *
 * Both are ASYNCHRONOUS, and this build has no ASYNCIFY (deliberately —
 * a suspend inside the VM wedges it), so Python cannot wait for either.
 * mount() therefore parks a flag on globalThis when the initial load
 * lands, and the host page spins on ready() before importing tulip. That
 * is stricter than tulipcc, which boots into a filesystem that may still
 * be filling.
 *
 * autoPersist:true is set the way tulipcc sets it, and like tulipcc we do
 * not trust it: tulip.py also calls sync() on a frame divider.
 *
 * EM_JS, not tulipcc's EM_ASM: the webassembly port compiles -std=c99
 * with no CFLAGS_EXTRA hook to override it, and EM_ASM is a GNU-extension
 * macro that hard-errors outside -std=gnu*. EM_JS has no such limit.
 */
#include <emscripten.h>

#include "py/obj.h"
#include "py/runtime.h"

EM_JS(void, tulip_fs_mount, (const char *path), {
    var p = UTF8ToString(path);
    globalThis.__tulip_fs_ready = false;
    try {
        FS.mkdir(p);
    } catch (e) {
        // already there: a remount within the same page load
    }
    try {
        FS.mount(IDBFS, {autoPersist: true}, p);
    } catch (e) {
        // already mounted — keep it, and fall through to the load, which
        // is idempotent
    }
    FS.syncfs(true, function(err) {
        if (err)
            console.error("tulip: IDBFS load failed", err);
        globalThis.__tulip_fs_ready = true;
    });
});

EM_JS(int, tulip_fs_ready, (void), {
    return globalThis.__tulip_fs_ready ? 1 : 0;
});

/* Files dragged onto the page, on their way in.
 *
 * A dropped file is two separate facts and they belong to two different
 * languages. That one ARRIVED, and what is IN it, are the browser's — a
 * DataTransfer is not reachable from wasm, so only the page can read the
 * bytes. But WHERE it lands is Tulip's, so the page never names a path:
 * it calls globalThis.__tulip_drop(relative_path, bytes) and this stages
 * it under the directory PYTHON asked for, which python/fs.py then
 * empties into the working directory. Exactly the split the MIDI menus
 * make — read the browser in JS, change Tulip through Python.
 *
 * The staging directory is deliberately OUTSIDE the IDBFS mount (/tmp is
 * MEMFS): a syncfs landing mid-drop would otherwise write a half-handled
 * file into IndexedDB and leave it there for the next boot to find, and
 * an orphan in the user's own directory is worse than no drop at all.
 *
 * Every path component is filtered here rather than in the page, because
 * this is the boundary: `..` out of the staging directory is the one
 * thing a filename must never be able to say, and a dropped FOLDER's
 * entries carry whatever the dropper's filesystem had in them.
 */
EM_JS(void, tulip_fs_drop_setup, (const char *dir), {
    var root = UTF8ToString(dir);
    globalThis.__tulip_drop = function (rel, bytes) {
        try {
            var parts = String(rel).split("/").filter(function (p) {
                return p && p !== "." && p !== "..";
            });
            if (!parts.length)
                return false;
            var name = parts.pop();
            var dirs = root.split("/").filter(Boolean).concat(parts);
            var grown = "";
            for (var i = 0; i < dirs.length; i++) {
                grown += "/" + dirs[i];
                try {
                    FS.mkdir(grown);
                } catch (e) {
                    // already there
                }
            }
            FS.writeFile(grown + "/" + name, bytes);
            return true;
        } catch (e) {
            console.error("tulip: drop failed", rel, e);
            return false;
        }
    };
});

EM_JS(void, tulip_fs_sync, (void), {
    FS.syncfs(false, function(err) {
        if (err)
            console.error("tulip: IDBFS store failed", err);
    });
});

/* Flush, and reload the page ONLY ONCE THE WRITE HAS LANDED.
 *
 * This is what `reboot` means on web: the page is the machine, so
 * restarting it is a reload. But syncfs is ASYNCHRONOUS — tulip_fs_sync
 * above returns the moment it is issued — so a reload placed beside a
 * sync races it and loses whatever the session just saved. A reboot is
 * exactly the moment that is unaffordable, so the reload goes INSIDE the
 * callback, which is what the callback is for.
 *
 * An error is logged and the reload happens anyway: a store that will
 * not write is a reason to say so, not a reason to strand somebody on a
 * page they asked to restart. */
EM_JS(void, tulip_fs_reload, (void), {
    FS.syncfs(false, function(err) {
        if (err)
            console.error("tulip: IDBFS store failed before reload", err);
        location.reload();
    });
});

static mp_obj_t c_fs_mount(mp_obj_t path_in)
{
    tulip_fs_mount(mp_obj_str_get_str(path_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_fs_mount_obj, c_fs_mount);

/* True once the initial syncfs(true) has landed. The host page waits on
 * this before booting tulip, so `ls` at the first prompt is the truth. */
static mp_obj_t c_fs_ready(void)
{
    return mp_obj_new_bool(tulip_fs_ready());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_fs_ready_obj, c_fs_ready);

/* Install the page's drop hook, staging under `dir`. Naming the
 * directory from Python keeps one source of truth for it: fs.py is what
 * empties it again. */
static mp_obj_t c_fs_drop_setup(mp_obj_t dir_in)
{
    tulip_fs_drop_setup(mp_obj_str_get_str(dir_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_fs_drop_setup_obj, c_fs_drop_setup);

/* Push memory -> IndexedDB. Cheap when nothing changed, so a frame
 * divider calling this is fine; the alternative is losing the last edits
 * when the tab closes. */
static mp_obj_t c_fs_sync(void)
{
    tulip_fs_sync();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_fs_sync_obj, c_fs_sync);

/* Web's reboot: flush, then reload the page. Does not return. */
static mp_obj_t c_fs_reload(void)
{
    tulip_fs_reload();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_fs_reload_obj, c_fs_reload);

static const mp_rom_map_elem_t c_fs_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_fs)},
    {MP_ROM_QSTR(MP_QSTR_mount), MP_ROM_PTR(&c_fs_mount_obj)},
    {MP_ROM_QSTR(MP_QSTR_ready), MP_ROM_PTR(&c_fs_ready_obj)},
    {MP_ROM_QSTR(MP_QSTR_drop_setup), MP_ROM_PTR(&c_fs_drop_setup_obj)},
    {MP_ROM_QSTR(MP_QSTR_sync), MP_ROM_PTR(&c_fs_sync_obj)},
    {MP_ROM_QSTR(MP_QSTR_reload), MP_ROM_PTR(&c_fs_reload_obj)},
};
static MP_DEFINE_CONST_DICT(c_fs_module_globals, c_fs_globals_table);

const mp_obj_module_t c_fs_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_fs_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_fs, c_fs_module);
