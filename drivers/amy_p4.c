/* AMY on Tulip 2. Two bench hardware setups, selected in amy_hw.h:
 *
 * AMY_PROTO (current): PCM5101 DAC out + PCM1808 ADC in + MIDI
 *   FeatherWing, plus (optionally) the AMYboard shell jacked in over
 *   I2C for its CV chips. P4 is I2S MASTER (the amy/docs/arduino.md
 *   "Audio input DACs" rig, on the P4):
 *     MCLK  GPIO 20 -> 1808 SCKI    (J1-13; 256fs; 5101 SCK stays low)
 *     BCLK  GPIO 21 -> both BCK     (J1-11, bottom row 6th from left)
 *     LRCLK GPIO 22 -> both LRC/LCK (J1-12, top row 6th from left)
 *     DOUT  GPIO 23 -> 5101 DIN     (J1-7,  bottom row 4th from left)
 *     DIN   GPIO  6 <- 1808 OUT     (J1-15, bottom row 8th from left)
 *     MIDI IN  GPIO 46 <- wing RX   (J1-36, top row 3rd from right)
 *     MIDI OUT GPIO 47 -> wing TX   (J1-37, bottom row 2nd from right)
 *     I2C SDA/SCL GPIO 32/33        (J1-26/J1-29; shell CV chips)
 *   1808 straps MD0/MD1/FMT to GND (slave, I2S). Audio needs no bus so
 *   start() always succeeds; CV exists iff the GP8413 answers the I2C
 *   probe. NOTE the P4 is NOT 5V tolerant; the FeatherWing is a 3.3V
 *   board — power it from 3V3.
 *
 * AMYBOARD_SHELL: a real AMYboard with its S3 held in reset (EN low),
 *   11 wires. The PCM9211 is I2S clock master — P4 is SLAVE on its
 *   external 512*fs SCK (MCLK 20 / BCLK 21 / LRCLK 22 in, DOUT 23,
 *   DIN 6), shell I2C on controller 0 (SDA 32 / SCL 33; PCM9211 @0x40,
 *   GP8413 CV DAC @0x58, ADS1015 CV ADC @0x48 — controller 1 belongs
 *   to the GT911 touch), MIDI on the same UART pins. start() probes
 *   the PCM9211 and declines cleanly when no shell is wired.
 *   Ear-verified 2026-07-21: notes out the jack + MIDI IN.
 *
 * Either way this is the clean-room tulip2 replacement for tulipcc's
 * amy_connector.c; AMY itself is the pinned amy/ submodule, unmodified.
 * The matching I2S code inside amy is chosen by amy_i2s.c (the shell
 * needs amy's AMYBOARD slave path; AMY_PROTO uses the default master
 * path).
 */
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"   /* xTaskCreatePinnedToCore */
#include "driver/i2c_master.h"
#include "driver/gpio.h"             /* gate out: one pin, written per block */
#include "esp_err.h"
#include "esp_partition.h"
#include "esp_timer.h"                /* the CV counters' microsecond clock */

#include "py/obj.h"
#include "py/runtime.h"

#include "amy_hw.h"
/* midi_q.h stamps every note-on as it arrives; on this board that clock
 * is esp_timer, the same one the gate ISR and the note-output hook
 * below stamp with, so the bench compares four numbers off ONE clock */
#define MIDI_Q_NOW_US() ((uint64_t)esp_timer_get_time())
#include "midi_q.h"
#include "tulip_bios.h"         /* TULIP_HAS_*, for the exclusive apps */
#include "audio_tap.h"
#include "pcm_mem.h"
#include "lazy_mem.h"
#include "usb_gadget.h"    /* the HS port as a device: MIDI-out + audio hooks */
#include "usb_input.h"     /* the FS host port: MIDI in and out */
#include "amy.h"
#include "i2c_shell.h"
#include "tab5.h"          /* the Tab5's ES8388 (a no-op elsewhere) */

/* ---- pins: board.h, by board. On the EV boards (header J1) they are
 * the same numbers in both bench setups; on the shell, MCLK is an INPUT
 * (PCM9211's 512fs SCK), on AMY_PROTO an OUTPUT (256fs SCKI feeding the
 * PCM1808). The Elecrow is the shell's topology on its own pins. ---- */
#define AMY_PIN_I2S_MCLK   BOARD_I2S_MCLK
#define AMY_PIN_I2S_BCLK   BOARD_I2S_BCLK
#define AMY_PIN_I2S_LRCLK  BOARD_I2S_LRCLK
#define AMY_PIN_I2S_DOUT   BOARD_I2S_DOUT
#define AMY_PIN_I2S_DIN    BOARD_I2S_DIN
#define AMY_PIN_MIDI_IN    BOARD_MIDI_IN
#define AMY_PIN_MIDI_OUT   BOARD_MIDI_OUT
/* I2C pins, port and speed live in i2c_shell.h — the bus is SHARED
 * (the Qw/ST Pad's expander is on the same two wires), so this file
 * asks for it rather than creating it. The GT911 touch bus owns port 1
 * (port_p4.c); a collision there fails i2c_new_master_bus and, before
 * start() raised errors, cost a silent bring-up failure. */
#define PCM9211_ADDR       0x40
#define GP8413_ADDR        0x58
#define ADS1015_ADDR       0x48

static i2c_master_bus_handle_t shell_bus;
static i2c_master_dev_handle_t dev_pcm9211, dev_gp8413, dev_ads1015;

static bool amy_running = false;
/* TWO chips, TWO flags, because they fail SEPARATELY and one flag made
 * the working half unreachable. Measured on the AMY_PROTO bench with an
 * AMYboard jacked in for its CV chips: the scan answers 0x40 and 0x48
 * and NOT 0x58 — the ADS1015 is right there and reading fine, and a
 * single `cv_present` set from the GP8413's probe alone had cv_in
 * refusing to answer because the DAC beside it was missing. */
static bool cv_dac;                /* GP8413 answered during start */
static bool cv_adc;                /* ADS1015 answered during start */
static const char *start_fail;     /* set on hard failure; c_amy raises it */

/* ------------------------------------------------------------------ */
/* I2C bus + codec bring-up                                           */

static esp_err_t shell_i2c_init(void)
{
    esp_err_t err = shell_i2c_bus(&shell_bus);
    if (err != ESP_OK)
        return err;
    i2c_device_config_t d = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                             .scl_speed_hz = SHELL_I2C_HZ};
    d.device_address = PCM9211_ADDR;
    err = i2c_master_bus_add_device(shell_bus, &d, &dev_pcm9211);
    if (err == ESP_OK) {
        d.device_address = GP8413_ADDR;
        err = i2c_master_bus_add_device(shell_bus, &d, &dev_gp8413);
    }
    if (err == ESP_OK) {
        d.device_address = ADS1015_ADDR;
        err = i2c_master_bus_add_device(shell_bus, &d, &dev_ads1015);
    }
    return err;
}

static volatile uint32_t codec_resets;   /* see codec_watch_task */

#if TULIP_AMY_HW_SHELL
/* PCM9211 register recipe (same values amyboard.py writes): power the
 * ADC/DIR/DIT + oscillator, route DIR from RXIN0, main output auto
 * DIR/ADC, and — the part AMY's I2S slave depends on — the PLL and XTI
 * both emitting 512*fs on SCK, which is our external MCLK. */
static const uint8_t pcm9211_regs[][2] = {
    {0x40, 0x33},  /* power down ADC, DIR, DIT, OSC */
    {0x40, 0xC0},  /* normal operation for all */
    {0x34, 0x00},  /* DIR: biphase amps on, input RXIN0 */
    {0x26, 0x01},  /* main out is DIR/ADC when no DIR sync */
    {0x6B, 0x00},  /* main output pins DIR/ADC AUTO */
    {0x30, 0x04},  /* PLL sends 512fs as SCK */
    {0x31, 0x0A},  /* XTI SCK 512fs too */
    {0x60, 0x44},  /* DIT: SPDIF from AUXIN1 through MPO0; MPO1 = VOUT */
    {0x61, 0x20},  /* DIT SCK ratio 512fs (must match 0x30/0x31) */
    {0x78, 0x3D},  /* MPO0 = TXOUT, MPO1 = VOUT */
#if AMY_SAMPLE_RATE == 48000
    /* S/PDIF also SAYS its rate, in the channel status, and all zeros --
     * the reset value -- says 44.1 kHz. A receiver that believes the
     * label over the signal refuses to lock. */
    {0x66, 0x02},  /* DIT channel status bits 24-27: 48 kHz */
#endif
    {0x6F, 0x40},  /* MPIO_A = CLKST, MPIO_B = AUXIN2, MPIO_C = AUXIN1 */
};

static bool pcm9211_init(void)
{
    for (size_t i = 0; i < sizeof pcm9211_regs / sizeof pcm9211_regs[0]; i++) {
        uint8_t wr[2] = {pcm9211_regs[i][0], pcm9211_regs[i][1]};
        if (i2c_master_transmit(dev_pcm9211, wr, 2, 100) != ESP_OK) {
            printf("amy: pcm9211 write 0x%02x failed\n", wr[0]);
            return false;
        }
        uint8_t rd = 0;
        if (shell_i2c_read(dev_pcm9211, wr, 1, &rd, 1, 100) == ESP_OK
            && rd != wr[1])
            printf("amy: pcm9211 reg 0x%02x wrote 0x%02x read 0x%02x\n",
                   wr[0], wr[1], rd);
    }
    return true;
}

/* THE CODEC CAN RESET UNDER A RUNNING SYNTH, so it is looked at twenty
 * times a second and given its registers back. On the first Elecrow
 * prototype, unplugging USB with a battery in dips the chip's 3.3 V: the
 * P4 rides through it and the PCM9211 comes back with its power-on
 * registers, SCK at half the rate the P4's slave I2S expects. Everything
 * then plays very loud and distorted until a reboot, with every reading
 * on this side perfectly normal (2026-12-10). Register 0x31 is the tell:
 * ours is 0x0A and the reset value is 0x1A. Two reads have to agree,
 * so a garbled one costs nothing. The GP8413's range register is
 * volatile too, and goes with it. */
static bool gp8413_init(void);

static bool codec_forgot(void)
{
    const uint8_t reg = 0x31;
    uint8_t rd = 0;
    return shell_i2c_read(dev_pcm9211, &reg, 1, &rd, 1, 20) == ESP_OK
        && rd != 0x0A;
}

static void codec_watch_task(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(50));
        if (!codec_forgot())
            continue;
        vTaskDelay(pdMS_TO_TICKS(20));
        if (!codec_forgot())
            continue;
        codec_resets++;
        printf("amy: the audio codec reset itself, reloading it\n");
        pcm9211_init();
        gp8413_init();
    }
}
#endif /* TULIP_AMY_HW_SHELL */

/* ------------------------------------------------------------------ */
/* THE CV COUNTERS, so the update rate is a reading and not a derivation
 * (2026-09-17). Every I2C transaction the ADC task and the DAC hook make
 * is timed with esp_timer, and c_amy.cv_stats() turns the sums into
 * rates against the time since it was last called and clears them. The
 * ADC's are written on the cv task and the DAC's on amy's render task;
 * each counter has one writer, and a torn read is a stat, not a fault. */
static volatile uint32_t cv_scans;          /* both channels read, once */
static volatile uint32_t cv_txns;           /* ADC I2C transactions */
static volatile uint32_t cv_scan_fail;      /* scans the config write refused */
static volatile uint32_t cv_bus_us;         /* us inside ADC transactions */
static volatile uint32_t cv_scan_gap_max;   /* longest start-to-start, us */
static volatile uint32_t cv_dac_writes;     /* GP8413 transmits, on the DAC task */
static volatile uint32_t cv_dac_us;         /* us inside them */
static volatile uint32_t cv_dac_max_us;     /* the longest one */
static volatile uint32_t cv_dac_posted;     /* samples handed to the DAC task */
static volatile uint32_t cv_dac_skipped;    /* ...superseded before it got to them */
static int64_t cv_stat_t0;                  /* esp_timer at the last cv_stats() */

/* CV out: AMY render hook -> GP8413 DAC                              */

/* osc -> CV channel + 1; 0 = not routed. Sized by config.max_oscs. */
static uint8_t *cv_map;

/* THE RANGE REGISTER IS WRITTEN AT EVERY START, and the note that
 * used to sit below saying it must never be touched was wrong. GP8413
 * date-code batches differ in their power-up output range: the 25+
 * parts on v1.4 boards come up in the range the output stage expects,
 * and the 26+ parts on v1.5 boards come up at HALF it, so CV out spans
 * -10..0 V and cv_out(0) sits at about -5 V at the jack. Register 0x01
 * = 0x11 selects the right range on both -- tulipcc's bench (bac39277,
 * 2026-08) measured it exact on a v1.5 and a no-op on a v1.4, which
 * also retired the "it would double v1.4's outputs" warning that
 * tulipcc#1284 and this file carried. Volatile, so every start. */
