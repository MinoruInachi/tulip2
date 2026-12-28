/* Tests drivers/bus_seq.c against AMY, with no MicroPython.
 *
 *   make -C tests AMY=<path to an amy checkout that has the host hooks>
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include "amy.h"
#include "bus_seq.h"

void delay_ms(uint32_t ms) { (void)ms; }

static int failures = 0;
#define CHECK(cond, fmt, ...) do {                                        \
    if (cond) { printf("  ok   " fmt "\n", ##__VA_ARGS__); }              \
    else { printf("  FAIL " fmt "\n", ##__VA_ARGS__); failures++; }       \
} while (0)

extern void set_event_for_osc(int base_osc, int rel_osc, struct amy_event *event);

#define MS_PER_BLOCK ((AMY_BLOCK_SIZE * 1000.0f) / AMY_SAMPLE_RATE)
#define N_BUSES 4

static void render_ms(float ms) {
    int blocks = (int)(ms / MS_PER_BLOCK) + 1;
    for (int i = 0; i < blocks; ++i) amy_simple_fill_buffer();
}

static int osc_wave(int osc) {
    amy_event e;
    amy_clear_event(&e);
    set_event_for_osc(osc, 0, &e);
    return AMY_IS_SET(e.wave) ? (int)e.wave : -1;
}

/* Count note-ons on an osc by watching its note_on_clock change. */
static int count_note_ons(int osc, float ms) {
    int n = 0;
    uint32_t last = synth[osc] ? synth[osc]->note_on_clock : UINT32_MAX;
    int blocks = (int)(ms / MS_PER_BLOCK) + 1;
    for (int i = 0; i < blocks; ++i) {
        amy_simple_fill_buffer();
        uint32_t now = synth[osc] ? synth[osc]->note_on_clock : UINT32_MAX;
        if (now != last && now != UINT32_MAX) ++n;
        last = now;
    }
    return n;
}

static void restart(void) {
    amy_stop();
    seq_init(N_BUSES, 64);
    amy_config_t c = amy_default_config();
    c.features.startup_bleep = 0;
    c.amy_external_block_start_hook = seq_block_start;
    c.amy_external_message_hook = seq_message_hook;
    c.amy_external_wire_command_hook = seq_wire_command_hook;
    c.amy_external_reset_hook = seq_reset_hook;
    amy_start(c);
    amy_simple_fill_buffer();
}

static void msg(const char *m) {
    char buf[128];
    snprintf(buf, sizeof(buf), "%s", m);
    amy_add_message(buf);
}

static float ms_per_tick(float bpm) { return 60000.0f / (bpm * SEQ_PPQ); }

static void test_tick_rate(void) {
    printf("each sequencer counts ticks at its own tempo\n");
    restart();
    seq_set_tempo(0, 120);
    seq_set_tempo(1, 90);
    seq_set_ticks(0, 0);
    seq_set_ticks(1, 0);
    render_ms(4000);
    float want0 = 4000 / ms_per_tick(120), want1 = 4000 / ms_per_tick(90);
    CHECK(fabsf(seq_ticks(0) - want0) <= 2, "bus 0 at 120 bpm: %u ticks in 4 s, want %.0f", seq_ticks(0), want0);
    CHECK(fabsf(seq_ticks(1) - want1) <= 2, "bus 1 at  90 bpm: %u ticks in 4 s, want %.0f", seq_ticks(1), want1);
    CHECK(seq_tempo(0) == 120 && seq_tempo(1) == 90, "tempos read back");
}

static void test_tempo_is_exact_over_time(void) {
    printf("a tempo whose tick is not a whole number of samples does not drift\n");
    restart();
    seq_set_tempo(0, 133);
    seq_set_ticks(0, 0);
    render_ms(60000);
    float want = 60000 / ms_per_tick(133);
    CHECK(fabsf(seq_ticks(0) - want) <= 2, "%u ticks in 60 s at 133 bpm, want %.1f", seq_ticks(0), want);
}

static void test_one_off(void) {
    printf("a one-off plays once at its tick and is forgotten\n");
    restart();
    seq_set_ticks(0, 0);
    char m[32];
    snprintf(m, sizeof(m), "v0w%dZ", SAW_UP);
    CHECK(seq_add(0, 24, 0, 0, false, m), "added");
    CHECK(seq_count(0) == 1, "one event stored");
    render_ms(ms_per_tick(SEQ_DEFAULT_BPM) * 20);
    CHECK(osc_wave(0) == -1, "not played by tick 20");
    render_ms(ms_per_tick(SEQ_DEFAULT_BPM) * 8);
    CHECK(osc_wave(0) == SAW_UP, "played by tick 28");
    CHECK(seq_count(0) == 0, "and no longer stored");
    snprintf(m, sizeof(m), "v1w%dZ", TRIANGLE);
    seq_add(0, 1, 0, 0, false, m);   /* long past */
    amy_simple_fill_buffer();
    CHECK(osc_wave(1) == TRIANGLE && seq_count(0) == 0, "a one-off already due plays at once");
}

