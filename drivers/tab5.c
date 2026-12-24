/* M5Stack Tab5: the two IO expanders and the ES8388 codec.
 *
 * Core-IDF only, like the rest of drivers/: M5Stack's BSP would bring
 * esp_codec_dev, esp_io_expander, esp_lvgl_port and an I2C bus of its own
 * into a build that already owns its bus (i2c_shell.c), so the dozen
 * register writes it does are done here instead. The register values are
 * the BSP's and esp_codec_dev's (Apache-2.0), and M5Unified's for the
 * expander pins the BSP does not name; where this file differs from them
 * it says why.
 *
 * Everything runs on the shared bus (SDA 31 / SCL 32), and only ever
 * WRITES -- a read from a task off SHELL_I2C_CORE has to go through
 * shell_i2c_read, and nothing here needs to read. */
#include "tab5.h"
#include "board.h"

#if TULIP_BOARD_TAB5

#include <math.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_clock_output.h"

#include "i2c_shell.h"

#define TAG "tab5"

/* ---- PI4IOE5V6408 -----------------------------------------------------
 *
 * 0x43 (the BSP's "expander 0"):
 *   P1 SPK_EN   speaker amplifier         -> on
 *   P2 EXT5V_EN Port A / M5-Bus 5V        -> on
 *   P4 LCD_RST  panel reset, active low   -> pulsed by tab5_panel_reset
 *   P5 TP_RST   touch reset, active low   -> pulsed by tab5_panel_reset
 *   P6 CAM_EN   camera power              -> off until tab5_cam_power
 *   P0, P3      outputs, low (M5Unified's state)
 *   P7          input (headphone detect)
 *
 * 0x44 (the BSP's "expander 1"):
 *   P0 WLAN_PWR_EN  the C6's rail          -> on
 *   P3 USB5V_EN     USB-A VBUS             -> tab5_usb_vbus
 *   P4 PWROFF_PULSE                        -> LOW, ALWAYS: a pulse here
 *                                             switches the Tab5 off
 *   P5 nCHG_QC_EN   active low             -> low, as M5Unified leaves it
 *   P7 CHG_EN       the IP2326 charger     -> OFF at boot (TAB5_CHARGE_AT_BOOT);
 *                                             wifi.py turns it on, and pauses
 *                                             it while the radio is busy
 *   P1, P2, P6      inputs (P6 is CHG_STAT)
 *
 * No chip reset (register 0x01): the part keeps its outputs across a P4
 * reset, and resetting it would drop the C6's rail under a warm reboot.
 * Each register is written whole, OUTPUT LEVEL FIRST, so no pin is ever
 * an output at a level it was not given. */
#define EXP0_ADDR     0x43
#define EXP1_ADDR     0x44

#define PI4IO_DIR     0x03   /* 1 = output */
#define PI4IO_OUT     0x05
#define PI4IO_HIZ     0x07   /* 1 = high impedance; the reset value is 0xFF */
#define PI4IO_PULLEN  0x0B
#define PI4IO_PULLSEL 0x0D   /* 1 = pull-up */

#define E0_SPK   (1u << 1)
#define E0_EXT5V (1u << 2)
#define E0_LCD   (1u << 4)
#define E0_TP    (1u << 5)
#define E0_CAM   (1u << 6)
#define E1_WLAN  (1u << 0)
#define E1_USB   (1u << 3)
#define E1_CHG   (1u << 7)
/* THE CHARGER STARTS OFF. On a 500 mA USB port the charger and the C6
 * coming up do not fit together and the P4 browns out; python/wifi.py
 * pauses the charger while the radio is busy and is what turns it on.
 * A firmware that never runs wifi.start() leaves the battery uncharged,
 * which is the safe way round. */
#ifndef TAB5_CHARGE_AT_BOOT
#define TAB5_CHARGE_AT_BOOT 0
#endif

static i2c_master_dev_handle_t exp0, exp1, codec;
static uint8_t out0, out1;     /* what each OUT register holds */
static bool io_ready;