static bool gp8413_init(void)
{
    uint8_t bytes[2] = {0x01, 0x11};
    return i2c_master_transmit(dev_gp8413, bytes, 2, 10) == ESP_OK;
}

static void gp8413_write(uint8_t channel, float sample_pm1)
{
    /* [-1, 1] -> nominal [-10 V, +10 V] -> [0x0000, 0x7FFF], through the
     * TL074 output stage with its -9.9 V offset, in the range
     * gp8413_init() selected. */
    float volts = sample_pm1 * 10.0f;
    int32_t v = (int32_t)(((volts + 10.0f) / 20.0f) * 0x8000);
    if (v < 0) v = 0;
    if (v > 0x7FFF) v = 0x7FFF;
    uint8_t bytes[3] = {channel == 0 ? 0x02 : 0x04,
                        (uint8_t)(v & 0xFF), (uint8_t)(v >> 8)};
    int64_t t = esp_timer_get_time();
    i2c_master_transmit(dev_gp8413, bytes, 3, 10);
    uint32_t us = (uint32_t)(esp_timer_get_time() - t);
    cv_dac_writes++;
    cv_dac_us += us;
    if (us > cv_dac_max_us) cv_dac_max_us = us;
}

/* THE DAC IS WRITTEN FROM ITS OWN TASK, NOT THE RENDER'S (2026-09-17).
 * It used to be written from the render hook, which put a 3-byte I2C
 * transaction inside amy's audio thread once per block per routed
 * channel: measured 208 us a write and up to 898 us waiting behind the
 * ADC task's transactions on the same bus -- 14% of the render's wall
 * time for one channel, and a worst case of 62% of a 1.45 ms block
 * (BENCH.md). Now the hook stores the block's sample in a per-channel
 * mailbox and notifies cv_dac_task, which transmits at its own pace.
 * LATEST VALUE WINS: a channel posted twice before the task gets to it
 * is written once, with the newer sample, and cv_dac_skipped counts
 * the older one. The flag is a per-channel bool, so the two writers
 * never read-modify-write one word: the task clears the flag, THEN
 * reads the sample, so a post landing between the two leaves the flag
 * set and the task comes round again. The prompt's cv_out() posts the
 * same way, so nothing but the DAC task ever holds the device handle. */
static volatile float cv_pending[2];
static volatile bool cv_dirty[2];
static TaskHandle_t cv_dac_task_h;

static void cv_post(uint8_t ch, float sample_pm1)
{
    if (ch > 1)
        return;
    cv_pending[ch] = sample_pm1;
    if (cv_dirty[ch])
        cv_dac_skipped++;
    cv_dirty[ch] = true;
    cv_dac_posted++;
    if (cv_dac_task_h)
        xTaskNotifyGive(cv_dac_task_h);
}

static void cv_dac_task(void *arg)
{
    (void)arg;
    for (;;) {
        /* a bounded wait, so a post made before this task existed is
         * still swept, and a lost notify costs at most a tick */
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(20));
        for (uint8_t ch = 0; ch < 2; ch++) {
            if (!cv_dirty[ch])
                continue;
            cv_dirty[ch] = false;
            float v = cv_pending[ch];
            gp8413_write(ch, v);
        }
    }
}

static uint8_t cv_render_hook(uint16_t osc, SAMPLE *buf, uint16_t len)
{
    (void)len;
    if (cv_map == NULL || cv_map[osc] == 0)
        return 0;                      /* not ours: mix to audio as usual */
    cv_post(cv_map[osc] - 1, S2F(buf[0]));
    return 1;                          /* consumed: keep it out of the mix */
}

/* ------------------------------------------------------------------ */
/* THE JACKS ON A SCHEDULE, so an edge lands on a BLOCK and not on a
 * FRAME (2026-09-19).
 *
 * Everything either jack could do was written from Python, which means
 * it happened when some app's frame() ran -- and a frame is 16.6 ms on
 * this panel. Measured with apps/cvgate.py on the bench: a step asked
 * for at 500 ms came out at 513.5, because 500 ms is 30.1 frames and a
 * period can only ever be a whole number of them (31 x 16.57 = 513.7).
 * That is not jitter around the right answer, it is the wrong answer,
 * every time, with the error growing as the rate goes up.
 *
 * So Python stops WRITING the jacks and starts BOOKING them. An event
 * carries the amy millisecond it is wanted at -- amy_sysclock(), the
 * clock c_amy.ticks_ms() already hands out -- and this table is drained
 * once per rendered block from the block-done hook. Resolution is the
 * block, 1.45 ms at 64 samples, and there is NO ACCUMULATING ERROR:
 * every event names an absolute time, so a late frame costs the
 * lookahead and never the cadence.
 *
 * synth.Ticks' discipline, one layer down and for its reason: A CALLER
 * SCHEDULES, IT DOES NOT SET. Booking a moment that has not happened
 * yet is the whole trick -- it makes being a frame early cost nothing,
 * which is the only budget a Python caller can actually meet.
 *
 * A GATE IS WRITTEN WHERE IT IS DECIDED AND CV IS NOT, and that
 * asymmetry is the two chips' rather than a policy: gpio_set_level is
 * about 100 ns so it happens right there on the render thread, while
 * the GP8413 is a 208 us I2C transaction and goes through cv_post's
 * mailbox exactly as the render hook's samples do. It also gives the
 * ORDER a CV/gate rig needs for free -- a gate booked for the same
 * millisecond as a voltage moves FIRST, because the voltage still has
 * a mailbox and a task to cross.
 *
 * PYTHON OWNS THE PINS AND C IS TOLD THE NUMBER. python/gate.py
 * configures the output lazily and low, which is the whole reason gate
 * out idles low from power-on, and the polarity flag beside it is a
 * fact about the ULN2003A on this bench. Restating either here would
 * be two places holding one fact, so gate_pin() records what gate.py
 * has already decided and nothing in C ever picks a pin. */
#define CVQ_SLOTS   64      /* pending events; a bar of a busy pattern */
#define GATE_CH      2      /* GPIO 2 today; 48 is held back (gate.py) */

#define CVQ_FREE 0
#define CVQ_GATE 1
#define CVQ_CV   2

typedef struct {
    uint32_t when;      /* amy_sysclock() milliseconds */
    float    value;     /* gate: 0 or 1. CV: the sample, [-1, 1] */
    uint8_t  kind;
    uint8_t  ch;
} cvq_ev_t;

/* Volatile because two threads share it: bookings come from the
 * MicroPython task and the drain is amy's render thread. `kind` is
 * written LAST behind a fence, so the drain sees a slot either FREE or
 * whole -- there is no lock, and at one booking a frame against a
 * 1.45 ms drain there is nothing a lock would buy. */
static volatile cvq_ev_t cvq[CVQ_SLOTS];
static volatile uint32_t cvq_fired;     /* events acted on since boot */
static volatile uint32_t cvq_dropped;   /* ...and bookings the table refused */
static void (*cvq_prev_hook)(void);

/* Where each gate channel lives, as gate.py reported it. -1 until told,
 * and a channel nobody has claimed writes nothing rather than guessing
 * at a pin. */
static int8_t gate_gpio[GATE_CH] = {-1, -1};
static bool   gate_inv[GATE_CH];

/* WHAT THE JACK DID, which is not what anybody asked for, and that
 * distinction is the whole point of measuring here: an app polling at
 * frame rate cannot see its own gate's period without re-quantising it
 * to the frame it was trying to escape. The first and last rise are
 * kept rather than a running mean, so the average is exact over the
 * whole run and a drift of one part in a thousand shows. */
static volatile bool     gate_level[GATE_CH];
static volatile uint32_t gate_edges[GATE_CH];    /* every change, both ways */
static volatile uint32_t gate_rises[GATE_CH];
static volatile uint32_t gate_first[GATE_CH];    /* amy ms of the first rise */
static volatile uint32_t gate_last[GATE_CH];     /* ...and of the most recent */
static volatile uint32_t gate_per_min[GATE_CH];
static volatile uint32_t gate_per_max[GATE_CH];

static void gate_write(uint8_t ch, bool on)
{
    if (ch >= GATE_CH || gate_gpio[ch] < 0)
        return;
    /* the PIN carries the circuit's polarity and the level above it
     * does not -- gate.py's own rule, read from the other side */
    gpio_set_level((gpio_num_t)gate_gpio[ch],
                   (gate_inv[ch] ? !on : on) ? 1 : 0);
    if (gate_level[ch] == on)
        return;                        /* a re-statement is not an edge */
    gate_level[ch] = on;
    gate_edges[ch]++;
    if (!on)
        return;
    uint32_t now = amy_sysclock();
    if (gate_rises[ch]) {
        uint32_t d = now - gate_last[ch];
        if (!gate_per_min[ch] || d < gate_per_min[ch]) gate_per_min[ch] = d;
        if (d > gate_per_max[ch]) gate_per_max[ch] = d;
    } else {
        gate_first[ch] = now;
    }
    gate_last[ch] = now;
    gate_rises[ch]++;
}

/* Book an event. Every booking stands on its own -- nothing here
 * supersedes anything -- so a caller changing its mind clears first. */
static bool cvq_book(uint8_t kind, uint8_t ch, uint32_t when, float value)
{
    for (int i = 0; i < CVQ_SLOTS; i++) {
        if (cvq[i].kind != CVQ_FREE)
            continue;
        cvq[i].when = when;
        cvq[i].value = value;
        cvq[i].ch = ch;
        __sync_synchronize();
        cvq[i].kind = kind;            /* last: the slot is whole before it is live */
        return true;
    }
    cvq_dropped++;
    return false;
}

/* Drained once per rendered block, on amy's render thread.
 *
 * DUE EVENTS FIRE IN TIME ORDER, which matters exactly when two land in
 * one block: a gate told to rise and then fall inside 1.45 ms must not
 * come out standing high. The inner scan only runs while something is
 * due, so a quiet machine pays one pass of 64 slots a block -- 44k
 * comparisons a second, against a render that has just done 64 samples
 * of every audible oscillator. */
static void cvq_block(void)
{
    uint32_t now = amy_sysclock();
    for (;;) {
        int best = -1;
        for (int i = 0; i < CVQ_SLOTS; i++) {
            if (cvq[i].kind == CVQ_FREE || !AMY_TIME_GEQ(now, cvq[i].when))
                continue;
            if (best < 0 || !AMY_TIME_GEQ(cvq[i].when, cvq[best].when))
                best = i;
        }
        if (best < 0)
            break;
        uint8_t kind = cvq[best].kind, ch = cvq[best].ch;
        float value = cvq[best].value;
        cvq[best].kind = CVQ_FREE;
        if (kind == CVQ_GATE)
            gate_write(ch, value > 0.5f);
        else
            cv_post(ch, value);
        cvq_fired++;
    }
    if (cvq_prev_hook)
        cvq_prev_hook();
}

/* Called from start() AFTER amy_start() and BEFORE audio_tap_install(),
 * so the tap chains onto this instead of replacing it -- amy's own
 * startup overwrites hook slots, which midi_q.h documents at length. */
static void cvq_install(void)
{
    if (amy_global.config.amy_external_block_done_hook == cvq_block)
        return;
    cvq_prev_hook = amy_global.config.amy_external_block_done_hook;
    amy_global.config.amy_external_block_done_hook = cvq_block;
}

/* ------------------------------------------------------------------ */
/* AMY'S OWN NOTE OUTPUTS LAND HERE (shorepine/amy#1172).
 *
 * amy can send a SYNTH's note events to a control output instead of --
 * or as well as -- its oscillators: 1V/oct plus a gate, or a MIDI
 * channel. What it hands over is an index into a flat list of control
 * outputs and a VOLTAGE, and it deliberately holds no opinion about
 * what one of them physically is. This function is the whole of this
 * board's half of that contract:
 *
 *     0, 1   the GP8413's two CV jacks
 *     2      gate out -- the ULN2003A cascade on GPIO 2 (python/gate.py)
 *     3      a second gate on GPIO 48, if anyone ever wires one
 *
 * A GATE IS A CONTROL OUTPUT DRIVEN TO A VOLTAGE, which is why the two
 * pins sit in the same list as the two DACs, and why asking for a gate
 * on a CV jack (`note_output=1,0,1`) costs nothing to support -- it
 * just lands on the other branch. amy only ever sends 0 or the gate
 * voltage it was configured with, so the threshold is anywhere between
 * them; 1 V is clear of both.
 *
 * It runs on amy's render thread as the note event is applied, which is
 * the point: the edge lands at block resolution rather than at the
 * frame rate a Python caller can promise. A gpio_set_level is ~100 ns
 * and cv_post is a flag and a notify, which is the budget the hook is
 * documented to have.
 *
 * WHICH PIN IS GATE 0 IS STILL PYTHON'S. gate.py configures it lazily
 * and low and reports the number through c_amy.gate_pin(); an app that
 * has never touched the gate leaves gate_gpio[] at -1 and gate_write()
 * does nothing, which is what keeps the boot-low bargain intact even
 * with amy driving.
 */
