/* MIDI in the browser: the Web MIDI API, behind the same shape c_amy
 * offers on the other two targets.
 *
 * `python/midi.py` wants four things from a backend — take a message,
 * put one on the wire, inject one as if it had arrived, and say whether
 * the hook is live. c_amy provides them on device and desktop; this
 * provides them here, so midi.add()/send()/inject() work in a tab with
 * no change above this line.
 *
 * THE QUEUE LIVES IN JAVASCRIPT, and that is the interesting decision.
 * The other two targets need drivers/midi_q.h because their MIDI arrives
 * on somebody else's THREAD — a FreeRTOS task, a CoreMIDI callback — and
 * MicroPython is not reentrant, so the ring exists to get the bytes
 * across a thread boundary without touching the VM. A browser has no
 * such boundary: JS is single-threaded, `onmidimessage` can only run
 * when the stack is empty, and by the time we look, nothing is in
 * flight. So the queue is a plain JS array and C pulls from it once a
 * frame. No lock, no ring, and no second copy of the ordering rules.
 *
 * It also means NO exported C entry point is needed: JS never calls in,
 * we call out. That matters here because this is a usermod and adding
 * names to EXPORTED_FUNCTIONS from one would be its own fight.
 *
 * EM_JS and not EM_ASM, for the reason fs_web.c gives: the webassembly
 * port compiles -std=c99 and EM_ASM hard-errors outside -std=gnu*.
 */
#include <stdint.h>
#include <string.h>

#include "emscripten.h"
#include "py/obj.h"
#include "py/runtime.h"
#include "py/mphal.h"

#define MIDI_WEB_MSG 8

/* Ask the browser for MIDI. Returns at once; access arrives on a promise
 * and the ports are wired when it does, so a caller polls ports().
 *
 * A permission prompt may appear — Chrome asks even without sysex — and
 * the user may say no. Nothing here can wait for that answer (no
 * ASYNCIFY, deliberately), which is exactly why this is arranged as
 * "start it and look later" rather than a function that returns success.
 *
 * The queue is BOUNDED and drops the oldest. A tab left running with a
 * clock source plugged in and nothing draining would otherwise grow an
 * array until the page died. */
EM_JS(void, midi_web_start_js, (void), {
    if (globalThis.__tulip_midi_started) {
        return;
    }
    globalThis.__tulip_midi_started = 1;
    globalThis.__tulip_midi_q = [];
    globalThis.__tulip_midi_out = [];
    globalThis.__tulip_midi_err = "";
    if (!navigator.requestMIDIAccess) {
        globalThis.__tulip_midi_err = "this browser has no Web MIDI";
        return;
    }
    navigator.requestMIDIAccess({ sysex: false }).then(function (access) {
        globalThis.__tulip_midi_access = access;
        var wire = function () {
            // Re-apply whatever is SELECTED rather than reopening
            // everything: a port coming or going must not silently undo
            // the choice the user made in the menu.
            var si = globalThis.__tulip_midi_in_sel;
            var so = globalThis.__tulip_midi_out_sel;
            globalThis.__tulip_midi_out = [];
            var i = 0;
            access.inputs.forEach(function (inp) {
                var on = (si === undefined || si < 0 || i === si);
                inp.onmidimessage = on ? function (ev) {
                    var q = globalThis.__tulip_midi_q;
                    // Realtime clock at 24 PPQ fills this fast; a
                    // consumer that stops draining must not take the tab
                    // down with it.
                    if (q.length > 256) { q.shift(); }
                    q.push(Array.from(ev.data));
                } : null;
                i++;
            });
            var j = 0;
            access.outputs.forEach(function (o) {
                if (so === undefined || so < 0 || j === so) {
                    globalThis.__tulip_midi_out.push(o);
                }
                j++;
            });
        };
        wire();
        // Ports come and go while the page is open; rewire on the event
        // rather than making the user reload to plug a keyboard in.
        access.onstatechange = wire;
    }, function (e) {
        globalThis.__tulip_midi_err = "Web MIDI refused: " + e;
    });
});

/* The port NAMES, newline-separated, so Python can build a menu without
 * a proxy object per port. `which` 0 = inputs, 1 = outputs. */
