/* bus_seq.c -- Tulip 2's sequencer: one per AMY bus. See bus_seq.h. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

#include "amy.h"
#include "bus_seq.h"

typedef struct {
    char *wire;        /* NULL: the slot is free */
    uint32_t tick;
    uint32_t period;
    uint32_t tag;
    bool has_tag;
    int16_t bus;
    int32_t next;      /* next event on the same bus, in the order added; -1 ends */
} seq_event_t;

typedef struct {
    float bpm;
    bool own_tempo;    /* set for this bus; otherwise it follows amy's global tempo */
    bool running;
    uint32_t ticks;
    /* When the next tick falls, in samples on AMY's clock, with 16
     * fractional bits: a tick is rarely a whole number of samples, and
     * rounding it would put the tempo off by up to a part in a few hundred. */
    uint64_t next_q16;
    uint64_t samples_per_tick_q16;
    int32_t head, tail;   /* this bus's events */
    int count;
} seq_t;

static seq_t *seqs = NULL;
static int n_seqs = 0;
static seq_event_t *events = NULL;
static int n_events = 0;
static int free_hint = 0;
static uint64_t last_now_q16 = 0;

/* amy's queue lock guards everything above. Messages are played outside
 * it: playing takes that lock, and can come back in here. */
#define LOCK()   amy_grab_lock()
#define UNLOCK() amy_release_lock()

static uint64_t now_q16(void) {
    return ((uint64_t)amy_global.total_blocks * AMY_BLOCK_SIZE) << 16;
}

static uint64_t samples_per_tick_q16(float bpm) {
    float samples = (float)AMY_SAMPLE_RATE * 60.0f / (bpm * (float)SEQ_PPQ);
    if (samples < 1.0f) samples = 1.0f;
    return (uint64_t)(samples * 65536.0f);
}

static bool valid(int bus) { return seqs != NULL && bus >= 0 && bus < n_seqs; }

bool seq_init(int n_buses, int max_events) {
    seq_deinit();
    if (n_buses < 1 || max_events < 1) return false;
    seqs = (seq_t *)calloc((size_t)n_buses, sizeof(seq_t));
    events = (seq_event_t *)calloc((size_t)max_events, sizeof(seq_event_t));
    if (seqs == NULL || events == NULL) {
        free(seqs); free(events);
        seqs = NULL; events = NULL;
        return false;
    }
    n_seqs = n_buses;
    n_events = max_events;
    free_hint = 0;
    last_now_q16 = 0;
    for (int b = 0; b < n_seqs; ++b) {
        seqs[b].bpm = SEQ_DEFAULT_BPM;
        seqs[b].running = true;
        seqs[b].samples_per_tick_q16 = samples_per_tick_q16(SEQ_DEFAULT_BPM);
        seqs[b].next_q16 = seqs[b].samples_per_tick_q16;
        seqs[b].head = seqs[b].tail = -1;
    }
    return true;
}

void seq_deinit(void) {
    if (events != NULL)
        for (int i = 0; i < n_events; ++i) free(events[i].wire);
    free(events); free(seqs);
    events = NULL; seqs = NULL;
    n_events = n_seqs = 0;
}

/* ---- the event lists; caller holds the lock ---------------------------- */

static int32_t slot_alloc(void) {
    for (int32_t i = free_hint; i < n_events; ++i)
        if (events[i].wire == NULL) { free_hint = i + 1; return i; }
    free_hint = n_events;
    return -1;
}

static void slot_unlink(seq_t *s, int32_t slot, int32_t prev) {
    if (prev < 0) s->head = events[slot].next;
    else events[prev].next = events[slot].next;
    if (s->tail == slot) s->tail = prev;
    s->count--;
    if (slot < free_hint) free_hint = slot;
}

/* Unlink every event on the bus that `match` accepts and hand them back as a
 * list through ->next, for the caller to free outside the lock. */
static int32_t take_matching(int bus, bool all, uint32_t tag) {
    seq_t *s = &seqs[bus];
    int32_t taken = -1, prev = -1, slot = s->head;
    while (slot >= 0) {
        int32_t next = events[slot].next;
        if (all || (events[slot].has_tag && events[slot].tag == tag)) {
            slot_unlink(s, slot, prev);
            events[slot].next = taken;
            taken = slot;
        } else {
            prev = slot;
        }
        slot = next;
    }
    return taken;
}

/* Free a list take_matching() returned. The strings are freed outside the
 * lock; the slots become free (wire == NULL) under it. */
static void free_taken(int32_t taken) {
    while (taken >= 0) {
        LOCK();
        char *wire = events[taken].wire;
        int32_t next = events[taken].next;
        events[taken].wire = NULL;
        UNLOCK();
        free(wire);
        taken = next;
    }
}

/* ---- adding and clearing ----------------------------------------------- */

static char *copy_wire(const char *wire) {
    size_t len = strlen(wire);
    char *c = (char *)malloc(len + 1);
    if (c != NULL) memcpy(c, wire, len + 1);
    return c;
}