/* 0,1 the DACs; 2,3 the gates; 4..9 PHANTOM -- nothing behind them, so
 * a note output aimed there stamps and drives nothing. The bench aims a
 * synth's VELOCITY output at one: amy writes it on every note-on and
 * never on a release, which the gate (held high through legato) and the
 * pitch (rewritten on a legato release) both fail to promise -- and
 * parks a synth's pitch and gate on two more when the jacks are not to
 * be echoed, so the stamps land either way. */
#define NOTE_OUT_PHANTOM 6
#define NOTE_OUT_CH (2 + GATE_CH + NOTE_OUT_PHANTOM)
/* amy refuses a channel at or past AMY_MAX_CV_OUT with a stderr line
 * per note -- on this board a UART print inside the audio path -- and
 * the first cut shipped with the phantoms past it, so neither sounded
 * stamp ever landed. The build sets it (micropython.cmake); this is
 * the check that the two lists agree. */
_Static_assert(NOTE_OUT_CH <= AMY_MAX_CV_OUT,
               "AMY_MAX_CV_OUT must cover the phantom control outputs");

/* WHEN AMY EXECUTED A NOTE, per control output. This hook runs on the
 * render thread as the note event is APPLIED, which makes it the one
 * place on this machine that can say which block a note-on played in:
 * a MIDI note-on off the USB gadget and a cv_trigger off the gate jack
 * both land in the delta queue and both play at a block boundary, and
 * neither has a timestamp of its own. So a bench gives each synth a
 * note output and reads the stamps back (c_amy.note_out_state). For a
 * GATE channel the stamp is the RISE -- a note-on and nothing else; a
 * CV channel stamps every write, and carries the volts, which for a
 * pitch output is the note amy decided on, readable as
 * (volts - offset) * scale. A note output on a channel with no pin
 * behind it (3, GPIO 48, unwired) stamps and drives nothing, which is
 * what makes it a free observation point. */
static volatile uint32_t noteout_n[NOTE_OUT_CH];
static volatile int64_t  noteout_us[NOTE_OUT_CH];
static volatile float    noteout_volts[NOTE_OUT_CH];
static volatile int64_t  noteout_age_us[NOTE_OUT_CH];  /* CV in 0's sample age at the write */
static float             noteout_prev[NOTE_OUT_CH];
static volatile int64_t  cv_sample_us[2];  /* esp_timer at each ADC channel's last read */

static void cv_output_hook(uint8_t channel, float volts)
{
    if (channel < NOTE_OUT_CH) {
        bool is_gate = channel >= 2 && channel < 2 + GATE_CH;
        bool stamp = !is_gate || (volts >= 1.0f && noteout_prev[channel] < 1.0f);
        noteout_prev[channel] = volts;
        if (stamp) {
            int64_t now = esp_timer_get_time();
            noteout_volts[channel] = volts;
            noteout_us[channel] = now;
            /* how stale the PITCH INPUT (CV in 0) was as this note was
             * applied: a cv_trigger's note was decoded from that sample,
             * so a bench can tell a read that predates the gate edge */
            noteout_age_us[channel] = now - cv_sample_us[0];
            noteout_n[channel]++;
        }
    }
    if (channel < 2)
        cv_post(channel, volts / 10.0f);
    else if (channel < 2 + GATE_CH)
        gate_write(channel - 2, volts >= 1.0f);
    /* ...and a phantom channel goes nowhere, by design */
}

/* ------------------------------------------------------------------ */
/* GATE IN: a GPIO that amy sees as a THIRD CV INPUT.
 *
 * amy's cv_trigger (src/cv_trigger.c) turns a CV input crossing a
 * threshold into a wire message, polled once per rendered block with
 * no Python in the path -- and it only knew the two ADC channels. Gate
 * in is a GPIO (python/gate.py: 3, behind a ULN2003A that inverts on
 * the way in), so the coef hook answers channel 2 with 0 or 5 V read
 * straight off the pin (AMY_MAX_CV_IN=3, micropython.cmake) and
 *
 *     amy.send(cv_trigger='2,2.5,1.0,0,1,-3.75,i20n%vl1')
 *
 * fires a note on synth 20 when the gate rises, pitched off CV in 1 (the
 * scale and offset are amy's octaves with 0 at note 69; synth.py's
 * cv_gate() converts from semitones):
 * the same shape a converter box implements, inside the synth. The
 * pin is a register read on the render thread; nothing waits.
 *
 * THE EDGE IS ALSO STAMPED FROM AN ISR, because "when did the gate
 * arrive" is the one number a block-rate poll cannot give -- it sees
 * the edge up to a block late, and a bench that puts the gate beside
 * a MIDI note-on needs the physical moment. The handler is a level
 * read and a timestamp, gate.py's own two-statement rule in C, where
 * a trigger train cannot flood a scheduler. gate.py still owns the
 * pin: it configures it (an input, lazily) and hands the number and
 * the polarity down through c_amy.gate_in_pin(); the Python soft IRQ
 * it used to arm stays unarmed once C holds the pin, since a second
 * gpio_isr_handler_add on one pin REPLACES the first. */
static void cv_scan_kick_from_isr(void);   /* below, with the ADC task */

static int8_t gate_in_gpio = -1;
static bool   gate_in_inv;
static volatile bool     gate_in_level;      /* the GATE's level, polarity applied */
static volatile uint32_t gate_in_edges;      /* every change, both ways */
static volatile uint32_t gate_in_rises;
static volatile int64_t  gate_in_edge_us;    /* esp_timer at the last edge */
static volatile int64_t  gate_in_rise_us;    /* ...and at the last rise */

static bool gate_in_read(void)
{
    if (gate_in_gpio < 0)
        return false;
    bool on = gpio_get_level((gpio_num_t)gate_in_gpio) != 0;
    return gate_in_inv ? !on : on;
}

static void gate_in_isr(void *arg)
{
    (void)arg;
    bool on = gate_in_read();
    int64_t now = esp_timer_get_time();
    gate_in_level = on;
    gate_in_edges++;
    gate_in_edge_us = now;
    if (on) {
        gate_in_rises++;
        gate_in_rise_us = now;
        /* A RISING GATE KICKS THE ADC, because the pitch a cv_trigger
         * reads when it fires (a block or two from now) would otherwise
         * be whatever the 250 Hz scan last saw -- up to 4 ms old, which
         * for a converter that moves CV and gate together is the
         * PREVIOUS key's pitch. Measured on the bench (a Kenton Pro
         * Solo, 2026-09-22): two of five notes played the key before.
         * The scan takes ~1 ms, the trigger's debounce is at least
         * 1.45, so a scan started at the edge is fresh in time. */
        cv_scan_kick_from_isr();
    }
}

/* what amy's coef hook answers for channel 2: the gate as a voltage */
static float gate_in_volts(void)
{
    return gate_in_read() ? 5.0f : 0.0f;
}

/* ------------------------------------------------------------------ */
/* CV in: ADS1015 poll task -> cached floats -> AMY coef hook         */

/* ADS1015 config-register recipe (matches the amyboard values):
 * single-shot, 3300 SPS, PGA 2.048 V, mux = single-ended channel N. */
#define ADS1015_REG_CONVERT 0x00
#define ADS1015_REG_CONFIG  0x01
#define ADS1015_CFG_BASE    (0x0003 /* comparator off */ | 0x00E0 /* 3300 SPS */ \
                             | 0x0100 /* single-shot */ | 0x8000 /* start */     \
                             | 0x0400 /* PGA 2.048V */)
#define ADS1015_MUX_SINGLE0 0x4000
#define ADS1015_OS_READY    0x8000

static float cv_cached[2];


static esp_err_t ads1015_write(uint8_t reg, uint16_t v)
{
    uint8_t wr[3] = {reg, (uint8_t)(v >> 8), (uint8_t)(v & 0xFF)};
    int64_t t = esp_timer_get_time();
    esp_err_t err = i2c_master_transmit(dev_ads1015, wr, 3, 10);
    cv_bus_us += (uint32_t)(esp_timer_get_time() - t);
    cv_txns++;
    return err;
}

static uint16_t ads1015_read(uint8_t reg)
{
    uint8_t rd[2] = {0, 0};
    int64_t t = esp_timer_get_time();
    i2c_master_transmit_receive(dev_ads1015, &reg, 1, rd, 2, 10);
    cv_bus_us += (uint32_t)(esp_timer_get_time() - t);
    cv_txns++;
    return ((uint16_t)rd[0] << 8) | rd[1];
}

/* THE CONVERSION IS WAITED FOR, NOT POLLED (2026-09-17). Each channel
 * used to cost a config write and then reads of the config register
 * until its ready bit set -- four to five transactions at ~200 us of
 * IDF driver time each, 1.75 ms of bus per scan, the ADC holding the
 * shared bus 44% of the time at 250 Hz. A single-shot conversion at
 * 3300 SPS takes 303 us, so the task now arms a one-shot esp_timer for
 * ADS1015_CONV_US after the write, sleeps on a task notification until
 * it fires, and reads the conversion register once: two transactions a
 * channel. The timer's callback runs on esp_timer's task, so the notify
 * is a plain task-to-task give. The wait is bounded by a tick in case a
 * notify is ever lost; a read that landed early would return the
 * PREVIOUS conversion, one scan stale, which the bench's latency test
 * would show as a 4 ms step in its distribution -- it did not. */
#define ADS1015_CONV_US 350
static TaskHandle_t cv_task_h;
static esp_timer_handle_t cv_conv_timer;
/* ONE notification, two senders, so each says which it was: the timer
 * flags a finished conversion, the gate ISR flags a scan wanted now.
 * A kick landing mid-conversion must not be read as the conversion
 * being done -- a read that lands early returns the PREVIOUS sample,
 * which is exactly the stale pitch the kick exists to prevent. */
static volatile bool cv_conv_flag, cv_kick;
static volatile uint32_t cv_kicks;

static void cv_conv_done(void *arg)
{
    (void)arg;
    cv_conv_flag = true;
    if (cv_task_h)
        xTaskNotifyGive(cv_task_h);
}

static void cv_scan_kick_from_isr(void)
{
    cv_kick = true;
    if (cv_task_h) {
        BaseType_t woken = pdFALSE;
        vTaskNotifyGiveFromISR(cv_task_h, &woken);
        portYIELD_FROM_ISR(woken);
    }
}

