/* AMY on Tulip 5. Two bench hardware setups, selected in amy_hw.h:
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
 * Either way this is the clean-room tulip5 replacement for tulipcc's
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
#include "esp_err.h"
#include "esp_partition.h"

#include "py/obj.h"
#include "py/runtime.h"

#include "amy_hw.h"
#include "amy.h"

/* ---- pins (P4X EV header J1); same numbers in both setups. On the
 * shell, MCLK is an INPUT (PCM9211's 512fs SCK); on AMY_PROTO it is an
 * OUTPUT (256fs SCKI feeding the PCM1808). ---- */
#define AMY_PIN_I2S_MCLK   20
#define AMY_PIN_I2S_BCLK   21
#define AMY_PIN_I2S_LRCLK  22
#define AMY_PIN_I2S_DOUT   23
#define AMY_PIN_I2S_DIN     6
#define AMY_PIN_MIDI_IN    46
#define AMY_PIN_MIDI_OUT   47
#define AMY_PIN_I2C_SDA    32
#define AMY_PIN_I2C_SCL    33

#define SHELL_I2C_PORT     I2C_NUM_0   /* the GT911 touch bus owns port 1
                                        * (port_p4.c) — a collision here
                                        * fails i2c_new_master_bus and,
                                        * before start() raised errors,
                                        * cost a silent bring-up failure */
#define SHELL_I2C_HZ       400000
#define PCM9211_ADDR       0x40
#define GP8413_ADDR        0x58
#define ADS1015_ADDR       0x48

static i2c_master_bus_handle_t shell_bus;
static i2c_master_dev_handle_t dev_pcm9211, dev_gp8413, dev_ads1015;

static bool amy_running = false;
static bool cv_present;            /* GP8413 answered during start */
static const char *start_fail;     /* set on hard failure; c_amy raises it */

/* ------------------------------------------------------------------ */
/* I2C bus + codec bring-up                                           */

static esp_err_t shell_i2c_init(void)
{
    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = SHELL_I2C_PORT,
        .sda_io_num = AMY_PIN_I2C_SDA,
        .scl_io_num = AMY_PIN_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        /* the shell has its own pullups on the chip bus, but the flying
         * leads are long — internal pullups in parallel only help */
        .flags.enable_internal_pullup = true,
    };
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &shell_bus);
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
        if (i2c_master_transmit_receive(dev_pcm9211, wr, 1, &rd, 1, 100) == ESP_OK
            && rd != wr[1])
            printf("amy: pcm9211 reg 0x%02x wrote 0x%02x read 0x%02x\n",
                   wr[0], wr[1], rd);
    }
    return true;
}
#endif /* TULIP_AMY_HW_SHELL */

/* ------------------------------------------------------------------ */
/* CV out: AMY render hook -> GP8413 DAC                              */

/* osc -> CV channel + 1; 0 = not routed. Sized by config.max_oscs. */
static uint8_t *cv_map;

static void gp8413_write(uint8_t channel, float sample_pm1)
{
    /* [-1, 1] -> nominal [-10 V, +10 V] -> [0x0000, 0x7FFF] */
    float volts = sample_pm1 * 10.0f;
    int32_t v = (int32_t)(((volts + 10.0f) / 20.0f) * 0x8000);
    if (v < 0) v = 0;
    if (v > 0x7FFF) v = 0x7FFF;
    uint8_t bytes[3] = {channel == 0 ? 0x02 : 0x04,
                        (uint8_t)(v & 0xFF), (uint8_t)(v >> 8)};
    i2c_master_transmit(dev_gp8413, bytes, 3, 10);
}

static uint8_t cv_render_hook(uint16_t osc, SAMPLE *buf, uint16_t len)
{
    (void)len;
    if (cv_map == NULL || cv_map[osc] == 0)
        return 0;                      /* not ours: mix to audio as usual */
    gp8413_write(cv_map[osc] - 1, S2F(buf[0]));
    return 1;                          /* consumed: keep it out of the mix */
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
    return i2c_master_transmit(dev_ads1015, wr, 3, 10);
}

static uint16_t ads1015_read(uint8_t reg)
{
    uint8_t rd[2] = {0, 0};
    i2c_master_transmit_receive(dev_ads1015, &reg, 1, rd, 2, 10);
    return ((uint16_t)rd[0] << 8) | rd[1];
}

