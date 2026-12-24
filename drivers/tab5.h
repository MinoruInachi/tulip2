/* M5Stack Tab5: the board-only parts (drivers/board.h, TULIP_BOARD_TAB5).
 *
 * Everything here is a no-op returning ESP_ERR_NOT_SUPPORTED on any other
 * board, so callers need no #if of their own beyond the one that decides
 * whether to call at all. */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

/* The two PI4IOE5V6408 expanders, programmed to the state the machine
 * runs in: speaker amp, Port A's 5V and the C6's rail on, the charger
 * OFF (python/wifi.py turns it on: see tab5.c);
 * panel and touch held in reset (tab5_panel_reset releases them); USB-A
 * VBUS off (tab5_usb_vbus). Idempotent: a second call does nothing. */
esp_err_t tab5_io_init(void);

/* Pulse the panel's and the touch controller's reset lines (expander
 * 0x43 P4 and P5) and release both. On an ST712x they reach one die --
 * touch and display are the same chip -- so both are always pulsed
 * together. Waits out the controller's wake-up before returning. */
esp_err_t tab5_panel_reset(void);

/* The battery charger's enable (expander 0x44 P7, the IP2326). */
esp_err_t tab5_charge(bool on);
bool tab5_charge_get(void);

/* The USB-A connector's 5V (expander 0x44 P3). */
esp_err_t tab5_usb_vbus(bool on);

/* The pack's voltage and shunt off the INA226, and the two expanders'
 * OUT and INPUT registers read back: regs = {0x43 out, 0x43 in, 0x44
 * out, 0x44 in}. -1 where nothing answered. */
esp_err_t tab5_power(int *vbat_mv, int *shunt_uv, int regs[4]);

/* ES8388 to a slave on the I2S amy is already clocking: left-justified,
 * 24 of the 32 bit slot, 256fs, DAC to LOUT1/ROUT1 and LOUT2/ROUT2. Call
 * after amy_start(), so MCLK is running when the state machine restarts. */
esp_err_t tab5_codec_init(void);

/* The codec's DAC gain, 0.0 .. 1.0 (0 dB at 1.0, -96 dB at 0.0). */
esp_err_t tab5_codec_volume(float level);
float tab5_codec_volume_get(void);

/* The SC2356 camera. tab5_cam_power switches its rail and its 24 MHz
 * master clock; tab5_cam_read reads one 8-bit register by its 16-bit
 * address; tab5_cam_probe powers it and reads the chip ID (0xEB52). */
esp_err_t tab5_cam_power(bool on);
bool tab5_cam_powered(void);
esp_err_t tab5_cam_read(uint16_t reg, uint8_t *val);
esp_err_t tab5_cam_write(uint16_t reg, uint8_t val);
esp_err_t tab5_cam_probe(int *pid);

/* Capture (tab5_cam.c): 1280x720 RGB565 through CSI and the ISP.
 * tab5_cam_grab starts it if it is not running, waits for the next
 * finished frame and copies it into dst; tab5_cam_stop powers it off. */
esp_err_t tab5_cam_start(void);
void tab5_cam_stop(void);
esp_err_t tab5_cam_grab(uint16_t *dst, int w, int h, int stride,
                        int timeout_ms, uint32_t *frames);
void tab5_cam_size(int *w, int *h);
esp_err_t tab5_cam_jpeg(int quality, uint8_t **out, size_t *len);
/* how long the last read's copy took (us), and reads since boot */
void tab5_cam_stats(uint32_t *us, uint32_t *reads);
/* The exposure / white-balance loop: on by default; off leaves the
 * sensor and the matrix where they are, for registers set by hand.
 * State: exposure in lines, gain in 1/128, R and B gains in 1/1000,
 * the last mean luma (0..255) and whether the loop is on. */
void tab5_cam_auto(bool on);
esp_err_t tab5_cam_black(int level);   /* the black level the ISP subtracts */
void tab5_cam_state(int *lines, int *gain, int *rg, int *bg, int *luma, bool *on);
const char *tab5_cam_why(void);   /* the step the last start failed at */
const char *tab5_cam_log(void);   /* what IDF logged during the last start */