static void cv_read_task(void *arg)
{
    (void)arg;
    cv_task_h = xTaskGetCurrentTaskHandle();
    const esp_timer_create_args_t ta = {.callback = cv_conv_done,
                                        .dispatch_method = ESP_TIMER_TASK,
                                        .name = "amy_cvadc"};
    if (esp_timer_create(&ta, &cv_conv_timer) != ESP_OK)
        cv_conv_timer = NULL;
    /* BENCH-CALIBRATED, and both numbers below moved together because
     * fixing either one alone makes it worse (tulipcc#1284, 2026-08-07:
     * cv_out looped into cv_in, cv_out itself verified on a multimeter).
     * The measured transfer is linear, raw = 20080 + 2003*V.
     *
     * The constants this shipped with (1058/21312) never described this
     * hardware, and the mapping's -10.0 offset was wrong the other way —
     * so the two errors very nearly cancelled and cv_in read about
     * 0.99*V - 0.61: right, except for a constant -0.6 V that looked
     * like an analog fault rather than arithmetic.
     *
     * The ADC saturates at raw 32752, so the READABLE window is about
     * -10 V to +6.3 V and anything above reads +6.3. The jack is still
     * fine to +/-10 V — only the reading clips, which is what a 1V/oct
     * quantizer's top octaves run into.
     *
     * THOSE ARE THE EV RIG'S NUMBERS. The Elecrow board's divider is a
     * different one, so both constants are in board.h. */
    /* one scan per AMY block so CV tracks the audio cadence */
    TickType_t period = (AMY_BLOCK_SIZE * configTICK_RATE_HZ
                         + AMY_SAMPLE_RATE / 2) / AMY_SAMPLE_RATE;
    if (period == 0) period = 1;
    /* A chip that answered the boot probe and then NACKs at runtime is a
     * loose jumper or a probe false-positive, and this task must not
     * spend the rest of the session failing at block rate on the shared
     * shell bus: the config write is the canary (fail it and the scan is
     * skipped whole), and a few consecutive failed scans disable CV-in
     * for the session -- one printed line, task gone. cv_in() then
     * raises "no CV", which is the honest answer. */
    int bad_scans = 0;
    int64_t first_bad = 0;
    int64_t prev_start = 0;
    for (;;) {
        int64_t start = esp_timer_get_time();
        if (prev_start) {
            uint32_t gap = (uint32_t)(start - prev_start);
            if (gap > cv_scan_gap_max) cv_scan_gap_max = gap;
        }
        prev_start = start;
        bool scanned = true;
        for (uint8_t ch = 0; ch < 2; ch++) {
            if (ads1015_write(ADS1015_REG_CONFIG,
                              ADS1015_CFG_BASE
                              | (ADS1015_MUX_SINGLE0 | (ch << 12))) != ESP_OK) {
                if (bad_scans++ == 0)
                    first_bad = esp_timer_get_time();
                cv_scan_fail++;
                scanned = false;
                break;
            }
            bad_scans = 0;
            /* the conversion runs while this task sleeps; the timer
             * wakes it, or a tick does if the timer could not be made */
            if (cv_conv_timer) {
                cv_conv_flag = false;
                esp_timer_start_once(cv_conv_timer, ADS1015_CONV_US);
                /* wait for the TIMER's notify; a gate kick arriving in
                 * here wakes the take too, so keep waiting until the
                 * conversion flag says so, bounded by a tick as before */
                while (!cv_conv_flag) {
                    if (ulTaskNotifyTake(pdTRUE, 1) == 0)
                        break;
                }
            } else {
                vTaskDelay(1);
            }
            /* SIGNED: a jack below the window pulls the pin under ground
             * and reads a little negative, which as an unsigned number
             * was +21 V. Clamped, since it is the ADC's floor. */
            int32_t raw = (int16_t)ads1015_read(ADS1015_REG_CONVERT);
            if (raw < 0) raw = 0;
            cv_cached[ch] = (float)(raw - BOARD_CV_IN_ZERO)
                            / (float)BOARD_CV_IN_PER_VOLT;
            cv_sample_us[ch] = esp_timer_get_time();
        }
        if (scanned)
            cv_scans++;
        /* GIVE UP ON TIME, NOT ON A COUNT. The bus is shared, and a
         * write waits for it inside its own 10 ms: four scans in a row
         * fit inside one slow transaction by another device (the
         * Elecrow's STC8 battery MCU stretching a read was enough, and
         * CV-in went dark for the session on a board whose ADC was
         * fine). Two seconds of nothing but failures is a missing chip;
         * anything shorter is a busy bus, waited out a little apart. */
        if (bad_scans) {
            if (bad_scans >= 4 &&
                esp_timer_get_time() - first_bad >= 2000000) {
                printf("amy: CV ADC stopped answering, cv_in disabled\n");
                cv_adc = false;
                vTaskDelete(NULL);
            }
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        /* the idle cadence, cut short by a gate edge: a kick already
         * pending scans again at once, and one landing during the wait
         * wakes it. Relative rather than delay-until now, which the CV
         * cadence does not mind and a kick would have disturbed anyway. */
        if (!cv_kick)
            ulTaskNotifyTake(pdTRUE, period);
        if (cv_kick) {
            cv_kick = false;
            cv_kicks++;
        }
    }
}

/* audio-thread side: cached value only, never I2C -- and channel 2 is
 * GATE IN off the pin, the third CV input (see gate_in_isr above) */
static float cv_coef_hook(uint16_t channel)
{
    if (channel < 2)
        return cv_cached[channel];
    if (channel == 2)
        return gate_in_volts();
    return 0.0f;
}

/* ------------------------------------------------------------------ */
/* start                                                              */

/* Gamma9001 drum banks: mmap the raw drums.bin from the `drums` flash
 * partition and hand it to AMY, which serves PCM presets 256+ straight
 * out of mapped flash (the TR-808 kit at presets 0..18 is baked into
 * the binary). Missing partition = those presets stay silent; nothing
 * else is affected. Mirror of tulipcc's mount_gamma9001_drums. */
static void mount_drums(void)
{
    const esp_partition_t *part = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "drums");
    if (part == NULL) {
        printf("amy: no drums partition, gamma presets unavailable\n");
        return;
    }
    const void *map = NULL;
    esp_partition_mmap_handle_t handle;   /* lives as long as AMY: never unmapped */
    if (esp_partition_mmap(part, 0, part->size, ESP_PARTITION_MMAP_DATA,
                           &map, &handle) != ESP_OK || map == NULL) {
        printf("amy: drums partition mmap failed\n");
        return;
    }
    amy_set_gamma9001_pcm((const int16_t *)map);
}

static bool tulip_amy_start(void)
{
    if (amy_running)
        return true;
    mount_drums();

#if TULIP_AMY_HW_SHELL
    if (shell_bus == NULL && shell_i2c_init() != ESP_OK) {
        start_fail = "shell i2c bus init failed (controller in use?)";
        return false;
    }
    /* no PCM9211 answering = no shell wired; don't start an I2S slave
     * with no external clock */
    if (shell_i2c_ping(dev_pcm9211, 50) != ESP_OK) {
        printf("amy: no PCM9211 at 0x40 — AMYboard shell not connected\n");
        return false;
    }
    /* codec first: AMY's slave I2S needs the 512fs SCK running before
     * the channels are enabled */
    if (!pcm9211_init()) {
        start_fail = "pcm9211 register writes failed";
        return false;
    }
    cv_dac = cv_adc = true; /* the shell always carries both CV chips */
    if (!gp8413_init())
        printf("amy: gp8413 range write failed, CV out will be half scale\n");
#elif TULIP_BOARD_TAB5
    /* No CV chips, and no probing for them either: the Tab5's internal
     * bus carries an INA226 whose address is somewhere in 0x40..0x4F,
     * so an ACK at 0x48 would be the battery monitor read as a CV ADC. */
    cv_dac = cv_adc = false;
#else
    /* AMY_PROTO: audio needs no bus, but the AMYboard shell's I2C can
     * be jacked in for its CV DAC/ADC. Probe, never gate: a missing
     * shell just means no CV. */
    if (shell_bus == NULL && shell_i2c_init() != ESP_OK) {
        printf("amy: shell i2c unavailable, CV disabled\n");
    } else {
        cv_dac = shell_i2c_ping(dev_gp8413, 50) == ESP_OK;
        cv_adc = shell_i2c_ping(dev_ads1015, 50) == ESP_OK;
        if (cv_dac && !gp8413_init())
            printf("amy: gp8413 range write failed, CV out will be half scale\n");
    }
#endif

    amy_config_t c = amy_default_config();
    c.audio = AMY_AUDIO_IS_I2S;
    c.i2s_bclk = AMY_PIN_I2S_BCLK;
    c.i2s_lrc = AMY_PIN_I2S_LRCLK;
    c.i2s_dout = AMY_PIN_I2S_DOUT;
#if TULIP_AMY_AUDIO_IN
    /* Same fields both ways, opposite clock direction: on the shell,
     * MCLK is the PCM9211's 512fs SCK coming IN (amy's slave path); on
     * AMY_PROTO amy is master and EMITS 256fs on MCLK, which is exactly
     * the SCKI the PCM1808 ADC wants (its data comes back on DIN). */
    c.i2s_mclk = AMY_PIN_I2S_MCLK;
    c.i2s_din = AMY_PIN_I2S_DIN;
    c.features.audio_in = 1;
#else
    /* Out only — see TULIP_AMY_AUDIO_IN in amy_hw.h. Both pins are left
     * UNSET rather than set and ignored: amy's I2S setup reads these
     * fields to decide what to claim, so naming a pin here is asking the
     * driver to drive it. On AMY_PROTO the PCM5101 self-clocks from
     * BCLK, so dropping MCLK costs the DAC nothing. */
    c.features.audio_in = 0;
#endif

#if BOARD_MIDI_IN >= 0
    c.midi = AMY_MIDI_IS_UART;
    c.midi_uart = 1;
    c.midi_in = AMY_PIN_MIDI_IN;
    c.midi_out = AMY_PIN_MIDI_OUT;
#else
    /* no DIN/TRS jack (the Tab5): MIDI is the USB host port's and BLE's,
     * both of which reach amy through amy_event_midi_message_received
     * and its output hook, with no UART for amy to own */
    c.midi = AMY_MIDI_IS_NONE;
#endif
#if BOARD_MIDI_OUT_HIGH >= 0
    /* the TRS leg the UART is NOT driving is the loop's current source,
     * held high -- AMYboard's two-leg MIDI out (board.h) */
    gpio_reset_pin(BOARD_MIDI_OUT_HIGH);
    gpio_set_direction(BOARD_MIDI_OUT_HIGH, GPIO_MODE_OUTPUT);
    gpio_set_level(BOARD_MIDI_OUT_HIGH, 1);
#endif

    /* synth 1 etc. ready at boot. The C bleep is OFF: tulip.py plays the
     * startup sting (python/stings.py) in its place, which proves wired
     * audio the same way and is a preference (settings, Startup). */
    c.features.default_synths = 1;
    c.features.startup_bleep = 0;

    /* pool sizes: amy's defaults (250 oscs / 64 voices) are sized for
     * the S3. The P4 has 32 MB PSRAM and these structs live there
     * (ram_caps_synth below); idle oscs cost no render time, so size
     * for the CPU we actually have. amybench measured the default pool
     * running dry at ~22 Juno voices while the cores sat half idle.
     *
     * Kept IDENTICAL to the desktop (drivers/amy_desktop.c) on purpose:
     * an app that allocates through python/synth.py must get the same
     * answer on a laptop as on the board, or "it worked on the mac"
     * means nothing.
     *
     * 192 voices is sized to the OSC pool, not to any limit of amy's:
     * a voice costs oscs_per_voice oscs, and at the Juno's 5 that is
     * ~204 voices before 1024 oscs run dry. Raising it only helps
     * patches small enough that many more voices fit. (It used to be
     * capped at 255 by amy's uint8_t osc_to_voice map; shorepine/amy#977
     * widened that, so the ceiling is now 65535 and this is purely a
     * tuning choice.) */
    c.max_oscs = 1024;
    c.max_voices = 192;

    /* 1024 addressable sequencer tags, four times amy's default of 256.
     *
     * The TABLE is cheap: sequence_info_t is 12 bytes, so this is 3 KB
     * -> 12 KB, and on the P4 it lands in PSRAM with everything else
     * under ram_caps_synth. What is not free is the per-tick scan --
     * sequencer_process_tick sweeps 0..highest_tag, and highest_tag is a
     * HIGH-WATER MARK that never comes down when a sequence is cleared.
     * So the ceiling costs nothing by itself; using a high tag costs for
     * the rest of the session.
     *
     * Two things make 1024 safe anyway. synth.py packs Seq blocks from
     * the BOTTOM, so highest_tag tracks what is actually allocated
     * rather than the ceiling. And the number that bounds the worst case
     * is the catch-up burst: sequencer_check_and_fill drains every
     * elapsed tick in one call inside the render path, skipping ahead
     * only past a full second of backlog, so at 240 BPM that is 192
     * ticks x 1024 entries ~= 2 ms -- inside a 5.8 ms audio block. At
     * 4096 the same burst is ~8 ms, longer than a block, which is where
     * this stops being free and starts clicking.
     *
     * AMY 1.2.111 adds 256 ANONYMOUS slots PAST this number, for the 1-
     * and 2-value ticks= forms that carry no tag, so the table is really
     * 1280 entries.
     *
     * THE SCAN CAVEAT ABOVE IS HISTORY as of 1.2.115: shorepine/amy#1017
     * threads the occupied slots through the table as an ascending list,
     * so a tick costs what is scheduled NOW rather than the high-water
     * mark, and a cleared sequence really goes away. The anonymous pool
     * is what made that urgent -- an untagged event lands at index 1024+
     * and used to pin the sweep at the top of the table for the rest of
     * the session. Kept here because the old shape is a mistake that is
     * easy to reintroduce, not because it still bites. */
    c.max_sequencer_tags = 1024;

    /* 16 FX buses -- bus 0 is the machine's shared default, 1..15 are
     * handed out per app by synth.py so each gets its own volume and
     * effects. Same number on every target for the pool-size rule. A
     * bus costs a few KB of mix buffers even idle; its effects allocate
     * only when switched on. */
    c.max_buses = 16;

    /* big structures to PSRAM (32 MB), block/fbl stay internal for the
     * render loop — the same split the S3 amyboard uses */
    c.ram_caps_events = MALLOC_CAP_SPIRAM;
    c.ram_caps_synth = MALLOC_CAP_SPIRAM;
    c.ram_caps_delay = MALLOC_CAP_SPIRAM;
    c.ram_caps_sample = MALLOC_CAP_SPIRAM;
    c.ram_caps_sysex = MALLOC_CAP_SPIRAM;

    /* the render hook DRIVES the DAC and the coef hook READS the ADC, so
     * each rides on its own chip rather than on "CV is here" */
    if (cv_dac)
        c.amy_external_render_hook = cv_render_hook;
    /* UNCONDITIONAL since gate in became CV channel 2: a cv_trigger off
     * the gate jack wants no ADC to have answered a probe, and without
     * the chip channels 0 and 1 read the 0.0 they always did */
    c.amy_external_coef_hook = cv_coef_hook;
    /* ...and amy's note outputs, unconditionally: a gate is a GPIO and
     * wants no CV chip to have answered a probe. */
    c.amy_external_cv_output_hook = cv_output_hook;

    amy_start(c);

    midi_q_install();   /* AFTER start: see midi_q.h */
    cvq_install();        /* ...the jack scheduler, BEFORE the tap so it chains */
    audio_tap_install();  /* ...and the output tap, for the same reason */
    usb_gadget_amy_up();  /* ...and the USB gadget's MIDI-out and audio hooks */
    usb_input_amy_up();   /* ...and the HOST port's MIDI, in and out */
#if TULIP_BOARD_TAB5
    /* the ES8388 last: it is a slave on the clocks amy_start just began,
     * and its state machine restarts against them */
    if (tab5_codec_init() != ESP_OK)
        printf("amy: ES8388 did not answer -- no sound from the speaker\n");
#endif

    if (cv_dac) {
        cv_map = malloc_caps(c.max_oscs, MALLOC_CAP_INTERNAL);
        if (cv_map)
            memset(cv_map, 0, c.max_oscs);
        /* above the CV read task and the MicroPython task, well under
         * amy's render: a DAC sample is worth more than a scan */
        xTaskCreatePinnedToCore(cv_dac_task, "amy_cvdac", 3072, NULL,
                                tskIDLE_PRIORITY + 6, &cv_dac_task_h,
                                SHELL_I2C_CORE);
    }
#if TULIP_AMY_HW_SHELL
    xTaskCreatePinnedToCore(codec_watch_task, "amy_codec", 3072, NULL,
                            tskIDLE_PRIORITY + 1, NULL, SHELL_I2C_CORE);
#endif
    if (cv_adc)
        xTaskCreatePinnedToCore(cv_read_task, "amy_cv", 4096, NULL,
                                tskIDLE_PRIORITY + 1, NULL, SHELL_I2C_CORE);
    /* Deliberately SILENT on success, like the desktop driver: the boot
     * banner is one line. What this used to name -- which of the two
     * bench rigs is live, and whether the CV chips answered a probe --
     * is a question about the HARDWARE rather than about the boot, and
     * `c_amy.limits()` and the cv calls answer it on demand. A failure
     * still gets a line, from the Python side that has a console. */
    amy_running = true;
    return true;
}