static esp_err_t wr(i2c_master_dev_handle_t d, uint8_t reg, uint8_t val)
{
    uint8_t b[2] = {reg, val};
    return i2c_master_transmit(d, b, 2, 50);
}

static esp_err_t add_dev(uint16_t addr, i2c_master_dev_handle_t *out)
{
    if (*out)
        return ESP_OK;
    i2c_master_bus_handle_t bus;
    ESP_RETURN_ON_ERROR(shell_i2c_bus(&bus), TAG, "shared i2c bus");
    i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = SHELL_I2C_HZ,
    };
    return i2c_master_bus_add_device(bus, &cfg, out);
}

esp_err_t tab5_io_init(void)
{
    if (io_ready)
        return ESP_OK;
    ESP_RETURN_ON_ERROR(add_dev(EXP0_ADDR, &exp0), TAG, "expander 0x43");
    ESP_RETURN_ON_ERROR(add_dev(EXP1_ADDR, &exp1), TAG, "expander 0x44");

    /* 0x43: P0..P6 out, P7 in. Panel and touch stay in reset until
     * tab5_panel_reset; a warm boot finds them released and puts them
     * back, which is what makes the panel's bring-up the same either way */
    out0 = E0_SPK | E0_EXT5V;
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_OUT, out0), TAG, "exp0 out");
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_HIZ, 0x00), TAG, "exp0 hiz");
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_PULLSEL, 0x7F), TAG, "exp0 pullsel");
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_PULLEN, 0x7F), TAG, "exp0 pullen");
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_DIR, 0x7F), TAG, "exp0 dir");

    /* 0x44: P0 P3 P4 P5 P7 out, P1 P2 P6 in */
    out1 = E1_WLAN | (TAB5_CHARGE_AT_BOOT ? E1_CHG : 0);
    ESP_RETURN_ON_ERROR(wr(exp1, PI4IO_OUT, out1), TAG, "exp1 out");
    ESP_RETURN_ON_ERROR(wr(exp1, PI4IO_HIZ, 0x06), TAG, "exp1 hiz");
    ESP_RETURN_ON_ERROR(wr(exp1, PI4IO_PULLSEL, 0xB9), TAG, "exp1 pullsel");
    ESP_RETURN_ON_ERROR(wr(exp1, PI4IO_PULLEN, 0xF9), TAG, "exp1 pullen");
    ESP_RETURN_ON_ERROR(wr(exp1, PI4IO_DIR, 0xB9), TAG, "exp1 dir");

    io_ready = true;
    return ESP_OK;
}

esp_err_t tab5_panel_reset(void)
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    out0 &= (uint8_t)~(E0_LCD | E0_TP);
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_OUT, out0), TAG, "reset low");
    vTaskDelay(pdMS_TO_TICKS(20));
    out0 |= E0_LCD | E0_TP;
    ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_OUT, out0), TAG, "reset high");
    /* an ST7121 answers on I2C ~75 ms from cold (tulipcc measured it);
     * the DSI half's own init waits for SLPOUT after this */
    vTaskDelay(pdMS_TO_TICKS(120));
    return ESP_OK;
}

esp_err_t tab5_charge(bool on)
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    if (on)
        out1 |= E1_CHG;
    else
        out1 &= (uint8_t)~E1_CHG;
    return wr(exp1, PI4IO_OUT, out1);
}

bool tab5_charge_get(void) { return (out1 & E1_CHG) != 0; }

esp_err_t tab5_usb_vbus(bool on)
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    if (on)
        out1 |= E1_USB;
    else
        out1 &= (uint8_t)~E1_USB;
    return wr(exp1, PI4IO_OUT, out1);
}

/* ---- ES8388 -----------------------------------------------------------
 *
 * esp_codec_dev's es8388_open + es8388_start for a DAC-only slave, which
 * is what the BSP asks for, with ONE change: the word length. amy's
 * master I2S path (amy/src/i2s.c, the non-AMYBOARD branch) sends 32-bit
 * Philips slots, where the BSP's own I2S is 16-bit Philips, so the codec
 * is told I2S format with a 24-bit word (the top 24 bits of each slot).
 * A format mismatch here is not silence, it is a one-bit shift: loud,
 * harsh, and plausible -- and on the Tab5 loud enough to brown the board
 * out. amy sent MSB-justified slots until 1.2.203 (39eb9bd, "Philips
 * framing for ESP I2S"), and this register said left-justified to match;
 * left there, every boot sting browned the Tab5 out in a loop. */
