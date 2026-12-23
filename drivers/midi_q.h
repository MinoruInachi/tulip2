/* Incoming MIDI: AMY's hook -> a ring -> c_amy.midi_in().
 *
 * ONE copy, included by both drivers, because this is exactly the shape
 * of bug tulip2 has already paid for once: ctrl+letter worked on the mac
 * and not on the device for months because the two input paths were two
 * pieces of code that agreed only by accident. A MIDI controller that
 * moves a knob on the desktop and not on the panel would be the same
 * bug wearing a different hat.
 *
 * The hook runs on SOMEBODY ELSE'S THREAD — a FreeRTOS task on the P4,
 * a CoreMIDI callback on macOS — and MicroPython is not reentrant, so
 * nothing here may touch the VM. It writes bytes into a ring and returns;
 * Python drains it from the frame loop, where the VM is its own. That is
 * why this is a queue and not a direct callback into Python, even though
 * a callback is what the API above it offers.
 *
 * Single producer, single consumer, one slot deliberately wasted so head
 * == tail means empty and no lock is needed: each side writes one index
 * and reads the other's.
 */
#ifndef TULIP_MIDI_Q_H
#define TULIP_MIDI_Q_H

#include <stdint.h>
#include <string.h>

#include "amy.h"          /* amy_global, for taking the hook after start */
#include "py/obj.h"
#include "py/runtime.h"

#define MIDI_Q_DEPTH 128      /* a frame of a busy wire, for a slow frame */
#define MIDI_Q_MSG   8

static uint8_t midi_q[MIDI_Q_DEPTH][MIDI_Q_MSG];
static uint8_t midi_q_len[MIDI_Q_DEPTH];
/* which port each message came in on: AMY_MIDI_PORT_UART / _USB / _LOCAL,
 * or a number of tulip2's own past those (python/midi.py's BLE) */
static uint8_t midi_q_port[MIDI_Q_DEPTH];
static uint32_t midi_q_us[MIDI_Q_DEPTH];   /* when it arrived, for an exclusive app */
static volatile int16_t midi_q_head, midi_q_tail;

/* WHEN THE LAST NOTE-ON ARRIVED, stamped in the hook itself -- on the
 * thread that carried it in, before the ring, before any frame. A
 * message drained from the ring a frame later cannot say when it came
 * in, and "when" is the whole question for a latency bench that puts a
 * USB MIDI note-on beside a gate edge off a jack. The clock is the
 * driver's to name (MIDI_Q_NOW_US before the include: esp_timer on the
 * P4, so it matches the gate ISR's and the note-output hook's stamps);
 * the default is MicroPython's microsecond tick, which is a real clock
 * on the desktop and is only ever compared against itself. */
#ifndef MIDI_Q_NOW_US
#include "py/mphal.h"
#define MIDI_Q_NOW_US() ((uint64_t)mp_hal_ticks_us())
#endif
static volatile uint32_t midi_q_noteon_n;
static volatile uint64_t midi_q_noteon_us;
static volatile uint8_t  midi_q_noteon_note, midi_q_noteon_chan;

/* Whatever PORT hook amy had before we took it; we chain rather than
 * replace. amy has two input hooks and calls both: the plain one, which
 * amy_default_synths() gives to juno_filter_midi_handler and which we
 * now leave alone, and the port one, which also says where the message
 * came from. We take the port one. */
static void (*midi_prev_hook)(uint8_t *bytes, uint16_t len, uint8_t is_sysex,
                              uint8_t port);

static void midi_q_push(const uint8_t *bytes, uint16_t len, uint8_t port)
{
    if (len > MIDI_Q_MSG)
        len = MIDI_Q_MSG;
    memcpy(midi_q[midi_q_tail], bytes, len);
    midi_q_len[midi_q_tail] = (uint8_t)len;
    midi_q_port[midi_q_tail] = port;
    midi_q_us[midi_q_tail] = (uint32_t)MIDI_Q_NOW_US();
    int16_t next = (int16_t)((midi_q_tail + 1) % MIDI_Q_DEPTH);
    midi_q_tail = next;
    if (next == midi_q_head)          /* full: drop the OLDEST */
        midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
}

/* amy_config.amy_external_midi_input_port_hook */
static void midi_input_hook(uint8_t *bytes, uint16_t len, uint8_t is_sysex,
                            uint8_t port)
{
    if (midi_prev_hook != NULL)
        midi_prev_hook(bytes, len, is_sysex, port);
    if (is_sysex || len == 0)
        return;                       /* v1: channel messages only */
    if ((bytes[0] & 0xF0) == 0x90 && len >= 3 && bytes[2] > 0) {
        midi_q_noteon_us = MIDI_Q_NOW_US();
        midi_q_noteon_note = bytes[1];
        midi_q_noteon_chan = (uint8_t)((bytes[0] & 0x0F) + 1);
        midi_q_noteon_n++;            /* last: a reader keys on the count */
    }
    midi_q_push(bytes, len, port);
}

/* Take the hook. MUST be called AFTER amy_start(), and that is the whole
 * point of it being a function:
 *
 * setting c.amy_external_midi_input_hook in the config before amy_start
 * is NOT enough, and looks like it should be. With features.default_synths
 * on — both drivers want it, so synth 1 is playable the moment tulip
 * boots — amy_start() calls amy_default_synths(), which sets the hook to
 * its own juno_filter_midi_handler (amy/src/api.c). Ours was overwritten
 * before the first note ever arrived. The symptom is precisely nothing:
 * AMY plays perfectly, because the hook is a TAP that amy's own note
 * handling does not depend on ("Also send the external hooks if set",
 * amy_midi.c), so losing it costs no sound and produces no error.
 *
 * Idempotent, so calling it twice does not chain us to ourselves. */