/* ------------------------------------------------------------------ */
/* the c_amy MicroPython module — exactly the surface amy/__init__.py  */
/* binds in its `import c_amy` branch, plus start() and midi_in()      */

static mp_obj_t c_amy_start(void)
{
    start_fail = NULL;
    bool ok = tulip_amy_start();
    /* Take the MIDI hook HERE as well as inside the bring-up. Two
     * reasons, and the second is why it is not just belt-and-braces:
     * start() is also the call that returns early when amy is already
     * running, so a re-start would otherwise leave the hook wherever it
     * was; and anything in amy that installs its own hook later (its
     * default-synth setup does) has already run by the time we return. */
    midi_q_install();
    if (!ok && start_fail != NULL)
        mp_raise_msg_varg(&mp_type_RuntimeError, MP_ERROR_TEXT("amy: %s"),
                          start_fail);
    return mp_obj_new_bool(ok);   /* False = no shell answered the probe */
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_start_obj, c_amy_start);

#define WIRE_N 4096
static char *wire_buf(void)     /* shared: both callers hold the GIL throughout */
{
    static char *buf;
    if (buf == NULL && (buf = tulip_ext_calloc(WIRE_N)) == NULL)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for amy's wire buffer"));
    return buf;
}

static mp_obj_t c_amy_send_wire(mp_obj_t msg_in)
{
    /* amy_add_message takes a mutable char*; MP strings are const, and
     * stored patches can run long — bounce through one buffer */
    char *buf = wire_buf();
    size_t len;
    const char *s = mp_obj_str_get_data(msg_in, &len);
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("amy not running (no AMYboard shell?)"));
    if (len >= WIRE_N)
        mp_raise_ValueError(MP_ERROR_TEXT("amy message too long"));
    memcpy(buf, s, len);
    buf[len] = 0;
    amy_add_message(buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_send_wire_obj, c_amy_send_wire);

/* The SYSEX-MARKED wire path — amy's Python package sends a transfer's
 * PAYLOAD chunks (load_sample_bytes, transfer_file) through this so
 * base64 sample data can never be misread as a regular command. Same
 * bounce buffer as send_wire, different entry point on amy's side.
 * Without it memory-PCM loading raises NotImplementedError. */
static mp_obj_t c_amy_send_wire_from_sysex(mp_obj_t msg_in)
{
    char *buf = wire_buf();
    size_t len;
    const char *s = mp_obj_str_get_data(msg_in, &len);
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("amy not running"));
    if (len >= WIRE_N)
        mp_raise_ValueError(MP_ERROR_TEXT("amy message too long"));
    memcpy(buf, s, len);
    buf[len] = 0;
    amy_send_wire_from_sysex(buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_send_wire_from_sysex_obj,
                                 c_amy_send_wire_from_sysex);

/* c_amy.midi_bytes(b"...") — feed a MIDI message in as if it had arrived.
 *
 * amy_event_midi_message_received() is amy's own entry point for a
 * received message: the UART path on the P4 and CoreMIDI on the mac both
 * end up here, and it is where the external hook is called from. So this
 * exercises the WHOLE path — amy's note handling, the chained Juno CC
 * handler, and our ring — which is how the hook chain can be tested
 * without a controller plugged in. It is also how a soft keyboard or a
 * pattern generator would play the machine. */
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_bytes_obj, 1, 2, midi_q_py_bytes);
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_midi_queue_obj, midi_q_py_queue);
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_to_synth_obj, 1, 2, midi_q_py_to_synth);

/* c_amy.midi_out(b"...") — send a MIDI message OUT of the machine.
 *
 * The mirror of midi_bytes above, and deliberately a different call: one
 * puts a message into the machine as if it had arrived, the other puts it
 * on the wire. A control surface wants both and wants to choose, which is
 * midicontrol's "send to apps" checkbox.
 *
 * amy owns the port either way — this is its own entry point for exactly
 * this (amy_midi.c, "for external programs to send MIDI data OUT using
 * AMY"), and it lands on whatever midi_out() is for the platform: UART1
 * here (AMY_PIN_MIDI_OUT), CoreMIDI on the mac, WebMIDI in a browser. */
/* With a port, the message goes out that one only: AMY_MIDI_PORT_UART is
 * the DIN/TRS jack, AMY_MIDI_PORT_USB is both USB paths (the computer on
 * the gadget port and any MIDI device on the host port). Both USB paths
 * ride amy's output hook, which every send calls; see usb_input.c for
 * how a jack-only send keeps them out. */
extern volatile void *tulip_midi_usb_skip_task;
/* Also an exclusive app's (exec_jacks.h), from its own task. */
void tulip_midi_out_port(uint8_t port, uint8_t *bytes, uint32_t n)
{
    if (port == AMY_MIDI_PORT_UART)
        tulip_midi_usb_skip_task = (void *)xTaskGetCurrentTaskHandle();
    amy_external_midi_output_port(port, bytes, n);
    tulip_midi_usb_skip_task = NULL;
}

static mp_obj_t c_amy_midi_out(size_t n, const mp_obj_t *args)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(args[0], &bi, MP_BUFFER_READ);
    if (bi.len == 0)
        return mp_const_none;
    if (n < 2 || args[1] == mp_const_none) {
        amy_external_midi_output((uint8_t *)bi.buf, (uint32_t)bi.len);
        return mp_const_none;
    }
    uint8_t port = (uint8_t)mp_obj_get_int(args[1]);
    tulip_midi_out_port(port, (uint8_t *)bi.buf, (uint32_t)bi.len);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_out_obj, 1, 2, c_amy_midi_out);

/* c_amy.midi_hook() — (re)take amy's external MIDI hook and report the
 * ring state. Exposed because the hook is a single slot that anything in
 * amy may claim: this is how a host takes it back without a reboot. */
static mp_obj_t c_amy_midi_hook(void)
{
    midi_q_install();
    return midi_q_debug();
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_hook_obj, c_amy_midi_hook);

static mp_obj_t c_amy_midi_debug(void) { return midi_q_debug(); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_debug_obj, c_amy_midi_debug);
/* the last note-on's arrival, stamped in midi_q.h: (count, us, note, chan) */
static mp_obj_t c_amy_midi_noteon(void) { return midi_q_noteon(); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_noteon_obj, c_amy_midi_noteon);

static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_in_obj, 0, 1, midi_q_py_in);

/* CV lives on the shell's I2C chips (always there on the shell, probed
 * on AMY_PROTO). THREE states wear one message otherwise, and they want
 * completely different fixes: "AMY never started, so nothing was ever
 * probed" is upstream of CV entirely, and each chip can be missing on
 * its own. The first version said `GP8413 absent` for all of them, which
 * is what sent a bench session looking at CV wires. */
static void require_cv(bool have, uint8_t addr)
{
    if (have)
        return;
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("AMY is not started, so CV was never "
                                   "probed - call c_amy.start() first"));
    /* the address is the whole content of the message, so build it */
    mp_raise_msg_varg(&mp_type_RuntimeError,
                      MP_ERROR_TEXT("nothing answered at 0x%02x on the shell "
                                    "i2c bus - c_amy.i2c_scan() to see what "
                                    "did"), addr);
}

/* Which CV chips answered at start, as (out, in). The C side prints this
 * in its `amy: running` line — but a C printf does NOT reach the serial
 * console in tulip mode, and the glass only carries Python's own "AMY
 * running", which says nothing about CV. So until this existed there was
 * no way to READ the flags cv_out and cv_in raise on, from anywhere. */
/* c_amy.cv_stats() -> dict: the CV traffic since the last call, as
 * rates. scan_hz is how often BOTH channels of CV in were read, gap_max_us
 * the longest wait between two scans (the cadence's jitter under load),
 * bus_pct the share of wall time the ADC held the shell I2C bus;
 * dac_hz, dac_pct and dac_max_us the same for the GP8413 writes on the
 * DAC task, dac_posted what the render hook and cv_out() handed it and
 * dac_skipped the samples a newer one overtook before it was written. */
static mp_obj_t c_amy_cv_stats(void)
{
    int64_t now = esp_timer_get_time();
    float dt = cv_stat_t0 ? (float)(now - cv_stat_t0) : 0.0f;
    uint32_t scans = cv_scans, fail = cv_scan_fail, bus = cv_bus_us, gap = cv_scan_gap_max;
    uint32_t txns = cv_txns;
    uint32_t dw = cv_dac_writes, dus = cv_dac_us, dmax = cv_dac_max_us;
    uint32_t dp = cv_dac_posted, ds = cv_dac_skipped;
    uint32_t qf = cvq_fired, qd = cvq_dropped, kk = cv_kicks;
    cv_scans = 0; cv_scan_fail = 0; cv_bus_us = 0; cv_scan_gap_max = 0; cv_txns = 0;
    cv_dac_writes = 0; cv_dac_us = 0; cv_dac_max_us = 0;
    cv_dac_posted = 0; cv_dac_skipped = 0;
    cvq_fired = 0; cvq_dropped = 0; cv_kicks = 0;
    cv_stat_t0 = now;
    float sec = dt / 1e6f;
    mp_obj_t d = mp_obj_new_dict(0);
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_scans), mp_obj_new_int_from_uint(scans));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_scan_hz), mp_obj_new_float(sec > 0 ? scans / sec : 0.0f));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_scan_fail), mp_obj_new_int_from_uint(fail));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_gap_max_us), mp_obj_new_int_from_uint(gap));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_bus_us), mp_obj_new_int_from_uint(bus));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_txns), mp_obj_new_int_from_uint(txns));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_bus_pct), mp_obj_new_float(dt > 0 ? 100.0f * bus / dt : 0.0f));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_writes), mp_obj_new_int_from_uint(dw));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_hz), mp_obj_new_float(sec > 0 ? dw / sec : 0.0f));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_pct), mp_obj_new_float(dt > 0 ? 100.0f * dus / dt : 0.0f));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_max_us), mp_obj_new_int_from_uint(dmax));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_posted), mp_obj_new_int_from_uint(dp));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_dac_skipped), mp_obj_new_int_from_uint(ds));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_booked_fired), mp_obj_new_int_from_uint(qf));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_booked_dropped), mp_obj_new_int_from_uint(qd));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_kicks), mp_obj_new_int_from_uint(kk));
    mp_obj_dict_store(d, MP_OBJ_NEW_QSTR(MP_QSTR_seconds), mp_obj_new_float(sec));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_cv_stats_obj, c_amy_cv_stats);