#define ES8388_ADDR   0x10

#define ES_CONTROL1   0x00
#define ES_CONTROL2   0x01
#define ES_CHIPPOWER  0x02
#define ES_ADCPOWER   0x03
#define ES_DACPOWER   0x04
#define ES_MASTERMODE 0x08
#define ES_DACCTL1    0x17
#define ES_DACCTL2    0x18
#define ES_DACCTL3    0x19
#define ES_DACCTL4    0x1a
#define ES_DACCTL5    0x1b
#define ES_DACCTL16   0x26
#define ES_DACCTL17   0x27
#define ES_DACCTL20   0x2a
#define ES_DACCTL21   0x2b
#define ES_DACCTL23   0x2d
#define ES_DACCTL24   0x2e
#define ES_DACCTL25   0x2f
#define ES_DACCTL26   0x30
#define ES_DACCTL27   0x31

static float codec_level = 1.0f;

static uint8_t vol_reg(float level)
{
    /* DACCONTROL4/5: 0x00 is 0 dB, each step -0.5 dB, 0xC0 is -96 dB */
    if (level <= 0.0f)
        return 0xC0;
    if (level >= 1.0f)
        return 0x00;
    float db = 40.0f * log10f(level);     /* the eye's curve, for the ear */
    int steps = (int)(-db * 2.0f + 0.5f);
    return (uint8_t)(steps > 0xC0 ? 0xC0 : steps);
}

esp_err_t tab5_codec_init(void)
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    ESP_RETURN_ON_ERROR(add_dev(ES8388_ADDR, &codec), TAG, "es8388");
    static const uint8_t seq[][2] = {
        {ES_DACCTL3, 0x04},     /* mute while configuring */
        {ES_CONTROL2, 0x50},
        {ES_CHIPPOWER, 0x00},
        {0x35, 0xA0},           /* internal DLL off (esp_codec_dev's) */
        {0x37, 0xD0},
        {0x39, 0xD0},
        {ES_MASTERMODE, 0x00},  /* slave: the P4 clocks it */
        {ES_DACPOWER, 0xC0},
        {ES_CONTROL1, 0x12},
        {ES_DACCTL1, 0x00},     /* 24-bit word, I2S (Philips) format (see above) */
        {ES_DACCTL2, 0x02},     /* single speed, MCLK = 256fs */
        {ES_DACCTL16, 0x00},
        {ES_DACCTL17, 0x90},    /* left DAC to left mixer, 0 dB */
        {ES_DACCTL20, 0x90},    /* right DAC to right mixer, 0 dB */
        {ES_DACCTL21, 0x80},    /* ADC and DAC share LRCK */
        {ES_DACCTL23, 0x00},
        {ES_DACCTL24, 0x1E},    /* LOUT1/ROUT1 0 dB */
        {ES_DACCTL25, 0x1E},
        {ES_DACCTL26, 0x00},    /* LOUT2/ROUT2 -30 dB (esp_codec_dev's) */
        {ES_DACCTL27, 0x00},
        {ES_DACPOWER, 0x3C},    /* DAC on, all four outputs */
        {ES_ADCPOWER, 0xFF},    /* the ES8388's own ADC is unused: the
                                 * mics are on the ES7210 */
        {ES_CHIPPOWER, 0xF0},   /* restart the state machine, now that */
        {ES_CHIPPOWER, 0x00},   /* MCLK and LRCK are running */
    };
    for (size_t i = 0; i < sizeof seq / sizeof seq[0]; i++)
        ESP_RETURN_ON_ERROR(wr(codec, seq[i][0], seq[i][1]), TAG,
                            "es8388 reg 0x%02x", seq[i][0]);
    ESP_RETURN_ON_ERROR(tab5_codec_volume(codec_level), TAG, "volume");
    return wr(codec, ES_DACCTL3, 0x00);   /* unmute */
}