bool seq_add(int bus, uint32_t tick, uint32_t period, uint32_t tag, bool has_tag, const char *wire) {
    if (!valid(bus) || wire == NULL) return false;
    char *copy = copy_wire(wire);
    if (copy == NULL) return false;
    LOCK();
    seq_t *s = &seqs[bus];
    if (period == 0 && tick <= s->ticks) {
        /* A one-off already due: play it now. A caller that read the tick
         * count and added to it is always a little behind the clock. */
        UNLOCK();
        amy_add_message(copy);
        free(copy);
        return true;
    }
    int32_t slot = slot_alloc();
    if (slot < 0) {
        UNLOCK();
        free(copy);
        fprintf(stderr, "sequencer full (%d events), dropping one for bus %d\n", n_events, bus);
        return false;
    }
    events[slot].tick = (period > 0) ? tick % period : tick;
    events[slot].period = period;
    events[slot].tag = tag;
    events[slot].has_tag = has_tag;
    events[slot].bus = (int16_t)bus;
    events[slot].next = -1;
    events[slot].wire = copy;
    if (s->tail < 0) s->head = slot;
    else events[s->tail].next = slot;
    s->tail = slot;
    s->count++;
    UNLOCK();
    return true;
}

void seq_clear_tag(int bus, uint32_t tag) {
    if (!valid(bus)) return;
    LOCK();
    int32_t taken = take_matching(bus, false, tag);
    UNLOCK();
    free_taken(taken);
}

void seq_clear(int bus) {
    if (seqs == NULL) return;
    for (int b = 0; b < n_seqs; ++b) {
        if (bus >= 0 && b != bus) continue;
        LOCK();
        int32_t taken = take_matching(b, true, 0);
        UNLOCK();
        free_taken(taken);
    }
}

int seq_count(int bus) {
    if (seqs == NULL) return 0;
    int n = 0;
    LOCK();
    for (int b = 0; b < n_seqs; ++b)
        if (bus < 0 || b == bus) n += seqs[b].count;
    UNLOCK();
    return n;
}

/* ---- tempo and transport ----------------------------------------------- */

void seq_set_tempo(int bus, float bpm) {
    if (seqs == NULL || !(bpm >= 0)) return;
    char m[48];
    if (bpm == 0) {
        /* Follow the machine's again; seq_block_start picks it up. */
        if (!valid(bus)) return;
        LOCK();
        seqs[bus].own_tempo = false;
        UNLOCK();
        snprintf(m, sizeof(m), "y%dj0Z", bus);
        amy_add_message(m);
        return;
    }
    if (bus < 0) {
        /* The machine's tempo: amy's global one, which every sequencer
         * without a tempo of its own follows (seq_block_start). Buses that
         * had their own give it up; amy's bus tempos are theirs to clear. */
        LOCK();
        for (int b = 0; b < n_seqs; ++b) seqs[b].own_tempo = false;
        UNLOCK();
        snprintf(m, sizeof(m), "j%.4fZ", (double)bpm);
        amy_add_message(m);
        return;
    }
    if (!valid(bus)) return;
    LOCK();
    seqs[bus].own_tempo = true;
    seqs[bus].bpm = bpm;
    /* The tick in progress keeps the length it started with; the new tempo
     * takes over from the next one, so the phase does not jump. */
    seqs[bus].samples_per_tick_q16 = samples_per_tick_q16(bpm);
    UNLOCK();
    /* The bus's fit players follow this sequencer. */
    snprintf(m, sizeof(m), "y%dj%.4fZ", bus, (double)bpm);
    amy_add_message(m);
}

float seq_tempo(int bus) { return valid(bus) ? seqs[bus].bpm : 0; }

static void set_running(int bus, bool run) {
    if (seqs == NULL) return;
    LOCK();
    for (int b = 0; b < n_seqs; ++b) {
        if (bus >= 0 && b != bus) continue;
        if (run && !seqs[b].running)   /* no burst of the ticks missed while stopped */
            seqs[b].next_q16 = now_q16() + seqs[b].samples_per_tick_q16;
        seqs[b].running = run;
    }
    UNLOCK();
}

void seq_start(int bus) { set_running(bus, true); }
void seq_stop(int bus) { set_running(bus, false); }
bool seq_running(int bus) { return valid(bus) && seqs[bus].running; }
uint32_t seq_ticks(int bus) { return valid(bus) ? seqs[bus].ticks : 0; }

void seq_set_ticks(int bus, uint32_t ticks) {
    if (!valid(bus)) return;
    LOCK();
    seqs[bus].ticks = ticks;
    seqs[bus].next_q16 = now_q16() + seqs[bus].samples_per_tick_q16;
    UNLOCK();
}

/* Move the count without touching where in a tick it is: what is held on
 * a beat stays on it. Back replays; forward would skip note-offs. */
void seq_move_ticks(int bus, int32_t by) {
    if (!valid(bus)) return;
    LOCK();
    if (by >= 0 || seqs[bus].ticks >= (uint32_t)(-by))
        seqs[bus].ticks += (uint32_t)by;
    UNLOCK();
}