static void test_repeat_and_tags(void) {
    printf("repeating events play every period; a tag clears as a whole\n");
    restart();
    msg("v0w0f440Z");
    msg("v1w0f660Z");
    seq_set_tempo(0, 120);            /* a beat is 500 ms */
    seq_set_ticks(0, 0);
    seq_add(0, 0, 48, 7, true, "v0l1Z");      /* every beat */
    seq_add(0, 24, 48, 7, true, "v1l1Z");     /* the off-beats, same tag */
    seq_add(0, 0, 24, 9, true, "v2w0l1Z");    /* twice a beat, another tag */
    CHECK(seq_count(0) == 3, "three events stored");
    int n = count_note_ons(0, 4000);
    CHECK(n >= 7 && n <= 9, "osc 0 played about 8 times in 4 s (%d)", n);
    seq_clear_tag(0, 7);
    CHECK(seq_count(0) == 1, "clearing tag 7 leaves the other tag's event");
    n = count_note_ons(0, 2000);
    CHECK(n == 0, "osc 0 is silent after the clear (%d)", n);
    n = count_note_ons(2, 2000);
    CHECK(n >= 7 && n <= 9, "tag 9 plays on, 8 times in 2 s (%d)", n);
    seq_clear(-1);
    CHECK(seq_count(-1) == 0, "seq_clear(-1) empties every bus");
}

static void test_two_tempos_at_once(void) {
    printf("two buses play the same pattern at different tempos\n");
    restart();
    msg("v0w0f440Z");
    msg("v1w0f660Z");
    seq_set_tempo(0, 120);
    seq_set_tempo(2, 60);
    seq_set_ticks(0, 0);
    seq_set_ticks(2, 0);
    seq_add(0, 0, 48, 1, true, "v0l1Z");
    seq_add(2, 0, 48, 1, true, "v1l1Z");
    int fast = 0, slow = 0;
    uint32_t last0 = UINT32_MAX, last1 = UINT32_MAX;
    for (int i = 0; i < (int)(8000 / MS_PER_BLOCK); ++i) {
        amy_simple_fill_buffer();
        uint32_t a = synth[0] ? synth[0]->note_on_clock : UINT32_MAX;
        uint32_t b = synth[1] ? synth[1]->note_on_clock : UINT32_MAX;
        if (a != last0 && a != UINT32_MAX) ++fast;
        if (b != last1 && b != UINT32_MAX) ++slow;
        last0 = a; last1 = b;
    }
    CHECK(fast >= 15 && fast <= 17, "bus 0 at 120 bpm: %d beats in 8 s", fast);
    CHECK(slow >= 7 && slow <= 9, "bus 2 at  60 bpm: %d beats in 8 s", slow);
}

static void test_transport(void) {
    printf("stop holds a sequencer; start resumes it without a burst\n");
    restart();
    seq_set_tempo(0, 120);
    seq_set_ticks(0, 0);
    render_ms(1000);
    seq_stop(0);
    uint32_t at_stop = seq_ticks(0);
    render_ms(3000);
    CHECK(seq_ticks(0) == at_stop && !seq_running(0), "no ticks while stopped (%u)", seq_ticks(0));
    CHECK(seq_ticks(1) > 0, "the other buses keep running");
    seq_start(0);
    render_ms(1000);
    float want = 1000 / ms_per_tick(120);
    CHECK(fabsf((float)(seq_ticks(0) - at_stop) - want) <= 2,
          "%u ticks in the second after start, want %.0f", seq_ticks(0) - at_stop, want);
}

static void test_tempo_sets_the_bus_tempo_in_amy(void) {
    printf("a sequencer's tempo is its bus's tempo for fit\n");
    restart();
    char m[48];
    snprintf(m, sizeof(m), "v0w%dp0y1Z", PCM);
    msg(m);
    seq_set_tempo(1, 87);
    amy_simple_fill_buffer();
    uint32_t want = (uint32_t)(60000000.0f / (87.0f * (float)AMY_SEQUENCER_PPQ));
    CHECK(amy_us_per_tick_for_osc(0) == want, "an osc on bus 1 times fit at 87 bpm (%u us/tick)",
          (unsigned)amy_us_per_tick_for_osc(0));
}

