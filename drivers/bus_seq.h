/* bus_seq.h -- Tulip 2's sequencer: one per AMY bus.
 *
 * AMY plays a message at a time it is given and nothing more; repeating
 * patterns, tags, transport and tempo-per-pattern live here. There is one
 * sequencer for every AMY bus, each with its own tempo, transport and tick
 * count, so patterns at different tempos run side by side. A sequencer's
 * tempo is also its bus's tempo in AMY, which is what a `fit` sample on that
 * bus is timed against.
 *
 * The machine-wide wire messages keep working, through the hooks below:
 * `tempo` with no bus sets every sequencer that has no tempo of its own,
 * `sequencer_run` (zY) starts and stops them all, RESET_SEQUENCER clears
 * them all and RESET_TIMEBASE zeroes every count.
 *
 * Events are AMY wire messages. An event has a tick, a period and a tag:
 *
 *   period == 0   plays once, when the sequencer's tick count reaches `tick`
 *                 (at once if it already has), and is then forgotten
 *   period  > 0   plays whenever tick_count % period == tick
 *
 * Events with a tag accumulate on it and are cleared together; events
 * without one cannot be addressed afterwards.
 *
 * Ticks are SEQ_PPQ to the quarter note and are counted on AMY's sample
 * clock, from the render thread: seq_block_start() is AMY's block-start hook.
 * Everything else here may be called from any thread.
 */
#ifndef TULIP_BUS_SEQ_H
#define TULIP_BUS_SEQ_H

#include <stdbool.h>
#include <stdint.h>

#define SEQ_PPQ 48
#define SEQ_DEFAULT_BPM 108.0f

/* One sequencer per bus, sharing a pool of max_events events. False if
 * there was no memory. */
bool seq_init(int n_buses, int max_events);
void seq_deinit(void);

/* AMY hooks: put these in amy_config_t before amy_start(). */
void seq_block_start(uint64_t sample_time);           /* amy_external_block_start_hook */
bool seq_message_hook(char *message, bool from_sysex); /* amy_external_message_hook */
uint16_t seq_wire_command_hook(char *arg);            /* amy_external_wire_command_hook */
void seq_reset_hook(uint32_t flags);                  /* amy_external_reset_hook */

/* Add an event. Copies wire. Returns true if it was stored or, being a
 * one-off already due, played. */
bool seq_add(int bus, uint32_t tick, uint32_t period, uint32_t tag, bool has_tag, const char *wire);
void seq_clear_tag(int bus, uint32_t tag);
void seq_clear(int bus);              /* every event on the bus; bus < 0 for all buses */

/* A sequencer follows amy's global tempo until it is given one of its own,
 * which also becomes its bus's tempo in amy. A bpm of 0 gives it up, and it
 * follows again. bus < 0 sets the global one and has every sequencer follow
 * it again. */
void seq_set_tempo(int bus, float bpm);
float seq_tempo(int bus);
void seq_start(int bus);              /* bus < 0 for all */
void seq_stop(int bus);
bool seq_running(int bus);
uint32_t seq_ticks(int bus);
void seq_set_ticks(int bus, uint32_t ticks);   /* 0 restarts the count */
void seq_move_ticks(int bus, int32_t by);      /* ...or moves it, in step */
int seq_count(int bus);               /* events stored; bus < 0 for all */

#endif