static void cv_read_task(void *arg)
{
    (void)arg;
    /* raw counts at the shell's front-end divider; same calibration
     * constants the amyboard build ships */
    const int32_t min = 1058, max = 21312;
    /* one scan per AMY block so CV tracks the audio cadence */
    TickType_t period = (AMY_BLOCK_SIZE * configTICK_RATE_HZ
                         + AMY_SAMPLE_RATE / 2) / AMY_SAMPLE_RATE;
    if (period == 0) period = 1;
    TickType_t last = xTaskGetTickCount();
    for (;;) {
        for (uint8_t ch = 0; ch < 2; ch++) {
            ads1015_write(ADS1015_REG_CONFIG,
                          ADS1015_CFG_BASE | (ADS1015_MUX_SINGLE0 | (ch << 12)));
            /* wait out the ~0.3 ms conversion; bounded so a missing ADC
             * can't wedge the task */
            for (int i = 0; i < 20; i++) {
                if (ads1015_read(ADS1015_REG_CONFIG) & ADS1015_OS_READY)
                    break;
                vTaskDelay(pdMS_TO_TICKS(1));
            }
            int32_t raw = ads1015_read(ADS1015_REG_CONVERT);
            cv_cached[ch] = (((float)(raw - min)) / (float)(max - min)) * 10.0f
                            - 10.0f;
        }
        xTaskDelayUntil(&last, period);
    }
}

/* audio-thread side: cached value only, never I2C */
static float cv_coef_hook(uint16_t channel)
{
    return channel < 2 ? cv_cached[channel] : 0.0f;
}

/* ------------------------------------------------------------------ */
/* MIDI in: AMY hook -> ring queue -> c_amy.midi_in()                 */

#define MIDI_Q_DEPTH 32
#define MIDI_Q_MSG   8
static uint8_t midi_q[MIDI_Q_DEPTH][MIDI_Q_MSG];
static uint8_t midi_q_len[MIDI_Q_DEPTH];
static volatile int16_t midi_q_head, midi_q_tail;

static void midi_input_hook(uint8_t *bytes, uint16_t len, uint8_t is_sysex)
{
    if (is_sysex || len == 0)
        return;                       /* v1: channel messages only */
    if (len > MIDI_Q_MSG)
        len = MIDI_Q_MSG;
    memcpy(midi_q[midi_q_tail], bytes, len);
    midi_q_len[midi_q_tail] = (uint8_t)len;
    int16_t next = (int16_t)((midi_q_tail + 1) % MIDI_Q_DEPTH);
    midi_q_tail = next;
    if (next == midi_q_head)          /* full: drop oldest */
        midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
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
    if (i2c_master_probe(shell_bus, PCM9211_ADDR, 50) != ESP_OK) {
        printf("amy: no PCM9211 at 0x40 — AMYboard shell not connected\n");
        return false;
    }
    /* codec first: AMY's slave I2S needs the 512fs SCK running before
     * the channels are enabled */
    if (!pcm9211_init()) {
        start_fail = "pcm9211 register writes failed";
        return false;
    }
    cv_present = true;      /* the shell always carries the CV chips */
#else
    /* AMY_PROTO: audio needs no bus, but the AMYboard shell's I2C can
     * be jacked in for its CV DAC/ADC. Probe, never gate: a missing
     * shell just means no CV. */
    if (shell_bus == NULL && shell_i2c_init() != ESP_OK)
        printf("amy: shell i2c unavailable, CV disabled\n");
    else
        cv_present = i2c_master_probe(shell_bus, GP8413_ADDR, 50) == ESP_OK;
#endif

    amy_config_t c = amy_default_config();
    c.audio = AMY_AUDIO_IS_I2S;
    c.i2s_bclk = AMY_PIN_I2S_BCLK;
    c.i2s_lrc = AMY_PIN_I2S_LRCLK;
    c.i2s_dout = AMY_PIN_I2S_DOUT;
    /* Same fields both ways, opposite clock direction: on the shell,
     * MCLK is the PCM9211's 512fs SCK coming IN (amy's slave path); on
     * AMY_PROTO amy is master and EMITS 256fs on MCLK, which is exactly
     * the SCKI the PCM1808 ADC wants (its data comes back on DIN). */
    c.i2s_mclk = AMY_PIN_I2S_MCLK;
    c.i2s_din = AMY_PIN_I2S_DIN;
    c.features.audio_in = 1;

    c.midi = AMY_MIDI_IS_UART;
    c.midi_uart = 1;
    c.midi_in = AMY_PIN_MIDI_IN;
    c.midi_out = AMY_PIN_MIDI_OUT;

    /* synth 1 etc. ready at boot, and an audible bleep so wired audio
     * proves itself without anyone typing a thing */
    c.features.default_synths = 1;
    c.features.startup_bleep = 1;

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

    /* big structures to PSRAM (32 MB), block/fbl stay internal for the
     * render loop — the same split the S3 amyboard uses */
    c.ram_caps_events = MALLOC_CAP_SPIRAM;
    c.ram_caps_synth = MALLOC_CAP_SPIRAM;
    c.ram_caps_delay = MALLOC_CAP_SPIRAM;
    c.ram_caps_sample = MALLOC_CAP_SPIRAM;
    c.ram_caps_sysex = MALLOC_CAP_SPIRAM;

    c.amy_external_midi_input_hook = midi_input_hook;
    if (cv_present) {
        c.amy_external_render_hook = cv_render_hook;
        c.amy_external_coef_hook = cv_coef_hook;
    }

    amy_start(c);

    if (cv_present) {
        cv_map = malloc_caps(c.max_oscs, MALLOC_CAP_INTERNAL);
        if (cv_map)
            memset(cv_map, 0, c.max_oscs);
        xTaskCreatePinnedToCore(cv_read_task, "amy_cv", 4096, NULL,
                                tskIDLE_PRIORITY + 1, NULL, 0);
    }
#if TULIP_AMY_HW_SHELL
    printf("amy: running (shell: I2S slave on ext 512fs, MIDI uart1)\n");
#else
    printf("amy: running (AMY_PROTO: I2S master, MIDI uart1, cv %s)\n",
           cv_present ? "yes" : "no");
#endif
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
    if (!ok && start_fail != NULL)
        mp_raise_msg_varg(&mp_type_RuntimeError, MP_ERROR_TEXT("amy: %s"),
                          start_fail);
    return mp_obj_new_bool(ok);   /* False = no shell answered the probe */
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_start_obj, c_amy_start);