/* ---- the clock: once a block, on the render thread --------------------- */

/* Advance one sequencer by a tick and play what falls on it. */
static void tick(int bus) {
    seq_t *s = &seqs[bus];
    /* Under the lock, collect what is due: one-offs are unlinked and their
     * strings taken, repeating events are copied. Then play outside it. */
    char *due_stack[16];
    char **due = due_stack;
    int n_due = 0, cap = 16;
    LOCK();
    uint32_t t = ++s->ticks;
    int32_t prev = -1, slot = s->head;
    while (slot >= 0) {
        seq_event_t *ev = &events[slot];
        int32_t next = ev->next;
        bool one_off = (ev->period == 0);
        bool hit = one_off ? (ev->tick <= t) : (t % ev->period == ev->tick);
        char *wire = NULL;
        if (hit) {
            if (n_due == cap) {
                char **bigger = (char **)malloc(sizeof(char *) * (size_t)cap * 2);
                if (bigger != NULL) {
                    memcpy(bigger, due, sizeof(char *) * (size_t)n_due);
                    if (due != due_stack) free(due);
                    due = bigger;
                    cap *= 2;
                }
            }
            if (n_due < cap) {
                if (one_off) {
                    wire = ev->wire;
                    ev->wire = NULL;
                    slot_unlink(s, slot, prev);
                } else {
                    wire = copy_wire(ev->wire);
                }
                if (wire != NULL) due[n_due++] = wire;
            }
        }
        if (!(hit && one_off && wire != NULL)) prev = slot;
        slot = next;
    }
    UNLOCK();
    for (int i = 0; i < n_due; ++i) {
        amy_add_message(due[i]);
        free(due[i]);
    }
    if (due != due_stack) free(due);
}

void seq_block_start(void) {
    if (seqs == NULL) return;
    uint64_t now = now_q16();
    /* AMY's clock went back: RESET_TIMEBASE. That restarts the bar for
     * everyone, so every count goes to zero with it. */
    bool rebased = now < last_now_q16;
    last_now_q16 = now;
    for (int b = 0; b < n_seqs; ++b) {
        seq_t *s = &seqs[b];
        if (rebased) {
            s->ticks = 0;
            s->next_q16 = now + s->samples_per_tick_q16;
        }
        /* amy's `tempo` with no bus is the machine's, and reaches here by
         * being read: the tick in progress keeps its length. */
        if (!s->own_tempo && s->bpm != amy_global.tempo && amy_global.tempo > 0) {
            s->bpm = amy_global.tempo;
            s->samples_per_tick_q16 = samples_per_tick_q16(s->bpm);
        }
        if (!s->running) continue;
        /* More than a second behind (a timebase reset, a long stall): start
         * again from here, not with a burst of every tick missed. */
        if (now > s->next_q16 + ((uint64_t)AMY_SAMPLE_RATE << 16)
            || s->next_q16 > now + ((uint64_t)AMY_SAMPLE_RATE << 17))
            s->next_q16 = now;
        while (now >= s->next_q16) {
            tick(b);
            s->next_q16 += s->samples_per_tick_q16;
        }
    }
}

/* ---- amy's reset and transport ------------------------------------------ */

void seq_reset_hook(uint32_t flags) {
    if (flags & RESET_SEQUENCER) seq_clear(-1);
}

/* zY<0|1>: the machine's transport, every bus. */
uint16_t seq_wire_command_hook(char *arg) {
    if (arg[0] != 'Y' || seqs == NULL) return 0;
    char *end = arg + 1;
    long run = strtol(arg + 1, &end, 10);
    if (end == arg + 1) return 0;
    if (run) seq_start(-1);
    else seq_stop(-1);
    return (uint16_t)(end - arg);
}

/* ---- wire: H<tick>[,<period>[,<tag>[,<bus>]]]<message> ----------------- */

bool seq_message_hook(char *message, bool from_sysex) {
    (void)from_sysex;
    if (message[0] != 'H' || seqs == NULL) return false;
    uint32_t v[4] = {0, 0, 0, 0};
    int n = 0;
    char *p = message + 1;
    while (n < 4) {
        /* An empty field is 0: ticks=",,5" is the tag-clear form. */
        v[n++] = isdigit((unsigned char)*p) ? (uint32_t)strtoul(p, &p, 10) : 0;
        if (*p != ',') break;
        ++p;
    }
    while (*p != '\0' && !isalpha((unsigned char)*p)) ++p;   /* to the payload */
    int bus = (n >= 4) ? (int)v[3] : 0;
    if (n >= 3 && v[0] == 0 && v[1] == 0) seq_clear_tag(bus, v[2]);   /* H0,0,tag */
    else if (n >= 1 && (v[0] != 0 || v[1] != 0)) seq_add(bus, v[0], v[1], v[2], n >= 3, p);   /* H0 alone: nothing to do */
    return true;
}