static mp_obj_t c_amy_cv_present(void)
{
    mp_obj_t t[2] = {mp_obj_new_bool(cv_dac), mp_obj_new_bool(cv_adc)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_cv_present_obj, c_amy_cv_present);

/* Scan the shell i2c bus: a list of the addresses that answered.
 *
 * On the HARDWARE controller, deliberately — machine.SoftI2C on 32/33
 * works, but it re-muxes those pins away from the controller and AMY
 * then needs a reboot before it will start again. This one costs
 * nothing and brings the bus up itself, so it answers whether or not
 * AMY started.
 *
 * READ IT WITH SUSPICION: a floating SDA reads back its own last driven
 * level and fake-ACKs EVERY address, so a scan that returns most of the
 * range means an unwired or unpowered bus, not a full one. A short,
 * specific list is the healthy answer — the shell's own chips are 0x40
 * (PCM9211), 0x48 (ADS1015) and 0x58 (GP8413). */
static mp_obj_t c_amy_i2c_scan(void)
{
    if (shell_bus == NULL && shell_i2c_init() != ESP_OK)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("shell i2c bus unavailable"));
    mp_obj_t found = mp_obj_new_list(0, NULL);
    for (uint8_t a = 0x08; a <= 0x77; a++)
        if (shell_i2c_probe(a, 20) == ESP_OK)
            mp_obj_list_append(found, MP_OBJ_NEW_SMALL_INT(a));
    return found;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_i2c_scan_obj, c_amy_i2c_scan);

/* route osc -> CV channel (and silence it from the mix); channel -1
 * clears. Bound by the amy package at import, so it must not raise on
 * a CV-less bench — it just does nothing there. */
static mp_obj_t c_amy_set_cv_from_osc(mp_obj_t ch_in, mp_obj_t osc_in)
{
    mp_int_t ch = mp_obj_get_int(ch_in), osc = mp_obj_get_int(osc_in);
    if (cv_map == NULL)
        return mp_const_none;
    if (osc < 0 || osc >= amy_global.config.max_oscs)
        mp_raise_ValueError(MP_ERROR_TEXT("osc out of range"));
    cv_map[osc] = (ch >= 0 && ch <= 1) ? (uint8_t)(ch + 1) : 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_set_cv_from_osc_obj, c_amy_set_cv_from_osc);

/* direct CV DAC write, for bench-testing the analog path from the REPL */
static mp_obj_t c_amy_cv_out(mp_obj_t ch_in, mp_obj_t volts_in)
{
    require_cv(cv_dac, GP8413_ADDR);
    cv_post((uint8_t)mp_obj_get_int(ch_in),
            (float)mp_obj_get_float(volts_in) / 10.0f);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_cv_out_obj, c_amy_cv_out);

/* read the cached CV input, volts */
static mp_obj_t c_amy_cv_in(mp_obj_t ch_in)
{
    mp_int_t ch = mp_obj_get_int(ch_in);
    if (ch == 2)                       /* gate in, as amy's cv_trigger sees it */
        return mp_obj_new_float(gate_in_volts());
    require_cv(cv_adc, ADS1015_ADDR);
    return mp_obj_new_float(ch >= 0 && ch < 2 ? cv_cached[ch] : 0.0f);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_cv_in_obj, c_amy_cv_in);

/* ---- the jacks on a schedule; the table and why are up at cvq_book -- */

/* Tell C where a gate channel lives. python/gate.py owns the pin --
 * it configures it lazily and low, which is what makes gate out idle
 * low from power-on -- and calls this with the number and the polarity
 * it has already decided, so neither is written down twice. */
static mp_obj_t c_amy_gate_pin(size_t n, const mp_obj_t *a)
{
    mp_int_t ch = mp_obj_get_int(a[0]), pin = mp_obj_get_int(a[1]);
    if (ch < 0 || ch >= GATE_CH)
        mp_raise_ValueError(MP_ERROR_TEXT("gate channel out of range"));
    gate_inv[ch] = (n > 2) && mp_obj_is_true(a[2]);
    gate_gpio[ch] = (int8_t)pin;       /* last: the channel is described before it is live */
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_gate_pin_obj, 2, 3, c_amy_gate_pin);

/* Tell C where GATE IN lives and arm the edge ISR on it. gate.py has
 * already made the pin an input; this takes the number and the
 * polarity it decided, exactly as gate_pin() does for the output. */
static mp_obj_t c_amy_gate_in_pin(size_t n, const mp_obj_t *a)
{
    mp_int_t pin = mp_obj_get_int(a[0]);
    bool inv = (n > 1) && mp_obj_is_true(a[1]);
    if (pin < 0 || pin >= GPIO_NUM_MAX)
        mp_raise_ValueError(MP_ERROR_TEXT("gate in: bad pin"));
    if (gate_in_gpio == pin) {
        gate_in_inv = inv;
        return mp_const_none;
    }
    if (gate_in_gpio >= 0)
        gpio_isr_handler_remove((gpio_num_t)gate_in_gpio);
    /* MicroPython's machine_pins_init() has normally installed the
     * service already; INVALID_STATE is that, and is fine */
    esp_err_t err = gpio_install_isr_service(0);
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("gate in: gpio isr service unavailable"));
    gate_in_inv = inv;
    gate_in_gpio = (int8_t)pin;        /* before the ISR can fire, since it reads both */
    gate_in_level = gate_in_read();
    gpio_set_intr_type((gpio_num_t)pin, GPIO_INTR_ANYEDGE);
    if (gpio_isr_handler_add((gpio_num_t)pin, gate_in_isr, NULL) != ESP_OK) {
        gate_in_gpio = -1;
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("gate in: could not add isr handler"));
    }
    gpio_intr_enable((gpio_num_t)pin);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_gate_in_pin_obj, 1, 2, c_amy_gate_in_pin);

/* (level, edges, rises, last_edge_us, last_rise_us) -- what gate in
 * did, stamped from the ISR in esp_timer microseconds, the clock the
 * other stamps share. Zeros until gate_in_pin() has been called. */
static mp_obj_t c_amy_gate_in_state(void)
{
    mp_obj_t t[5] = {mp_obj_new_bool(gate_in_gpio >= 0 ? gate_in_read() : false),
                     mp_obj_new_int_from_uint(gate_in_edges),
                     mp_obj_new_int_from_uint(gate_in_rises),
                     mp_obj_new_int_from_ll(gate_in_edge_us),
                     mp_obj_new_int_from_ll(gate_in_rise_us)};
    return mp_obj_new_tuple(5, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_gate_in_state_obj, c_amy_gate_in_state);

static mp_obj_t c_amy_gate_in_reset(void)
{
    gate_in_edges = 0; gate_in_rises = 0;
    gate_in_edge_us = 0; gate_in_rise_us = 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_gate_in_reset_obj, c_amy_gate_in_reset);

/* (count, last_us, volts, pitch_age_us) for a control output: the
 * moment amy last applied a note there (a gate channel counts rises, a
 * CV channel every write), the voltage it sent, and how old CV in 0's
 * sample was at that moment. See cv_output_hook. */
static mp_obj_t c_amy_note_out_state(mp_obj_t ch_in)
{
    mp_int_t ch = mp_obj_get_int(ch_in);
    if (ch < 0 || ch >= NOTE_OUT_CH)
        mp_raise_ValueError(MP_ERROR_TEXT("control output out of range"));
    mp_obj_t t[4] = {mp_obj_new_int_from_uint(noteout_n[ch]),
                     mp_obj_new_int_from_ll(noteout_us[ch]),
                     mp_obj_new_float(noteout_volts[ch]),
                     mp_obj_new_int_from_ll(noteout_age_us[ch])};
    return mp_obj_new_tuple(4, t);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_note_out_state_obj, c_amy_note_out_state);

static mp_obj_t c_amy_note_out_reset(void)
{
    for (int i = 0; i < NOTE_OUT_CH; i++) {
        noteout_n[i] = 0; noteout_us[i] = 0; noteout_volts[i] = 0.0f;
        noteout_age_us[i] = 0;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_note_out_reset_obj, c_amy_note_out_reset);

/* Set a gate NOW, from whatever task is asking. For the cases with no
 * moment to name -- a level held by hand, and the drop an app owes on
 * its way off screen, which must not depend on amy still rendering. */
static mp_obj_t c_amy_gate_now(mp_obj_t ch_in, mp_obj_t on_in)
{
    gate_write((uint8_t)mp_obj_get_int(ch_in), mp_obj_is_true(on_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_gate_now_obj, c_amy_gate_now);

/* Book a gate edge for an amy millisecond; False if the table is full. */
static mp_obj_t c_amy_gate_at(mp_obj_t ch_in, mp_obj_t when_in, mp_obj_t on_in)
{
    return mp_obj_new_bool(cvq_book(CVQ_GATE, (uint8_t)mp_obj_get_int(ch_in),
                                    (uint32_t)mp_obj_get_int(when_in),
                                    mp_obj_is_true(on_in) ? 1.0f : 0.0f));
}
static MP_DEFINE_CONST_FUN_OBJ_3(c_amy_gate_at_obj, c_amy_gate_at);

/* ...and a CV level, in volts, against the same clock. */
static mp_obj_t c_amy_cv_at(mp_obj_t ch_in, mp_obj_t when_in, mp_obj_t volts_in)
{
    require_cv(cv_dac, GP8413_ADDR);
    return mp_obj_new_bool(cvq_book(CVQ_CV, (uint8_t)mp_obj_get_int(ch_in),
                                    (uint32_t)mp_obj_get_int(when_in),
                                    (float)mp_obj_get_float(volts_in) / 10.0f));
}
static MP_DEFINE_CONST_FUN_OBJ_3(c_amy_cv_at_obj, c_amy_cv_at);

/* (level, rises, first_ms, last_ms, per_min, per_max) -- what the JACK
 * did, in amy milliseconds. The mean period is (last - first) /
 * (rises - 1) and is the caller's to compute, because a float is the
 * only honest shape for it and C has no business rounding it. */
static mp_obj_t c_amy_gate_state(mp_obj_t ch_in)
{
    mp_int_t ch = mp_obj_get_int(ch_in);
    if (ch < 0 || ch >= GATE_CH)
        mp_raise_ValueError(MP_ERROR_TEXT("gate channel out of range"));
    mp_obj_t t[6] = {mp_obj_new_bool(gate_level[ch]),
                     mp_obj_new_int_from_uint(gate_rises[ch]),
                     mp_obj_new_int_from_uint(gate_first[ch]),
                     mp_obj_new_int_from_uint(gate_last[ch]),
                     mp_obj_new_int_from_uint(gate_per_min[ch]),
                     mp_obj_new_int_from_uint(gate_per_max[ch])};
    return mp_obj_new_tuple(6, t);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_gate_state_obj, c_amy_gate_state);

/* Forget what a gate measured. Nothing about the pin changes. */
static mp_obj_t c_amy_gate_reset(mp_obj_t ch_in)
{
    mp_int_t ch = mp_obj_get_int(ch_in);
    if (ch < 0 || ch >= GATE_CH)
        mp_raise_ValueError(MP_ERROR_TEXT("gate channel out of range"));
    gate_rises[ch] = 0; gate_edges[ch] = 0;
    gate_first[ch] = 0; gate_last[ch] = 0;
    gate_per_min[ch] = 0; gate_per_max[ch] = 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_gate_reset_obj, c_amy_gate_reset);

/* Drop every booking, on both jacks. What the jacks are showing NOW
 * stays there: this cancels the future and does not answer for the
 * present, which is the caller's to set. */
static mp_obj_t c_amy_cv_gate_clear(void)
{
    for (int i = 0; i < CVQ_SLOTS; i++)
        cvq[i].kind = CVQ_FREE;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_cv_gate_clear_obj, c_amy_cv_gate_clear);

/* ---- the same jacks for an exclusive app (exec_jacks.h) -------------
 * Called from the program's own task while the MicroPython task waits on
 * it, so there is still one booker at a time. */
int tulip_jacks_have(void)
{
    return (cv_dac ? TULIP_HAS_CV_OUT : 0) | (cv_adc ? TULIP_HAS_CV_IN : 0)
           | TULIP_HAS_GATE;
}
void tulip_cv_now(int ch, float volts) { cv_post((uint8_t)ch, volts / 10.0f); }
int tulip_cv_gate_book(int is_gate, int ch, uint32_t when, float v)
{
    return cvq_book(is_gate ? CVQ_GATE : CVQ_CV, (uint8_t)ch, when,
                    is_gate ? v : v / 10.0f);
}
float tulip_cv_read(int ch) { return cv_cached[ch & 1]; }
void tulip_gate_now(int on) { gate_write(0, on != 0); }
int tulip_gate_ready(int input)
{
    return input ? gate_in_gpio >= 0 : gate_gpio[0] >= 0;
}
void tulip_gate_read(int *on, uint32_t *rises, uint32_t *rise_us, uint32_t *edge_us)
{
    *on = gate_in_read();
    *rises = gate_in_rises;
    *rise_us = (uint32_t)gate_in_rise_us;
    *edge_us = (uint32_t)gate_in_edge_us;
}
void tulip_cv_gate_stop(void)
{
    for (int i = 0; i < CVQ_SLOTS; i++)
        cvq[i].kind = CVQ_FREE;
    gate_write(0, false);
}

static mp_obj_t c_amy_ticks_ms(void)
{
    return mp_obj_new_int_from_uint(amy_sysclock());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_ticks_ms_obj, c_amy_ticks_ms);

/* current sequencer tick (48 PPQ) — UIs derive their playhead from it */
static mp_obj_t c_amy_seq_tick(void)
{
    return mp_obj_new_int_from_uint(amy_global.sequencer_tick_count);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_seq_tick_obj, c_amy_seq_tick);

static mp_obj_t c_amy_render_load(void)
{
    return mp_obj_new_float(amy_get_render_load());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_render_load_obj, c_amy_render_load);

static mp_obj_t c_amy_set_render_load_threshold(mp_obj_t t_in)
{
    amy_set_render_load_threshold((float)mp_obj_get_float(t_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_set_render_load_threshold_obj,
                                 c_amy_set_render_load_threshold);

static mp_obj_t c_amy_dump_state(void)
{
    show_debug(1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_dump_state_obj, c_amy_dump_state);

/* bound by amy/__init__.py but only meaningful on desktop builds */
static mp_obj_t c_amy_live(void)
{
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_live_obj, c_amy_live);

/* Pool sizes, for python/synth.py to allocate against. They are NOT the
 * same on every build — we ask for 1024 oscs below where the desktop
 * takes amy's default 250 — so an app that hardcodes an osc number is
 * portable only by luck. */
/* c_amy.pcm_len(preset) — how many frames amy would actually play for a
 * PCM preset, or 0 if it has nothing for it.
 *
 * This is the only way to ask whether the drum BANKS are really there.
 * A missing blob does not make preset 256 silent: pcm.c clamps any
 * preset past the ROM bank to sample 0, so a bank pad plays a TR-808
 * bass drum instead — right length, wrong drum, no error. Comparing
 * lengths is what separates "loaded" from "fell through", and it is
 * what `make test-web` asserts. */
static mp_obj_t c_amy_pcm_len(mp_obj_t preset_in)
{
    uint32_t len = 0;
    pcm_get_sample_ram_for_preset((uint16_t)mp_obj_get_int(preset_in), &len);
    return mp_obj_new_int_from_uint(len);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_pcm_len_obj, c_amy_pcm_len);

static mp_obj_t c_amy_limits(void)
{
    mp_obj_t d = mp_obj_new_dict(6);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_oscs),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_oscs));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_buses),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_buses));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_voices),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_voices));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_synths),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_synths));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_slots),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_sequencer_tags));
    /* How many samples are in the ROM bank amy was BAKED with, which is
     * a build-time choice (-DGAMMA9001 picks the TR-808 set over amy's
     * tiny one) and not a config field. It is here because it is the
     * only way to ask, and a build that picked the wrong one plays
     * gamma9001's kit as raw wavetable data -- audible, and invisible to
     * every other check. */
    /* whether the build has an audio INPUT at all (the ADC on the shell
     * or the PCM1808 rig; the desktop's is the microphone, opened on
     * demand) -- so an app that listens can say "no signal" up front */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_audio_in),
                      mp_obj_new_bool(amy_global.config.features.audio_in));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_pcm),
                      MP_OBJ_NEW_SMALL_INT(pcm_samples));
    /* the compiled block, in samples: a build flag (BLOCK_SIZE_BITS), so
     * the one place Python can ASK rather than assume -- amy's own frozen
     * constants.py says 256 whatever the build was given */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_block),
                      MP_OBJ_NEW_SMALL_INT(AMY_BLOCK_SIZE));
    /* ...and the sample rate, for the same reason */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_rate),
                      MP_OBJ_NEW_SMALL_INT(AMY_SAMPLE_RATE));
    /* times the codec lost its registers and was given them back. Not
     * behind TULIP_AMY_HW_SHELL: the QSTR scan does not see the board. */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_codec_resets),
                      MP_OBJ_NEW_SMALL_INT(codec_resets));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_limits_obj, c_amy_limits);