static void test_wire(void) {
    printf("the H wire command reaches the sequencers\n");
    restart();
    seq_set_ticks(0, 0);
    seq_set_ticks(3, 0);
    char m[64];
    snprintf(m, sizeof(m), "H12v0w%dZ", SAW_UP);            /* one-off, bus 0 */
    msg(m);
    snprintf(m, sizeof(m), "H0,24,5,3v1w%dZ", TRIANGLE);    /* repeating, tag 5, bus 3 */
    msg(m);
    CHECK(seq_count(0) == 1 && seq_count(3) == 1, "one event each on bus 0 and bus 3");
    render_ms(ms_per_tick(SEQ_DEFAULT_BPM) * 30);
    CHECK(osc_wave(0) == SAW_UP && osc_wave(1) == TRIANGLE, "both played");
    msg("H0,0,5,3Z");
    CHECK(seq_count(3) == 0, "H0,0,tag,bus clears the tag on that bus");
    msg("H0,48,6v1l1Z");
    msg("H,,6Z");
    CHECK(seq_count(0) == 0, "empty fields are 0: H,,tag clears too");
    snprintf(m, sizeof(m), "v4w%dZ", SAW_UP);
    msg(m);
    amy_simple_fill_buffer();
    CHECK(osc_wave(4) == SAW_UP, "a message with no H still goes to AMY");
}

static void test_note_off_survives_a_clear(void) {
    printf("a note-off sent with time_delta is AMY's, so clearing a pattern cannot strand it\n");
    restart();
    msg("v0w0f440Z");
    seq_set_tempo(0, 120);
    seq_set_ticks(0, 0);
    seq_add(0, 4, 0, 3, true, "v0l1Z");
    seq_add(0, 4, 0, 3, true, "q200v0l0Z");
    render_ms(ms_per_tick(120) * 8);
    CHECK(synth[0] != NULL && AMY_IS_UNSET(synth[0]->note_off_clock), "the note is on");
    seq_clear(-1);
    render_ms(300);
    CHECK(synth[0] != NULL && AMY_IS_SET(synth[0]->note_off_clock), "and still ends after the clear");
}

static void test_machine_wide_messages(void) {
    printf("amy's machine-wide messages reach every sequencer\n");
    restart();
    seq_set_tempo(2, 60);              /* bus 2 has its own */
    msg("j140Z");                      /* tempo= with no bus */
    amy_simple_fill_buffer();
    amy_simple_fill_buffer();
    CHECK(seq_tempo(0) == 140 && seq_tempo(1) == 140, "buses without their own tempo follow tempo= (%.0f)", seq_tempo(0));
    CHECK(seq_tempo(2) == 60, "a bus with its own keeps it");
    seq_set_tempo(2, 0);
    amy_simple_fill_buffer();
    amy_simple_fill_buffer();
    CHECK(seq_tempo(2) == 140 && amy_global.bus[2]->tempo == 0, "a tempo of 0 gives it up, in amy too");
    seq_set_tempo(2, 60);
    seq_set_tempo(-1, 100);
    amy_simple_fill_buffer();
    amy_simple_fill_buffer();
    CHECK(seq_tempo(2) == 100 && amy_global.tempo == 100, "seq_set_tempo(-1) sets amy's and brings every bus back to it");

    msg("zY0Z");                       /* sequencer_run=0 */
    CHECK(!seq_running(0) && !seq_running(3), "sequencer_run=0 stops them all");
    msg("zY1Z");
    CHECK(seq_running(0) && seq_running(3), "sequencer_run=1 starts them all");

    seq_add(0, 0, 48, 1, true, "v0l1Z");
    seq_add(3, 0, 48, 1, true, "v0l1Z");
    char m[32];
    snprintf(m, sizeof(m), "S%dZ", RESET_SEQUENCER);
    msg(m);
    amy_simple_fill_buffer();
    amy_simple_fill_buffer();
    CHECK(seq_count(-1) == 0, "RESET_SEQUENCER clears every bus");

    render_ms(500);
    CHECK(seq_ticks(0) > 10, "ticks are counting (%u)", seq_ticks(0));
    snprintf(m, sizeof(m), "S%dZ", RESET_TIMEBASE);
    msg(m);
    render_ms(50);
    CHECK(seq_ticks(0) < 10 && seq_ticks(3) < 10, "RESET_TIMEBASE restarts every count (%u)", seq_ticks(0));
}

static void test_pool_full(void) {
    printf("a full pool refuses new events and keeps the old\n");
    restart();
    int added = 0;
    for (int i = 0; i < 80; ++i)
        if (seq_add(i % N_BUSES, 1000, 48, 1, true, "v0l1Z")) ++added;
    CHECK(added == 64 && seq_count(-1) == 64, "64 of 80 fit a pool of 64 (%d)", added);
    seq_clear(1);
    CHECK(seq_count(-1) == 48 && seq_add(1, 0, 48, 1, true, "v0l1Z"), "clearing a bus makes room again");
}

int main(void) {
    amy_config_t c = amy_default_config();
    c.features.startup_bleep = 0;
    amy_start(c);
    test_tick_rate();
    test_tempo_is_exact_over_time();
    test_one_off();
    test_repeat_and_tags();
    test_two_tempos_at_once();
    test_transport();
    test_tempo_sets_the_bus_tempo_in_amy();
    test_wire();
    test_note_off_survives_a_clear();
    test_machine_wide_messages();
    test_pool_full();
    amy_stop();
    seq_deinit();
    if (failures) { printf("%d FAILURES\n", failures); return 1; }
    printf("all ok\n");
    return 0;
}
