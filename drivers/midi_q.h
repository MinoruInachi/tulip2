/* Incoming MIDI: AMY's hook -> a ring -> c_amy.midi_in().
 *
 * ONE copy, included by both drivers, because this is exactly the shape
 * of bug tulip5 has already paid for once: ctrl+letter worked on the mac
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

#define MIDI_Q_DEPTH 32
#define MIDI_Q_MSG   8

static uint8_t midi_q[MIDI_Q_DEPTH][MIDI_Q_MSG];
static uint8_t midi_q_len[MIDI_Q_DEPTH];
static volatile int16_t midi_q_head, midi_q_tail;

/* Whatever hook amy had before we took it. We CHAIN rather than replace:
 * amy_default_synths() installs juno_filter_midi_handler for the Juno's
 * own CC mappings, and dropping it would quietly break those. */
static void (*midi_prev_hook)(uint8_t *bytes, uint16_t len, uint8_t is_sysex);

/* amy_config.amy_external_midi_input_hook */
static void midi_input_hook(uint8_t *bytes, uint16_t len, uint8_t is_sysex)
{
    if (midi_prev_hook != NULL)
        midi_prev_hook(bytes, len, is_sysex);
    if (is_sysex || len == 0)
        return;                       /* v1: channel messages only */
    if (len > MIDI_Q_MSG)
        len = MIDI_Q_MSG;
    memcpy(midi_q[midi_q_tail], bytes, len);
    midi_q_len[midi_q_tail] = (uint8_t)len;
    int16_t next = (int16_t)((midi_q_tail + 1) % MIDI_Q_DEPTH);
    midi_q_tail = next;
    if (next == midi_q_head)          /* full: drop the OLDEST */
        midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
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
    void (*cur)(uint8_t *, uint16_t, uint8_t) =
        amy_global.config.amy_external_midi_input_hook;
    if (cur == midi_input_hook)
        return;
    midi_prev_hook = cur;
    amy_global.config.amy_external_midi_input_hook = midi_input_hook;
}

/* c_amy.midi_in() -> bytes, or None when the ring is empty. One message
 * per call: a caller draining in a loop gets them in order, and a caller
 * that only wants the latest can keep calling until None. */
static mp_obj_t midi_q_take(void)
{
    if (midi_q_head == midi_q_tail)
        return mp_const_none;
    mp_obj_t o = mp_obj_new_bytes(midi_q[midi_q_head], midi_q_len[midi_q_head]);
    midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
    return o;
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
                        amy_global.config.amy_external_midi_input_hook),
        mp_obj_new_int_from_uint((uintptr_t)midi_input_hook),
    };
    return mp_obj_new_tuple(4, t);
}

#endif /* TULIP_MIDI_Q_H */