/* Which board, and the pins Python owns. gate.py configures the gate
 * pins itself (it has to: an unconfigured output is a silent no-op) and
 * used to carry the EV board's 2/3 as constants -- two places holding
 * one fact, and on the Elecrow the wrong one. board.h is the one. */
static mp_obj_t c_amy_pins(void)
{
    mp_obj_t d = mp_obj_new_dict(4);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_board),
                      mp_obj_new_str(TULIP_BOARD_NAME, strlen(TULIP_BOARD_NAME)));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_gate_out),
                      MP_OBJ_NEW_SMALL_INT(BOARD_GATE_OUT));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_gate_in),
                      MP_OBJ_NEW_SMALL_INT(BOARD_GATE_IN));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_sd_width),
                      MP_OBJ_NEW_SMALL_INT(BOARD_SD_WIDTH));
    /* the volts CV in can tell apart; outside it, it reads the end */
    mp_obj_t cv[2] = {
        mp_obj_new_float((float)(0 - BOARD_CV_IN_ZERO) / BOARD_CV_IN_PER_VOLT),
        mp_obj_new_float((float)(32752 - BOARD_CV_IN_ZERO) / BOARD_CV_IN_PER_VOLT)};
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_cv_in), mp_obj_new_tuple(2, cv));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_pins_obj, c_amy_pins);

static mp_obj_t c_amy_get_synth_commands(size_t n_args, const mp_obj_t *args)
{
    /* WHAT AMY ACTUALLY HOLDS for a synth, including its BUS's effects --
     * the only way to answer "is anything adding chorus?" on the machine
     * rather than by reading our own record of what we sent. It was a stub
     * returning [] ("not wired yet"), so `amy.get_synth_commands()` worked
     * under CPython amy and answered '' on every Tulip.
     *
     * yield_synth_commands is an ITERATOR: it fills the buffer with one
     * command and hands back a state to pass in next time, NULL at the end
     * (amy-example.c's own loop). The last line is the bus: `y<bus>` then
     * its rack, with `k<level>` the chorus. */
    uint8_t synth = (uint8_t)mp_obj_get_int(args[0]);
    bool fx = (n_args > 1) ? mp_obj_is_true(args[1]) : true;
    mp_obj_t list = mp_obj_new_list(0, NULL);
    char s[MAX_MESSAGE_LEN];
    void *state = NULL;
    do {
        s[0] = 0;
        state = yield_synth_commands(synth, s, MAX_MESSAGE_LEN, fx, state);
        if (s[0])
            mp_obj_list_append(list, mp_obj_new_str(s, strlen(s)));
    } while (state != NULL);
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_get_synth_commands_obj, 1, 2,
                                           c_amy_get_synth_commands);

#ifdef AMY_SEQPROF
/* TEMPORARY (tulip2): read the message-path instrumentation in amy.
 * Returns ((name, calls, cycles), ...) plus the CPU MHz so Python can
 * turn cycles into microseconds, and the unit so a desktop build's
 * microsecond counters are never read as cycles. Not for merge. */
static const char *const sp_names[SP_N] = {
    "add_message", "clear_event", "parse", "add_event",
    "seq_add", "delta_release", "to_deltas", "ensure_osc",
    "has_voices", "grab_tier", "voices_for",
    "scan", "strip", "play_fire",
};

static mp_obj_t c_amy_seqprof(void)
{
    mp_obj_t rows[SP_N];
    for (int i = 0; i < SP_N; i++) {
        mp_obj_t t[3] = {
            mp_obj_new_str(sp_names[i], strlen(sp_names[i])),
            mp_obj_new_int_from_uint(amy_sp_calls[i]),
            mp_obj_new_int_from_ull(amy_sp_cycles[i]),
        };
        rows[i] = mp_obj_new_tuple(3, t);
    }
    mp_obj_t hdr[3] = {
        mp_obj_new_tuple(SP_N, rows),
#ifdef CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ
        MP_OBJ_NEW_SMALL_INT(CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ),
        mp_obj_new_str("cycles", 6),
#else
        MP_OBJ_NEW_SMALL_INT(1),
        mp_obj_new_str("us", 2),
#endif
    };
    return mp_obj_new_tuple(3, hdr);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_seqprof_obj, c_amy_seqprof);