esp_err_t tab5_codec_volume(float level)
{
    if (level < 0.0f) level = 0.0f;
    if (level > 1.0f) level = 1.0f;
    codec_level = level;
    if (!codec)
        return ESP_OK;                 /* applied by tab5_codec_init */
    uint8_t r = vol_reg(level);
    ESP_RETURN_ON_ERROR(wr(codec, ES_DACCTL4, r), TAG, "vol l");
    return wr(codec, ES_DACCTL5, r);
}

float tab5_codec_volume_get(void) { return codec_level; }

/* WHAT THE POWER SIDE IS DOING, for when something on the 5V rails goes
 * dark: both expanders' OUT and INPUT registers read back from the
 * chips (not the shadows), and the INA226 at 0x41 -- bus voltage in mV
 * (the pack) and the shunt in uV (signed; charging is one sign). A
 * field that did not answer reads -1. */
static i2c_master_dev_handle_t ina;

esp_err_t tab5_power(int *vbat_mv, int *shunt_uv, int regs[4])
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    uint8_t r, v[2];
    i2c_master_dev_handle_t e[2] = {exp0, exp1};
    for (int i = 0; i < 2; i++) {
        r = PI4IO_OUT;
        regs[2 * i] = shell_i2c_read(e[i], &r, 1, v, 1, 50) == ESP_OK ? v[0] : -1;
        r = 0x0F;                          /* input status */
        regs[2 * i + 1] = shell_i2c_read(e[i], &r, 1, v, 1, 50) == ESP_OK ? v[0] : -1;
    }
    *vbat_mv = *shunt_uv = -1;
    if (add_dev(0x41, &ina) != ESP_OK)
        return ESP_OK;
    r = 0x02;                              /* bus voltage, 1.25 mV */
    if (shell_i2c_read(ina, &r, 1, v, 2, 50) == ESP_OK)
        *vbat_mv = ((v[0] << 8) | v[1]) * 5 / 4;
    r = 0x01;                              /* shunt voltage, 2.5 uV, signed */
    if (shell_i2c_read(ina, &r, 1, v, 2, 50) == ESP_OK)
        *shunt_uv = (int16_t)((v[0] << 8) | v[1]) * 5 / 2;
    return ESP_OK;
}

/* ---- the camera: an SC2356 (SmartSens sells it as the SC202CS) -------
 *
 * On the shared bus at 0x36, 16-bit register addresses, 8-bit values,
 * chip ID 0xEB52 at 0x3107/0x3108 (esp_cam_sensor's sc202cs driver,
 * Apache-2.0, which is where these numbers come from). Its power is the
 * 0x43 expander's P6, and it wants a 24 MHz master clock on GPIO 36,
 * made here from the 480 MHz SPLL divided by 20 -- exact, where an LEDC
 * PWM off the 80 MHz PLL would be a fractional divide with jitter in it.
 * No reset or power-down pin reaches the P4 (M5's pin map shows none),
 * so CAM_EN is the reset, and the sensor's own 0x0103 is the soft one. */
#define CAM_ADDR      0x36
#define CAM_MCLK_GPIO 36
#define CAM_MCLK_DIV  20               /* SPLL 480 MHz / 20 = 24 MHz */
#define CAM_PID       0xEB52

static i2c_master_dev_handle_t cam;
static esp_clock_output_mapping_handle_t cam_clk;

