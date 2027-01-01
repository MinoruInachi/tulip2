/* bus_seq_mp.h -- c_amy's side of the per-bus sequencer (bus_seq.h).
 *
 * Included by each of the three c_amy drivers, like pcm_mem.h: the
 * functions are the same on the desktop, the device and the web, and three
 * copies would drift.
 *
 *   bus_seq_install(&c)      before amy_start(c): one sequencer per bus,
 *                            ticking from amy's block-start hook, and the
 *                            wire's H command pointed at them
 *   BUS_SEQ_TABLE_ENTRIES    in the module's globals table
 *
 * From Python (bus is 0..buses-1; -1 where it says so means every bus):
 *
 *   c_amy.seq_tick(bus=0)                the bus's tick count, 48 PPQ
 *   c_amy.seq_set_tick(bus, n)
 *   c_amy.seq_move_tick(bus, by)         the count moved by so many, the
 *                                        tick in progress left as it is
 *   c_amy.seq_tempo(bus)                 read, BPM
 *   c_amy.seq_tempo(bus, bpm)            give the bus its own tempo; bus -1
 *                                        sets the machine's, as tempo= does
 *   c_amy.seq_tempo(bus, 0)              the bus follows the machine's again
 *   c_amy.seq_run(bus)                   is it running
 *   c_amy.seq_run(bus, on)               start or stop it; bus -1 for all
 *   c_amy.seq_add(bus, tick, period, tag, wire)   tag None for no tag
 *   c_amy.seq_clear(bus)                 every event; bus -1 for all
 *   c_amy.seq_clear(bus, tag)            one tag's events
 *   c_amy.seq_count(bus=-1)              events stored
 */
#ifndef TULIP_BUS_SEQ_MP_H
#define TULIP_BUS_SEQ_MP_H

#include "bus_seq.h"

/* What amy's own table held (1024 tags + 256 untagged), rounded up. An
 * event is 24 bytes and its wire string. */
#define BUS_SEQ_MAX_EVENTS 2048
/* How many tags synth.py's Seq blocks are handed out of (c_amy.limits()
 * "slots"). A tag is only a label here, so this bounds nothing in C. */
#define BUS_SEQ_SLOTS 1024

static void bus_seq_install(amy_config_t *c)
{
    if (!seq_init(c->max_buses, BUS_SEQ_MAX_EVENTS)) return;
    c->amy_external_block_start_hook = seq_block_start;
    c->amy_external_message_hook = seq_message_hook;
    c->amy_external_wire_command_hook = seq_wire_command_hook;
    c->amy_external_reset_hook = seq_reset_hook;
}

static mp_obj_t c_amy_seq_tick(size_t n_args, const mp_obj_t *args)
{
    return mp_obj_new_int_from_uint(seq_ticks(n_args > 0 ? mp_obj_get_int(args[0]) : 0));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_tick_obj, 0, 1, c_amy_seq_tick);

static mp_obj_t c_amy_seq_set_tick(mp_obj_t bus, mp_obj_t n)
{
    seq_set_ticks(mp_obj_get_int(bus), (uint32_t)mp_obj_get_int(n));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_seq_set_tick_obj, c_amy_seq_set_tick);

static mp_obj_t c_amy_seq_move_tick(mp_obj_t bus, mp_obj_t by)
{
    seq_move_ticks(mp_obj_get_int(bus), (int32_t)mp_obj_get_int(by));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_seq_move_tick_obj, c_amy_seq_move_tick);

static mp_obj_t c_amy_seq_tempo(size_t n_args, const mp_obj_t *args)
{
    int bus = mp_obj_get_int(args[0]);
    if (n_args > 1) seq_set_tempo(bus, (float)mp_obj_get_float(args[1]));
    return mp_obj_new_float((mp_float_t)seq_tempo(bus < 0 ? 0 : bus));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_tempo_obj, 1, 2, c_amy_seq_tempo);

static mp_obj_t c_amy_seq_run(size_t n_args, const mp_obj_t *args)
{
    int bus = mp_obj_get_int(args[0]);
    if (n_args > 1) {
        if (mp_obj_is_true(args[1])) seq_start(bus);
        else seq_stop(bus);
    }
    return mp_obj_new_bool(seq_running(bus < 0 ? 0 : bus));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_run_obj, 1, 2, c_amy_seq_run);

static mp_obj_t c_amy_seq_add(size_t n_args, const mp_obj_t *args)
{
    (void)n_args;
    bool has_tag = args[3] != mp_const_none;
    return mp_obj_new_bool(seq_add(mp_obj_get_int(args[0]),
                                   (uint32_t)mp_obj_get_int(args[1]),
                                   (uint32_t)mp_obj_get_int(args[2]),
                                   has_tag ? (uint32_t)mp_obj_get_int(args[3]) : 0,
                                   has_tag, mp_obj_str_get_str(args[4])));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_add_obj, 5, 5, c_amy_seq_add);

static mp_obj_t c_amy_seq_clear(size_t n_args, const mp_obj_t *args)
{
    int bus = mp_obj_get_int(args[0]);
    if (n_args > 1) seq_clear_tag(bus, (uint32_t)mp_obj_get_int(args[1]));
    else seq_clear(bus);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_clear_obj, 1, 2, c_amy_seq_clear);

static mp_obj_t c_amy_seq_count(size_t n_args, const mp_obj_t *args)
{
    return mp_obj_new_int(seq_count(n_args > 0 ? mp_obj_get_int(args[0]) : -1));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_seq_count_obj, 0, 1, c_amy_seq_count);

#define BUS_SEQ_TABLE_ENTRIES \
    {MP_ROM_QSTR(MP_QSTR_seq_tick), MP_ROM_PTR(&c_amy_seq_tick_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_set_tick), MP_ROM_PTR(&c_amy_seq_set_tick_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_move_tick), MP_ROM_PTR(&c_amy_seq_move_tick_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_tempo), MP_ROM_PTR(&c_amy_seq_tempo_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_run), MP_ROM_PTR(&c_amy_seq_run_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_add), MP_ROM_PTR(&c_amy_seq_add_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_clear), MP_ROM_PTR(&c_amy_seq_clear_obj)}, \
    {MP_ROM_QSTR(MP_QSTR_seq_count), MP_ROM_PTR(&c_amy_seq_count_obj)},

#endif