static mp_obj_t c_amy_seqprof_reset(void)
{
    for (int i = 0; i < SP_N; i++) {
        amy_sp_calls[i] = 0;
        amy_sp_cycles[i] = 0;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_seqprof_reset_obj, c_amy_seqprof_reset);
#endif

/* ---------------------------------------------------------------- message
 * c_amy.message(**kwargs) -> the wire string, or None.
 *
 * amy.message() in Python costs ~550 us on this board for a 4-argument
 * message. Almost none of that is the work: it slices the keyword map
 * twice per argument (`map_code[:-1]` / `[-1]`), calls a handler per
 * argument, and accumulates with `+=` — every one of those allocates,
 * and allocation on a PSRAM heap is the expensive thing here. In C the
 * same message is a table walk into a stack buffer.
 *
 * It returns None rather than raising whenever it meets ANYTHING it does
 * not reproduce exactly — an unknown keyword, a float inside a list, a
 * ctrl-coef spec, a bool, an overlong result. The caller falls back to
 * amy.message(), which is the reference implementation and stays the one
 * that defines the format. That is the whole safety argument: this is an
 * accelerator for the shapes it is sure about, never a second definition
 * of the wire protocol. Bailing is always correct; being wrong is not.
 *
 * The keyword table is GENERATED from amy's own _KW_MAP_LIST (see
 * tools/gen_amy_kwmap.py) so it cannot drift from the Python, the JS and
 * the GDScript maps that are generated from the same list.
 */
#include "../build/gen/amy_kwmap.h"

#define AMY_MSG_CAP 512
#define AMY_MSG_MAX_KW 16

/* The table's keywords as qstrs, interned once on first use.
 * qstr_find_strn() FINDS without creating: a keyword that no frozen
 * module or caller ever mentioned has no qstr, stays QSTR_NULL, and so
 * never matches an incoming kwarg -- which routes that message to
 * Python, exactly as an unknown keyword should be. */
static qstr amy_kw_q[AMY_KW_N];
static bool amy_kw_q_ready = false;

static qstr amy_kw_qstr(int k)
{
    if (!amy_kw_q_ready) {
        for (int i = 0; i < AMY_KW_N; i++)
            amy_kw_q[i] = qstr_find_strn(AMY_KW[i].name, strlen(AMY_KW[i].name));
        amy_kw_q_ready = true;
    }
    return amy_kw_q[k];
}

/* Every formatter below calls MICROPYTHON'S OWN, not the C library's.
 * That is the whole correctness argument. An earlier version used
 * snprintf("%.6f") and disagreed with Python as soon as a value needed
 * more significant digits than a 24-bit mantissa carries:
 *
 *     999.999      snprintf 999.999023   MicroPython 999.999
 *     123.456789   snprintf 123.456795   MicroPython 123.456792
 *
 * mp_format_float() is literally what `'%.6f' % x` runs (mpprint.c), and
 * mp_obj_print_helper(PRINT_STR) is literally what `str(x)` runs, so
 * matching is structural rather than a thing to be sampled for. */
#include "py/formatfloat.h"

/* append, refusing to overflow */
static bool amy_put(char *buf, size_t *len, const char *s, size_t n)
{
    if (*len + n >= AMY_MSG_CAP)
        return false;
    memcpy(buf + *len, s, n);
    *len += n;
    buf[*len] = 0;
    return true;
}

/* str(o), MicroPython's own, appended. Used where amy's handlers call
 * str() rather than trunc() -- list elements and coef elements, whose
 * floats take the repr path and NOT %.6f. */
static bool amy_put_pystr(char *buf, size_t *len, mp_obj_t o)
{
    vstr_t vs;
    vstr_init(&vs, 24);
    mp_print_t pr = {.data = &vs, .print_strn = (mp_print_strn_t)vstr_add_strn};
    mp_obj_print_helper(&pr, o, PRINT_STR);
    bool ok = amy_put(buf, len, vs.buf, vs.len);
    vstr_clear(&vs);
    return ok;
}

/* A plain decimal, for the int fast path. str(int) IS this, so it is an
 * exact shortcut around the vstr above rather than a second opinion. */
static bool amy_put_int(char *buf, size_t *len, mp_int_t i)
{
    char tmp[24];
    int n = snprintf(tmp, sizeof tmp, "%d", (int)i);
    return n > 0 && amy_put(buf, len, tmp, (size_t)n);
}

/* amy's trunc():
 *     str -> '%'-token passthrough, blank -> '', else float(it)
 *     float -> ('%.6f' % x).rstrip('0').rstrip('.')
 *     anything else -> str(x)   (so a bool really does come out "True")
 * The '.' that %.6f always emits is what makes the rstrip safe: it stops
 * the zero-strip before it can eat an integer part like 100.0 -> "1". */
static bool amy_put_trunc(char *buf, size_t *len, mp_obj_t v)
{
    if (mp_obj_is_str(v)) {
        size_t sl;
        const char *sp = mp_obj_str_get_data(v, &sl);
        if (sl && sp[0] == '%')
            return amy_put(buf, len, sp, sl);
        size_t a = 0, b = sl;
        while (a < b && (sp[a] == ' ' || sp[a] == '\t')) a++;
        while (b > a && (sp[b-1] == ' ' || sp[b-1] == '\t')) b--;
        if (a == b)
            return true;                       /* blank -> '' */
        return false;                          /* float(str): let Python */
    }
    if (mp_obj_is_float(v)) {
        char tmp[48];
        int n = mp_format_float((mp_float_t)mp_obj_get_float(v), tmp,
                                sizeof tmp, 'f', 6, '\0');
        if (n < 0 || (size_t)n >= sizeof tmp)
            return false;
        if (strchr(tmp, '.') != NULL) {        /* inf/nan have none */
            while (n > 0 && tmp[n-1] == '0') n--;
            while (n > 0 && tmp[n-1] == '.') n--;
            tmp[n] = 0;
        }
        return amy_put(buf, len, tmp, (size_t)n);
    }
    return amy_put_pystr(buf, len, v);         /* ints, bools, everything */
}

/* amy's str_of_int(): a '%'-token passes through, else str(int(arg)). */
static bool amy_put_int_of(char *buf, size_t *len, mp_obj_t v)
{
    if (mp_obj_is_str(v)) {
        size_t sl;
        const char *sp = mp_obj_str_get_data(v, &sl);
        if (sl && sp[0] == '%')
            return amy_put(buf, len, sp, sl);
        return false;                          /* int("12"): let Python */
    }
    if (mp_obj_is_float(v))
        return amy_put_int(buf, len, (mp_int_t)mp_obj_get_float(v));
    if (mp_obj_is_int(v) || v == mp_const_true || v == mp_const_false)
        return amy_put_int(buf, len, mp_obj_get_int(v));   /* int(bool) */
    return false;
}

static bool amy_seq_items(mp_obj_t v, size_t *n, mp_obj_t **items)
{
    if (mp_obj_is_type(v, &mp_type_list)) { mp_obj_list_get(v, n, items); return true; }
    if (mp_obj_is_type(v, &mp_type_tuple)) { mp_obj_tuple_get(v, n, items); return true; }
    return false;
}

/* amy's parse_list_or_comma_string(): ','.join with None as ''. */
static bool amy_put_list(char *buf, size_t *len, mp_obj_t v)
{
    size_t n_items;
    mp_obj_t *items;
    if (!amy_seq_items(v, &n_items, &items))
        return amy_put_pystr(buf, len, v);
    for (size_t k = 0; k < n_items; k++) {
        if (k && !amy_put(buf, len, ",", 1))
            return false;
        mp_obj_t e = items[k];
        if (e == mp_const_none)
            continue;
        if (mp_obj_is_int(e) && e != mp_const_true && e != mp_const_false) {
            if (!amy_put_int(buf, len, mp_obj_get_int(e)))
                return false;
        } else if (!amy_put_pystr(buf, len, e)) {   /* floats: str(), not %.6f */
            return false;
        }
    }
    return true;
}

/* amy's parse_ctrl_coefs(). Four accepted shapes, and note that the
 * SCALAR one truncs while the list/dict ones str() -- that asymmetry is
 * amy's, reproduced rather than tidied. */
static const char *const AMY_COEF_FIELDS[] = {
    "const", "note", "vel", "eg0", "eg1", "mod", "bend", "ext0", "ext1",
};
#define AMY_COEF_N 9

static bool amy_put_coefs(char *buf, size_t *len, mp_obj_t v)
{
    if (mp_obj_is_str(v)) {
        /* ','.join(trunc(x) for x in s.split(',')) */
        size_t sl;
        const char *sp = mp_obj_str_get_data(v, &sl);
        size_t a = 0;
        bool first = true;
        while (a <= sl) {
            size_t b = a;
            while (b < sl && sp[b] != ',') b++;
            if (!first && !amy_put(buf, len, ",", 1))
                return false;
            first = false;
            mp_obj_t piece = mp_obj_new_str(sp + a, b - a);
            if (!amy_put_trunc(buf, len, piece))
                return false;
            if (b >= sl) break;
            a = b + 1;
        }
        return true;
    }
    if (mp_obj_is_int(v) || mp_obj_is_float(v))
        return amy_put_trunc(buf, len, v);

    mp_obj_t vals[AMY_COEF_N];
    size_t n_items = 0;
    mp_obj_t *items;
    if (mp_obj_is_type(v, &mp_type_dict)) {
        for (int i = 0; i < AMY_COEF_N; i++)
            vals[i] = mp_const_none;
        mp_map_t *m = mp_obj_dict_get_map(v);
        for (size_t i = 0; i < m->alloc; i++) {
            if (m->table[i].key == MP_OBJ_NULL)
                continue;
            if (!mp_obj_is_str(m->table[i].key))
                return false;
            size_t kl;
            const char *kp = mp_obj_str_get_data(m->table[i].key, &kl);
            int slot = -1;
            for (int f = 0; f < AMY_COEF_N; f++)
                if (strlen(AMY_COEF_FIELDS[f]) == kl &&
                    memcmp(AMY_COEF_FIELDS[f], kp, kl) == 0) { slot = f; break; }
            if (slot < 0)
                return false;              /* unrecognised: Python raises */
            vals[slot] = m->table[i].value;
        }
        items = vals;
        n_items = AMY_COEF_N;
    } else if (!amy_seq_items(v, &n_items, &items)) {
        return false;
    }
    /* trim_trailing(coefs, x is not None) */
    while (n_items > 0 && items[n_items - 1] == mp_const_none)
        n_items--;
    for (size_t k = 0; k < n_items; k++) {
        if (k && !amy_put(buf, len, ",", 1))
            return false;
        if (items[k] == mp_const_none)
            continue;                      /* to_str(None) -> '' */
        if (!amy_put_pystr(buf, len, items[k]))
            return false;
    }
    return true;
}

static bool amy_fmt_arg(char *buf, size_t *len, char type, mp_obj_t v)
{
    switch (type) {
    case 'I': return amy_put_int_of(buf, len, v);
    case 'F': return amy_put_trunc(buf, len, v);
    case 'L': return amy_put_list(buf, len, v);
    case 'S': return amy_put_pystr(buf, len, v);
    case 'C': return amy_put_coefs(buf, len, v);
    default:  return false;
    }
}

static mp_obj_t c_amy_message(size_t n_args, const mp_obj_t *pos,
                              mp_map_t *kwargs)
{
    (void)pos;
    if (n_args != 0 || kwargs == NULL)
        return mp_const_none;

    /* Collect (table index, value), which IS priority order: the
     * generated table is _KW_MAP_LIST's order and patch_string is last. */
    uint8_t idx[AMY_MSG_MAX_KW];
    mp_obj_t val[AMY_MSG_MAX_KW];
    int n = 0;
    for (size_t i = 0; i < kwargs->alloc; i++) {
        if (kwargs->table[i].key == MP_OBJ_NULL)
            continue;
        if (n >= AMY_MSG_MAX_KW)
            return mp_const_none;
        if (!mp_obj_is_qstr(kwargs->table[i].key))
            return mp_const_none;
        qstr q = MP_OBJ_QSTR_VALUE(kwargs->table[i].key);
        mp_obj_t v = kwargs->table[i].value;
        int found = -1;
        for (int k = 0; k < AMY_KW_N; k++)
            if (amy_kw_qstr(k) == q) { found = k; break; }
        if (found < 0)
            return mp_const_none;                /* unknown: let Python raise */
        if (v == mp_const_none) {
            /* ticks=None is ignored; any other None is an error, and
             * Python is where that error should come from. (This was
             * time= and sequence= before amy 1.2.111 folded both into
             * ticks=; amy.message() has the matching single case.) */
            if (q == amy_kw_qstr(found) &&
                strcmp(AMY_KW[found].name, "ticks") == 0)
                continue;
            return mp_const_none;
        }
        idx[n] = (uint8_t)found;
        val[n] = v;
        n++;
    }
    /* insertion sort by priority; n is tiny */
    for (int i = 1; i < n; i++) {
        uint8_t ki = idx[i];
        mp_obj_t vi = val[i];
        int j = i - 1;
        while (j >= 0 && idx[j] > ki) {
            idx[j + 1] = idx[j]; val[j + 1] = val[j]; j--;
        }
        idx[j + 1] = ki; val[j + 1] = vi;
    }

    char buf[AMY_MSG_CAP];
    size_t len = 0;
    buf[0] = 0;
    for (int i = 0; i < n; i++) {
        const amy_kw_t *e = &AMY_KW[idx[i]];
        if (!amy_put(buf, &len, e->wire, strlen(e->wire)))
            return mp_const_none;
        if (!amy_fmt_arg(buf, &len, e->type, val[i]))
            return mp_const_none;
    }
    if (!amy_put(buf, &len, "Z", 1))
        return mp_const_none;
    return mp_obj_new_str(buf, len);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(c_amy_message_obj, 0, c_amy_message);


static const mp_rom_map_elem_t c_amy_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_amy)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_amy_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire), MP_ROM_PTR(&c_amy_send_wire_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire_from_sysex),
     MP_ROM_PTR(&c_amy_send_wire_from_sysex_obj)},
    {MP_ROM_QSTR(MP_QSTR_message), MP_ROM_PTR(&c_amy_message_obj)},
#ifdef AMY_SEQPROF
    {MP_ROM_QSTR(MP_QSTR_seqprof), MP_ROM_PTR(&c_amy_seqprof_obj)},
    {MP_ROM_QSTR(MP_QSTR_seqprof_reset), MP_ROM_PTR(&c_amy_seqprof_reset_obj)},
#endif
    {MP_ROM_QSTR(MP_QSTR_midi_in), MP_ROM_PTR(&c_amy_midi_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_bytes), MP_ROM_PTR(&c_amy_midi_bytes_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_queue), MP_ROM_PTR(&c_amy_midi_queue_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_to_synth), MP_ROM_PTR(&c_amy_midi_to_synth_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_out), MP_ROM_PTR(&c_amy_midi_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_debug), MP_ROM_PTR(&c_amy_midi_debug_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_hook), MP_ROM_PTR(&c_amy_midi_hook_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_cv_from_osc), MP_ROM_PTR(&c_amy_set_cv_from_osc_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_pin), MP_ROM_PTR(&c_amy_gate_pin_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_now), MP_ROM_PTR(&c_amy_gate_now_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_at), MP_ROM_PTR(&c_amy_gate_at_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_state), MP_ROM_PTR(&c_amy_gate_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_reset), MP_ROM_PTR(&c_amy_gate_reset_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_in_pin), MP_ROM_PTR(&c_amy_gate_in_pin_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_in_state), MP_ROM_PTR(&c_amy_gate_in_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_gate_in_reset), MP_ROM_PTR(&c_amy_gate_in_reset_obj)},
    {MP_ROM_QSTR(MP_QSTR_note_out_state), MP_ROM_PTR(&c_amy_note_out_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_note_out_reset), MP_ROM_PTR(&c_amy_note_out_reset_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_noteon), MP_ROM_PTR(&c_amy_midi_noteon_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_at), MP_ROM_PTR(&c_amy_cv_at_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_gate_clear), MP_ROM_PTR(&c_amy_cv_gate_clear_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_out), MP_ROM_PTR(&c_amy_cv_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_present), MP_ROM_PTR(&c_amy_cv_present_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_stats), MP_ROM_PTR(&c_amy_cv_stats_obj)},
    {MP_ROM_QSTR(MP_QSTR_i2c_scan), MP_ROM_PTR(&c_amy_i2c_scan_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_in), MP_ROM_PTR(&c_amy_cv_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_ticks_ms), MP_ROM_PTR(&c_amy_ticks_ms_obj)},
    {MP_ROM_QSTR(MP_QSTR_seq_tick), MP_ROM_PTR(&c_amy_seq_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_render_load), MP_ROM_PTR(&c_amy_render_load_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_render_load_threshold),
     MP_ROM_PTR(&c_amy_set_render_load_threshold_obj)},
    {MP_ROM_QSTR(MP_QSTR_dump_state), MP_ROM_PTR(&c_amy_dump_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_live), MP_ROM_PTR(&c_amy_live_obj)},
    {MP_ROM_QSTR(MP_QSTR_limits), MP_ROM_PTR(&c_amy_limits_obj)},
    {MP_ROM_QSTR(MP_QSTR_pins), MP_ROM_PTR(&c_amy_pins_obj)},
    /* the output tap: scope / levels / spectrum / blocks */
    AUDIO_TAP_TABLE_ENTRIES
    PCM_MEM_TABLE_ENTRIES
    {MP_ROM_QSTR(MP_QSTR_pcm_len), MP_ROM_PTR(&c_amy_pcm_len_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_synth_commands),
     MP_ROM_PTR(&c_amy_get_synth_commands_obj)},
};
static MP_DEFINE_CONST_DICT(c_amy_module_globals, c_amy_globals_table);

const mp_obj_module_t c_amy_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_amy_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_amy, c_amy_module);