EM_JS(int, midi_web_names_js, (int which, char *buf, int max), {
    var a = globalThis.__tulip_midi_access;
    if (!a) { HEAPU8[buf] = 0; return 0; }
    var names = [];
    (which ? a.outputs : a.inputs).forEach(function (p) { names.push(p.name); });
    var s = names.join("\n");
    var n = 0;
    for (; n < s.length && n < max - 1; n++) { HEAPU8[buf + n] = s.charCodeAt(n); }
    HEAPU8[buf + n] = 0;
    return names.length;
});

/* Choose which port is live. -1 means ALL, which is the default and what
 * the other two targets do (amy's CoreMIDI backend sends to every
 * destination). A browser is the one place you routinely have several
 * and want one, so this exists here and nowhere else. */
EM_JS(void, midi_web_select_js, (int which, int index), {
    var a = globalThis.__tulip_midi_access;
    if (!a) { return; }
    if (which) {
        globalThis.__tulip_midi_out_sel = index;
        globalThis.__tulip_midi_out = [];
        var i = 0;
        a.outputs.forEach(function (o) {
            if (index < 0 || i === index) { globalThis.__tulip_midi_out.push(o); }
            i++;
        });
    } else {
        globalThis.__tulip_midi_in_sel = index;
        var j = 0;
        a.inputs.forEach(function (inp) {
            var on = (index < 0 || j === index);
            inp.onmidimessage = on ? function (ev) {
                var q = globalThis.__tulip_midi_q;
                if (q.length > 256) { q.shift(); }
                q.push(Array.from(ev.data));
            } : null;
            j++;
        });
    }
});

/* One message out of the JS queue into `buf`; 0 when empty. */
EM_JS(int, midi_web_take_js, (uint8_t *buf, int max), {
    var q = globalThis.__tulip_midi_q;
    if (!q || q.length === 0) {
        return 0;
    }
    var m = q.shift();
    var n = m.length < max ? m.length : max;
    for (var i = 0; i < n; i++) {
        HEAPU8[buf + i] = m[i];
    }
    return n;
});

/* Push bytes into the same queue the ports feed — this is what makes
 * midi.inject() mean the same thing here as everywhere else. */
EM_JS(void, midi_web_push_js, (const uint8_t *buf, int len), {
    var q = globalThis.__tulip_midi_q;
    if (!q) {
        return;
    }
    var m = [];
    for (var i = 0; i < len; i++) {
        m.push(HEAPU8[buf + i]);
    }
    if (q.length > 256) { q.shift(); }
    q.push(m);
});

/* Out to every port, which is what amy's own backends do on the other
 * targets (macos_midi.m sends to every CoreMIDI destination). Matching
 * that keeps "send" meaning one thing across the three. */
EM_JS(void, midi_web_out_js, (const uint8_t *buf, int len), {
    var outs = globalThis.__tulip_midi_out;
    if (!outs || outs.length === 0) {
        return;
    }
    var m = [];
    for (var i = 0; i < len; i++) {
        m.push(HEAPU8[buf + i]);
    }
    for (var j = 0; j < outs.length; j++) {
        try { outs[j].send(m); } catch (e) { /* a port that went away */ }
    }
});

EM_JS(int, midi_web_ports_js, (int which), {
    var a = globalThis.__tulip_midi_access;
    if (!a) {
        return -1;                    /* not granted (yet) */
    }
    return which ? a.outputs.size : a.inputs.size;
});

EM_JS(int, midi_web_err_js, (char *buf, int max), {
    var e = globalThis.__tulip_midi_err || "";
    var n = 0;
    for (; n < e.length && n < max - 1; n++) {
        HEAPU8[buf + n] = e.charCodeAt(n);
    }
    HEAPU8[buf + n] = 0;
    return n;
});

/* ------------------------------------------------------------------ */

/* The same two for an exclusive app (exec_jacks.h). The queue has no
 * times in it, so a message is stamped when it is read. */