static void midi_q_install(void)
{
    void (*cur)(uint8_t *, uint16_t, uint8_t, uint8_t) =
        amy_global.config.amy_external_midi_input_port_hook;
    if (cur == midi_input_hook)
        return;
    midi_prev_hook = cur;
    amy_global.config.amy_external_midi_input_port_hook = midi_input_hook;
}

/* The same ring for an exclusive app (exec_jacks.h), which is a thread
 * and has no VM to be handed an object by. -> the message's length, or 0.
 * Not static: one driver a build includes this file, and exec.c calls it. */
int tulip_midi_take(uint8_t *out, uint8_t *port, uint32_t *us)
{
    int16_t h = midi_q_head;
    if (h == midi_q_tail)
        return 0;
    int n = midi_q_len[h];
    memcpy(out, midi_q[h], (size_t)n);
    *port = midi_q_port[h];
    *us = midi_q_us[h];
    midi_q_head = (int16_t)((h + 1) % MIDI_Q_DEPTH);
    return n;
}

void tulip_midi_put(const uint8_t *bytes, int n, uint8_t port)
{
    midi_q_push(bytes, (uint16_t)n, port);
}

/* c_amy.midi_queue(b"...", port): into the ring and nowhere else. For
 * Bluetooth, which arrives in Python, while an exclusive app is the one
 * reading it. */
static mp_obj_t midi_q_py_queue(mp_obj_t data, mp_obj_t port)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(data, &bi, MP_BUFFER_READ);
    if (bi.len)
        midi_q_push((const uint8_t *)bi.buf, (uint16_t)bi.len,
                    (uint8_t)mp_obj_get_int(port));
    return mp_const_none;
}

/* c_amy.midi_in() -> bytes, or None when the ring is empty. One message
 * per call: a caller draining in a loop gets them in order, and a caller
 * that only wants the latest can keep calling until None. */
static mp_obj_t midi_q_take(bool with_port)
{
    if (midi_q_head == midi_q_tail)
        return mp_const_none;
    mp_obj_t o = mp_obj_new_bytes(midi_q[midi_q_head], midi_q_len[midi_q_head]);
    uint8_t port = midi_q_port[midi_q_head];
    midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
    if (!with_port)
        return o;
    mp_obj_t t[2] = { o, MP_OBJ_NEW_SMALL_INT(port) };
    return mp_obj_new_tuple(2, t);
}

/* The Python-facing halves both drivers bind, so the two cannot drift.
 *
 * c_amy.midi_in(with_port=False) -> bytes, or (bytes, port), or None. */
static mp_obj_t midi_q_py_in(size_t n, const mp_obj_t *args)
{
    return midi_q_take(n > 0 && mp_obj_is_true(args[0]));
}

/* c_amy.midi_bytes(b"...", port=LOCAL) -- feed a message in as if it had
 * arrived on `port`. AMY plays it (unless that port's to-synth switch is
 * off) and the hook above queues it for the subscribers. */
static mp_obj_t midi_q_py_bytes(size_t n, const mp_obj_t *args)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(args[0], &bi, MP_BUFFER_READ);
    if (bi.len == 0)
        return mp_const_none;
    uint8_t port = n > 1 ? (uint8_t)mp_obj_get_int(args[1]) : AMY_MIDI_PORT_LOCAL;
    amy_event_midi_message_received_port((uint8_t *)bi.buf, (uint32_t)bi.len, 0, port);
    return mp_const_none;
}

/* c_amy.midi_to_synth(port[, on]) -> bool. Off: MIDI in from that port
 * still reaches Python and no longer plays AMY. */
static mp_obj_t midi_q_py_to_synth(size_t n, const mp_obj_t *args)
{
    uint8_t port = (uint8_t)mp_obj_get_int(args[0]);
    if (n > 1)
        amy_midi_port_to_synth_set(port, mp_obj_is_true(args[1]));
    return mp_obj_new_bool(amy_midi_port_to_synth(port));
}

/* (head, tail, hook_is_ours, prev_hook_set) — a bench probe for "the
 * message reached AMY but not Python", which has two very different
 * causes: the hook is not ours, or the ring is filling a copy of these
 * statics that this module cannot see. */
static mp_obj_t midi_q_debug(void)
{
    mp_obj_t t[4] = {
        MP_OBJ_NEW_SMALL_INT(midi_q_head),
        MP_OBJ_NEW_SMALL_INT(midi_q_tail),
        mp_obj_new_int_from_uint((uintptr_t)
                        amy_global.config.amy_external_midi_input_port_hook),
        mp_obj_new_int_from_uint((uintptr_t)midi_input_hook),
    };
    return mp_obj_new_tuple(4, t);
}

/* c_amy.midi_noteon() -> (count, us, note, chan): the last note-on's
 * arrival. The count is what a poller keys on; the time is in the
 * driver's clock (above). */
static mp_obj_t midi_q_noteon(void)
{
    mp_obj_t t[4] = {
        mp_obj_new_int_from_uint(midi_q_noteon_n),
        mp_obj_new_int_from_ull(midi_q_noteon_us),
        MP_OBJ_NEW_SMALL_INT(midi_q_noteon_note),
        MP_OBJ_NEW_SMALL_INT(midi_q_noteon_chan),
    };
    return mp_obj_new_tuple(4, t);
}

#endif /* TULIP_MIDI_Q_H */