esp_err_t tab5_cam_power(bool on)
{
    ESP_RETURN_ON_ERROR(tab5_io_init(), TAG, "io");
    if (on) {
        if (cam_clk == NULL) {
            ESP_RETURN_ON_ERROR(esp_clock_output_start(CLKOUT_SIG_SPLL,
                                CAM_MCLK_GPIO, &cam_clk), TAG, "mclk");
            ESP_RETURN_ON_ERROR(esp_clock_output_set_divider(cam_clk,
                                CAM_MCLK_DIV), TAG, "mclk div");
        }
        if (!(out0 & E0_CAM)) {
            out0 |= E0_CAM;
            ESP_RETURN_ON_ERROR(wr(exp0, PI4IO_OUT, out0), TAG, "cam on");
            vTaskDelay(pdMS_TO_TICKS(20));     /* the driver's 10 + 10 ms */
        }
        return ESP_OK;
    }
    out0 &= (uint8_t)~E0_CAM;
    esp_err_t err = wr(exp0, PI4IO_OUT, out0);
    if (cam_clk != NULL) {
        esp_clock_output_stop(cam_clk);
        cam_clk = NULL;
    }
    return err;
}

bool tab5_cam_powered(void) { return (out0 & E0_CAM) != 0; }

esp_err_t tab5_cam_read(uint16_t reg, uint8_t *val)
{
    ESP_RETURN_ON_ERROR(add_dev(CAM_ADDR, &cam), TAG, "cam dev");
    uint8_t a[2] = {(uint8_t)(reg >> 8), (uint8_t)reg};
    return shell_i2c_read(cam, a, 2, val, 1, 50);
}

esp_err_t tab5_cam_write(uint16_t reg, uint8_t val)
{
    ESP_RETURN_ON_ERROR(add_dev(CAM_ADDR, &cam), TAG, "cam dev");
    uint8_t b[3] = {(uint8_t)(reg >> 8), (uint8_t)reg, val};
    return i2c_master_transmit(cam, b, 3, 50);
}

/* Power it, clock it and ask who it is. -> the 16-bit ID, which is
 * CAM_PID when the sensor is the one this board was built with. */
esp_err_t tab5_cam_probe(int *pid)
{
    *pid = -1;
    ESP_RETURN_ON_ERROR(tab5_cam_power(true), TAG, "power");
    uint8_t hi, lo;
    ESP_RETURN_ON_ERROR(tab5_cam_read(0x3107, &hi), TAG, "id hi");
    ESP_RETURN_ON_ERROR(tab5_cam_read(0x3108, &lo), TAG, "id lo");
    *pid = (hi << 8) | lo;
    if (*pid != CAM_PID)
        ESP_LOGW(TAG, "camera id 0x%04x, expected 0x%04x", *pid, CAM_PID);
    return ESP_OK;
}

#else  /* not a Tab5 */

esp_err_t tab5_io_init(void) { return ESP_ERR_NOT_SUPPORTED; }
esp_err_t tab5_panel_reset(void) { return ESP_ERR_NOT_SUPPORTED; }
esp_err_t tab5_usb_vbus(bool on) { (void)on; return ESP_ERR_NOT_SUPPORTED; }
esp_err_t tab5_charge(bool on) { (void)on; return ESP_ERR_NOT_SUPPORTED; }
bool tab5_charge_get(void) { return false; }
esp_err_t tab5_power(int *vbat_mv, int *shunt_uv, int regs[4])
{
    (void)vbat_mv; (void)shunt_uv; (void)regs;
    return ESP_ERR_NOT_SUPPORTED;
}
esp_err_t tab5_codec_init(void) { return ESP_ERR_NOT_SUPPORTED; }
esp_err_t tab5_codec_volume(float l) { (void)l; return ESP_ERR_NOT_SUPPORTED; }
float tab5_codec_volume_get(void) { return 0.0f; }
esp_err_t tab5_cam_power(bool on) { (void)on; return ESP_ERR_NOT_SUPPORTED; }
bool tab5_cam_powered(void) { return false; }
esp_err_t tab5_cam_read(uint16_t reg, uint8_t *val)
{
    (void)reg; (void)val;
    return ESP_ERR_NOT_SUPPORTED;
}
esp_err_t tab5_cam_write(uint16_t reg, uint8_t val)
{
    (void)reg; (void)val;
    return ESP_ERR_NOT_SUPPORTED;
}
esp_err_t tab5_cam_probe(int *pid) { *pid = -1; return ESP_ERR_NOT_SUPPORTED; }

#endif