static mp_obj_t c_amy_send_wire(mp_obj_t msg_in)
{
    /* amy_add_message takes a mutable char*; MP strings are const, and
     * stored patches can run long — bounce through a static buffer */
    static char buf[4096];
    size_t len;
    const char *s = mp_obj_str_get_data(msg_in, &len);
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("amy not running (no AMYboard shell?)"));
    if (len >= sizeof buf)
        mp_raise_ValueError(MP_ERROR_TEXT("amy message too long"));
    memcpy(buf, s, len);
    buf[len] = 0;
    amy_add_message(buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_send_wire_obj, c_amy_send_wire);

static mp_obj_t c_amy_midi_in(void)
{
    if (midi_q_head == midi_q_tail)
        return mp_const_none;
    mp_obj_t o = mp_obj_new_bytes(midi_q[midi_q_head], midi_q_len[midi_q_head]);
    midi_q_head = (int16_t)((midi_q_head + 1) % MIDI_Q_DEPTH);
    return o;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_in_obj, c_amy_midi_in);

/* CV lives on the shell's I2C chips; cv_present says whether they
 * answered at start (always on the shell, probed on AMY_PROTO). */
static void require_cv(void)
{
    if (!cv_present)
        mp_raise_msg(&mp_type_RuntimeError,
                     MP_ERROR_TEXT("no CV hardware detected (GP8413 absent)"));
}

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
    require_cv();
    gp8413_write((uint8_t)mp_obj_get_int(ch_in),
                 (float)mp_obj_get_float(volts_in) / 10.0f);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_cv_out_obj, c_amy_cv_out);

/* read the cached CV input, volts */
static mp_obj_t c_amy_cv_in(mp_obj_t ch_in)
{
    require_cv();
    mp_int_t ch = mp_obj_get_int(ch_in);
    return mp_obj_new_float(ch >= 0 && ch < 2 ? cv_cached[ch] : 0.0f);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_cv_in_obj, c_amy_cv_in);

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
static mp_obj_t c_amy_limits(void)
{
    mp_obj_t d = mp_obj_new_dict(4);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_oscs),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_oscs));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_voices),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_voices));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_synths),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_synths));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_slots),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_sequencer_tags));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_limits_obj, c_amy_limits);

static mp_obj_t c_amy_get_synth_commands(size_t n_args, const mp_obj_t *args)
{
    (void)n_args; (void)args;
    return mp_obj_new_list(0, NULL);   /* patch capture: not wired yet */
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_get_synth_commands_obj, 1, 2,
                                           c_amy_get_synth_commands);

static const mp_rom_map_elem_t c_amy_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_amy)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_amy_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire), MP_ROM_PTR(&c_amy_send_wire_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_in), MP_ROM_PTR(&c_amy_midi_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_cv_from_osc), MP_ROM_PTR(&c_amy_set_cv_from_osc_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_out), MP_ROM_PTR(&c_amy_cv_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_in), MP_ROM_PTR(&c_amy_cv_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_ticks_ms), MP_ROM_PTR(&c_amy_ticks_ms_obj)},
    {MP_ROM_QSTR(MP_QSTR_seq_tick), MP_ROM_PTR(&c_amy_seq_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_render_load), MP_ROM_PTR(&c_amy_render_load_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_render_load_threshold),
     MP_ROM_PTR(&c_amy_set_render_load_threshold_obj)},
    {MP_ROM_QSTR(MP_QSTR_dump_state), MP_ROM_PTR(&c_amy_dump_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_live), MP_ROM_PTR(&c_amy_live_obj)},
    {MP_ROM_QSTR(MP_QSTR_limits), MP_ROM_PTR(&c_amy_limits_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_synth_commands),
     MP_ROM_PTR(&c_amy_get_synth_commands_obj)},
};
static MP_DEFINE_CONST_DICT(c_amy_module_globals, c_amy_globals_table);

const mp_obj_module_t c_amy_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_amy_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_amy, c_amy_module);