int tulip_midi_take(uint8_t *out, uint8_t *port, uint32_t *us)
{
    *port = 0;
    *us = (uint32_t)mp_hal_ticks_us();
    return midi_web_take_js(out, 8);
}
void tulip_midi_put(const uint8_t *bytes, int n, uint8_t port)
{
    (void)port;
    midi_web_push_js(bytes, n);
}
void tulip_midi_web_out(const uint8_t *bytes, int n) { midi_web_out_js(bytes, n); }

static mp_obj_t c_midi_start(void)
{
    midi_web_start_js();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_midi_start_obj, c_midi_start);

/* c_midi.midi_in() -> bytes or None. The name matches c_amy's so
 * midi.py needs no branch. */
static mp_obj_t c_midi_midi_in(void)
{
    uint8_t buf[MIDI_WEB_MSG];
    int n = midi_web_take_js(buf, MIDI_WEB_MSG);
    if (n <= 0)
        return mp_const_none;
    return mp_obj_new_bytes(buf, (size_t)n);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_midi_midi_in_obj, c_midi_midi_in);

static mp_obj_t c_midi_midi_out(mp_obj_t buf_in)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(buf_in, &bi, MP_BUFFER_READ);
    if (bi.len)
        midi_web_out_js((const uint8_t *)bi.buf, (int)bi.len);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_midi_midi_out_obj, c_midi_midi_out);

/* The mirror of midi_out: put a message in as if a port had sent it.
 * On the other targets this goes through amy's own receive path so AMY
 * plays it too; here there is no AMY yet, so it reaches the subscribers
 * and nothing else. */
static mp_obj_t c_midi_midi_bytes(mp_obj_t buf_in)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(buf_in, &bi, MP_BUFFER_READ);
    if (bi.len)
        midi_web_push_js((const uint8_t *)bi.buf, (int)bi.len);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_midi_midi_bytes_obj, c_midi_midi_bytes);

/* (inputs, outputs, error) — -1 for the counts until access is granted,
 * which is the state a UI wants to show as "asking" rather than "none". */
static mp_obj_t c_midi_ports(void)
{
    char err[96];
    midi_web_err_js(err, sizeof err);
    mp_obj_t t[3] = {
        MP_OBJ_NEW_SMALL_INT(midi_web_ports_js(0)),
        MP_OBJ_NEW_SMALL_INT(midi_web_ports_js(1)),
        mp_obj_new_str(err, strlen(err)),
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_midi_ports_obj, c_midi_ports);

/* c_midi.names(which) -> (name, ...) for a menu. */
static mp_obj_t c_midi_names(mp_obj_t which_in)
{
    char buf[512];
    int n = midi_web_names_js(mp_obj_get_int(which_in), buf, sizeof buf);
    if (n <= 0)
        return mp_obj_new_tuple(0, NULL);
    mp_obj_t items[16];
    int count = 0;
    char *p = buf;
    while (count < 16 && *p) {
        char *nl = strchr(p, '\n');
        size_t len = nl ? (size_t)(nl - p) : strlen(p);
        items[count++] = mp_obj_new_str(p, len);
        if (!nl)
            break;
        p = nl + 1;
    }
    return mp_obj_new_tuple((size_t)count, items);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_midi_names_obj, c_midi_names);

/* c_midi.select(which, index) — index -1 for all. */
static mp_obj_t c_midi_select(mp_obj_t which_in, mp_obj_t idx_in)
{
    midi_web_select_js(mp_obj_get_int(which_in), mp_obj_get_int(idx_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_midi_select_obj, c_midi_select);

static const mp_rom_map_elem_t c_midi_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_midi)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_midi_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_in), MP_ROM_PTR(&c_midi_midi_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_out), MP_ROM_PTR(&c_midi_midi_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_bytes), MP_ROM_PTR(&c_midi_midi_bytes_obj)},
    {MP_ROM_QSTR(MP_QSTR_ports), MP_ROM_PTR(&c_midi_ports_obj)},
    {MP_ROM_QSTR(MP_QSTR_names), MP_ROM_PTR(&c_midi_names_obj)},
    {MP_ROM_QSTR(MP_QSTR_select), MP_ROM_PTR(&c_midi_select_obj)},
};
static MP_DEFINE_CONST_DICT(c_midi_globals, c_midi_globals_table);

const mp_obj_module_t c_midi_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_midi_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_midi, c_midi_module);
